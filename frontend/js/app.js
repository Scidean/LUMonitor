// LUMonitor frontend entry point: chrome, routing, SSE and view lifecycle.

import { getState } from "./api.js";
import { icon, logoMark } from "./icons.js";
import {
  applyReadingMessage,
  applyState,
  navigate,
  onReading,
  onState,
  refreshState,
  routeFromHash,
  sendDesktopSetting,
  store,
} from "./store.js";
import { toast } from "./ui.js";
import { clamp, escapeHtml, temperatureStatus, toUnit, unitSymbol } from "./utils.js";
import { CoolingView } from "./views/cooling.js";
import { LcdView } from "./views/lcd.js";
import { OverviewView } from "./views/overview.js";
import { SettingsView } from "./views/settings.js";

const VIEWS = {
  overview: OverviewView,
  cooling: CoolingView,
  lcd: LcdView,
  settings: SettingsView,
};

const NAV_ITEMS = [
  { route: "overview", label: "Overview", icon: "overview" },
  { route: "cooling", label: "Cooling", icon: "cooling" },
  { route: "lcd", label: "LCD Display", icon: "lcd" },
  { route: "settings", label: "Settings", icon: "settings" },
];

const content = document.getElementById("content");
const titlebar = document.getElementById("titlebar");
const sidebar = document.getElementById("sidebar");
const appRoot = document.getElementById("app");

let currentView = null;
let currentRoute = null;
let eventSource = null;
let refreshTimer = null;
let booted = false;

// ---------------------------------------------------------------------------
// Chrome: titlebar and sidebar
// ---------------------------------------------------------------------------

function renderTitlebar() {
  document.documentElement.classList.toggle("is-desktop", store.desktop);
  titlebar.innerHTML = `
    <div class="titlebar-brand">
      <span class="brand-mark">${logoMark(24)}</span>
      <span class="brand-word">LUMonitor</span>
    </div>
    <div class="titlebar-drag" aria-hidden="true"></div>
    <div class="titlebar-right">
      <span class="titlebar-state" id="tb-state"><i></i><span>Connecting…</span></span>
      <div class="window-controls" id="window-controls" ${store.desktop ? "" : 'style="display:none"'}>
        <button type="button" data-win="min" aria-label="Minimize window" title="Minimize">${icon("minimize", 16)}</button>
        <button type="button" data-win="max" aria-label="Maximize window" title="Maximize">${icon("maximize", 15)}</button>
        <button type="button" data-win="close" class="win-close" aria-label="Close window" title="Close">${icon("close", 16)}</button>
      </div>
    </div>
  `;
  titlebar.addEventListener("click", (event) => {
    const btn = event.target.closest("[data-win]");
    if (!btn || !window.lumonitorAPI) return;
    const which = btn.dataset.win;
    if (which === "min") window.lumonitorAPI.minimize();
    else if (which === "max") window.lumonitorAPI.toggleMaximize();
    else if (which === "close") window.lumonitorAPI.close();
  });
  titlebar.addEventListener("dblclick", (event) => {
    if (event.target.closest("button") || !window.lumonitorAPI) return;
    window.lumonitorAPI.toggleMaximize();
  });
  if (store.desktop && window.lumonitorAPI?.onMaximized) {
    window.lumonitorAPI.onMaximized((maximized) => {
      const btn = titlebar.querySelector('[data-win="max"]');
      if (!btn) return;
      btn.innerHTML = icon(maximized ? "restore" : "maximize", 15);
      btn.title = maximized ? "Restore" : "Maximize";
      btn.setAttribute("aria-label", maximized ? "Restore window" : "Maximize window");
    });
  }
}

function renderSidebar() {
  const tipText = store.desktop
    ? "Closing the window keeps LUMonitor running in the tray so live screens never miss a beat."
    : "Keep this tab open while you use live LCD widgets. Static images and GIFs keep playing on the cooler either way.";
  sidebar.innerHTML = `
    <nav class="side-nav" aria-label="Sections">
      <div class="side-label">Control</div>
      ${NAV_ITEMS.map(
        (item) => `
        <a class="nav-item" href="#/${item.route}" data-route="${item.route}">
          <span class="nav-icon">${icon(item.icon, 19)}</span>
          <span class="nav-text">${item.label}</span>
          <span class="nav-arrow">${icon("chevronRight", 14)}</span>
        </a>`
      ).join("")}
    </nav>
    <div class="side-spacer"></div>
    <div class="side-tip">
      <span class="side-tip-icon">${icon("sparkles", 16)}</span>
      <p>${tipText}</p>
    </div>
    <button class="side-device" id="side-device" type="button" data-goto="settings" aria-label="Device status — open settings">
      <div class="side-device-top">
        <span class="side-device-mark">${logoMark(28)}</span>
        <span class="side-device-titles">
          <strong id="side-device-name">Cooler</strong>
          <span id="side-device-status">Connecting…</span>
        </span>
        <span class="side-status-dot" id="side-status-dot"></span>
      </div>
      <div class="side-device-temp">
        <span id="side-temp">--.-</span>
        <span class="side-temp-unit" id="side-temp-unit">°C</span>
        <span class="side-temp-label">liquid</span>
      </div>
      <div class="side-device-meta">
        <span>Pump <b id="side-pump">—</b></span>
        <span>Fan <b id="side-fan">—</b></span>
      </div>
      <div class="side-temp-meter"><i id="side-temp-fill"></i></div>
    </button>
  `;
  const deviceBtn = sidebar.querySelector("#side-device");
  deviceBtn.addEventListener("click", () => {
    if (currentRoute !== "settings") window.location.hash = "#/settings";
    else content.scrollTo({ top: 0, behavior: "smooth" });
  });
  sidebar.querySelectorAll(".nav-item").forEach((link) => {
    link.addEventListener("click", () => {
      if (link.dataset.route === currentRoute) content.scrollTo({ top: 0, behavior: "smooth" });
    });
  });
}

function updateActiveNav(route) {
  sidebar.querySelectorAll(".nav-item").forEach((link) => {
    const active = link.dataset.route === route;
    link.classList.toggle("is-active", active);
    if (active) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  });
}

function deviceStatusInfo(state) {
  const d = state?.device || {};
  if (state?.demo) return { tone: "demo", label: "Demo mode · simulated", short: "Demo mode" };
  if (!d.found) return { tone: "off", label: "Cooler not detected", short: "Not detected" };
  if (d.access === "permission_denied") return { tone: "warn", label: "Access needed", short: "Setup needed" };
  if (d.access === "nodes_missing") return { tone: "warn", label: "Device nodes missing", short: "Unavailable" };
  if (!d.connected) return { tone: "warn", label: d.error ? "Connection issue" : "Reconnecting…", short: "Reconnecting" };
  return { tone: "ok", label: `Connected · ${d.firmware ? `fw ${d.firmware}` : "ready"}`, short: "Connected" };
}

function updateChrome() {
  const state = store.state;
  const readings = store.readings;
  if (!state) return;
  const unit = state.settings?.unit || "c";
  const status = deviceStatusInfo(state);

  // Titlebar state
  const tb = document.getElementById("tb-state");
  if (tb) {
    if (!store.connected) {
      tb.className = "titlebar-state is-warn";
      tb.innerHTML = `<i></i><span>Reconnecting…</span>`;
    } else if (state.demo) {
      tb.className = "titlebar-state is-demo";
      tb.innerHTML = `<i></i><span>Demo · simulated data</span>`;
    } else {
      tb.className = "titlebar-state";
      tb.innerHTML = `<i></i><span>Local · live</span>`;
    }
  }

  // Sidebar device card
  const dot = document.getElementById("side-status-dot");
  const statusEl = document.getElementById("side-device-status");
  const nameEl = document.getElementById("side-device-name");
  if (dot) dot.className = `side-status-dot tone-${status.tone}`;
  if (statusEl) statusEl.textContent = status.label;
  const devName = state.device?.shortModel || state.device?.model || "Cooler";
  if (nameEl) nameEl.textContent = state.demo ? `${devName} · Demo` : devName;
  const tempC = readings?.liquid_temp_c;
  const tempVal = toUnit(tempC, unit);
  const tempEl = document.getElementById("side-temp");
  if (tempEl) tempEl.textContent = tempVal === null || tempVal === undefined ? "--.-" : tempVal.toFixed(1);
  const unitEl = document.getElementById("side-temp-unit");
  if (unitEl) unitEl.textContent = unitSymbol(unit);
  const pumpEl = document.getElementById("side-pump");
  if (pumpEl) pumpEl.textContent = readings?.pump_rpm != null ? `${Number(readings.pump_rpm).toLocaleString()} rpm` : "—";
  const fanEl = document.getElementById("side-fan");
  if (fanEl) fanEl.textContent = readings?.fan_rpm != null ? `${Number(readings.fan_rpm).toLocaleString()} rpm` : "—";
  const fill = document.getElementById("side-temp-fill");
  if (fill) {
    const pct = tempC === null || tempC === undefined ? 0 : clamp((tempC - 15) / (59 - 15), 0.015, 1) * 100;
    fill.style.width = `${pct}%`;
    const tStatus = temperatureStatus(tempC);
    fill.style.background = tStatus.color;
  }
  const card = document.getElementById("side-device");
  if (card) card.dataset.tone = status.tone;
}

// ---------------------------------------------------------------------------
// Routing & views
// ---------------------------------------------------------------------------

function mountRoute(route) {
  if (!store.state) return;
  if (currentView) {
    try {
      currentView.destroy?.();
    } catch (err) {
      console.error("View cleanup failed", err);
    }
  }
  currentRoute = route;
  store.route = route;
  updateActiveNav(route);
  const View = VIEWS[route] || OverviewView;
  content.innerHTML = "";
  content.scrollTop = 0;
  try {
    currentView = new View(content);
    currentView.mount();
  } catch (err) {
    console.error(err);
    content.innerHTML = `<div class="boot-screen"><div class="boot-title">Something went wrong</div><div class="boot-sub">${escapeHtml(err.message || String(err))}</div><button class="btn btn-primary" id="view-retry">Reload</button></div>`;
    document.getElementById("view-retry")?.addEventListener("click", () => window.location.reload());
  }
}

function handleRouteChange() {
  const route = routeFromHash();
  if (route !== currentRoute) mountRoute(route);
}

// ---------------------------------------------------------------------------
// SSE & state refresh
// ---------------------------------------------------------------------------

function scheduleStateRefresh() {
  if (refreshTimer) return;
  refreshTimer = setTimeout(async () => {
    refreshTimer = null;
    try {
      await refreshState();
    } catch (err) {
      if (err.code === "network" || err.status === 0) store.connected = false;
      updateChrome();
    }
  }, 80);
}

function connectEvents() {
  if (eventSource) {
    try {
      eventSource.close();
    } catch (_err) {
      // ignore
    }
  }
  const es = new EventSource("/api/events");
  eventSource = es;
  es.onopen = () => {
    store.connected = true;
    store.everConnected = true;
    updateChrome();
  };
  es.addEventListener("hello", () => {
    store.connected = true;
    updateChrome();
    scheduleStateRefresh();
  });
  es.addEventListener("readings", (event) => {
    try {
      const message = JSON.parse(event.data);
      applyReadingMessage(message);
    } catch (err) {
      console.error("Bad readings event", err);
    }
  });
  es.addEventListener("state", () => {
    scheduleStateRefresh();
  });
  es.addEventListener("shutdown", () => {
    store.connected = false;
    updateChrome();
  });
  es.onerror = () => {
    store.connected = false;
    updateChrome();
  };
}

// ---------------------------------------------------------------------------
// Boot
// ---------------------------------------------------------------------------

function showBootError(err) {
  const sub = document.getElementById("boot-sub");
  const screen = document.getElementById("boot-screen");
  if (!screen) return;
  const unauthorized = err?.status === 401 || err?.status === 403;
  screen.innerHTML = `
    <div class="boot-error-icon">${icon("alert", 26)}</div>
    <div class="boot-title">${unauthorized ? "Session expired" : "Cannot reach the background service"}</div>
    <div class="boot-sub">${
      unauthorized
        ? "Open LUMonitor again from its launcher or the URL printed by the app."
        : escapeHtml(err?.message || "The local LUMonitor service is not responding.")
    }</div>
    <button class="btn btn-primary" id="boot-retry" type="button">${icon("refresh", 15)}<span>Try again</span></button>
  `;
  document.getElementById("boot-retry")?.addEventListener("click", () => window.location.reload());
}

async function boot() {
  if (booted) return;
  booted = true;
  const bootMark = document.getElementById("boot-mark");
  if (bootMark) bootMark.innerHTML = logoMark(56);
  renderTitlebar();
  renderSidebar();

  onState((state) => {
    sendDesktopSetting("closeToTray", Boolean(state.settings?.closeToTray));
    updateChrome();
    if (currentView?.onState) currentView.onState(state);
    else updateChrome();
  });
  onReading((reading) => {
    updateChrome();
    if (currentView?.onReading) currentView.onReading(reading);
  });

  window.addEventListener("hashchange", handleRouteChange);
  if (store.desktop && window.lumonitorAPI?.onNavigate) {
    window.lumonitorAPI.onNavigate((route) => {
      navigate(route);
      if (route === store.route) content.scrollTo({ top: 0, behavior: "smooth" });
    });
  }

  try {
    await refreshState();
  } catch (err) {
    appRoot.classList.remove("is-booting");
    showBootError(err);
    return;
  }

  if (!window.location.hash) {
    try {
      history.replaceState(null, "", "#/overview");
    } catch (_err) {
      window.location.hash = "#/overview";
    }
  }
  store.route = routeFromHash();
  appRoot.classList.remove("is-booting");
  appRoot.classList.add("is-ready");
  updateChrome();
  mountRoute(store.route);
  connectEvents();

  // Lightweight periodic chrome refresh (relative timestamps, reconnection hint).
  setInterval(() => {
    if (!store.connected) updateChrome();
  }, 2000);
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", boot);
} else {
  boot();
}
