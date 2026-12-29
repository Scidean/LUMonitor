// Shared formatting and small utilities.

export function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

export function clamp(value, low, high) {
  return Math.max(low, Math.min(high, value));
}

export function deepClone(value) {
  return JSON.parse(JSON.stringify(value));
}

export function unitSymbol(unit) {
  return unit === "f" ? "°F" : "°C";
}

export function toUnit(tempC, unit) {
  if (tempC === null || tempC === undefined || Number.isNaN(Number(tempC))) return null;
  return unit === "f" ? (Number(tempC) * 9) / 5 + 32 : Number(tempC);
}

export function formatTemp(tempC, unit = "c", { decimals = 1, unit: withUnit = true, space = false } = {}) {
  const value = toUnit(tempC, unit);
  if (value === null) return "--" + (withUnit ? unitSymbol(unit) : "°");
  const text = value.toFixed(decimals);
  if (!withUnit) return text + "°";
  return `${text}${space ? " " : ""}${unitSymbol(unit)}`;
}

export function formatClockTime(tsSeconds) {
  if (!tsSeconds) return "--:--";
  return new Date(tsSeconds * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

export function relativeTime(tsSeconds) {
  if (!tsSeconds) return "never";
  const delta = Math.max(0, (Date.now() - tsSeconds * 1000) / 1000);
  if (delta < 2) return "just now";
  if (delta < 60) return `${Math.floor(delta)}s ago`;
  if (delta < 3600) return `${Math.floor(delta / 60)}m ago`;
  return `${Math.floor(delta / 3600)}h ago`;
}

export function formatBytes(bytes) {
  if (bytes === null || bytes === undefined) return "--";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(bytes < 10240 ? 1 : 0)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function temperatureStatus(tempC) {
  if (tempC === null || tempC === undefined) {
    return { key: "offline", label: "Offline", color: "#64748b", blurb: "Waiting for the cooler" };
  }
  if (tempC < 40) return { key: "optimal", label: "Optimal", color: "#34d399", blurb: "Running cool and quiet" };
  if (tempC < 50) return { key: "warm", label: "Warm", color: "#fbbf24", blurb: "Warm under load — still safe" };
  if (tempC < 59) return { key: "hot", label: "Hot", color: "#fb923c", blurb: "Running hot — check airflow" };
  return { key: "critical", label: "Critical", color: "#fb7185", blurb: "Coolant at critical temperature" };
}

export function debounce(fn, ms = 200) {
  let timer = null;
  const wrapped = (...args) => {
    if (timer) clearTimeout(timer);
    timer = setTimeout(() => {
      timer = null;
      fn(...args);
    }, ms);
  };
  wrapped.cancel = () => {
    if (timer) clearTimeout(timer);
    timer = null;
  };
  wrapped.flush = (...args) => {
    if (timer) clearTimeout(timer);
    timer = null;
    fn(...args);
  };
  return wrapped;
}

export function rafThrottle(fn) {
  let pending = false;
  let lastArgs = null;
  return (...args) => {
    lastArgs = args;
    if (pending) return;
    pending = true;
    requestAnimationFrame(() => {
      pending = false;
      fn(...lastArgs);
    });
  };
}

export function fileToDataUrl(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || ""));
    reader.onerror = () => reject(reader.error || new Error("Could not read that file"));
    reader.readAsDataURL(file);
  });
}

export function blobToBase64(blob) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      const result = String(reader.result || "");
      resolve(result.includes(",") ? result.slice(result.indexOf(",") + 1) : result);
    };
    reader.onerror = () => reject(reader.error || new Error("Could not encode image"));
    reader.readAsDataURL(blob);
  });
}

export async function copyText(text) {
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch (_err) {
    // fall through to legacy copy
  }
  try {
    const area = document.createElement("textarea");
    area.value = text;
    area.style.position = "fixed";
    area.style.opacity = "0";
    document.body.appendChild(area);
    area.select();
    const ok = document.execCommand("copy");
    area.remove();
    return ok;
  } catch (_err) {
    return false;
  }
}

export function arraysEqual(a, b) {
  if (!a || !b) return false;
  return JSON.stringify(a) === JSON.stringify(b);
}

export function cssEscape(value) {
  if (window.CSS && CSS.escape) return CSS.escape(value);
  return String(value).replace(/[^a-zA-Z0-9_-]/g, "\\$&");
}

export function uid(prefix = "id") {
  return `${prefix}-${Math.random().toString(36).slice(2, 9)}`;
}
