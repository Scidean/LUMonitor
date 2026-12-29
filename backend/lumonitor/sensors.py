"""Kernel hwmon / system sensor helpers (stdlib only)."""

from __future__ import annotations

import glob
import os
import shutil
import subprocess
import time
from dataclasses import dataclass
from typing import Optional


def _read_text(path: str) -> Optional[str]:
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            return fh.read().strip()
    except OSError:
        return None


def _read_int(path: str) -> Optional[int]:
    value = _read_text(path)
    if value is None:
        return None
    try:
        return int(value)
    except ValueError:
        return None


def find_kraken_hwmon(hid_device_realpath: str) -> Optional[str]:
    """Find the hwmon directory registered for a HID device (e.g. nzxt_kraken3)."""
    if not hid_device_realpath:
        return None
    for hwmon in sorted(glob.glob("/sys/class/hwmon/hwmon*")):
        dev = os.path.realpath(os.path.join(hwmon, "device"))
        if dev != hid_device_realpath:
            continue
        name = _read_text(os.path.join(hwmon, "name")) or ""
        lname = name.lower()
        if lname in ("z53", "z63", "z73", "kraken3", "nzxt_kraken3") or "kraken" in lname:
            return hwmon
    return None


def read_kraken_hwmon(hwmon_dir: str) -> Optional[dict]:
    """Read coolant temperature, pump and fan telemetry from nzxt_kraken3."""
    if not hwmon_dir:
        return None
    temp_raw = _read_int(os.path.join(hwmon_dir, "temp1_input"))
    pump_raw = _read_int(os.path.join(hwmon_dir, "fan1_input"))
    if temp_raw is None and pump_raw is None:
        return None
    fan_raw = _read_int(os.path.join(hwmon_dir, "fan2_input"))
    pwm1 = _read_int(os.path.join(hwmon_dir, "pwm1"))
    pwm2 = _read_int(os.path.join(hwmon_dir, "pwm2"))
    data = {
        "liquid_temp_c": round(temp_raw / 1000.0, 1) if temp_raw is not None else None,
        "pump_rpm": pump_raw,
        "fan_rpm": fan_raw,
        "pump_duty": round(pwm1 * 100.0 / 255.0) if pwm1 is not None else None,
        "fan_duty": round(pwm2 * 100.0 / 255.0) if pwm2 is not None else None,
    }
    return data


def _hwmon_dirs() -> list[tuple[str, str]]:
    result = []
    for path in sorted(glob.glob("/sys/class/hwmon/hwmon*")):
        name = _read_text(os.path.join(path, "name")) or ""
        if name:
            result.append((name, path))
    return result


_CPU_DRIVERS = ("coretemp", "k10temp", "zenpower", "cpu_thermal", "soc_thermal")


def _cpu_temp() -> tuple[Optional[float], Optional[str]]:
    for name, path in _hwmon_dirs():
        if name in _CPU_DRIVERS:
            raw = _read_int(os.path.join(path, "temp1_input"))
            if raw is not None:
                label = None
                if name == "coretemp":
                    label = "Package"
                elif name == "k10temp":
                    label = "Tctl"
                return round(raw / 1000.0, 1), label or name
    # thermal zones as a last resort
    for zone in sorted(glob.glob("/sys/class/thermal/thermal_zone*")):
        ztype = (_read_text(os.path.join(zone, "type")) or "").lower()
        if any(key in ztype for key in ("x86_pkg_temp", "cpu", "soc")):
            raw = _read_int(os.path.join(zone, "temp"))
            if raw and raw > 1000:
                return round(raw / 1000.0, 1), ztype
    return None, None


def _nvme_temp() -> Optional[float]:
    for name, path in _hwmon_dirs():
        if name == "nvme":
            raw = _read_int(os.path.join(path, "temp1_input"))
            if raw is not None:
                return round(raw / 1000.0, 1)
    return None


class _CpuLoad:
    def __init__(self) -> None:
        self._last: Optional[tuple[int, int]] = None

    def sample(self) -> Optional[float]:
        text = _read_text("/proc/stat")
        if not text:
            return None
        first = text.splitlines()[0].split()
        if not first or first[0] != "cpu":
            return None
        try:
            values = [int(v) for v in first[1:]]
        except ValueError:
            return None
        idle = values[3] + (values[4] if len(values) > 4 else 0)
        total = sum(values)
        if self._last is None:
            self._last = (total, idle)
            return None
        d_total = total - self._last[0]
        d_idle = idle - self._last[1]
        self._last = (total, idle)
        if d_total <= 0:
            return None
        return round(max(0.0, min(100.0, (d_total - d_idle) * 100.0 / d_total)), 1)


def _memory_percent() -> Optional[float]:
    text = _read_text("/proc/meminfo")
    if not text:
        return None
    info: dict[str, int] = {}
    for line in text.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[0].endswith(":"):
            try:
                info[parts[0][:-1]] = int(parts[1])
            except ValueError:
                pass
    total = info.get("MemTotal")
    available = info.get("MemAvailable")
    if not total or available is None:
        return None
    return round((total - available) * 100.0 / total, 1)


@dataclass
class _GpuInfo:
    name: str
    temp_c: Optional[float]
    load: Optional[float]
    mem_used_mb: Optional[int]
    mem_total_mb: Optional[int]


class SystemSensors:
    """CPU / GPU / NVMe / memory readings with a short cache for expensive calls."""

    def __init__(self) -> None:
        self._cpu_load = _CpuLoad()
        self._gpu_cache: Optional[_GpuInfo] = None
        self._gpu_cache_at = 0.0
        self._nvidia_smi = shutil.which("nvidia-smi")
        self._read_gpu_once()  # prime CPU delta
        self._cpu_load.sample()

    def _nvidia(self) -> Optional[_GpuInfo]:
        if not self._nvidia_smi:
            return None
        try:
            out = subprocess.run(
                [
                    self._nvidia_smi,
                    "--query-gpu=name,temperature.gpu,utilization.gpu,memory.used,memory.total",
                    "--format=csv,noheader,nounits",
                ],
                capture_output=True,
                text=True,
                timeout=1.5,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return None
        if out.returncode != 0:
            return None
        line = (out.stdout or "").strip().splitlines()
        if not line:
            return None
        parts = [p.strip() for p in line[0].split(",")]
        if len(parts) < 5:
            return None
        try:
            name = parts[0]
            temp = float(parts[1])
            load = float(parts[2])
            used = int(float(parts[3]))
            total = int(float(parts[4]))
            return _GpuInfo(name, temp, load, used, total)
        except ValueError:
            return None

    def _amd_gpu(self) -> Optional[_GpuInfo]:
        for name, path in _hwmon_dirs():
            if name == "amdgpu":
                temp = _read_int(os.path.join(path, "temp1_input"))
                busy = _read_int(os.path.join(path, "gpu_busy_percent"))
                used = _read_int(os.path.join(path, "mem_info_vram_used"))
                total = _read_int(os.path.join(path, "mem_info_vram_total"))
                gpu_name = _read_text("/sys/class/drm/card0/device/product_name") or "AMD Radeon"
                if temp is not None:
                    return _GpuInfo(
                        gpu_name,
                        round(temp / 1000.0, 1),
                        float(busy) if busy is not None else None,
                        round(used / 1048576) if used is not None else None,
                        round(total / 1048576) if total is not None else None,
                    )
        return None

    def _read_gpu_once(self) -> Optional[_GpuInfo]:
        gpu = self._nvidia()
        if gpu is None:
            gpu = self._amd_gpu()
        self._gpu_cache = gpu
        self._gpu_cache_at = time.monotonic()
        return gpu

    def _gpu(self, max_age: float = 2.0) -> Optional[_GpuInfo]:
        if self._gpu_cache is None or time.monotonic() - self._gpu_cache_at > max_age:
            self._read_gpu_once()
        return self._gpu_cache

    def read(self) -> dict:
        cpu_temp, cpu_label = _cpu_temp()
        cpu_load = self._cpu_load.sample()
        gpu = self._gpu()
        return {
            "cpu_temp_c": cpu_temp,
            "cpu_label": cpu_label,
            "cpu_load": cpu_load,
            "cpu_name": self._cpu_name(),
            "gpu_name": gpu.name if gpu else None,
            "gpu_temp_c": gpu.temp_c if gpu else None,
            "gpu_load": gpu.load if gpu else None,
            "gpu_mem_used_mb": gpu.mem_used_mb if gpu else None,
            "gpu_mem_total_mb": gpu.mem_total_mb if gpu else None,
            "nvme_temp_c": _nvme_temp(),
            "mem_used_pct": _memory_percent(),
        }

    @staticmethod
    def _cpu_name() -> Optional[str]:
        text = _read_text("/proc/cpuinfo") or ""
        for line in text.splitlines():
            if line.lower().startswith("model name"):
                return line.split(":", 1)[1].strip()
        return None
