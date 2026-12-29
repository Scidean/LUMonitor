"""Application controller: device lifecycle, polling, persistence and API logic."""

from __future__ import annotations

import base64
import binascii
import copy
import io
import json
import os
import queue
import re
import shutil
import subprocess
import threading
import time
import uuid
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from . import curves, custom_widgets, device_profiles, discovery, fonts as font_registry, renderer
from .constants import (
    ACCENTS,
    APP_NAME,
    CHANNELS,
    CRITICAL_TEMP_C,
    CURVE_MIN_TEMP_C,
    CUSTOM_SENSORS,
    DEFAULT_ACCENT,
    DEFAULT_REFRESH_INTERVAL,
    FAN_MIN_DUTY,
    LCD_MAX_GIF_BYTES,
    LCD_RESOLUTION,
    LIBRARY,
    LIVE_TEMPLATES,
    MAX_CURVE_POINTS,
    MAX_USER_TEMP_C,
    MAX_WIDGETS,
    MAX_WIDGET_ELEMENTS,
    PRESETS,
    PUMP_MIN_DUTY,
    REFRESH_INTERVALS,
    VERSION,
    WIDGET_BACKGROUNDS,
)
from .hardware import (
    DeviceNotFound,
    DevicePathInfo,
    KrakenError,
    PermissionProblem,
    ProtocolError,
    UnsupportedFeatureError,
)
from .mock import DemoSensors, MockKrakenZ
from .sensors import SystemSensors, read_kraken_hwmon

APP_ROOT = Path(__file__).resolve().parents[2]
RULE_PATH = Path("/etc/udev/rules.d/70-lumonitor.rules")
LEGACY_RULE_PATH = Path("/etc/udev/rules.d/70-kraken-control.rules")
AUTOSTART_NAME = "lumonitor.desktop"
LEGACY_AUTOSTART_NAME = "kraken-control.desktop"
LEGACY_APP_ID = "kraken-control"
MIGRATION_MARKER = ".migrated-from-kraken-control"
HISTORY_MAX = 1200
LOG_MAX = 200
STATE_VERSION = 1


class ApiError(Exception):
    """An error with an HTTP status/code suitable for returning to the UI."""

    def __init__(self, message: str, status: int = 400, code: str = "bad_request"):
        super().__init__(message)
        self.message = message
        self.status = status
        self.code = code


def _xdg_dir(env_name: str, fallback: str) -> Path:
    value = os.environ.get(env_name)
    if value:
        return Path(value)
    return Path.home() / fallback


def default_config() -> dict:
    return {
        "version": STATE_VERSION,
        "general": {
            "unit": "c",
            "autostart": False,
            "closeToTray": True,
            "restoreOnExit": True,
        },
        "lcd": {
            "configured": False,
            "mode": "liquid",
            "brightness": None,
            "orientation": None,
            "live": {
                "template": "thermal",
                "accent": DEFAULT_ACCENT,
                "refreshInterval": DEFAULT_REFRESH_INTERVAL,
                "custom": None,
                "widgetId": None,
                "widgetName": None,
            },
            "assetId": None,
            "builtinId": None,
        },
        "cooling": {
            "pump": {
                "configured": False,
                "mode": "curve",
                "preset": "balanced",
                "curve": curves.preset_points("pump", "balanced"),
                "fixed": 60,
            },
            "fan": {
                "configured": False,
                "mode": "curve",
                "preset": "balanced",
                "curve": curves.preset_points("fan", "balanced"),
                "fixed": 50,
            },
        },
        "assets": [],
        "widgets": [],
    }


def _merge_defaults(base: dict, loaded: dict) -> dict:
    """Recursively overlay loaded config on defaults, keeping known keys only."""
    out = copy.deepcopy(base)
    if not isinstance(loaded, dict):
        return out
    for key, value in loaded.items():
        if key not in out:
            continue
        if isinstance(out[key], dict) and isinstance(value, dict):
            out[key] = _merge_defaults(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


class Controller:
    def __init__(
        self,
        *,
        demo: bool = False,
        config_dir: Optional[Path] = None,
        data_dir: Optional[Path] = None,
        poll_interval: float = 1.0,
        demo_profile: Any = None,
    ) -> None:
        suffix = "-demo" if demo else ""
        self.demo = demo
        self.demo_profile = device_profiles.profile_for_demo(demo_profile)
        self.config_dir = Path(config_dir) if config_dir else _xdg_dir("XDG_CONFIG_HOME", ".config") / f"lumonitor{suffix}"
        self.data_dir = Path(data_dir) if data_dir else _xdg_dir("XDG_DATA_HOME", ".local/share") / f"lumonitor{suffix}"
        self._migration_note: Optional[str] = None
        if config_dir is None and data_dir is None:
            self._migrate_legacy_data()
        self.assets_dir = self.data_dir / "assets"
        self.widget_bg_dir = self.data_dir / "widget_backgrounds"
        self.cache_dir = self.data_dir / "cache"
        for directory in (self.config_dir, self.data_dir, self.assets_dir, self.widget_bg_dir, self.cache_dir):
            directory.mkdir(parents=True, exist_ok=True)
        self.config_path = self.config_dir / "config.json"
        self.poll_interval = max(0.5, min(5.0, float(poll_interval)))

        self.lock = threading.RLock()
        self.device_lock = threading.RLock()
        self.sub_lock = threading.Lock()
        self.subscribers: list[queue.Queue] = []

        self.config = self._load_config()
        self.logs: deque[dict] = deque(maxlen=LOG_MAX)
        self.history: deque[list] = deque(maxlen=HISTORY_MAX)
        self.readings: Optional[dict] = None

        # Device state
        self.paths: Optional[DevicePathInfo] = None
        self._device: Any = None
        self._device_ready = False
        self._active_profile: dict = copy.deepcopy(self.demo_profile if demo else device_profiles.profile_for_demo("z3"))
        self._lcd_resolution: tuple[int, int] = tuple(self._active_profile["resolution"])
        self._firmware: Optional[str] = None
        self._device_error: Optional[str] = None
        self._last_discovery = 0.0
        self._discovery_busy = False
        self._next_connect_attempt = 0.0
        self._last_connect_error: Optional[str] = None
        self._demo_sensors = DemoSensors() if demo else None

        # LCD runtime state
        self._active_asset_id: Optional[str] = None
        self._active_builtin_id: Optional[str] = None
        self._last_upload_mono = 0.0
        self._last_upload_wall: Optional[float] = None
        self._live_next_mono = 0.0
        self._live_error_logged = 0.0
        self._lcd_error: Optional[str] = None
        self._upload_count = 0
        self._uploading = False
        self._gif_cache: dict[tuple[str, int], bytes] = {}
        self._shutdown = threading.Event()
        self._threads: list[threading.Thread] = []
        self._cleanup_done = False

        self.system = SystemSensors()
        self._last_system: dict = {}

        self._log("info", f"{APP_NAME} {VERSION} starting" + (" in demo mode" if demo else ""))
        if demo:
            self._init_demo()

    def _migrate_legacy_data(self) -> None:
        """One-time copy of settings/assets from the pre-LUMonitor app id.

        The legacy install stored app code and user data together under
        ``<data>/kraken-control`` and settings in ``<config>/kraken-control``.
        Only user data (config, saved screens, widget backgrounds, cache) is
        copied; the current app keeps its code and data directories separate.
        """
        suffix = "-demo" if self.demo else ""
        old_config = _xdg_dir("XDG_CONFIG_HOME", ".config") / f"{LEGACY_APP_ID}{suffix}"
        old_data = _xdg_dir("XDG_DATA_HOME", ".local/share") / f"{LEGACY_APP_ID}{suffix}"
        marker = self.data_dir / MIGRATION_MARKER
        if marker.exists() or old_data.resolve() == self.data_dir.resolve():
            return
        old_cfg = old_config / "config.json"
        new_cfg = self.config_dir / "config.json"
        if not old_cfg.is_file() and not old_data.is_dir():
            return
        copied = False
        try:
            self.data_dir.mkdir(parents=True, exist_ok=True)
            if old_cfg.is_file() and not new_cfg.exists():
                self.config_dir.mkdir(parents=True, exist_ok=True)
                shutil.copy2(old_cfg, new_cfg)
                copied = True
            if old_data.is_dir():
                for sub in ("assets", "widget_backgrounds", "cache"):
                    src = old_data / sub
                    if src.is_dir():
                        shutil.copytree(src, self.data_dir / sub, dirs_exist_ok=True)
                        copied = True
            marker.write_text(f"{old_config}\n{old_data}\n", encoding="utf-8")
            if copied:
                self._migration_note = f"Migrated legacy settings/data from {old_config.parent} / {old_data}"
        except OSError as exc:
            self._migration_note = f"Legacy data migration skipped: {exc}"

    # ------------------------------------------------------------------
    # Config persistence
    # ------------------------------------------------------------------

    def _load_config(self) -> dict:
        defaults = default_config()
        try:
            with open(self.config_path, "r", encoding="utf-8") as fh:
                loaded = json.load(fh)
            cfg = _merge_defaults(defaults, loaded)
        except FileNotFoundError:
            cfg = defaults
        except (OSError, ValueError) as exc:
            backup = self.config_path.with_suffix(f".broken-{int(time.time())}.json")
            try:
                shutil.copy2(self.config_path, backup)
            except OSError:
                pass
            cfg = defaults
            self._pending_load_error = f"Config was unreadable ({exc}); starting with defaults."
        else:
            self._pending_load_error = None
        # Sanitize critical fields
        cfg["general"]["unit"] = cfg["general"].get("unit") if cfg["general"].get("unit") in ("c", "f") else "c"
        for key in ("autostart", "closeToTray", "restoreOnExit"):
            cfg["general"][key] = bool(cfg["general"].get(key))
        live = cfg["lcd"]["live"]
        builtin_templates = {t["id"] for t in LIVE_TEMPLATES}
        if live.get("template") not in builtin_templates | {"custom"}:
            live["template"] = "thermal"
        if live.get("accent") not in {a["hex"] for a in ACCENTS}:
            live["accent"] = DEFAULT_ACCENT
        if live.get("refreshInterval") not in REFRESH_INTERVALS:
            live["refreshInterval"] = DEFAULT_REFRESH_INTERVAL
        if live.get("template") == "custom":
            normalized = custom_widgets.normalize_layout(live.get("custom"))
            if normalized.get("backgroundImage"):
                fn = normalized["backgroundImage"].get("filename")
                if not fn or not (self.widget_bg_dir / fn).is_file():
                    normalized["backgroundImage"] = None
            if not normalized["elements"]:
                live["template"] = "thermal"
                live["custom"] = None
                live["widgetId"] = None
                live["widgetName"] = None
            else:
                live["custom"] = normalized
                live["widgetId"] = str(live.get("widgetId") or "")[:40] or None
                live["widgetName"] = custom_widgets.clean_text(live.get("widgetName"), "Custom widget", 40)
        else:
            live["custom"] = None
            live["widgetId"] = None
            live["widgetName"] = None
        if cfg["lcd"].get("mode") not in ("liquid", "live", "image", "gif", "builtin"):
            cfg["lcd"]["mode"] = "liquid"
        for channel in ("pump", "fan"):
            self._sanitize_cooling_config(cfg["cooling"][channel], channel)
        if not isinstance(cfg.get("assets"), list):
            cfg["assets"] = []
        # Custom widgets
        clean_widgets: list[dict] = []
        seen_widgets: set[str] = set()
        raw_widgets = cfg.get("widgets") if isinstance(cfg.get("widgets"), list) else []
        for raw in raw_widgets:
            if not isinstance(raw, dict):
                continue
            wid = re.sub(r"[^A-Za-z0-9_-]", "", str(raw.get("id") or ""))[:24]
            if not wid or wid in seen_widgets:
                continue
            layout = custom_widgets.normalize_layout(raw.get("layout"))
            if layout.get("backgroundImage"):
                fn = layout["backgroundImage"].get("filename")
                if not fn or not (self.widget_bg_dir / fn).is_file():
                    layout["backgroundImage"] = None
            if not layout["elements"]:
                continue
            seen_widgets.add(wid)
            clean_widgets.append(
                {
                    "id": wid,
                    "name": custom_widgets.clean_text(raw.get("name"), "Custom widget", 40),
                    "layout": layout,
                    "updatedAt": float(raw.get("updatedAt") or time.time()),
                }
            )
            if len(clean_widgets) >= MAX_WIDGETS:
                break
        cfg["widgets"] = clean_widgets
        return cfg

    @staticmethod
    def _sanitize_cooling_config(entry: dict, channel: str) -> None:
        if not isinstance(entry, dict):
            return
        ch = CHANNELS[channel]
        if entry.get("mode") not in ("curve", "fixed"):
            entry["mode"] = "curve"
        try:
            entry["curve"] = curves.clean_points(entry.get("curve", []), channel)
        except ValueError:
            entry["curve"] = curves.preset_points(channel, "balanced")
        try:
            fixed = int(entry.get("fixed", 60 if channel == "pump" else 50))
        except (TypeError, ValueError):
            fixed = 60 if channel == "pump" else 50
        entry["fixed"] = max(ch["min_duty"], min(100, fixed))
        if entry.get("preset") not in list(PRESETS[channel].keys()) + ["custom"]:
            entry["preset"] = curves.detect_preset(entry["curve"], channel)

    def _save_config_locked(self) -> None:
        tmp = self.config_path.with_suffix(".json.tmp")
        payload = json.dumps(self.config, indent=2, sort_keys=False)
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, self.config_path)

    # ------------------------------------------------------------------
    # Logging & events
    # ------------------------------------------------------------------

    def _log(self, level: str, message: str) -> None:
        entry = {"ts": time.time(), "level": level, "message": message}
        with self.lock:
            self.logs.append(entry)
        stamp = datetime.now().strftime("%H:%M:%S")
        print(f"[{stamp}] {level.upper():5s} {message}", flush=True)

    def _emit_state(self) -> None:
        try:
            self._broadcast("state", {"ts": time.time()})
        except Exception:
            pass

    def subscribe(self) -> queue.Queue:
        q: queue.Queue = queue.Queue(maxsize=24)
        with self.sub_lock:
            self.subscribers.append(q)
        return q

    def unsubscribe(self, q: queue.Queue) -> None:
        with self.sub_lock:
            try:
                self.subscribers.remove(q)
            except ValueError:
                pass

    def _broadcast(self, event: str, data: dict) -> None:
        with self.sub_lock:
            subs = list(self.subscribers)
        for q in subs:
            try:
                q.put_nowait((event, data))
            except queue.Full:
                try:
                    q.get_nowait()
                except queue.Empty:
                    pass
                try:
                    q.put_nowait((event, data))
                except queue.Full:
                    pass

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def start(self) -> None:
        self._log("info", f"Config: {self.config_path}")
        if getattr(self, "_pending_load_error", None):
            self._log("warning", self._pending_load_error)
        if self._migration_note:
            self._log("info", self._migration_note)
        if self.config["general"].get("autostart"):
            try:
                self._write_autostart(True)
            except Exception:
                pass
        poller = threading.Thread(target=self._poll_loop, name="lumonitor-poll", daemon=True)
        live = threading.Thread(target=self._live_loop, name="lumonitor-live", daemon=True)
        self._threads = [poller, live]
        for t in self._threads:
            t.start()

    def shutdown(self) -> None:
        if self._shutdown.is_set():
            return
        self._shutdown.set()
        with self.lock:
            restore = bool(self.config["general"].get("restoreOnExit", True))
        with self.device_lock:
            if self._device is not None:
                if restore and not self.demo:
                    try:
                        self._device.show_liquid_screen()
                        self._log("info", "Restored the cooler's liquid temperature screen before exiting")
                    except Exception:
                        pass
                try:
                    self._device.close()
                except Exception:
                    pass
                self._device = None
                self._device_ready = False
        for t in self._threads:
            t.join(timeout=2.0)

    # ------------------------------------------------------------------
    # Demo mode
    # ------------------------------------------------------------------

    def _init_demo(self) -> None:
        mock = MockKrakenZ(self.demo_profile)
        mock.open()
        self._device = mock
        self._device_ready = True
        self._active_profile = mock.profile
        self._lcd_resolution = tuple(mock.profile["resolution"])
        self._firmware = mock.firmware
        # Prefill ~15 minutes of history so the chart looks alive immediately.
        now_wall = time.time()
        start_wall = now_wall - 900
        prefill: list[list] = []
        for i in range(900):
            sys_read = self._demo_sensors.read()
            mock.simulate_tick(sys_read["cpu_temp_c"], sys_read["gpu_temp_c"], sys_read["cpu_load"])
            st = mock.get_status_direct()
            ts = start_wall + i
            prefill.append([ts, st["liquid_temp_c"], sys_read["cpu_temp_c"], sys_read["gpu_temp_c"]])
            if i == 898:
                self.readings = self._compose_readings(st, sys_read, ts)
        for point in prefill[-HISTORY_MAX:]:
            self.history.append(point)
        # Apply persisted demo config (or first-run defaults)
        with self.device_lock:
            try:
                self._on_device_ready(initial=True)
            except Exception as exc:
                self._log("warning", f"Could not apply demo configuration: {exc}")

    # ------------------------------------------------------------------
    # Device discovery / connection
    # ------------------------------------------------------------------

    def _current_profile_locked(self) -> dict:
        if self.paths is not None:
            profile = device_profiles.profile_for_usb(self.paths.vendor_id, self.paths.product_id)
            if profile:
                return profile
        if self._device is not None and getattr(self._device, "profile", None):
            return dict(self._device.profile)
        return dict(self._active_profile)

    def _current_resolution_locked(self) -> tuple[int, int]:
        profile = self._current_profile_locked()
        if self._device_ready and self._lcd_resolution:
            return tuple(self._lcd_resolution)
        return tuple(profile["resolution"])

    def preview_resolution(self) -> tuple[int, int]:
        with self.lock:
            return self._current_resolution_locked()

    def current_profile(self) -> dict:
        with self.lock:
            return self._current_profile_locked()

    def device_label(self) -> str:
        return f"MY {self.current_profile()['short_model'].upper()}"

    def _build_device_dict_locked(self) -> dict:
        profile = self._current_profile_locked()
        resolution = self._current_resolution_locked()
        logical = custom_widgets.logical_canvas(resolution)
        vendor = profile.get("vendor", "NZXT")
        vendor_id = int(profile.get("vendor_id", 0x1E71))
        capabilities = {
            "lcd": bool(profile.get("supports_lcd", True)),
            "gif": bool(profile.get("supports_gif")),
            "image": True,
            "live": True,
            "customWidgets": True,
            "storedCurves": bool(profile.get("stored_curves", True)),
            "hostCurves": bool(profile.get("host_curves", False)),
            "cooling": True,
        }
        base = {
            "found": False,
            "connected": False,
            "access": "not_found",
            "vendor": vendor,
            "model": profile["model"],
            "shortModel": profile["short_model"],
            "family": profile["family"],
            "profileKey": profile["key"],
            "shape": profile["shape"],
            "resolution": list(resolution),
            "logicalSize": list(logical),
            "screenMm": profile["screen_mm"],
            "screenIn": profile["screen_in"],
            "screenLabel": profile["screen_label"],
            "screenShapeName": profile["screen_shape_name"],
            "profileVerified": bool(profile.get("verified")),
            "capabilities": capabilities,
            "product": f"{vendor} {profile['short_model']}",
            "manufacturer": f"{vendor} Inc.",
            "serial": None,
            "firmware": self._firmware,
            "hidraw_node": None,
            "usb_node": None,
            "busnum": None,
            "devnum": None,
            "hwmon": None,
            "hwmon_readable": False,
            "driver": None,
            "error": self._device_error,
            "usb_id": f"{vendor_id:04x}:{profile['pid']:04x}",
        }
        if self.demo:
            base.update(
                found=True,
                connected=self._device_ready,
                access="demo",
                product=f"{profile['family']} (demo)",
                serial=f"LUM-DEMO-{profile['pid']:04X}",
                firmware=self._firmware or "2.13.0",
                hidraw_node="Demo simulator",
                usb_node="Demo simulator",
                hwmon="kraken3 (simulated)",
                hwmon_readable=True,
                driver="nzxt_kraken3",
            )
            return base
        paths = self.paths
        if paths is None:
            return base
        base.update(
            found=True,
            connected=self._device_ready,
            access=paths.access,
            serial=paths.serial or None,
            firmware=self._firmware,
            hidraw_node=paths.hidraw_node or None,
            usb_node=paths.usb_node or None,
            busnum=paths.busnum,
            devnum=paths.devnum,
            hwmon=paths.hwmon_name or None,
            hwmon_readable=bool(paths.hwmon_dir),
            driver=paths.hid_driver or None,
        )
        return base

    def _discover(self, force: bool = False) -> None:
        """Refresh sysfs discovery and (re)connect when access is available."""
        if self.demo:
            return
        now = time.monotonic()
        with self.lock:
            if self._discovery_busy and not force:
                return
            if not force and now - self._last_discovery < 1.5:
                return
            self._discovery_busy = True
        broadcast = False
        try:
            paths = discovery.find_supported_device()
            with self.lock:
                old_access = self.paths.access if self.paths else None
                old_serial = self.paths.serial if self.paths else None
                old_node = self.paths.hidraw_node if self.paths else None
                old_pid = self.paths.product_id if self.paths else None
                old_vid = self.paths.vendor_id if self.paths else None
                self.paths = paths
                if paths is not None:
                    profile = device_profiles.profile_for_usb(paths.vendor_id, paths.product_id)
                    if profile:
                        self._active_profile = profile
                self._last_discovery = time.monotonic()
            profile_now = (
                device_profiles.profile_for_usb(paths.vendor_id, paths.product_id) if paths else None
            )

            if paths is None:
                if old_access is not None:
                    self._log("warning", "Cooler was disconnected")
                    broadcast = True
                if self._device_ready or self._device is not None:
                    with self.device_lock:
                        self._close_device_locked(reason="device removed")
                return

            if (
                paths.access != old_access
                or paths.serial != old_serial
                or paths.hidraw_node != old_node
                or paths.product_id != old_pid
                or paths.vendor_id != old_vid
            ):
                broadcast = True
                profile_label = (
                    f"{profile_now.get('vendor', '')} {profile_now['model']}".strip()
                    if profile_now
                    else "Cooler"
                )
                if paths.access == "permission_denied":
                    self._log(
                        "warning",
                        f"Found {profile_label} on USB, but access to {paths.hidraw_node or 'hidraw'} and/or "
                        f"{paths.usb_node or 'usbfs'} needs the one-time udev permission rule.",
                    )
                elif paths.access == "nodes_missing":
                    self._log("warning", f"Found {profile_label} in sysfs, but its device nodes are not available.")
                elif paths.access == "ready":
                    self._log("info", f"Found {profile_label} and device nodes are accessible.")

            if paths.access == "ready":
                need_connect = (
                    self._device is None
                    or not self._device_ready
                    or (old_serial and paths.serial and old_serial != paths.serial)
                    or (old_node and paths.hidraw_node != old_node)
                    or (old_pid and paths.product_id != old_pid)
                    or (old_vid and paths.vendor_id != old_vid)
                )
                if need_connect and time.monotonic() >= self._next_connect_attempt:
                    try:
                        with self.device_lock:
                            did = self._connect_locked(paths)
                        broadcast = broadcast or did
                    except Exception as exc:
                        with self.lock:
                            self._next_connect_attempt = time.monotonic() + 5.0
                            self._device_error = str(exc)
                        self._log("error", f"Unexpected error while connecting: {exc}")
                        broadcast = True
        finally:
            with self.lock:
                self._discovery_busy = False
        if broadcast:
            self._emit_state()

    def _connect_locked(self, paths: DevicePathInfo) -> bool:
        """Open the device (caller must hold device_lock) and apply desired state."""
        if self._device is not None:
            try:
                self._device.close()
            except Exception:
                pass
            self._device = None
            self._device_ready = False
        dev = discovery.create_device(paths)
        try:
            dev.open()
            fw = dev.firmware
            with self.lock:
                self._device = dev
                self._device_ready = True
                self._firmware = fw
                self._device_error = None
                self._last_connect_error = None
                self._next_connect_attempt = 0.0
            self._log("info", f"Connected to {dev.profile['model']} (firmware {fw or 'unknown'})")
            self._on_device_ready()
            return True
        except PermissionProblem as exc:
            try:
                dev.close()
            except Exception:
                pass
            with self.lock:
                self._device_error = str(exc)
                self._device_ready = False
                self._next_connect_attempt = time.monotonic() + 5.0
            if self._last_connect_error != str(exc):
                self._log("error", f"Permission problem: {exc}")
                self._last_connect_error = str(exc)
            return True
        except Exception as exc:
            try:
                dev.close()
            except Exception:
                pass
            with self.lock:
                self._device_error = str(exc)
                self._device_ready = False
                self._next_connect_attempt = time.monotonic() + 5.0
            if self._last_connect_error != str(exc):
                self._log("error", f"Could not initialize the cooler: {exc}")
                self._last_connect_error = str(exc)
            return True

    def _close_device_locked(self, reason: str = "") -> None:
        if self._device is not None:
            try:
                self._device.close()
            except Exception:
                pass
        self._device = None
        with self.lock:
            self._device_ready = False
            if reason:
                self._device_error = reason
            self._live_next_mono = 0.0

    def _on_device_ready(self, initial: bool = False) -> None:
        """Apply saved cooling and LCD state after a successful connect.

        Caller must hold device_lock.  Runs once per connection.
        """
        dev = self._device
        if dev is None:
            return
        profile = getattr(dev, "profile", None) or self._current_profile_locked()
        try:
            lcd_info = dev.get_lcd_info()
            if lcd_info.get("width") and lcd_info.get("height"):
                self._lcd_resolution = (int(lcd_info["width"]), int(lcd_info["height"]))
            self._active_profile = dict(profile)
        except Exception as exc:
            self._log("warning", f"Could not read LCD info: {exc}")
            lcd_info = {"brightness": 50, "orientation": 0, "orientation_code": 0,
                        "width": profile["resolution"][0], "height": profile["resolution"][1]}
        # Prime the first sensor reading before rendering any live frame.
        if not self.demo:
            try:
                paths = self.paths
                if paths and paths.hwmon_dir:
                    st = read_kraken_hwmon(paths.hwmon_dir) or dev.get_status_direct()
                else:
                    st = dev.get_status_direct()
                with self.lock:
                    sys_snapshot = dict(self._last_system)
                    self.readings = self._compose_readings(st, sys_snapshot, time.time())
            except Exception as exc:
                self._log("warning", f"Could not prime the first status reading: {exc}")
        with self.lock:
            cfg = copy.deepcopy(self.config)
        lcd_cfg = cfg["lcd"]
        brightness = lcd_cfg.get("brightness")
        orientation = lcd_cfg.get("orientation")
        first_run_liquid = not lcd_cfg.get("configured", False)
        if brightness is None:
            brightness = lcd_info["brightness"]
        if orientation is None:
            orientation = lcd_info["orientation"]

        # Always sync brightness + orientation (one shared HID report).
        brightness = int(max(0, min(100, brightness)))
        if orientation not in (0, 90, 180, 270):
            orientation = 0
        try:
            if brightness != lcd_info["brightness"] or orientation != lcd_info["orientation"]:
                dev.set_lcd_settings(brightness=brightness, orientation=orientation)
        except Exception as exc:
            self._log("warning", f"Could not apply LCD brightness/orientation: {exc}")

        # Apply configured cooling curves (stored in firmware or host-driven).
        applied_cooling: list[str] = []
        for channel in ("pump", "fan"):
            entry = cfg["cooling"][channel]
            if not entry.get("configured"):
                continue
            try:
                self._write_cooling_entry(dev, channel, entry)
                applied_cooling.append(channel)
            except Exception as exc:
                self._log("error", f"Could not re-apply the {channel} curve: {exc}")

        screen_ok = True
        screen_error: Optional[str] = None
        if first_run_liquid:
            try:
                dev.show_liquid_screen()
                with self.lock:
                    self.config["lcd"]["configured"] = True
                    self.config["lcd"]["mode"] = "liquid"
                    self.config["lcd"]["brightness"] = brightness
                    self.config["lcd"]["orientation"] = orientation
                    self.config["lcd"]["assetId"] = None
                    self.config["lcd"]["builtinId"] = None
                    self._save_config_locked()
                    self._active_asset_id = None
                    self._active_builtin_id = None
                    self._lcd_error = None
                self._log("info", "Liquid temperature screen is now active on the LCD")
            except Exception as exc:
                screen_ok = False
                screen_error = str(exc)
                self._log("error", f"Could not switch the LCD to liquid temperature mode: {exc}")
        else:
            # Persist effective brightness/orientation if they were unset.
            with self.lock:
                changed = False
                if self.config["lcd"].get("brightness") is None:
                    self.config["lcd"]["brightness"] = brightness
                    changed = True
                if self.config["lcd"].get("orientation") is None:
                    self.config["lcd"]["orientation"] = orientation
                    changed = True
                if changed:
                    self._save_config_locked()
            try:
                self._apply_screen_from_config(dev, lcd_cfg, cfg["general"].get("unit", "c"),
                                               orientation, initial=initial)
                with self.lock:
                    self._lcd_error = None
            except Exception as exc:
                screen_ok = False
                screen_error = str(exc)
                with self.lock:
                    self._lcd_error = str(exc)
                self._log("error", f"Could not restore the LCD screen: {exc}")

        with self.lock:
            self._device_error = None if screen_ok else self._lcd_error
        parts = []
        if applied_cooling:
            parts.append("re-applied " + " & ".join(applied_cooling) + " curves")
        if not first_run_liquid:
            parts.append(f"LCD mode: {self._screen_title_locked()}")
        if parts:
            self._log("info", "Configuration " + ", ".join(parts))

    def _poll_loop(self) -> None:
        while not self._shutdown.is_set():
            started = time.monotonic()
            try:
                self._poll_once()
            except Exception as exc:  # keep polling no matter what
                self._log("error", f"Telemetry loop error: {exc}")
            elapsed = time.monotonic() - started
            self._shutdown.wait(max(0.05, self.poll_interval - elapsed))

    def _poll_once(self) -> None:
        if not self.demo:
            # Try discovering/connecting when needed.
            if not self._device_ready:
                self._discover()
        st: Optional[dict] = None
        sys_read: dict
        if self.demo and self._demo_sensors is not None:
            sys_read = self._demo_sensors.read()
            with self.device_lock:
                mock = self._device
                if isinstance(mock, MockKrakenZ) and self._device_ready:
                    mock.simulate_tick(sys_read["cpu_temp_c"], sys_read["gpu_temp_c"], sys_read["cpu_load"])
                    st = mock.get_status_direct()
                    self._sync_host_curves_locked(mock, st)
            with self.lock:
                self._last_system = sys_read
        else:
            sys_read = self.system.read()
            with self.lock:
                self._last_system = sys_read
            with self.lock:
                paths = self.paths
                device_ready = self._device_ready
            if device_ready:
                with self.device_lock:
                    if self._device is not None and self._device_ready:
                        try:
                            if paths and paths.hwmon_dir:
                                st = read_kraken_hwmon(paths.hwmon_dir)
                                if st is None:
                                    st = self._device.get_status_direct()
                            else:
                                st = self._device.get_status_direct()
                            self._sync_host_curves_locked(self._device, st)
                        except Exception as exc:
                            self._log("error", f"Lost contact with the cooler: {exc}")
                            self._close_device_locked(reason=str(exc))
                            self._emit_state()
            elif paths and paths.hwmon_dir:
                st = read_kraken_hwmon(paths.hwmon_dir)

        ts = time.time()
        reading = self._compose_readings(st, sys_read, ts)
        with self.lock:
            self.readings = reading
            self.history.append([
                round(ts, 3),
                reading.get("liquid_temp_c"),
                reading.get("cpu_temp_c"),
                reading.get("gpu_temp_c"),
            ])
        live_info = self.live_payload()
        self._broadcast("readings", {
            "ts": ts,
            "readings": reading,
            "point": self.history[-1],
            "device": live_info["device"],
            "lcd": live_info["lcd"],
        })

    def _compose_readings(self, st: Optional[dict], sys_read: dict, ts: float) -> dict:
        st = st or {}
        return {
            "timestamp": ts,
            "liquid_temp_c": st.get("liquid_temp_c"),
            "pump_rpm": st.get("pump_rpm"),
            "pump_duty": st.get("pump_duty"),
            "fan_rpm": st.get("fan_rpm"),
            "fan_duty": st.get("fan_duty"),
            "cpu_temp_c": sys_read.get("cpu_temp_c"),
            "cpu_label": sys_read.get("cpu_label"),
            "cpu_load": sys_read.get("cpu_load"),
            "cpu_name": sys_read.get("cpu_name"),
            "gpu_name": sys_read.get("gpu_name"),
            "gpu_temp_c": sys_read.get("gpu_temp_c"),
            "gpu_load": sys_read.get("gpu_load"),
            "gpu_mem_used_mb": sys_read.get("gpu_mem_used_mb"),
            "gpu_mem_total_mb": sys_read.get("gpu_mem_total_mb"),
            "nvme_temp_c": sys_read.get("nvme_temp_c"),
            "mem_used_pct": sys_read.get("mem_used_pct"),
        }

    # ------------------------------------------------------------------
    # LCD helpers (device_lock held by caller for device operations)
    # ------------------------------------------------------------------

    def _require_ready(self):
        with self.lock:
            dev = self._device
            ready = self._device_ready
            access = self.paths.access if self.paths else ("demo" if self.demo else "not_found")
        if dev is None or not ready:
            if access == "permission_denied":
                raise ApiError(
                    "Hardware access is not granted yet. Install the one-time permission rule, then retry.",
                    403,
                    "permission_denied",
                )
            if access == "nodes_missing":
                raise ApiError("The cooler's device nodes are not available in this environment.", 409, "nodes_missing")
            if access == "not_found":
                raise ApiError("No supported cooler was detected. Check the USB connection.", 409, "not_found")
            raise ApiError(self._device_error or "The cooler is not ready yet.", 409, "not_ready")
        return dev

    def _effective_orientation(self, orientation: Optional[int] = None) -> int:
        if orientation is not None:
            return orientation
        with self.lock:
            value = self.config["lcd"].get("orientation")
        return int(value) if value in (0, 90, 180, 270) else 0

    def _device_profile(self, dev) -> dict:
        profile = getattr(dev, "profile", None)
        if isinstance(profile, dict):
            return profile
        return self.current_profile()

    def _device_supports_gif(self, dev) -> bool:
        return bool(self._device_profile(dev).get("supports_gif"))

    def _write_cooling_entry(self, dev, channel: str, entry: dict, duties: Optional[list[int]] = None) -> None:
        profile = self._device_profile(dev)
        if profile.get("host_curves"):
            if entry.get("mode") == "fixed":
                duty = int(entry.get("fixed", 60 if channel == "pump" else 50))
            else:
                curve = entry.get("curve") or []
                if not curve:
                    preset = entry.get("preset")
                    if preset not in PRESETS[channel]:
                        preset = "balanced"
                    curve = curves.preset_points(channel, preset)
                with self.lock:
                    readings = self.readings or {}
                duty = curves.duty_at(curve, channel, temp_c=readings.get("liquid_temp_c"))
            dev.set_fixed_speed(channel, duty)
            return
        if duties is None:
            if entry.get("mode") == "fixed":
                duties = curves.fixed_duties(entry.get("fixed", 60 if channel == "pump" else 50), channel)
            else:
                duties = curves.interpolate_duties(entry.get("curve") or [], channel)
        dev.set_speed_curve(channel, duties)

    def _sync_host_curves_locked(self, dev, st: Optional[dict]) -> None:
        """Evaluate and push host-driven fan/pump curves for one poll tick."""
        profile = self._device_profile(dev)
        if not profile.get("host_curves"):
            return
        temp = (st or {}).get("liquid_temp_c")
        with self.lock:
            cooling = copy.deepcopy(self.config.get("cooling", {}))
        for channel in ("pump", "fan"):
            entry = cooling.get(channel) or {}
            if not entry.get("configured"):
                continue
            if entry.get("mode") == "fixed":
                duty = int(entry.get("fixed", 60 if channel == "pump" else 50))
            else:
                if temp is None:
                    continue
                try:
                    duty = curves.duty_at(entry.get("curve") or [], channel, temp_c=temp)
                except ValueError:
                    continue
            try:
                dev.set_fixed_speed(channel, duty)
                if isinstance(st, dict):
                    st[f"{channel}_duty"] = duty
            except Exception:
                # Avoid flooding logs on transient device errors; the poll loop
                # will retry on the next tick.
                pass

    def _sanitize_widget_background(self, layout: dict) -> dict:
        """Drop a background image reference if its uploaded file is missing."""
        image = layout.get("backgroundImage")
        if image and isinstance(image, dict):
            filename = image.get("filename")
            if not filename or not (self.widget_bg_dir / filename).is_file():
                layout["backgroundImage"] = None
        return layout

    def _render_live_frame(self, live_cfg: dict, unit: str, readings: Optional[dict],
                           resolution: Optional[tuple[int, int]] = None):
        return renderer.render_live(
            template=live_cfg.get("template", "thermal"),
            readings=readings,
            unit=unit,
            accent=live_cfg.get("accent", DEFAULT_ACCENT),
            custom=live_cfg.get("custom"),
            resolution=tuple(resolution) if resolution else self.preview_resolution(),
            background_dir=self.widget_bg_dir,
            device_label=self.device_label(),
        )

    def _upload_live(self, dev, live_cfg: dict, unit: str, orientation: int) -> None:
        with self.lock:
            readings = copy.deepcopy(self.readings)
            resolution = self._current_resolution_locked()
        img = self._render_live_frame(live_cfg, unit, readings, resolution=resolution)
        raw = renderer.prepare_raw_pixels(img, orientation, resolution)
        dev.upload_screen(raw, "raw")

    def _upload_asset(self, dev, asset: dict, orientation: int) -> None:
        path = self.assets_dir / asset["filename"]
        if not path.exists():
            raise ApiError(f"Saved screen '{asset.get('name', '')}' is missing its file.", 404, "asset_missing")
        data = path.read_bytes()
        kind = asset.get("kind")
        with self.lock:
            resolution = self._current_resolution_locked()
        if kind == "image":
            img = renderer.load_static_png(data, resolution)
            raw = renderer.prepare_raw_pixels(img, orientation, resolution)
            dev.upload_screen(raw, "raw")
        elif kind == "gif":
            if not self._device_supports_gif(dev):
                raise ApiError(
                    "This cooler's LCD doesn't support firmware GIF playback. Use an image or a live widget instead.",
                    400,
                    "gif_unsupported",
                )
            key = (asset["id"], int(orientation), tuple(resolution))
            processed = self._gif_cache.get(key)
            if processed is None:
                processed, _info = renderer.prepare_gif(data, orientation, resolution)
                if len(self._gif_cache) > 6:
                    self._gif_cache.clear()
                self._gif_cache[key] = processed
            dev.upload_screen(processed, "gif")
        else:
            raise ApiError("Unknown saved screen type", 400, "bad_asset")

    def _upload_builtin(self, dev, builtin_id: str, orientation: int) -> None:
        with self.lock:
            resolution = self._current_resolution_locked()
        img = renderer.render_backdrop(builtin_id, resolution)
        raw = renderer.prepare_raw_pixels(img, orientation, resolution)
        dev.upload_screen(raw, "raw")

    def _apply_screen_from_config(self, dev, lcd_cfg: dict, unit: str, orientation: int,
                                  *, initial: bool = False) -> None:
        """Apply config['lcd'] content. Caller holds device_lock."""
        mode = lcd_cfg.get("mode", "liquid")
        if mode == "liquid":
            dev.show_liquid_screen()
            with self.lock:
                self._active_asset_id = None
                self._active_builtin_id = None
                self._live_next_mono = 0.0
                self._last_upload_wall = time.time()
                self._upload_count += 1
        elif mode == "live":
            live_cfg = lcd_cfg.get("live", {})
            self._upload_live(dev, live_cfg, unit, orientation)
            with self.lock:
                self._active_asset_id = None
                self._active_builtin_id = None
                self._last_upload_wall = time.time()
                self._last_upload_mono = time.monotonic()
                self._live_next_mono = time.monotonic() + float(live_cfg.get("refreshInterval", 3))
                self._upload_count += 1
        elif mode == "builtin":
            bid = lcd_cfg.get("builtinId")
            if bid not in {item["id"] for item in LIBRARY}:
                raise ApiError("Unknown built-in backdrop", 400, "bad_builtin")
            self._upload_builtin(dev, bid, orientation)
            with self.lock:
                self._active_asset_id = None
                self._active_builtin_id = bid
                self._live_next_mono = 0.0
                self._last_upload_wall = time.time()
                self._upload_count += 1
        elif mode in ("image", "gif"):
            asset_id = lcd_cfg.get("assetId")
            with self.lock:
                asset = next((a for a in self.config["assets"] if a["id"] == asset_id), None)
                asset_copy = copy.deepcopy(asset) if asset else None
            if asset_copy is None:
                raise ApiError("The selected saved screen could not be found.", 404, "asset_missing")
            self._upload_asset(dev, asset_copy, orientation)
            with self.lock:
                self._active_asset_id = asset_copy["id"]
                self._active_builtin_id = None
                self._live_next_mono = 0.0
                self._last_upload_wall = time.time()
                self._upload_count += 1
        else:
            raise ApiError("Unknown LCD mode", 400, "bad_mode")

    def _live_loop(self) -> None:
        while not self._shutdown.is_set():
            self._shutdown.wait(0.35)
            if self._shutdown.is_set() or self.demo:
                # Demo live updates are handled in the poll loop tick below as well;
                # still allow the normal worker for consistency.
                pass
            due = False
            with self.lock:
                mode = self.config["lcd"].get("mode")
                live_cfg = copy.deepcopy(self.config["lcd"].get("live", {}))
                unit = self.config["general"].get("unit", "c")
                orientation = self.config["lcd"].get("orientation")
                if orientation not in (0, 90, 180, 270):
                    orientation = 0
                if mode == "live" and self._live_next_mono and time.monotonic() >= self._live_next_mono:
                    due = True
                    self._uploading = True
            if not due:
                continue
            error: Optional[str] = None
            uploaded = False
            with self.device_lock:
                with self.lock:
                    ready = self._device_ready
                    dev = self._device
                    if not ready or dev is None or self.config["lcd"].get("mode") != "live":
                        self._uploading = False
                        continue
                try:
                    self._upload_live(dev, live_cfg, unit, orientation)
                    uploaded = True
                except Exception as exc:
                    error = str(exc)
            now = time.monotonic()
            with self.lock:
                self._uploading = False
                if uploaded:
                    self._last_upload_wall = time.time()
                    self._last_upload_mono = now
                    self._live_next_mono = now + float(live_cfg.get("refreshInterval", 3))
                    self._upload_count += 1
                    self._lcd_error = None
                    self._live_error_logged = 0.0
                else:
                    self._live_next_mono = now + max(5.0, float(live_cfg.get("refreshInterval", 3)))
                    self._lcd_error = error
                    if now - self._live_error_logged > 30.0:
                        self._live_error_logged = now
                        self._log("error", f"Live LCD update failed: {error}")
            if not uploaded:
                self._emit_state()

    # ------------------------------------------------------------------
    # Public LCD API
    # ------------------------------------------------------------------

    def _screen_title_locked(self) -> str:
        lcd = self.config["lcd"]
        mode = lcd.get("mode")
        if mode == "liquid":
            return "Liquid Temperature"
        if mode == "live":
            live = lcd.get("live", {})
            if live.get("template") == "custom":
                return f"{live.get('widgetName') or 'Custom Widget'} · Live"
            tpl = next((t for t in LIVE_TEMPLATES if t["id"] == live.get("template")), None)
            return f"{tpl['name'] if tpl else 'Live'} · Live"
        if mode == "builtin":
            item = next((i for i in LIBRARY if i["id"] == lcd.get("builtinId")), None)
            return item["name"] if item else "Backdrop"
        asset = next((a for a in self.config["assets"] if a["id"] == lcd.get("assetId")), None)
        if asset:
            return asset["name"]
        return "Custom Image" if mode == "image" else "Animated GIF"

    def _lcd_runtime_locked(self) -> dict:
        lcd = self.config["lcd"]
        mode = lcd.get("mode", "liquid")
        return {
            "mode": mode,
            "configured": bool(lcd.get("configured")),
            "brightness": lcd.get("brightness") if lcd.get("brightness") is not None else 50,
            "orientation": lcd.get("orientation") if lcd.get("orientation") is not None else 0,
            "live": lcd.get("live"),
            "assetId": lcd.get("assetId"),
            "builtinId": lcd.get("builtinId"),
            "activeTitle": self._screen_title_locked(),
            "lastUploadTs": self._last_upload_wall,
            "uploading": self._uploading,
            "lastError": self._lcd_error,
            "uploadCount": self._upload_count,
        }

    def set_lcd_screen(self, payload: dict) -> dict:
        if not isinstance(payload, dict):
            raise ApiError("Invalid request body")
        kind = payload.get("type")
        with self.device_lock:
            dev = self._require_ready()
            with self.lock:
                unit = self.config["general"].get("unit", "c")
                orientation = self.config["lcd"].get("orientation")
                if orientation not in (0, 90, 180, 270):
                    orientation = 0
            if kind == "liquid":
                self._apply_screen_from_config(dev, {"mode": "liquid"}, unit, orientation)
                with self.lock:
                    self.config["lcd"].update(mode="liquid", assetId=None, builtinId=None, configured=True)
                    self._lcd_error = None
                    self._save_config_locked()
                self._log("info", "LCD switched to the cooler's liquid temperature screen")
                self._emit_state()
                return self.state()

            if kind == "live":
                live = payload.get("live") if isinstance(payload.get("live"), dict) else payload
                template = live.get("template", "thermal")
                accent = live.get("accent", DEFAULT_ACCENT)
                interval = live.get("refreshInterval", DEFAULT_REFRESH_INTERVAL)
                builtin_templates = {t["id"] for t in LIVE_TEMPLATES}
                if template not in builtin_templates | {"custom"}:
                    raise ApiError("Unknown live template")
                if accent not in {a["hex"] for a in ACCENTS}:
                    raise ApiError("Unknown accent color")
                try:
                    interval = int(interval)
                except (TypeError, ValueError):
                    raise ApiError("Refresh interval must be 3, 5, 10 or 30 seconds") from None
                if interval not in REFRESH_INTERVALS:
                    raise ApiError("Refresh interval must be 3, 5, 10 or 30 seconds")
                live_cfg = {
                    "template": template,
                    "accent": accent,
                    "refreshInterval": interval,
                    "custom": None,
                    "widgetId": None,
                    "widgetName": None,
                }
                if template == "custom":
                    raw_custom = live.get("custom") if isinstance(live.get("custom"), dict) else live.get("layout")
                    normalized = custom_widgets.normalize_layout(raw_custom)
                    self._sanitize_widget_background(normalized)
                    if not normalized["elements"]:
                        raise ApiError("Add at least one element to your custom widget first.")
                    widget_id = re.sub(r"[^A-Za-z0-9_-]", "", str(live.get("widgetId") or ""))[:24] or None
                    widget_name = custom_widgets.clean_text(live.get("widgetName"), "Custom widget", 40)
                    live_cfg.update(custom=normalized, widgetId=widget_id, widgetName=widget_name)
                try:
                    self._apply_screen_from_config(
                        dev, {"mode": "live", "live": live_cfg}, unit, orientation, initial=True
                    )
                except renderer.RendererError as exc:
                    raise ApiError(str(exc), 503, "renderer_unavailable") from exc
                except KrakenError as exc:
                    raise ApiError(str(exc), 502, "device_error") from exc
                with self.lock:
                    self.config["lcd"].update(
                        mode="live", live=live_cfg, assetId=None, builtinId=None, configured=True
                    )
                    self._lcd_error = None
                    self._save_config_locked()
                label = live_cfg.get("widgetName") if template == "custom" else template
                self._log("info", f"Live widget '{label}' is now showing on the LCD")
                self._emit_state()
                return self.state()

            if kind == "builtin":
                bid = payload.get("id")
                if bid not in {item["id"] for item in LIBRARY}:
                    raise ApiError("Unknown built-in backdrop")
                try:
                    self._apply_screen_from_config(
                        dev, {"mode": "builtin", "builtinId": bid}, unit, orientation
                    )
                except renderer.RendererError as exc:
                    raise ApiError(str(exc), 503, "renderer_unavailable") from exc
                except KrakenError as exc:
                    raise ApiError(str(exc), 502, "device_error") from exc
                with self.lock:
                    self.config["lcd"].update(
                        mode="builtin", builtinId=bid, assetId=None, configured=True
                    )
                    self._lcd_error = None
                    self._save_config_locked()
                self._log("info", f"Backdrop '{bid}' applied to the LCD")
                self._emit_state()
                return self.state()

            if kind in ("image", "gif"):
                return self._apply_uploaded_screen(dev, kind, payload, unit, orientation)

            if kind == "asset":
                asset_id = payload.get("assetId")
                with self.lock:
                    asset = next((a for a in self.config["assets"] if a["id"] == asset_id), None)
                    asset_copy = copy.deepcopy(asset) if asset else None
                if asset_copy is None:
                    raise ApiError("Saved screen not found", 404, "asset_missing")
                try:
                    self._upload_asset(dev, asset_copy, orientation)
                except renderer.RendererError as exc:
                    raise ApiError(str(exc), 503, "renderer_unavailable") from exc
                except KrakenError as exc:
                    raise ApiError(str(exc), 502, "device_error") from exc
                with self.lock:
                    self.config["lcd"].update(
                        mode=asset_copy["kind"], assetId=asset_copy["id"], builtinId=None, configured=True
                    )
                    self._active_asset_id = asset_copy["id"]
                    self._active_builtin_id = None
                    self._live_next_mono = 0.0
                    self._last_upload_wall = time.time()
                    self._upload_count += 1
                    self._lcd_error = None
                    self._save_config_locked()
                self._log("info", f"Saved screen '{asset_copy['name']}' applied to the LCD")
                self._emit_state()
                return self.state()

            raise ApiError("Unknown screen type")

    def _decode_upload(self, payload: dict, max_bytes: int, field: str = "data") -> bytes:
        raw = payload.get(field) or payload.get("dataUrl") or payload.get("dataBase64") or payload.get("data")
        if not isinstance(raw, str) or not raw.strip():
            raise ApiError("No image data was included")
        if "," in raw[:120] and raw.strip().startswith("data:"):
            raw = raw.split(",", 1)[1]
        try:
            data = base64.b64decode(raw, validate=False)
        except (binascii.Error, ValueError) as exc:
            raise ApiError(f"Invalid image data: {exc}") from exc
        if not data:
            raise ApiError("The uploaded file is empty")
        if len(data) > max_bytes:
            raise ApiError(f"File is too large (limit {max_bytes // (1024 * 1024)} MB)")
        return data

    @staticmethod
    def _clean_asset_name(name: Any, fallback: str) -> str:
        text = str(name or "").strip()
        text = "".join(ch for ch in text if ch.isprintable())
        text = " ".join(text.split())
        if not text:
            text = fallback
        return text[:48]

    def _apply_uploaded_screen(self, dev, kind: str, payload: dict, unit: str, orientation: int) -> dict:
        fallback_name = "Custom Image" if kind == "image" else "Animated GIF"
        name = self._clean_asset_name(payload.get("name"), fallback_name)
        with self.lock:
            resolution = self._current_resolution_locked()
        if kind == "image":
            data = self._decode_upload(payload, 20 * 1024 * 1024, "pngBase64")
            try:
                img = renderer.load_static_png(data, resolution)
            except renderer.RendererError as exc:
                raise ApiError(str(exc), 400, "bad_image") from exc
            buf = io.BytesIO()
            img.save(buf, format="PNG", optimize=True)
            save_bytes = buf.getvalue()
            ext = "png"
            raw = renderer.prepare_raw_pixels(img, orientation, resolution)
            upload_kind = "raw"
            filename = None
            upload_data = raw
        else:
            if not self._device_supports_gif(dev):
                raise ApiError(
                    "This cooler's LCD doesn't support firmware GIF playback. Use an image or a live widget with a GIF background instead.",
                    400,
                    "gif_unsupported",
                )
            data = self._decode_upload(payload, 46 * 1024 * 1024, "gifBase64")
            try:
                processed, info = renderer.prepare_gif(data, orientation, resolution)
            except renderer.RendererError as exc:
                raise ApiError(str(exc), 400, "bad_gif") from exc
            save_bytes = data
            ext = "gif"
            upload_data = processed
            upload_kind = "gif"
            filename = None

        asset_id = uuid.uuid4().hex[:12]
        filename = f"{asset_id}.{ext}"
        asset_path = self.assets_dir / filename
        asset_path.write_bytes(save_bytes)
        asset = {
            "id": asset_id,
            "name": name,
            "kind": kind,
            "filename": filename,
            "createdAt": time.time(),
            "size": len(save_bytes),
        }
        if kind == "gif":
            asset.update({"frames": info.get("encoded_frames", info.get("frames")), "encodedBytes": info.get("bytes")})
        try:
            dev.upload_screen(upload_data, upload_kind)
        except Exception as exc:
            try:
                asset_path.unlink()
            except OSError:
                pass
            if isinstance(exc, renderer.RendererError):
                raise ApiError(str(exc), 503, "renderer_unavailable") from exc
            if isinstance(exc, UnsupportedFeatureError):
                raise ApiError(str(exc), 400, "gif_unsupported") from exc
            if isinstance(exc, KrakenError):
                raise ApiError(str(exc), 502, "device_error") from exc
            raise
        if kind == "gif":
            self._gif_cache[(asset_id, int(orientation), tuple(resolution))] = upload_data
        with self.lock:
            self.config["assets"].insert(0, asset)
            self.config["lcd"].update(
                mode=kind, assetId=asset_id, builtinId=None, configured=True
            )
            self._active_asset_id = asset_id
            self._active_builtin_id = None
            self._live_next_mono = 0.0
            self._last_upload_wall = time.time()
            self._upload_count += 1
            self._lcd_error = None
            self._save_config_locked()
        self._log("info", f"Uploaded {kind} '{name}' to the LCD ({len(upload_data) / 1024:.0f} KiB)")
        self._emit_state()
        return self.state()

    def set_lcd_brightness(self, value: Any) -> dict:
        try:
            brightness = int(value)
        except (TypeError, ValueError):
            raise ApiError("Brightness must be a number between 0 and 100") from None
        if not 0 <= brightness <= 100:
            raise ApiError("Brightness must be between 0 and 100")
        with self.device_lock:
            dev = self._require_ready()
            with self.lock:
                orientation = self.config["lcd"].get("orientation")
                if orientation not in (0, 90, 180, 270):
                    orientation = dev.get_lcd_info()["orientation"]
            try:
                dev.set_lcd_settings(brightness=brightness, orientation=orientation)
            except KrakenError as exc:
                raise ApiError(str(exc), 502, "device_error") from exc
            with self.lock:
                self.config["lcd"]["brightness"] = brightness
                self.config["lcd"]["configured"] = True
                self._save_config_locked()
        self._emit_state()
        return self.state()

    def set_lcd_orientation(self, value: Any) -> dict:
        try:
            orientation = int(value)
        except (TypeError, ValueError):
            raise ApiError("Orientation must be 0, 90, 180 or 270 degrees") from None
        if orientation not in (0, 90, 180, 270):
            raise ApiError("Orientation must be 0, 90, 180 or 270 degrees")
        with self.device_lock:
            dev = self._require_ready()
            with self.lock:
                cfg = copy.deepcopy(self.config)
                brightness = cfg["lcd"].get("brightness")
                if brightness is None:
                    brightness = dev.get_lcd_info()["brightness"]
                unit = cfg["general"].get("unit", "c")
            try:
                dev.set_lcd_settings(brightness=brightness, orientation=orientation)
                lcd_cfg = cfg["lcd"]
                mode = lcd_cfg.get("mode", "liquid")
                if mode != "liquid":
                    # Uploaded content does not follow the firmware rotation, so
                    # re-upload the active screen with the new orientation baked in.
                    self._apply_screen_from_config(dev, lcd_cfg, unit, orientation)
            except renderer.RendererError as exc:
                raise ApiError(str(exc), 503, "renderer_unavailable") from exc
            except KrakenError as exc:
                raise ApiError(str(exc), 502, "device_error") from exc
            with self.lock:
                self.config["lcd"]["orientation"] = orientation
                self.config["lcd"]["configured"] = True
                self._lcd_error = None
                self._save_config_locked()
        self._log("info", f"LCD orientation set to {orientation}°")
        self._emit_state()
        return self.state()

    def delete_asset(self, asset_id: str) -> dict:
        with self.lock:
            asset = next((a for a in self.config["assets"] if a["id"] == asset_id), None)
        if asset is None:
            raise ApiError("Saved screen not found", 404, "asset_missing")
        active = False
        with self.lock:
            lcd = self.config["lcd"]
            active = lcd.get("assetId") == asset_id and lcd.get("mode") in ("image", "gif")
        if active:
            try:
                with self.device_lock:
                    dev = self._require_ready()
                    orientation = self._effective_orientation()
                    self._apply_screen_from_config(dev, {"mode": "liquid"}, "c", orientation)
            except Exception:
                # Device offline, access missing or upload error: still remove the saved
                # screen and reset the desired LCD mode so the library stays consistent.
                pass
            with self.lock:
                self.config["lcd"].update(mode="liquid", assetId=None, builtinId=None, configured=True)
        with self.lock:
            self.config["assets"] = [a for a in self.config["assets"] if a["id"] != asset_id]
            if self._active_asset_id == asset_id:
                self._active_asset_id = None
            self._save_config_locked()
        try:
            (self.assets_dir / asset["filename"]).unlink()
        except OSError:
            pass
        self._gif_cache = {k: v for k, v in self._gif_cache.items() if k[0] != asset_id}
        self._log("info", f"Removed saved screen '{asset['name']}'")
        self._emit_state()
        return self.state()

    # ------------------------------------------------------------------
    # Custom widgets API
    # ------------------------------------------------------------------

    def save_widget_background(self, payload: dict) -> dict:
        """Store an uploaded image/GIF to be rendered behind custom widgets."""
        if not isinstance(payload, dict):
            raise ApiError("Invalid request body")
        data = self._decode_upload(payload, 32 * 1024 * 1024, "data")
        renderer._require_pil()
        from PIL import Image

        try:
            with Image.open(io.BytesIO(data)) as im:
                fmt = (im.format or "").upper()
                width, height = im.size
                frames = int(getattr(im, "n_frames", 1) or 1)
                im.verify()
        except Exception as exc:
            raise ApiError(f"Could not read that background image: {exc}", 400, "bad_image") from exc
        ext_map = {"PNG": "png", "JPEG": "jpg", "WEBP": "webp", "GIF": "gif"}
        ext = ext_map.get(fmt)
        if not ext:
            raise ApiError("Background images must be PNG, JPG, WebP or GIF.", 400, "bad_image")
        if width < 8 or height < 8 or width > 8192 or height > 8192:
            raise ApiError("That background image has unsupported dimensions (max 8192×8192).", 400, "bad_image")
        name = self._clean_asset_name(payload.get("name"), "Background image")[:48]
        filename = f"wbg-{uuid.uuid4().hex[:12]}.{ext}"
        path = self.widget_bg_dir / filename
        try:
            path.write_bytes(data)
        except OSError as exc:
            raise ApiError(f"Could not save the background image: {exc}", 500, "save_failed") from exc
        kind = "gif" if ext == "gif" else "image"
        self._log("info", f"Uploaded custom widget background ({kind}, {width}×{height})")
        return {
            "backgroundImage": {
                "filename": filename,
                "kind": kind,
                "name": name,
                "size": len(data),
                "width": width,
                "height": height,
                "frames": frames if kind == "gif" else 1,
                "dim": 0.35,
            }
        }

    def widget_template_layout(self, payload: dict) -> dict:
        """Materialise a built-in live template as an editable custom layout."""
        if not isinstance(payload, dict):
            raise ApiError("Invalid request body")
        template = payload.get("template")
        builtin_templates = {t["id"] for t in LIVE_TEMPLATES}
        if template not in builtin_templates:
            raise ApiError("Unknown live template")
        accent = payload.get("accent")
        if accent not in {a["hex"] for a in ACCENTS}:
            accent = DEFAULT_ACCENT
        unit = payload.get("unit")
        if unit not in ("c", "f"):
            with self.lock:
                unit = self.config["general"].get("unit", "c")
        canvas = custom_widgets.logical_canvas(self.preview_resolution())
        layout = custom_widgets.template_layout(
            template, accent=accent, unit=unit, device_label=self.device_label(), canvas=canvas
        )
        self._sanitize_widget_background(layout)
        return {"layout": layout}

    def _bg_referenced_locked(self, filename: str) -> bool:
        for widget in self.config.get("widgets", []):
            img = (widget.get("layout") or {}).get("backgroundImage")
            if isinstance(img, dict) and img.get("filename") == filename:
                return True
        live = self.config.get("lcd", {}).get("live") or {}
        if live.get("template") == "custom":
            img = (live.get("custom") or {}).get("backgroundImage")
            if isinstance(img, dict) and img.get("filename") == filename:
                return True
        return False

    def save_widget(self, payload: dict) -> dict:
        if not isinstance(payload, dict):
            raise ApiError("Invalid request body")
        name = self._clean_asset_name(payload.get("name"), "Custom widget")[:40]
        layout = custom_widgets.normalize_layout(payload.get("layout"))
        self._sanitize_widget_background(layout)
        if not layout["elements"]:
            raise ApiError("A widget needs at least one element.")
        widget_id = re.sub(r"[^A-Za-z0-9_-]", "", str(payload.get("id") or ""))[:24]
        now = time.time()
        old_bg = None
        new_bg = (layout.get("backgroundImage") or {}).get("filename")
        with self.lock:
            widgets = self.config.setdefault("widgets", [])
            existing = next((w for w in widgets if w["id"] == widget_id), None) if widget_id else None
            if existing is not None:
                old_bg = ((existing.get("layout") or {}).get("backgroundImage") or {}).get("filename")
                existing["name"] = name
                existing["layout"] = layout
                existing["updatedAt"] = now
                widget = copy.deepcopy(existing)
            else:
                if len(widgets) >= MAX_WIDGETS:
                    raise ApiError(f"You can save up to {MAX_WIDGETS} custom widgets. Delete one before adding another.")
                if widget_id and any(w["id"] == widget_id for w in widgets):
                    widget_id = uuid.uuid4().hex[:10]
                else:
                    widget_id = widget_id or uuid.uuid4().hex[:10]
                widget = {"id": widget_id, "name": name, "layout": layout, "updatedAt": now}
                widgets.insert(0, copy.deepcopy(widget))
            self._save_config_locked()
            remove_bg = bool(old_bg and old_bg != new_bg and not self._bg_referenced_locked(old_bg))
        if remove_bg and old_bg:
            try:
                (self.widget_bg_dir / old_bg).unlink()
            except OSError:
                pass
        self._log("info", f"Saved custom widget '{name}' ({len(layout['elements'])} elements)")
        self._emit_state()
        return {"state": self.state(), "widget": widget}

    def delete_widget(self, widget_id: str) -> dict:
        old_bg = None
        remove_bg = False
        with self.lock:
            widgets = self.config.get("widgets", [])
            widget = next((w for w in widgets if w["id"] == widget_id), None)
            if widget is None:
                raise ApiError("Custom widget not found", 404, "widget_missing")
            name = widget.get("name", "Custom widget")
            old_bg = ((widget.get("layout") or {}).get("backgroundImage") or {}).get("filename")
            self.config["widgets"] = [w for w in widgets if w["id"] != widget_id]
            live = self.config["lcd"].get("live") or {}
            if live.get("template") == "custom" and live.get("widgetId") == widget_id:
                # The layout currently on the LCD stays valid; just detach the saved-widget link.
                live["widgetId"] = None
            remove_bg = bool(old_bg and not self._bg_referenced_locked(old_bg))
            self._save_config_locked()
        if remove_bg and old_bg:
            try:
                (self.widget_bg_dir / old_bg).unlink()
            except OSError:
                pass
        self._log("info", f"Deleted custom widget '{name}'")
        self._emit_state()
        return self.state()

    # ------------------------------------------------------------------
    # Cooling API
    # ------------------------------------------------------------------

    def set_cooling(self, channel: str, payload: dict) -> dict:
        if channel not in CHANNELS:
            raise ApiError("Unknown cooling channel")
        if not isinstance(payload, dict):
            raise ApiError("Invalid request body")
        mode = payload.get("mode", "curve")
        if mode not in ("curve", "fixed"):
            raise ApiError("Mode must be 'curve' or 'fixed'")
        preset = payload.get("preset")
        if mode == "fixed":
            duty_raw = payload.get("fixed", payload.get("duty"))
            try:
                duty = float(duty_raw)
            except (TypeError, ValueError):
                raise ApiError("Fixed duty must be a number") from None
            if duty != duty:
                raise ApiError("Fixed duty must be a number")
            try:
                duties = curves.fixed_duties(duty, channel)
            except ValueError as exc:
                raise ApiError(str(exc)) from exc
            ch = CHANNELS[channel]
            entry = {
                "configured": True,
                "mode": "fixed",
                "preset": "custom",
                "curve": [],  # keep existing UI curve separately below
                "fixed": int(round(max(ch["min_duty"], min(100, duty)))),
            }
        else:
            # Accept preset id or explicit points.
            if preset in PRESETS[channel] and not payload.get("curve"):
                pts = curves.preset_points(channel, preset)
            else:
                pts = payload.get("curve")
            try:
                clean = curves.clean_points(pts, channel)
                duties = curves.interpolate_duties(clean, channel)
            except ValueError as exc:
                raise ApiError(str(exc)) from exc
            entry = {
                "configured": True,
                "mode": "curve",
                "preset": curves.detect_preset(clean, channel),
                "curve": clean,
                "fixed": None,
            }
        with self.device_lock:
            dev = self._require_ready()
            try:
                self._write_cooling_entry(dev, channel, entry, duties)
            except KrakenError as exc:
                raise ApiError(str(exc), 502, "device_error") from exc
            except ValueError as exc:
                raise ApiError(str(exc), 400, "bad_curve") from exc
            with self.lock:
                prev = copy.deepcopy(self.config["cooling"][channel])
                new_entry = copy.deepcopy(entry)
                # Keep the other mode's remembered value for convenient switching.
                if new_entry["fixed"] is None:
                    new_entry["fixed"] = prev.get("fixed", 60 if channel == "pump" else 50)
                if not new_entry["curve"]:
                    new_entry["curve"] = prev.get("curve") or curves.preset_points(channel, "balanced")
                self.config["cooling"][channel] = new_entry
                self._save_config_locked()
        label = CHANNELS[channel]["label"]
        if mode == "fixed":
            self._log("info", f"{label} duty set to a fixed {entry['fixed']}%")
        else:
            self._log("info", f"{label} curve applied ({entry['preset']})")
        self._emit_state()
        return self.state()

    def reset_cooling(self, channel: str) -> dict:
        """Set a channel to 100 % and forget the custom curve."""
        if channel not in CHANNELS:
            raise ApiError("Unknown cooling channel")
        entry = {
            "configured": True,
            "mode": "fixed",
            "preset": "custom",
            "curve": curves.preset_points(channel, "balanced"),
            "fixed": 100,
        }
        duties = curves.fixed_duties(100, channel)
        with self.device_lock:
            dev = self._require_ready()
            try:
                self._write_cooling_entry(dev, channel, entry, duties)
            except KrakenError as exc:
                raise ApiError(str(exc), 502, "device_error") from exc
            except ValueError as exc:
                raise ApiError(str(exc), 400, "bad_curve") from exc
            with self.lock:
                self.config["cooling"][channel] = entry
                self._save_config_locked()
        self._log("info", f"{CHANNELS[channel]['label']} set to 100%")
        self._emit_state()
        return self.state()

    # ------------------------------------------------------------------
    # Settings
    # ------------------------------------------------------------------

    def _autostart_path(self) -> Path:
        return _xdg_dir("XDG_CONFIG_HOME", ".config") / "autostart" / AUTOSTART_NAME

    def _launcher_command(self) -> str:
        env = os.environ.get("LUMONITOR_LAUNCHER") or os.environ.get("KRAKEN_LAUNCHER")
        if env:
            return env
        installed = Path.home() / ".local" / "bin" / "lumonitor"
        if installed.exists():
            return str(installed)
        run_sh = APP_ROOT / "run.sh"
        if run_sh.exists():
            return f'"{run_sh}"'
        return f'"{APP_ROOT}"'

    def _legacy_autostart_path(self) -> Path:
        return _xdg_dir("XDG_CONFIG_HOME", ".config") / "autostart" / LEGACY_AUTOSTART_NAME

    def _write_autostart(self, enabled: bool) -> None:
        path = self._autostart_path()
        legacy = self._legacy_autostart_path()
        try:
            legacy.unlink()
        except FileNotFoundError:
            pass
        except OSError:
            pass
        if not enabled:
            try:
                path.unlink()
            except FileNotFoundError:
                pass
            except OSError as exc:
                raise ApiError(f"Could not remove autostart entry: {exc}") from exc
            return
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            content = (
                "[Desktop Entry]\n"
                "Type=Application\n"
                "Name=LUMonitor\n"
                "Comment=Start LUMonitor in the system tray\n"
                f"Exec={self._launcher_command()} --minimized\n"
                "Icon=lumonitor\n"
                "Terminal=false\n"
                "X-GNOME-Autostart-enabled=true\n"
            )
            path.write_text(content, encoding="utf-8")
        except OSError as exc:
            raise ApiError(f"Could not write autostart entry: {exc}") from exc

    def update_settings(self, payload: dict) -> dict:
        if not isinstance(payload, dict):
            raise ApiError("Invalid request body")
        allowed = {"unit", "autostart", "closeToTray", "restoreOnExit"}
        unknown = set(payload) - allowed
        if unknown:
            raise ApiError(f"Unknown setting(s): {', '.join(sorted(unknown))}")
        need_live_refresh = False
        with self.lock:
            prev = copy.deepcopy(self.config["general"])
            if "unit" in payload:
                if payload["unit"] not in ("c", "f"):
                    raise ApiError("Temperature unit must be 'c' or 'f'")
                self.config["general"]["unit"] = payload["unit"]
                need_live_refresh = self.config["general"]["unit"] != prev["unit"]
            for key in ("autostart", "closeToTray", "restoreOnExit"):
                if key in payload:
                    if not isinstance(payload[key], bool):
                        raise ApiError(f"'{key}' must be true or false")
                    self.config["general"][key] = payload[key]
            if "autostart" in payload and payload["autostart"] != prev.get("autostart"):
                try:
                    self._write_autostart(payload["autostart"])
                except ApiError:
                    self.config["general"] = prev
                    raise
            self._save_config_locked()
        if need_live_refresh:
            self._refresh_live_for_settings()
        self._emit_state()
        return self.state()

    def _refresh_live_for_settings(self) -> None:
        with self.lock:
            if self.config["lcd"].get("mode") != "live":
                return
            cfg = copy.deepcopy(self.config)
        try:
            with self.device_lock:
                if not self._device_ready or self._device is None:
                    return
                self._apply_screen_from_config(
                    self._device, cfg["lcd"], cfg["general"].get("unit", "c"),
                    cfg["lcd"].get("orientation") or 0,
                )
        except Exception as exc:
            self._log("warning", f"Could not refresh the live LCD after a settings change: {exc}")

    def reset_preferences(self) -> dict:
        with self.lock:
            prev = copy.deepcopy(self.config["general"])
            self.config["general"].update(unit="c", autostart=False, closeToTray=True, restoreOnExit=True)
            try:
                self._write_autostart(False)
            except ApiError:
                self.config["general"] = prev
                raise
            self._save_config_locked()
        self._refresh_live_for_settings()
        self._log("info", "Preferences were reset to defaults")
        self._emit_state()
        return self.state()

    # ------------------------------------------------------------------
    # Setup / permissions
    # ------------------------------------------------------------------

    def _manual_udev_command(self, script: Path) -> str:
        """Return a terminal command that works on distros with sudo, doas or pkexec."""
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            return f"sh '{script}'"
        if shutil.which("sudo"):
            return f"sudo sh '{script}'"
        if shutil.which("doas"):
            return f"doas sh '{script}'"
        if shutil.which("pkexec"):
            return f"pkexec sh '{script}'"
        return f"su -c \"sh '{script}'\""

    def _setup_dict(self) -> dict:
        script = APP_ROOT / "scripts" / "install-udev.sh"
        pkexec = shutil.which("pkexec")
        return {
            "udev_rule_installed": RULE_PATH.exists() or LEGACY_RULE_PATH.exists(),
            "udev_rule_path": str(RULE_PATH),
            "helper_script": str(script),
            "helper_available": bool(pkexec and script.exists()),
            "pkexec_available": bool(pkexec),
            "sudo_command": self._manual_udev_command(script),
            "app_root": str(APP_ROOT),
        }

    def install_udev_access(self) -> dict:
        script = APP_ROOT / "scripts" / "install-udev.sh"
        if not script.exists():
            raise ApiError(f"Helper script not found at {script}", 500, "helper_missing")
        pkexec = shutil.which("pkexec")
        if not pkexec:
            raise ApiError(
                "pkexec is not available. Run this in a terminal instead: " + self._setup_dict()["sudo_command"],
                400,
                "pkexec_missing",
            )
        self._log("info", "Requesting administrator authorization to install the udev rule")
        sh_bin = shutil.which("sh") or "/bin/sh"
        try:
            proc = subprocess.run(
                [pkexec, sh_bin, str(script)],
                capture_output=True,
                text=True,
                timeout=180,
                check=False,
            )
        except subprocess.TimeoutExpired:
            raise ApiError("Timed out waiting for administrator authorization.", 408, "authorization_timeout") from None
        except OSError as exc:
            raise ApiError(f"Could not launch pkexec: {exc}", 500, "pkexec_failed") from exc
        output = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
        if proc.returncode != 0:
            if proc.returncode in (126, 127):
                raise ApiError("Authorization was cancelled or not granted.", 403, "authorization_denied")
            raise ApiError(output or f"Installing the udev rule failed (exit {proc.returncode}).", 400, "udev_install_failed")
        self._log("info", "udev permission rule installed; reconnecting to the cooler")
        # Device nodes get new permissions asynchronously; force a fresh connect.
        try:
            time.sleep(0.4)
            self.refresh_device(force=True)
        except Exception as exc:
            self._log("warning", f"Reconnect after installing permissions failed: {exc}")
        return {"ok": True, "output": output or "udev rule installed", "state": self.state()}

    def refresh_device(self, force: bool = True) -> dict:
        if self.demo:
            self._emit_state()
            return self.state()
        with self.device_lock:
            if self._device is not None:
                try:
                    self._device.close()
                except Exception:
                    pass
                self._device = None
                with self.lock:
                    self._device_ready = False
        with self.lock:
            self._last_discovery = 0.0
            self._discovery_busy = False
            self._next_connect_attempt = 0.0
        self._discover(force=True)
        self._emit_state()
        return self.state()

    # ------------------------------------------------------------------
    # State snapshot
    # ------------------------------------------------------------------

    def state(self) -> dict:
        with self.lock:
            device = self._build_device_dict_locked()
            readings = copy.deepcopy(self.readings)
            history = [list(p) for p in self.history]
            cooling = {}
            for channel in ("pump", "fan"):
                entry = copy.deepcopy(self.config["cooling"][channel])
                entry["preset"] = entry.get("preset") or "custom"
                entry["curve"] = entry.get("curve") or []
                entry["fixed"] = entry.get("fixed", 60 if channel == "pump" else 50)
                entry["label"] = CHANNELS[channel]["label"]
                entry["minDuty"] = CHANNELS[channel]["min_duty"]
                if readings:
                    entry["current"] = {
                        "rpm": readings.get(f"{channel}_rpm"),
                        "duty": readings.get(f"{channel}_duty"),
                    }
                else:
                    entry["current"] = {"rpm": None, "duty": None}
                cooling[channel] = entry
            lcd = copy.deepcopy(self._lcd_runtime_locked())
            assets = []
            for asset in self.config["assets"]:
                item = dict(asset)
                item["url"] = f"/api/assets/{asset['id']}/file"
                assets.append(item)
            logs = list(self.logs)[-120:]
            settings = copy.deepcopy(self.config["general"])
            widgets = copy.deepcopy(self.config.get("widgets", []))
        return {
            "version": VERSION,
            "now": time.time(),
            "demo": self.demo,
            "device": device,
            "readings": readings,
            "history": history,
            "cooling": cooling,
            "lcd": lcd,
            "assets": assets,
            "widgets": widgets,
            "customSensors": CUSTOM_SENSORS,
            "customFonts": font_registry.available_fonts(),
            "widgetBackgrounds": WIDGET_BACKGROUNDS,
            "library": renderer.library_meta(),
            "liveTemplates": renderer.live_template_meta(),
            "accents": ACCENTS,
            "refreshIntervals": REFRESH_INTERVALS,
            "presets": {
                ch: {pid: {"name": p["name"], "description": p["description"], "points": p["points"]}
                     for pid, p in PRESETS[ch].items()}
                for ch in PRESETS
            },
            "limits": {
                "criticalTempC": CRITICAL_TEMP_C,
                "curveMinTempC": CURVE_MIN_TEMP_C,
                "maxUserTempC": MAX_USER_TEMP_C,
                "maxCurvePoints": MAX_CURVE_POINTS,
                "pumpMinDuty": PUMP_MIN_DUTY,
                "fanMinDuty": FAN_MIN_DUTY,
                "maxGifBytes": LCD_MAX_GIF_BYTES,
                "resolution": list(self._current_resolution_locked()),
                "maxWidgetElements": MAX_WIDGET_ELEMENTS,
                "maxWidgets": MAX_WIDGETS,
            },
            "settings": settings,
            "setup": self._setup_dict(),
            "platform": {"appRoot": str(APP_ROOT), "configPath": str(self.config_path), "dataDir": str(self.data_dir)},
            "logs": logs,
        }

    def live_payload(self) -> dict:
        """Small payload included in SSE tick events that the UI needs live."""
        with self.lock:
            readings = copy.deepcopy(self.readings)
            device = self._build_device_dict_locked()
            lcd = {
                "activeTitle": self._screen_title_locked(),
                "lastUploadTs": self._last_upload_wall,
                "uploadCount": self._upload_count,
                "lastError": self._lcd_error,
                "uploading": self._uploading,
            }
        return {"readings": readings, "device": device, "lcd": lcd}


# Keep a couple of imports referenced for type checkers and future extensions.
_ = (DeviceNotFound, ProtocolError, FAN_MIN_DUTY, LCD_MAX_GIF_BYTES)
