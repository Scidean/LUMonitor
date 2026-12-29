"""Constants and presets for LUMonitor."""

from __future__ import annotations

APP_NAME = "LUMonitor"
APP_ID = "lumonitor"
VERSION = "1.0.0"

VENDOR_ID = 0x1E71
PRODUCT_ID = 0x3008  # legacy default: Kraken Z53 / Z63 / Z73

DEVICE_MODEL = "Kraken Z63"
DEVICE_FAMILY = "NZXT Kraken Z (Z53 / Z63 / Z73)"
LCD_RESOLUTION = (320, 320)
BULK_BUFFER_SIZE = 512
LCD_TOTAL_MEMORY_KIB = 24320
LCD_MAX_GIF_BYTES = 24_320_000

# ---------------------------------------------------------------------------
# Supported NZXT Kraken LCD families
# ---------------------------------------------------------------------------
# Each profile describes the panel geometry, LCD transport and cooling-curve
# wire format used by the device.  "lcd_mode" values:
#   buckets      - 16 memory buckets, raw RGBX + firmware GIF (Z3 family)
#   stream_rgb565 - bucket-free RGB565BE frames (Kraken 2023 / Plus)
#   stream_rgb888 - bucket-free BGR888 frames (Kraken Elite 2023 fw2+)
#   stream_q565  - bucket-free compressed Q565 frames (Kraken Elite 2024)
DEVICE_PROFILES = {
    0x3008: {
        "pid": 0x3008,
        "key": "z3",
        "model": "Kraken Z (Z53 / Z63 / Z73)",
        "short_model": "Kraken Z",
        "family": "NZXT Kraken Z Series",
        "resolution": (320, 320),
        "shape": "circle",
        "screen_mm": 60.0,
        "screen_in": 2.36,
        "screen_shape_name": "round",
        "bulk_chunk": 512,
        "lcd_mode": "buckets",
        "lcd_format": 0x02,
        "supports_gif": True,
        "curve_style": "z3",
        "verified": True,
    },
    0x300C: {
        "pid": 0x300C,
        "key": "elite_2023",
        "model": "Kraken Elite (2023)",
        "short_model": "Kraken Elite 2023",
        "family": "NZXT Kraken Elite (2023)",
        "resolution": (640, 640),
        "shape": "circle",
        "screen_mm": 60.0,
        "screen_in": 2.36,
        "screen_shape_name": "round",
        "bulk_chunk": 2 * 1024 * 1024,
        "lcd_mode": "stream_rgb888",
        "lcd_format": 0x09,
        "supports_gif": False,
        "curve_style": "2023",
        "verified": False,
    },
    0x300E: {
        "pid": 0x300E,
        "key": "kraken_2023",
        "model": "Kraken (2023)",
        "short_model": "Kraken 2023",
        "family": "NZXT Kraken (2023)",
        "resolution": (240, 240),
        "shape": "square",
        "screen_mm": 39.1,
        "screen_in": 1.54,
        "screen_shape_name": "square",
        "bulk_chunk": 2 * 1024 * 1024,
        "lcd_mode": "stream_rgb565",
        "lcd_format": 0x06,
        "supports_gif": False,
        "curve_style": "2023",
        "verified": False,
    },
    0x3012: {
        "pid": 0x3012,
        "key": "elite_2024",
        "model": "Kraken Elite (2024)",
        "short_model": "Kraken Elite 2024",
        "family": "NZXT Kraken Elite (2024)",
        "resolution": (640, 640),
        "shape": "circle",
        "screen_mm": 69.0,
        "screen_in": 2.72,
        "screen_shape_name": "round",
        "bulk_chunk": 2 * 1024 * 1024,
        "lcd_mode": "stream_q565",
        "lcd_format": 0x08,
        "supports_gif": False,
        "curve_style": "2023",
        "verified": True,
    },
    0x3014: {
        "pid": 0x3014,
        "key": "plus_2024",
        "model": "Kraken Plus (2025)",
        "short_model": "Kraken Plus 2025",
        "family": "NZXT Kraken Plus (2025)",
        "resolution": (240, 240),
        "shape": "square",
        "screen_mm": 39.1,
        "screen_in": 1.54,
        "screen_shape_name": "square",
        "bulk_chunk": 2 * 1024 * 1024,
        "lcd_mode": "stream_rgb565",
        "lcd_format": 0x06,
        "supports_gif": False,
        "curve_style": "2023",
        "verified": False,
    },
}
SUPPORTED_PRODUCT_IDS = tuple(DEVICE_PROFILES.keys())


def profile_for_pid(pid: int) -> dict:
    """Return a copy of the device profile for a USB product id."""
    profile = DEVICE_PROFILES.get(int(pid)) or DEVICE_PROFILES[PRODUCT_ID]
    out = dict(profile)
    out["resolution"] = tuple(out["resolution"])
    out["screen_label"] = (
        f'{out["screen_in"]:.2f}" {out["screen_shape_name"]} · {out["screen_mm"]:.0f} mm'
        if float(out["screen_mm"]).is_integer()
        else f'{out["screen_in"]:.2f}" {out["screen_shape_name"]} · {out["screen_mm"]:.1f} mm'
    )
    return out

CRITICAL_TEMP_C = 59
CURVE_MIN_TEMP_C = 20
CURVE_POINT_COUNT = 40  # 20..59 C inclusive
MAX_CURVE_POINTS = 10
MAX_USER_TEMP_C = 58

PUMP_MIN_DUTY = 20
FAN_MIN_DUTY = 0

CHANNELS = {
    "pump": {
        "id": [0x01, 0x00, 0x00],
        "min_duty": PUMP_MIN_DUTY,
        "max_duty": 100,
        "label": "Pump",
    },
    "fan": {
        "id": [0x02, 0x00, 0x00],
        "min_duty": FAN_MIN_DUTY,
        "max_duty": 100,
        "label": "Fans",
    },
}

# Temperature -> duty curves for liquid temperature. The last stretch up to
# 59 C / 100 % is implicit and enforced by the backend.
PRESETS: dict[str, dict[str, dict]] = {
    "pump": {
        "silent": {
            "name": "Silent",
            "description": "Barely audible at idle, ramps up under load.",
            "points": [[20, 25], [30, 32], [35, 42], [40, 55], [45, 75], [50, 100]],
        },
        "balanced": {
            "name": "Balanced",
            "description": "Quiet everyday running with headroom to spare.",
            "points": [[20, 35], [30, 45], [35, 55], [40, 70], [45, 85], [50, 100]],
        },
        "performance": {
            "name": "Performance",
            "description": "Stronger flow for sustained workloads.",
            "points": [[20, 55], [30, 65], [35, 75], [40, 85], [45, 98], [50, 100]],
        },
    },
    "fan": {
        "silent": {
            "name": "Silent",
            "description": "Low airflow at idle, ramps up under load.",
            "points": [[20, 15], [30, 20], [35, 30], [40, 45], [45, 65], [50, 100]],
        },
        "balanced": {
            "name": "Balanced",
            "description": "A good mix of acoustics and cooling.",
            "points": [[20, 30], [30, 40], [35, 50], [40, 65], [45, 82], [50, 100]],
        },
        "performance": {
            "name": "Performance",
            "description": "Maximum airflow for heavy loads.",
            "points": [[20, 50], [30, 60], [35, 70], [40, 85], [45, 100], [50, 100]],
        },
    },
}

LIVE_TEMPLATES = [
    {
        "id": "thermal",
        "name": "Thermal",
        "description": "Focused liquid temperature ring",
    },
    {
        "id": "aurora",
        "name": "Aurora",
        "description": "Glass dashboard over northern lights",
    },
    {
        "id": "stack",
        "name": "Sensor Stack",
        "description": "Every vital, stacked for a quick glance",
    },
    {
        "id": "pulse",
        "name": "Pulse",
        "description": "Bold readout with pump and fan cards",
    },
]

ACCENTS = [
    {"id": "cyan", "name": "Cyan", "hex": "#22d3ee"},
    {"id": "violet", "name": "Violet", "hex": "#8b5cf6"},
    {"id": "emerald", "name": "Emerald", "hex": "#34d399"},
    {"id": "amber", "name": "Amber", "hex": "#f59e0b"},
    {"id": "rose", "name": "Rose", "hex": "#fb7185"},
    {"id": "ice", "name": "Ice", "hex": "#e2e8f0"},
]
DEFAULT_ACCENT = "#22d3ee"
REFRESH_INTERVALS = [3, 5, 10, 30]
DEFAULT_REFRESH_INTERVAL = 3

LIBRARY = [
    {
        "id": "aurora",
        "name": "Aurora Veil",
        "description": "Flowing polar light",
    },
    {
        "id": "solar",
        "name": "Solar Flare",
        "description": "Warm horizon glow",
    },
    {
        "id": "abyss",
        "name": "Abyss",
        "description": "Deep sea rings",
    },
    {
        "id": "orchid",
        "name": "Orchid Haze",
        "description": "Soft violet bloom",
    },
    {
        "id": "glacier",
        "name": "Glacier",
        "description": "Layered alpine peaks",
    },
    {
        "id": "graphite",
        "name": "Graphite",
        "description": "Precision diagonal weave",
    },
]

# Temperature thresholds (C) used for labels in the UI and LCD templates.
TEMP_OPTIMAL_C = 40.0
TEMP_WARM_C = 50.0
TEMP_HOT_C = 59.0

# ---------------------------------------------------------------------------
# Custom widget builder
# ---------------------------------------------------------------------------

CUSTOM_SENSORS = [
    {"id": "liquid_temp", "name": "Liquid temperature", "short": "Liquid temp", "unit_kind": "temp", "decimals": 1, "default_min": 15, "default_max": 60},
    {"id": "cpu_temp", "name": "CPU temperature", "short": "CPU temp", "unit_kind": "temp", "decimals": 0, "default_min": 20, "default_max": 100},
    {"id": "gpu_temp", "name": "GPU temperature", "short": "GPU temp", "unit_kind": "temp", "decimals": 0, "default_min": 20, "default_max": 100},
    {"id": "nvme_temp", "name": "NVMe temperature", "short": "NVMe temp", "unit_kind": "temp", "decimals": 0, "default_min": 20, "default_max": 90},
    {"id": "pump_rpm", "name": "Pump speed", "short": "Pump RPM", "unit_kind": "rpm", "decimals": 0, "default_min": 0, "default_max": 2800},
    {"id": "fan_rpm", "name": "Fan speed", "short": "Fan RPM", "unit_kind": "rpm", "decimals": 0, "default_min": 0, "default_max": 2000},
    {"id": "pump_duty", "name": "Pump duty", "short": "Pump duty", "unit_kind": "percent", "decimals": 0, "default_min": 0, "default_max": 100},
    {"id": "fan_duty", "name": "Fan duty", "short": "Fan duty", "unit_kind": "percent", "decimals": 0, "default_min": 0, "default_max": 100},
    {"id": "cpu_load", "name": "CPU load", "short": "CPU load", "unit_kind": "percent", "decimals": 0, "default_min": 0, "default_max": 100},
    {"id": "gpu_load", "name": "GPU load", "short": "GPU load", "unit_kind": "percent", "decimals": 0, "default_min": 0, "default_max": 100},
    {"id": "mem_used", "name": "Memory used", "short": "Memory", "unit_kind": "percent", "decimals": 0, "default_min": 0, "default_max": 100},
    {"id": "time", "name": "Clock (24-hour)", "short": "Clock", "unit_kind": "none", "decimals": 0, "default_min": 0, "default_max": 1},
]

WIDGET_BACKGROUNDS = [
    {"id": "obsidian", "name": "Obsidian", "top": "#070a13", "bottom": "#0b111f"},
    {"id": "ocean", "name": "Deep Ocean", "top": "#040c18", "bottom": "#05202b"},
    {"id": "violet", "name": "Violet Dusk", "top": "#0c091c", "bottom": "#17102d"},
    {"id": "carbon", "name": "Carbon", "top": "#0a0b0f", "bottom": "#16181f"},
    {"id": "ember", "name": "Ember", "top": "#12090b", "bottom": "#221015"},
    {"id": "forest", "name": "Forest", "top": "#06100d", "bottom": "#0a1f18"},
]

MAX_WIDGET_ELEMENTS = 28
MAX_WIDGETS = 60
