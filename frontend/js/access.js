// Hardware access banners and the one-time permission flow.

import { api } from "./api.js";
import { icon } from "./icons.js";
import { applyState, store } from "./store.js";
import { openModal, toast } from "./ui.js";
import { copyText, escapeHtml } from "./utils.js";

export function accessState(state = store.state) {
  const device = state?.device || {};
  if (state?.demo) return "demo";
  if (!device.found) return "not_found";
  if (device.access === "permission_denied") return "permission_denied";
  if (device.access === "nodes_missing") return "nodes_missing";
  if (!device.connected) return "disconnected";
  return "ready";
}

export function accessBannerHTML(state = store.state, { includeWhenReady = false } = {}) {
  const kind = accessState(state);
  const device = state?.device || {};
  if (kind === "demo" || kind === "ready") {
    if (kind === "ready" && includeWhenReady) {
      return `
        <div class="access-banner tone-good">
          <div class="access-banner-icon">${icon("shield", 20)}</div>
          <div class="access-banner-text">
            <div class="access-banner-title">Hardware access is ready</div>
            <div class="access-banner-desc">Your user can talk to the cooler's HID and bulk USB interfaces. Commands are sent directly over USB; the kernel hwmon driver keeps telemetry fresh.</div>
          </div>
          <div class="access-banner-actions">
            <button class="btn btn-secondary btn-sm" type="button" data-access-action="refresh">${icon("refresh", 14)}<span>Rescan device</span></button>
          </div>
        </div>`;
    }
    return "";
  }
  if (kind === "not_found") {
    return `
      <div class="access-banner tone-danger">
        <div class="access-banner-icon">${icon("alert", 20)}</div>
        <div class="access-banner-text">
          <div class="access-banner-title">Supported cooler not detected</div>
          <div class="access-banner-desc">No supported LCD cooler is visible (NZXT Kraken <code>1e71:3008/300c/300e/3012/3014</code>; ASUS Ryujin III <code>0b05:1aa2/1ada/1ade/1bcb</code>). Check that the pump's USB cable is plugged into a motherboard header and that its power is connected, then rescan.</div>
        </div>
        <div class="access-banner-actions">
          <button class="btn btn-secondary btn-sm" type="button" data-access-action="refresh">${icon("refresh", 14)}<span>Rescan</span></button>
        </div>
      </div>`;
  }
  if (kind === "permission_denied") {
    return `
      <div class="access-banner tone-warning">
        <div class="access-banner-icon">${icon("shieldAlert", 20)}</div>
        <div class="access-banner-text">
          <div class="access-banner-title">One-time setup: grant your user access to the cooler</div>
          <div class="access-banner-desc">Live temperatures already work. To switch the LCD or change pump and fan curves, Linux needs a udev rule so your user can write to <code>${escapeHtml(device.hidraw_node || "/dev/hidraw")}</code> and <code>${escapeHtml(device.usb_node || "usbfs")}</code>.</div>
        </div>
        <div class="access-banner-actions">
          <button class="btn btn-primary btn-sm" type="button" data-access-action="grant">${icon("shield", 14)}<span>Grant access</span></button>
          <button class="btn btn-ghost btn-sm" type="button" data-access-action="manual">Manual setup</button>
        </div>
      </div>`;
  }
  if (kind === "nodes_missing") {
    return `
      <div class="access-banner tone-warning">
        <div class="access-banner-icon">${icon("alert", 20)}</div>
        <div class="access-banner-text">
          <div class="access-banner-title">Device nodes are not available</div>
          <div class="access-banner-desc">The cooler is on the USB bus, but its <code>/dev/hidraw</code> or usbfs node cannot be seen from this environment. Run LUMonitor on the host desktop, then rescan.</div>
        </div>
        <div class="access-banner-actions">
          <button class="btn btn-secondary btn-sm" type="button" data-access-action="refresh">${icon("refresh", 14)}<span>Rescan</span></button>
        </div>
      </div>`;
  }
  // disconnected / initialization error
  const detail = device.error || "The device was found but could not be opened yet.";
  return `
    <div class="access-banner tone-warning">
      <div class="access-banner-icon">${icon("alert", 20)}</div>
      <div class="access-banner-text">
        <div class="access-banner-title">Cooler is not ready yet</div>
        <div class="access-banner-desc">${escapeHtml(detail)}</div>
      </div>
      <div class="access-banner-actions">
        <button class="btn btn-secondary btn-sm" type="button" data-access-action="refresh">${icon("refresh", 14)}<span>Retry connection</span></button>
      </div>
    </div>`;
}

function setBusy(button, busy, text) {
  if (!button) return;
  if (busy) {
    button.dataset.originalHtml = button.innerHTML;
    button.disabled = true;
    button.innerHTML = `<span class="spinner spinner-sm"></span><span>${escapeHtml(text || "Working…")}</span>`;
  } else {
    button.disabled = false;
    if (button.dataset.originalHtml) {
      button.innerHTML = button.dataset.originalHtml;
      delete button.dataset.originalHtml;
    }
  }
}

export async function openManualSetupModal() {
  const setup = store.state?.setup || {};
  const cmd = setup.sudo_command || "sudo sh scripts/install-udev.sh";
  const body = `
    <p class="modal-text">Run this command in a terminal once. It installs <code>${escapeHtml(setup.udev_rule_path || "/etc/udev/rules.d/70-lumonitor.rules")}</code>, reloads udev and refreshes the permissions on your cooler.</p>
    <div class="cmd-box">
      <code id="manual-setup-command">${escapeHtml(cmd)}</code>
      <button class="btn btn-secondary btn-sm" type="button" id="manual-copy-btn">${icon("copy", 14)}<span>Copy</span></button>
    </div>
    <p class="modal-note">${icon("info", 14)} The rule grants the active desktop user access to the cooler's hidraw and usbfs nodes. LUMonitor then reconnects automatically; otherwise press “Rescan device”.</p>
  `;
  return openModal({
    title: "Manual permission setup",
    subtitle: "Install the udev rule from a terminal",
    iconName: "terminal",
    iconTone: "violet",
    width: 520,
    bodyHtml: body,
    actions: [{ label: "Done", style: "btn-primary", value: true }],
    onMount({ modal }) {
      modal.querySelector("#manual-copy-btn")?.addEventListener("click", async (event) => {
        const ok = await copyText(cmd);
        toast(ok ? "Command copied to clipboard" : "Could not copy automatically — select the command instead.", ok ? "success" : "error", { duration: 2400 });
        const btn = event.currentTarget;
        const label = btn.querySelector("span");
        if (ok && label) {
          label.textContent = "Copied";
          setTimeout(() => (label.textContent = "Copy"), 1500);
        }
      });
    },
  });
}

export async function openGrantModal() {
  const setup = store.state?.setup || {};
  const cmd = setup.sudo_command || "sudo sh scripts/install-udev.sh";
  const body = `
    <p class="modal-text">LUMonitor needs permission to send commands to your cooler. This is a one-time setup that installs a small udev rule:</p>
    <ul class="modal-list">
      <li>${icon("check", 14)} Lets your desktop user write to the cooler's HID interface for LCD settings, images, GIFs and fan curves.</li>
      <li>${icon("check", 14)} Lets the app upload images over the cooler's vendor USB interface.</li>
      <li>${icon("check", 14)} Does not run a background service and does not change your kernel driver.</li>
    </ul>
    ${
      setup.helper_available
        ? `<p class="modal-note">${icon("lock", 14)} Your system's authorization dialog (polkit) will open next. Enter your login password there to continue.</p>`
        : `<p class="modal-note">${icon("info", 14)} Automatic authorization is not available here. Copy and run this command in a terminal instead:</p>
           <div class="cmd-box"><code>${escapeHtml(cmd)}</code></div>`
    }
    <div class="modal-error" id="grant-error" hidden></div>
  `;
  const result = await openModal({
    title: "Grant hardware access",
    subtitle: "One-time permission setup",
    iconName: "shield",
    iconTone: "violet",
    width: 540,
    bodyHtml: body,
    actions: [
      { label: "Not now", style: "btn-secondary", value: false },
      {
        label: setup.helper_available ? "Continue" : "Copy command",
        style: "btn-primary",
        icon: setup.helper_available ? "shield" : "copy",
        async onClick({ close, button, modal }) {
          const errorBox = modal.querySelector("#grant-error");
          if (!setup.helper_available) {
            const ok = await copyText(cmd);
            toast(ok ? "Command copied to clipboard" : "Select and copy the command manually.", ok ? "success" : "error");
            return true;
          }
          errorBox.hidden = true;
          setBusy(button, true, "Waiting for authorization…");
          try {
            const res = await api("/api/setup/udev", { method: "POST", body: {} });
            if (res?.state) applyState(res.state);
            close(true);
            const connected = res?.state?.device?.connected;
            toast(
              connected
                ? "Hardware access granted — your cooler is connected."
                : "Permission rule installed. The cooler is reconnecting…",
              "success",
              { title: "Access granted", duration: 4200 }
            );
            return false;
          } catch (err) {
            let message = err.message || "The permission setup failed.";
            if (err.code === "authorization_denied") {
              message = "Authorization was cancelled. Click Continue to try again, or use “Manual setup” from the banner.";
            } else if (err.code === "pkexec_missing") {
              message = "System authorization (pkexec) is not available. Run the command below in a terminal instead.";
            }
            errorBox.innerHTML = `${icon("alert", 15)}<div><strong>Could not grant access.</strong><br>${escapeHtml(message)}${
              !setup.helper_available ? "" : `<div class="cmd-box cmd-box-sm"><code>${escapeHtml(cmd)}</code></div>`
            }</div>`;
            errorBox.hidden = false;
            setBusy(button, false);
            return true;
          }
        },
      },
    ],
  });
  return result === true;
}

async function handleRefresh(button) {
  setBusy(button, true, "Rescanning…");
  try {
    const state = await api("/api/device/refresh", { method: "POST", body: {} });
    applyState(state);
    const dev = state.device || {};
    if (dev.connected) toast(`${dev.model || "Cooler"} is connected and ready.`, "success");
    else if (dev.access === "permission_denied") toast("Cooler found — hardware access still needs to be granted.", "warning");
    else toast(dev.error || "Cooler not detected. Check the USB and power connections.", "warning");
  } catch (err) {
    toast(err.message || "Could not rescan for the cooler.", "error");
  } finally {
    setBusy(button, false);
  }
}

export function bindAccessBanner(root, { onChanged } = {}) {
  if (!root) return;
  root.addEventListener("click", async (event) => {
    const btn = event.target.closest("[data-access-action]");
    if (!btn || !root.contains(btn)) return;
    const action = btn.dataset.accessAction;
    if (action === "grant") {
      await openGrantModal();
      onChanged?.();
    } else if (action === "manual") {
      await openManualSetupModal();
    } else if (action === "refresh") {
      await handleRefresh(btn);
      onChanged?.();
    }
  });
}
