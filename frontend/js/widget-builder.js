// Visual builder for user-composed LCD widgets (round, square or rectangular).
// The preview image is rendered by the same backend code that drives the LCD,
// so what you see here is exactly what the cooler will draw.

import { api, apiBlob } from "./api.js";
import { brightenHex, isHexColor, openColorPicker } from "./color-picker.js";
import { icon } from "./icons.js";
import { applyState, store } from "./store.js";
import { openModal, toast } from "./ui.js";
import { clamp, deepClone, debounce, escapeHtml, fileToDataUrl, unitSymbol } from "./utils.js";

const TYPE_META = {
  metric: { name: "Metric", icon: "activity", hint: "Readout" },
  text: { name: "Text", icon: "type", hint: "Label" },
  ring: { name: "Ring gauge", icon: "pump", hint: "Arc gauge" },
  bar: { name: "Bar", icon: "bar", hint: "Progress" },
  panel: { name: "Panel", icon: "square", hint: "Card" },
};

const WEIGHTS = [
  { value: "regular", label: "Regular" },
  { value: "medium", label: "Medium" },
  { value: "bold", label: "Bold" },
  { value: "light", label: "Light" },
];

const NUMERIC_PROPS = new Set([
  "x", "y", "width", "height", "radius", "fillOpacity", "borderOpacity", "borderWidth",
  "thickness", "min", "max", "size", "tracking", "labelSize", "decimals",
]);

// Snapping grids are derived from the logical canvas dimensions:
// quarter lines by default, every 8th while Ctrl is held.
const SNAP_TOLERANCE = 5.5;
const HISTORY_LIMIT = 80;
const COALESCE_MS = 900;

function snapGuidesFor(length) {
  const coarse = [1, 2, 3].map((k) => Math.round((length * k) / 4));
  const fine = Array.from({ length: 7 }, (_, i) => Math.round((length * (i + 1)) / 8));
  const all = Array.from(new Set([...coarse, ...fine])).sort((a, b) => a - b);
  return { coarse, fine, all };
}

function uid(prefix = "el") {
  return `${prefix}-${Math.random().toString(36).slice(2, 9)}`;
}

function numText(value) {
  const n = Number(value);
  if (!Number.isFinite(n)) return "0";
  return Number.isInteger(n) ? String(n) : String(Math.round(n * 100) / 100);
}

export function makeStarterLayout(accent = "#22d3ee", unit = "c", deviceLabel = "LUMonitor", logicalW = 320, logicalH = 320) {
  const sym = unit === "f" ? "°F" : "°C";
  const label = String(deviceLabel || "LUMonitor").toUpperCase().slice(0, 28);
  if (logicalW > logicalH) {
    return {
      background: "obsidian",
      backgroundStyle: "gradient",
      backgroundColor: "#0b111f",
      backgroundBright: "#1f3b66",
      backgroundImage: null,
      elements: [
        { id: "ring", type: "ring", sensor: "liquid_temp", x: 88, y: logicalH / 2, radius: 74, thickness: 9, min: 15, max: 60, colorMode: "accent", color: accent, showTrack: true },
        { id: "brand", type: "text", text: label, x: 218, y: 32, size: 10.5, weight: "bold", color: "#e3eaf6", tracking: 1.4, font: "noto-sans" },
        { id: "temp-label", type: "text", text: `LIQUID TEMP · ${sym}`, x: 218, y: 56, size: 9.5, weight: "medium", color: accent, tracking: 1.2, font: "noto-sans" },
        { id: "temp", type: "metric", sensor: "liquid_temp", label: "LIQUID TEMP", showLabel: false, labelSize: 10, labelColor: "#93a1b9", labelFont: "noto-sans", x: 218, y: 98, size: 48, color: "#f4f7fc", font: "noto-sans", weight: "bold", decimals: 1, showUnit: false, prefix: "", suffix: "" },
        { id: "pump", type: "metric", sensor: "pump_rpm", label: "PUMP", showLabel: true, labelSize: 8.5, labelColor: "#7f90a8", labelFont: "noto-sans", x: 178, y: 156, size: 11, color: "#f4f7fc", font: "noto-sans", weight: "bold", decimals: 0, showUnit: true, prefix: "", suffix: "" },
        { id: "fan", type: "metric", sensor: "fan_rpm", label: "FAN", showLabel: true, labelSize: 8.5, labelColor: "#7f90a8", labelFont: "noto-sans", x: 258, y: 156, size: 11, color: "#f4f7fc", font: "noto-sans", weight: "bold", decimals: 0, showUnit: true, prefix: "", suffix: "" },
        { id: "cpu", type: "metric", sensor: "cpu_temp", label: "CPU", showLabel: true, labelSize: 8.5, labelColor: "#7f90a8", labelFont: "noto-sans", x: 218, y: 204, size: 12, color: "#f4f7fc", font: "noto-sans", weight: "bold", decimals: 0, showUnit: true, prefix: "", suffix: "" },
      ],
    };
  }
  return {
    background: "obsidian",
    backgroundStyle: "gradient",
    backgroundColor: "#0b111f",
    backgroundBright: "#1f3b66",
    backgroundImage: null,
    elements: [
      { id: "ring", type: "ring", sensor: "liquid_temp", x: 160, y: 142, radius: 96, thickness: 10, min: 15, max: 60, colorMode: "accent", color: accent, showTrack: true },
      { id: "brand", type: "text", text: label, x: 160, y: 50, size: 11, weight: "bold", color: "#e3eaf6", tracking: 1.7, font: "noto-sans" },
      { id: "temp-label", type: "text", text: `LIQUID TEMP · ${sym}`, x: 160, y: 98, size: 10, weight: "medium", color: accent, tracking: 1.4, font: "noto-sans" },
      { id: "temp", type: "metric", sensor: "liquid_temp", label: "LIQUID TEMP", showLabel: false, labelSize: 10, labelColor: "#93a1b9", labelFont: "noto-sans", x: 160, y: 142, size: 78, color: "#f4f7fc", font: "noto-sans", weight: "bold", decimals: 1, showUnit: false, prefix: "", suffix: "" },
      { id: "cpu", type: "metric", sensor: "cpu_temp", label: "CPU", showLabel: true, labelSize: 9, labelColor: "#8493ac", labelFont: "noto-sans", x: 108, y: 252, size: 21, color: "#f4f7fc", font: "noto-sans", weight: "bold", decimals: 0, showUnit: true, prefix: "", suffix: "" },
      { id: "gpu", type: "metric", sensor: "gpu_temp", label: "GPU", showLabel: true, labelSize: 9, labelColor: "#8493ac", labelFont: "noto-sans", x: 212, y: 252, size: 21, color: "#f4f7fc", font: "noto-sans", weight: "bold", decimals: 0, showUnit: true, prefix: "", suffix: "" },
    ],
  };
}

export async function openWidgetBuilder({ widget = null, accent, unit, refreshInterval = 3 } = {}) {
  const state = store.state;
  if (!state) return null;
  const sensors = state.customSensors || [];
  const backgrounds = state.widgetBackgrounds || [{ id: "obsidian", name: "Obsidian", top: "#070a13", bottom: "#0b111f" }];
  const fontList = state.customFonts && state.customFonts.length ? state.customFonts : [{ id: "noto-sans", name: "Noto Sans (bundled)" }];
  const maxElements = state.limits?.maxWidgetElements || 28;
  const accentNow = accent || state.lcd?.live?.accent || "#22d3ee";
  const unitNow = unit || state.settings?.unit || "c";
  const intervalNow = Number(refreshInterval) || 3;
  const device = state.device || {};
  const shape = device.shape === "square" ? "square" : device.shape === "rect" ? "rect" : "circle";
  const isSquare = shape === "square";
  const isRect = shape === "rect";
  const shapeWord = isRect ? "rectangular" : isSquare ? "square" : "round";
  const resolution = Array.isArray(device.resolution) && device.resolution.length === 2 ? device.resolution : (state.limits?.resolution || [320, 320]);
  let logicalW = 320;
  let logicalH = 320;
  if (Array.isArray(device.logicalSize) && device.logicalSize.length === 2) {
    [logicalW, logicalH] = device.logicalSize;
  } else if (resolution[0] >= resolution[1]) {
    logicalH = Math.max(1, Math.round((320 * resolution[1]) / resolution[0]));
  } else {
    logicalW = Math.max(1, Math.round((320 * resolution[0]) / resolution[1]));
  }
  const aspectCss = `${resolution[0]} / ${resolution[1]}`;
  const snapGuidesX = snapGuidesFor(logicalW);
  const snapGuidesY = snapGuidesFor(logicalH);
  const deviceShort = device.shortModel || device.model || "COOLER";
  const deviceLabel = `MY ${String(deviceShort).toUpperCase()}`;

  const sensorById = (id) => sensors.find((s) => s.id === id) || sensors[0] || { id: "liquid_temp", name: "Liquid temperature", short: "Liquid temp", unit_kind: "temp", decimals: 1, default_min: 15, default_max: 60 };
  const useF = unitNow === "f";

  let widgetId = widget?.id || null;
  const draft = {
    name: widget?.name || "My widget",
    layout: widget?.layout ? deepClone(widget.layout) : makeStarterLayout(accentNow, unitNow, deviceLabel, logicalW, logicalH),
  };
  if (!Array.isArray(draft.layout.elements)) draft.layout.elements = [];
  for (const el of draft.layout.elements) {
    el.x = clamp(Number(el.x) || 0, 0, logicalW);
    el.y = clamp(Number(el.y) || 0, 0, logicalH);
  }
  if (draft.layout.background !== "custom" && !backgrounds.some((b) => b.id === draft.layout.background)) draft.layout.background = "obsidian";
  if (!["solid", "gradient", "glow"].includes(draft.layout.backgroundStyle)) draft.layout.backgroundStyle = "gradient";
  if (!isHexColor(draft.layout.backgroundColor)) draft.layout.backgroundColor = "#0b111f";
  if (!isHexColor(draft.layout.backgroundBright)) draft.layout.backgroundBright = "#1f3b66";
  if (draft.layout.backgroundImage === undefined) draft.layout.backgroundImage = null;

  let selectedId = null;
  let closed = false;
  let modal = null;
  let stage = null;
  let overlay = null;
  let previewImg = null;
  let previewSeq = 0;
  let previewUrl = null;
  let dragState = null;

  // Undo / redo history. Each entry is a snapshot of the whole draft
  // (name + layout) after a change; history[0] is the state when the builder opened.
  let historyEntries = [];
  let historyIndex = -1;
  let coalesceKey = null;
  let coalesceAt = 0;
  let coalesceOpen = false;
  let docKeyHandler = null;

  // Pick a useful initial selection.
  const initial = draft.layout.elements.find((el) => el.id === "temp")
    || draft.layout.elements.find((el) => el.type === "metric")
    || draft.layout.elements[draft.layout.elements.length - 1];
  selectedId = initial?.id || null;

  // ------------------------------------------------------------------
  // Helpers
  // ------------------------------------------------------------------

  const elements = () => draft.layout.elements;
  const selected = () => elements().find((el) => el.id === selectedId) || null;

  function elementName(el) {
    if (!el) return "";
    if (el.type === "panel") return "Panel";
    if (el.type === "text") return `Text · ${String(el.text || "Empty").slice(0, 16)}`;
    const sensor = sensorById(el.sensor);
    if (el.type === "bar") return `Bar · ${el.label || sensor.short}`;
    return `${TYPE_META[el.type].name} · ${sensor.short}`;
  }

  function boundUnit(sensor) {
    if (sensor.unit_kind === "temp") return unitSymbol(unitNow);
    if (sensor.unit_kind === "rpm") return "rpm";
    if (sensor.unit_kind === "percent") return "%";
    return "";
  }

  function boundToDisplay(sensor, value) {
    if (sensor.unit_kind === "temp" && useF) {
      return Math.round(((Number(value) * 9) / 5 + 32) * 10) / 10;
    }
    return Number(value);
  }

  function boundFromDisplay(sensor, value) {
    if (sensor.unit_kind === "temp" && useF) {
      return Math.round((((Number(value) - 32) * 5) / 9) * 10) / 10;
    }
    return Number(value);
  }

  function makeElement(type) {
    const sensor = sensorById("liquid_temp");
    const cx = Math.round(logicalW / 2);
    const cy = Math.round(logicalH / 2);
    const base = { id: uid(type), type };
    if (type === "panel") {
      return { ...base, x: cx, y: cy, width: Math.min(200, logicalW - 40), height: Math.min(80, logicalH - 40), radius: 16, fill: "#0b1322", fillOpacity: 0.72, border: "#ffffff", borderOpacity: 0.14, borderWidth: 1 };
    }
    if (type === "ring") {
      return { ...base, sensor: "liquid_temp", x: cx, y: Math.min(142, Math.round(logicalH * 0.46)), radius: Math.min(78, Math.round(logicalH * 0.32)), thickness: 9, min: sensor.default_min, max: sensor.default_max, colorMode: "accent", color: accentNow, showTrack: true };
    }
    if (type === "bar") {
      return { ...base, sensor: "liquid_temp", x: cx, y: Math.min(210, Math.round(logicalH * 0.68)), width: Math.min(170, logicalW - 40), height: 6, min: sensor.default_min, max: sensor.default_max, colorMode: "accent", color: accentNow, label: "COOLANT", showLabel: true, showValue: false, font: "noto-sans", labelFont: "noto-sans" };
    }
    if (type === "text") {
      return { ...base, text: "NEW TEXT", x: cx, y: Math.min(76, Math.round(logicalH * 0.24)), size: 16, color: "#eef2fa", weight: "bold", tracking: 1.4, font: "noto-sans" };
    }
    return { ...base, sensor: "liquid_temp", label: sensor.short.toUpperCase(), showLabel: true, labelSize: 10, labelColor: "#93a1b9", labelFont: "noto-sans", x: cx, y: Math.min(176, Math.round(logicalH * 0.6)), size: 36, color: "#f4f7fc", font: "noto-sans", weight: "bold", decimals: sensor.decimals, showUnit: true, prefix: "", suffix: "" };
  }

  // ------------------------------------------------------------------
  // Undo / redo history
  // ------------------------------------------------------------------

  function snapshotDraft() {
    return { name: draft.name, layout: deepClone(draft.layout) };
  }

  function updateHistoryButtons() {
    if (!modal) return;
    const undoBtn = modal.querySelector("#wb-undo");
    const redoBtn = modal.querySelector("#wb-redo");
    if (undoBtn) {
      undoBtn.disabled = historyIndex <= 0;
      undoBtn.title = historyIndex > 0 ? `Undo (Ctrl+Z) · ${historyIndex} step${historyIndex === 1 ? "" : "s"}` : "Nothing to undo";
    }
    if (redoBtn) {
      const redoCount = historyEntries.length - 1 - historyIndex;
      redoBtn.disabled = redoCount <= 0;
      redoBtn.title = redoCount > 0 ? `Redo (Ctrl+Shift+Z) · ${redoCount} step${redoCount === 1 ? "" : "s"}` : "Nothing to redo";
    }
  }

  function resetHistory() {
    historyEntries = [snapshotDraft()];
    historyIndex = 0;
    coalesceKey = null;
    coalesceAt = 0;
    coalesceOpen = false;
    updateHistoryButtons();
  }

  /**
   * Record the current draft after a mutation.
   * `key` enables coalescing: consecutive changes with the same key (typing,
   * dragging a slider, or an open drag gesture) become one undo step.
   */
  function recordHistory(key = null, { open = false } = {}) {
    const now = performance.now();
    const snap = snapshotDraft();
    if (key && coalesceKey === key && (coalesceOpen || now - coalesceAt < COALESCE_MS)) {
      // Update the current step in place (historyIndex is necessarily the tip).
      historyEntries[historyIndex] = snap;
      coalesceAt = now;
      coalesceOpen = open;
    } else {
      historyEntries = historyEntries.slice(0, historyIndex + 1);
      historyEntries.push(snap);
      if (historyEntries.length > HISTORY_LIMIT + 1) historyEntries.shift();
      historyIndex = historyEntries.length - 1;
      coalesceKey = key;
      coalesceAt = now;
      coalesceOpen = open;
    }
    updateHistoryButtons();
  }

  function restoreSnapshot(snap) {
    draft.name = snap.name;
    draft.layout = deepClone(snap.layout);
    if (!selectedId || !elements().some((el) => el.id === selectedId)) {
      const pick = elements().find((el) => el.type === "metric") || elements()[elements().length - 1];
      selectedId = pick?.id || null;
    }
    const nameInput = modal?.querySelector("#wb-name");
    if (nameInput) nameInput.value = draft.name;
    renderBackgrounds();
    renderLayers();
    renderOverlay();
    renderInspector();
    renderPreview();
  }

  function undo() {
    if (historyIndex <= 0) return false;
    historyIndex -= 1;
    coalesceKey = null;
    coalesceAt = 0;
    coalesceOpen = false;
    restoreSnapshot(historyEntries[historyIndex]);
    updateHistoryButtons();
    return true;
  }

  function redo() {
    if (historyIndex >= historyEntries.length - 1) return false;
    historyIndex += 1;
    coalesceKey = null;
    coalesceAt = 0;
    coalesceOpen = false;
    restoreSnapshot(historyEntries[historyIndex]);
    updateHistoryButtons();
    return true;
  }

  // ------------------------------------------------------------------
  // Form controls
  // ------------------------------------------------------------------

  function rangeControl(label, prop, value, min, max, step = 1, suffix = "") {
    const v = clamp(Number(value), min, max);
    const pct = max > min ? ((v - min) / (max - min)) * 100 : 0;
    return `
      <label class="wb-field">
        <span class="wb-range-head"><span>${label}</span><output data-out="${prop}">${numText(v)}${suffix}</output></span>
        <input class="range range-sm" type="range" data-prop="${prop}" data-suffix="${escapeHtml(suffix)}" min="${min}" max="${max}" step="${step}" value="${v}" style="--fill:${pct}%" />
      </label>`;
  }

  function numberControl(label, prop, value, { min = -9999, max = 9999, step = 1, suffix = "" } = {}) {
    return `
      <label class="wb-field wb-num-field">
        <span>${label}</span>
        <span class="wb-num-wrap">
          <input type="number" data-prop="${prop}" value="${numText(value)}" min="${min}" max="${max}" step="${step}" />
          ${suffix ? `<em>${escapeHtml(suffix)}</em>` : ""}
        </span>
      </label>`;
  }

  function textControl(label, prop, value, maxlength = 48, placeholder = "") {
    return `
      <label class="wb-field">
        <span>${label}</span>
        <input class="text-input" type="text" data-prop="${prop}" value="${escapeHtml(value ?? "")}" maxlength="${maxlength}" placeholder="${escapeHtml(placeholder)}" autocomplete="off" spellcheck="false" />
      </label>`;
  }

  function selectControl(label, prop, value, options) {
    return `
      <label class="wb-field">
        <span>${label}</span>
        <select class="wb-select" data-prop="${prop}">
          ${options.map((o) => `<option value="${escapeHtml(o.value)}" ${o.value === value ? "selected" : ""}>${escapeHtml(o.label)}</option>`).join("")}
        </select>
      </label>`;
  }

  function fontOptions() {
    return fontList.map((f) => ({ value: f.id, label: f.name }));
  }

  function fontControl(label, prop, value) {
    const valid = fontList.some((f) => f.id === value) ? value : "noto-sans";
    return selectControl(label, prop, valid, fontOptions());
  }

  function colorTriggerHTML(prop, value, { attr = "data-open-color" } = {}) {
    const safe = isHexColor(String(value)) ? String(value) : "#ffffff";
    return `<button type="button" class="wb-color-trigger" ${attr}="${escapeHtml(prop)}" title="Change color" aria-label="Change color, currently ${safe}"><i class="wb-color-dot" style="background:${safe}"></i><code data-color-for="${escapeHtml(prop)}">${safe}</code><span class="wb-color-edit">${icon("edit", 12)}</span></button>`;
  }

  function colorControl(label, prop, value) {
    return `
      <div class="wb-field wb-color-field">
        <span>${label}</span>
        <span class="wb-color-control">${colorTriggerHTML(prop, value)}</span>
      </div>`;
  }

  function checkControl(label, prop, value) {
    return `<label class="wb-check"><input type="checkbox" data-prop="${prop}" ${value ? "checked" : ""} /><span>${label}</span></label>`;
  }

  function sensorControl(el) {
    return selectControl(
      "Sensor",
      "sensor",
      el.sensor,
      sensors.map((s) => ({ value: s.id, label: s.name }))
    );
  }

  function boundsControls(el) {
    const sensor = sensorById(el.sensor);
    const unit = boundUnit(sensor);
    const suffix = unit ? unit : "";
    return `
      <div class="wb-grid-2">
        ${numberControl(sensor.unit_kind === "temp" && useF ? "Min (°F)" : `Min${unit ? ` (${unit})` : ""}`, "min", boundToDisplay(sensor, el.min), { step: 1 })}
        ${numberControl(sensor.unit_kind === "temp" && useF ? "Max (°F)" : `Max${unit ? ` (${unit})` : ""}`, "max", boundToDisplay(sensor, el.max), { step: 1 })}
      </div>`;
  }

  function colorModeControls(el) {
    const accent = el.colorMode === "accent";
    return `
      <div class="wb-field">
        <span>Color</span>
        <div class="wb-mode-row">
          <div class="wb-seg" role="group" aria-label="Color source">
            <button type="button" data-set-mode="colorMode" data-value="accent" class="${accent ? "is-active" : ""}">Accent</button>
            <button type="button" data-set-mode="colorMode" data-value="custom" class="${!accent ? "is-active" : ""}">Custom</button>
          </div>
          ${
            accent
              ? `<span class="wb-accent-note"><i style="background:${escapeHtml(accentNow)}"></i>${escapeHtml(accentNow)}</span>`
              : `<span class="wb-color-inline">${colorTriggerHTML("color", el.color || accentNow)}</span>`
          }
        </div>
      </div>`;
  }

  // ------------------------------------------------------------------
  // Builder rendering
  // ------------------------------------------------------------------

  function renderBackgroundControls() {
    const host = modal?.querySelector("#wb-bg-panel");
    if (!host) return;
    const bgImage = draft.layout.backgroundImage;
    const isCustom = draft.layout.background === "custom";
    if (!bgImage && !isCustom) {
      host.hidden = true;
      host.innerHTML = "";
      return;
    }
    host.hidden = false;
    if (bgImage) {
      const kindLabel = bgImage.kind === "gif" ? "GIF background" : "Image background";
      const dim = clamp(Number(bgImage.dim ?? 0.35), 0, 0.85);
      host.innerHTML = `
        <div class="wb-bg-panel-row">
          <div class="wb-bg-file-info">
            <span class="wb-bg-file-icon">${icon(bgImage.kind === "gif" ? "film" : "image", 16)}</span>
            <div>
              <strong title="${escapeHtml(bgImage.name || "Background image")}">${escapeHtml(bgImage.name || "Background image")}</strong>
              <small>${kindLabel} · drawn behind your widgets</small>
            </div>
          </div>
          <div class="wb-bg-file-actions">
            <label class="wb-bg-dim">
              <span>Dim</span>
              <input class="range range-sm" type="range" min="0" max="0.85" step="0.05" value="${dim}" data-bg-dim style="--fill:${Math.round((dim / 0.85) * 100)}%" aria-label="Background image dimming" />
              <output data-bg-dim-out>${Math.round(dim * 100)}%</output>
            </label>
            <button type="button" class="btn btn-secondary btn-sm" data-bg-image-replace>${icon("upload", 13)}<span>Replace</span></button>
            <button type="button" class="btn btn-secondary btn-sm danger-hover" data-bg-image-remove>${icon("trash", 13)}<span>Remove</span></button>
          </div>
        </div>`;
      return;
    }
    const style = ["solid", "gradient", "glow"].includes(draft.layout.backgroundStyle)
      ? draft.layout.backgroundStyle
      : "gradient";
    const base = isHexColor(draft.layout.backgroundColor) ? draft.layout.backgroundColor : "#0b111f";
    const bright = isHexColor(draft.layout.backgroundBright)
      ? draft.layout.backgroundBright
      : brightenHex(base);
    const hint =
      style === "solid"
        ? "A flat, single color behind your widgets."
        : style === "gradient"
          ? "Fades from the base color to the brighter color, top to bottom."
          : "A solid base color with a soft glow in the brighter color.";
    host.innerHTML = `
      <div class="wb-bg-panel-row wb-bg-custom-row">
        <div class="wb-bg-style-field">
          <span class="field-label">Custom background</span>
          <div class="wb-seg" role="group" aria-label="Custom background style">
            <button type="button" data-bg-style="solid" class="${style === "solid" ? "is-active" : ""}" title="Flat single color">Solid</button>
            <button type="button" data-bg-style="gradient" class="${style === "gradient" ? "is-active" : ""}" title="Blend into the brighter color">Gradient</button>
            <button type="button" data-bg-style="glow" class="${style === "glow" ? "is-active" : ""}" title="Base color with a brighter glow">Glow</button>
          </div>
        </div>
        <div class="wb-bg-colors">
          <div class="wb-bg-color-item">
            <span class="field-label">${style === "solid" ? "Background color" : "Base color"}</span>
            <span class="wb-color-control">${colorTriggerHTML("backgroundColor", base, { attr: "data-open-bg-color" })}</span>
          </div>
          ${
            style !== "solid"
              ? `<div class="wb-bg-color-item">
                  <span class="field-label">Brighter color</span>
                  <span class="wb-color-control">${colorTriggerHTML("backgroundBright", bright, { attr: "data-open-bg-color" })}</span>
                </div>`
              : ""
          }
        </div>
        <p class="wb-bg-hint">${icon("info", 13)}<span>${hint}</span></p>
      </div>`;
  }

  function renderBackgrounds() {
    if (!modal) return;
    modal.querySelectorAll("[data-bg]").forEach((btn) => {
      const active = btn.dataset.bg === draft.layout.background;
      btn.classList.toggle("is-active", active);
      btn.setAttribute("aria-pressed", String(active));
    });
    const imgBtn = modal.querySelector("[data-bg-image-trigger]");
    if (imgBtn) {
      const active = Boolean(draft.layout.backgroundImage);
      imgBtn.classList.toggle("is-active", active);
      imgBtn.setAttribute("aria-pressed", String(active));
    }
    renderBackgroundControls();
  }

  async function pickElementColor(prop) {
    const el = selected();
    if (!el) return;
    const fallback =
      prop === "labelColor"
        ? "#93a1b9"
        : prop === "fill"
          ? "#0b1322"
          : prop === "border"
            ? "#ffffff"
            : "#f4f7fc";
    const initial = isHexColor(el[prop]) ? el[prop] : fallback;
    const labels = {
      color: "Choose color",
      labelColor: "Choose label color",
      fill: "Choose fill color",
      border: "Choose border color",
    };
    const picked = await openColorPicker({ initial, title: labels[prop] || "Choose color" });
    if (!picked || closed) return;
    const current = elements().find((item) => item.id === el.id);
    if (!current) return;
    current[prop] = picked;
    recordHistory(null);
    const trigger = modal.querySelector(`#wb-inspector [data-open-color="${CSS.escape(prop)}"]`);
    if (trigger) {
      const dot = trigger.querySelector(".wb-color-dot");
      if (dot) dot.style.background = picked;
      const code = trigger.querySelector("code");
      if (code) code.textContent = picked;
      trigger.setAttribute("aria-label", `Change color, currently ${picked}`);
    }
    schedulePreview();
  }

  async function pickBackgroundColor(prop) {
    const fallbackBase = isHexColor(draft.layout.backgroundColor) ? draft.layout.backgroundColor : "#0b111f";
    const initial =
      prop === "backgroundColor"
        ? fallbackBase
        : isHexColor(draft.layout.backgroundBright)
          ? draft.layout.backgroundBright
          : brightenHex(fallbackBase);
    const title = prop === "backgroundColor" ? "Choose background color" : "Choose brighter background color";
    const picked = await openColorPicker({ initial, title });
    if (!picked || closed) return;
    draft.layout[prop] = picked;
    recordHistory(null);
    renderBackgrounds();
    schedulePreview();
  }

  async function uploadBackgroundFile(file) {
    if (!file || closed) return;
    const allowed = /^image\/(png|jpeg|webp|gif)$/i.test(file.type || "") || /\.(png|jpe?g|webp|gif)$/i.test(file.name || "");
    if (!allowed) {
      toast("Choose a PNG, JPG, WebP or GIF image for the background.", "error");
      return;
    }
    if (file.size > 32 * 1024 * 1024) {
      toast("That background file is larger than 32 MB. Resize it first, then try again.", "error");
      return;
    }
    const trigger = modal.querySelector("[data-bg-image-trigger]");
    trigger?.classList.add("is-busy");
    try {
      const dataUrl = await fileToDataUrl(file);
      const res = await api("/api/widgets/background", {
        method: "POST",
        body: { data: dataUrl, name: file.name },
      });
      if (closed) return;
      draft.layout.backgroundImage = { ...res.backgroundImage, dim: 0.35 };
      recordHistory(null);
      renderBackgrounds();
      schedulePreview();
      const kind = res.backgroundImage.kind === "gif" ? "GIF" : "Image";
      toast(`${kind} background added behind your widgets.`, "success", { duration: 2600 });
    } catch (err) {
      if (!closed) toast(err.message || "Could not upload the background image.", "error");
    } finally {
      trigger?.classList.remove("is-busy");
    }
  }

  function renderLayers() {
    const host = modal.querySelector("#wb-layers");
    if (!host) return;
    const list = elements();
    if (!list.length) {
      host.innerHTML = `<div class="wb-layers-empty">No elements yet.</div>`;
      return;
    }
    host.innerHTML = [...list]
      .map((el, index) => ({ el, index }))
      .reverse()
      .map(({ el, index }) => {
        const meta = TYPE_META[el.type] || TYPE_META.metric;
        return `
          <div class="wb-layer ${el.id === selectedId ? "is-selected" : ""}" data-layer-id="${escapeHtml(el.id)}">
            <button class="wb-layer-main" type="button" data-select-id="${escapeHtml(el.id)}" title="${escapeHtml(elementName(el))}">
              <span class="wb-layer-icon">${icon(meta.icon, 14)}</span>
              <span class="wb-layer-name">${escapeHtml(elementName(el))}</span>
            </button>
            <span class="wb-layer-btns">
              <button type="button" data-move-forward="${escapeHtml(el.id)}" title="Bring forward" aria-label="Bring forward" ${index >= list.length - 1 ? "disabled" : ""}>${icon("chevronUp", 13)}</button>
              <button type="button" data-move-backward="${escapeHtml(el.id)}" title="Send backward" aria-label="Send backward" ${index <= 0 ? "disabled" : ""}>${icon("chevronDown", 13)}</button>
            </span>
          </div>`;
      })
      .join("");
  }

  function renderOverlay() {
    if (!overlay) return;
    overlay.innerHTML = elements()
      .map((el) => {
        const meta = TYPE_META[el.type] || TYPE_META.metric;
        const isSel = el.id === selectedId;
        const left = (clamp(Number(el.x) || 0, 0, logicalW) / logicalW) * 100;
        const top = (clamp(Number(el.y) || 0, 0, logicalH) / logicalH) * 100;
        return `
          <button type="button" class="wb-handle wb-handle-${el.type} ${isSel ? "is-selected" : ""}" data-handle-id="${escapeHtml(el.id)}" style="left:${left}%;top:${top}%" title="${escapeHtml(elementName(el))} — drag to move" aria-label="${escapeHtml(elementName(el))} — drag to move">
            ${icon(meta.icon, 12)}
          </button>`;
      })
      .join("");
  }

  function updateHandlePositions() {
    if (!overlay) return;
    for (const el of elements()) {
      const handle = overlay.querySelector(`[data-handle-id="${CSS.escape(el.id)}"]`);
      if (!handle) continue;
      handle.style.left = `${(clamp(Number(el.x) || 0, 0, logicalW) / logicalW) * 100}%`;
      handle.style.top = `${(clamp(Number(el.y) || 0, 0, logicalH) / logicalH) * 100}%`;
    }
  }

  function renderInspector() {
    const host = modal.querySelector("#wb-inspector");
    if (!host) return;
    const el = selected();
    if (!el) {
      host.innerHTML = `
        <div class="wb-insp-empty">
          ${icon("layers", 24)}
          <strong>No element selected</strong>
          <span>Add an element on the left or pick a layer to edit it.</span>
        </div>`;
      return;
    }
    const meta = TYPE_META[el.type] || TYPE_META.metric;
    const count = elements().length;
    let fields = "";

    if (el.type === "panel") {
      fields = `
        <div class="wb-group">
          <div class="wb-group-title">Shape</div>
          <div class="wb-grid-2">
            ${numberControl("Width", "width", el.width, { min: 12, max: 320, suffix: "px" })}
            ${numberControl("Height", "height", el.height, { min: 12, max: 320, suffix: "px" })}
          </div>
          ${rangeControl("Corner radius", "radius", el.radius, 0, 80, 1, "px")}
        </div>
        <div class="wb-group">
          <div class="wb-group-title">Fill</div>
          ${colorControl("Fill color", "fill", el.fill)}
          ${rangeControl("Opacity", "fillOpacity", el.fillOpacity, 0, 1, 0.02)}
        </div>
        <div class="wb-group">
          <div class="wb-group-title">Border</div>
          ${colorControl("Border color", "border", el.border)}
          ${rangeControl("Border width", "borderWidth", el.borderWidth, 0, 6, 1, "px")}
          ${rangeControl("Border opacity", "borderOpacity", el.borderOpacity, 0, 1, 0.02)}
        </div>`;
    } else if (el.type === "ring") {
      fields = `
        <div class="wb-group">
          <div class="wb-group-title">Sensor</div>
          ${sensorControl(el)}
          ${boundsControls(el)}
        </div>
        <div class="wb-group">
          <div class="wb-group-title">Gauge</div>
          ${rangeControl("Radius", "radius", el.radius, 12, 156, 1, "px")}
          ${rangeControl("Thickness", "thickness", el.thickness, 2, 28, 1, "px")}
          ${colorModeControls(el)}
          ${checkControl("Show background track", "showTrack", el.showTrack)}
        </div>`;
    } else if (el.type === "bar") {
      fields = `
        <div class="wb-group">
          <div class="wb-group-title">Sensor</div>
          ${sensorControl(el)}
          ${boundsControls(el)}
          <div class="wb-grid-2">
            ${numberControl("Width", "width", el.width, { min: 20, max: 300, suffix: "px" })}
            ${numberControl("Height", "height", el.height, { min: 2, max: 28, suffix: "px" })}
          </div>
        </div>
        <div class="wb-group">
          <div class="wb-group-title">Appearance</div>
          ${colorModeControls(el)}
          ${textControl("Label", "label", el.label, 28, "COOLANT")}
          <div class="wb-grid-2">
            ${fontControl("Value font", "font", el.font || "noto-sans")}
            ${fontControl("Label font", "labelFont", el.labelFont || "noto-sans")}
          </div>
          <div class="wb-check-row">
            ${checkControl("Show label", "showLabel", el.showLabel)}
            ${checkControl("Show value", "showValue", el.showValue)}
          </div>
        </div>`;
    } else if (el.type === "text") {
      fields = `
        <div class="wb-group">
          <div class="wb-group-title">Content</div>
          ${textControl("Text", "text", el.text, 64, "Your text")}
        </div>
        <div class="wb-group">
          <div class="wb-group-title">Style</div>
          ${fontControl("Font", "font", el.font || "noto-sans")}
          ${selectControl("Weight", "weight", el.weight, WEIGHTS)}
          ${rangeControl("Font size", "size", el.size, 8, 120, 1, "px")}
          ${rangeControl("Letter spacing", "tracking", el.tracking, 0, 8, 0.1)}
          ${colorControl("Color", "color", el.color)}
        </div>`;
    } else {
      fields = `
        <div class="wb-group">
          <div class="wb-group-title">Sensor</div>
          ${sensorControl(el)}
        </div>
        <div class="wb-group">
          <div class="wb-group-title">Label</div>
          ${checkControl("Show a label above the value", "showLabel", el.showLabel)}
          ${
            el.showLabel
              ? `${textControl("Label text", "label", el.label, 28, "LIQUID TEMP")}
                 ${fontControl("Label font", "labelFont", el.labelFont || "noto-sans")}
                 ${rangeControl("Label size", "labelSize", el.labelSize, 7, 30, 1, "px")}
                 ${colorControl("Label color", "labelColor", el.labelColor)}`
              : ""
          }
        </div>
        <div class="wb-group">
          <div class="wb-group-title">Value</div>
          ${fontControl("Value font", "font", el.font || "noto-sans")}
          ${rangeControl("Font size", "size", el.size, 8, 150, 1, "px")}
          ${selectControl("Weight", "weight", el.weight, WEIGHTS)}
          ${colorControl("Color", "color", el.color)}
          <div class="wb-grid-2">
            ${selectControl("Decimals", "decimals", String(el.decimals ?? 0), [
              { value: "0", label: "0" },
              { value: "1", label: "1" },
              { value: "2", label: "2" },
            ])}
          </div>
          ${checkControl("Include unit (°C / rpm / %)", "showUnit", el.showUnit)}
          <div class="wb-grid-2">
            ${textControl("Prefix", "prefix", el.prefix, 8, "e.g. P")}
            ${textControl("Suffix", "suffix", el.suffix, 8, "e.g. !")}
          </div>
        </div>`;
    }

    host.innerHTML = `
      <div class="wb-insp-head">
        <div class="wb-insp-heading">
          <span class="wb-insp-icon">${icon(meta.icon, 16)}</span>
          <div>
            <div class="wb-insp-title">${meta.name}</div>
            <div class="wb-insp-sub">${escapeHtml(elementName(el))}</div>
          </div>
        </div>
        <div class="wb-insp-actions">
          <button class="icon-btn" type="button" data-wb-action="duplicate" title="Duplicate element" aria-label="Duplicate element">${icon("copy", 15)}</button>
          <button class="icon-btn danger-hover" type="button" data-wb-action="delete" title="Delete element" aria-label="Delete element" ${count <= 1 ? "disabled" : ""}>${icon("trash", 15)}</button>
        </div>
      </div>
      <div class="wb-group wb-group-first">
        <div class="wb-group-title">Position <span>centre of element</span></div>
        <div class="wb-grid-2">
          ${numberControl("X", "x", el.x, { min: 0, max: logicalW, step: 1 })}
          ${numberControl("Y", "y", el.y, { min: 0, max: logicalH, step: 1 })}
        </div>
      </div>
      ${fields}
      <p class="wb-insp-note">${icon("info", 13)} Tip: use the layer arrows to change what is drawn on top. Panels belong at the bottom.</p>
    `;
  }

  // ------------------------------------------------------------------
  // Preview
  // ------------------------------------------------------------------

  const statusEl = () => modal?.querySelector("#wb-status");

  async function renderPreview() {
    if (closed || !modal) return;
    const seq = ++previewSeq;
    const status = statusEl();
    if (status) status.textContent = "Rendering preview…";
    try {
      const blob = await apiBlob("/api/lcd/preview", {
        method: "POST",
        body: { template: "custom", accent: accentNow, unit: unitNow, custom: draft.layout },
      });
      if (closed || seq !== previewSeq) return;
      const url = URL.createObjectURL(blob);
      const old = previewUrl;
      previewUrl = url;
      if (previewImg) {
        previewImg.src = url;
        previewImg.classList.add("is-loaded");
      }
      if (old) setTimeout(() => URL.revokeObjectURL(old), 200);
      if (status) status.textContent = `Live preview · ${elements().length} element${elements().length === 1 ? "" : "s"}`;
    } catch (err) {
      if (!closed && seq === previewSeq && status) status.textContent = "Preview unavailable — check the layout";
    }
  }

  const schedulePreview = debounce(() => renderPreview(), 70);

  function syncAll() {
    renderBackgrounds();
    renderLayers();
    renderOverlay();
    renderInspector();
    schedulePreview();
  }

  // ------------------------------------------------------------------
  // Element operations
  // ------------------------------------------------------------------

  function selectElement(id) {
    if (!elements().some((el) => el.id === id)) return;
    if (selectedId === id) return;
    selectedId = id;
    renderLayers();
    renderOverlay();
    renderInspector();
  }

  function addElement(type) {
    if (!TYPE_META[type]) return;
    if (elements().length >= maxElements) {
      toast(`A widget can hold up to ${maxElements} elements.`, "warning", { duration: 2600 });
      return;
    }
    const el = makeElement(type);
    const list = elements();
    if (type === "panel") {
      list.unshift(el);
    } else if (type === "ring") {
      // Rings sit above panels but below text/metrics so their arcs rarely cover content.
      let idx = list.findIndex((item) => item.type !== "panel");
      if (idx === -1) idx = list.length;
      list.splice(idx, 0, el);
    } else {
      list.push(el);
    }
    selectedId = el.id;
    recordHistory(null);
    syncAll();
  }

  function duplicateSelected() {
    const el = selected();
    if (!el) return;
    if (elements().length >= maxElements) {
      toast(`A widget can hold up to ${maxElements} elements.`, "warning", { duration: 2600 });
      return;
    }
    const idx = elements().findIndex((item) => item.id === el.id);
    const copy = deepClone(el);
    copy.id = uid(el.type);
    copy.x = clamp((Number(copy.x) || 0) + 12, 0, logicalW);
    copy.y = clamp((Number(copy.y) || 0) + 12, 0, logicalH);
    elements().splice(idx + 1, 0, copy);
    selectedId = copy.id;
    recordHistory(null);
    syncAll();
  }

  function deleteSelected() {
    const list = elements();
    if (list.length <= 1) {
      toast("A widget needs at least one element.", "warning", { duration: 2400 });
      return;
    }
    const idx = list.findIndex((item) => item.id === selectedId);
    if (idx < 0) return;
    list.splice(idx, 1);
    selectedId = list[Math.min(idx, list.length - 1)]?.id || null;
    recordHistory(null);
    syncAll();
  }

  function moveElement(id, dir) {
    const list = elements();
    const idx = list.findIndex((item) => item.id === id);
    const target = idx + dir;
    if (idx < 0 || target < 0 || target >= list.length) return;
    [list[idx], list[target]] = [list[target], list[idx]];
    selectedId = id;
    recordHistory(null);
    renderLayers();
    renderOverlay();
    schedulePreview();
  }

  // ------------------------------------------------------------------
  // Inspector events
  // ------------------------------------------------------------------

  function refreshRangeVisual(input) {
    const min = Number(input.min);
    const max = Number(input.max);
    const value = Number(input.value);
    const pct = max > min ? ((value - min) / (max - min)) * 100 : 0;
    input.style.setProperty("--fill", `${pct}%`);
    const out = input.closest(".wb-field")?.querySelector(`output[data-out="${CSS.escape(input.dataset.prop || "")}"]`);
    if (out) out.textContent = `${numText(value)}${input.dataset.suffix || ""}`;
  }

  function applyPropFromInput(target, { record = true } = {}) {
    if (!target.dataset.prop) return;
    const el = selected();
    if (!el) return;
    const prop = target.dataset.prop;
    const isCheck = target.type === "checkbox";
    const numeric = target.type === "range" || target.type === "number" || isCheck;
    let value;
    if (isCheck) value = target.checked;
    else if (numeric) value = Number(target.value);
    else value = target.value;
    if (numeric && !isCheck && !Number.isFinite(value)) return;

    const sensor = sensorById(el.sensor);
    let rerender = false;
    if (prop === "min" || prop === "max") {
      const canonical = boundFromDisplay(sensor, value);
      el[prop] = Math.round(canonical * 10) / 10;
      if (el.max <= el.min) {
        if (prop === "min") el.max = Math.round((el.min + 1) * 10) / 10;
        else el.min = Math.round((el.max - 1) * 10) / 10;
      }
    } else if (prop === "x" || prop === "y") {
      el[prop] = clamp(Math.round(value * 10) / 10, 0, prop === "x" ? logicalW : logicalH);
      updateHandlePositions();
    } else if (prop === "decimals") {
      el.decimals = clamp(Math.round(value), 0, 2);
    } else if (prop === "sensor") {
      const prevSensor = sensorById(el.sensor);
      const nextSensor = sensorById(value);
      const autoLabel =
        !el.label ||
        el.label === prevSensor.short.toUpperCase() ||
        el.label === prevSensor.name.toUpperCase() ||
        (el.type === "bar" && el.label === "COOLANT" && nextSensor.id !== "liquid_temp");
      el.sensor = value;
      if (el.type === "metric" && autoLabel) el.label = nextSensor.short.toUpperCase();
      if (el.type === "bar") {
        if (autoLabel) el.label = nextSensor.id === "liquid_temp" ? "COOLANT" : nextSensor.short.toUpperCase();
        el.min = nextSensor.default_min;
        el.max = nextSensor.default_max;
      }
      if (el.type === "ring") {
        el.min = nextSensor.default_min;
        el.max = nextSensor.default_max;
      }
      rerender = true;
    } else if (prop === "showLabel") {
      el.showLabel = Boolean(value);
      rerender = true;
    } else if (numeric) {
      el[prop] = value;
    } else {
      el[prop] = value;
    }

    if (target.type === "range") refreshRangeVisual(target);
    if (target.type === "color") {
      const code = target.closest(".wb-color-control, .wb-color-inline")?.querySelector(`[data-color-for="${CSS.escape(prop)}"]`);
      if (code) code.textContent = String(value);
    }
    if (["text", "label", "sensor"].includes(prop)) renderLayers();
    if (rerender) {
      renderInspector();
    }
    if (record) {
      if (target.type === "checkbox" || target.tagName === "SELECT" || rerender) {
        recordHistory(null);
      } else {
        recordHistory(`prop:${el.id}:${prop}`);
      }
    }
    schedulePreview();
  }

  // ------------------------------------------------------------------
  // Drag handles on the stage
  // ------------------------------------------------------------------

  function setSnapState(activeX, activeY, { bypass = false, fine = false } = {}) {
    const isBypass = Boolean(bypass);
    const isFine = Boolean(fine) && !isBypass;
    const lines = modal?.querySelector("#wb-snap-lines");
    if (lines) {
      lines.classList.toggle("is-bypassed", isBypass);
      lines.classList.toggle("is-fine", isFine);
      lines.querySelectorAll(".wb-snap-line").forEach((line) => {
        const axis = line.dataset.axis;
        const guide = Number(line.dataset.guide);
        const active =
          !isBypass &&
          ((axis === "x" && activeX === guide) || (axis === "y" && activeY === guide));
        line.classList.toggle("is-active", active);
      });
    }
    const badge = modal?.querySelector("#wb-snap-badge");
    if (badge) {
      badge.hidden = !(isBypass || isFine);
      badge.classList.toggle("is-fine", isFine);
      if (isBypass) badge.textContent = "Snap off · Shift";
      else if (isFine) badge.textContent = "Fine grid · 8ths";
    }
    stage?.classList.toggle("is-snap-bypassed", isBypass);
    stage?.classList.toggle("is-snap-fine", isFine);
  }

  function nearestSnap(value, guides) {
    let best = null;
    let bestDist = SNAP_TOLERANCE + 0.0001;
    for (const guide of guides) {
      const dist = Math.abs(value - guide);
      if (dist <= SNAP_TOLERANCE && dist < bestDist) {
        bestDist = dist;
        best = guide;
      }
    }
    return best;
  }

  function startDrag(event, handle) {
    const id = handle.dataset.handleId;
    const el = elements().find((item) => item.id === id);
    if (!el) return;
    event.preventDefault();
    selectElement(id);
    const rect = stage.getBoundingClientRect();
    const scaleX = logicalW / Math.max(1, rect.width);
    const scaleY = logicalH / Math.max(1, rect.height);
    // A drag gesture is always its own undo step.
    coalesceKey = null;
    coalesceAt = 0;
    coalesceOpen = false;
    dragState = {
      id,
      startX: event.clientX,
      startY: event.clientY,
      lastX: event.clientX,
      lastY: event.clientY,
      origX: Number(el.x) || 0,
      origY: Number(el.y) || 0,
      scaleX,
      scaleY,
      shiftHeld: Boolean(event.shiftKey),
      ctrlHeld: Boolean(event.ctrlKey),
    };
    stage.classList.add("is-dragging");
    setSnapState(null, null, { bypass: Boolean(event.shiftKey), fine: Boolean(event.ctrlKey) });
    handle.classList.add("is-dragging");
    window.addEventListener("pointermove", onDragMove);
    window.addEventListener("pointerup", onDragEnd);
    window.addEventListener("pointercancel", onDragEnd);
    window.addEventListener("keydown", onDragModifierKey);
    window.addEventListener("keyup", onDragModifierKey);
  }

  function applyDragPosition(clientX, clientY) {
    if (!dragState) return;
    const el = elements().find((item) => item.id === dragState.id);
    if (!el) return;
    const bypass = Boolean(dragState.shiftHeld);
    const fine = Boolean(dragState.ctrlHeld) && !bypass;
    let nx = dragState.origX + (clientX - dragState.startX) * dragState.scaleX;
    let ny = dragState.origY + (clientY - dragState.startY) * dragState.scaleY;
    let snapX = null;
    let snapY = null;
    if (!bypass) {
      // Default: snap to quarter lines (25 / 50 / 75%); hold Ctrl for every 8th.
      snapX = nearestSnap(nx, fine ? snapGuidesX.fine : snapGuidesX.coarse);
      snapY = nearestSnap(ny, fine ? snapGuidesY.fine : snapGuidesY.coarse);
      if (snapX !== null) nx = snapX;
      if (snapY !== null) ny = snapY;
    }
    const nextX = clamp(Math.round(nx * 10) / 10, 0, logicalW);
    const nextY = clamp(Math.round(ny * 10) / 10, 0, logicalH);
    const changed = nextX !== (Number(el.x) || 0) || nextY !== (Number(el.y) || 0);
    el.x = nextX;
    el.y = nextY;
    updateHandlePositions();
    const xInput = modal.querySelector('#wb-inspector input[data-prop="x"]');
    const yInput = modal.querySelector('#wb-inspector input[data-prop="y"]');
    if (xInput) xInput.value = numText(el.x);
    if (yInput) yInput.value = numText(el.y);
    setSnapState(snapX, snapY, { bypass, fine });
    if (changed) {
      recordHistory(`drag:${el.id}`, { open: true });
      schedulePreview();
    }
  }

  function onDragMove(event) {
    // Ignore hover moves if the primary button was released without a pointerup
    // reaching us (e.g. the window lost focus mid-drag).
    if (!dragState || !(event.buttons & 1)) return;
    dragState.lastX = event.clientX;
    dragState.lastY = event.clientY;
    dragState.shiftHeld = Boolean(event.shiftKey);
    dragState.ctrlHeld = Boolean(event.ctrlKey);
    applyDragPosition(event.clientX, event.clientY);
  }

  // Pressing or releasing Shift / Ctrl during a drag immediately updates snapping in place.
  function onDragModifierKey(event) {
    if (!dragState) return;
    const held = event.type === "keydown";
    if (event.key === "Shift") {
      if (held === dragState.shiftHeld) return;
      dragState.shiftHeld = held;
    } else if (event.key === "Control") {
      if (held === dragState.ctrlHeld) return;
      dragState.ctrlHeld = held;
    } else {
      return;
    }
    applyDragPosition(dragState.lastX, dragState.lastY);
  }

  function onDragEnd() {
    const wasDragging = Boolean(dragState);
    dragState = null;
    window.removeEventListener("pointermove", onDragMove);
    window.removeEventListener("pointerup", onDragEnd);
    window.removeEventListener("pointercancel", onDragEnd);
    window.removeEventListener("keydown", onDragModifierKey);
    window.removeEventListener("keyup", onDragModifierKey);
    overlay?.querySelectorAll(".wb-handle.is-dragging").forEach((h) => h.classList.remove("is-dragging"));
    stage?.classList.remove("is-dragging");
    setSnapState(null, null, { bypass: false, fine: false });
    if (wasDragging) {
      coalesceKey = null;
      coalesceAt = 0;
      coalesceOpen = false;
    }
  }

  // ------------------------------------------------------------------
  // Saving & applying
  // ------------------------------------------------------------------

  function setBusy(button, busy, label) {
    if (!button) return;
    if (busy) {
      button.dataset.orig = button.innerHTML;
      button.disabled = true;
      button.innerHTML = `<span class="spinner spinner-sm"></span><span>${escapeHtml(label || "Working…")}</span>`;
    } else {
      button.disabled = false;
      if (button.dataset.orig) {
        button.innerHTML = button.dataset.orig;
        delete button.dataset.orig;
      }
    }
  }

  async function persistWidget(button) {
    if (!elements().length) {
      toast("Add at least one element before saving.", "warning", { duration: 2600 });
      return null;
    }
    const nameInput = modal.querySelector("#wb-name");
    const name = (nameInput?.value || "").trim().slice(0, 40) || "Custom widget";
    setBusy(button, true, "Saving…");
    try {
      const res = await api("/api/widgets", { method: "POST", body: { id: widgetId, name, layout: draft.layout } });
      widgetId = res.widget.id;
      draft.name = res.widget.name;
      draft.layout = deepClone(res.widget.layout);
      if (nameInput) nameInput.value = draft.name;
      // The server-normalised layout becomes the current history tip.
      if (historyIndex >= 0) historyEntries[historyIndex] = snapshotDraft();
      coalesceKey = null;
      coalesceAt = 0;
      coalesceOpen = false;
      updateHistoryButtons();
      renderBackgrounds();
      renderLayers();
      renderOverlay();
      renderInspector();
      renderPreview();
      applyState(res.state);
      return res.widget;
    } catch (err) {
      toast(err.message || "Could not save the custom widget.", "error");
      return null;
    } finally {
      setBusy(button, false);
    }
  }

  // ------------------------------------------------------------------
  // Modal
  // ------------------------------------------------------------------

  const bodyHtml = `
    <div class="wb" id="wb-root">
      <div class="wb-top">
        <label class="wb-name-field">
          <span class="field-label">Widget name</span>
          <input class="text-input" id="wb-name" type="text" maxlength="40" value="${escapeHtml(draft.name)}" placeholder="My widget" autocomplete="off" spellcheck="false" data-autofocus />
        </label>
        <div class="wb-bg-field">
          <span class="field-label">Background</span>
          <div class="wb-bg-swatches" role="group" aria-label="Background theme">
            ${backgrounds
              .map(
                (bg) => `<button type="button" class="wb-bg-swatch ${bg.id === draft.layout.background ? "is-active" : ""}" data-bg="${escapeHtml(bg.id)}" style="background:linear-gradient(180deg, ${escapeHtml(bg.top)}, ${escapeHtml(bg.bottom)})" title="${escapeHtml(bg.name)}" aria-label="${escapeHtml(bg.name)} background" aria-pressed="${bg.id === draft.layout.background}"><span>${escapeHtml(bg.name)}</span></button>`
              )
              .join("")}
            <button type="button" class="wb-bg-swatch wb-bg-custom-swatch ${draft.layout.background === "custom" ? "is-active" : ""}" data-bg="custom" title="Custom solid, gradient or glow color" aria-label="Custom background color" aria-pressed="${draft.layout.background === "custom"}"><span>Custom</span></button>
            <button type="button" class="wb-bg-image-btn" data-bg-image-trigger title="Background image or GIF behind your widgets" aria-label="Upload background image or GIF" aria-pressed="false">${icon("image", 16)}</button>
          </div>
        </div>
        <div class="wb-history" role="group" aria-label="Undo and redo">
          <button type="button" class="btn btn-secondary btn-sm" id="wb-undo" title="Undo (Ctrl+Z)" aria-label="Undo (Ctrl+Z)" disabled>${icon("undo", 14)}<span>Undo</span><kbd>Ctrl Z</kbd></button>
          <button type="button" class="btn btn-secondary btn-sm" id="wb-redo" title="Redo (Ctrl+Shift+Z)" aria-label="Redo (Ctrl+Shift+Z)" disabled>${icon("redo", 14)}<span>Redo</span><kbd>Ctrl ⇧ Z</kbd></button>
        </div>
      </div>
      <div class="wb-bg-panel" id="wb-bg-panel" hidden></div>
      <input type="file" id="wb-bg-file" accept="image/png,image/jpeg,image/webp,image/gif,.gif" hidden />
      <div class="wb-grid">
        <aside class="wb-left">
          <div class="field-label">Add element</div>
          <div class="wb-palette">
            ${Object.entries(TYPE_META)
              .map(
                ([type, meta]) => `<button type="button" class="wb-palette-btn" data-add="${type}" title="${meta.hint}">${icon(meta.icon, 16)}<span><strong>${meta.name}</strong><small>${meta.hint}</small></span></button>`
              )
              .join("")}
          </div>
          <div class="wb-layers-head">
            <span class="field-label">Layers</span>
            <span class="field-hint">front → back</span>
          </div>
          <div class="wb-layers" id="wb-layers"></div>
        </aside>
        <div class="wb-center">
          <div class="wb-stage-wrap">
            <div class="wb-stage ${isRect ? "is-rect" : isSquare ? "is-square" : "is-round"}" id="wb-stage">
              <img class="wb-preview-img" id="wb-preview" alt="Custom widget preview" draggable="false" />
              <div class="wb-snap-lines" id="wb-snap-lines" aria-hidden="true">
                ${snapGuidesX.all.map((g) => `<i class="wb-snap-line wb-snap-v ${snapGuidesX.coarse.includes(g) ? "is-quarter" : "is-eighth"}" data-axis="x" data-guide="${g}" style="left:${(g / logicalW) * 100}%"></i>`).join("")}
                ${snapGuidesY.all.map((g) => `<i class="wb-snap-line wb-snap-h ${snapGuidesY.coarse.includes(g) ? "is-quarter" : "is-eighth"}" data-axis="y" data-guide="${g}" style="top:${(g / logicalH) * 100}%"></i>`).join("")}
              </div>
              <div class="wb-safe-ring" aria-hidden="true"></div>
              <div class="wb-overlay" id="wb-overlay"></div>
              <span class="wb-snap-badge" id="wb-snap-badge" hidden>Snap off · Shift</span>
            </div>
          </div>
          <div class="wb-stage-foot"><span id="wb-status">Rendering preview…</span><span>${resolution[0]} × ${resolution[1]} · ${escapeHtml(device.screenLabel || shapeWord)}</span></div>
          <p class="wb-tip">${icon("info", 14)}<span>Drag the coloured handles to move elements. They snap to the quarter lines (¼, ½, ¾ of the screen) — hold <kbd>Ctrl</kbd> for the finer 8th grid, or <kbd>Shift</kbd> while dragging to bypass snapping. The dashed ${isSquare || isRect ? "outline" : "circle"} marks the visible LCD area.</span></p>
        </div>
        <aside class="wb-right" id="wb-inspector"></aside>
      </div>
    </div>`;

  const resultPromise = openModal({
    title: "Widget builder",
    subtitle: `Compose your own ${shapeWord} LCD widget`,
    iconName: "palette",
    iconTone: "violet",
    width: 1160,
    className: `widget-builder-modal shape-${shape}`,
    bodyHtml,
    actions: [
      { label: "Cancel", style: "btn-secondary", value: false },
      {
        label: "Save widget",
        style: "btn-secondary",
        icon: "check",
        async onClick({ button }) {
          const saved = await persistWidget(button);
          if (saved) toast(`Custom widget “${saved.name}” saved.`, "success", { duration: 2400 });
          return true;
        },
      },
      {
        label: "Save & apply to LCD",
        style: "btn-primary",
        icon: "upload",
        async onClick({ button, close }) {
          const saved = await persistWidget(button);
          if (!saved) return true;
          setBusy(button, true, "Applying to LCD…");
          try {
            // On success the modal closes itself; keep the spinner until then.
            button.disabled = true;
            const state = await api("/api/lcd/screen", {
              method: "POST",
              body: {
                type: "live",
                template: "custom",
                accent: accentNow,
                refreshInterval: intervalNow,
                custom: saved.layout,
                widgetId: saved.id,
                widgetName: saved.name,
              },
            });
            applyState(state);
            close(true);
            toast(`Custom widget “${saved.name}” is now showing on the LCD.`, "success", { title: "LCD updated", duration: 3600 });
            return false;
          } catch (err) {
            setBusy(button, false);
            button.disabled = false;
            toast(err.message || "Could not apply the custom widget to the LCD.", "error");
            return true;
          }
        },
      },
    ],
    onMount({ modal: modalEl }) {
      modal = modalEl;
      modal.style.setProperty("--wb-aspect", aspectCss);
      stage = modal.querySelector("#wb-stage");
      overlay = modal.querySelector("#wb-overlay");
      previewImg = modal.querySelector("#wb-preview");

      // Palette, layers, background, undo / redo (click delegation)
      modal.addEventListener("click", (event) => {
        const histBtn = event.target.closest("#wb-undo, #wb-redo");
        if (histBtn) {
          if (histBtn.id === "wb-undo") undo();
          else redo();
          return;
        }
        const addBtn = event.target.closest("[data-add]");
        if (addBtn) {
          addElement(addBtn.dataset.add);
          return;
        }
        const bgBtn = event.target.closest("[data-bg]");
        if (bgBtn) {
          const target = bgBtn.dataset.bg;
          if (target === "custom") {
            if (draft.layout.background !== "custom" || draft.layout.backgroundImage) {
              const preset = backgrounds.find((b) => b.id === draft.layout.background);
              if (preset) {
                draft.layout.backgroundColor = preset.top;
                draft.layout.backgroundBright = brightenHex(preset.bottom, 0.45);
              }
              if (!isHexColor(draft.layout.backgroundColor)) draft.layout.backgroundColor = "#0b111f";
              if (!isHexColor(draft.layout.backgroundBright)) {
                draft.layout.backgroundBright = brightenHex(draft.layout.backgroundColor);
              }
              if (!["solid", "gradient", "glow"].includes(draft.layout.backgroundStyle)) {
                draft.layout.backgroundStyle = "gradient";
              }
              draft.layout.background = "custom";
              draft.layout.backgroundImage = null;
              recordHistory(null);
              renderBackgrounds();
              schedulePreview();
            }
            return;
          }
          if (draft.layout.background !== target || draft.layout.backgroundImage) {
            draft.layout.background = target;
            draft.layout.backgroundImage = null;
            recordHistory(null);
            renderBackgrounds();
            schedulePreview();
          }
          return;
        }
        const bgStyleBtn = event.target.closest("[data-bg-style]");
        if (bgStyleBtn) {
          const style = bgStyleBtn.dataset.bgStyle;
          if (["solid", "gradient", "glow"].includes(style) && draft.layout.backgroundStyle !== style) {
            draft.layout.backgroundStyle = style;
            recordHistory(null);
            renderBackgrounds();
            schedulePreview();
          }
          return;
        }
        const bgImageTrigger = event.target.closest("[data-bg-image-trigger], [data-bg-image-replace]");
        if (bgImageTrigger) {
          modal.querySelector("#wb-bg-file")?.click();
          return;
        }
        const bgImageRemove = event.target.closest("[data-bg-image-remove]");
        if (bgImageRemove) {
          if (draft.layout.backgroundImage) {
            draft.layout.backgroundImage = null;
            recordHistory(null);
            renderBackgrounds();
            schedulePreview();
          }
          return;
        }
        const bgColorBtn = event.target.closest("[data-open-bg-color]");
        if (bgColorBtn) {
          pickBackgroundColor(bgColorBtn.dataset.openBgColor);
          return;
        }
        const elColorBtn = event.target.closest("[data-open-color]");
        if (elColorBtn) {
          pickElementColor(elColorBtn.dataset.openColor);
          return;
        }
        const selectBtn = event.target.closest("[data-select-id]");
        if (selectBtn) {
          selectElement(selectBtn.dataset.selectId);
          return;
        }
        const fwd = event.target.closest("[data-move-forward]");
        if (fwd) {
          moveElement(fwd.dataset.moveForward, 1);
          return;
        }
        const back = event.target.closest("[data-move-backward]");
        if (back) {
          moveElement(back.dataset.moveBackward, -1);
          return;
        }
        const modeBtn = event.target.closest("[data-set-mode]");
        if (modeBtn) {
          const el = selected();
          if (!el) return;
          const prop = modeBtn.dataset.setMode;
          const value = modeBtn.dataset.value;
          if (el[prop] === value) return;
          el[prop] = value;
          recordHistory(null);
          renderInspector();
          schedulePreview();
          return;
        }
        const actionBtn = event.target.closest("[data-wb-action]");
        if (actionBtn) {
          if (actionBtn.dataset.wbAction === "duplicate") duplicateSelected();
          else if (actionBtn.dataset.wbAction === "delete") deleteSelected();
        }
      });

      // Inputs: name + inspector controls + background dimming
      modal.addEventListener("input", (event) => {
        const target = event.target;
        if (target.matches("[data-bg-dim]") && draft.layout.backgroundImage) {
          const dim = clamp(Number(target.value) || 0, 0, 0.85);
          draft.layout.backgroundImage.dim = Math.round(dim * 100) / 100;
          target.style.setProperty("--fill", `${Math.round((dim / 0.85) * 100)}%`);
          const out = target.closest(".wb-bg-dim")?.querySelector("[data-bg-dim-out]");
          if (out) out.textContent = `${Math.round(dim * 100)}%`;
          recordHistory("bg-dim");
          schedulePreview();
          return;
        }
        if (target.id === "wb-name") {
          draft.name = target.value;
          recordHistory("name");
          return;
        }
        if (target.closest("#wb-inspector")) applyPropFromInput(target);
      });

      // Undo / redo keyboard shortcuts while the builder is open. Listening on
      // the document means they work even after clicking the stage or a swatch
      // (where focus can leave the modal's inputs).
      docKeyHandler = (event) => {
        if (!(event.ctrlKey || event.metaKey) || event.altKey) return;
        if (dragState || document.querySelector(".cp-layer")) return;
        const key = String(event.key || "").toLowerCase();
        if (key === "z") {
          event.preventDefault();
          if (event.shiftKey) redo();
          else undo();
        } else if (key === "y") {
          event.preventDefault();
          redo();
        }
      };
      document.addEventListener("keydown", docKeyHandler, true);

      // Number fields: clamp and normalise when editing finishes
      modal.addEventListener("change", (event) => {
        const target = event.target;
        if (target.id === "wb-bg-file") {
          const file = target.files && target.files[0];
          target.value = "";
          if (file) uploadBackgroundFile(file);
          return;
        }
        if (!target.closest("#wb-inspector") || !target.dataset.prop) return;
        if (target.type === "checkbox" || target.tagName === "SELECT") return;
        if (target.type !== "number") return;
        const el = selected();
        if (!el) return;
        const prop = target.dataset.prop;
        if (prop === "min" || prop === "max") {
          renderInspector();
        } else {
          applyPropFromInput(target, { record: false });
          if (prop === "x" || prop === "y") target.value = numText(el[prop]);
          else if (NUMERIC_PROPS.has(prop)) target.value = numText(el[prop]);
        }
      });

      // Drag handles on the circular preview
      overlay.addEventListener("pointerdown", (event) => {
        const handle = event.target.closest(".wb-handle");
        if (!handle || event.button !== 0) return;
        startDrag(event, handle);
      });

      // Clicking near an element's handle on the preview selects it
      stage.addEventListener("click", (event) => {
        if (event.target.closest(".wb-handle")) return;
        const rect = stage.getBoundingClientRect();
        const x = ((event.clientX - rect.left) / rect.width) * logicalW;
        const y = ((event.clientY - rect.top) / rect.height) * logicalH;
        let best = null;
        let bestDist = 24;
        for (const el of elements()) {
          const d = Math.hypot((Number(el.x) || 0) - x, (Number(el.y) || 0) - y);
          if (d < bestDist) {
            bestDist = d;
            best = el;
          }
        }
        if (best) selectElement(best.id);
      });

      // Initial paint
      resetHistory();
      setSnapState(null, null, { bypass: false, fine: false });
      renderBackgrounds();
      renderLayers();
      renderOverlay();
      renderInspector();
      renderPreview();
    },
  });

  const result = await resultPromise;
  closed = true;
  if (docKeyHandler) {
    document.removeEventListener("keydown", docKeyHandler, true);
    docKeyHandler = null;
  }
  onDragEnd();
  schedulePreview.cancel?.();
  if (previewUrl) setTimeout(() => URL.revokeObjectURL(previewUrl), 260);
  return result;
}
