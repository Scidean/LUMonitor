// Shared client-side store and simple pub/sub for state + live readings.

import { getState } from "./api.js";

export const ROUTES = ["overview", "cooling", "lcd", "settings"];

export const store = {
  state: null,
  readings: null,
  history: [],
  runtime: {
    lcd: {},
    device: {},
  },
  connected: false,
  everConnected: false,
  lastTick: 0,
  desktop: Boolean(window.lumonitorAPI && window.lumonitorAPI.isDesktop),
  route: "overview",
};

const stateListeners = new Set();
const readingListeners = new Set();

export function onState(listener) {
  stateListeners.add(listener);
  return () => stateListeners.delete(listener);
}

export function onReading(listener) {
  readingListeners.add(listener);
  return () => readingListeners.delete(listener);
}

export function routeFromHash() {
  const raw = (window.location.hash || "").replace(/^#\/?/, "").split("?")[0];
  return ROUTES.includes(raw) ? raw : "overview";
}

export function navigate(route) {
  if (!ROUTES.includes(route)) route = "overview";
  const target = `#/${route}`;
  if (window.location.hash !== target) {
    window.location.hash = target;
  } else if (store.route !== route) {
    window.dispatchEvent(new HashChangeEvent("hashchange"));
  }
}

export async function refreshState() {
  const state = await getState();
  applyState(state);
  return state;
}

export function applyState(state) {
  if (!state || typeof state !== "object") return;
  const history = Array.isArray(state.history) ? state.history : [];
  store.state = state;
  store.readings = state.readings || null;
  store.history = history.map((p) => (Array.isArray(p) ? p.slice(0, 4) : p));
  store.runtime.lcd = { ...(state.lcd || {}) };
  store.runtime.device = { ...(state.device || {}) };
  store.lastTick = Date.now();
  for (const listener of stateListeners) {
    try {
      listener(state);
    } catch (err) {
      console.error("State listener failed", err);
    }
  }
}

export function applyReadingMessage(message) {
  if (!message) return;
  const state = store.state;
  if (state) {
    if (message.readings) {
      store.readings = message.readings;
      state.readings = message.readings;
    }
    if (message.device) {
      state.device = { ...state.device, ...message.device };
      store.runtime.device = { ...state.device };
    }
    if (message.lcd) {
      store.runtime.lcd = { ...store.runtime.lcd, ...message.lcd };
      state.lcd = {
        ...state.lcd,
        activeTitle: message.lcd.activeTitle ?? state.lcd?.activeTitle,
        lastUploadTs: message.lcd.lastUploadTs ?? state.lcd?.lastUploadTs,
        uploadCount: message.lcd.uploadCount ?? state.lcd?.uploadCount,
        lastError: message.lcd.lastError ?? null,
        uploading: message.lcd.uploading ?? false,
      };
    }
  }
  if (Array.isArray(message.point)) {
    const point = message.point.slice(0, 4);
    const hist = store.history;
    const last = hist[hist.length - 1];
    if (!last || point[0] > last[0] + 0.05) hist.push(point);
    else if (point[0] >= last[0]) hist[hist.length - 1] = point;
    if (hist.length > 1300) hist.splice(0, hist.length - 1300);
  }
  store.lastTick = Date.now();
  for (const listener of readingListeners) {
    try {
      listener(message.readings || store.readings, message);
    } catch (err) {
      console.error("Reading listener failed", err);
    }
  }
}

export function selectedLiveConfig(state = store.state) {
  const lcd = state?.lcd || {};
  const live = lcd.live || {};
  return {
    template: live.template || "thermal",
    accent: live.accent || "#22d3ee",
    refreshInterval: live.refreshInterval || 3,
  };
}

export function activeAsset(state = store.state) {
  const lcd = state?.lcd || {};
  if (!lcd.assetId) return null;
  return (state.assets || []).find((a) => a.id === lcd.assetId) || null;
}

export function sendDesktopSetting(key, value) {
  if (!store.desktop || !window.lumonitorAPI) return;
  if (key === "closeToTray") window.lumonitorAPI.setCloseToTray(Boolean(value));
  if (key === "title") window.lumonitorAPI.setTitle?.(String(value));
}
