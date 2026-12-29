// Settings: preferences, device access & specs, about and diagnostics.

import { accessBannerHTML, bindAccessBanner } from "../access.js";
import { api } from "../api.js";
import { icon, logoMark } from "../icons.js";
import { applyState, sendDesktopSetting, store } from "../store.js";
import { confirmModal, toast } from "../ui.js";
import { copyText, escapeHtml } from "../utils.js";

export class SettingsView {
  constructor(container) {
    this.container = container;
    this.state = store.state;
    this.saving = {};
    this.root = null;
  }

  mount() {
    this.container.innerHTML = `
      <div class="page settings-page">
        <div class="page-head">
          <div>
            <div class="eyebrow">Preferences</div>
            <h1>Settings</h1>
            <p class="page-sub">App behavior, device permissions, hardware details and diagnostics.</p>
          </div>
          <div class="page-actions">
            <button class="btn btn-secondary" type="button" data-action="refresh-device">${icon("refresh", 15)}<span>Rescan device</span></button>
          </div>
        </div>

        <div id="settings-banner" class="ov-banner"></div>

        <div class="settings-grid">
          <section class="card settings-card" aria-label="General preferences">
            <div class="settings-card-head">
              <div class="card-title">General</div>
              <p>How LUMonitor behaves on your desktop.</p>
            </div>
            <div class="setting-list">
              <div class="setting-row">
                <div class="setting-text"><strong>Temperature unit</strong><span>Used across the dashboard and live LCD widgets.</span></div>
                <div class="segmented segmented-sm unit-setting" role="group" aria-label="Temperature unit">
                  <button type="button" data-unit-setting="c">°C</button>
                  <button type="button" data-unit-setting="f">°F</button>
                </div>
              </div>
              <div class="setting-row">
                <div class="setting-text"><strong>Launch at login</strong><span>Start minimized in the system tray when you sign in.</span></div>
                <label class="switch"><input type="checkbox" id="set-autostart" aria-label="Launch at login" /><span class="switch-slider"></span></label>
              </div>
              <div class="setting-row">
                <div class="setting-text"><strong>Minimize to tray on close</strong><span id="tray-desc">Keep live LCD widgets updating in the background when you close the window.</span></div>
                <label class="switch"><input type="checkbox" id="set-closeToTray" aria-label="Minimize to tray on close" /><span class="switch-slider"></span></label>
              </div>
              <div class="setting-row">
                <div class="setting-text"><strong>Restore liquid screen on quit</strong><span>Hand the LCD back to the cooler's firmware temperature screen when the app exits. Your saved screen is re-applied next time.</span></div>
                <label class="switch"><input type="checkbox" id="set-restoreOnExit" aria-label="Restore liquid screen on quit" /><span class="switch-slider"></span></label>
              </div>
            </div>
            <div class="settings-card-foot">
              <button class="btn btn-ghost btn-sm" type="button" data-action="reset-prefs">${icon("refresh", 14)}<span>Reset preferences</span></button>
            </div>
          </section>

          <section class="card settings-card" aria-label="Device and access">
            <div class="settings-card-head">
              <div class="card-title">Device &amp; access</div>
              <p>USB permissions and the hardware behind your LCD.</p>
            </div>
            <div id="device-access-block" class="device-access-block"></div>
            <div class="field-label spec-heading">Hardware details</div>
            <div class="device-spec-grid" id="device-spec-grid"></div>
            <div class="device-actions">
              <button class="btn btn-secondary btn-sm" type="button" data-action="refresh-device">${icon("refresh", 14)}<span>Rescan</span></button>
              <button class="btn btn-ghost btn-sm" type="button" data-action="manual-access">${icon("terminal", 14)}<span>View udev command</span></button>
            </div>
          </section>

          <section class="card settings-card settings-card-wide" aria-label="About and diagnostics">
            <div class="about-grid">
              <div class="about-main">
                <div class="about-brand">
                  ${logoMark(46)}
                  <div>
                    <div class="about-title">LUMonitor <span>v${escapeHtml(this.state.version || "1.0.0")}</span></div>
                    <div class="about-tag">Local-first LCD &amp; cooling control for NZXT Kraken and ASUS Ryujin coolers on Linux</div>
                  </div>
                </div>
                <p class="about-p">LUMonitor drives supported AIO LCDs, pump and fan channels directly over USB, using the <code>nzxt_kraken3</code> kernel driver or direct HID telemetry where available. Everything runs on your machine — no account, no cloud, no telemetry.</p>
                <p class="about-p about-fine">Unofficial community software. Not affiliated with or endorsed by NZXT. LCD and speed-control protocols are implemented from community documentation and the liquidctl project. Use custom curves at your own discretion and keep an eye on coolant temperatures while testing.</p>
                <div class="path-list">
                  <div class="path-row"><span>Config</span><code title="${escapeHtml(this.state.platform?.configPath || "")}">${escapeHtml(this.state.platform?.configPath || "—")}</code><button class="icon-btn" type="button" data-copy="${escapeHtml(this.state.platform?.configPath || "")}" aria-label="Copy config path" title="Copy path">${icon("copy", 14)}</button></div>
                  <div class="path-row"><span>Data</span><code title="${escapeHtml(this.state.platform?.dataDir || "")}">${escapeHtml(this.state.platform?.dataDir || "—")}</code><button class="icon-btn" type="button" data-copy="${escapeHtml(this.state.platform?.dataDir || "")}" aria-label="Copy data path" title="Copy path">${icon("copy", 14)}</button></div>
                  <div class="path-row"><span>App</span><code title="${escapeHtml(this.state.platform?.appRoot || "")}">${escapeHtml(this.state.platform?.appRoot || "—")}</code><button class="icon-btn" type="button" data-copy="${escapeHtml(this.state.platform?.appRoot || "")}" aria-label="Copy app path" title="Copy path">${icon("copy", 14)}</button></div>
                </div>
              </div>
              <div class="diagnostics">
                <div class="diagnostics-head">
                  <div>
                    <div class="card-title">Diagnostics log</div>
                    <p>Recent app and device events, newest first.</p>
                  </div>
                  <div class="diagnostics-actions">
                    <button class="icon-btn" type="button" data-action="refresh-logs" aria-label="Refresh log" title="Refresh log">${icon("refresh", 15)}</button>
                    <button class="btn btn-secondary btn-sm" type="button" data-action="copy-logs">${icon("copy", 14)}<span>Copy</span></button>
                  </div>
                </div>
                <div class="log-list" id="log-list" role="log" aria-label="Diagnostics log"></div>
              </div>
            </div>
          </section>
        </div>
      </div>
    `;
    this.root = this.container.querySelector(".settings-page");
    this.bannerRoot = this.root.querySelector("#settings-banner");
    // One delegated listener handles access buttons in every block within Settings.
    bindAccessBanner(this.root);
    this._bind();
    this._renderAll();
  }

  _renderAll() {
    if (!this.root) return;
    this._renderBanner();
    this._renderControls();
    this._renderDevice();
    this._renderLogs();
  }

  _renderBanner() {
    // Device & access already shows the contextual banner; keep the top slot empty to avoid repetition.
    this.bannerRoot.innerHTML = "";
    this.bannerRoot.style.display = "none";
  }

  _renderControls() {
    const s = this.state.settings || {};
    this.root.querySelectorAll("[data-unit-setting]").forEach((btn) => {
      btn.classList.toggle("is-active", btn.dataset.unitSetting === (s.unit || "c"));
      btn.disabled = Boolean(this.saving.unit);
    });
    const setSwitch = (id, value, disabled = false) => {
      const el = this.root.querySelector(id);
      if (!el) return;
      el.checked = Boolean(value);
      el.disabled = disabled || Object.values(this.saving).some(Boolean);
    };
    setSwitch("#set-autostart", s.autostart);
    const desktop = store.desktop;
    setSwitch("#set-closeToTray", desktop ? s.closeToTray : false, !desktop);
    const trayDesc = this.root.querySelector("#tray-desc");
    if (trayDesc) {
      trayDesc.textContent = desktop
        ? "Keep live LCD widgets updating in the background when you close the window."
        : "Available in the desktop app. Browsers keep the tab open instead.";
    }
    const trayRow = this.root.querySelector("#set-closeToTray")?.closest(".setting-row");
    if (trayRow) trayRow.classList.toggle("is-disabled", !desktop);
    setSwitch("#set-restoreOnExit", s.restoreOnExit);
  }

  _renderDevice() {
    const state = this.state;
    const device = state.device || {};
    const setup = state.setup || {};
    const block = this.root.querySelector("#device-access-block");
    if (block) {
      block.innerHTML = `${accessBannerHTML(state, { includeWhenReady: true })}`;
    }
    const grid = this.root.querySelector("#device-spec-grid");
    if (grid) {
      const usbId = device.usb_id || "1e71:3008";
      const driver = device.driver ? `${device.driver}${device.hwmon ? ` · ${device.hwmon}` : ""}` : device.hwmon || "—";
      const hid = device.hidraw_node || "—";
      const usb = device.usb_node || "—";
      const specs = [
        ["Model", device.model || "NZXT Kraken"],
        ["Family", device.family || "NZXT Kraken"],
        ["USB ID", usbId],
        ["Firmware", device.firmware || "—"],
        ["Serial", device.serial || "—"],
        ["Kernel driver / hwmon", driver],
        ["LCD resolution", `${(device.resolution || [320, 320]).join(" × ")} · ${device.screenLabel || (device.shape === "square" ? "square" : "round")}`],
        ["HID device", hid],
        ["USB bulk device", usb],
        ["Product", device.product || "NZXT KrakenZ Device"],
        ["udev rule", setup.udev_rule_installed ? "Installed" : "Not installed yet"],
      ];
      grid.innerHTML = specs
        .map(
          ([label, value]) => `
          <div class="spec">
            <span>${escapeHtml(label)}</span>
            <strong title="${escapeHtml(String(value))}">${escapeHtml(String(value))}</strong>
          </div>`
        )
        .join("");
    }
  }

  _logLines() {
    const logs = this.state.logs || [];
    return [...logs].reverse();
  }

  _renderLogs() {
    const list = this.root.querySelector("#log-list");
    if (!list) return;
    const logs = this._logLines();
    if (!logs.length) {
      list.innerHTML = `<div class="log-empty">No log entries yet.</div>`;
      return;
    }
    list.innerHTML = logs
      .map((entry) => {
        const time = new Date(entry.ts * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
        return `
          <div class="log-row level-${escapeHtml(entry.level || "info")}">
            <span class="log-time">${escapeHtml(time)}</span>
            <span class="log-level">${escapeHtml(entry.level || "info")}</span>
            <span class="log-msg">${escapeHtml(entry.message || "")}</span>
          </div>`;
      })
      .join("");
  }

  _markSaving(key, value) {
    this.saving[key] = value;
    this._renderControls();
  }

  async _saveSetting(patch, key, successMessage = "") {
    this._markSaving(key, true);
    try {
      const state = await api("/api/settings", { method: "POST", body: patch });
      this.saving[key] = false;
      applyState(state);
      if ("closeToTray" in patch) sendDesktopSetting("closeToTray", patch.closeToTray);
      if (successMessage) toast(successMessage, "success", { duration: 2600 });
    } catch (err) {
      this.saving[key] = false;
      toast(err.message || "Could not save that setting.", "error");
      this._renderControls();
    }
  }

  async _refreshDevice(button) {
    if (this.refreshing) return;
    this.refreshing = true;
    const wasDisabled = button?.disabled;
    if (button) {
      button.disabled = true;
      button.dataset.html = button.innerHTML;
      button.innerHTML = `<span class="spinner spinner-sm"></span><span>Rescanning…</span>`;
    }
    try {
      const state = await api("/api/device/refresh", { method: "POST", body: {} });
      applyState(state);
      const dev = state.device || {};
      if (dev.connected) toast(`${dev.model || "Cooler"} is connected and ready.`, "success");
      else if (dev.access === "permission_denied") toast("Cooler found. Grant hardware access to control it.", "warning");
      else toast(dev.error || "Cooler not detected. Check the USB and power connections.", "warning");
    } catch (err) {
      toast(err.message || "Could not rescan for the cooler.", "error");
    } finally {
      this.refreshing = false;
      if (button && button.isConnected) {
        button.disabled = Boolean(wasDisabled);
        if (button.dataset.html) button.innerHTML = button.dataset.html;
      }
    }
  }

  _bind() {
    this.root.addEventListener("click", async (event) => {
      const unitBtn = event.target.closest("[data-unit-setting]");
      if (unitBtn) {
        const unit = unitBtn.dataset.unitSetting;
        if (unit === (this.state.settings?.unit || "c") || this.saving.unit) return;
        await this._saveSetting({ unit }, "unit");
        return;
      }
      const copyBtn = event.target.closest("[data-copy]");
      if (copyBtn) {
        const text = copyBtn.dataset.copy || "";
        const ok = await copyText(text);
        toast(ok ? "Path copied to clipboard" : "Could not copy automatically.", ok ? "success" : "error", { duration: 2200 });
        return;
      }
      const actionBtn = event.target.closest("[data-action]");
      if (!actionBtn) return;
      const action = actionBtn.dataset.action;
      if (action === "refresh-device") {
        await this._refreshDevice(actionBtn);
      } else if (action === "manual-access") {
        // Opening the modal via the same helper the banner uses.
        this.root.querySelector('[data-access-action="manual"]')?.click();
        if (!this.root.querySelector('[data-access-action="manual"]')) {
          const mod = await import("../access.js");
          await mod.openManualSetupModal();
        }
      } else if (action === "reset-prefs") {
        const ok = await confirmModal({
          title: "Reset preferences?",
          message: "Temperature unit, launch at login, tray behavior and restore-on-quit return to their defaults. Your LCD screens and cooling curves are not changed.",
          confirmLabel: "Reset preferences",
          iconName: "refresh",
          iconTone: "violet",
        });
        if (!ok) return;
        try {
          const state = await api("/api/settings/reset", { method: "POST", body: {} });
          applyState(state);
          setDesktopFromState(state);
          toast("Preferences reset to defaults.", "success", { duration: 2600 });
        } catch (err) {
          toast(err.message || "Could not reset preferences.", "error");
        }
      } else if (action === "refresh-logs") {
        try {
          const state = await api("/api/state");
          applyState(state);
          toast("Diagnostics refreshed.", "info", { duration: 1800 });
        } catch (err) {
          toast(err.message || "Could not refresh diagnostics.", "error");
        }
      } else if (action === "copy-logs") {
        const text = this._logLines()
          .map((e) => `${new Date(e.ts * 1000).toISOString()} [${(e.level || "info").toUpperCase()}] ${e.message}`)
          .join("\n");
        const ok = await copyText(text || "No log entries.");
        toast(ok ? "Diagnostics copied to clipboard." : "Could not copy diagnostics.", ok ? "success" : "error", { duration: 2200 });
      }
    });

    this.root.addEventListener("change", async (event) => {
      const target = event.target;
      const map = {
        "set-autostart": ["autostart", "Launch at login"],
        "set-closeToTray": ["closeToTray", ""],
        "set-restoreOnExit": ["restoreOnExit", ""],
      };
      const entry = map[target.id];
      if (!entry) return;
      const [key, label] = entry;
      const value = Boolean(target.checked);
      const messages = {
        autostart: value ? "LUMonitor will start minimized at login." : "Launch at login disabled.",
        closeToTray: value ? "Closing the window will keep LUMonitor running in the tray." : "Closing the window will quit LUMonitor.",
        restoreOnExit: value ? "The LCD will return to liquid temperature when the app quits." : "The last screen will stay on the LCD when the app quits.",
      };
      await this._saveSetting({ [key]: value }, key, messages[key]);
      void label;
    });
  }

  onState(state) {
    if (!this.root) return;
    this.state = state;
    this._renderAll();
  }

  onReading() {
    // no-op: settings does not display live readings
  }

  destroy() {
    this.root = null;
  }
}

function setDesktopFromState(state) {
  if (state?.settings && "closeToTray" in state.settings) {
    sendDesktopSetting("closeToTray", state.settings.closeToTray);
  }
}
