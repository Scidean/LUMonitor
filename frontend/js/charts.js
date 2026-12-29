// Canvas temperature history chart and interactive SVG curve editor.

import { clamp, formatTemp, toUnit, unitSymbol } from "./utils.js";

const SERIES_COLORS = {
  liquid: "#22d3ee",
  cpu: "#a78bfa",
  gpu: "#34d399",
};

function cssVar(name, fallback) {
  const value = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  return value || fallback;
}

// ---------------------------------------------------------------------------
// History chart
// ---------------------------------------------------------------------------

export class HistoryChart {
  constructor(canvas, { unit = "c", windowSec = 300, onHover = null } = {}) {
    this.canvas = canvas;
    this.ctx = canvas.getContext("2d");
    this.unit = unit;
    this.windowSec = windowSec;
    this.onHover = onHover;
    this.points = [];
    this.width = 0;
    this.height = 0;
    this.dpr = 1;
    this.hoverX = null;
    this._raf = null;
    this._destroyed = false;
    this._resizeObserver = new ResizeObserver(() => this.resize());
    this._resizeObserver.observe(canvas);
    this._onMove = (event) => {
      const rect = this.canvas.getBoundingClientRect();
      this.hoverX = event.clientX - rect.left;
      this.scheduleDraw();
    };
    this._onLeave = () => {
      this.hoverX = null;
      this.onHover?.({ visible: false });
      this.scheduleDraw();
    };
    canvas.addEventListener("pointermove", this._onMove);
    canvas.addEventListener("pointerleave", this._onLeave);
    this.resize();
  }

  resize() {
    if (this._destroyed) return;
    const rect = this.canvas.getBoundingClientRect();
    if (rect.width < 2 || rect.height < 2) return;
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    const pw = Math.round(rect.width * dpr);
    const ph = Math.round(rect.height * dpr);
    if (this.canvas.width !== pw || this.canvas.height !== ph) {
      this.canvas.width = pw;
      this.canvas.height = ph;
    }
    this.width = rect.width;
    this.height = rect.height;
    this.dpr = dpr;
    this.scheduleDraw();
  }

  setData(points) {
    this.points = points || [];
    this.scheduleDraw();
  }

  setWindow(sec) {
    this.windowSec = sec;
    this.scheduleDraw();
  }

  setUnit(unit) {
    this.unit = unit;
    this.scheduleDraw();
  }

  scheduleDraw() {
    if (this._raf || this._destroyed) return;
    this._raf = requestAnimationFrame(() => {
      this._raf = null;
      if (!this._destroyed) this.draw();
    });
  }

  destroy() {
    this._destroyed = true;
    if (this._raf) cancelAnimationFrame(this._raf);
    this._resizeObserver?.disconnect();
    this.canvas.removeEventListener("pointermove", this._onMove);
    this.canvas.removeEventListener("pointerleave", this._onLeave);
  }

  _timeLabel(secondsAgo) {
    const s = Math.round(secondsAgo);
    if (s <= 0) return "Now";
    if (s < 60) return `${s}s`;
    const m = Math.floor(s / 60);
    const rem = s % 60;
    return rem ? `${m}m ${rem}s` : `${m}m`;
  }

  _niceStep(raw) {
    const steps = [1, 2, 2.5, 5, 10, 20, 25, 50];
    for (const s of steps) if (s >= raw) return s;
    return 50;
  }

  draw() {
    const ctx = this.ctx;
    const { width: W, height: H, dpr } = this;
    if (!ctx || W < 2 || H < 2) return;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, W, H);

    const pad = { l: 42, r: 14, t: 14, b: 26 };
    const plotW = Math.max(10, W - pad.l - pad.r);
    const plotH = Math.max(10, H - pad.t - pad.b);
    const hist = this.points || [];
    const last = hist.length ? hist[hist.length - 1] : null;
    const xMax = last ? last[0] : Date.now() / 1000;
    // Grow the visible time span while data is still being collected so a fresh
    // chart fills from the left instead of drawing only a sliver at the right edge.
    const firstTs = hist.length ? hist[0][0] : xMax;
    const dataSpan = Math.max(0, xMax - firstTs);
    const effectiveSpan = Math.min(this.windowSec, Math.max(15, dataSpan + 2));
    const xMin = xMax - effectiveSpan;
    const visible = hist.filter((p) => p && p[0] >= xMin - 0.5 && p[0] <= xMax + 0.5);
    const unit = this.unit;
    const conv = (v) => (v === null || v === undefined ? null : toUnit(v, unit));

    // Determine Y scale
    const values = [];
    for (const p of visible) {
      for (let i = 1; i <= 3; i += 1) {
        const v = conv(p[i]);
        if (v !== null && Number.isFinite(v)) values.push(v);
      }
    }
    let yMin;
    let yMax;
    if (values.length) {
      const lo = Math.min(...values);
      const hi = Math.max(...values);
      const step = this._niceStep(Math.max(4, hi - lo + 4) / 4);
      yMin = Math.floor((lo - 2) / step) * step;
      yMax = Math.ceil((hi + 2) / step) * step;
      if (yMax - yMin < step * 3) yMax = yMin + step * 3;
      if (yMin < 0) yMin = 0;
    } else {
      yMin = unit === "f" ? 60 : 15;
      yMax = unit === "f" ? 140 : 60;
    }
    const xOf = (ts) => pad.l + ((ts - xMin) / (xMax - xMin || 1)) * plotW;
    const yOf = (v) => pad.t + (1 - (v - yMin) / (yMax - yMin || 1)) * plotH;

    // Fonts
    ctx.font = '500 11px "Noto Sans", sans-serif';
    ctx.textBaseline = "middle";

    // Horizontal grid + labels
    const ticks = 4;
    for (let i = 0; i <= ticks; i += 1) {
      const val = yMin + ((yMax - yMin) * i) / ticks;
      const y = Math.round(yOf(val)) + 0.5;
      ctx.strokeStyle = "rgba(255,255,255,0.065)";
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(pad.l, y);
      ctx.lineTo(W - pad.r, y);
      ctx.stroke();
      ctx.fillStyle = "#7f8da7";
      ctx.textAlign = "right";
      ctx.fillText(`${Math.round(val)}°`, pad.l - 9, y);
    }

    // Vertical grid + time labels
    for (let i = 0; i <= 4; i += 1) {
      const frac = i / 4;
      const x = Math.round(pad.l + plotW * frac) + 0.5;
      const ts = xMin + (xMax - xMin) * frac;
      ctx.strokeStyle = "rgba(255,255,255,0.045)";
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(x, pad.t);
      ctx.lineTo(x, pad.t + plotH);
      ctx.stroke();
      ctx.fillStyle = "#73819b";
      ctx.textAlign = i === 0 ? "left" : i === 4 ? "right" : "center";
      ctx.fillText(this._timeLabel(xMax - ts), clamp(x, pad.l, W - pad.r), H - 10);
    }

    if (visible.length < 1) {
      ctx.fillStyle = "#8794ad";
      ctx.textAlign = "center";
      ctx.font = '500 12.5px "Noto Sans", sans-serif';
      ctx.fillText("Collecting temperature data…", pad.l + plotW / 2, pad.t + plotH / 2 - 6);
      ctx.font = '400 11.5px "Noto Sans", sans-serif';
      ctx.fillStyle = "#67748e";
      ctx.fillText("The chart fills in as readings arrive every second.", pad.l + plotW / 2, pad.t + plotH / 2 + 13);
      this.onHover?.({ visible: false });
      return;
    }

    ctx.save();
    ctx.beginPath();
    ctx.rect(pad.l, pad.t - 2, plotW, plotH + 4);
    ctx.clip();

    const series = [
      { key: "gpu", idx: 3, color: SERIES_COLORS.gpu, width: 1.6, fill: false },
      { key: "cpu", idx: 2, color: SERIES_COLORS.cpu, width: 1.6, fill: false },
      { key: "liquid", idx: 1, color: SERIES_COLORS.liquid, width: 2.3, fill: true },
    ];
    for (const s of series) {
      const pts = visible
        .map((p) => ({ x: xOf(p[0]), y: conv(p[s.idx]) }))
        .filter((p) => p.y !== null && Number.isFinite(p.y))
        .map((p) => ({ x: p.x, y: yOf(p.y) }));
      if (!pts.length) continue;
      if (s.fill && pts.length > 1) {
        const grad = ctx.createLinearGradient(0, pad.t, 0, pad.t + plotH);
        grad.addColorStop(0, "rgba(34,211,238,0.22)");
        grad.addColorStop(0.65, "rgba(34,211,238,0.055)");
        grad.addColorStop(1, "rgba(34,211,238,0)");
        ctx.beginPath();
        ctx.moveTo(pts[0].x, pad.t + plotH);
        for (const p of pts) ctx.lineTo(p.x, p.y);
        ctx.lineTo(pts[pts.length - 1].x, pad.t + plotH);
        ctx.closePath();
        ctx.fillStyle = grad;
        ctx.fill();
      }
      ctx.beginPath();
      for (let i = 0; i < pts.length; i += 1) {
        const p = pts[i];
        if (i === 0) ctx.moveTo(p.x, p.y);
        else ctx.lineTo(p.x, p.y);
      }
      ctx.lineWidth = s.width;
      ctx.lineJoin = "round";
      ctx.lineCap = "round";
      ctx.strokeStyle = s.color;
      ctx.globalAlpha = s.key === "liquid" ? 1 : 0.82;
      if (s.key === "liquid") {
        ctx.shadowColor = "rgba(34,211,238,0.45)";
        ctx.shadowBlur = 10;
      }
      ctx.stroke();
      ctx.shadowBlur = 0;
      ctx.globalAlpha = 1;
    }
    ctx.restore();

    // End dots
    for (const s of series) {
      const lastPoint = [...visible].reverse().find((p) => conv(p[s.idx]) !== null);
      if (!lastPoint) continue;
      const x = clamp(xOf(lastPoint[0]), pad.l, W - pad.r);
      const y = clamp(yOf(conv(lastPoint[s.idx])), pad.t, pad.t + plotH);
      ctx.beginPath();
      ctx.arc(x, y, 3.4, 0, Math.PI * 2);
      ctx.fillStyle = s.color;
      ctx.fill();
      ctx.lineWidth = 1.6;
      ctx.strokeStyle = "#0b0f1a";
      ctx.stroke();
    }

    // Hover crosshair + tooltip callback
    if (this.hoverX !== null && this.hoverX >= pad.l && this.hoverX <= pad.l + plotW) {
      const targetTs = xMin + ((this.hoverX - pad.l) / plotW) * (xMax - xMin);
      let nearest = visible[0];
      let best = Infinity;
      for (const p of visible) {
        const d = Math.abs(p[0] - targetTs);
        if (d < best) {
          best = d;
          nearest = p;
        }
      }
      if (nearest) {
        const hx = clamp(xOf(nearest[0]), pad.l, W - pad.r);
        ctx.strokeStyle = "rgba(255,255,255,0.22)";
        ctx.lineWidth = 1;
        ctx.setLineDash([4, 4]);
        ctx.beginPath();
        ctx.moveTo(hx, pad.t);
        ctx.lineTo(hx, pad.t + plotH);
        ctx.stroke();
        ctx.setLineDash([]);
        let sumY = 0;
        let count = 0;
        for (const s of series) {
          const v = conv(nearest[s.idx]);
          if (v === null) continue;
          const y = clamp(yOf(v), pad.t, pad.t + plotH);
          sumY += y;
          count += 1;
          ctx.beginPath();
          ctx.arc(hx, y, 4.2, 0, Math.PI * 2);
          ctx.fillStyle = "#0c1120";
          ctx.fill();
          ctx.lineWidth = 2;
          ctx.strokeStyle = s.color;
          ctx.stroke();
        }
        this.onHover?.({
          visible: true,
          x: hx,
          y: count ? sumY / count : pad.t + plotH / 2,
          ts: nearest[0],
          liquid: nearest[1],
          cpu: nearest[2],
          gpu: nearest[3],
        });
      }
    } else {
      this.onHover?.({ visible: false });
    }
  }
}

// ---------------------------------------------------------------------------
// Curve editor
// ---------------------------------------------------------------------------

const VB_W = 640;
const VB_H = 250;
const PAD = { l: 46, r: 20, t: 18, b: 34 };
const PLOT_W = VB_W - PAD.l - PAD.r;
const PLOT_H = VB_H - PAD.t - PAD.b;
const TEMP_MIN = 20;
const TEMP_MAX_VIEW = 60;
const USER_TEMP_MAX = 58;
const CRITICAL_TEMP = 59;

function svgEl(tag, attrs = {}) {
  const el = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, String(v));
  return el;
}

export class CurveEditor {
  constructor(container, options = {}) {
    this.container = container;
    this.channel = options.channel || "pump";
    this.accent = options.accent || (this.channel === "pump" ? "#a78bfa" : "#22d3ee");
    this.accentRgb = options.accentRgb || (this.channel === "pump" ? "167,139,250" : "34,211,238");
    this.minDuty = Number(options.minDuty ?? (this.channel === "pump" ? 20 : 0));
    this.maxDuty = 100;
    this.maxPoints = options.maxPoints || 10;
    this.unit = options.unit || "c";
    this.onChange = options.onChange || (() => {});
    this.onSelect = options.onSelect || (() => {});
    this.points = [];
    this.mode = "curve";
    this.fixedDuty = 50;
    this.liveTempC = null;
    this.selectedIndex = -1;
    this.drag = null;
    this._uid = `curve-${this.channel}-${Math.random().toString(36).slice(2, 7)}`;
    this._build();
    this._bind();
    this.render();
  }

  _build() {
    this.container.classList.add("curve-editor");
    this.container.innerHTML = `
      <svg class="curve-svg" viewBox="0 0 ${VB_W} ${VB_H}" preserveAspectRatio="xMidYMid meet" tabindex="0" role="application" aria-label="${this.channel === "pump" ? "Pump" : "Fan"} duty curve editor">
        <defs>
          <linearGradient id="${this._uid}-area" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stop-color="rgba(${this.accentRgb},0.30)"/>
            <stop offset="70%" stop-color="rgba(${this.accentRgb},0.06)"/>
            <stop offset="100%" stop-color="rgba(${this.accentRgb},0.0)"/>
          </linearGradient>
          <linearGradient id="${this._uid}-line" x1="0" y1="0" x2="1" y2="0">
            <stop offset="0%" stop-color="${this.accent}"/>
            <stop offset="100%" stop-color="#e9ecff"/>
          </linearGradient>
          <filter id="${this._uid}-glow" x="-20%" y="-20%" width="140%" height="140%">
            <feGaussianBlur stdDeviation="4" result="blur"/>
            <feMerge><feMergeNode in="blur"/><feMergeNode in="SourceGraphic"/></feMerge>
          </filter>
        </defs>
        <g class="curve-grid"></g>
        <path class="curve-area" fill="url(#${this._uid}-area)"/>
        <path class="curve-line" fill="none" stroke="url(#${this._uid}-line)" stroke-width="3" stroke-linecap="round" stroke-linejoin="round" filter="url(#${this._uid}-glow)"/>
        <path class="curve-ramp" fill="none" stroke="#fbbf24" stroke-width="2.2" stroke-dasharray="6 6" stroke-linecap="round" opacity=".78"/>
        <circle class="curve-critical" r="4.5" fill="#fbbf24"/>
        <g class="curve-live" style="display:none">
          <line class="curve-live-line" y1="${PAD.t}" y2="${PAD.t + PLOT_H}" stroke="#fbbf24" stroke-width="1.4" stroke-dasharray="4 5" opacity=".72"/>
          <circle class="curve-live-dot" r="5.5" fill="#fbbf24" stroke="#0b0f1a" stroke-width="2.2"/>
          <g class="curve-live-tag">
            <rect rx="7" height="22" fill="#131a2a" stroke="rgba(251,191,36,.42)"/>
            <text font-size="11.5" font-weight="600" fill="#fcd34d" dominant-baseline="middle"></text>
          </g>
        </g>
        <g class="curve-points"></g>
        <g class="curve-fixed-label" style="display:none">
          <rect rx="13" height="30" fill="rgba(10,14,24,.86)" stroke="rgba(255,255,255,.14)"/>
          <text font-size="13" font-weight="700" fill="#eef2fa" text-anchor="middle" dominant-baseline="middle"></text>
        </g>
      </svg>
      <div class="curve-tooltip" hidden></div>
    `;
    this.svg = this.container.querySelector(".curve-svg");
    this.grid = this.svg.querySelector(".curve-grid");
    this.areaPath = this.svg.querySelector(".curve-area");
    this.linePath = this.svg.querySelector(".curve-line");
    this.rampPath = this.svg.querySelector(".curve-ramp");
    this.criticalDot = this.svg.querySelector(".curve-critical");
    this.pointsGroup = this.svg.querySelector(".curve-points");
    this.liveGroup = this.svg.querySelector(".curve-live");
    this.liveLine = this.svg.querySelector(".curve-live-line");
    this.liveDot = this.svg.querySelector(".curve-live-dot");
    this.liveTag = this.svg.querySelector(".curve-live-tag");
    this.liveTagRect = this.liveTag.querySelector("rect");
    this.liveTagText = this.liveTag.querySelector("text");
    this.fixedLabel = this.svg.querySelector(".curve-fixed-label");
    this.fixedLabelRect = this.fixedLabel.querySelector("rect");
    this.fixedLabelText = this.fixedLabel.querySelector("text");
    this.tooltip = this.container.querySelector(".curve-tooltip");
    this._buildGrid();
  }

  _buildGrid() {
    this.grid.innerHTML = "";
    const ns = "http://www.w3.org/2000/svg";
    const addText = (x, y, text, cls, extra = {}) => {
      const t = svgEl("text", { x, y, class: cls, ...extra });
      t.textContent = text;
      this.grid.appendChild(t);
    };
    // Y grid & labels
    const yTicks = [];
    if (this.minDuty === 0) yTicks.push(0, 20, 40, 60, 80, 100);
    else yTicks.push(this.minDuty, 40, 60, 80, 100);
    for (const val of yTicks) {
      const y = this.yOf(val);
      const line = svgEl("line", { x1: PAD.l, x2: PAD.l + PLOT_W, y1: y, y2: y, class: "curve-grid-h" });
      this.grid.appendChild(line);
      addText(PAD.l - 10, y, `${val}%`, "curve-axis-label", { "text-anchor": "end", "dominant-baseline": "middle" });
    }
    // X ticks
    this.xLabelEls = [];
    const temps = [20, 30, 40, 50, 60];
    for (const t of temps) {
      const x = this.xOf(t);
      const line = svgEl("line", { x1: x, x2: x, y1: PAD.t, y2: PAD.t + PLOT_H, class: "curve-grid-v" });
      this.grid.appendChild(line);
      const label = svgEl("text", { x, y: PAD.t + PLOT_H + 20, class: "curve-axis-label", "text-anchor": "middle", "dominant-baseline": "middle" });
      this.grid.appendChild(label);
      this.xLabelEls.push({ tempC: t, el: label });
    }
    // tiny 59 C tick accent
    const safetyTick = svgEl("line", { x1: this.xOf(59), x2: this.xOf(59), y1: PAD.t, y2: PAD.t + PLOT_H, class: "curve-safety-line" });
    this.grid.appendChild(safetyTick);
    // Axis captions
    addText(PAD.l, 10, "DUTY", "curve-axis-caption", { "text-anchor": "start" });
    this.xCaption = svgEl("text", { x: PAD.l + PLOT_W, y: 10, class: "curve-axis-caption", "text-anchor": "end" });
    this.grid.appendChild(this.xCaption);
    this._updateAxisLabels();
  }

  _updateAxisLabels() {
    const unit = this.unit;
    if (this.xLabelEls) {
      for (const { tempC, el } of this.xLabelEls) {
        el.textContent = `${Math.round(toUnit(tempC, unit))}°`;
      }
    }
    if (this.xCaption) this.xCaption.textContent = `LIQUID TEMP · ${unitSymbol(unit)}`;
    this.svg.setAttribute("aria-label", `${this.channel === "pump" ? "Pump" : "Fan"} duty curve: liquid temperature on the x axis, duty percentage on the y axis`);
  }

  xOf(tempC) {
    return PAD.l + ((tempC - TEMP_MIN) / (TEMP_MAX_VIEW - TEMP_MIN)) * PLOT_W;
  }

  yOf(duty) {
    return PAD.t + (1 - (duty - this.minDuty) / (this.maxDuty - this.minDuty)) * PLOT_H;
  }

  tempOfX(x) {
    return TEMP_MIN + ((x - PAD.l) / PLOT_W) * (TEMP_MAX_VIEW - TEMP_MIN);
  }

  dutyOfY(y) {
    return this.minDuty + (1 - (y - PAD.t) / PLOT_H) * (this.maxDuty - this.minDuty);
  }

  _eventPoint(event) {
    const rect = this.svg.getBoundingClientRect();
    const x = ((event.clientX - rect.left) / rect.width) * VB_W;
    const y = ((event.clientY - rect.top) / rect.height) * VB_H;
    return { x, y };
  }

  _dutyAt(tempC) {
    if (this.mode === "fixed") return this.fixedDuty;
    const pts = this.points;
    if (!pts.length) return this.minDuty;
    if (tempC <= pts[0][0]) return pts[0][1];
    const last = pts[pts.length - 1];
    if (tempC > last[0]) {
      const frac = clamp((tempC - last[0]) / (CRITICAL_TEMP - last[0]), 0, 1);
      return last[1] + (100 - last[1]) * frac;
    }
    for (let i = 0; i < pts.length - 1; i += 1) {
      const [t0, d0] = pts[i];
      const [t1, d1] = pts[i + 1];
      if (tempC >= t0 && tempC <= t1) {
        const frac = t1 === t0 ? 1 : (tempC - t0) / (t1 - t0);
        return d0 + (d1 - d0) * frac;
      }
    }
    return last[1];
  }

  _pathFrom(points) {
    return points.map((p, i) => `${i === 0 ? "M" : "L"}${this.xOf(p[0]).toFixed(2)},${this.yOf(p[1]).toFixed(2)}`).join(" ");
  }

  _buildEditablePoints() {
    const pts = [];
    if (this.mode === "fixed") {
      pts.push([TEMP_MIN, this.fixedDuty]);
      pts.push([USER_TEMP_MAX, this.fixedDuty]);
      return pts;
    }
    if (!this.points.length) return [];
    pts.push([TEMP_MIN, this.points[0][1]]);
    for (const [t, d] of this.points) {
      if (t === TEMP_MIN && pts.length === 1) pts[0] = [t, d];
      else pts.push([t, d]);
    }
    return pts;
  }

  render() {
    if (!this.svg) return;
    const isFixed = this.mode === "fixed";
    this.svg.classList.toggle("is-fixed", isFixed);
    const userPts = isFixed
      ? [[TEMP_MIN, this.fixedDuty], [USER_TEMP_MAX, this.fixedDuty]]
      : this.points.map((p) => [p[0], p[1]]);
    const lastUser = userPts[userPts.length - 1] || [TEMP_MIN, this.minDuty];
    const startPt = [TEMP_MIN, userPts[0] ? userPts[0][1] : this.minDuty];
    const solid = [];
    if (userPts.length) {
      if (userPts[0][0] > TEMP_MIN) solid.push(startPt);
      for (const p of userPts) solid.push(p);
    }
    const bottom = PAD.t + PLOT_H;
    // Area (includes ramp + flat after critical temp)
    const areaPts = [];
    if (solid.length) {
      for (const p of solid) areaPts.push(`${areaPts.length ? "L" : "M"}${this.xOf(p[0]).toFixed(2)},${this.yOf(p[1]).toFixed(2)}`);
      areaPts.push(`L${this.xOf(CRITICAL_TEMP).toFixed(2)},${this.yOf(100).toFixed(2)}`);
      areaPts.push(`L${this.xOf(TEMP_MAX_VIEW).toFixed(2)},${this.yOf(100).toFixed(2)}`);
      areaPts.push(`L${this.xOf(TEMP_MAX_VIEW).toFixed(2)},${bottom.toFixed(2)}`);
      areaPts.push(`L${this.xOf(TEMP_MIN).toFixed(2)},${bottom.toFixed(2)} Z`);
      this.areaPath.setAttribute("d", areaPts.join(" "));
      this.linePath.setAttribute("d", this._pathFrom(solid));
      this.rampPath.setAttribute("d", `M${this.xOf(lastUser[0]).toFixed(2)},${this.yOf(lastUser[1]).toFixed(2)} L${this.xOf(CRITICAL_TEMP).toFixed(2)},${this.yOf(100).toFixed(2)}`);
    } else {
      this.areaPath.setAttribute("d", "");
      this.linePath.setAttribute("d", "");
      this.rampPath.setAttribute("d", "");
    }
    this.criticalDot.setAttribute("cx", this.xOf(CRITICAL_TEMP).toFixed(2));
    this.criticalDot.setAttribute("cy", this.yOf(100).toFixed(2));

    // Editable point handles
    this.pointsGroup.innerHTML = "";
    if (!isFixed) {
      this.points.forEach(([t, d], idx) => {
        const selected = idx === this.selectedIndex;
        const g = svgEl("g", {
          class: `curve-point${selected ? " is-selected" : ""}`,
          "data-index": idx,
          transform: `translate(${this.xOf(t).toFixed(2)} ${this.yOf(d).toFixed(2)})`,
        });
        if (selected) {
          g.appendChild(svgEl("circle", { r: 14, class: "curve-point-halo" }));
        }
        g.appendChild(svgEl("circle", { r: selected ? 8.5 : 7.5, class: "curve-point-core" }));
        g.appendChild(svgEl("circle", { r: 3, class: "curve-point-pip" }));
        this.pointsGroup.appendChild(g);
      });
    }

    // Fixed-mode badge in the middle of the graph
    if (isFixed) {
      this.fixedLabel.style.display = "";
      const cx = PAD.l + PLOT_W / 2;
      const cy = PAD.t + PLOT_H * 0.44;
      this.fixedLabel.setAttribute("transform", `translate(${cx} ${cy})`);
      const label = `Fixed ${this.fixedDuty}%`;
      this.fixedLabelText.textContent = label;
      this.fixedLabelText.setAttribute("x", 0);
      this.fixedLabelText.setAttribute("y", 0);
      const w = Math.max(112, label.length * 8.2 + 36);
      this.fixedLabelRect.setAttribute("x", -w / 2);
      this.fixedLabelRect.setAttribute("y", -15);
      this.fixedLabelRect.setAttribute("width", w);
    } else {
      this.fixedLabel.style.display = "none";
    }

    this._renderLive();
    this._renderTooltip();
  }

  _renderLive() {
    if (this.liveTempC === null || this.liveTempC === undefined) {
      this.liveGroup.style.display = "none";
      return;
    }
    const t = clamp(this.liveTempC, TEMP_MIN, CRITICAL_TEMP);
    const duty = this._dutyAt(t);
    const x = this.xOf(t);
    const yY = this.yOf(clamp(duty, this.minDuty, this.maxDuty));
    this.liveGroup.style.display = "";
    this.liveLine.setAttribute("x1", x.toFixed(2));
    this.liveLine.setAttribute("x2", x.toFixed(2));
    this.liveDot.setAttribute("cx", x.toFixed(2));
    this.liveDot.setAttribute("cy", yY.toFixed(2));
    const label = `Now ${formatTemp(this.liveTempC, this.unit, { decimals: 1 })}`;
    this.liveTagText.textContent = label;
    const w = 64 + label.length * 0.5;
    const tagW = Math.max(74, w);
    const tagH = 22;
    const tx = clamp(x + 8, PAD.l + 2, PAD.l + PLOT_W - tagW - 2);
    const ty = PAD.t + 6;
    this.liveTag.setAttribute("transform", `translate(${tx.toFixed(2)} ${ty})`);
    this.liveTagRect.setAttribute("width", tagW.toFixed(1));
    this.liveTagRect.setAttribute("height", tagH);
    this.liveTagText.setAttribute("x", 10);
    this.liveTagText.setAttribute("y", tagH / 2 + 0.5);
  }

  _renderTooltip() {
    if (this.mode === "fixed" || this.selectedIndex < 0 || this.selectedIndex >= this.points.length) {
      this.tooltip.hidden = true;
      return;
    }
    const [t, d] = this.points[this.selectedIndex];
    const xPct = (this.xOf(t) / VB_W) * 100;
    const yPct = (this.yOf(d) / VB_H) * 100;
    this.tooltip.hidden = false;
    this.tooltip.innerHTML = `<span class="ct-temp">${formatTemp(t, this.unit, { decimals: 0 })}</span><span class="ct-dot">·</span><span class="ct-duty">${d}%</span>`;
    const left = clamp(xPct, 8, 78);
    const top = clamp(yPct - 13, 4, 86);
    this.tooltip.style.left = `${left}%`;
    this.tooltip.style.top = `${top}%`;
  }

  _emitChange() {
    this.onChange(this.points.map((p) => [p[0], p[1]]));
  }

  _notifySelect() {
    this.onSelect(this.selectedIndex);
  }

  _bind() {
    this._onPointerDown = (event) => {
      if (this.mode !== "curve" || event.button !== 0) return;
      const g = event.target.closest(".curve-point");
      this.svg.focus({ preventScroll: true });
      if (!g) {
        if (this.selectedIndex !== -1) {
          this.selectedIndex = -1;
          this.render();
          this._notifySelect();
        }
        return;
      }
      event.preventDefault();
      const idx = Number(g.dataset.index);
      this.selectedIndex = idx;
      const [t, d] = this.points[idx];
      const pt = this._eventPoint(event);
      this.drag = { index: idx, dx: pt.x - this.xOf(t), dy: pt.y - this.yOf(d) };
      this.render();
      this._notifySelect();
    };
    this._onPointerMove = (event) => {
      if (!this.drag || this.mode !== "curve") return;
      const idx = this.drag.index;
      const pt = this._eventPoint(event);
      const rawX = pt.x - this.drag.dx;
      const rawY = pt.y - this.drag.dy;
      const prevT = idx > 0 ? this.points[idx - 1][0] : TEMP_MIN - 1;
      const nextT = idx < this.points.length - 1 ? this.points[idx + 1][0] : USER_TEMP_MAX + 1;
      const minT = Math.max(TEMP_MIN, prevT + 1);
      const maxT = Math.min(USER_TEMP_MAX, nextT - 1);
      const newT = clamp(Math.round(this.tempOfX(rawX)), minT, maxT);
      const newD = clamp(Math.round(this.dutyOfY(rawY)), this.minDuty, this.maxDuty);
      const [oldT, oldD] = this.points[idx];
      if (newT !== oldT || newD !== oldD) {
        this.points[idx] = [newT, newD];
        this.render();
        this._emitChange();
      }
    };
    this._onPointerUp = () => {
      if (this.drag) {
        this.drag = null;
      }
    };
    this.svg.addEventListener("pointerdown", this._onPointerDown);
    window.addEventListener("pointermove", this._onPointerMove);
    window.addEventListener("pointerup", this._onPointerUp);
    window.addEventListener("pointercancel", this._onPointerUp);

    this._onDblClick = (event) => {
      if (this.mode !== "curve") return;
      if (event.target.closest(".curve-point")) return;
      const pt = this._eventPoint(event);
      if (pt.x < PAD.l - 12 || pt.x > PAD.l + PLOT_W + 12 || pt.y < PAD.t - 12 || pt.y > PAD.t + PLOT_H + 12) return;
      this.addPointAt(this.tempOfX(pt.x), this.dutyOfY(pt.y));
    };
    this.svg.addEventListener("dblclick", this._onDblClick);

    this._onContextMenu = (event) => {
      if (this.mode !== "curve") return;
      const g = event.target.closest(".curve-point");
      if (!g) return;
      event.preventDefault();
      const idx = Number(g.dataset.index);
      this.removePoint(idx);
    };
    this.svg.addEventListener("contextmenu", this._onContextMenu);

    this._onKeyDown = (event) => {
      if (this.mode !== "curve") {
        if ((event.key === "Delete" || event.key === "Backspace") && this.mode === "curve") {
          event.preventDefault();
          this.removePoint(this.selectedIndex);
        }
        return;
      }
      const idx = this.selectedIndex;
      if (event.key === "Escape") {
        if (idx !== -1) {
          this.selectedIndex = -1;
          this.render();
          this._notifySelect();
        }
        return;
      }
      if (idx < 0 || idx >= this.points.length) return;
      if (event.key === "Delete" || event.key === "Backspace") {
        event.preventDefault();
        this.removePoint(idx);
        return;
      }
      const step = event.shiftKey ? 5 : 1;
      let [t, d] = this.points[idx];
      let changed = false;
      const prevT = idx > 0 ? this.points[idx - 1][0] : TEMP_MIN - 1;
      const nextT = idx < this.points.length - 1 ? this.points[idx + 1][0] : USER_TEMP_MAX + 1;
      if (event.key === "ArrowLeft") {
        t = clamp(t - step, Math.max(TEMP_MIN, prevT + 1), nextT - 1);
        changed = true;
      } else if (event.key === "ArrowRight") {
        t = clamp(t + step, Math.max(TEMP_MIN, prevT + 1), nextT - 1);
        changed = true;
      } else if (event.key === "ArrowUp") {
        d = clamp(d + step, this.minDuty, this.maxDuty);
        changed = true;
      } else if (event.key === "ArrowDown") {
        d = clamp(d - step, this.minDuty, this.maxDuty);
        changed = true;
      }
      if (changed) {
        event.preventDefault();
        this.points[idx] = [t, d];
        this.render();
        this._emitChange();
      }
    };
    this.svg.addEventListener("keydown", this._onKeyDown);
  }

  addPointAt(rawTemp, rawDuty) {
    if (this.mode !== "curve" || this.points.length >= this.maxPoints) return false;
    const used = new Set(this.points.map((p) => p[0]));
    let temp = clamp(Math.round(rawTemp), TEMP_MIN, USER_TEMP_MAX);
    if (used.has(temp)) {
      let found = null;
      for (let dist = 1; dist <= 38; dist += 1) {
        const a = temp - dist;
        const b = temp + dist;
        if (a >= TEMP_MIN && a <= USER_TEMP_MAX && !used.has(a)) {
          found = a;
          break;
        }
        if (b >= TEMP_MIN && b <= USER_TEMP_MAX && !used.has(b)) {
          found = b;
          break;
        }
      }
      if (found === null) return false;
      temp = found;
    }
    const duty = clamp(Math.round(rawDuty), this.minDuty, this.maxDuty);
    this.points.push([temp, duty]);
    this.points.sort((a, b) => a[0] - b[0]);
    this.selectedIndex = this.points.findIndex((p) => p[0] === temp);
    this.render();
    this._notifySelect();
    this._emitChange();
    return true;
  }

  removePoint(index) {
    if (this.mode !== "curve" || this.points.length <= 2 || index < 0 || index >= this.points.length) return false;
    this.points.splice(index, 1);
    this.selectedIndex = -1;
    this.render();
    this._notifySelect();
    this._emitChange();
    return true;
  }

  removeSelectedPoint() {
    return this.removePoint(this.selectedIndex);
  }

  getSelectedIndex() {
    return this.selectedIndex;
  }

  setCurve(points) {
    this.points = (points || []).map((p) => [Number(p[0]), Number(p[1])]);
    const maxIdx = Math.min(this.selectedIndex, this.points.length - 1);
    this.selectedIndex = this.selectedIndex >= 0 ? Math.max(0, maxIdx) : -1;
    this.render();
    this._notifySelect();
  }

  setMode(mode) {
    this.mode = mode === "fixed" ? "fixed" : "curve";
    if (this.mode === "fixed") this.selectedIndex = -1;
    this.render();
  }

  setFixedDuty(duty) {
    this.fixedDuty = clamp(Math.round(Number(duty) || 0), this.minDuty, this.maxDuty);
    this.render();
  }

  setLiveTemp(tempC) {
    this.liveTempC = tempC === null || tempC === undefined ? null : Number(tempC);
    this._renderLive();
  }

  setUnit(unit) {
    this.unit = unit === "f" ? "f" : "c";
    this._updateAxisLabels();
    this._renderLive();
    this._renderTooltip();
  }

  destroy() {
    window.removeEventListener("pointermove", this._onPointerMove);
    window.removeEventListener("pointerup", this._onPointerUp);
    window.removeEventListener("pointercancel", this._onPointerUp);
    this.svg?.removeEventListener("pointerdown", this._onPointerDown);
    this.svg?.removeEventListener("dblclick", this._onDblClick);
    this.svg?.removeEventListener("contextmenu", this._onContextMenu);
    this.svg?.removeEventListener("keydown", this._onKeyDown);
  }
}
