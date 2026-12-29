// Thin fetch wrapper for the local LUMonitor API.

export class ApiError extends Error {
  constructor(message, { code = "error", status = 0 } = {}) {
    super(message);
    this.name = "ApiError";
    this.code = code;
    this.status = status;
  }
}

async function parseError(response) {
  let code = "http_error";
  let message = `Request failed (${response.status})`;
  try {
    const payload = await response.json();
    if (payload && payload.error) {
      code = payload.error.code || code;
      message = payload.error.message || message;
    }
  } catch (_err) {
    // non-JSON error body
  }
  return new ApiError(message, { code, status: response.status });
}

export async function api(path, { method = "GET", body, signal } = {}) {
  const headers = { Accept: "application/json", "X-Lumonitor-Request": "1" };
  let payload;
  if (body !== undefined) {
    headers["Content-Type"] = "application/json";
    payload = JSON.stringify(body);
  }
  let response;
  try {
    response = await fetch(path, {
      method,
      headers,
      body: payload,
      credentials: "same-origin",
      signal,
    });
  } catch (err) {
    if (err && err.name === "AbortError") throw err;
    throw new ApiError("Cannot reach the LUMonitor background service.", { code: "network" });
  }
  if (!response.ok) throw await parseError(response);
  let json;
  try {
    json = await response.json();
  } catch (_err) {
    throw new ApiError("The background service returned an invalid response.", { code: "bad_response" });
  }
  if (!json || json.ok !== true) {
    const error = json && json.error ? json.error : {};
    throw new ApiError(error.message || "Request failed", { code: error.code || "error", status: response.status });
  }
  return json.data;
}

export async function apiBlob(path, { method = "POST", body, signal } = {}) {
  const headers = { Accept: "image/png, application/octet-stream", "X-Lumonitor-Request": "1" };
  let payload;
  if (body !== undefined) {
    headers["Content-Type"] = "application/json";
    payload = JSON.stringify(body);
  }
  let response;
  try {
    response = await fetch(path, {
      method,
      headers,
      body: payload,
      credentials: "same-origin",
      signal,
    });
  } catch (err) {
    if (err && err.name === "AbortError") throw err;
    throw new ApiError("Cannot reach the LUMonitor background service.", { code: "network" });
  }
  if (!response.ok) throw await parseError(response);
  return response.blob();
}

export function getState() {
  return api("/api/state");
}
