// LCD Display studio: staged previews, live widgets, image cropper, GIF uploads and saved screens.

import { accessBannerHTML, bindAccessBanner } from "../access.js";
import { api, apiBlob } from "../api.js";
import { icon } from "../icons.js";
import { activeScreenInfo, lcdIsKnown, nativeLcdHTML } from "../lcd-shared.js";
import { activeAsset, applyState, navigate, store } from "../store.js";
import { confirmModal, toast } from "../ui.js";
import { openWidgetBuilder } from "../widget-builder.js";
import {
  blobToBase64,
  clamp,
  debounce,
  deepClone,
  escapeHtml,
  fileToDataUrl,
  formatBytes,
  formatTemp,
  unitSymbol,
} from "../utils.js";

const SOURCE_META = {
  liquid: { label: "Liquid Temp", desc: "Firmware screen", icon: "thermometer" },
  live: { label: "Live Widget", desc: "Auto-updating", icon: "sparkles" },
  image: { label: "Image", desc: "Custom static", icon: "image" },
  gif: { label: "GIF", desc: "Animated loop", icon: "film" },
};

const MAX_IMAGE_FILE = 40 * 1024 * 1024;
const MAX_GIF_FILE = 30 * 1024 * 1024;
const LIVE_PREVIEW_INTERVAL_MS = 5000;

function activeTabForMode(mode) {
  if (mode === "builtin") return "image";
  return ["liquid", "live", "image", "gif"].includes(mode) ? mode : "liquid";
}

const _screenInfoCache = new WeakMap();

function deviceScreenInfo(state) {
  const d = state?.device || {};
  if (d && typeof d === "object" && _screenInfoCache.has(d)) return _screenInfoCache.get(d);
  const rawShape = d.shape;
  const shape = rawShape === "square" ? "square" : rawShape === "rect" ? "rect" : "circle";
  const shapeWord = shape === "square" ? "square" : shape === "rect" ? "rectangular" : "round";
  const res = Array.isArray(d.resolution) && d.resolution.length === 2
    ? d.resolution
    : (state?.limits?.resolution || [320, 320]);
  const screenMm = Number(d.screenMm || 60);
  const screenIn = Number(d.screenIn || (shape === "square" ? 1.54 : shape === "rect" ? 3.5 : 2.36));
  const model = d.model || "Cooler";
  const shortModel = d.shortModel || model;
  const gifSupported = d.capabilities ? d.capabilities.gif !== false : true;
  const screenLabel = d.screenLabel || `${screenIn}" ${shapeWord} · ${res[0]}×${res[1]}`;
  const inchLabel = Number.isInteger(screenIn) ? String(screenIn) : String(Number(screenIn.toFixed(2)));
  const edgeLabel = shape === "circle"
    ? `Ø${Math.round(screenMm)} mm`
    : shape === "square"
      ? `${inchLabel}″ square`
      : `${inchLabel}″ LCD`;
  let logicalW = 320;
  let logicalH = 320;
  if (Array.isArray(d.logicalSize) && d.logicalSize.length === 2) {
    [logicalW, logicalH] = d.logicalSize;
  } else if (res[0] >= res[1]) {
    logicalH = Math.max(1, Math.round((320 * res[1]) / res[0]));
  } else {
    logicalW = Math.max(1, Math.round((320 * res[0]) / res[1]));
  }
  const aspectCss = `${res[0]} / ${res[1]}`;
  const info = {
    shape,
    shapeWord,
    res,
    resLabel: `${res[0]}×${res[1]}`,
    screenMm,
    screenIn,
    model,
    shortModel,
    gifSupported,
    screenLabel,
    edgeLabel,
    logicalW,
    logicalH,
    aspectCss,
  };
  if (d && typeof d === "object") _screenInfoCache.set(d, info);
  return info;
}

function drawCropped(canvas, draft, withGrid) {
  const ctx = canvas.getContext("2d");
  const W = canvas.width;
  const H = canvas.height;
  ctx.clearRect(0, 0, W, H);
  // Dark letterbox background
  const bg = ctx.createLinearGradient(0, 0, W, H);
  bg.addColorStop(0, "#0b1120");
  bg.addColorStop(1, "#05070d");
  ctx.fillStyle = bg;
  ctx.fillRect(0, 0, W, H);
  const img = draft.img;
  if (!img || !img.naturalWidth) return;
  const iw = img.naturalWidth;
  const ih = img.naturalHeight;
  const base = draft.fit === "contain" ? Math.min(W / iw, H / ih) : Math.max(W / iw, H / ih);
  const scale = base * draft.zoom;
  const dw = iw * scale;
  const dh = ih * scale;
  const dx = (W - dw) / 2 + draft.offsetX;
  const dy = (H - dh) / 2 + draft.offsetY;
  ctx.imageSmoothingEnabled = true;
  ctx.imageSmoothingQuality = "high";
  ctx.drawImage(img, dx, dy, dw, dh);
  if (withGrid) {
    ctx.save();
    ctx.strokeStyle = "rgba(255,255,255,0.22)";
    ctx.lineWidth = 1;
    for (let i = 1; i <= 2; i += 1) {
      const x = Math.round((W * i) / 3) + 0.5;
      const y = Math.round((H * i) / 3) + 0.5;
      ctx.beginPath();
      ctx.moveTo(x, 0);
      ctx.lineTo(x, H);
      ctx.stroke();
      ctx.beginPath();
      ctx.moveTo(0, y);
      ctx.lineTo(W, y);
      ctx.stroke();
    }
    ctx.strokeStyle = "rgba(255,255,255,0.20)";
    ctx.strokeRect(0.5, 0.5, W - 1, H - 1);
    ctx.restore();
  }
}

function dropzoneHTML(kind, info = {}) {
  const isGif = kind === "gif";
  const shapeWord = info.shapeWord || "round";
  const resLabel = info.resLabel || "320×320";
  return `
    <div class="dropzone" data-dropzone="${kind}" role="button" tabindex="0" aria-label="${isGif ? "Upload a GIF" : "Upload an image"}">
      <div class="dropzone-icon">${icon(isGif ? "film" : "upload", 22)}</div>
      <div class="dropzone-text">
        <strong>${isGif ? "Drop an animated GIF here" : "Drop an image here"} <span>or click to browse</span></strong>
        <small>${isGif ? `GIF · resized for the ${shapeWord} LCD · up to ~24 MB after optimizing` : `PNG, JPG or WebP · any size, framed for the ${shapeWord} ${resLabel} LCD`}</small>
      </div>
    </div>`;
}

export class LcdView {
  constructor(container) {
    this.container = container;
    this.state = store.state;
    this.unit = this.state.settings.unit || "c";
    this.root = null;
    this.source = "liquid";
    this.liveDraft = { template: "thermal", accent: "#22d3ee", refreshInterval: 3, custom: null, widgetId: null, widgetName: null };
    this.imageDraft = null;
    this.gifDraft = null;
    this.selectedBackdrop = null;
    this.busy = false;
    this.busyLabel = "";
    this.brightnessLocal = null;
    this.brightnessPending = null;
    this.brightnessSaving = false;
    this.orientBusy = false;
    this.livePreview = { key: null, url: null, seq: 0 };
    this.thumbCache = new Map();
    this.thumbPending = new Set();
    this.widgetThumbCache = new Map();
    this.widgetThumbPending = new Set();
    this.liveTimer = null;
    this._destroyed = false;
    this._brightnessDebounced = debounce(() => this._flushBrightness(), 220);
    this._syncFromActive();
  }

  // ------------------------------------------------------------------
  // Lifecycle & state sync
  // ------------------------------------------------------------------

  mount() {
    const info = deviceScreenInfo(this.state);
    this.container.innerHTML = `
      <div class="page lcd-page" data-shape="${info.shape}" style="--screen-aspect:${info.aspectCss}">
        <div class="page-head">
          <div>
            <div class="eyebrow">LCD Studio</div>
            <h1>LCD Display</h1>
            <p class="page-sub">Everything shown on your ${escapeHtml(info.model)} LCD (${info.resLabel}). Stage a new look on the left, tune it on the right, then apply it to the cooler.</p>
          </div>
          <div class="page-actions">
            <span class="live-chip live-chip-soft" id="lcd-head-chip">${icon("monitor", 14)}<span>On display: <strong id="lcd-head-active">—</strong></span></span>
          </div>
        </div>

        <div id="lcd-banner" class="ov-banner"></div>

        <div class="lcd-layout">
          <div class="lcd-left">
            <section class="card lcd-stage-card" aria-label="LCD preview">
              <div class="lcd-stage-head">
                <div>
                  <div class="card-kicker">Live preview</div>
                  <div class="stage-title" id="lcd-preview-title">Liquid Temperature</div>
                </div>
                <span class="status-pill status-pill-soft" id="lcd-preview-badge"><i></i><span>On display</span></span>
              </div>
              <div class="lcd-stage">
                <div class="lcd-bezel">
                  <div class="lcd-bezel-inner">
                    <div class="lcd-screen" id="lcd-screen">
                      <div class="lcd-content" id="lcd-content"></div>
                      <div class="lcd-screen-sheen" aria-hidden="true"></div>
                    </div>
                  </div>
                </div>
              </div>
              <div class="lcd-stage-foot">
                <span id="lcd-stage-source">Firmware rendered</span>
                <span class="mono" id="lcd-stage-res">${info.res[0]} × ${info.res[1]} · ${info.edgeLabel}</span>
              </div>
              <div class="lcd-hw-settings">
                <div class="hw-row">
                  <label class="hw-label" for="lcd-brightness"><span>${icon("sun", 16)} Brightness</span><strong id="lcd-brightness-val">70%</strong></label>
                  <input class="range" type="range" id="lcd-brightness" min="0" max="100" step="1" value="70" aria-label="LCD brightness" />
                </div>
                <div class="hw-row hw-row-orient">
                  <div class="hw-label"><span>${icon("rotate", 16)} Orientation</span></div>
                  <div class="segmented segmented-sm orient-seg" id="lcd-orient-seg" role="group" aria-label="LCD orientation">
                    <button type="button" data-orient="0">0°</button>
                    <button type="button" data-orient="90">90°</button>
                    <button type="button" data-orient="180">180°</button>
                    <button type="button" data-orient="270">270°</button>
                  </div>
                </div>
                <p class="hw-hint">Uploaded screens are rotated on your PC to match the pump head, so the preview above reflects exactly what the LCD shows.</p>
                <div class="hw-lock" id="lcd-hw-lock" hidden></div>
              </div>
            </section>
          </div>

          <div class="lcd-right">
            <section class="card source-card">
              <div class="source-head">
                <div>
                  <div class="card-title">Screen source</div>
                  <p class="source-sub">Choose what the LCD shows, then apply it to the cooler.</p>
                </div>
                <span class="status-badge" id="lcd-active-badge"></span>
              </div>
              <div class="source-tabs" id="source-tabs" role="tablist" aria-label="Screen source"></div>
              <div class="source-panel" id="source-panel"></div>
            </section>
          </div>
        </div>

        <section class="saved-section" aria-label="My screens">
          <div class="section-heading">
            <div>
              <h2>My screens</h2>
              <p>Images and GIFs you've uploaded. Re-apply any of them with one click.</p>
            </div>
            <span class="section-count" id="assets-count"></span>
          </div>
          <div class="assets-grid" id="assets-grid"></div>
        </section>

        <input type="file" id="lcd-image-input" accept="image/png,image/jpeg,image/webp" hidden />
        <input type="file" id="lcd-gif-input" accept="image/gif,.gif" hidden />
      </div>
    `;
    this.root = this.container.querySelector(".lcd-page");
    this.bannerRoot = this.root.querySelector("#lcd-banner");
    this.tabsRoot = this.root.querySelector("#source-tabs");
    this.panelRoot = this.root.querySelector("#source-panel");
    this.stageContent = this.root.querySelector("#lcd-content");
    this.imageInput = this.root.querySelector("#lcd-image-input");
    this.gifInput = this.root.querySelector("#lcd-gif-input");
    bindAccessBanner(this.bannerRoot);
    this._bindRoot();
    this._bindFileInputs();
    this._renderAll();
    this.liveTimer = setInterval(() => {
      if (this._destroyed || document.hidden) return;
      if (this.source === "live" && !this.busy) {
        this._fetchLivePreview({ silent: true });
      }
    }, LIVE_PREVIEW_INTERVAL_MS);
  }

  destroy() {
    this._destroyed = true;
    if (this.liveTimer) clearInterval(this.liveTimer);
    this._brightnessDebounced?.cancel?.();
    if (this.livePreview?.url) URL.revokeObjectURL(this.livePreview.url);
    for (const url of this.thumbCache.values()) URL.revokeObjectURL(url);
    this.thumbCache.clear();
    for (const url of this.widgetThumbCache.values()) URL.revokeObjectURL(url);
    this.widgetThumbCache.clear();
    if (this.imageDraft?.objectUrl) URL.revokeObjectURL(this.imageDraft.objectUrl);
    if (this.gifDraft?.objectUrl) URL.revokeObjectURL(this.gifDraft.objectUrl);
  }

  _syncFromActive() {
    const lcd = this.state.lcd || {};
    const mode = lcd.mode || "liquid";
    this.source = activeTabForMode(mode);
    const live = lcd.live || {};
    this.liveDraft = {
      template: live.template || "thermal",
      accent: live.accent || "#22d3ee",
      refreshInterval: Number(live.refreshInterval) || 3,
      custom: live.template === "custom" && live.custom ? JSON.parse(JSON.stringify(live.custom)) : null,
      widgetId: live.template === "custom" ? live.widgetId || null : null,
      widgetName: live.template === "custom" ? live.widgetName || null : null,
    };
    this.selectedBackdrop = mode === "builtin" ? lcd.builtinId || null : null;
    if (this.imageDraft?.objectUrl) URL.revokeObjectURL(this.imageDraft.objectUrl);
    if (this.gifDraft?.objectUrl) URL.revokeObjectURL(this.gifDraft.objectUrl);
    this.imageDraft = null;
    this.gifDraft = null;
    this.brightnessLocal = null;
  }

  _activeSignature(state = this.state) {
    const lcd = state?.lcd || {};
    const live = lcd.live || {};
    const customSig =
      lcd.mode === "live" && live.template === "custom"
        ? [live.custom || null, live.widgetId || null, live.widgetName || null]
        : null;
    return JSON.stringify([lcd.mode, live.template, live.accent, Number(live.refreshInterval), lcd.assetId, lcd.builtinId, customSig]);
  }

  onState(state) {
    if (this._destroyed || !this.root) return;
    const prevSig = this._activeSignature(this.state);
    const newSig = this._activeSignature(state);
    this.state = state;
    this.unit = state.settings.unit || "c";
    if (newSig !== prevSig) {
      this._syncFromActive();
    } else if (this.brightnessLocal !== null) {
      const serverB = Number(state.lcd?.brightness ?? 50);
      if (serverB === this.brightnessLocal || (!this.brightnessSaving && this.brightnessPending === null)) {
        this.brightnessLocal = null;
      }
    }
    this._renderAll();
  }

  // ------------------------------------------------------------------
  // Stage model & previews
  // ------------------------------------------------------------------

  _canApply() {
    const d = this.state.device || {};
    return this.state.demo || (d.found && d.connected && d.access === "ready");
  }

  _previewBrightness() {
    return this.brightnessLocal !== null ? this.brightnessLocal : Number(this.state.lcd?.brightness ?? 50);
  }

  _brightnessFilter(brightness) {
    return `brightness(${(0.25 + 0.75 * clamp(brightness, 0, 100) / 100).toFixed(2)})`;
  }

  _liveKey(draft = this.liveDraft) {
    const customKey = draft.template === "custom" ? `|${JSON.stringify(draft.custom || null)}` : "";
    return `${draft.template}|${draft.accent}|${this.unit}${customKey}`;
  }

  _computeStageModel() {
    const state = this.state;
    const lcd = state.lcd || {};
    const activeMode = lcd.mode || "liquid";
    const canApply = this._canApply();
    const known = lcdIsKnown(state);
    const source = this.source;
    if (source === "liquid") {
      return {
        kind: "liquid",
        valid: true,
        appliedMatch: known && activeMode === "liquid",
        empty: false,
        canApply,
        title: "Liquid Temperature",
        subtitle: known ? "Firmware-rendered · always live" : "Firmware-rendered · preview only until access is granted",
      };
    }
    if (source === "live") {
      const activeLive = lcd.live || {};
      const isCustom = this.liveDraft.template === "custom";
      const activeIsCustom = activeLive.template === "custom";
      const customMatch =
        !isCustom ||
        (activeIsCustom &&
          JSON.stringify(activeLive.custom || null) === JSON.stringify(this.liveDraft.custom || null) &&
          (activeLive.widgetName || "Custom widget") === (this.liveDraft.widgetName || "Custom widget"));
      const appliedMatch =
        known &&
        activeMode === "live" &&
        activeLive.template === this.liveDraft.template &&
        activeLive.accent === this.liveDraft.accent &&
        Number(activeLive.refreshInterval) === Number(this.liveDraft.refreshInterval) &&
        customMatch;
      const tpl = (state.liveTemplates || []).find((t) => t.id === this.liveDraft.template) || { name: "Live Widget" };
      const title = isCustom ? `${this.liveDraft.widgetName || "Custom widget"} · Custom widget` : `${tpl.name} · Live Widget`;
      return {
        kind: "live",
        valid: isCustom ? Boolean(this.liveDraft.custom?.elements?.length) : true,
        appliedMatch,
        empty: false,
        canApply,
        title,
        subtitle: isCustom
          ? `Custom layout · every ${this.liveDraft.refreshInterval}s`
          : `Live render · every ${this.liveDraft.refreshInterval}s`,
      };
    }
    if (source === "image") {
      if (this.imageDraft && this.imageDraft.ready) {
        return {
          kind: "image-draft",
          valid: true,
          appliedMatch: false,
          empty: false,
          canApply,
          title: this.imageDraft.name || "New image",
          subtitle: "New upload · not applied yet",
        };
      }
      if (this.selectedBackdrop) {
        const item = (state.library || []).find((i) => i.id === this.selectedBackdrop);
        const appliedMatch = known && activeMode === "builtin" && lcd.builtinId === this.selectedBackdrop;
        return {
          kind: "builtin",
          valid: true,
          appliedMatch,
          empty: false,
          canApply,
          title: item?.name || "Backdrop",
          subtitle: item?.description || "Built-in backdrop · static",
          url: `/api/library/${encodeURIComponent(this.selectedBackdrop)}.png`,
        };
      }
      if (known && activeMode === "image") {
        const asset = activeAsset(state);
        if (asset) {
          return {
            kind: "active-asset",
            valid: true,
            appliedMatch: true,
            empty: false,
            canApply,
            title: asset.name,
            subtitle: "Saved image · static",
            url: asset.url,
          };
        }
      }
      if (known && activeMode === "builtin") {
        const item = (state.library || []).find((i) => i.id === lcd.builtinId);
        return {
          kind: "builtin",
          valid: true,
          appliedMatch: true,
          empty: false,
          canApply,
          title: item?.name || "Backdrop",
          subtitle: item?.description || "Built-in backdrop · static",
          url: `/api/library/${encodeURIComponent(lcd.builtinId || "aurora")}.png`,
        };
      }
      return {
        kind: "empty",
        valid: false,
        appliedMatch: false,
        empty: true,
        canApply,
        title: "Choose an image",
        subtitle: "Nothing staged yet",
      };
    }
    // gif
    const info = deviceScreenInfo(state);
    if (!info.gifSupported) {
      return {
        kind: "empty",
        valid: false,
        appliedMatch: false,
        empty: true,
        canApply: false,
        title: "GIFs not supported on this model",
        subtitle: "Use a still image or a live widget with a GIF background instead.",
      };
    }
    if (this.gifDraft) {
      return {
        kind: "gif-draft",
        valid: true,
        appliedMatch: false,
        empty: false,
        canApply,
        title: this.gifDraft.name || "Animated GIF",
        subtitle: "New GIF · optimized on upload",
        url: this.gifDraft.objectUrl,
      };
    }
    if (known && activeMode === "gif") {
      const asset = activeAsset(state);
      if (asset) {
        return {
          kind: "active-gif",
          valid: true,
          appliedMatch: true,
          empty: false,
          canApply,
          title: asset.name,
          subtitle: "Loops on the cooler from its own memory",
          url: asset.url,
        };
      }
    }
    return {
      kind: "empty",
      valid: false,
      appliedMatch: false,
      empty: true,
      canApply,
      title: "Choose an animated GIF",
      subtitle: "Nothing staged yet",
    };
  }

  _renderAll() {
    if (!this.root) return;
    const info = deviceScreenInfo(this.state);
    this.root.dataset.shape = info.shape;
    this.root.style.setProperty("--screen-aspect", info.aspectCss);
    this._renderHead();
    this._renderBanner();
    this._renderTabs();
    this._renderSourcePanel();
    this._renderStage();
    this._renderHw();
    this._renderAssets();
    this._afterPanelRender();
  }

  _renderHead() {
    const info = activeScreenInfo(this.state);
    const known = lcdIsKnown(this.state);
    const el = this.root.querySelector("#lcd-head-active");
    if (el) el.textContent = known ? info.title : "Unknown";
    const activeBadge = this.root.querySelector("#lcd-active-badge");
    if (activeBadge) {
      activeBadge.className = `status-badge ${known ? "is-on" : "is-default"}`;
      activeBadge.innerHTML = `<i></i><span>${known ? `Active: ${escapeHtml(info.title)}` : "Display status unavailable"}</span>`;
    }
  }

  _renderBanner() {
    this.bannerRoot.innerHTML = accessBannerHTML(this.state);
    this.bannerRoot.style.display = this.bannerRoot.innerHTML.trim() ? "" : "none";
  }

  _renderTabs() {
    const activeMode = this.state.lcd?.mode || "liquid";
    const activeTab = lcdIsKnown(this.state) ? activeTabForMode(activeMode) : null;
    this.tabsRoot.innerHTML = Object.entries(SOURCE_META)
      .map(([id, meta]) => {
        const staged = this.source === id;
        const onDisplay = activeTab === id;
        return `
          <button type="button" class="source-tab ${staged ? "is-active" : ""}" role="tab" aria-selected="${staged}" data-source-tab="${id}" ${this.busy ? "disabled" : ""}>
            <span class="source-tab-icon">${icon(meta.icon, 18)}</span>
            <span class="source-tab-text"><strong>${meta.label}</strong><small>${meta.desc}</small></span>
            ${onDisplay ? `<span class="source-tab-live" title="Currently on display"><i></i>On LCD</span>` : ""}
          </button>`;
      })
      .join("");
  }

  _applyRowHTML(model) {
    const source = this.source;
    const busy = this.busy;
    let note = "";
    let label = "Apply to LCD";
    let iconName = "upload";
    const hasUpload = (source === "image" && this.imageDraft) || (source === "gif" && this.gifDraft);
    if (source === "liquid") {
      note = model.appliedMatch ? "The cooler is drawing its own liquid temperature screen." : "Switch the LCD back to the firmware temperature screen.";
      label = "Show liquid temperature";
      iconName = "thermometer";
    } else if (source === "live") {
      note = model.appliedMatch ? `Live widget is updating every ${this.liveDraft.refreshInterval}s.` : `Starts pushing live frames every ${this.liveDraft.refreshInterval}s.`;
      label = "Apply live widget";
      iconName = "sparkles";
    } else if (source === "image") {
      if (this.imageDraft) {
        note = `Cropped and resized for the ${deviceScreenInfo(this.state).resLabel} ${deviceScreenInfo(this.state).shapeWord} LCD · uploaded once`;
        label = "Upload & apply image";
        iconName = "upload";
      } else if (this.selectedBackdrop) {
        note = model.appliedMatch ? "This backdrop is showing on the cooler." : "Built-in backdrop · uploaded once";
        label = "Apply backdrop";
        iconName = "image";
      } else if (model.valid) {
        note = "This saved image is showing on the cooler.";
        label = "Currently on display";
        iconName = "image";
      } else {
        note = "Upload an image or choose a backdrop below.";
        label = "Apply image";
        iconName = "image";
      }
    } else {
      if (this.gifDraft) {
        note = `Resized to ${deviceScreenInfo(this.state).resLabel} and optimized before upload`;
        label = "Upload & apply GIF";
        iconName = "upload";
      } else if (model.valid) {
        note = "The cooler loops this GIF from its own memory.";
        label = "Looping on LCD";
        iconName = "film";
      } else {
        note = "Drop an animated GIF to get started.";
        label = "Apply GIF";
        iconName = "film";
      }
    }
    let buttonText = busy ? this.busyLabel || "Applying…" : label;
    if (!busy && model.appliedMatch) buttonText = "Currently on display";
    const disabled = busy || !model.valid || model.appliedMatch || !model.canApply;
    const statusTitle = model.appliedMatch
      ? "Currently on display"
      : !model.canApply
        ? "Hardware access needed"
        : model.empty
          ? "Nothing staged"
          : "Ready to apply";
    const dotClass = model.appliedMatch ? "is-active" : model.empty || !model.canApply ? "is-empty" : "is-staged";
    const lockNote = model.canApply
      ? ""
      : ` <button class="link-btn" type="button" data-goto="settings">Set up hardware access</button>`;
    return `
      <div class="apply-row">
        <div class="apply-info">
          <span class="apply-dot ${dotClass}"></span>
          <div>
            <strong>${statusTitle}</strong>
            <span>${note}${lockNote}</span>
          </div>
        </div>
        <button class="btn btn-primary apply-screen-btn" type="button" data-action="apply-screen" ${disabled ? "disabled" : ""} title="${!model.canApply ? "Hardware access to the cooler is needed first." : ""}">
          ${busy ? '<span class="spinner spinner-sm"></span>' : icon(hasUpload ? "upload" : iconName, 15)}
          <span>${escapeHtml(buttonText)}</span>
        </button>
      </div>`;
  }

  _templateThumbMarkup(tpl, accent, unit) {
    const dev = this.state.device || {};
    const key = `${tpl.id}|${accent}|${unit}|${(dev.resolution || [320, 320]).join("x")}`;
    const cached = this.thumbCache.get(key);
    return `<div class="tpl-thumb">
      <img class="tpl-img ${cached ? "is-loaded" : ""}" data-tpl-thumb="${tpl.id}" data-thumb-key="${escapeHtml(key)}" ${cached ? `src="${cached}"` : ""} alt="" />
      <span class="tpl-check">${icon("check", 12)}</span>
    </div>`;
  }

  _renderSourcePanel() {
    const state = this.state;
    const model = this._computeStageModel();
    const source = this.source;
    const accentObj = (state.accents || []).find((a) => a.hex === this.liveDraft.accent) || { name: "Custom" };
    let html = "";

    if (source === "liquid") {
      html = `
        <div class="liquid-panel">
          <div class="panel-callout">
            <div class="panel-callout-icon">${icon("thermometer", 22)}</div>
            <div>
              <strong>Firmware liquid temperature</strong>
              <p>The cooler renders this screen itself from its built-in coolant sensor. It stays live even when LUMonitor isn't running — the simplest way to always see your temperature.</p>
            </div>
          </div>
          <div class="feature-list">
            <div class="feature-row">${icon("bolt", 17)}<div><strong>Always live</strong><span>Drawn by the cooler firmware — zero USB uploads.</span></div></div>
            <div class="feature-row">${icon("shield", 17)}<div><strong>Never freezes</strong><span>No dependency on the app or your desktop session.</span></div></div>
            <div class="feature-row">${icon("rotate", 17)}<div><strong>Follows orientation</strong><span>The firmware rotates the screen with your orientation setting.</span></div></div>
          </div>
          ${this._applyRowHTML(model)}
        </div>`;
    } else if (source === "live") {
      const savedWidgets = state.widgets || [];
      const isCustomDraft = this.liveDraft.template === "custom";
      const customCards = savedWidgets
        .map((w) => {
          const selected = isCustomDraft && this.liveDraft.widgetId === w.id;
          const key = this._widgetThumbKey(w);
          const cached = this.widgetThumbCache.get(key);
          const count = w.layout?.elements?.length || 0;
          return `
            <div class="custom-widget-card ${selected ? "is-selected" : ""}" data-widget-card="${escapeHtml(w.id)}">
              <button type="button" class="custom-widget-main" data-use-widget="${escapeHtml(w.id)}" aria-pressed="${selected}" title="Use ${escapeHtml(w.name)}">
                <span class="tpl-thumb cw-thumb">
                  <img class="tpl-img ${cached ? "is-loaded" : ""}" data-widget-thumb="${escapeHtml(w.id)}" data-widget-thumb-key="${escapeHtml(key)}" ${cached ? `src="${cached}"` : ""} alt="" />
                  <span class="tpl-check">${icon("check", 12)}</span>
                </span>
                <span class="tpl-text"><strong>${escapeHtml(w.name)}</strong><small>${count} element${count === 1 ? "" : "s"} · custom</small></span>
              </button>
              <span class="cw-actions">
                <button type="button" class="icon-btn" data-edit-widget="${escapeHtml(w.id)}" title="Edit widget" aria-label="Edit ${escapeHtml(w.name)}">${icon("edit", 14)}</button>
                <button type="button" class="icon-btn danger-hover" data-delete-widget="${escapeHtml(w.id)}" title="Delete widget" aria-label="Delete ${escapeHtml(w.name)}">${icon("trash", 14)}</button>
              </span>
            </div>`;
        })
        .join("");
      html = `
        <div class="live-panel">
          <div class="template-head">
            <span class="field-label">Built-in templates</span>
            <span class="field-hint">Customize any template into your own widget</span>
          </div>
          <div class="template-grid">
            ${(state.liveTemplates || [])
              .map((t) => {
                const active = this.liveDraft.template === t.id;
                return `
                  <div class="template-card ${active ? "is-active" : ""}">
                    <button type="button" class="template-main" data-tpl="${t.id}" aria-pressed="${active}">
                      ${this._templateThumbMarkup(t, this.liveDraft.accent, this.unit)}
                      <span class="tpl-text"><strong>${escapeHtml(t.name)}</strong><small>${escapeHtml(t.description)}</small></span>
                    </button>
                    <button type="button" class="template-customize" data-edit-template="${t.id}" title="Use ${escapeHtml(t.name)} as a base for a custom widget">${icon("edit", 12)}<span>Customize</span></button>
                  </div>`;
              })
              .join("")}
          </div>

          <div class="wb-entry-head">
            <div>
              <div class="field-label">My widgets</div>
              <span class="field-hint">Compose your own ${deviceScreenInfo(state).shapeWord} layout with metrics, gauges, bars and text, or customize a built-in template above.</span>
            </div>
            <button type="button" class="btn btn-secondary btn-sm" data-open-builder>${icon("plus", 14)}<span>New widget</span></button>
          </div>
          ${
            savedWidgets.length
              ? `<div class="custom-widget-grid">${customCards}</div>`
              : `<div class="wb-empty">
                  <span class="wb-empty-icon">${icon("palette", 20)}</span>
                  <div><strong>No custom widgets yet</strong><span>Open the builder to arrange sensor values, gauges, fonts and backgrounds inside the ${deviceScreenInfo(state).shapeWord} LCD safe area.</span></div>
                  <button type="button" class="btn btn-primary btn-sm" data-open-builder>${icon("sparkles", 14)}<span>Open builder</span></button>
                </div>`
          }

          <div class="live-options">
            <div>
              <div class="field-label">Accent color</div>
              <div class="accent-row">
                ${(state.accents || [])
                  .map(
                    (a) => `
                  <button type="button" class="swatch ${a.hex === this.liveDraft.accent ? "is-active" : ""}" data-accent="${a.hex}" style="--swatch:${a.hex}" title="${escapeHtml(a.name)}" aria-label="${escapeHtml(a.name)} accent" aria-pressed="${a.hex === this.liveDraft.accent}">
                    ${a.hex === this.liveDraft.accent ? icon("check", 14) : ""}
                  </button>`
                  )
                  .join("")}
                <span class="accent-name">${escapeHtml(accentObj.name)}</span>
              </div>
            </div>
            <div>
              <div class="field-label">Refresh rate</div>
              <div class="segmented segmented-sm refresh-seg" role="group" aria-label="Live refresh interval">
                ${(state.refreshIntervals || [3, 5, 10, 30])
                  .map((sec) => `<button type="button" data-refresh="${sec}" class="${Number(this.liveDraft.refreshInterval) === Number(sec) ? "is-active" : ""}">${sec}s</button>`)
                  .join("")}
              </div>
            </div>
          </div>
          <p class="panel-hint">${icon("info", 14)}<span>Live frames are rendered on your PC and pushed to the LCD. A slower refresh rate keeps USB traffic light; the final frame stays on screen when the app closes.</span></p>
          ${this._applyRowHTML(model)}
        </div>`;
    } else if (source === "image") {
      const info = deviceScreenInfo(state);
      const dropOrEditor = this.imageDraft ? this._cropEditorHTML() : dropzoneHTML("image", info);
      const cards = (state.library || [])
        .map((item) => {
          const selected = this.selectedBackdrop === item.id;
          return `
            <button type="button" class="backdrop-card ${selected ? "is-selected" : ""}" data-backdrop="${item.id}" aria-pressed="${selected}" title="${escapeHtml(item.description)}">
              <span class="backdrop-thumb"><img src="${escapeHtml(item.preview_url)}" alt="${escapeHtml(item.name)}" loading="lazy" /></span>
              <span class="backdrop-name">${escapeHtml(item.name)}</span>
              <span class="backdrop-check">${icon("check", 12)}</span>
            </button>`;
        })
        .join("");
      html = `
        <div class="image-panel">
          ${dropOrEditor}
          <div class="backdrop-head">
            <div class="field-label">Or pick a backdrop</div>
            <span class="field-hint">Procedural · ${info.shapeWord} ${info.resLabel}</span>
          </div>
          <div class="backdrop-grid">${cards}</div>
          ${this._applyRowHTML(model)}
        </div>`;
    } else {
      const info = deviceScreenInfo(state);
      if (!info.gifSupported) {
        html = `
          <div class="gif-panel">
            <div class="panel-callout">
              <div class="panel-callout-icon">${icon("film", 22)}</div>
              <div>
                <strong>Animated GIF files aren't supported on ${escapeHtml(info.model)}</strong>
                <p>This cooler streams rendered frames instead of accepting GIF files from firmware. Use the <strong>Live Widget</strong> tab with a custom widget background GIF, or upload a still image from the Image tab.</p>
              </div>
            </div>
            ${this._applyRowHTML(model)}
          </div>`;
      } else {
        const body = this.gifDraft ? this._gifEditorHTML() : dropzoneHTML("gif", info);
        html = `
          <div class="gif-panel">
            ${body}
            <p class="panel-hint">${icon("info", 14)}<span>GIFs are resized to ${info.resLabel}, rotated to match your orientation and optimized to fit the cooler's ~24 MB LCD memory.</span></p>
            ${this._applyRowHTML(model)}
          </div>`;
      }
    }
    this.panelRoot.innerHTML = html;
  }

  _cropEditorHTML() {
    const d = this.imageDraft;
    const info = deviceScreenInfo(this.state);
    return `
      <div class="crop-editor">
        <div class="crop-canvas-wrap">
          <canvas id="crop-canvas" class="crop-canvas" width="${info.logicalW}" height="${info.logicalH}" tabindex="0" aria-label="${info.shapeWord} image crop — drag to reposition"></canvas>
        </div>
        <div class="crop-controls">
          <div class="crop-row">
            <span class="field-label">Fit</span>
            <div class="segmented segmented-sm crop-fit" role="group" aria-label="Image fit">
              <button type="button" data-fit="cover" class="${d.fit === "cover" ? "is-active" : ""}">Cover</button>
              <button type="button" data-fit="contain" class="${d.fit === "contain" ? "is-active" : ""}">Contain</button>
            </div>
          </div>
          <div class="crop-row crop-slider-row">
            <label class="field-label" for="crop-zoom">Zoom <span id="crop-zoom-val">${Number(d.zoom).toFixed(2)}×</span></label>
            <input class="range range-sm" id="crop-zoom" type="range" min="1" max="3" step="0.01" value="${Number(d.zoom).toFixed(2)}" />
          </div>
          <div class="crop-row crop-name-row">
            <label class="field-label" for="lcd-image-name">Name</label>
            <input class="text-input" id="lcd-image-name" type="text" maxlength="48" value="${escapeHtml(d.name)}" placeholder="Custom image" autocomplete="off" spellcheck="false" />
          </div>
          <div class="crop-actions">
            <span class="crop-tip">${icon("info", 13)} Drag to move · scroll to zoom · ${deviceScreenInfo(this.state).shapeWord} preview</span>
            <div class="crop-buttons">
              <button class="link-btn" type="button" data-action="reset-crop">${icon("refresh", 13)}<span>Reset</span></button>
              <button class="link-btn" type="button" data-action="choose-image">${icon("upload", 13)}<span>Choose another</span></button>
            </div>
          </div>
        </div>
      </div>`;
  }

  _gifEditorHTML() {
    const d = this.gifDraft;
    return `
      <div class="gif-editor">
        <div class="gif-preview" aria-label="Animated GIF preview">
          <img src="${d.objectUrl}" alt="Selected GIF preview" />
        </div>
        <div class="gif-meta">
          <div class="crop-row crop-name-row">
            <label class="field-label" for="lcd-gif-name">Name</label>
            <input class="text-input" id="lcd-gif-name" type="text" maxlength="48" value="${escapeHtml(d.name)}" placeholder="Animated GIF" autocomplete="off" spellcheck="false" />
          </div>
          <div class="gif-file-info">${icon("film", 15)}<span class="gif-file-name" title="${escapeHtml(d.fileName)}">${escapeHtml(d.fileName)}</span><b>${formatBytes(d.size)}</b></div>
          <p class="panel-hint panel-hint-tight">${icon("info", 14)}<span>Optimized for the ${deviceScreenInfo(this.state).resLabel} LCD when you apply it. Up to ~24 MB after resizing; very large GIFs may fail and can be shortened or re-exported at a lower frame rate.</span></p>
          <button class="link-btn" type="button" data-action="choose-gif">${icon("upload", 13)}<span>Choose another GIF</span></button>
        </div>
      </div>`;
  }

  _emptyStageText() {
    if (this.source === "gif") return ["No GIF selected", "Drop an animated GIF in the panel on the right."];
    return ["Choose an image", "Upload a picture or pick one of the built-in backdrops."];
  }

  _renderStage() {
    const model = this._computeStageModel();
    const lcd = this.state.lcd || {};
    const orientation = Number(lcd.orientation ?? 0);
    const brightness = this._previewBrightness();
    const titleEl = this.root.querySelector("#lcd-preview-title");
    const badgeEl = this.root.querySelector("#lcd-preview-badge");
    const sourceEl = this.root.querySelector("#lcd-stage-source");
    const resEl = this.root.querySelector("#lcd-stage-res");
    if (titleEl) titleEl.textContent = model.title;
    if (badgeEl) {
      const cls = model.empty ? "is-muted" : model.appliedMatch ? "" : "is-draft";
      badgeEl.className = `status-pill status-pill-soft ${cls}`;
      const badgeText = model.empty
        ? "Nothing staged"
        : model.appliedMatch
          ? "On display"
          : !model.canApply
            ? "Preview only · access needed"
            : "Preview · not applied";
      badgeEl.innerHTML = `<i></i><span>${badgeText}</span>`;
    }
    if (sourceEl) sourceEl.textContent = model.subtitle || "";
    if (resEl) {
      const info = deviceScreenInfo(this.state);
      resEl.textContent = `${info.res[0]} × ${info.res[1]} · ${info.edgeLabel}`;
    }
    const content = this.stageContent;
    if (!content) return;
    content.style.transform = `rotate(${orientation}deg)`;
    content.style.filter = this._brightnessFilter(brightness);
    content.classList.toggle("is-empty", model.empty);

    if (model.empty) {
      const [a, b] = this._emptyStageText();
      content.innerHTML = `<div class="stage-empty">${icon(this.source === "gif" ? "film" : "image", 36)}<strong>${a}</strong><span>${b}</span></div>`;
      return;
    }
    if (model.kind === "liquid") {
      content.innerHTML = nativeLcdHTML(this.state.readings?.liquid_temp_c, this.unit);
      return;
    }
    if (model.kind === "live") {
      const key = this._liveKey();
      if (this.livePreview.key === key && this.livePreview.url) {
        content.innerHTML = `<img class="lcd-media" id="stage-live-img" src="${this.livePreview.url}" alt="Live widget preview" draggable="false" />`;
      } else {
        content.innerHTML = `<div class="stage-placeholder" id="stage-live-placeholder"><span class="spinner"></span><span>Rendering preview…</span></div>`;
      }
      return;
    }
    if (model.kind === "image-draft") {
      const info = deviceScreenInfo(this.state);
      content.innerHTML = `<canvas class="lcd-media lcd-canvas" id="stage-canvas" width="${info.logicalW}" height="${info.logicalH}" aria-label="Staged image preview"></canvas>`;
      return;
    }
    content.innerHTML = `<img class="lcd-media" src="${escapeHtml(model.url)}" alt="${escapeHtml(model.title)}" draggable="false" />`;
  }

  _renderHw() {
    const lcd = this.state.lcd || {};
    const can = this._canApply();
    const brightness = this._previewBrightness();
    const orientation = Number(lcd.orientation ?? 0);
    const slider = this.root.querySelector("#lcd-brightness");
    const val = this.root.querySelector("#lcd-brightness-val");
    const seg = this.root.querySelector("#lcd-orient-seg");
    const lock = this.root.querySelector("#lcd-hw-lock");
    if (slider) {
      slider.value = String(clamp(brightness, 0, 100));
      slider.disabled = !can;
      slider.style.setProperty("--fill", `${clamp(brightness, 0, 100)}%`);
    }
    if (val) val.textContent = `${Math.round(clamp(brightness, 0, 100))}%`;
    if (seg) {
      seg.classList.toggle("is-busy", this.orientBusy);
      seg.querySelectorAll("[data-orient]").forEach((btn) => {
        const isActive = Number(btn.dataset.orient) === orientation;
        btn.classList.toggle("is-active", isActive);
        btn.disabled = !can || this.orientBusy;
        btn.setAttribute("aria-pressed", String(isActive));
      });
    }
    if (lock) {
      if (can) {
        lock.hidden = true;
        lock.innerHTML = "";
      } else {
        lock.hidden = false;
        lock.innerHTML = `${icon("lock", 14)}<span>Brightness and orientation need hardware access. <button class="link-btn" type="button" data-goto="settings">Open Settings</button></span>`;
      }
    }
  }

  _renderAssets() {
    const state = this.state;
    const assets = state.assets || [];
    const countEl = this.root.querySelector("#assets-count");
    if (countEl) countEl.textContent = assets.length ? `${assets.length} saved screen${assets.length === 1 ? "" : "s"}` : "";
    const grid = this.root.querySelector("#assets-grid");
    if (!grid) return;
    if (!assets.length) {
      grid.innerHTML = `
        <div class="assets-empty">
          <div class="assets-empty-icon">${icon("image", 22)}</div>
          <div><strong>No saved screens yet</strong><span>Images and GIFs you upload from the Image or GIF tabs will be kept here for quick re-use.</span></div>
        </div>`;
      return;
    }
    const lcd = state.lcd || {};
    const can = this._canApply();
    grid.innerHTML = assets
      .map((asset) => {
        const isActive = lcd.mode === asset.kind && lcd.assetId === asset.id;
        const kindLabel = asset.kind === "gif" ? "GIF" : "PNG";
        const meta =
          asset.kind === "gif"
            ? `${formatBytes(asset.size)} · ${asset.frames ? `${asset.frames} frames · ` : ""}animated`
            : `${formatBytes(asset.size)} · static image`;
        return `
          <article class="asset-card ${isActive ? "is-active" : ""}" data-asset-card="${asset.id}">
            <div class="asset-thumb">
              <img src="${escapeHtml(asset.url)}" alt="${escapeHtml(asset.name)}" loading="lazy" />
              <span class="asset-kind">${kindLabel}</span>
              ${isActive ? `<span class="asset-on-lcd">${icon("check", 11)} On LCD</span>` : ""}
            </div>
            <div class="asset-info">
              <div class="asset-name" title="${escapeHtml(asset.name)}">${escapeHtml(asset.name)}</div>
              <div class="asset-meta">${meta}</div>
            </div>
            <div class="asset-actions">
              <button class="btn btn-secondary btn-sm asset-apply" type="button" data-asset-apply="${asset.id}" ${isActive || !can || this.busy ? "disabled" : ""}>${isActive ? "On display" : "Apply"}</button>
              <button class="icon-btn danger-hover" type="button" data-asset-delete="${asset.id}" aria-label="Delete ${escapeHtml(asset.name)}" title="Delete saved screen" ${this.busy ? "disabled" : ""}>${icon("trash", 15)}</button>
            </div>
          </article>`;
      })
      .join("");
  }

  _afterPanelRender() {
    if (this.source === "live") {
      this._ensureTemplateThumbs();
      this._ensureWidgetThumbs();
      this._fetchLivePreview({ silent: false });
    }
    if (this.source === "image" && this.imageDraft?.ready) {
      this._bindCropCanvas();
      this._paintImageDraft();
    }
  }

  // ------------------------------------------------------------------
  // Live preview rendering
  // ------------------------------------------------------------------

  _widgetThumbKey(widget) {
    const dev = this.state.device || {};
    return `${widget.id}|${widget.updatedAt}|${this.liveDraft.accent}|${this.unit}|${(dev.resolution || [320, 320]).join("x")}`;
  }

  _ensureWidgetThumbs() {
    const accent = this.liveDraft.accent;
    const unit = this.unit;
    for (const widget of this.state.widgets || []) {
      const key = this._widgetThumbKey(widget);
      if (this.widgetThumbCache.has(key) || this.widgetThumbPending.has(key)) continue;
      this.widgetThumbPending.add(key);
      apiBlob("/api/lcd/preview", {
        method: "POST",
        body: { template: "custom", accent, unit, custom: widget.layout },
      })
        .then((blob) => {
          if (this._destroyed) return;
          const url = URL.createObjectURL(blob);
          this.widgetThumbCache.set(key, url);
          if (this.widgetThumbCache.size > 24) {
            const oldestKey = this.widgetThumbCache.keys().next().value;
            if (oldestKey && oldestKey !== key) {
              const oldUrl = this.widgetThumbCache.get(oldestKey);
              this.widgetThumbCache.delete(oldestKey);
              if (oldUrl) URL.revokeObjectURL(oldUrl);
            }
          }
          if (!this.root) return;
          this.root.querySelectorAll(`img[data-widget-thumb="${CSS.escape(widget.id)}"]`).forEach((img) => {
            if (img.dataset.widgetThumbKey === key && img.isConnected) {
              img.src = url;
              img.classList.add("is-loaded");
            }
          });
        })
        .catch(() => {})
        .finally(() => this.widgetThumbPending.delete(key));
    }
  }

  _ensureTemplateThumbs() {
    const accent = this.liveDraft.accent;
    const unit = this.unit;
    const dev = this.state.device || {};
    for (const tpl of this.state.liveTemplates || []) {
      const key = `${tpl.id}|${accent}|${unit}|${(dev.resolution || [320, 320]).join("x")}`;
      const cached = this.thumbCache.get(key);
      if (cached) continue;
      if (this.thumbPending.has(key)) continue;
      this.thumbPending.add(key);
      apiBlob("/api/lcd/preview", { method: "POST", body: { template: tpl.id, accent, unit } })
        .then((blob) => {
          if (this._destroyed) return;
          const url = URL.createObjectURL(blob);
          this.thumbCache.set(key, url);
          // Cap cache size to avoid leaking many object URLs while dragging accents.
          if (this.thumbCache.size > 28) {
            const oldestKey = this.thumbCache.keys().next().value;
            if (oldestKey && oldestKey !== key) {
              const oldUrl = this.thumbCache.get(oldestKey);
              this.thumbCache.delete(oldestKey);
              if (oldUrl) URL.revokeObjectURL(oldUrl);
            }
          }
          if (!this.root) return;
          this.root.querySelectorAll(`img[data-tpl-thumb="${tpl.id}"]`).forEach((img) => {
            if (img.dataset.thumbKey === key && img.isConnected) {
              img.src = url;
              img.classList.add("is-loaded");
            }
          });
        })
        .catch(() => {})
        .finally(() => this.thumbPending.delete(key));
    }
  }

  async _fetchLivePreview({ silent = false } = {}) {
    if (this._destroyed || this.source !== "live") return;
    const key = this._liveKey();
    const seq = ++this.livePreview.seq;
    if (!silent) {
      // Invalidate stale preview for the new selection.
      if (this.livePreview.key !== key) {
        if (this.livePreview.url) URL.revokeObjectURL(this.livePreview.url);
        this.livePreview = { key, url: null, seq };
        this._updateStageLivePlaceholder();
      }
    }
    try {
      const previewBody = { template: this.liveDraft.template, accent: this.liveDraft.accent, unit: this.unit };
      if (this.liveDraft.template === "custom") previewBody.custom = this.liveDraft.custom;
      const blob = await apiBlob("/api/lcd/preview", { method: "POST", body: previewBody });
      if (this._destroyed || seq !== this.livePreview.seq || this.source !== "live") return;
      const url = URL.createObjectURL(blob);
      const old = this.livePreview.url;
      this.livePreview = { key, url, seq };
      if (old) URL.revokeObjectURL(old);
      this._setStageLiveImage(url);
    } catch (_err) {
      if (seq === this.livePreview.seq && this.source === "live") {
        this._setStageLiveError();
      }
    }
  }

  _updateStageLivePlaceholder() {
    if (this.source !== "live" || !this.stageContent) return;
    const key = this._liveKey();
    if (this.livePreview.key === key && this.livePreview.url) {
      this._setStageLiveImage(this.livePreview.url);
    } else {
      this.stageContent.innerHTML = `<div class="stage-placeholder" id="stage-live-placeholder"><span class="spinner"></span><span>Rendering preview…</span></div>`;
    }
  }

  _setStageLiveImage(url) {
    if (!this.stageContent || this.source !== "live") return;
    let img = this.stageContent.querySelector("#stage-live-img");
    if (!img) {
      if (this.livePreview.key !== this._liveKey()) return;
      this.stageContent.innerHTML = `<img class="lcd-media" id="stage-live-img" src="${url}" alt="Live widget preview" draggable="false" />`;
      img = this.stageContent.querySelector("#stage-live-img");
    } else {
      img.src = url;
    }
  }

  _setStageLiveError() {
    if (!this.stageContent || this.source !== "live") return;
    this.stageContent.innerHTML = `<div class="stage-placeholder is-error">${icon("alert", 22)}<span>Could not render preview</span></div>`;
  }

  // ------------------------------------------------------------------
  // Crop editor
  // ------------------------------------------------------------------

  _clampImageDraft() {
    const d = this.imageDraft;
    if (!d?.img) return;
    const info = deviceScreenInfo(this.state);
    const W = info.logicalW;
    const H = info.logicalH;
    const iw = d.img.naturalWidth || 1;
    const ih = d.img.naturalHeight || 1;
    const base = d.fit === "contain" ? Math.min(W / iw, H / ih) : Math.max(W / iw, H / ih);
    const scale = base * d.zoom;
    const maxX = Math.max(0, (iw * scale - W) / 2);
    const maxY = Math.max(0, (ih * scale - H) / 2);
    d.offsetX = clamp(d.offsetX, -maxX, maxX);
    d.offsetY = clamp(d.offsetY, -maxY, maxY);
  }

  _paintImageDraft() {
    const d = this.imageDraft;
    if (!d?.ready || !this.root) return;
    const stage = this.root.querySelector("#stage-canvas");
    if (stage) drawCropped(stage, d, false);
    const editor = this.root.querySelector("#crop-canvas");
    if (editor) drawCropped(editor, d, true);
  }

  _syncCropControls() {
    const d = this.imageDraft;
    if (!d || !this.root) return;
    const zoom = this.root.querySelector("#crop-zoom");
    const zoomVal = this.root.querySelector("#crop-zoom-val");
    if (zoom) {
      zoom.value = Number(d.zoom).toFixed(2);
      const pct = ((d.zoom - 1) / 2) * 100;
      zoom.style.setProperty("--fill", `${clamp(pct, 0, 100)}%`);
    }
    if (zoomVal) zoomVal.textContent = `${Number(d.zoom).toFixed(2)}×`;
    this.root.querySelectorAll("[data-fit]").forEach((btn) => btn.classList.toggle("is-active", btn.dataset.fit === d.fit));
  }

  _bindCropCanvas() {
    const canvas = this.root.querySelector("#crop-canvas");
    const d = this.imageDraft;
    if (!canvas || !d) return;
    let drag = null;
    canvas.addEventListener("pointerdown", (event) => {
      if (event.button !== 0) return;
      event.preventDefault();
      canvas.setPointerCapture?.(event.pointerId);
      drag = { x: event.clientX, y: event.clientY, ox: d.offsetX, oy: d.offsetY };
      canvas.classList.add("is-dragging");
    });
    canvas.addEventListener("pointermove", (event) => {
      if (!drag) return;
      const rect = canvas.getBoundingClientRect();
      const info = deviceScreenInfo(this.state);
      const scaleX = info.logicalW / Math.max(1, rect.width);
      const scaleY = info.logicalH / Math.max(1, rect.height);
      d.offsetX = drag.ox + (event.clientX - drag.x) * scaleX;
      d.offsetY = drag.oy + (event.clientY - drag.y) * scaleY;
      this._clampImageDraft();
      this._paintImageDraft();
    });
    const endDrag = (event) => {
      if (!drag) return;
      drag = null;
      canvas.classList.remove("is-dragging");
      try {
        canvas.releasePointerCapture?.(event.pointerId);
      } catch (_err) {
        // ignore
      }
    };
    canvas.addEventListener("pointerup", endDrag);
    canvas.addEventListener("pointercancel", endDrag);
    canvas.addEventListener(
      "wheel",
      (event) => {
        event.preventDefault();
        const delta = event.deltaY < 0 ? 0.08 : -0.08;
        d.zoom = clamp(Math.round((d.zoom + delta) * 100) / 100, 1, 3);
        this._clampImageDraft();
        this._syncCropControls();
        this._paintImageDraft();
      },
      { passive: false }
    );
    // Initial slider fill
    const zoom = this.root.querySelector("#crop-zoom");
    if (zoom) {
      const pct = ((d.zoom - 1) / 2) * 100;
      zoom.style.setProperty("--fill", `${clamp(pct, 0, 100)}%`);
    }
  }

  async _cropPngBase64() {
    let canvas = this.root.querySelector("#stage-canvas");
    if (!canvas) {
      const info = deviceScreenInfo(this.state);
      canvas = document.createElement("canvas");
      canvas.width = info.logicalW;
      canvas.height = info.logicalH;
    }
    drawCropped(canvas, this.imageDraft, false);
    const blob = await new Promise((resolve, reject) => {
      canvas.toBlob((b) => (b ? resolve(b) : reject(new Error("Could not encode the cropped image"))), "image/png");
    });
    return blobToBase64(blob);
  }

  // ------------------------------------------------------------------
  // File input handling
  // ------------------------------------------------------------------

  _bindFileInputs() {
    this.imageInput.addEventListener("change", () => {
      const file = this.imageInput.files?.[0];
      this.imageInput.value = "";
      if (file) this._handleImageFile(file);
    });
    this.gifInput.addEventListener("change", () => {
      const file = this.gifInput.files?.[0];
      this.gifInput.value = "";
      if (file) this._handleGifFile(file);
    });
  }

  _handleImageFile(file) {
    if (this.busy || !file) return;
    if (file.type === "image/gif" || /\.gif$/i.test(file.name)) {
      toast("That's a GIF — switch to the GIF tab to upload animated images.", "info");
      return;
    }
    const allowed = ["image/png", "image/jpeg", "image/jpg", "image/webp"];
    if (file.type && !allowed.includes(file.type) && !/\.(png|jpe?g|webp)$/i.test(file.name)) {
      toast("Unsupported image type. Choose a PNG, JPG or WebP file.", "error");
      return;
    }
    if (file.size > MAX_IMAGE_FILE) {
      toast("That image is larger than 40 MB. Resize it first, then try again.", "error");
      return;
    }
    const objectUrl = URL.createObjectURL(file);
    const img = new Image();
    img.onload = () => {
      if (this._destroyed) {
        URL.revokeObjectURL(objectUrl);
        return;
      }
      if (!img.naturalWidth || !img.naturalHeight) {
        URL.revokeObjectURL(objectUrl);
        toast("That image could not be decoded.", "error");
        return;
      }
      if (this.imageDraft?.objectUrl) URL.revokeObjectURL(this.imageDraft.objectUrl);
      const baseName = file.name.replace(/\.[^.]+$/, "").slice(0, 48).trim() || "Custom image";
      this.imageDraft = {
        img,
        objectUrl,
        name: baseName,
        fileName: file.name,
        zoom: 1,
        offsetX: 0,
        offsetY: 0,
        fit: "cover",
        ready: true,
      };
      this.selectedBackdrop = null;
      this.source = "image";
      this._renderAll();
    };
    img.onerror = () => {
      URL.revokeObjectURL(objectUrl);
      toast("That image could not be read. Try a different PNG, JPG or WebP.", "error");
    };
    img.src = objectUrl;
  }

  _handleGifFile(file) {
    if (this.busy || !file) return;
    if (!deviceScreenInfo(this.state).gifSupported) {
      toast("This cooler's LCD doesn't support firmware GIF files. Use a live widget with a GIF background instead.", "info", { duration: 3200 });
      return;
    }
    const isGif = file.type === "image/gif" || /\.gif$/i.test(file.name);
    if (!isGif) {
      toast("Choose an animated GIF file (.gif).", "error");
      return;
    }
    if (file.size > MAX_GIF_FILE) {
      toast(`That GIF is ${formatBytes(file.size)}. The upload limit is 30 MB before optimization.`, "error");
      return;
    }
    if (this.gifDraft?.objectUrl) URL.revokeObjectURL(this.gifDraft.objectUrl);
    const objectUrl = URL.createObjectURL(file);
    const baseName = file.name.replace(/\.[^.]+$/, "").slice(0, 48).trim() || "Animated GIF";
    this.gifDraft = {
      file,
      objectUrl,
      name: baseName,
      fileName: file.name,
      size: file.size,
    };
    this.source = "gif";
    this._renderAll();
  }

  // ------------------------------------------------------------------
  // Apply actions
  // ------------------------------------------------------------------

  async _applyCurrent() {
    if (this.busy) return;
    const model = this._computeStageModel();
    if (!model.valid || model.appliedMatch || !model.canApply) return;
    const source = this.source;
    this.busy = true;
    this.busyLabel =
      source === "gif" && this.gifDraft
        ? "Optimizing GIF…"
        : source === "image" && this.imageDraft
          ? "Uploading image…"
          : "Applying…";
    this._renderTabs();
    this._renderApplyRowOnly();
    try {
      let body;
      if (source === "liquid") {
        body = { type: "liquid" };
      } else if (source === "live") {
        body = {
          type: "live",
          template: this.liveDraft.template,
          accent: this.liveDraft.accent,
          refreshInterval: Number(this.liveDraft.refreshInterval),
        };
        if (this.liveDraft.template === "custom") {
          body.custom = this.liveDraft.custom;
          body.widgetId = this.liveDraft.widgetId;
          body.widgetName = this.liveDraft.widgetName;
        }
      } else if (source === "image") {
        if (this.imageDraft) {
          const pngBase64 = await this._cropPngBase64();
          body = { type: "image", pngBase64, name: this.imageDraft.name || "Custom image" };
        } else if (this.selectedBackdrop) {
          body = { type: "builtin", id: this.selectedBackdrop };
        } else {
          throw new Error("Choose an image first.");
        }
      } else {
        if (!this.gifDraft) throw new Error("Choose a GIF first.");
        this.busyLabel = "Optimizing GIF…";
        this._renderApplyRowOnly();
        const dataUrl = await fileToDataUrl(this.gifDraft.file);
        const base64 = dataUrl.includes(",") ? dataUrl.slice(dataUrl.indexOf(",") + 1) : dataUrl;
        body = { type: "gif", gifBase64: base64, name: this.gifDraft.name || "Animated GIF" };
      }
      this.busyLabel = "Uploading to LCD…";
      this._renderApplyRowOnly();
      const state = await api("/api/lcd/screen", { method: "POST", body });
      this.busy = false;
      this.busyLabel = "";
      applyState(state);
      const msg =
        source === "liquid"
          ? "Your cooler is now showing its firmware liquid temperature screen."
          : source === "live"
            ? `Live widget applied — refreshing every ${this.liveDraft.refreshInterval}s.`
            : source === "image" && body.type === "image"
              ? `Image “${state.lcd?.activeTitle || "Custom image"}” uploaded to the LCD.`
              : source === "gif"
                ? `GIF “${state.lcd?.activeTitle || "Animated GIF"}” is now looping on the LCD.`
                : `${state.lcd?.activeTitle || "Backdrop"} is now showing on the LCD.`;
      toast(msg, "success", { title: "LCD updated", duration: 3600 });
    } catch (err) {
      this.busy = false;
      this.busyLabel = "";
      toast(err.message || "Could not apply the screen to the LCD.", "error");
      this._renderAll();
    }
  }

  _renderApplyRowOnly() {
    if (!this.root) return;
    const row = this.panelRoot.querySelector(".apply-row");
    if (!row) {
      this._renderSourcePanel();
      return;
    }
    const wrapper = document.createElement("div");
    wrapper.innerHTML = this._applyRowHTML(this._computeStageModel());
    row.replaceWith(wrapper.firstElementChild);
  }

  async _openBuilder(widgetId) {
    if (this.busy) return;
    const widget = widgetId ? (this.state.widgets || []).find((w) => w.id === widgetId) || null : null;
    await openWidgetBuilder({
      widget,
      accent: this.liveDraft.accent,
      unit: this.unit,
      refreshInterval: this.liveDraft.refreshInterval,
    });
    if (this._destroyed || !this.root) return;
    // Refresh the Live panel with any newly saved widgets and the active state.
    this.source = "live";
    this._renderAll();
  }

  async _openBuilderFromTemplate(templateId) {
    if (this.busy) return;
    const tpl = (this.state.liveTemplates || []).find((t) => t.id === templateId);
    try {
      const res = await api("/api/widgets/from-template", {
        method: "POST",
        body: { template: templateId, accent: this.liveDraft.accent, unit: this.unit },
      });
      if (this._destroyed || !this.root) return;
      await openWidgetBuilder({
        widget: { name: `${tpl?.name || "Template"} Custom`, layout: res.layout },
        accent: this.liveDraft.accent,
        unit: this.unit,
        refreshInterval: this.liveDraft.refreshInterval,
      });
      if (this._destroyed || !this.root) return;
      this.source = "live";
      this._renderAll();
    } catch (err) {
      toast(err.message || "Could not load the template into the widget builder.", "error");
    }
  }

  _useWidget(widgetId) {
    if (this.busy) return;
    const widget = (this.state.widgets || []).find((w) => w.id === widgetId);
    if (!widget) return;
    this.liveDraft.template = "custom";
    this.liveDraft.custom = JSON.parse(JSON.stringify(widget.layout));
    this.liveDraft.widgetId = widget.id;
    this.liveDraft.widgetName = widget.name;
    this.source = "live";
    this._renderAll();
  }

  async _deleteWidget(widgetId) {
    if (this.busy) return;
    const widget = (this.state.widgets || []).find((w) => w.id === widgetId);
    if (!widget) return;
    const ok = await confirmModal({
      title: `Delete widget “${widget.name}”?`,
      message:
        "This removes the saved custom widget from your library. If it is currently showing on the LCD, the cooler keeps drawing its last layout until you apply another screen.",
      confirmLabel: "Delete widget",
      danger: true,
      iconName: "trash",
    });
    if (!ok) return;
    try {
      const state = await api(`/api/widgets/${encodeURIComponent(widgetId)}`, { method: "DELETE" });
      if (this.liveDraft.widgetId === widgetId) this.liveDraft.widgetId = null;
      applyState(state);
      toast(`Deleted custom widget “${widget.name}”.`, "success", { duration: 2600 });
    } catch (err) {
      toast(err.message || "Could not delete the custom widget.", "error");
    }
  }

  async _applyAsset(assetId) {
    if (this.busy) return;
    const asset = (this.state.assets || []).find((a) => a.id === assetId);
    if (!asset) return;
    this.busy = true;
    this.busyLabel = asset.kind === "gif" ? "Uploading GIF…" : "Uploading image…";
    this._renderApplyRowOnly();
    this._renderAssets();
    try {
      const state = await api("/api/lcd/screen", { method: "POST", body: { type: "asset", assetId } });
      this.busy = false;
      this.busyLabel = "";
      applyState(state);
      toast(`“${asset.name}” is now showing on the LCD.`, "success", { title: "Screen applied", duration: 3000 });
    } catch (err) {
      this.busy = false;
      this.busyLabel = "";
      toast(err.message || "Could not apply the saved screen.", "error");
      this._renderAll();
    }
  }

  async _deleteAsset(assetId) {
    if (this.busy) return;
    const asset = (this.state.assets || []).find((a) => a.id === assetId);
    if (!asset) return;
    const ok = await confirmModal({
      title: `Delete “${asset.name}”?`,
      message:
        "This removes the saved screen from LUMonitor. If it's currently on the LCD, the display will switch back to the liquid temperature screen.",
      confirmLabel: "Delete screen",
      danger: true,
      iconName: "trash",
    });
    if (!ok) return;
    try {
      const state = await api(`/api/assets/${encodeURIComponent(assetId)}`, { method: "DELETE" });
      applyState(state);
      toast(`Removed “${asset.name}”.`, "success", { duration: 2600 });
    } catch (err) {
      toast(err.message || "Could not delete the saved screen.", "error");
    }
  }

  // ------------------------------------------------------------------
  // Brightness & orientation
  // ------------------------------------------------------------------

  _onBrightnessInput(value) {
    if (!this._canApply() || this.orientBusy) return;
    const b = clamp(Math.round(Number(value)), 0, 100);
    this.brightnessLocal = b;
    const val = this.root.querySelector("#lcd-brightness-val");
    const slider = this.root.querySelector("#lcd-brightness");
    if (val) val.textContent = `${b}%`;
    if (slider) slider.style.setProperty("--fill", `${b}%`);
    if (this.stageContent) this.stageContent.style.filter = this._brightnessFilter(b);
    this.brightnessPending = b;
    this._brightnessDebounced();
  }

  async _flushBrightness() {
    if (this.brightnessSaving || this.brightnessPending === null) return;
    this.brightnessSaving = true;
    while (this.brightnessPending !== null) {
      const value = this.brightnessPending;
      this.brightnessPending = null;
      try {
        const state = await api("/api/lcd/brightness", { method: "POST", body: { value } });
        if (this._destroyed) break;
        if (this.brightnessPending === null && this.brightnessLocal === value) {
          this.brightnessLocal = null;
        }
        applyState(state);
      } catch (err) {
        this.brightnessLocal = null;
        this.brightnessPending = null;
        toast(err.message || "Could not change the LCD brightness.", "error");
        if (this.root) this._renderHw();
        break;
      }
    }
    this.brightnessSaving = false;
  }

  async _setOrientation(value) {
    if (this.orientBusy || !this._canApply() || this.busy) return;
    const orientation = Number(value);
    if (Number(this.state.lcd?.orientation ?? 0) === orientation) return;
    this.orientBusy = true;
    this._renderHw();
    this.stageContent.style.transform = `rotate(${orientation}deg)`;
    try {
      const state = await api("/api/lcd/orientation", { method: "POST", body: { value: orientation } });
      if (this._destroyed) return;
      this.orientBusy = false;
      applyState(state);
      const model = this._computeStageModel();
      if (!model.appliedMatch) {
        toast(`Orientation set to ${orientation}°. Your staged screen will upload rotated.`, "info", { duration: 3000 });
      } else {
        toast(`LCD orientation set to ${orientation}°.`, "success", { duration: 2400 });
      }
    } catch (err) {
      this.orientBusy = false;
      this.stageContent.style.transform = `rotate(${this.state.lcd?.orientation ?? 0}deg)`;
      this._renderHw();
      toast(err.message || "Could not rotate the LCD.", "error");
    }
  }

  // ------------------------------------------------------------------
  // DOM events
  // ------------------------------------------------------------------

  _bindRoot() {
    this.root.addEventListener("click", async (event) => {
      const tab = event.target.closest("[data-source-tab]");
      if (tab) {
        if (this.busy) return;
        const next = tab.dataset.sourceTab;
        if (!SOURCE_META[next] || next === this.source) return;
        this.source = next;
        if (next === "image") {
          const lcd = this.state.lcd || {};
          if (!this.imageDraft && !this.selectedBackdrop && lcd.mode === "builtin") {
            this.selectedBackdrop = lcd.builtinId || null;
          }
        }
        if (next === "live") {
          this._fetchLivePreview({ silent: false });
        }
        this._renderAll();
        return;
      }

      const editTemplateBtn = event.target.closest("[data-edit-template]");
      if (editTemplateBtn) {
        await this._openBuilderFromTemplate(editTemplateBtn.dataset.editTemplate);
        return;
      }
      const tplBtn = event.target.closest("[data-tpl]");
      if (tplBtn) {
        if (this.busy) return;
        this.liveDraft.template = tplBtn.dataset.tpl;
        this.liveDraft.custom = null;
        this.liveDraft.widgetId = null;
        this.liveDraft.widgetName = null;
        this.source = "live";
        this._renderAll();
        return;
      }
      const openBuilderBtn = event.target.closest("[data-open-builder]");
      if (openBuilderBtn) {
        await this._openBuilder(null);
        return;
      }
      const editWidgetBtn = event.target.closest("[data-edit-widget]");
      if (editWidgetBtn) {
        await this._openBuilder(editWidgetBtn.dataset.editWidget);
        return;
      }
      const deleteWidgetBtn = event.target.closest("[data-delete-widget]");
      if (deleteWidgetBtn) {
        await this._deleteWidget(deleteWidgetBtn.dataset.deleteWidget);
        return;
      }
      const useWidgetBtn = event.target.closest("[data-use-widget]");
      if (useWidgetBtn) {
        this._useWidget(useWidgetBtn.dataset.useWidget);
        return;
      }
      const accentBtn = event.target.closest("[data-accent]");
      if (accentBtn) {
        if (this.busy) return;
        const hex = accentBtn.dataset.accent;
        if (hex === this.liveDraft.accent) return;
        this.liveDraft.accent = hex;
        this.source = "live";
        this._renderAll();
        return;
      }
      const refreshBtn = event.target.closest("[data-refresh]");
      if (refreshBtn) {
        if (this.busy) return;
        this.liveDraft.refreshInterval = Number(refreshBtn.dataset.refresh);
        this.source = "live";
        this._renderAll();
        return;
      }
      const backdrop = event.target.closest("[data-backdrop]");
      if (backdrop) {
        if (this.busy) return;
        const id = backdrop.dataset.backdrop;
        if (this.imageDraft?.objectUrl) {
          URL.revokeObjectURL(this.imageDraft.objectUrl);
          this.imageDraft = null;
        }
        this.selectedBackdrop = id;
        this.source = "image";
        this._renderAll();
        return;
      }
      const fitBtn = event.target.closest("[data-fit]");
      if (fitBtn) {
        const d = this.imageDraft;
        if (!d) return;
        d.fit = fitBtn.dataset.fit === "contain" ? "contain" : "cover";
        d.zoom = 1;
        d.offsetX = 0;
        d.offsetY = 0;
        this._syncCropControls();
        this._paintImageDraft();
        return;
      }
      const action = event.target.closest("[data-action]");
      if (action) {
        const name = action.dataset.action;
        if (name === "apply-screen") {
          await this._applyCurrent();
          return;
        }
        if (name === "choose-image") {
          this.imageInput?.click();
          return;
        }
        if (name === "choose-gif") {
          this.gifInput?.click();
          return;
        }
        if (name === "reset-crop") {
          const d = this.imageDraft;
          if (!d) return;
          d.zoom = 1;
          d.offsetX = 0;
          d.offsetY = 0;
          this._syncCropControls();
          this._paintImageDraft();
          return;
        }
      }
      const orientBtn = event.target.closest("[data-orient]");
      if (orientBtn) {
        await this._setOrientation(Number(orientBtn.dataset.orient));
        return;
      }
      const assetApply = event.target.closest("[data-asset-apply]");
      if (assetApply) {
        await this._applyAsset(assetApply.dataset.assetApply);
        return;
      }
      const assetDelete = event.target.closest("[data-asset-delete]");
      if (assetDelete) {
        await this._deleteAsset(assetDelete.dataset.assetDelete);
        return;
      }
      const zone = event.target.closest(".dropzone");
      if (zone) {
        if (this.busy) return;
        if (zone.dataset.dropzone === "gif") this.gifInput?.click();
        else this.imageInput?.click();
        return;
      }
      const goto = event.target.closest("[data-goto]");
      if (goto) {
        navigate(goto.dataset.goto);
        return;
      }
    });

    this.root.addEventListener("input", (event) => {
      const target = event.target;
      if (target.id === "lcd-brightness") {
        this._onBrightnessInput(target.value);
        return;
      }
      if (target.id === "crop-zoom") {
        const d = this.imageDraft;
        if (!d) return;
        d.zoom = clamp(Number(target.value) || 1, 1, 3);
        const pct = ((d.zoom - 1) / 2) * 100;
        target.style.setProperty("--fill", `${pct}%`);
        const zoomVal = this.root.querySelector("#crop-zoom-val");
        if (zoomVal) zoomVal.textContent = `${d.zoom.toFixed(2)}×`;
        this._clampImageDraft();
        this._paintImageDraft();
        return;
      }
      if (target.id === "lcd-image-name") {
        if (this.imageDraft) {
          this.imageDraft.name = target.value;
          const title = this.root.querySelector("#lcd-preview-title");
          if (title) title.textContent = target.value.trim() || "Custom image";
        }
        return;
      }
      if (target.id === "lcd-gif-name") {
        if (this.gifDraft) {
          this.gifDraft.name = target.value;
          const title = this.root.querySelector("#lcd-preview-title");
          if (title) title.textContent = target.value.trim() || "Animated GIF";
        }
        return;
      }
    });

    this.root.addEventListener("keydown", (event) => {
      if ((event.key === "Enter" || event.key === " ") && event.target.matches(".dropzone")) {
        event.preventDefault();
        event.target.click();
      }
    });

    // Drag & drop
    this.root.addEventListener("dragover", (event) => {
      const zone = event.target.closest(".dropzone");
      if (!zone) return;
      event.preventDefault();
      if (event.dataTransfer) event.dataTransfer.dropEffect = "copy";
      zone.classList.add("is-dragover");
    });
    this.root.addEventListener("dragleave", (event) => {
      const zone = event.target.closest(".dropzone");
      if (zone && !zone.contains(event.relatedTarget)) zone.classList.remove("is-dragover");
    });
    this.root.addEventListener("drop", (event) => {
      const zone = event.target.closest(".dropzone");
      if (!zone) return;
      event.preventDefault();
      zone.classList.remove("is-dragover");
      if (this.busy) return;
      const file = event.dataTransfer?.files?.[0];
      if (!file) return;
      if (zone.dataset.dropzone === "gif") this._handleGifFile(file);
      else this._handleImageFile(file);
    });
  }
}
