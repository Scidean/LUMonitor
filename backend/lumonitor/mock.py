"""In-memory simulation of a Kraken Z63 for demos and UI development."""

from __future__ import annotations

import hashlib
import math
import random
import threading
import time

from . import device_profiles
from .constants import BULK_BUFFER_SIZE, CHANNELS, LCD_RESOLUTION, PRODUCT_ID, VENDOR_ID
from .hardware import DevicePathInfo


class MockKrakenZ:
    """Drop-in stand-in for KrakenZDevice (same method names)."""

    def __init__(self, profile=None) -> None:
        self.profile = device_profiles.profile_for_demo(PRODUCT_ID if profile is None else profile)
        pid = int(self.profile["pid"])
        vendor_id = int(self.profile.get("vendor_id", VENDOR_ID))
        self.product_id = pid
        self.vendor_id = vendor_id
        self._resolution = tuple(self.profile["resolution"])
        model = self.profile["model"]
        vendor = self.profile.get("vendor", "NZXT")
        is_nzxt = self.profile.get("driver") == "nzxt"
        self.info = DevicePathInfo(
            product_id=pid,
            vendor_id=vendor_id,
            usb_sysfs="/sys/devices/demo/usb1/1-6.3",
            busnum=1,
            devnum=99,
            serial=f"LUM-DEMO-{pid:04X}",
            product=f"{vendor} {model} (demo)",
            manufacturer=f"{vendor} Inc.",
            bcd_device="050b",
            hidraw_name="hidraw-demo",
            hidraw_node="/dev/hidraw-demo",
            usb_node="/dev/bus/usb/demo",
            hid_driver="nzxt_kraken3" if is_nzxt else "usbhid",
            hwmon_dir="/sys/class/hwmon/hwmon-demo" if is_nzxt else None,
            hwmon_name="kraken3" if is_nzxt else "",
            hidraw_ok=True,
            usb_ok=True,
            access="demo",
        )
        self._lock = threading.RLock()
        self._open = False
        if is_nzxt:
            self.firmware = "2.13.0" if pid == PRODUCT_ID else ("2.1.0" if pid == 0x300C else "1.2.0" if pid == 0x3012 else "2.0.0")
        else:
            self.firmware = "AURJ3-DEMO-0104"
        self.brightness = 70
        self.orientation = 0
        self.screen = {"mode": "liquid", "kind": None, "size": 0, "sha1": None, "uploads": 0}
        self.buckets = [None] * 16
        self.curves: dict[str, list[int]] = {}
        self.temp_c = 25.9
        self.pump_duty = 25.0
        self.fan_duty = 20.0
        self.rng = random.Random(6300)
        self._started = time.monotonic()

    @property
    def is_open(self) -> bool:
        return self._open

    def open(self) -> None:
        self._open = True

    def close(self) -> None:
        self._open = False

    def get_lcd_info(self) -> dict:
        return {
            "brightness": self.brightness,
            "orientation": self.orientation,
            "orientation_code": self.orientation // 90,
            "width": self._resolution[0],
            "height": self._resolution[1],
        }

    def get_status_direct(self) -> dict:
        with self._lock:
            return {
                "liquid_temp_c": round(self.temp_c, 1),
                "pump_rpm": self._pump_rpm(),
                "pump_duty": int(round(self.pump_duty)),
                "fan_rpm": self._fan_rpm(),
                "fan_duty": int(round(self.fan_duty)),
            }

    def _pump_rpm(self) -> int:
        return int(round(500 + self.pump_duty * 23 + 12 * math.sin(time.monotonic() * 0.7)))

    def _fan_rpm(self) -> int:
        base = self.fan_duty * 22
        wobble = 16 * math.sin(time.monotonic() * 0.9 + 1.0) if self.fan_duty > 0 else 0
        return int(round(base + wobble))

    def set_speed_curve(self, channel: str, duties: list[int]) -> None:
        if channel not in CHANNELS:
            raise ValueError("Unknown channel")
        if len(duties) != 40:
            raise ValueError("Expected 40 duty points")
        ch = CHANNELS[channel]
        clean = [max(ch["min_duty"], min(ch["max_duty"], int(round(d)))) for d in duties]
        clean[-1] = 100
        with self._lock:
            self.curves[channel] = clean
            self._update_duties()

    def set_fixed_speed(self, channel: str, duty: float) -> None:
        if channel not in CHANNELS:
            raise ValueError("Unknown channel")
        ch = CHANNELS[channel]
        clean = max(ch["min_duty"], min(100, int(round(float(duty)))))
        with self._lock:
            if channel == "pump":
                self.pump_duty = float(clean)
            else:
                self.fan_duty = float(clean)

    def set_lcd_settings(self, *, brightness=None, orientation=None) -> dict:
        with self._lock:
            if brightness is not None:
                brightness = int(brightness)
                if not 0 <= brightness <= 100:
                    raise ValueError("Brightness must be between 0 and 100")
                self.brightness = brightness
            if orientation is not None:
                orientation = int(orientation)
                if orientation not in (0, 90, 180, 270):
                    raise ValueError("Orientation must be 0, 90, 180 or 270 degrees")
                self.orientation = orientation
            time.sleep(0.03)
            return self.get_lcd_info()

    def show_liquid_screen(self) -> None:
        with self._lock:
            time.sleep(0.04)
            self.screen = {
                "mode": "liquid",
                "kind": None,
                "size": 0,
                "sha1": None,
                "uploads": self.screen.get("uploads", 0),
            }

    def upload_screen(self, payload: bytes, kind: str) -> dict:
        if kind not in ("raw", "gif"):
            raise ValueError("kind must be 'raw' or 'gif'")
        w, h = self._resolution
        if kind == "raw" and len(payload) != w * h * 4:
            raise ValueError(f"Raw LCD frame must be {w * h * 4} bytes")
        if kind == "gif" and not self.profile.get("supports_gif", False):
            raise ValueError("GIF files are not supported by this cooler model")
        if kind == "gif" and len(payload) > 24_320_000:
            raise ValueError("GIF is larger than the 24 MB LCD limit")
        with self._lock:
            time.sleep(0.06 if kind == "raw" else 0.12)
            digest = hashlib.sha1(payload[:2_000_000]).hexdigest()
            uploads = self.screen.get("uploads", 0) + 1
            self.screen = {"mode": "bucket", "kind": kind, "size": len(payload), "sha1": digest, "uploads": uploads}
            return {"bucket": uploads % 2, "size_kib": (20 + len(payload) + 1023) // 1024, "kind": kind}

    # -- simulation -------------------------------------------------------

    def _curve_duty(self, channel: str, temp_c: float) -> float:
        curve = self.curves.get(channel)
        if not curve:
            return 25.0 if channel == "pump" else 20.0
        idx = int(round(max(20.0, min(59.0, temp_c)) - 20))
        return float(curve[max(0, min(39, idx))])

    def _update_duties(self) -> None:
        if self.profile.get("host_curves"):
            return
        self.pump_duty = self._curve_duty("pump", self.temp_c)
        self.fan_duty = self._curve_duty("fan", self.temp_c)

    def simulate_tick(self, cpu_temp: float, gpu_temp: float, cpu_load: float) -> None:
        with self._lock:
            # Coolant warms slowly toward a load-dependent equilibrium.
            load = (cpu_load or 20.0) / 100.0
            target = 25.5 + 7.5 * load + 0.05 * max(0.0, (cpu_temp or 45.0) - 45.0)
            target += 0.9 * math.sin(time.monotonic() * 0.11 + 0.6)
            self.temp_c += (target - self.temp_c) * 0.035 + self.rng.uniform(-0.035, 0.035)
            self.temp_c = max(21.0, min(52.0, self.temp_c))
            self._update_duties()


class DemoSensors:
    """Smooth synthetic CPU/GPU telemetry for --demo."""

    def __init__(self) -> None:
        self.t = 0.0
        self.rng = random.Random(1337)

    def read(self, tick: int = 1) -> dict:
        self.t += 0.5 * max(1, tick)
        t = self.t
        cpu_load = 27 + 16 * math.sin(t * 0.13) + 7 * math.sin(t * 0.41 + 1.2) + self.rng.uniform(-2.2, 2.2)
        cpu_load = round(max(4.0, min(96.0, cpu_load)), 1)
        gpu_load = 31 + 22 * math.sin(t * 0.09 + 2.0) + 9 * math.sin(t * 0.33) + self.rng.uniform(-2.0, 2.0)
        gpu_load = round(max(0.0, min(99.0, gpu_load)), 1)
        cpu_temp = 41 + cpu_load * 0.16 + 1.8 * math.sin(t * 0.17) + self.rng.uniform(-0.4, 0.4)
        gpu_temp = 39 + gpu_load * 0.17 + 1.5 * math.sin(t * 0.12 + 1.0) + self.rng.uniform(-0.4, 0.4)
        return {
            "cpu_temp_c": round(cpu_temp, 1),
            "cpu_label": "Package",
            "cpu_load": cpu_load,
            "cpu_name": "Intel Core i7-14700K (demo)",
            "gpu_name": "NVIDIA GeForce RTX 3060 (demo)",
            "gpu_temp_c": round(gpu_temp, 1),
            "gpu_load": gpu_load,
            "gpu_mem_used_mb": int(2380 + 420 * math.sin(t * 0.05)),
            "gpu_mem_total_mb": 12288,
            "nvme_temp_c": round(37.5 + 1.2 * math.sin(t * 0.07), 1),
            "mem_used_pct": round(41 + 6 * math.sin(t * 0.045) + self.rng.uniform(-0.3, 0.3), 1),
        }
