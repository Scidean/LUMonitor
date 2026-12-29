// Cooling view: pump and radiator fan curves with interactive editors.

import { accessBannerHTML, bindAccessBanner } from "../access.js";
import { api } from "../api.js";
import { CurveEditor } from "../charts.js";
import { icon } from "../icons.js";
import { applyState, navigate, store } from "../store.js";
import { confirmModal, toast } from "../ui.js";
import { clamp, deepClone, escapeHtml, formatTemp, unitSymbol } from "../utils.js";

const CHANNEL_META = {
  pump: {
    title: "Pump",
    icon: "pump",
    tone: "violet",
    accent: "#a78bfa",
    accentRgb: "167,139,250",
    blurb: "7th-generation Asetek pump · speed follows liquid temperature",
    applyLabel: "Apply to pump",
    noun: "pump",
  },
  fan: {
    title: "Fans",
    icon: "wind",
    tone: "cyan",
    accent: "#22d3ee",
    accentRgb: "34,211,238",
    blurb: "Radiator fan channel · curves follow the same liquid sensor",
    applyLabel: "Apply to fans",
    noun: "fan channel",
  },
};

function draftFromApplied(entry, channel) {
  const fallbackPreset = store.state?.presets?.[channel]?.balanced?.points || [[20, 30], [30, 40], [40, 70], [50, 100]];
  return {
    mode: entry.mode === "fixed" ? "fixed" : "curve",
    preset: entry.preset || "custom",
    curve: deepClone(entry.curve && entry.curve.length ? entry.curve : fallbackPreset),
    fixed: Number(entry.fixed ?? (channel === "pump" ? 60 : 50)),
  };
}

export class CoolingView {
  constructor(container) {
    this.container = container;
    this.state = store.state;
    this.unit = this.state.settings.unit || "c";
    this.applied = { pump: deepClone(this.state.cooling.pump), fan: deepClone(this.state.cooling.fan) };
    this.drafts = {
      pump: draftFromApplied(this.applied.pump, "pump"),
      fan: draftFromApplied(this.applied.fan, "fan"),
    };
    this.editors = {};
    this.selected = { pump: -1, fan: -1 };
    this.busy = { pump: false, fan: false };
    this.forceAdopt = { pump: false, fan: false };
    this.limitWarned = { pump: false, fan: false };
  }

  mount() {
    const cards = ["pump", "fan"].map((channel) => this._cardMarkup(channel)).join("");
    this.container.innerHTML = `
      <div class="page cooling-page">
        <div class="page-head">
          <div>
            <div class="eyebrow">Thermal control</div>
            <h1>Cooling</h1>
            <p class="page-sub">Tune how the pump and radiator fans respond to coolant temperature. Curves run on the cooler itself.</p>
          </div>
          <div class="page-actions">
            <span class="live-chip live-chip-soft">${icon("shield", 14)}<span>Stored on the cooler</span></span>
          </div>
        </div>

        <div id="cooling-banner" class="ov-banner"></div>

        <div class="info-strip">
          <div class="info-strip-icon">${icon("shield", 18)}</div>
          <div>
            <strong>Safe by design.</strong> Pump duty never drops below 20%, and both channels are forced to 100% at 59°C liquid temperature.
            Curves you apply here are saved and re-applied automatically whenever LUMonitor starts.
          </div>
        </div>

        <div class="cooling-stack">
          ${cards}
        </div>
      </div>
    `;
    this.root = this.container.querySelector(".cooling-page");
    this.bannerRoot = this.root.querySelector("#cooling-banner");
    this._buildBanner();
    bindAccessBanner(this.bannerRoot);
    this._bindRoot();
    for (const channel of ["pump", "fan"]) {
      this._createEditor(channel);
      this._syncChannelUI(channel);
    }
    this._updateAllMetrics(store.readings || this.state.readings);
  }

  _cardMarkup(channel) {
    const meta = CHANNEL_META[channel];
    const draft = this.drafts[channel];
    const min = this.state.cooling[channel].minDuty;
    const presets = this.state.presets[channel] || {};
    const chips = ["silent", "balanced", "performance", "custom"]
      .map((id) => {
        const label = id === "custom" ? "Custom" : presets[id]?.name || id;
        return `<button type="button" class="chip-btn" data-preset="${id}">${escapeHtml(label)}</button>`;
      })
      .join("");
    const unit = unitSymbol(this.unit);
    return `
      <section class="card cooling-card" data-channel="${channel}" aria-label="${meta.title} control">
        <div class="cooling-head">
          <div class="cooling-head-left">
            <span class="icon-tile ${meta.tone} icon-tile-lg">${icon(meta.icon, 21)}</span>
            <div>
              <div class="cooling-title-row">
                <h2>${meta.title}</h2>
                <span class="status-badge" data-role="badge"></span>
                <span class="unsaved-chip" data-role="unsaved" hidden><i></i>Unsaved changes</span>
              </div>
              <p class="cooling-sub">${meta.blurb}</p>
            </div>
          </div>
          <div class="cooling-live">
            <div class="cooling-live-main"><span data-role="rpm">----</span><small>rpm</small></div>
            <div class="cooling-live-sub"><span data-role="duty">--%</span> duty right now</div>
          </div>
        </div>
        <div class="cooling-body">
          <div class="cooling-controls">
            <div class="field-label">Control mode</div>
            <div class="segmented mode-seg" role="group" aria-label="${meta.title} control mode">
              <button type="button" data-mode="curve">Curve</button>
              <button type="button" data-mode="fixed">Fixed speed</button>
            </div>

            <div class="curve-section" data-role="curve-section">
              <div class="field-label">Preset</div>
              <div class="preset-chips">${chips}</div>
              <p class="preset-desc" data-role="preset-desc"></p>
            </div>

            <div class="fixed-section" data-role="fixed-section" hidden>
              <div class="fixed-readout"><span data-role="fixed-val">${draft.fixed}</span><small>%</small></div>
              <input class="range range-lg" type="range" data-role="fixed-range" min="${min}" max="100" step="1" value="${clamp(draft.fixed, min, 100)}" aria-label="${meta.title} fixed duty" />
              <div class="range-labels"><span>${min}%</span><span>100%</span></div>
              <p class="preset-desc">Runs at a constant duty up to 58°C, then ramps to 100% at 59°C.</p>
            </div>

            <div class="cooling-actions">
              <button class="btn btn-primary apply-btn" type="button" data-action="apply"><span data-role="apply-label">${meta.applyLabel}</span></button>
              <button class="btn btn-ghost max-btn" type="button" data-action="max">${icon("bolt", 14)}<span>Set 100%</span></button>
            </div>
            <div class="cooling-foot-links">
              <button class="link-btn" type="button" data-action="remove-point" hidden>${icon("trash", 13)}<span>Remove selected point</span></button>
              <button class="link-btn" type="button" data-action="reset-draft" hidden>${icon("refresh", 13)}<span>Discard edits</span></button>
            </div>
          </div>

          <div class="cooling-graph">
            <div class="graph-head">
              <div>
                <div class="field-label">${channel === "pump" ? "Pump duty curve" : "Fan duty curve"}</div>
                <p class="graph-sub">Liquid temperature (${unit}) → duty %</p>
              </div>
              <span class="graph-tip">${icon("info", 13)}<span>Drag points · double-click to add · right-click to remove</span></span>
            </div>
            <div class="curve-host" data-role="curve"></div>
            <div class="curve-legend">
              <span><i class="legend-line" style="background:${meta.accent}"></i>${meta.title} duty</span>
              <span><i class="legend-line dashed"></i>Safety ramp · 100% at 59°C</span>
            </div>
          </div>
        </div>
      </section>`;
  }

  _cardEl(channel) {
    return this.root.querySelector(`.cooling-card[data-channel="${channel}"]`);
  }

  _createEditor(channel) {
    const meta = CHANNEL_META[channel];
    const host = this._cardEl(channel).querySelector('[data-role="curve"]');
    const draft = this.drafts[channel];
    const entry = this.state.cooling[channel];
    const editor = new CurveEditor(host, {
      channel,
      accent: meta.accent,
      accentRgb: meta.accentRgb,
      minDuty: entry.minDuty,
      maxPoints: this.state.limits.maxCurvePoints,
      unit: this.unit,
      onChange: (points) => this._onCurveChanged(channel, points),
      onSelect: (idx) => this._onPointSelected(channel, idx),
    });
    editor.setMode(draft.mode);
    editor.setFixedDuty(draft.fixed);
    editor.setCurve(draft.curve);
    editor.setMode(draft.mode);
    editor.setUnit(this.unit);
    editor.setLiveTemp(store.readings?.liquid_temp_c ?? null);
    this.editors[channel] = editor;
  }

  _buildBanner() {
    this.bannerRoot.innerHTML = accessBannerHTML(this.state);
    this.bannerRoot.style.display = this.bannerRoot.innerHTML.trim() ? "" : "none";
  }

  _canApply() {
    const device = this.state.device || {};
    return this.state.demo || (device.found && device.connected && device.access === "ready");
  }

  _isDirty(channel) {
    const applied = this.applied[channel];
    const draft = this.drafts[channel];
    if (!applied.configured) return true;
    if (applied.mode !== draft.mode) return true;
    if (draft.mode === "fixed") return Number(applied.fixed) !== Number(draft.fixed);
    return JSON.stringify(applied.curve) !== JSON.stringify(draft.curve);
  }

  _detectPreset(channel, points) {
    const presets = this.state.presets[channel] || {};
    for (const [id, preset] of Object.entries(presets)) {
      if (JSON.stringify(preset.points) === JSON.stringify(points)) return id;
    }
    return "custom";
  }

  _appliedLabel(channel) {
    const applied = this.applied[channel];
    if (!applied.configured) return "Cooler default";
    if (applied.mode === "fixed") return `Fixed ${applied.fixed}%`;
    if (applied.preset === "custom") return "Custom curve";
    const preset = this.state.presets[channel]?.[applied.preset];
    return `${preset?.name || "Custom"} curve`;
  }

  _onCurveChanged(channel, points) {
    if (this.busy[channel]) return;
    const draft = this.drafts[channel];
    draft.mode = "curve";
    draft.curve = points.map((p) => [p[0], p[1]]);
    draft.preset = this._detectPreset(channel, draft.curve);
    this._syncChannelUI(channel);
  }

  _onPointSelected(channel, idx) {
    this.selected[channel] = idx;
    this._syncChannelUI(channel);
  }

  _syncChannelUI(channel) {
    const card = this._cardEl(channel);
    if (!card) return;
    const meta = CHANNEL_META[channel];
    const draft = this.drafts[channel];
    const dirty = this._isDirty(channel);
    const canApply = this._canApply();
    const busy = this.busy[channel];

    card.querySelectorAll("[data-mode]").forEach((btn) => {
      btn.classList.toggle("is-active", btn.dataset.mode === draft.mode);
      btn.disabled = busy;
    });
    card.querySelectorAll("[data-preset]").forEach((btn) => {
      const active = draft.mode === "curve" && btn.dataset.preset === draft.preset;
      btn.classList.toggle("is-active", active);
      btn.disabled = busy || (btn.dataset.preset === "custom" && draft.preset !== "custom");
    });
    const curveSection = card.querySelector('[data-role="curve-section"]');
    const fixedSection = card.querySelector('[data-role="fixed-section"]');
    if (curveSection) curveSection.hidden = draft.mode !== "curve";
    if (fixedSection) fixedSection.hidden = draft.mode !== "fixed";

    // Preset description
    const descEl = card.querySelector('[data-role="preset-desc"]');
    if (descEl && draft.mode === "curve") {
      if (draft.preset === "custom") {
        descEl.textContent = "Hand-tuned curve · drag, add or remove points on the graph to shape how this channel responds.";
      } else {
        const preset = this.state.presets[channel]?.[draft.preset];
        descEl.textContent = preset?.description || "";
      }
    }

    // Fixed controls
    const fixedVal = card.querySelector('[data-role="fixed-val"]');
    const fixedRange = card.querySelector('[data-role="fixed-range"]');
    const min = this.applied[channel].minDuty ?? card.querySelector('[data-role="fixed-range"]')?.min ?? 0;
    if (fixedVal) fixedVal.textContent = String(draft.fixed);
    if (fixedRange) {
      fixedRange.value = String(clamp(draft.fixed, Number(min), 100));
      fixedRange.disabled = busy;
      const lo = Number(fixedRange.min) || 0;
      const hi = 100;
      const fill = ((Number(fixedRange.value) - lo) / (hi - lo)) * 100;
      fixedRange.style.setProperty("--fill", `${fill}%`);
    }

    // Badges
    const badge = card.querySelector('[data-role="badge"]');
    if (badge) {
      const applied = this.applied[channel];
      badge.className = `status-badge ${applied.configured ? "is-on" : "is-default"}`;
      badge.innerHTML = `<i></i><span>${escapeHtml(this._appliedLabel(channel))}</span>`;
    }
    const unsaved = card.querySelector('[data-role="unsaved"]');
    if (unsaved) unsaved.hidden = !dirty || !canApply;

    // Apply button
    const applyBtn = card.querySelector('[data-action="apply"]');
    if (applyBtn) {
      const label = busy ? "Applying…" : dirty ? meta.applyLabel : "Applied";
      applyBtn.disabled = busy || !dirty || !canApply;
      applyBtn.title = !canApply ? "Hardware access to the cooler is needed first." : "";
      applyBtn.innerHTML = `${
        busy ? '<span class="spinner spinner-sm"></span>' : icon(dirty ? "check" : "shield", 15)
      }<span>${escapeHtml(label)}</span>`;
    }
    const maxBtn = card.querySelector('[data-action="max"]');
    if (maxBtn) maxBtn.disabled = busy || !this._canApply();

    // Link buttons
    const removeBtn = card.querySelector('[data-action="remove-point"]');
    const idx = this.selected[channel];
    if (removeBtn) removeBtn.hidden = !(draft.mode === "curve" && idx >= 0 && draft.curve.length > 2);
    const resetBtn = card.querySelector('[data-action="reset-draft"]');
    if (resetBtn) resetBtn.hidden = !dirty || !this.applied[channel].configured;

    // Keep editor in sync with mode (without resetting curve during drag)
    const editor = this.editors[channel];
    if (editor) {
      if (editor.mode !== draft.mode) editor.setMode(draft.mode);
      editor.setFixedDuty(draft.fixed);
    }
  }

  _updateMetric(channel, reading) {
    const card = this._cardEl(channel);
    if (!card) return;
    const rpm = reading ? reading[`${channel}_rpm`] : null;
    const duty = reading ? reading[`${channel}_duty`] : null;
    const rpmEl = card.querySelector('[data-role="rpm"]');
    const dutyEl = card.querySelector('[data-role="duty"]');
    if (rpmEl) rpmEl.textContent = rpm === null || rpm === undefined ? "----" : Number(rpm).toLocaleString();
    if (dutyEl) dutyEl.textContent = duty === null || duty === undefined ? "--%" : `${duty}%`;
    const ed = this.editors[channel];
    if (ed) ed.setLiveTemp(reading?.liquid_temp_c ?? null);
  }

  _updateAllMetrics(reading) {
    this._updateMetric("pump", reading);
    this._updateMetric("fan", reading);
    for (const channel of ["pump", "fan"]) {
      const ed = this.editors[channel];
      if (ed) ed.setUnit(this.unit);
    }
  }

  _bindRoot() {
    this.root.addEventListener("click", async (event) => {
      const card = event.target.closest(".cooling-card");
      if (card) {
        const channel = card.dataset.channel;
        const draft = this.drafts[channel];
        const editor = this.editors[channel];
        const modeBtn = event.target.closest("[data-mode]");
        if (modeBtn) {
          if (this.busy[channel] || draft.mode === modeBtn.dataset.mode) return;
          draft.mode = modeBtn.dataset.mode;
          this.selected[channel] = -1;
          if (editor) {
            editor.setMode(draft.mode);
            if (draft.mode === "curve") editor.setCurve(draft.curve);
            else editor.setFixedDuty(draft.fixed);
          }
          this._syncChannelUI(channel);
          return;
        }
        const presetBtn = event.target.closest("[data-preset]");
        if (presetBtn) {
          const presetId = presetBtn.dataset.preset;
          if (presetId === "custom" || this.busy[channel]) return;
          const preset = this.state.presets[channel]?.[presetId];
          if (!preset) return;
          draft.mode = "curve";
          draft.preset = presetId;
          draft.curve = deepClone(preset.points);
          this.selected[channel] = -1;
          if (editor) {
            editor.setMode("curve");
            editor.setCurve(draft.curve);
            editor.setFixedDuty(draft.fixed);
          }
          this._syncChannelUI(channel);
          return;
        }
        const actionBtn = event.target.closest("[data-action]");
        if (actionBtn) {
          const action = actionBtn.dataset.action;
          if (action === "apply") await this._applyChannel(channel, actionBtn);
          else if (action === "max") await this._setMax(channel, actionBtn);
          else if (action === "remove-point") {
            editor?.removeSelectedPoint();
            this._syncChannelUI(channel);
          } else if (action === "reset-draft") {
            this._adoptApplied(channel);
          }
          return;
        }
      }
      const goto = event.target.closest("[data-goto]");
      if (goto) navigate(goto.dataset.goto);
    });

    this.root.addEventListener("input", (event) => {
      const card = event.target.closest(".cooling-card");
      if (!card) return;
      const channel = card.dataset.channel;
      const range = event.target.closest('[data-role="fixed-range"]');
      if (!range) return;
      const draft = this.drafts[channel];
      draft.mode = "fixed";
      draft.fixed = clamp(Math.round(Number(range.value)), draft.fixedMin ?? 0, 100);
      this.editors[channel]?.setFixedDuty(draft.fixed);
      this._syncChannelUI(channel);
    });
  }

  _adoptApplied(channel) {
    this.drafts[channel] = draftFromApplied(this.applied[channel], channel);
    this.selected[channel] = -1;
    const editor = this.editors[channel];
    const draft = this.drafts[channel];
    if (editor) {
      editor.setMode("curve");
      editor.setCurve(draft.curve);
      editor.setFixedDuty(draft.fixed);
      editor.setMode(draft.mode);
      editor.setUnit(this.unit);
      editor.setLiveTemp(store.readings?.liquid_temp_c ?? null);
    }
    this._syncChannelUI(channel);
  }

  async _applyChannel(channel, button) {
    if (this.busy[channel]) return;
    const draft = this.drafts[channel];
    const meta = CHANNEL_META[channel];
    const payload =
      draft.mode === "fixed"
        ? { mode: "fixed", fixed: draft.fixed }
        : { mode: "curve", curve: draft.curve, preset: draft.preset };
    this.busy[channel] = true;
    this.forceAdopt[channel] = true;
    this._syncChannelUI(channel);
    try {
      const state = await api(`/api/cooling/${channel}`, { method: "POST", body: payload });
      applyState(state);
      let msg;
      if (draft.mode === "fixed") msg = `${meta.title} is now fixed at ${draft.fixed}%.`;
      else if (draft.preset === "custom") msg = `${meta.title} custom curve applied.`;
      else msg = `${meta.title} is now following the ${this.state.presets[channel]?.[draft.preset]?.name || "selected"} curve.`;
      toast(msg, "success", { title: "Cooling updated", duration: 3000 });
    } catch (err) {
      this.forceAdopt[channel] = false;
      toast(err.message || `Could not update the ${meta.noun}.`, "error");
    } finally {
      this.busy[channel] = false;
      this.forceAdopt[channel] = false;
      this._syncChannelUI(channel);
    }
  }

  async _setMax(channel) {
    if (this.busy[channel] || !this._canApply()) return;
    const meta = CHANNEL_META[channel];
    const ok = await confirmModal({
      title: `Set ${meta.title.toLowerCase()} to 100%?`,
      message: `This overrides the current ${meta.noun} curve with a fixed 100% speed. You can apply a curve again at any time.`,
      confirmLabel: "Set 100%",
      iconName: "bolt",
      iconTone: "amber",
    });
    if (!ok) return;
    this.busy[channel] = true;
    this.forceAdopt[channel] = true;
    this._syncChannelUI(channel);
    try {
      const state = await api(`/api/cooling/${channel}/reset`, { method: "POST", body: {} });
      applyState(state);
      toast(`${meta.title} set to 100%.`, "success", { duration: 2800 });
    } catch (err) {
      this.forceAdopt[channel] = false;
      toast(err.message || `Could not set the ${meta.noun} to 100%.`, "error");
    } finally {
      this.busy[channel] = false;
      this.forceAdopt[channel] = false;
      this._syncChannelUI(channel);
    }
  }

  onState(state) {
    if (!this.root) return;
    this.state = state;
    this.unit = state.settings.unit || "c";
    this._buildBanner();
    for (const channel of ["pump", "fan"]) {
      const newApplied = deepClone(state.cooling[channel]);
      const adopt = this.forceAdopt[channel] || !this._isDirty(channel);
      this.applied[channel] = newApplied;
      if (adopt) {
        this._adoptApplied(channel);
      } else {
        const ed = this.editors[channel];
        if (ed) {
          ed.setUnit(this.unit);
          // Keep the applied badge/dirty state accurate even while the draft stays unsaved.
          this._syncChannelUI(channel);
        }
      }
    }
    this._updateAllMetrics(store.readings || state.readings);
  }

  onReading(reading) {
    if (!this.root) return;
    this._updateMetric("pump", reading);
    this._updateMetric("fan", reading);
  }

  destroy() {
    Object.values(this.editors).forEach((ed) => ed?.destroy());
    this.editors = {};
  }
}
