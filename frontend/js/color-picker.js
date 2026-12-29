// In-app colour picker with saturation/value field, hue slider, presets and a
// working screen eyedropper.  Replaces native <input type="color"> so the
// builder keeps its own state and Chromium's popup eyedropper (which asks for
// screen share and closes itself) is never involved.

import { icon } from "./icons.js";
import { escapeHtml } from "./utils.js";

const PRESETS = [
  "#ffffff", "#f4f7fc", "#cbd5e1", "#93a1b9", "#64748b", "#1f2937", "#000000",
  "#22d3ee", "#38bdf8", "#3b82f6", "#6366f1", "#8b5cf6", "#d946ef", "#ec4899",
  "#fb7185", "#ef4444", "#f97316", "#f59e0b", "#fde047", "#84cc16", "#22c55e", "#14b8a6",
];
const RECENT_KEY = "kcRecentColors";

const HEX6_RE = /^#[0-9a-fA-F]{6}$/;

export function isHexColor(value) {
  return typeof value === "string" && HEX6_RE.test(value.trim());
}

export function normalizeHexInput(value) {
  let text = String(value || "").trim();
  if (!text) return null;
  if (!text.startsWith("#")) text = "#" + text;
  if (/^#[0-9a-fA-F]{3}$/.test(text)) {
    return "#" + text.slice(1).split("").map((ch) => ch + ch).join("").toLowerCase();
  }
  if (HEX6_RE.test(text)) return text.toLowerCase();
  return null;
}

export function brightenHex(hex, amount = 0.32) {
  const rgb = hexToRgb(hex);
  if (!rgb) return "#1f3b66";
  const mix = (v) => Math.round(v + (255 - v) * amount);
  return rgbToHex(mix(rgb.r), mix(rgb.g), mix(rgb.b));
}

function hexToRgb(hex) {
  const norm = normalizeHexInput(hex);
  if (!norm) return null;
  return {
    r: parseInt(norm.slice(1, 3), 16),
    g: parseInt(norm.slice(3, 5), 16),
    b: parseInt(norm.slice(5, 7), 16),
  };
}

function rgbToHex(r, g, b) {
  const to = (v) => Math.max(0, Math.min(255, Math.round(v))).toString(16).padStart(2, "0");
  return `#${to(r)}${to(g)}${to(b)}`;
}

function rgbToHsv(r, g, b) {
  const rn = r / 255;
  const gn = g / 255;
  const bn = b / 255;
  const max = Math.max(rn, gn, bn);
  const min = Math.min(rn, gn, bn);
  const d = max - min;
  let h = 0;
  if (d > 0.00001) {
    if (max === rn) h = ((gn - bn) / d) % 6;
    else if (max === gn) h = (bn - rn) / d + 2;
    else h = (rn - gn) / d + 4;
    h *= 60;
    if (h < 0) h += 360;
  }
  return { h, s: max <= 0 ? 0 : d / max, v: max };
}

function hsvToRgb(h, s, v) {
  const hh = ((h % 360) + 360) % 360;
  const c = v * s;
  const x = c * (1 - Math.abs(((hh / 60) % 2) - 1));
  const m = v - c;
  let rp = 0;
  let gp = 0;
  let bp = 0;
  if (hh < 60) [rp, gp, bp] = [c, x, 0];
  else if (hh < 120) [rp, gp, bp] = [x, c, 0];
  else if (hh < 180) [rp, gp, bp] = [0, c, x];
  else if (hh < 240) [rp, gp, bp] = [0, x, c];
  else if (hh < 300) [rp, gp, bp] = [x, 0, c];
  else [rp, gp, bp] = [c, 0, x];
  return { r: (rp + m) * 255, g: (gp + m) * 255, b: (bp + m) * 255 };
}

function hsvToHex(hsv) {
  const { r, g, b } = hsvToRgb(hsv.h, hsv.s, hsv.v);
  return rgbToHex(r, g, b);
}

function readRecentColors() {
  try {
    const raw = JSON.parse(localStorage.getItem(RECENT_KEY) || "[]");
    if (Array.isArray(raw)) return raw.filter(isHexColor).slice(0, 10);
  } catch (_err) {
    // ignore storage errors
  }
  return [];
}

function rememberColor(hex) {
  try {
    const next = [hex, ...readRecentColors().filter((c) => c !== hex)].slice(0, 10);
    localStorage.setItem(RECENT_KEY, JSON.stringify(next));
  } catch (_err) {
    // ignore storage errors
  }
}

export function openColorPicker({ initial = "#22d3ee", title = "Choose color" } = {}) {
  const startHex = normalizeHexInput(initial) || "#22d3ee";
  const startRgb = hexToRgb(startHex);
  const hsv = rgbToHsv(startRgb.r, startRgb.g, startRgb.b);
  hsv.v = Math.max(hsv.v, 0.2);
  let currentHex = startHex;
  let closed = false;

  return new Promise((resolve) => {
    const layer = document.createElement("div");
    layer.className = "cp-layer";
    layer.innerHTML = `
      <div class="cp-dialog" role="dialog" aria-modal="true" aria-label="${escapeHtml(title)}">
        <div class="cp-head">
          <div class="cp-title">${icon("palette", 16)}<strong>${escapeHtml(title)}</strong></div>
          <button type="button" class="icon-btn cp-close" aria-label="Close color picker">${icon("close", 15)}</button>
        </div>
        <div class="cp-preview-row">
          <span class="cp-preview-big" aria-hidden="true"></span>
          <div class="cp-preview-meta">
            <span>Original <i class="cp-original" style="background:${startHex}"></i><code>${startHex}</code></span>
            <span>New <i class="cp-new" style="background:${startHex}"></i><code class="cp-new-code">${startHex}</code></span>
          </div>
        </div>
        <div class="cp-picker">
          <canvas class="cp-sv" width="300" height="176" tabindex="0" aria-label="Saturation and brightness"></canvas>
          <input class="cp-hue" type="range" min="0" max="360" step="1" aria-label="Hue" />
        </div>
        <div class="cp-fields">
          <label class="cp-hex-wrap"><span>Hex</span><input class="text-input cp-hex" type="text" maxlength="9" value="${startHex}" spellcheck="false" autocomplete="off" /></label>
          <button type="button" class="btn btn-secondary btn-sm cp-eyedrop">${icon("droplet", 14)}<span>Pick from screen</span></button>
        </div>
        <div class="cp-status" hidden></div>
        <div class="cp-swatches" aria-label="Color presets"></div>
        <div class="cp-recent"></div>
        <div class="cp-actions">
          <button type="button" class="btn btn-secondary cp-cancel">Cancel</button>
          <button type="button" class="btn btn-primary cp-apply">${icon("check", 15)}<span>Use color</span></button>
        </div>
      </div>`;
    document.body.appendChild(layer);

    const dialog = layer.querySelector(".cp-dialog");
    const svCanvas = layer.querySelector(".cp-sv");
    const svCtx = svCanvas.getContext("2d");
    const hueInput = layer.querySelector(".cp-hue");
    const hexInput = layer.querySelector(".cp-hex");
    const previewBig = layer.querySelector(".cp-preview-big");
    const previewNew = layer.querySelector(".cp-new");
    const codeNew = layer.querySelector(".cp-new-code");
    const statusEl = layer.querySelector(".cp-status");
    const swatchesEl = layer.querySelector(".cp-swatches");
    const recentEl = layer.querySelector(".cp-recent");
    const eyedropBtn = layer.querySelector(".cp-eyedrop");
    hueInput.value = String(Math.round(hsv.h));

    function setStatus(text) {
      statusEl.hidden = !text;
      statusEl.textContent = text || "";
    }

    function drawSV() {
      const W = svCanvas.width;
      const H = svCanvas.height;
      const hueRgb = hsvToRgb(hsv.h, 1, 1);
      svCtx.fillStyle = rgbToHex(hueRgb.r, hueRgb.g, hueRgb.b);
      svCtx.fillRect(0, 0, W, H);
      const white = svCtx.createLinearGradient(0, 0, W, 0);
      white.addColorStop(0, "rgba(255,255,255,1)");
      white.addColorStop(1, "rgba(255,255,255,0)");
      svCtx.fillStyle = white;
      svCtx.fillRect(0, 0, W, H);
      const black = svCtx.createLinearGradient(0, 0, 0, H);
      black.addColorStop(0, "rgba(0,0,0,0)");
      black.addColorStop(1, "rgba(0,0,0,1)");
      svCtx.fillStyle = black;
      svCtx.fillRect(0, 0, W, H);
      const mx = hsv.s * W;
      const my = (1 - hsv.v) * H;
      svCtx.beginPath();
      svCtx.arc(mx, my, 7.5, 0, Math.PI * 2);
      svCtx.fillStyle = currentHex;
      svCtx.fill();
      svCtx.lineWidth = 2.2;
      svCtx.strokeStyle = "rgba(255,255,255,0.95)";
      svCtx.stroke();
      svCtx.beginPath();
      svCtx.arc(mx, my, 9.2, 0, Math.PI * 2);
      svCtx.lineWidth = 1;
      svCtx.strokeStyle = "rgba(0,0,0,0.55)";
      svCtx.stroke();
    }

    function updateColor(hex, { syncHsvInput = false, syncHexInput = true, redraw = true } = {}) {
      const norm = normalizeHexInput(hex);
      if (!norm) return;
      currentHex = norm;
      previewBig.style.background = norm;
      previewNew.style.background = norm;
      codeNew.textContent = norm;
      if (syncHexInput) hexInput.value = norm;
      if (syncHsvInput) {
        const rgb = hexToRgb(norm);
        const next = rgbToHsv(rgb.r, rgb.g, rgb.b);
        hsv.h = next.h;
        hsv.s = next.s;
        hsv.v = next.v;
        hueInput.value = String(Math.round(hsv.h));
      }
      if (redraw) drawSV();
    }

    function updateFromHsv({ syncInput = true } = {}) {
      currentHex = hsvToHex(hsv);
      previewBig.style.background = currentHex;
      previewNew.style.background = currentHex;
      codeNew.textContent = currentHex;
      if (syncInput) hexInput.value = currentHex;
      drawSV();
    }

    function buildSwatches(host, colors) {
      host.innerHTML = colors
        .map(
          (hex) =>
            `<button type="button" class="cp-swatch ${hex.toLowerCase() === currentHex.toLowerCase() ? "is-active" : ""}" data-cp-color="${hex}" style="background:${hex}" title="${hex}" aria-label="Use ${hex}"></button>`
        )
        .join("");
    }

    function renderSwatches() {
      buildSwatches(swatchesEl, PRESETS);
      const recent = readRecentColors();
      recentEl.innerHTML = recent.length
        ? `<span class="cp-recent-label">Recent</span><div class="cp-swatch-row">${recent
            .map(
              (hex) =>
                `<button type="button" class="cp-swatch ${hex === currentHex ? "is-active" : ""}" data-cp-color="${hex}" style="background:${hex}" title="${hex}" aria-label="Use ${hex}"></button>`
            )
            .join("")}</div>`
        : "";
    }

    // -- SV square dragging ------------------------------------------------
    let svDrag = false;
    function svPointer(event) {
      const rect = svCanvas.getBoundingClientRect();
      const s = Math.max(0, Math.min(1, (event.clientX - rect.left) / Math.max(1, rect.width)));
      const v = 1 - Math.max(0, Math.min(1, (event.clientY - rect.top) / Math.max(1, rect.height)));
      hsv.s = s;
      hsv.v = v;
      updateFromHsv();
    }
    svCanvas.addEventListener("pointerdown", (event) => {
      if (event.button !== 0) return;
      event.preventDefault();
      svDrag = true;
      try {
        svCanvas.setPointerCapture?.(event.pointerId);
      } catch (_err) {
        // synthetic pointers / older engines may not support capture
      }
      svPointer(event);
    });
    svCanvas.addEventListener("pointermove", (event) => {
      if (svDrag) svPointer(event);
    });
    const endSv = (event) => {
      if (!svDrag) return;
      svDrag = false;
      try {
        svCanvas.releasePointerCapture?.(event.pointerId);
      } catch (_err) {
        // ignore
      }
    };
    svCanvas.addEventListener("pointerup", endSv);
    svCanvas.addEventListener("pointercancel", endSv);

    hueInput.addEventListener("input", () => {
      hsv.h = Number(hueInput.value) || 0;
      updateFromHsv();
    });

    hexInput.addEventListener("input", () => {
      const norm = normalizeHexInput(hexInput.value);
      if (norm) {
        updateColor(norm, { syncHsvInput: true, syncHexInput: false });
        setStatus("");
        renderSwatches();
      }
    });
    hexInput.addEventListener("blur", () => {
      hexInput.value = currentHex;
    });

    layer.addEventListener("click", (event) => {
      const swatch = event.target.closest("[data-cp-color]");
      if (swatch) {
        updateColor(swatch.dataset.cpColor, { syncHsvInput: true, syncHexInput: true });
        setStatus("");
        renderSwatches();
        return;
      }
      if (event.target.closest(".cp-close, .cp-cancel")) {
        finish(null);
        return;
      }
      if (event.target.closest(".cp-apply")) {
        rememberColor(currentHex);
        finish(currentHex);
        return;
      }
      if (event.target === layer) finish(null);
    });

    // -- Screen colour picker ---------------------------------------------
    let screenOverlay = null;

    function closeScreenOverlay() {
      if (!screenOverlay) return;
      const overlay = screenOverlay;
      screenOverlay = null;
      overlay.remove();
      window.removeEventListener("keydown", onOverlayKey, true);
      eyedropBtn.disabled = false;
      eyedropBtn.innerHTML = `${icon("droplet", 14)}<span>Pick from screen</span>`;
    }

    function onOverlayKey(event) {
      if (!screenOverlay) return;
      if (event.key === "Escape") {
        event.preventDefault();
        event.stopImmediatePropagation();
        closeScreenOverlay();
      }
    }

    async function openScreenOverlay(capture) {
      closeScreenOverlay();
      const overlay = document.createElement("div");
      overlay.className = "cp-screen-layer";
      overlay.innerHTML = `
        <div class="cp-screen-bar">
          ${icon("droplet", 15)}
          <span>Click anywhere on the screen capture to pick that color</span>
          <kbd>Esc</kbd><span>to cancel</span>
        </div>
        <div class="cp-screen-stage"><img class="cp-screen-img" alt="Screen capture" draggable="false" /></div>
        <div class="cp-screen-loupe" hidden><i></i><code>#000000</code></div>`;
      document.body.appendChild(overlay);
      screenOverlay = overlay;
      const img = overlay.querySelector(".cp-screen-img");
      const loupe = overlay.querySelector(".cp-screen-loupe");
      const loupeDot = loupe.querySelector("i");
      const loupeCode = loupe.querySelector("code");
      const canvas = document.createElement("canvas");
      const ctx = canvas.getContext("2d", { willReadFrequently: true });
      let ready = false;

      try {
        await new Promise((resolve, reject) => {
          img.onload = () => resolve();
          img.onerror = () => reject(new Error("Screen capture could not be displayed."));
          img.src = capture.dataUrl;
        });
      } catch (err) {
        closeScreenOverlay();
        setStatus(err.message || "Screen capture could not be displayed.");
        return;
      }
      if (!screenOverlay) return; // cancelled while loading
      const iw = img.naturalWidth || capture.width || 1;
      const ih = img.naturalHeight || capture.height || 1;
      const scale = Math.min(1, 4096 / Math.max(iw, ih));
      canvas.width = Math.max(1, Math.round(iw * scale));
      canvas.height = Math.max(1, Math.round(ih * scale));
      ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
      ready = true;

      function sampleAt(event) {
        if (!ready) return null;
        const rect = img.getBoundingClientRect();
        const x = (event.clientX - rect.left) / Math.max(1, rect.width);
        const y = (event.clientY - rect.top) / Math.max(1, rect.height);
        if (x < 0 || x > 1 || y < 0 || y > 1) return null;
        const px = Math.min(canvas.width - 1, Math.max(0, Math.floor(x * canvas.width)));
        const py = Math.min(canvas.height - 1, Math.max(0, Math.floor(y * canvas.height)));
        try {
          const data = ctx.getImageData(px, py, 1, 1).data;
          return rgbToHex(data[0], data[1], data[2]);
        } catch (_err) {
          return null;
        }
      }

      overlay.addEventListener("pointermove", (event) => {
        const hex = sampleAt(event);
        if (!hex) {
          loupe.hidden = true;
          return;
        }
        loupe.hidden = false;
        loupeDot.style.background = hex;
        loupeCode.textContent = hex;
        const lw = 122;
        const lh = 42;
        const left = Math.min(window.innerWidth - lw - 8, event.clientX + 18);
        const top = Math.min(window.innerHeight - lh - 8, event.clientY + 18);
        loupe.style.transform = `translate(${Math.max(8, left)}px, ${Math.max(8, top)}px)`;
      });
      overlay.addEventListener("pointerleave", () => {
        loupe.hidden = true;
      });
      overlay.addEventListener("click", (event) => {
        const hex = sampleAt(event);
        if (!hex) return;
        closeScreenOverlay();
        updateColor(hex, { syncHsvInput: true, syncHexInput: true });
        setStatus("");
        renderSwatches();
      });
      window.addEventListener("keydown", onOverlayKey, true);
    }

    async function pickFromScreen() {
      if (screenOverlay) return;
      setStatus("");
      if (window.lumonitorAPI && typeof window.lumonitorAPI.captureScreenForPicker === "function") {
        eyedropBtn.disabled = true;
        eyedropBtn.innerHTML = `<span class="spinner spinner-sm"></span><span>Capturing screen…</span>`;
        try {
          const capture = await window.lumonitorAPI.captureScreenForPicker();
          if (closed) return;
          if (!capture || !capture.dataUrl) throw new Error("The screen capture was empty.");
          await openScreenOverlay(capture);
        } catch (err) {
          setStatus(
            err && err.message
              ? `Screen capture failed: ${err.message}`
              : "Screen capture was cancelled or is unavailable."
          );
        } finally {
          if (!screenOverlay) {
            eyedropBtn.disabled = false;
            eyedropBtn.innerHTML = `${icon("droplet", 14)}<span>Pick from screen</span>`;
          }
        }
        return;
      }
      if (typeof window.EyeDropper === "function") {
        try {
          const result = await new window.EyeDropper().open();
          if (result && result.sRGBHex) {
            updateColor(result.sRGBHex, { syncHsvInput: true, syncHexInput: true });
            renderSwatches();
          }
        } catch (_err) {
          setStatus("Color picking was cancelled.");
        }
        return;
      }
      setStatus("Screen color picking is available in the desktop app.");
    }
    eyedropBtn.addEventListener("click", pickFromScreen);

    // -- Keyboard & lifecycle ---------------------------------------------
    function onWindowKey(event) {
      if (!closed && event.key === "Escape" && !screenOverlay) {
        event.preventDefault();
        event.stopImmediatePropagation();
        finish(null);
      }
    }
    window.addEventListener("keydown", onWindowKey, true);

    function onDocPointer(event) {
      // Clicking the builder behind the picker must not trigger its controls.
      if (layer.contains(event.target)) return;
      event.stopPropagation();
    }

    function finish(value) {
      if (closed) return;
      closed = true;
      closeScreenOverlay();
      window.removeEventListener("keydown", onWindowKey, true);
      document.removeEventListener("pointerdown", onDocPointer, true);
      layer.remove();
      resolve(value);
    }

    document.addEventListener("pointerdown", onDocPointer, true);
    renderSwatches();
    updateColor(startHex, { syncHsvInput: true, syncHexInput: true });
    requestAnimationFrame(() => {
      drawSV();
      hexInput.focus();
      hexInput.select();
    });
  });
}
