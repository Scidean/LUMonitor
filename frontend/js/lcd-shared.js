// Shared helpers for LCD previews and active-screen descriptions.

import { activeAsset } from "./store.js";
import { escapeHtml, temperatureStatus, unitSymbol } from "./utils.js";

export function nativeLcdHTML(tempC, unit = "c") {
  const status = temperatureStatus(tempC);
  const pct = tempC === null || tempC === undefined ? 0 : Math.max(0.012, Math.min(1, (tempC - 15) / 44));
  const num = tempC === null || tempC === undefined ? "--.-" : (unit === "f" ? tempC * 9 / 5 + 32 : tempC).toFixed(1);
  return `
    <div class="native-lcd" style="--status:${status.color}">
      <svg class="native-ring" viewBox="0 0 320 320" aria-hidden="true">
        <circle cx="160" cy="150" r="116" pathLength="100" class="native-ring-track" transform="rotate(135 160 150)"/>
        <circle cx="160" cy="150" r="116" pathLength="100" class="native-ring-value" transform="rotate(135 160 150)" stroke-dasharray="${(75 * pct).toFixed(2)} 100"/>
      </svg>
      <div class="native-kicker">LIQUID TEMP · ${unitSymbol(unit)}</div>
      <div class="native-temp">${num}</div>
      <div class="native-pill"><i></i><span>${status.label.toUpperCase()}</span></div>
      <div class="native-foot">FIRMWARE RENDERED</div>
    </div>`;
}

export function lcdIsKnown(state) {
  if (!state) return false;
  if (state.demo) return true;
  const d = state.device || {};
  return Boolean(d.found && d.connected && d.access === "ready" && state.lcd?.configured);
}

export function activeScreenInfo(state) {
  const lcd = state?.lcd || {};
  const mode = lcd.mode || "liquid";
  if (!lcdIsKnown(state)) {
    return {
      kind: "unknown",
      title: "Display unavailable",
      subtitle: "Grant hardware access to control the LCD",
      description:
        "Liquid telemetry is visible, but LUMonitor needs the one-time udev permission before it can see or change what is on the LCD.",
    };
  }
  if (mode === "liquid") {
    return {
      kind: "liquid",
      title: "Liquid Temperature",
      subtitle: "Firmware-rendered · always live",
      description: "The cooler draws its own liquid temperature screen, so it keeps updating even if the app is closed.",
    };
  }
  if (mode === "live") {
    const live = lcd.live || {};
    const isCustom = live.template === "custom";
    const tpl = (state.liveTemplates || []).find((t) => t.id === live.template) || { name: "Live Widget", description: "" };
    return {
      kind: "live",
      title: isCustom ? `${live.widgetName || "Custom widget"} · Live` : `${tpl.name} · Live`,
      subtitle: `Auto-refreshes every ${live.refreshInterval || 3}s`,
      description: isCustom
        ? `Your own custom layout, rendered on this PC and pushed to the ${state.device?.shape === "square" ? "square" : state.device?.shape === "rect" ? "rectangular" : "round"} LCD.`
        : tpl.description || "A live widget rendered on your PC and pushed to the LCD.",
      template: live.template || "thermal",
      accent: live.accent || "#22d3ee",
      custom: isCustom ? live.custom || null : null,
    };
  }
  if (mode === "builtin") {
    const item = (state.library || []).find((i) => i.id === lcd.builtinId);
    return {
      kind: "builtin",
      title: item?.name || "Backdrop",
      subtitle: "Built-in backdrop · static",
      description: item?.description || "One of LUMonitor's procedural backdrops.",
      url: `/api/library/${encodeURIComponent(lcd.builtinId || "aurora")}.png`,
    };
  }
  const asset = activeAsset(state);
  if (asset) {
    return {
      kind: asset.kind,
      title: asset.name,
      subtitle: asset.kind === "gif" ? "Animated GIF · loops on the cooler" : "Custom image · static",
      description: asset.kind === "gif" ? "The cooler plays this GIF by itself, directly from its LCD memory." : "Uploaded from your computer and stored on the cooler.",
      url: asset.url,
      assetId: asset.id,
    };
  }
  return {
    kind: "empty",
    title: mode === "gif" ? "Animated GIF" : "Custom Image",
    subtitle: "Saved screen missing",
    description: "The saved screen file could not be found. Choose a new source to apply.",
  };
}

export function miniLcdHTML(info, state) {
  const lcd = state?.lcd || {};
  if (info.kind === "unknown") {
    return `<div class="mini-lcd-empty"><span class="mini-lcd-lock">${escapeHtml("Access needed")}</span></div>`;
  }
  const orientation = Number(lcd.orientation || 0);
  const brightness = Number(lcd.brightness ?? 70);
  const filter = `brightness(${(0.35 + 0.65 * brightness / 100).toFixed(2)})`;
  const temp = state?.readings?.liquid_temp_c;
  if (info.kind === "liquid") {
    return `<div class="mini-lcd-content" style="transform:rotate(${orientation}deg);filter:${filter}">${nativeLcdHTML(temp, state?.settings?.unit || "c")}</div>`;
  }
  if (info.kind === "live") {
    return `<div class="mini-lcd-content" style="transform:rotate(${orientation}deg);filter:${filter}">
      <img class="mini-lcd-live" alt="${escapeHtml(info.title)} preview" data-mini-live="${escapeHtml(info.template)}" data-mini-accent="${escapeHtml(info.accent)}" />
    </div>`;
  }
  if (info.url) {
    return `<div class="mini-lcd-content" style="transform:rotate(${orientation}deg);filter:${filter}">
      <img class="mini-lcd-img" alt="${escapeHtml(info.title)}" src="${escapeHtml(info.url)}" />
    </div>`;
  }
  return `<div class="mini-lcd-empty">No preview</div>`;
}
