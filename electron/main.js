// Electron main process for LUMonitor.
// Launches the local Python backend, hosts the UI in a frameless window and
// keeps live widgets running in the system tray.

const {
  app,
  BrowserWindow,
  ipcMain,
  Tray,
  Menu,
  nativeImage,
  dialog,
  shell,
  Notification,
  desktopCapturer,
  screen,
} = require("electron");
const { spawn, execFile, execFileSync } = require("child_process");
const fs = require("fs");
const os = require("os");
const path = require("path");
const readline = require("readline");

const APP_ROOT = path.resolve(__dirname, "..");
const BACKEND_SCRIPT = path.join(APP_ROOT, "backend", "server.py");
const ICON_DIR = path.join(APP_ROOT, "assets");

const isDemo = process.argv.includes("--demo") || process.env.LUMONITOR_DEMO === "1";
const startHidden = process.argv.includes("--minimized") || process.argv.includes("--hidden");

app.setName("LUMonitor");
if (typeof app.setDesktopName === "function") app.setDesktopName("lumonitor.desktop");
app.commandLine.appendSwitch("class", "lumonitor");
app.commandLine.appendSwitch("ozone-platform-hint", "auto");

let mainWindow = null;
let tray = null;
let trayAvailable = false;
let backendProc = null;
let backendInfo = null;
let backendLog = "";
let backendLogStream = null;
let isQuitting = false;
let backendStopped = false;
let closeToTray = true;

// ---------------------------------------------------------------------------
// Logging & small helpers
// ---------------------------------------------------------------------------

function migrateLegacyWindowState() {
  try {
    const userData = app.getPath("userData");
    const appData = app.getPath("appData");
    const target = path.join(userData, "window-state.json");
    if (fs.existsSync(target)) return;
    for (const legacyName of ["LUMONITOR", "Kraken Control"]) {
      const source = path.join(appData, legacyName, "window-state.json");
      if (source !== target && fs.existsSync(source)) {
        fs.mkdirSync(userData, { recursive: true });
        fs.copyFileSync(source, target);
        return;
      }
    }
  } catch (_err) {
    // window-state migration is best-effort only
  }
}

function initLog() {
  try {
    const logPath = path.join(app.getPath("userData"), "backend.log");
    try {
      const stat = fs.statSync(logPath);
      if (stat.size > 2 * 1024 * 1024) fs.truncateSync(logPath, 0);
    } catch (_err) {
      // missing file is fine
    }
    backendLogStream = fs.createWriteStream(logPath, { flags: "a" });
  } catch (_err) {
    backendLogStream = null;
  }
}

function logLine(source, line) {
  const text = `[${new Date().toISOString()}] [${source}] ${line}\n`;
  try {
    backendLogStream?.write(text);
  } catch (_err) {
    // ignore logging errors
  }
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

// ---------------------------------------------------------------------------
// Backend lifecycle
// ---------------------------------------------------------------------------

function pythonWorks(candidate, requirePillow) {
  const check = requirePillow
    ? "import sys, PIL; raise SystemExit(0 if sys.version_info >= (3, 8) else 1)"
    : "import sys; raise SystemExit(0 if sys.version_info >= (3, 8) else 1)";
  try {
    execFileSync(candidate, ["-c", check], { stdio: "ignore", timeout: 3000 });
    return true;
  } catch (_err) {
    return false;
  }
}

function findPython() {
  // Portability across distros: honour an explicit override, then use python3
  // from PATH (works on NixOS, Fedora, Debian, Alpine, ...), preferring an
  // interpreter that has Pillow available.
  const override = process.env.LUMONITOR_PYTHON;
  if (override && pythonWorks(override, false)) return override;
  let fallback = null;
  for (const candidate of ["python3", "/usr/bin/python3", "/usr/local/bin/python3"]) {
    if (candidate.includes("/") && !fs.existsSync(candidate)) continue;
    if (pythonWorks(candidate, true)) return candidate;
    if (!fallback && pythonWorks(candidate, false)) fallback = candidate;
  }
  return fallback || "python3";
}

function startBackend() {
  return new Promise((resolve, reject) => {
    const python = findPython();
    const args = ["-u", BACKEND_SCRIPT, "--port", "0"];
    if (isDemo) args.push("--demo");
    logLine("main", `Starting backend: ${python} ${args.join(" ")}`);
    let settled = false;
    let recentErr = "";
    const env = { ...process.env, PYTHONUNBUFFERED: "1" };
    let child;
    try {
      child = spawn(python, args, {
        cwd: APP_ROOT,
        env,
        stdio: ["ignore", "pipe", "pipe"],
      });
    } catch (err) {
      reject(new Error(`Could not start Python (${python}): ${err.message}`));
      return;
    }
    backendProc = child;

    const timer = setTimeout(() => {
      if (settled) return;
      settled = true;
      reject(new Error(`The background service did not start in time.\n${recentErr.slice(-600)}`));
    }, 15000);

    child.stdout.on("data", (chunk) => {
      const text = chunk.toString("utf8");
      backendLog += text;
      if (backendLog.length > 6000) backendLog = backendLog.slice(-6000);
      for (const line of text.split(/\r?\n/)) {
        if (!line) continue;
        logLine("backend", line);
        if (line.startsWith("LUMONITOR_READY ")) {
          try {
            const info = JSON.parse(line.slice("LUMONITOR_READY ".length));
            if (!settled) {
              settled = true;
              clearTimeout(timer);
              backendInfo = info;
              resolve(info);
            }
          } catch (err) {
            logLine("main", `Bad handshake line: ${err.message}`);
          }
        }
      }
    });
    child.stderr.on("data", (chunk) => {
      const text = chunk.toString("utf8");
      recentErr += text;
      if (recentErr.length > 4000) recentErr = recentErr.slice(-4000);
      for (const line of text.split(/\r?\n/)) {
        if (line) logLine("backend:err", line);
      }
    });
    child.on("error", (err) => {
      if (!settled) {
        settled = true;
        clearTimeout(timer);
        reject(new Error(`Could not launch ${python}: ${err.message}`));
      }
    });
    child.on("exit", (code, signal) => {
      logLine("main", `Backend exited (code=${code}, signal=${signal})`);
      if (!settled) {
        settled = true;
        clearTimeout(timer);
        reject(new Error(`The background service stopped during startup (exit ${code ?? signal}).\n${recentErr.slice(-800)}`));
        return;
      }
      if (!isQuitting && backendInfo) {
        // Unexpected crash while the app was running.
        dialog.showErrorBox(
          "LUMonitor background service stopped",
          `The local service exited unexpectedly (code ${code ?? signal}).\n\nLog file: ${path.join(app.getPath("userData"), "backend.log")}`
        );
        isQuitting = true;
        backendStopped = true;
        app.quit();
      }
    });
  });
}

async function stopBackend() {
  const child = backendProc;
  if (!child || child.exitCode !== null) return;
  await new Promise((resolve) => {
    let done = false;
    const finish = () => {
      if (done) return;
      done = true;
      resolve();
    };
    child.once("exit", finish);
    try {
      child.kill("SIGTERM");
    } catch (_err) {
      finish();
      return;
    }
    setTimeout(() => {
      if (!done) {
        try {
          child.kill("SIGKILL");
        } catch (_err) {
          // ignore
        }
        finish();
      }
    }, 2800);
  });
}

async function apiRequest(pathname, options = {}) {
  if (!backendInfo) throw new Error("Backend not ready");
  const response = await fetch(`http://127.0.0.1:${backendInfo.port}${pathname}`, {
    method: options.method || "GET",
    headers: {
      "X-Lumonitor-Token": backendInfo.token,
      "X-Lumonitor-Request": "1",
      ...(options.body ? { "Content-Type": "application/json" } : {}),
    },
    body: options.body ? JSON.stringify(options.body) : undefined,
  });
  const json = await response.json().catch(() => null);
  if (!response.ok || !json || !json.ok) {
    throw new Error((json && json.error && json.error.message) || `Request failed (${response.status})`);
  }
  return json.data;
}

// ---------------------------------------------------------------------------
// Window state
// ---------------------------------------------------------------------------

function statePath() {
  return path.join(app.getPath("userData"), "window-state.json");
}

function loadWindowState() {
  try {
    const raw = JSON.parse(fs.readFileSync(statePath(), "utf8"));
    const width = Number(raw.width);
    const height = Number(raw.height);
    return {
      width: Number.isFinite(width) ? Math.min(2600, Math.max(1120, width)) : 1380,
      height: Number.isFinite(height) ? Math.min(1800, Math.max(720, height)) : 950,
      isMaximized: Boolean(raw.isMaximized),
    };
  } catch (_err) {
    return { width: 1380, height: 950, isMaximized: false };
  }
}

let saveStateTimer = null;

function saveWindowState() {
  if (!mainWindow || mainWindow.isDestroyed()) return;
  try {
    const data = {
      width: mainWindow.getSize()[0],
      height: mainWindow.getSize()[1],
      isMaximized: mainWindow.isMaximized(),
    };
    // Persist the restored (unmaximized) size when maximized.
    if (data.isMaximized) {
      const bounds = mainWindow.getNormalBounds();
      data.width = bounds.width;
      data.height = bounds.height;
    }
    fs.writeFileSync(statePath(), JSON.stringify(data));
  } catch (_err) {
    // ignore state errors
  }
}

function scheduleSaveState() {
  if (saveStateTimer) clearTimeout(saveStateTimer);
  saveStateTimer = setTimeout(() => {
    saveStateTimer = null;
    saveWindowState();
  }, 350);
}

// ---------------------------------------------------------------------------
// Window & tray
// ---------------------------------------------------------------------------

function showMainWindow() {
  if (!mainWindow || mainWindow.isDestroyed()) return;
  if (mainWindow.isMinimized()) mainWindow.restore();
  mainWindow.show();
  mainWindow.focus();
}

function sendNavigate(route) {
  showMainWindow();
  if (mainWindow && !mainWindow.isDestroyed()) {
    mainWindow.webContents.send("navigate", route);
  }
}

function createWindow() {
  const state = loadWindowState();
  mainWindow = new BrowserWindow({
    width: state.width,
    height: state.height,
    minWidth: 1120,
    minHeight: 720,
    show: false,
    frame: false,
    backgroundColor: "#070910",
    title: "LUMonitor",
    icon: path.join(ICON_DIR, "icon-256.png"),
    webPreferences: {
      preload: path.join(__dirname, "preload.js"),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      spellcheck: false,
      backgroundThrottling: false,
    },
  });
  mainWindow.setMenuBarVisibility(false);

  mainWindow.once("ready-to-show", () => {
    if (state.isMaximized) mainWindow.maximize();
    if (!startHidden || !trayAvailable) mainWindow.show();
  });

  mainWindow.on("close", (event) => {
    if (!isQuitting && closeToTray && trayAvailable) {
      event.preventDefault();
      saveWindowState();
      mainWindow.hide();
    }
  });
  mainWindow.on("closed", () => {
    mainWindow = null;
  });
  mainWindow.on("maximize", () => {
    mainWindow?.webContents.send("window:maximized", true);
    scheduleSaveState();
  });
  mainWindow.on("unmaximize", () => {
    mainWindow?.webContents.send("window:maximized", false);
    scheduleSaveState();
  });
  mainWindow.on("resize", scheduleSaveState);
  mainWindow.on("move", scheduleSaveState);

  mainWindow.webContents.on("will-navigate", (event, url) => {
    try {
      const target = new URL(url);
      if (target.port !== String(backendInfo.port) || !["127.0.0.1", "localhost"].includes(target.hostname)) {
        event.preventDefault();
      }
    } catch (_err) {
      event.preventDefault();
    }
  });
  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    if (/^https?:\/\//i.test(url)) shell.openExternal(url);
    return { action: "deny" };
  });
  mainWindow.webContents.on("did-fail-load", (_event, code, description) => {
    logLine("main", `Window failed to load: ${code} ${description}`);
  });
  mainWindow.webContents.on("render-process-gone", (_event, details) => {
    logLine("main", `Renderer gone: ${JSON.stringify(details)}`);
  });

  mainWindow.loadURL(backendInfo.url);
}

async function trayQuickLiquid() {
  try {
    await apiRequest("/api/lcd/screen", { method: "POST", body: { type: "liquid" } });
    if (Notification && Notification.isSupported()) {
      new Notification({ title: "LUMonitor", body: "The LCD is back on its liquid temperature screen.", silent: true }).show();
    }
  } catch (err) {
    logLine("main", `Tray liquid action failed: ${err.message}`);
    if (Notification && Notification.isSupported()) {
      new Notification({ title: "LUMonitor", body: err.message, silent: true }).show();
    }
  }
}

function createTray() {
  try {
    const icon = nativeImage.createFromPath(path.join(ICON_DIR, "icon-32.png"));
    if (icon.isEmpty()) throw new Error("Tray icon is empty");
    tray = new Tray(icon);
    tray.setToolTip("LUMonitor — cooler control");
    const menu = Menu.buildFromTemplate([
      { label: "Open LUMonitor", click: () => showMainWindow() },
      { type: "separator" },
      { label: "Overview", click: () => sendNavigate("overview") },
      { label: "LCD Display", click: () => sendNavigate("lcd") },
      { label: "Cooling", click: () => sendNavigate("cooling") },
      { label: "Settings", click: () => sendNavigate("settings") },
      { type: "separator" },
      { label: "Show liquid temperature", click: () => trayQuickLiquid() },
      { type: "separator" },
      {
        label: "Quit LUMonitor",
        click: () => {
          isQuitting = true;
          app.quit();
        },
      },
    ]);
    tray.setContextMenu(menu);
    tray.on("click", () => showMainWindow());
    tray.on("double-click", () => showMainWindow());
    trayAvailable = true;
  } catch (err) {
    trayAvailable = false;
    logLine("main", `Tray unavailable: ${err.message}`);
  }
}

// ---------------------------------------------------------------------------
// Screen capture for the colour picker
// ---------------------------------------------------------------------------

function runCaptureCommand(command, args, timeoutMs = 6500) {
  return new Promise((resolve, reject) => {
    execFile(command, args, { timeout: timeoutMs, maxBuffer: 2 * 1024 * 1024 }, (err) => {
      if (err) reject(err);
      else resolve();
    });
  });
}

async function captureWithDesktopTools() {
  if (process.platform !== "linux") return null;
  let tmpDir = null;
  try {
    tmpDir = await fs.promises.mkdtemp(path.join(os.tmpdir(), "lum-pick-"));
    const out = path.join(tmpDir, "screen.png");
    const attempts = [
      ["spectacle", ["-b", "-n", "-m", "-o", out]],
      ["spectacle", ["-b", "-n", "-f", "-o", out]],
      ["grim", [out]],
      ["gnome-screenshot", ["-f", out]],
      ["scrot", ["-o", out]],
      ["import", ["-window", "root", out]],
    ];
    for (const [command, args] of attempts) {
      try {
        await runCaptureCommand(command, args);
        const data = await fs.promises.readFile(out);
        if (data && data.length > 100) {
          const image = nativeImage.createFromBuffer(data);
          const size = image.isEmpty() ? { width: 0, height: 0 } : image.getSize();
          return {
            dataUrl: `data:image/png;base64,${data.toString("base64")}`,
            width: size.width,
            height: size.height,
            name: "Screen",
            source: command,
          };
        }
      } catch (_err) {
        // Tool missing or capture cancelled/failed: clean up and try the next one.
      }
      try {
        await fs.promises.rm(out, { force: true });
      } catch (_err) {
        // ignore
      }
    }
  } catch (_err) {
    // fall through to Electron screen capture
  } finally {
    if (tmpDir) {
      try {
        await fs.promises.rm(tmpDir, { recursive: true, force: true });
      } catch (_err) {
        // ignore
      }
    }
  }
  return null;
}

function withTimeout(promise, ms, message) {
  let timer = null;
  return Promise.race([
    promise.finally(() => {
      if (timer) clearTimeout(timer);
    }),
    new Promise((_resolve, reject) => {
      timer = setTimeout(() => reject(new Error(message)), ms);
    }),
  ]);
}

async function captureScreenStill() {
  // Hide LUMonitor while capturing so the picker dialog itself is not in
  // the screenshot.  KDE's Spectacle (and other desktop capture tools) work
  // without the xdg-desktop-portal prompt; fall back to Electron's
  // desktopCapturer when no CLI capture tool is available.
  const win = mainWindow && !mainWindow.isDestroyed() ? mainWindow : null;
  const wasVisible = Boolean(win && win.isVisible());
  if (wasVisible) {
    try {
      win.hide();
    } catch (_err) {
      // ignore
    }
    await sleep(240);
  }
  try {
    const cliCapture = await captureWithDesktopTools();
    if (cliCapture) return cliCapture;
    let display = null;
    try {
      const point = screen.getCursorScreenPoint();
      display = screen.getDisplayNearestPoint(point);
    } catch (_err) {
      display = screen.getPrimaryDisplay();
    }
    const scale = Math.max(1, Number(display.scaleFactor) || 1);
    const size = display.size;
    const sources = await withTimeout(
      desktopCapturer.getSources({
        types: ["screen"],
        thumbnailSize: {
          width: Math.round(size.width * scale),
          height: Math.round(size.height * scale),
        },
        fetchWindowIcons: false,
      }),
      30000,
      "Screen capture timed out. If your desktop asked to share a screen, accept the prompt and try again."
    );
    if (!sources || !sources.length) throw new Error("No screen capture source is available.");
    const match =
      sources.find((source) => String(source.display_id) === String(display.id)) || sources[0];
    if (!match.thumbnail || match.thumbnail.isEmpty()) {
      throw new Error("The screen capture was empty.");
    }
    const imgSize = match.thumbnail.getSize();
    return {
      dataUrl: match.thumbnail.toDataURL(),
      width: imgSize.width,
      height: imgSize.height,
      name: match.name || "Screen",
      source: "desktopCapturer",
    };
  } finally {
    if (wasVisible && win && !win.isDestroyed()) {
      try {
        win.show();
        win.focus();
      } catch (_err) {
        // ignore
      }
    }
  }
}

// ---------------------------------------------------------------------------
// IPC
// ---------------------------------------------------------------------------

function registerIpc() {
  ipcMain.on("window:minimize", () => mainWindow?.minimize());
  ipcMain.on("window:toggle-maximize", () => {
    if (!mainWindow) return;
    if (mainWindow.isMaximized()) mainWindow.unmaximize();
    else mainWindow.maximize();
  });
  ipcMain.on("window:close", () => mainWindow?.close());
  ipcMain.on("settings:close-to-tray", (_event, value) => {
    closeToTray = Boolean(value);
  });
  ipcMain.handle("app:version", () => app.getVersion());
  ipcMain.handle("color:capture-screen", async () => {
    return captureScreenStill();
  });
}

// ---------------------------------------------------------------------------
// App lifecycle
// ---------------------------------------------------------------------------

const gotLock = app.requestSingleInstanceLock();
if (!gotLock) {
  app.quit();
} else {
  app.on("second-instance", () => {
    if (backendInfo) showMainWindow();
  });

  app.whenReady().then(async () => {
    migrateLegacyWindowState();
    initLog();
    registerIpc();
    try {
      await startBackend();
    } catch (err) {
      logLine("main", `Startup failed: ${err.stack || err.message}`);
      dialog.showErrorBox(
        "LUMonitor could not start",
        `${err.message}\n\nMake sure Python 3.8+ and Pillow are installed. On most Linux distros the installer can add them automatically:\n  sh scripts/install.sh --install-deps\n\nPackages are usually python3 + python3-pil (Debian/Ubuntu), python + python-pillow (Arch), python3 + python3-pillow (Fedora/openSUSE), or: python3 -m pip install --user Pillow\n\nLog: ${path.join(app.getPath("userData"), "backend.log")}`
      );
      isQuitting = true;
      backendStopped = true;
      app.quit();
      return;
    }
    createTray();
    createWindow();
  });

  app.on("activate", () => {
    if (!mainWindow) createWindow();
    else showMainWindow();
  });

  app.on("window-all-closed", () => {
    // With a tray icon the window is hidden on close, so this only fires when
    // close-to-tray is disabled or the tray is unavailable.
    app.quit();
  });

  app.on("before-quit", (event) => {
    isQuitting = true;
    if (backendStopped) return;
    event.preventDefault();
    saveWindowState();
    stopBackend().finally(() => {
      backendStopped = true;
      try {
        backendLogStream?.end();
      } catch (_err) {
        // ignore
      }
      app.quit();
    });
  });
}
