// Toasts and modal dialogs.

import { icon } from "./icons.js";
import { escapeHtml } from "./utils.js";

const TOAST_ICONS = { success: "check", error: "alert", info: "info", warning: "alert" };

export function toast(message, type = "info", { title = "", duration = 3400 } = {}) {
  const root = document.getElementById("toasts");
  if (!root) return;
  while (root.children.length >= 4) root.firstElementChild?.remove();
  const node = document.createElement("div");
  node.className = `toast toast-${type}`;
  node.setAttribute("role", type === "error" ? "alert" : "status");
  const iconName = TOAST_ICONS[type] || "info";
  node.innerHTML = `
    <span class="toast-icon">${icon(iconName, 16)}</span>
    <div class="toast-body">
      ${title ? `<div class="toast-title">${escapeHtml(title)}</div>` : ""}
      <div class="toast-message">${escapeHtml(message)}</div>
    </div>
    <button class="toast-close" aria-label="Dismiss notification" type="button">${icon("close", 14)}</button>
  `;
  let timer = null;
  const dismiss = () => {
    if (timer) clearTimeout(timer);
    node.classList.add("is-leaving");
    setTimeout(() => node.remove(), 220);
  };
  node.querySelector(".toast-close")?.addEventListener("click", dismiss);
  root.appendChild(node);
  // allow entrance transition
  requestAnimationFrame(() => requestAnimationFrame(() => node.classList.add("is-visible")));
  if (duration > 0) timer = setTimeout(dismiss, duration);
}

export function openModal({
  title = "",
  subtitle = "",
  bodyHtml = "",
  iconName = "",
  iconTone = "violet",
  actions = [],
  width = 460,
  dismissible = true,
  onMount = null,
  className = "",
} = {}) {
  const root = document.getElementById("modal-root");
  if (!root) return Promise.resolve(null);
  // If a modal is already open, resolve it as dismissed.
  if (root.firstElementChild) {
    root.dispatchEvent(new CustomEvent("lumonitor-modal-dismiss"));
  }
  return new Promise((resolve) => {
    let settled = false;
    const backdrop = document.createElement("div");
    backdrop.className = "modal-backdrop";
    backdrop.innerHTML = `
      <div class="modal ${className}" role="dialog" aria-modal="true" aria-label="${escapeHtml(title || "Dialog")}" style="max-width:${Number(width) || 460}px">
        <div class="modal-head">
          ${iconName ? `<div class="modal-icon tone-${escapeHtml(iconTone)}">${icon(iconName, 20)}</div>` : ""}
          <div class="modal-titles">
            <div class="modal-title">${escapeHtml(title)}</div>
            ${subtitle ? `<div class="modal-subtitle">${escapeHtml(subtitle)}</div>` : ""}
          </div>
          ${dismissible ? `<button class="icon-btn modal-x" type="button" aria-label="Close">${icon("close", 16)}</button>` : ""}
        </div>
        <div class="modal-body">${bodyHtml}</div>
        <div class="modal-actions"></div>
      </div>
    `;
    const modal = backdrop.querySelector(".modal");
    const actionsRoot = backdrop.querySelector(".modal-actions");

    const finish = (value) => {
      if (settled) return;
      settled = true;
      document.removeEventListener("keydown", onKey, true);
      backdrop.classList.remove("is-visible");
      setTimeout(() => {
        backdrop.remove();
        if (!root.firstElementChild) document.body.classList.remove("modal-open");
      }, 180);
      resolve(value);
    };
    const dismiss = () => {
      if (dismissible) finish(null);
    };
    const onKey = (event) => {
      if (event.key === "Escape" && dismissible) {
        event.preventDefault();
        dismiss();
      }
    };
    backdrop.addEventListener("mousedown", (event) => {
      if (event.target === backdrop) dismiss();
    });
    backdrop.querySelector(".modal-x")?.addEventListener("click", dismiss);
    backdrop.addEventListener("lumonitor-modal-dismiss", () => finish(null));
    document.addEventListener("keydown", onKey, true);

    const close = (value) => finish(value);
    if (!actions.length) {
      actions = [{ label: "Close", style: "btn-secondary", value: null }];
    }
    for (const action of actions) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `btn ${action.style || "btn-secondary"}`;
      if (action.id) btn.dataset.actionId = action.id;
      btn.innerHTML = `${action.icon ? icon(action.icon, 15) : ""}<span>${escapeHtml(action.label)}</span>`;
      btn.addEventListener("click", async () => {
        if (action.onClick) {
          const keepOpen = await action.onClick({ close, button: btn, modal });
          if (keepOpen === true) return;
          if (action.value !== undefined) finish(action.value);
          else finish(true);
        } else {
          finish(action.value !== undefined ? action.value : action.label);
        }
      });
      actionsRoot.appendChild(btn);
    }
    root.appendChild(backdrop);
    document.body.classList.add("modal-open");
    requestAnimationFrame(() => requestAnimationFrame(() => backdrop.classList.add("is-visible")));
    if (typeof onMount === "function") {
      try {
        onMount({ modal, close, dismiss });
      } catch (err) {
        console.error(err);
      }
    }
    const focusTarget = modal.querySelector("[data-autofocus]") || actionsRoot.querySelector("button");
    setTimeout(() => focusTarget?.focus(), 60);
  });
}

export function confirmModal({
  title,
  message,
  confirmLabel = "Confirm",
  cancelLabel = "Cancel",
  danger = false,
  iconName = "alert",
  iconTone = null,
} = {}) {
  return openModal({
    title,
    iconName,
    iconTone: iconTone || (danger ? "red" : "violet"),
    width: 440,
    bodyHtml: `<p class="modal-text">${escapeHtml(message)}</p>`,
    actions: [
      { label: cancelLabel, style: "btn-secondary", value: false },
      { label: confirmLabel, style: danger ? "btn-danger" : "btn-primary", value: true, icon: danger ? "trash" : "check" },
    ],
  }).then((value) => value === true);
}

export function closeAllModals() {
  const root = document.getElementById("modal-root");
  if (root) root.innerHTML = "";
  document.body.classList.remove("modal-open");
}
