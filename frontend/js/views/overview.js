// Overview dashboard: live liquid temperature gauge, cooling metrics, history chart and LCD quick card.

import { accessBannerHTML, bindAccessBanner } from "../access.js";
import { api, apiBlob } from "../api.js";
import { HistoryChart } from "../charts.js";
import { icon } from "../icons.js";
import { activeScreenInfo, lcdIsKnown, miniLcdHTML, nativeLcdHTML } from "../lcd-shared.js";
import { applyState, navigate, store } from "../store.js";
import { toast } from "../ui.js";
import {
  clamp,
  escapeHtml,
  formatTemp,
  relativeTime,
  temperatureStatus,
  toUnit,
  unitSymbol,
} from "../utils.js";

const GAUGE_COLORS = {
  optimal: ["#22d3ee", "#8b5cf6"],
  warm: ["#fbbf24", "#fb923c"],
  hot: ["#fb923c", "#fb7185"],
  critical: ["#fb7185", "#ef4444"],
  offline: ["#475569", "#64748b"],
};

function coolingBadge(state, channel) {
  const entry = state.cooling?.[channel];
  if (!entry) return "Cooler default";
  if (!entry.configured) return "Cooler default";
  if (entry.mode === "fixed") return `Fixed ${entry.fixed}%`;
  if (entry.preset === "custom") return "Custom curve";
  const preset = state.presets?.[channel]?.[entry.preset];
  return `Curve · ${preset?.name || entry.preset}`;
}

export class OverviewView {
  constructor(container) {
    this.container = container;
    this.state = store.state;
    this.unit = this.state.settings.unit || "c";
    this.windowSec = 300;
    this.chart = null;
    this.miniKey = null;
    this.miniBlobUrl = null;
    this.miniFetchSeq = 0;
    this.lcdCardBuiltKey = null;
    this.busy = false;
    this._onResize = () => this.chart?.resize();
  }

  mount() {
    this.container.innerHTML = `
      <div class="page overview-page">
        <div class="page-head">
          <div>
            <div class="eyebrow">Dashboard</div>
            <h1>Overview</h1>
            <p class="page-sub">Live telemetry from your ${escapeHtml(this.state.device?.model || "NZXT Kraken")} and the system it keeps cool.</p>
          </div>
          <div class="page-actions">
            <span class="live-chip" title="Updates every second"><span class="live-dot"></span><span>Live telemetry</span></span>
            <div class="segmented unit-toggle" role="group" aria-label="Temperature unit">
              <button type="button" data-unit="c">°C</button>
              <button type="button" data-unit="f">°F</button>
            </div>
          </div>
        </div>

        <div id="ov-banner" class="ov-banner"></div>

        <div class="overview-grid">
          <section class="card gauge-card">
            <div class="card-topline">
              <div>
                <div class="card-kicker">Liquid coolant</div>
                <div class="card-title-sm">${escapeHtml(this.state.device?.shortModel || "Cooler")} · Pump head sensor</div>
              </div>
              <span class="status-pill" id="ov-status-pill"><i></i><span>Optimal</span></span>
            </div>
            <div class="gauge-stage" id="gauge-stage" data-status="optimal">
              <svg class="gauge-svg" viewBox="0 0 240 240" aria-hidden="true">
                <defs>
                  <linearGradient id="gauge-gradient" x1="30" y1="210" x2="210" y2="40" gradientUnits="userSpaceOnUse">
                    <stop offset="0%" style="stop-color:var(--gauge-a,#22d3ee)"/>
                    <stop offset="100%" style="stop-color:var(--gauge-b,#8b5cf6)"/>
                  </linearGradient>
                  <filter id="gauge-glow" x="-30%" y="-30%" width="160%" height="160%">
                    <feGaussianBlur stdDeviation="5" result="blur"/>
                    <feMerge><feMergeNode in="blur"/><feMergeNode in="SourceGraphic"/></feMerge>
                  </filter>
                </defs>
                <circle cx="120" cy="120" r="96" pathLength="100" class="gauge-track" transform="rotate(135 120 120)"/>
                <circle cx="120" cy="120" r="96" pathLength="100" class="gauge-progress" id="gauge-progress" transform="rotate(135 120 120)" stroke-dasharray="0 100" filter="url(#gauge-glow)"/>
                <circle cx="120" cy="120" r="82" class="gauge-inner"/>
                <g class="gauge-ticks" id="gauge-ticks"></g>
              </svg>
              <div class="gauge-center">
                <div class="gauge-label">LIQUID TEMP</div>
                <div class="gauge-value"><span id="ov-temp-num">--.-</span><span class="gauge-unit" id="ov-temp-unit">°C</span></div>
                <div class="gauge-blurb" id="ov-temp-blurb">Waiting for telemetry</div>
              </div>
            </div>
            <div class="gauge-facts">
              <div class="gauge-fact"><span>Pump duty</span><strong id="ov-fact-pump">--%</strong></div>
              <div class="gauge-fact"><span>Fan duty</span><strong id="ov-fact-fan">--%</strong></div>
              <div class="gauge-fact"><span>Safe ceiling</span><strong id="ov-fact-ceiling">60°C</strong></div>
            </div>
          </section>

          <section class="card metric-card pump-card" data-goto="cooling" role="button" tabindex="0" aria-label="Open cooling settings">
            <div class="metric-head">
              <div class="metric-name"><span class="icon-tile violet">${icon("pump", 19)}</span><div><div class="metric-title">Pump</div><div class="metric-sub">${escapeHtml(this.state.device?.shortModel || "Cooler")} · liquid cooler</div></div></div>
              <span class="chip" id="ov-pump-mode">Cooler default</span>
            </div>
            <div class="metric-main"><span class="metric-big" id="ov-pump-rpm">----</span><span class="metric-unit">rpm</span></div>
            <div class="meter-row"><span>Duty</span><strong id="ov-pump-duty">--%</strong></div>
            <div class="meter"><i id="ov-pump-bar"></i></div>
          </section>

          <section class="card metric-card cpu-card">
            <div class="metric-head">
              <div class="metric-name"><span class="icon-tile amber">${icon("cpu", 19)}</span><div><div class="metric-title">CPU</div><div class="metric-sub" id="ov-cpu-name">Processor package</div></div></div>
            </div>
            <div class="metric-main"><span class="metric-big" id="ov-cpu-temp">--</span><span class="metric-unit">°C</span></div>
            <div class="meter-row"><span>Utilization</span><strong id="ov-cpu-load">--%</strong></div>
            <div class="meter meter-warm"><i id="ov-cpu-bar"></i></div>
          </section>

          <section class="card metric-card fan-card" data-goto="cooling" role="button" tabindex="0" aria-label="Open cooling settings">
            <div class="metric-head">
              <div class="metric-name"><span class="icon-tile cyan">${icon("wind", 19)}</span><div><div class="metric-title">Fans</div><div class="metric-sub">Radiator fans · fan channel</div></div></div>
              <span class="chip" id="ov-fan-mode">Cooler default</span>
            </div>
            <div class="metric-main"><span class="metric-big" id="ov-fan-rpm">----</span><span class="metric-unit">rpm</span></div>
            <div class="meter-row"><span>Duty</span><strong id="ov-fan-duty">--%</strong></div>
            <div class="meter meter-cyan"><i id="ov-fan-bar"></i></div>
          </section>

          <section class="card metric-card gpu-card">
            <div class="metric-head">
              <div class="metric-name"><span class="icon-tile emerald">${icon("gpu", 19)}</span><div><div class="metric-title">GPU</div><div class="metric-sub" id="ov-gpu-name">Graphics processor</div></div></div>
            </div>
            <div class="metric-main"><span class="metric-big" id="ov-gpu-temp">--</span><span class="metric-unit">°C</span></div>
            <div class="meter-row"><span id="ov-gpu-vram">VRAM unavailable</span><strong id="ov-gpu-load">--%</strong></div>
            <div class="meter meter-emerald"><i id="ov-gpu-bar"></i></div>
          </section>

          <section class="card chart-card">
            <div class="chart-head">
              <div>
                <div class="card-title">Temperature history</div>
                <div class="chart-legend" id="chart-legend">
                  <span class="legend-item"><i style="background:#22d3ee"></i>Liquid <b id="leg-liquid">--</b></span>
                  <span class="legend-item"><i style="background:#a78bfa"></i>CPU <b id="leg-cpu">--</b></span>
                  <span class="legend-item"><i style="background:#34d399"></i>GPU <b id="leg-gpu">--</b></span>
                </div>
              </div>
              <div class="segmented segmented-sm" role="group" aria-label="History window">
                <button type="button" data-window="60">1M</button>
                <button type="button" data-window="300" class="is-active">5M</button>
                <button type="button" data-window="600">10M</button>
              </div>
            </div>
            <div class="chart-wrap" id="chart-wrap">
              <canvas id="history-chart" aria-label="Temperature history chart"></canvas>
              <div class="chart-tooltip" id="chart-tooltip" hidden></div>
            </div>
          </section>

          <section class="card lcd-quick-card">
            <div class="lcd-quick-head">
              <div>
                <div class="card-title">On the LCD</div>
                <div class="lcd-quick-status" id="ov-lcd-status">Checking display…</div>
              </div>
              <span class="status-pill status-pill-soft" id="ov-lcd-badge"><i></i><span>Active</span></span>
            </div>
            <div id="ov-lcd-body"></div>
          </section>
        </div>
      </div>
    `;

    this.root = this.container.querySelector(".overview-page");
    this.tooltip = this.root.querySelector("#chart-tooltip");
    this.tooltipsWrap = this.root.querySelector("#chart-wrap");
    this._buildGaugeTicks();
    this._bind();
    this._initChart();
    this._buildBanner();
    this._syncUnits();
    this._updateReadings(store.readings || this.state.readings);
    this._updateStatic();
    this._updateLcdCard(true);
    window.addEventListener("resize", this._onResize);
  }

  _buildGaugeTicks() {
    const g = this.root.querySelector("#gauge-ticks");
    if (!g) return;
    let html = "";
    // 36 small ticks around the 270 degree arc; every third tick is longer.
    for (let i = 0; i <= 36; i += 1) {
      const major = i % 6 === 0;
      const angle = ((135 + (270 * i) / 36) * Math.PI) / 180;
      const r1 = major ? 72 : 75;
      const r2 = 79;
      const cx = 120;
      const cy = 120;
      const x1 = cx + r1 * Math.cos(angle);
      const y1 = cy + r1 * Math.sin(angle);
      const x2 = cx + r2 * Math.cos(angle);
      const y2 = cy + r2 * Math.sin(angle);
      html += `<line x1="${x1.toFixed(2)}" y1="${y1.toFixed(2)}" x2="${x2.toFixed(2)}" y2="${y2.toFixed(2)}" class="${major ? "tick-major" : "tick-minor"}"/>`;
    }
    g.innerHTML = html;
  }

  _initChart() {
    const canvas = this.root.querySelector("#history-chart");
    if (!canvas) return;
    this.chart = new HistoryChart(canvas, {
      unit: this.unit,
      windowSec: this.windowSec,
      onHover: (info) => this._onChartHover(info),
    });
    this.chart.setData(store.history);
  }

  _onChartHover(info) {
    if (!this.tooltip || !this.tooltipsWrap) return;
    if (!info || !info.visible) {
      this.tooltip.hidden = true;
      return;
    }
    const wrapW = this.tooltipsWrap.clientWidth || 400;
    const wrapH = this.tooltipsWrap.clientHeight || 220;
    const left = clamp(info.x + 14, 8, wrapW - 162);
    const top = clamp(info.y - 40, 6, wrapH - 104);
    this.tooltip.style.left = `${left}px`;
    this.tooltip.style.top = `${top}px`;
    const time = new Date(info.ts * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
    this.tooltip.innerHTML = `
      <div class="ct-time">${time}</div>
      <div class="ct-row"><i style="background:#22d3ee"></i><span>Liquid</span><b>${formatTemp(info.liquid, this.unit, { decimals: 1 })}</b></div>
      <div class="ct-row"><i style="background:#a78bfa"></i><span>CPU</span><b>${formatTemp(info.cpu, this.unit, { decimals: 1 })}</b></div>
      <div class="ct-row"><i style="background:#34d399"></i><span>GPU</span><b>${formatTemp(info.gpu, this.unit, { decimals: 1 })}</b></div>
    `;
    this.tooltip.hidden = false;
  }

  _bind() {
    this.root.addEventListener("click", async (event) => {
      const unitBtn = event.target.closest("[data-unit]");
      if (unitBtn) {
        const unit = unitBtn.dataset.unit;
        if (unit === this.unit || this.unitBusy) return;
        this.unitBusy = true;
        try {
          const state = await api("/api/settings", { method: "POST", body: { unit } });
          applyState(state);
        } catch (err) {
          toast(err.message || "Could not change the temperature unit.", "error");
        } finally {
          this.unitBusy = false;
        }
        return;
      }
      const winBtn = event.target.closest("[data-window]");
      if (winBtn) {
        this.windowSec = Number(winBtn.dataset.window);
        this.root.querySelectorAll("[data-window]").forEach((b) => b.classList.toggle("is-active", b === winBtn));
        this.chart?.setWindow(this.windowSec);
        return;
      }
      const goto = event.target.closest("[data-goto]");
      if (goto && !event.target.closest("button")) {
        navigate(goto.dataset.goto);
        return;
      }
      const action = event.target.closest("[data-ov-action]");
      if (action) {
        const kind = action.dataset.ovAction;
        if (kind === "lcd") navigate("lcd");
        else if (kind === "liquid") await this._showLiquid(action);
      }
    });
    this.root.addEventListener("keydown", (event) => {
      if ((event.key === "Enter" || event.key === " ") && event.target.matches(".metric-card[data-goto]")) {
        event.preventDefault();
        navigate(event.target.dataset.goto);
      }
    });
    this._bannerRoot = this.root.querySelector("#ov-banner");
    bindAccessBanner(this._bannerRoot);
  }

  _buildBanner() {
    this._bannerRoot.innerHTML = accessBannerHTML(this.state);
    this._bannerRoot.style.display = this._bannerRoot.innerHTML.trim() ? "" : "none";
  }

  async _showLiquid(button) {
    if (this.busy) return;
    this.busy = true;
    const original = button.innerHTML;
    button.disabled = true;
    button.innerHTML = `<span class="spinner spinner-sm"></span><span>Applying…</span>`;
    try {
      const state = await api("/api/lcd/screen", { method: "POST", body: { type: "liquid" } });
      applyState(state);
      toast("Liquid temperature screen is now showing on the LCD.", "success", { title: "Display updated" });
    } catch (err) {
      toast(err.message || "Could not switch the LCD to liquid temperature mode.", "error");
    } finally {
      this.busy = false;
      button.disabled = false;
      button.innerHTML = original;
    }
  }

  _syncUnits() {
    this.root.querySelectorAll("[data-unit]").forEach((btn) => {
      btn.classList.toggle("is-active", btn.dataset.unit === this.unit);
    });
  }

  _updateStatic() {
    const state = this.state;
    this._buildBanner();
    this.root.querySelectorAll("[data-unit]").forEach((btn) => btn.classList.toggle("is-active", btn.dataset.unit === this.unit));
    const setChip = (id, text) => {
      const el = this.root.querySelector(id);
      if (el) el.textContent = text;
    };
    setChip("#ov-pump-mode", coolingBadge(state, "pump"));
    setChip("#ov-fan-mode", coolingBadge(state, "fan"));
    const cpuName = this.root.querySelector("#ov-cpu-name");
    if (cpuName) cpuName.textContent = state.readings?.cpu_name || "Processor package";
    const gpuName = this.root.querySelector("#ov-gpu-name");
    if (gpuName) gpuName.textContent = state.readings?.gpu_name || "Graphics processor";
    this._updateLcdCard(false);
  }

  _lcdCardKey() {
    const lcd = this.state.lcd || {};
    const live = lcd.live || {};
    const asset = (this.state.assets || []).find((a) => a.id === lcd.assetId);
    return JSON.stringify([
      lcd.mode,
      live.template,
      live.accent,
      live.refreshInterval,
      live.template === "custom" ? live.widgetName : null,
      live.template === "custom" ? JSON.stringify(live.custom || null) : null,
      lcd.builtinId,
      lcd.assetId,
      asset?.name,
      lcd.brightness,
      lcd.orientation,
      this.unit,
      (this.state.library || []).map((l) => l.id).join(","),
    ]);
  }

  _updateLcdCard(force = false) {
    const info = activeScreenInfo(this.state);
    const lcd = this.state.lcd || {};
    const statusEl = this.root.querySelector("#ov-lcd-status");
    if (statusEl) statusEl.textContent = info.subtitle;
    const badge = this.root.querySelector("#ov-lcd-badge");
    if (badge) {
      const hasError = Boolean(lcd.lastError);
      const unknown = info.kind === "unknown";
      badge.className = `status-pill status-pill-soft${hasError || unknown ? " is-warn" : ""}`;
      badge.innerHTML = `<i></i><span>${unknown ? "Access needed" : hasError ? "Needs attention" : "Active"}</span>`;
    }
    const key = this._lcdCardKey();
    const body = this.root.querySelector("#ov-lcd-body");
    if (!force && key === this.lcdCardBuiltKey) {
      // While showing native liquid, only the temperature inside the mini preview changes.
      if (info.kind === "liquid") this._updateMiniNative();
      return;
    }
    this.lcdCardBuiltKey = key;
    const orientation = Number(lcd.orientation || 0);
    const errorHtml = lcd.lastError
      ? `<div class="lcd-quick-error">${icon("alert", 14)}<span>${escapeHtml(lcd.lastError)}</span></div>`
      : "";
    body.innerHTML = `
      <div class="lcd-quick-body">
        <div class="mini-lcd ${this.state.device?.shape === "square" ? "shape-square" : this.state.device?.shape === "rect" ? "shape-rect" : "shape-circle"}" id="ov-mini-lcd" style="--lcd-aspect:${(this.state.device?.resolution || [320, 320]).join(" / ")}" aria-label="Current LCD preview">
          ${miniLcdHTML(info, this.state)}
        </div>
        <div class="lcd-quick-info">
          <div class="lcd-quick-title">${escapeHtml(info.title)}</div>
          <div class="lcd-quick-desc">${escapeHtml(info.description)}</div>
          ${
            info.kind !== "unknown"
              ? `<div class="lcd-quick-meta">
            <span class="meta-pill">${icon("sun", 12)} ${Math.round(Number(lcd.brightness ?? 50))}%</span>
            <span class="meta-pill">${icon("rotate", 12)} ${orientation}°</span>
            ${lcd.mode === "live" ? `<span class="meta-pill meta-pill-accent">${icon("bolt", 12)} ${lcd.live?.refreshInterval || 3}s loop</span>` : ""}
          </div>`
              : ""
          }
          ${errorHtml}
        </div>
      </div>
      <div class="lcd-quick-actions">
        <button class="btn btn-primary" type="button" data-ov-action="lcd">${icon(info.kind === "unknown" ? "shield" : "sparkles", 15)}<span>${info.kind === "unknown" ? "Set up display control" : "Customize display"}</span></button>
        ${info.kind !== "unknown" && lcd.mode !== "liquid" ? `<button class="btn btn-secondary" type="button" data-ov-action="liquid">${icon("thermometer", 15)}<span>Show liquid temp</span></button>` : ""}
      </div>
    `;
    if (info.kind === "live") {
      const img = body.querySelector("[data-mini-live]");
      if (img) this._fetchMiniLive(img, info);
    }
  }

  async _fetchMiniLive(img, info) {
    const seq = ++this.miniFetchSeq;
    try {
      const payload = { template: info.template, accent: info.accent, unit: this.unit };
      if (info.template === "custom") payload.custom = info.custom;
      const blob = await apiBlob("/api/lcd/preview", { method: "POST", body: payload });
      if (seq !== this.miniFetchSeq || !img.isConnected) return;
      if (this.miniBlobUrl) URL.revokeObjectURL(this.miniBlobUrl);
      this.miniBlobUrl = URL.createObjectURL(blob);
      img.src = this.miniBlobUrl;
    } catch (_err) {
      // Quietly keep the placeholder if preview rendering fails.
    }
  }

  _updateMiniNative() {
    const holder = this.root.querySelector("#ov-mini-lcd .mini-lcd-content");
    if (holder) holder.innerHTML = nativeLcdHTML(store.readings?.liquid_temp_c, this.unit);
  }

  _updateReadings(r) {
    if (!this.root) return;
    const unit = this.unit;
    const temp = r?.liquid_temp_c ?? null;
    const status = temperatureStatus(temp);
    const colors = GAUGE_COLORS[status.key] || GAUGE_COLORS.offline;
    const stage = this.root.querySelector("#gauge-stage");
    if (stage) {
      stage.dataset.status = status.key;
      stage.style.setProperty("--gauge-a", colors[0]);
      stage.style.setProperty("--gauge-b", colors[1]);
    }
    const progress = this.root.querySelector("#gauge-progress");
    if (progress) {
      const pct = temp === null || temp === undefined ? 0 : clamp((temp - 15) / (59 - 15), 0.01, 1);
      progress.setAttribute("stroke-dasharray", `${(75 * pct).toFixed(2)} 100`);
    }
    const numEl = this.root.querySelector("#ov-temp-num");
    if (numEl) numEl.textContent = temp === null || temp === undefined ? "--.-" : toUnit(temp, unit).toFixed(1);
    const unitEl = this.root.querySelector("#ov-temp-unit");
    if (unitEl) unitEl.textContent = unitSymbol(unit);
    const blurb = this.root.querySelector("#ov-temp-blurb");
    if (blurb) blurb.textContent = status.blurb;
    const pill = this.root.querySelector("#ov-status-pill");
    if (pill) {
      pill.style.setProperty("--pill-color", status.color);
      pill.querySelector("span").textContent = status.label;
    }

    // Pump & fans
    const setText = (sel, text) => {
      const el = this.root.querySelector(sel);
      if (el) el.textContent = text;
    };
    const pumpDuty = r?.pump_duty;
    const fanDuty = r?.fan_duty;
    const pumpRpm = r?.pump_rpm;
    const fanRpm = r?.fan_rpm;
    setText("#ov-pump-rpm", pumpRpm === null || pumpRpm === undefined ? "----" : pumpRpm.toLocaleString());
    setText("#ov-pump-duty", pumpDuty === null || pumpDuty === undefined ? "--%" : `${pumpDuty}%`);
    setText("#ov-fan-rpm", fanRpm === null || fanRpm === undefined ? "----" : fanRpm.toLocaleString());
    setText("#ov-fan-duty", fanDuty === null || fanDuty === undefined ? "--%" : `${fanDuty}%`);
    setText("#ov-fact-pump", pumpDuty === null || pumpDuty === undefined ? "--%" : `${pumpDuty}%`);
    setText("#ov-fact-fan", fanDuty === null || fanDuty === undefined ? "--%" : `${fanDuty}%`);
    setText("#ov-fact-ceiling", formatTemp(60, unit, { decimals: 0 }));
    const pumpBar = this.root.querySelector("#ov-pump-bar");
    if (pumpBar) pumpBar.style.width = `${clamp(pumpDuty ?? 0, 0, 100)}%`;
    const fanBar = this.root.querySelector("#ov-fan-bar");
    if (fanBar) fanBar.style.width = `${clamp(fanDuty ?? 0, 0, 100)}%`;

    // CPU & GPU
    const cpuTemp = r?.cpu_temp_c;
    const cpuLoad = r?.cpu_load;
    const cpuTempEl = this.root.querySelector("#ov-cpu-temp");
    if (cpuTempEl) cpuTempEl.textContent = cpuTemp === null || cpuTemp === undefined ? "--" : toUnit(cpuTemp, unit).toFixed(0);
    const cpuUnitEl = cpuTempEl?.parentElement?.querySelector(".metric-unit");
    if (cpuUnitEl) cpuUnitEl.textContent = unitSymbol(unit);
    setText("#ov-cpu-load", cpuLoad === null || cpuLoad === undefined ? "--%" : `${Math.round(cpuLoad)}%`);
    setText("#ov-cpu-load-chip", cpuLoad === null || cpuLoad === undefined ? "--% load" : `${Math.round(cpuLoad)}% load`);
    const cpuBar = this.root.querySelector("#ov-cpu-bar");
    if (cpuBar) cpuBar.style.width = `${clamp(cpuLoad ?? 0, 0, 100)}%`;

    const gpuTemp = r?.gpu_temp_c;
    const gpuLoad = r?.gpu_load;
    const gpuTempEl = this.root.querySelector("#ov-gpu-temp");
    if (gpuTempEl) gpuTempEl.textContent = gpuTemp === null || gpuTemp === undefined ? "--" : toUnit(gpuTemp, unit).toFixed(0);
    const gpuUnitEl = gpuTempEl?.parentElement?.querySelector(".metric-unit");
    if (gpuUnitEl) gpuUnitEl.textContent = unitSymbol(unit);
    setText("#ov-gpu-load", gpuLoad === null || gpuLoad === undefined ? "--%" : `${Math.round(gpuLoad)}%`);
    setText("#ov-gpu-load-chip", gpuLoad === null || gpuLoad === undefined ? "--% load" : `${Math.round(gpuLoad)}% load`);
    const gpuBar = this.root.querySelector("#ov-gpu-bar");
    if (gpuBar) gpuBar.style.width = `${clamp(gpuLoad ?? 0, 0, 100)}%`;
    const vram = this.root.querySelector("#ov-gpu-vram");
    if (vram) {
      if (r?.gpu_mem_used_mb && r?.gpu_mem_total_mb) {
        vram.textContent = `VRAM ${(r.gpu_mem_used_mb / 1024).toFixed(1)} / ${(r.gpu_mem_total_mb / 1024).toFixed(0)} GB`;
      } else {
        vram.textContent = "VRAM unavailable";
      }
    }

    // Legend values
    setText("#leg-liquid", formatTemp(temp, unit, { decimals: 1 }));
    setText("#leg-cpu", formatTemp(cpuTemp, unit, { decimals: 0 }));
    setText("#leg-gpu", formatTemp(gpuTemp, unit, { decimals: 0 }));

    this.chart?.setData(store.history);
    if (lcdIsKnown(this.state) && (this.state.lcd?.mode || "liquid") === "liquid") this._updateMiniNative();
  }

  onState(state) {
    this.state = state;
    this.unit = state.settings.unit || "c";
    this._syncUnits();
    this.chart?.setUnit(this.unit);
    this._updateStatic();
    this._updateReadings(store.readings || state.readings);
  }

  onReading(reading) {
    this._updateReadings(reading);
  }

  destroy() {
    window.removeEventListener("resize", this._onResize);
    this.chart?.destroy();
    if (this.miniBlobUrl) URL.revokeObjectURL(this.miniBlobUrl);
  }
}
