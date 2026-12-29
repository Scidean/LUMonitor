// Development helper: render the UI in an offscreen Electron window at a chosen size.
// Usage: LUMONITOR_URL=... LUMONITOR_OUT=/path/shot.png LUMONITOR_WIDTH=1360 LUMONITOR_HEIGHT=900 LUMONITOR_ROUTE=lcd electron tests/visual_capture.js

const { app, BrowserWindow } = require("electron");
const fs = require("fs");

app.disableHardwareAcceleration();
app.commandLine.appendSwitch("disable-gpu");
app.commandLine.appendSwitch("no-sandbox");

const url = process.env.LUMONITOR_URL;
const out = process.env.LUMONITOR_OUT || "/tmp/lumonitor-shot.png";
const width = Number(process.env.LUMONITOR_WIDTH || 1360);
const height = Number(process.env.LUMONITOR_HEIGHT || 900);
const route = process.env.LUMONITOR_ROUTE || "overview";
const scroll = Number(process.env.LUMONITOR_SCROLL || 0);
const waitMs = Number(process.env.LUMONITOR_WAIT || 1800);
const evalCode = process.env.LUMONITOR_EVAL_B64 ? Buffer.from(process.env.LUMONITOR_EVAL_B64, "base64").toString("utf8") : "";

app.whenReady().then(async () => {
  const win = new BrowserWindow({
    width,
    height,
    show: false,
    useContentSize: true,
    webPreferences: {
      offscreen: true,
      backgroundThrottling: false,
    },
  });
  try {
    await win.loadURL(url);
    await new Promise((r) => setTimeout(r, 900));
    await win.webContents.executeJavaScript(
      `location.hash = '#/${route}'; true;`
    );
    await new Promise((r) => setTimeout(r, waitMs));
    if (evalCode) {
      await win.webContents.executeJavaScript(evalCode);
      await new Promise((r) => setTimeout(r, Number(process.env.LUMONITOR_EVAL_WAIT || 1800)));
    }
    if (scroll) {
      await win.webContents.executeJavaScript(
        `document.getElementById('content').scrollTop = ${Number(scroll)}; true;`
      );
      await new Promise((r) => setTimeout(r, 400));
    }
    const image = await win.webContents.capturePage();
    fs.writeFileSync(out, image.toPNG());
    console.log("CAPTURED", out, image.getSize());
  } catch (err) {
    console.error("CAPTURE_FAILED", err);
    process.exitCode = 1;
  } finally {
    app.quit();
  }
});
