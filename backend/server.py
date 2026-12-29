#!/usr/bin/env python3
"""LUMonitor local web backend.

Serves the UI and a small JSON/SSE API on 127.0.0.1.  Electron (or a browser)
authenticates with a per-run random token that is exchanged for an HttpOnly,
SameSite=Strict cookie.  Mutating requests must also carry X-Lumonitor-Request.
"""

from __future__ import annotations

import argparse
import io
import json
import mimetypes
import os
import queue
import re
import secrets
import signal
import sys
import threading
import time
import traceback
import urllib.parse
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Optional

BACKEND_DIR = Path(__file__).resolve().parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from lumonitor import device_profiles, renderer  # noqa: E402
from lumonitor.constants import (  # noqa: E402
    ACCENTS,
    APP_NAME,
    DEFAULT_ACCENT,
    LCD_MAX_GIF_BYTES,
    LIVE_TEMPLATES,
    VERSION,
)
from lumonitor.controller import APP_ROOT, ApiError, Controller  # noqa: E402
from lumonitor.hardware import KrakenError  # noqa: E402

FRONTEND_DIR = (APP_ROOT / "frontend").resolve()
MAX_BODY_BYTES = 52 * 1024 * 1024
COOKIE_NAME = "lumonitor_session"

MIME_OVERRIDES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".ico": "image/x-icon",
    ".ttf": "font/ttf",
    ".woff2": "font/woff2",
    ".txt": "text/plain; charset=utf-8",
}


class AppServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address, handler, controller: Controller, token: str):
        super().__init__(address, handler)
        self.controller = controller
        self.token = token
        self.stopping = threading.Event()
        self.library_cache: dict[str, bytes] = {}
        self.static_cache: dict[str, tuple[int, int, str, bytes]] = {}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "LUMonitor/" + VERSION
    sys_version = ""

    # Quiet per-request logging unless LUMONITOR_DEBUG is set.
    def log_message(self, fmt: str, *args) -> None:
        if os.environ.get("LUMONITOR_DEBUG"):
            sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    # -- helpers -----------------------------------------------------------

    @property
    def ctrl(self) -> Controller:
        return self.server.controller  # type: ignore[attr-defined]
    @property
    def token(self) -> str:
        return self.server.token  # type: ignore[attr-defined]

    def _cookies(self) -> dict[str, str]:
        result = {}
        raw = self.headers.get("Cookie", "")
        for part in raw.split(";"):
            if "=" in part:
                key, value = part.split("=", 1)
                result[key.strip()] = value.strip()
        return result

    def _is_authed(self, allow_query: bool = False) -> bool:
        header = self.headers.get("X-Lumonitor-Token")
        if header and secrets.compare_digest(header, self.token):
            return True
        cookie = self._cookies().get(COOKIE_NAME)
        if cookie and secrets.compare_digest(cookie, self.token):
            return True
        if allow_query:
            query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            value = (query.get("token") or [""])[0]
            if value and secrets.compare_digest(value, self.token):
                return True
        return False

    def _common_headers(self) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data: blob:; font-src 'self'; connect-src 'self'; "
            "object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'",
        )

    def _send_bytes(self, status: int, body: bytes, content_type: str,
                    extra_headers: Optional[dict[str, str]] = None, cache: bool = False) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "public, max-age=3600" if cache else "no-store")
        self._common_headers()
        for key, value in (extra_headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def _send_json(self, status: int, payload: Any) -> None:
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        extra = {"X-Lumonitor-Version": VERSION}
        self._send_bytes(status, body, "application/json; charset=utf-8", extra)

    def _ok(self, data: Any) -> None:
        self._send_json(200, {"ok": True, "data": data})

    def _error(self, status: int, code: str, message: str) -> None:
        self._send_json(status, {"ok": False, "error": {"code": code, "message": message}})

    def _read_json(self, *, optional: bool = False) -> dict:
        length_raw = self.headers.get("Content-Length")
        if length_raw is None:
            if optional:
                return {}
            raise ApiError("Missing request body", 400, "missing_body")
        try:
            length = int(length_raw)
        except ValueError:
            raise ApiError("Invalid Content-Length", 400, "bad_length") from None
        if length < 0 or length > MAX_BODY_BYTES:
            raise ApiError("Request body is too large", 413, "too_large")
        if length == 0:
            return {}
        body = self.rfile.read(length)
        if len(body) != length:
            raise ApiError("Incomplete request body", 400, "incomplete_body")
        try:
            data = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise ApiError(f"Invalid JSON body: {exc}", 400, "bad_json") from exc
        if not isinstance(data, dict):
            raise ApiError("JSON body must be an object", 400, "bad_json")
        return data

    def _serve_frontend(self, rel: str) -> None:
        if rel in ("", "/"):
            rel = "index.html"
        rel = urllib.parse.unquote(rel).lstrip("/")
        if not rel or ".." in Path(rel).parts or rel.startswith("."):
            self._error(404, "not_found", "Not found")
            return
        path = (FRONTEND_DIR / rel).resolve()
        try:
            path.relative_to(FRONTEND_DIR)
        except ValueError:
            self._error(404, "not_found", "Not found")
            return
        if not path.is_file():
            self._error(404, "not_found", "Not found")
            return
        ctype = MIME_OVERRIDES.get(path.suffix.lower())
        if not ctype:
            ctype = mimetypes.guess_type(str(path))[0] or "application/octet-stream"
        cache = self.server.static_cache  # type: ignore[attr-defined]
        key = str(path)
        try:
            stat = path.stat()
            cached = cache.get(key)
            if cached and cached[0] == stat.st_mtime_ns and cached[1] == stat.st_size:
                body = cached[3]
            else:
                body = path.read_bytes()
                if len(cache) > 400:
                    cache.clear()
                cache[key] = (stat.st_mtime_ns, stat.st_size, ctype, body)
        except OSError:
            self._error(404, "not_found", "Not found")
            return
        self._send_bytes(200, body, ctype)

    # -- HTTP verbs --------------------------------------------------------

    def do_HEAD(self) -> None:
        self.do_GET()

    def do_GET(self) -> None:
        try:
            self._handle_get()
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as exc:
            self._handle_exception(exc)

    def do_POST(self) -> None:
        try:
            self._handle_post()
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as exc:
            self._handle_exception(exc)

    def do_DELETE(self) -> None:
        try:
            self._handle_delete()
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as exc:
            self._handle_exception(exc)

    def _handle_exception(self, exc: Exception) -> None:
        if isinstance(exc, ApiError):
            self._error(exc.status, exc.code, exc.message)
        elif isinstance(exc, KrakenError):
            self._error(502, "device_error", str(exc))
        elif isinstance(exc, renderer.RendererError):
            self._error(503, "renderer_unavailable", str(exc))
        else:
            traceback.print_exc()
            try:
                self._error(500, "internal_error", "An unexpected error occurred.")
            except Exception:
                pass

    # -- GET ---------------------------------------------------------------

    def _handle_get(self) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        path = parsed.path

        # Token exchange at the root URL sets the session cookie and redirects
        # so the token does not linger in the address bar or history.
        if path in ("/", "/index.html"):
            if self._is_authed(allow_query=True):
                if parsed.query:
                    cookie = (
                        f"{COOKIE_NAME}={self.token}; Path=/; HttpOnly; SameSite=Strict; Max-Age=86400"
                    )
                    self.send_response(302)
                    self.send_header("Location", "/")
                    self.send_header("Set-Cookie", cookie)
                    self.send_header("Content-Length", "0")
                    self._common_headers()
                    self.end_headers()
                    return
                self._serve_frontend("index.html")
                return
            body = (
                "<!doctype html><meta charset='utf-8'><title>LUMonitor</title>"
                "<body style='font-family:sans-serif;background:#0b0e14;color:#e5e7eb;padding:40px'>"
                "<h2>LUMonitor is running locally</h2>"
                "<p>Open the full URL printed by the app (it contains a one-time access token).</p></body>"
            ).encode("utf-8")
            self._send_bytes(403, body, "text/html; charset=utf-8")
            return

        if path == "/api/events":
            if not self._is_authed(allow_query=True):
                self._error(401, "unauthorized", "Not authorized")
                return
            self._serve_sse()
            return

        if path.startswith("/api/"):
            if not self._is_authed():
                self._error(401, "unauthorized", "Not authorized")
                return
            if path == "/api/state":
                self._ok(self.ctrl.state())
                return
            if path == "/api/health":
                self._ok({"version": VERSION, "uptime": time.monotonic(), "demo": self.ctrl.demo})
                return
            if path.startswith("/api/library/") and path.endswith(".png"):
                item_id = path[len("/api/library/"):-4]
                self._serve_library_png(item_id)
                return
            m = re.fullmatch(r"/api/assets/([A-Za-z0-9_-]+)/file", path)
            if m:
                self._serve_asset_file(m.group(1))
                return
            self._error(404, "not_found", "Unknown API endpoint")
            return

        # Static frontend files require auth too (cookie present after token exchange).
        if not self._is_authed():
            self._error(403, "unauthorized", "Open LUMonitor using the URL with its access token.")
            return
        self._serve_frontend(path)

    def _serve_sse(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache, no-transform")
        self.send_header("Connection", "keep-alive")
        self.send_header("X-Accel-Buffering", "no")
        self._common_headers()
        self.end_headers()
        self.close_connection = True
        q = self.ctrl.subscribe()

        def write_event(event: str, data: Any) -> bool:
            payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
            chunk = f"event: {event}\ndata: {payload}\n\n".encode("utf-8")
            try:
                self.wfile.write(chunk)
                self.wfile.flush()
                return True
            except (BrokenPipeError, ConnectionResetError, OSError):
                return False

        try:
            try:
                self.wfile.write(b"retry: 1500\n\n")
                self.wfile.flush()
            except OSError:
                return
            if not write_event("hello", {"ts": time.time()}):
                return
            while not self.server.stopping.is_set():  # type: ignore[attr-defined]
                try:
                    event, data = q.get(timeout=12.0)
                except queue.Empty:
                    try:
                        self.wfile.write(b": keepalive\n\n")
                        self.wfile.flush()
                    except OSError:
                        return
                    continue
                if event == "shutdown":
                    break
                if not write_event(event, data):
                    return
        finally:
            self.ctrl.unsubscribe(q)

    def _serve_library_png(self, item_id: str) -> None:
        if item_id not in {item["id"] for item in renderer.LIBRARY}:
            self._error(404, "not_found", "Unknown backdrop")
            return
        cache: dict[str, bytes] = self.server.library_cache  # type: ignore[attr-defined]
        data = cache.get(item_id)
        if data is None:
            img = renderer.render_backdrop(item_id)
            buf = io.BytesIO()
            img.save(buf, format="PNG", optimize=True)
            data = buf.getvalue()
            cache[item_id] = data
        self._send_bytes(200, data, "image/png", cache=True)

    def _serve_asset_file(self, asset_id: str) -> None:
        with self.ctrl.lock:
            asset = next((a for a in self.ctrl.config["assets"] if a["id"] == asset_id), None)
            asset_copy = dict(asset) if asset else None
        if asset_copy is None:
            self._error(404, "not_found", "Saved screen not found")
            return
        path = (self.ctrl.assets_dir / asset_copy["filename"]).resolve()
        try:
            path.relative_to(self.ctrl.assets_dir.resolve())
            data = path.read_bytes()
        except (ValueError, OSError):
            self._error(404, "not_found", "Saved screen file not found")
            return
        ctype = "image/gif" if asset_copy.get("kind") == "gif" else "image/png"
        self._send_bytes(200, data, ctype, cache=True)

    # -- POST --------------------------------------------------------------

    def _handle_post(self) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        path = parsed.path
        if not self._is_authed():
            # The request body has not been consumed; do not reuse this socket.
            self.close_connection = True
            self._error(401, "unauthorized", "Not authorized")
            return
        # CSRF guard: browsers cannot send custom headers cross-origin without a CORS preflight.
        if self.headers.get("X-Lumonitor-Request") != "1":
            self.close_connection = True
            self._error(403, "csrf", "Missing X-Lumonitor-Request header")
            return
        if self.headers.get("Origin") and self.headers.get("Origin") not in (
            f"http://127.0.0.1:{self.server.server_port}",
            f"http://localhost:{self.server.server_port}",
        ):
            self.close_connection = True
            self._error(403, "bad_origin", "Cross-origin requests are not allowed")
            return

        if path == "/api/lcd/preview":
            body = self._read_json()
            self._lcd_preview(body)
            return
        if path == "/api/widgets":
            body = self._read_json()
            self._ok(self.ctrl.save_widget(body))
            return
        if path == "/api/widgets/background":
            body = self._read_json()
            self._ok(self.ctrl.save_widget_background(body))
            return
        if path == "/api/widgets/from-template":
            body = self._read_json()
            self._ok(self.ctrl.widget_template_layout(body))
            return
        if path == "/api/lcd/screen":
            body = self._read_json()
            self._ok(self.ctrl.set_lcd_screen(body))
            return
        if path == "/api/lcd/brightness":
            body = self._read_json()
            self._ok(self.ctrl.set_lcd_brightness(body.get("value")))
            return
        if path == "/api/lcd/orientation":
            body = self._read_json()
            self._ok(self.ctrl.set_lcd_orientation(body.get("value")))
            return
        m = re.fullmatch(r"/api/cooling/(pump|fan)/reset", path)
        if m:
            self._read_json(optional=True)
            self._ok(self.ctrl.reset_cooling(m.group(1)))
            return
        m = re.fullmatch(r"/api/cooling/(pump|fan)", path)
        if m:
            body = self._read_json()
            self._ok(self.ctrl.set_cooling(m.group(1), body))
            return
        if path == "/api/settings":
            body = self._read_json()
            self._ok(self.ctrl.update_settings(body))
            return
        if path == "/api/settings/reset":
            self._read_json(optional=True)
            self._ok(self.ctrl.reset_preferences())
            return
        if path == "/api/setup/udev":
            self._read_json(optional=True)
            self._ok(self.ctrl.install_udev_access())
            return
        if path == "/api/device/refresh":
            self._read_json(optional=True)
            self._ok(self.ctrl.refresh_device())
            return
        if path == "/api/app/restore-liquid":
            self._read_json(optional=True)
            self._ok(self.ctrl.set_lcd_screen({"type": "liquid"}))
            return
        self.close_connection = True
        self._error(404, "not_found", "Unknown API endpoint")

    def _lcd_preview(self, body: dict) -> None:
        template = body.get("template", "thermal")
        accent = body.get("accent", DEFAULT_ACCENT)
        if template not in {t["id"] for t in LIVE_TEMPLATES} | {"custom"}:
            raise ApiError("Unknown live template")
        if accent not in {a["hex"] for a in ACCENTS}:
            raise ApiError("Unknown accent color")
        custom = None
        if template == "custom":
            raw_custom = body.get("custom") if isinstance(body.get("custom"), dict) else body.get("layout")
            if not isinstance(raw_custom, dict):
                raise ApiError("Custom widget layout is missing")
            custom = raw_custom
        with self.ctrl.lock:
            unit = self.ctrl.config["general"].get("unit", "c")
            readings = dict(self.ctrl.readings) if self.ctrl.readings else None
        if body.get("unit") in ("c", "f"):
            unit = body["unit"]
        img = renderer.render_live(
            template=template,
            readings=readings,
            unit=unit,
            accent=accent,
            custom=custom,
            resolution=self.ctrl.preview_resolution(),
            background_dir=self.ctrl.widget_bg_dir,
            device_label=self.ctrl.device_label(),
        )
        buf = io.BytesIO()
        img.save(buf, format="PNG", optimize=True)
        self._send_bytes(200, buf.getvalue(), "image/png")

    # -- DELETE ------------------------------------------------------------

    def _handle_delete(self) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        path = parsed.path
        if not self._is_authed():
            self._error(401, "unauthorized", "Not authorized")
            return
        if self.headers.get("X-Lumonitor-Request") != "1":
            self._error(403, "csrf", "Missing X-Lumonitor-Request header")
            return
        m = re.fullmatch(r"/api/assets/([A-Za-z0-9_-]+)", path)
        if m:
            self._ok(self.ctrl.delete_asset(m.group(1)))
            return
        m = re.fullmatch(r"/api/widgets/([A-Za-z0-9_-]+)", path)
        if m:
            self._ok(self.ctrl.delete_widget(m.group(1)))
            return
        self._error(404, "not_found", "Unknown API endpoint")


def parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="LUMonitor backend")
    parser.add_argument("--host", default="127.0.0.1", help="Bind address (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=0, help="Port (0 picks a free port)")
    parser.add_argument("--demo", action="store_true", help="Run with a simulated cooler")
    parser.add_argument(
        "--demo-model",
        choices=[
            "z3", "kraken_2023", "elite_2023", "elite_2024", "plus_2025",
            "ryujin3_360", "ryujin3_white", "ryujin3_eva", "ryujin3_extreme",
        ],
        default="z3",
        help="Simulated cooler model for --demo (default: z3)",
    )
    parser.add_argument("--open", action="store_true", help="Open the UI in the default browser")
    parser.add_argument("--config-dir", default=None)
    parser.add_argument("--data-dir", default=None)
    parser.add_argument("--poll-interval", type=float, default=1.0)
    parser.add_argument("--version", action="version", version=f"{APP_NAME} {VERSION}")
    return parser.parse_args(argv)


def main(argv: Optional[list[str]] = None) -> int:
    args = parse_args(argv)
    if args.host not in ("127.0.0.1", "localhost", "::1"):
        print("Refusing to bind to a non-loopback address.", file=sys.stderr)
        return 2
    token = secrets.token_urlsafe(24)
    demo_profile = device_profiles.profile_by_key(args.demo_model) or device_profiles.profile_for_demo("z3")
    controller = Controller(
        demo=args.demo,
        config_dir=Path(args.config_dir) if args.config_dir else None,
        data_dir=Path(args.data_dir) if args.data_dir else None,
        poll_interval=args.poll_interval,
        demo_profile=demo_profile,
    )
    try:
        server = AppServer((args.host, args.port), Handler, controller, token)
    except OSError as exc:
        print(f"Could not bind {args.host}:{args.port}: {exc}", file=sys.stderr)
        return 1
    port = server.server_address[1]
    url = f"http://127.0.0.1:{port}/?token={token}"
    controller.start()

    stop_once = threading.Event()

    def request_stop(*_args) -> None:
        if stop_once.is_set():
            return
        stop_once.set()
        server.stopping.set()
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)

    ready = {
        "port": port,
        "url": url,
        "token": token,
        "demo": bool(args.demo),
        "version": VERSION,
        "pid": os.getpid(),
    }
    print("LUMONITOR_READY " + json.dumps(ready, separators=(",", ":")), flush=True)
    if args.open:
        def _open() -> None:
            time.sleep(0.3)
            try:
                webbrowser.open(url)
            except Exception:
                pass
        threading.Thread(target=_open, daemon=True).start()

    try:
        server.serve_forever(poll_interval=0.25)
    finally:
        server.stopping.set()
        # Wake SSE threads so the process can exit promptly.
        try:
            controller._broadcast("shutdown", {})
        except Exception:
            pass
        controller.shutdown()
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
