"""Validation and Pillow rendering for user-composed LCD widgets.

A custom widget layout is a small JSON document:

    {
      "background": "obsidian" | "custom",
      "backgroundStyle": "solid" | "gradient" | "glow",
      "backgroundColor": "#0b111f",
      "backgroundBright": "#1f3b66",
      "backgroundImage": {"filename": "...", "kind": "image"|"gif", "dim": 0.35},
      "elements": [ {...}, ... ]
    }

Elements are drawn in order (first = bottom layer).  Each element has an
``id`` and a ``type`` (panel, ring, bar, text or metric) plus type-specific
properties.  Coordinates always live in a 320x320 logical space and ``x``/``y``
refer to the centre of the element.  The renderer scales that logical canvas to
the panel's native resolution (320x320, 240x240 or 640x640).

Built-in live templates can also be materialised as editable layouts through
``template_layout`` so users can use them as starting points.
"""

from __future__ import annotations

import datetime
import math
import re
import threading
from pathlib import Path
from typing import Any, Optional

from . import fonts as font_registry
from .constants import (
    CUSTOM_SENSORS,
    DEFAULT_ACCENT,
    LCD_RESOLUTION,
    MAX_WIDGET_ELEMENTS,
    WIDGET_BACKGROUNDS,
)

SENSOR_BY_ID = {item["id"]: item for item in CUSTOM_SENSORS}
BACKGROUND_BY_ID = {item["id"]: item for item in WIDGET_BACKGROUNDS}
BACKGROUND_STYLES = ("solid", "gradient", "glow")
ELEMENT_TYPES = ("panel", "ring", "bar", "text", "metric")
WEIGHTS = ("regular", "medium", "bold", "light")

_HEX_RE = re.compile(r"^#?([0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")
_ID_RE = re.compile(r"[^A-Za-z0-9_-]+")
_BG_FILE_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}\.(png|jpe?g|webp|gif)$", re.IGNORECASE)

_BG_CACHE_LOCK = threading.Lock()
_BG_CACHE: dict[tuple[str, int, int], tuple[list[Any], list[float]]] = {}
_BG_CACHE_LIMIT = 4
_BG_FRAME_LIMIT = 72


def normalize_color(value: Any, default: str) -> str:
    if not isinstance(value, str):
        return default
    match = _HEX_RE.match(value.strip())
    if not match:
        return default
    text = match.group(1).lower()
    if len(text) == 3:
        text = "".join(ch * 2 for ch in text)
    return "#" + text


def clean_text(value: Any, default: str = "", max_len: int = 64) -> str:
    if value is None:
        return default
    text = str(value)
    text = "".join(ch for ch in text if ch.isprintable() or ch == " ")
    text = " ".join(text.replace("\n", " ").replace("\r", " ").split())
    return text[:max_len]


def _num(value: Any, default: float, low: float, high: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        number = float(default)
    if number != number:  # NaN
        number = float(default)
    return round(max(low, min(high, number)), 1)


def _int(value: Any, default: int, low: int, high: int) -> int:
    try:
        number = int(round(float(value)))
    except (TypeError, ValueError):
        number = int(default)
    return max(low, min(high, number))


def _bool(value: Any, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return default


def _font(value: Any, default: str = font_registry.DEFAULT_FONT_ID) -> str:
    return font_registry.normalize_font_id(value, default)


def _sensor(value: Any, default: str = "liquid_temp") -> str:
    return value if value in SENSOR_BY_ID else default


def _bounds(raw: dict, sensor_id: str) -> tuple[float, float]:
    sensor = SENSOR_BY_ID[sensor_id]
    low = _num(raw.get("min"), sensor["default_min"], -10000, 100000)
    high = _num(raw.get("max"), sensor["default_max"], -10000, 100000)
    if high <= low:
        low = float(sensor["default_min"])
        high = float(sensor["default_max"])
        if high <= low:
            high = low + 1.0
    return low, high


def normalize_background_image(raw: Any) -> Optional[dict]:
    if not isinstance(raw, dict):
        return None
    filename = str(raw.get("filename") or "").strip()
    match = _BG_FILE_RE.match(filename)
    if not match:
        return None
    ext = match.group(1).lower()
    kind = "gif" if ext == "gif" else "image"
    try:
        dim = float(raw.get("dim", 0.35))
    except (TypeError, ValueError):
        dim = 0.35
    if dim != dim:
        dim = 0.35
    dim = round(max(0.0, min(0.9, dim)), 2)
    return {
        "filename": filename,
        "kind": kind,
        "name": clean_text(raw.get("name"), "Background image", 64) or "Background image",
        "dim": dim,
    }


def normalize_element(raw: Any, fallback_id: str, canvas_w: float = 320.0, canvas_h: float = 320.0) -> Optional[dict]:
    if not isinstance(raw, dict):
        return None
    kind = raw.get("type")
    if kind not in ELEMENT_TYPES:
        return None
    eid = _ID_RE.sub("", str(raw.get("id") or ""))[:40] or fallback_id
    base = {
        "id": eid,
        "type": kind,
        "x": _num(raw.get("x"), round(canvas_w / 2, 1), 0, canvas_w),
        "y": _num(raw.get("y"), round(canvas_h / 2, 1), 0, canvas_h),
    }
    if kind == "panel":
        base.update(
            width=_num(raw.get("width"), 220, 12, 320),
            height=_num(raw.get("height"), 90, 12, 320),
            radius=_num(raw.get("radius"), 16, 0, 80),
            fill=normalize_color(raw.get("fill"), "#0b1322"),
            fillOpacity=_num(raw.get("fillOpacity"), 0.72, 0, 1),
            border=normalize_color(raw.get("border"), "#ffffff"),
            borderOpacity=_num(raw.get("borderOpacity"), 0.14, 0, 1),
            borderWidth=_num(raw.get("borderWidth"), 1, 0, 6),
        )
    elif kind == "ring":
        sensor_id = _sensor(raw.get("sensor"), "liquid_temp")
        low, high = _bounds(raw, sensor_id)
        base.update(
            sensor=sensor_id,
            radius=_num(raw.get("radius"), 96, 12, 156),
            thickness=_num(raw.get("thickness"), 10, 2, 28),
            min=low,
            max=high,
            colorMode="custom" if raw.get("colorMode") == "custom" else "accent",
            color=normalize_color(raw.get("color"), "#22d3ee"),
            showTrack=_bool(raw.get("showTrack"), True),
        )
    elif kind == "bar":
        sensor_id = _sensor(raw.get("sensor"), "liquid_temp")
        low, high = _bounds(raw, sensor_id)
        base.update(
            sensor=sensor_id,
            width=_num(raw.get("width"), 190, 20, 300),
            height=_num(raw.get("height"), 6, 2, 28),
            min=low,
            max=high,
            colorMode="custom" if raw.get("colorMode") == "custom" else "accent",
            color=normalize_color(raw.get("color"), "#22d3ee"),
            label=clean_text(raw.get("label"), "COOLANT", 28),
            showLabel=_bool(raw.get("showLabel"), True),
            showValue=_bool(raw.get("showValue"), False),
            font=_font(raw.get("font")),
            labelFont=_font(raw.get("labelFont")),
        )
    elif kind == "text":
        base.update(
            text=clean_text(raw.get("text"), "TEXT", 64),
            size=_num(raw.get("size"), 16, 8, 120),
            color=normalize_color(raw.get("color"), "#eef2fa"),
            weight=raw.get("weight") if raw.get("weight") in WEIGHTS else "bold",
            tracking=_num(raw.get("tracking"), 1.2, 0, 8),
            font=_font(raw.get("font")),
        )
    else:  # metric
        sensor_id = _sensor(raw.get("sensor"), "liquid_temp")
        sensor = SENSOR_BY_ID[sensor_id]
        base.update(
            sensor=sensor_id,
            label=clean_text(raw.get("label"), sensor["short"].upper(), 28),
            showLabel=_bool(raw.get("showLabel"), True),
            labelSize=_num(raw.get("labelSize"), 11, 7, 30),
            labelColor=normalize_color(raw.get("labelColor"), "#93a1b9"),
            size=_num(raw.get("size"), 60, 8, 150),
            color=normalize_color(raw.get("color"), "#f4f7fc"),
            weight=raw.get("weight") if raw.get("weight") in WEIGHTS else "bold",
            decimals=_int(raw.get("decimals"), sensor["decimals"], 0, 2),
            showUnit=_bool(raw.get("showUnit"), True),
            prefix=clean_text(raw.get("prefix"), "", 8),
            suffix=clean_text(raw.get("suffix"), "", 8),
            font=_font(raw.get("font")),
            labelFont=_font(raw.get("labelFont")),
        )
    return base


def normalize_layout(layout: Any, canvas: Optional[tuple[float, float]] = None) -> dict:
    """Validate and sanitize a custom widget layout.

    ``canvas`` is the logical (width, height) of the widget canvas; it defaults
    to 320x320 for square panels (rectangular screens use e.g. 320x240).
    """
    if not isinstance(layout, dict):
        layout = {}
    if canvas is not None:
        try:
            canvas_w, canvas_h = max(16.0, float(canvas[0])), max(16.0, float(canvas[1]))
        except (TypeError, ValueError, IndexError):
            canvas_w, canvas_h = 320.0, 320.0
    else:
        canvas_w, canvas_h = 320.0, 320.0
    background = layout.get("background")
    if background != "custom" and background not in BACKGROUND_BY_ID:
        background = "obsidian"
    style = layout.get("backgroundStyle")
    if style not in BACKGROUND_STYLES:
        style = "gradient"
    background_color = normalize_color(layout.get("backgroundColor"), "#0b111f")
    background_bright = normalize_color(layout.get("backgroundBright"), "#1f3b66")
    background_image = normalize_background_image(layout.get("backgroundImage"))
    raw_elements = layout.get("elements")
    if not isinstance(raw_elements, list):
        raw_elements = []
    elements: list[dict] = []
    seen: set[str] = set()
    for index, raw in enumerate(raw_elements[:MAX_WIDGET_ELEMENTS]):
        element = normalize_element(raw, f"el-{index + 1}", canvas_w, canvas_h)
        if element is None:
            continue
        eid = element["id"]
        suffix = 2
        while eid in seen:
            eid = f"{element['id'][:34]}-{suffix}"
            suffix += 1
        element["id"] = eid
        seen.add(eid)
        elements.append(element)
    return {
        "background": background,
        "backgroundStyle": style,
        "backgroundColor": background_color,
        "backgroundBright": background_bright,
        "backgroundImage": background_image,
        "elements": elements,
    }


def starter_layout(accent: str = DEFAULT_ACCENT, device_label: str = "LUMonitor") -> dict:
    """A friendly layout used when creating a new widget from scratch."""
    accent = normalize_color(accent, DEFAULT_ACCENT)
    label = (clean_text(device_label, "LUMonitor", 28) or "LUMonitor").upper()
    return normalize_layout(
        {
            "background": "obsidian",
            "elements": [
                {"id": "ring", "type": "ring", "sensor": "liquid_temp", "x": 160, "y": 142, "radius": 96, "thickness": 10, "min": 15, "max": 60, "colorMode": "accent", "showTrack": True},
                {"id": "brand", "type": "text", "text": label, "x": 160, "y": 50, "size": 11, "weight": "bold", "color": "#e3eaf6", "tracking": 1.7, "font": "noto-sans"},
                {"id": "temp-label", "type": "text", "text": "LIQUID TEMP · °C", "x": 160, "y": 96, "size": 10, "weight": "medium", "color": accent, "tracking": 1.4, "font": "noto-sans"},
                {"id": "temp", "type": "metric", "sensor": "liquid_temp", "label": "", "showLabel": False, "x": 160, "y": 142, "size": 78, "color": "#f4f7fc", "showUnit": False, "decimals": 1, "font": "noto-sans", "labelFont": "noto-sans"},
                {"id": "cpu", "type": "metric", "sensor": "cpu_temp", "label": "CPU", "showLabel": True, "labelSize": 9, "labelColor": "#8493ac", "x": 108, "y": 252, "size": 21, "color": "#f4f7fc", "showUnit": True, "decimals": 0, "font": "noto-sans", "labelFont": "noto-sans"},
                {"id": "gpu", "type": "metric", "sensor": "gpu_temp", "label": "GPU", "showLabel": True, "labelSize": 9, "labelColor": "#8493ac", "x": 212, "y": 252, "size": 21, "color": "#f4f7fc", "showUnit": True, "decimals": 0, "font": "noto-sans", "labelFont": "noto-sans"},
            ],
        }
    )


def _landscape_template_layout(template_id: str, accent: str, label: str, sym: str,
                              cold: float, hot: float, canvas: tuple[int, int]) -> dict:
    """Built-in template equivalents composed for a 320x240 (4:3) panel."""
    if template_id == "thermal":
        elements = [
            {"id": "ring", "type": "ring", "sensor": "liquid_temp", "x": 92, "y": 120, "radius": 78, "thickness": 9, "min": 15, "max": 60, "colorMode": "accent", "showTrack": True},
            {"id": "brand", "type": "text", "text": label, "x": 224, "y": 26, "size": 10, "weight": "bold", "color": "#e3eaf6", "tracking": 1.4, "font": "noto-sans"},
            {"id": "temp-label", "type": "text", "text": f"LIQUID TEMP · {sym}", "x": 224, "y": 48, "size": 10, "weight": "medium", "color": "#aab9cf", "tracking": 1.2, "font": "noto-sans"},
            {"id": "temp", "type": "metric", "sensor": "liquid_temp", "label": "", "showLabel": False, "x": 224, "y": 92, "size": 52, "color": "#ffffff", "showUnit": False, "decimals": 1, "font": "noto-sans", "labelFont": "noto-sans"},
            {"id": "pump", "type": "metric", "sensor": "pump_rpm", "label": "PUMP", "showLabel": True, "labelSize": 8.5, "labelColor": "#7f90a8", "x": 182, "y": 152, "size": 12, "color": "#f4f7fc", "showUnit": True, "decimals": 0, "font": "noto-sans", "labelFont": "noto-sans"},
            {"id": "fan", "type": "metric", "sensor": "fan_rpm", "label": "FAN", "showLabel": True, "labelSize": 8.5, "labelColor": "#7f90a8", "x": 266, "y": 152, "size": 12, "color": "#f4f7fc", "showUnit": True, "decimals": 0, "font": "noto-sans", "labelFont": "noto-sans"},
            {"id": "cpu", "type": "metric", "sensor": "cpu_temp", "label": "CPU", "showLabel": True, "labelSize": 8.5, "labelColor": "#7f90a8", "x": 224, "y": 202, "size": 13, "color": "#f4f7fc", "showUnit": True, "decimals": 0, "font": "noto-sans", "labelFont": "noto-sans"},
        ]
        return normalize_layout({"background": "obsidian", "elements": elements}, canvas=canvas)

    if template_id == "aurora":
        elements = [
            {"id": "cpu-chip", "type": "panel", "x": 102, "y": 196, "width": 92, "height": 44, "radius": 13, "fill": "#070d1a", "fillOpacity": 0.74, "border": "#ffffff", "borderOpacity": 0.16, "borderWidth": 1},
            {"id": "gpu-chip", "type": "panel", "x": 218, "y": 196, "width": 92, "height": 44, "radius": 13, "fill": "#070d1a", "fillOpacity": 0.74, "border": "#ffffff", "borderOpacity": 0.16, "borderWidth": 1},
            {"id": "brand", "type": "text", "text": label, "x": 160, "y": 26, "size": 11.5, "weight": "bold", "color": "#eef4fd", "tracking": 1.6, "font": "noto-sans"},
            {"id": "temp-label", "type": "text", "text": "LIQUID TEMPERATURE", "x": 160, "y": 54, "size": 10.5, "weight": "medium", "color": accent, "tracking": 1.5, "font": "noto-sans"},
            {"id": "temp", "type": "metric", "sensor": "liquid_temp", "label": "", "showLabel": False, "x": 160, "y": 100, "size": 48, "color": "#ffffff", "showUnit": True, "decimals": 1, "font": "noto-sans", "labelFont": "noto-sans"},
            {"id": "pump", "type": "metric", "sensor": "pump_rpm", "label": "", "showLabel": False, "x": 160, "y": 136, "size": 11, "color": "#b2c4d6", "weight": "regular", "showUnit": True, "decimals": 0, "font": "noto-sans", "labelFont": "noto-sans"},
            {"id": "cpu", "type": "metric", "sensor": "cpu_temp", "label": "CPU", "showLabel": True, "labelSize": 8.5, "labelColor": "#96a6bf", "x": 102, "y": 200, "size": 16, "color": "#ffffff", "showUnit": True, "decimals": 0, "font": "noto-sans", "labelFont": "noto-sans"},
            {"id": "gpu", "type": "metric", "sensor": "gpu_temp", "label": "GPU", "showLabel": True, "labelSize": 8.5, "labelColor": "#96a6bf", "x": 218, "y": 200, "size": 16, "color": "#ffffff", "showUnit": True, "decimals": 0, "font": "noto-sans", "labelFont": "noto-sans"},
        ]
        return normalize_layout(
            {
                "background": "custom",
                "backgroundStyle": "gradient",
                "backgroundColor": "#040816",
                "backgroundBright": "#0a1a28",
                "elements": elements,
            },
            canvas=canvas,
        )

    if template_id == "stack":
        elements = [
            {"id": "liquid-card", "type": "panel", "x": 160, "y": 98, "width": 252, "height": 62, "radius": 15, "fill": accent, "fillOpacity": 0.14, "border": accent, "borderOpacity": 0.5, "borderWidth": 1},
            {"id": "title", "type": "text", "text": "SYSTEM MONITOR", "x": 160, "y": 22, "size": 11.5, "weight": "bold", "color": "#eef4fc", "tracking": 1.4, "font": "noto-sans"},
            {"id": "clock", "type": "metric", "sensor": "time", "label": "", "showLabel": False, "x": 160, "y": 40, "size": 9.5, "color": "#8a9ab2", "weight": "medium", "showUnit": False, "decimals": 0, "font": "noto-sans", "labelFont": "noto-sans"},
            {"id": "liquid-label", "type": "text", "text": "LIQUID TEMP", "x": 76, "y": 86, "size": 9.5, "weight": "medium", "color": accent, "tracking": 1.2, "font": "noto-sans"},
            {"id": "liquid-sub", "type": "text", "text": f"COOLANT · {sym}", "x": 76, "y": 104, "size": 9, "weight": "regular", "color": "#aabcce", "tracking": 0.8, "font": "noto-sans"},
            {"id": "temp", "type": "metric", "sensor": "liquid_temp", "label": "", "showLabel": False, "x": 238, "y": 98, "size": 28, "color": "#ffffff", "showUnit": True, "decimals": 1, "font": "noto-sans", "labelFont": "noto-sans"},
            {"id": "cpu-label", "type": "text", "text": "CPU", "x": 60, "y": 148, "size": 11, "weight": "medium", "color": "#e0e8f5", "tracking": 0.8, "font": "noto-sans"},
            {"id": "cpu-val", "type": "metric", "sensor": "cpu_temp", "label": "", "showLabel": False, "x": 252, "y": 148, "size": 17, "color": "#ffffff", "showUnit": True, "decimals": 0, "font": "noto-sans", "labelFont": "noto-sans"},
            {"id": "gpu-label", "type": "text", "text": "GPU", "x": 60, "y": 172, "size": 11, "weight": "medium", "color": "#e0e8f5", "tracking": 0.8, "font": "noto-sans"},
            {"id": "gpu-val", "type": "metric", "sensor": "gpu_temp", "label": "", "showLabel": False, "x": 252, "y": 172, "size": 17, "color": "#ffffff", "showUnit": True, "decimals": 0, "font": "noto-sans", "labelFont": "noto-sans"},
            {"id": "pump-label", "type": "text", "text": "PUMP", "x": 64, "y": 196, "size": 11, "weight": "medium", "color": "#e0e8f5", "tracking": 0.8, "font": "noto-sans"},
            {"id": "pump-val", "type": "metric", "sensor": "pump_duty", "label": "", "showLabel": False, "x": 252, "y": 196, "size": 16, "color": "#ffffff", "showUnit": True, "decimals": 0, "font": "noto-sans", "labelFont": "noto-sans"},
            {"id": "fan-label", "type": "text", "text": "FAN", "x": 60, "y": 220, "size": 11, "weight": "medium", "color": "#e0e8f5", "tracking": 0.8, "font": "noto-sans"},
            {"id": "fan-val", "type": "metric", "sensor": "fan_duty", "label": "", "showLabel": False, "x": 252, "y": 220, "size": 16, "color": "#ffffff", "showUnit": True, "decimals": 0, "font": "noto-sans", "labelFont": "noto-sans"},
        ]
        return normalize_layout({"background": "obsidian", "elements": elements}, canvas=canvas)

    # pulse
    elements = [
        {"id": "pump-card", "type": "panel", "x": 112, "y": 203, "width": 92, "height": 40, "radius": 12, "fill": "#131829", "fillOpacity": 0.84, "border": "#ffffff", "borderOpacity": 0.14, "borderWidth": 1},
        {"id": "fan-card", "type": "panel", "x": 208, "y": 203, "width": 92, "height": 40, "radius": 12, "fill": "#131829", "fillOpacity": 0.84, "border": "#ffffff", "borderOpacity": 0.14, "borderWidth": 1},
        {"id": "chip", "type": "panel", "x": 104, "y": 32, "width": 100, "height": 24, "radius": 12, "fill": accent, "fillOpacity": 0.96, "border": accent, "borderOpacity": 1, "borderWidth": 0},
        {"id": "chip-label", "type": "text", "text": "LIQUID TEMP", "x": 104, "y": 32, "size": 9.5, "weight": "bold", "color": "#06121a", "tracking": 1.0, "font": "noto-sans"},
        {"id": "temp", "type": "metric", "sensor": "liquid_temp", "label": "", "showLabel": False, "x": 160, "y": 96, "size": 64, "color": "#ffffff", "showUnit": True, "decimals": 1, "font": "noto-sans", "labelFont": "noto-sans"},
        {"id": "coolant-bar", "type": "bar", "sensor": "liquid_temp", "x": 160, "y": 152, "width": 200, "height": 6, "min": 20, "max": 60, "colorMode": "accent", "label": "COOLANT", "showLabel": True, "showValue": False, "font": "noto-sans", "labelFont": "noto-sans"},
        {"id": "min-temp", "type": "text", "text": f"{cold:.0f}°", "x": 68, "y": 168, "size": 9.5, "weight": "medium", "color": "#8899b0", "tracking": 0.6, "font": "noto-sans"},
        {"id": "max-temp", "type": "text", "text": f"{hot:.0f}°", "x": 252, "y": 168, "size": 9.5, "weight": "medium", "color": "#8899b0", "tracking": 0.6, "font": "noto-sans"},
        {"id": "pump", "type": "metric", "sensor": "pump_rpm", "label": "PUMP", "showLabel": True, "labelSize": 8, "labelColor": "#92a4be", "x": 112, "y": 209, "size": 11, "color": "#ffffff", "showUnit": True, "decimals": 0, "font": "noto-sans", "labelFont": "noto-sans"},
        {"id": "fan", "type": "metric", "sensor": "fan_rpm", "label": "FANS", "showLabel": True, "labelSize": 8, "labelColor": "#92a4be", "x": 208, "y": 209, "size": 11, "color": "#ffffff", "showUnit": True, "decimals": 0, "font": "noto-sans", "labelFont": "noto-sans"},
    ]
    return normalize_layout(
        {
            "background": "custom",
            "backgroundStyle": "gradient",
            "backgroundColor": "#080910",
            "backgroundBright": "#0e0d1b",
            "elements": elements,
        },
        canvas=canvas,
    )


def template_layout(
    template_id: str,
    accent: str = DEFAULT_ACCENT,
    unit: str = "c",
    device_label: str = "LUMonitor",
    canvas: Optional[tuple[int, int]] = None,
) -> dict:
    """Return an editable custom layout approximating a built-in live template."""
    accent = normalize_color(accent, DEFAULT_ACCENT)
    unit = "f" if unit == "f" else "c"
    label = (clean_text(device_label, "LUMonitor", 28) or "LUMonitor").upper()
    sym = "°F" if unit == "f" else "°C"
    cold = 20.0 if unit == "c" else 68.0
    hot = 60.0 if unit == "c" else 140.0
    if canvas is not None:
        lw, lh = int(canvas[0]), int(canvas[1])
        if lw > lh:
            return _landscape_template_layout(template_id, accent, label, sym, cold, hot, (lw, lh))

    if template_id == "thermal":
        layout = starter_layout(accent, label)
        # Match the built-in Thermal template more closely: just a ring + readout + three stats.
        layout_elements = [
            {"id": "ring", "type": "ring", "sensor": "liquid_temp", "x": 160, "y": 142, "radius": 96, "thickness": 10, "min": 15, "max": 60, "colorMode": "accent", "showTrack": True},
            {"id": "brand", "type": "text", "text": label, "x": 160, "y": 48, "size": 10.5, "weight": "bold", "color": "#e3eaf6", "tracking": 1.6, "font": "noto-sans"},
            {"id": "temp-label", "type": "text", "text": f"LIQUID TEMP · {sym}", "x": 160, "y": 98, "size": 11, "weight": "medium", "color": "#aab9cf", "tracking": 1.3, "font": "noto-sans"},
            {"id": "temp", "type": "metric", "sensor": "liquid_temp", "label": "", "showLabel": False, "x": 160, "y": 142, "size": 80, "color": "#ffffff", "showUnit": False, "decimals": 1, "font": "noto-sans", "labelFont": "noto-sans"},
            {"id": "pump", "type": "metric", "sensor": "pump_rpm", "label": "PUMP", "showLabel": True, "labelSize": 9, "labelColor": "#7f90a8", "x": 86, "y": 262, "size": 14, "color": "#f4f7fc", "showUnit": True, "decimals": 0, "font": "noto-sans", "labelFont": "noto-sans"},
            {"id": "fan", "type": "metric", "sensor": "fan_rpm", "label": "FAN", "showLabel": True, "labelSize": 9, "labelColor": "#7f90a8", "x": 160, "y": 262, "size": 14, "color": "#f4f7fc", "showUnit": True, "decimals": 0, "font": "noto-sans", "labelFont": "noto-sans"},
            {"id": "cpu", "type": "metric", "sensor": "cpu_temp", "label": "CPU", "showLabel": True, "labelSize": 9, "labelColor": "#7f90a8", "x": 234, "y": 262, "size": 14, "color": "#f4f7fc", "showUnit": True, "decimals": 0, "font": "noto-sans", "labelFont": "noto-sans"},
        ]
        return normalize_layout({"background": "obsidian", "elements": layout_elements})

    if template_id == "aurora":
        elements = [
            {"id": "cpu-chip", "type": "panel", "x": 111, "y": 246, "width": 94, "height": 48, "radius": 14, "fill": "#070d1a", "fillOpacity": 0.74, "border": "#ffffff", "borderOpacity": 0.16, "borderWidth": 1},
            {"id": "gpu-chip", "type": "panel", "x": 209, "y": 246, "width": 94, "height": 48, "radius": 14, "fill": "#070d1a", "fillOpacity": 0.74, "border": "#ffffff", "borderOpacity": 0.16, "borderWidth": 1},
            {"id": "brand", "type": "text", "text": label, "x": 160, "y": 50, "size": 12, "weight": "bold", "color": "#eef4fd", "tracking": 1.7, "font": "noto-sans"},
            {"id": "temp-label", "type": "text", "text": "LIQUID TEMPERATURE", "x": 160, "y": 103, "size": 11, "weight": "medium", "color": accent, "tracking": 1.6, "font": "noto-sans"},
            {"id": "temp", "type": "metric", "sensor": "liquid_temp", "label": "", "showLabel": False, "x": 160, "y": 145, "size": 58, "color": "#ffffff", "showUnit": True, "decimals": 1, "font": "noto-sans", "labelFont": "noto-sans"},
            {"id": "pump", "type": "metric", "sensor": "pump_rpm", "label": "", "showLabel": False, "x": 160, "y": 188, "size": 12, "color": "#b2c4d6", "weight": "regular", "showUnit": True, "decimals": 0, "font": "noto-sans", "labelFont": "noto-sans"},
            {"id": "cpu", "type": "metric", "sensor": "cpu_temp", "label": "CPU", "showLabel": True, "labelSize": 9, "labelColor": "#96a6bf", "x": 102, "y": 252, "size": 18, "color": "#ffffff", "showUnit": True, "decimals": 0, "font": "noto-sans", "labelFont": "noto-sans"},
            {"id": "gpu", "type": "metric", "sensor": "gpu_temp", "label": "GPU", "showLabel": True, "labelSize": 9, "labelColor": "#96a6bf", "x": 200, "y": 252, "size": 18, "color": "#ffffff", "showUnit": True, "decimals": 0, "font": "noto-sans", "labelFont": "noto-sans"},
        ]
        return normalize_layout(
            {
                "background": "custom",
                "backgroundStyle": "gradient",
                "backgroundColor": "#040816",
                "backgroundBright": "#0a1a28",
                "elements": elements,
            }
        )

    if template_id == "stack":
        elements = [
            {"id": "liquid-card", "type": "panel", "x": 160, "y": 116, "width": 224, "height": 68, "radius": 16, "fill": accent, "fillOpacity": 0.14, "border": accent, "borderOpacity": 0.5, "borderWidth": 1},
            {"id": "title", "type": "text", "text": "SYSTEM MONITOR", "x": 160, "y": 46, "size": 12, "weight": "bold", "color": "#eef4fc", "tracking": 1.5, "font": "noto-sans"},
            {"id": "clock", "type": "metric", "sensor": "time", "label": "", "showLabel": False, "x": 160, "y": 65, "size": 10, "color": "#8a9ab2", "weight": "medium", "showUnit": False, "decimals": 0, "font": "noto-sans", "labelFont": "noto-sans"},
            {"id": "liquid-label", "type": "text", "text": "LIQUID TEMP", "x": 88, "y": 100, "size": 10, "weight": "medium", "color": accent, "tracking": 1.2, "font": "noto-sans"},
            {"id": "liquid-sub", "type": "text", "text": f"COOLANT · {sym}", "x": 88, "y": 120, "size": 9.5, "weight": "regular", "color": "#aabcce", "tracking": 0.8, "font": "noto-sans"},
            {"id": "temp", "type": "metric", "sensor": "liquid_temp", "label": "", "showLabel": False, "x": 226, "y": 114, "size": 30, "color": "#ffffff", "showUnit": True, "decimals": 1, "font": "noto-sans", "labelFont": "noto-sans"},
            {"id": "cpu-label", "type": "text", "text": "CPU", "x": 78, "y": 168, "size": 12, "weight": "medium", "color": "#e0e8f5", "tracking": 0.8, "font": "noto-sans"},
            {"id": "cpu-val", "type": "metric", "sensor": "cpu_temp", "label": "", "showLabel": False, "x": 232, "y": 168, "size": 20, "color": "#ffffff", "showUnit": True, "decimals": 0, "font": "noto-sans", "labelFont": "noto-sans"},
            {"id": "gpu-label", "type": "text", "text": "GPU", "x": 78, "y": 196, "size": 12, "weight": "medium", "color": "#e0e8f5", "tracking": 0.8, "font": "noto-sans"},
            {"id": "gpu-val", "type": "metric", "sensor": "gpu_temp", "label": "", "showLabel": False, "x": 232, "y": 196, "size": 20, "color": "#ffffff", "showUnit": True, "decimals": 0, "font": "noto-sans", "labelFont": "noto-sans"},
            {"id": "pump-label", "type": "text", "text": "PUMP", "x": 82, "y": 224, "size": 12, "weight": "medium", "color": "#e0e8f5", "tracking": 0.8, "font": "noto-sans"},
            {"id": "pump-val", "type": "metric", "sensor": "pump_duty", "label": "", "showLabel": False, "x": 232, "y": 224, "size": 19, "color": "#ffffff", "showUnit": True, "decimals": 0, "font": "noto-sans", "labelFont": "noto-sans"},
            {"id": "fan-label", "type": "text", "text": "FAN", "x": 78, "y": 252, "size": 12, "weight": "medium", "color": "#e0e8f5", "tracking": 0.8, "font": "noto-sans"},
            {"id": "fan-val", "type": "metric", "sensor": "fan_duty", "label": "", "showLabel": False, "x": 232, "y": 252, "size": 19, "color": "#ffffff", "showUnit": True, "decimals": 0, "font": "noto-sans", "labelFont": "noto-sans"},
        ]
        return normalize_layout({"background": "obsidian", "elements": elements})

    # pulse (and any unknown template falls back to pulse)
    elements = [
        {"id": "pump-card", "type": "panel", "x": 111, "y": 250, "width": 94, "height": 44, "radius": 13, "fill": "#131829", "fillOpacity": 0.84, "border": "#ffffff", "borderOpacity": 0.14, "borderWidth": 1},
        {"id": "fan-card", "type": "panel", "x": 209, "y": 250, "width": 94, "height": 44, "radius": 13, "fill": "#131829", "fillOpacity": 0.84, "border": "#ffffff", "borderOpacity": 0.14, "borderWidth": 1},
        {"id": "chip", "type": "panel", "x": 128, "y": 55, "width": 104, "height": 26, "radius": 13, "fill": accent, "fillOpacity": 0.96, "border": accent, "borderOpacity": 1, "borderWidth": 0},
        {"id": "chip-label", "type": "text", "text": "LIQUID TEMP", "x": 128, "y": 55, "size": 10, "weight": "bold", "color": "#06121a", "tracking": 1.05, "font": "noto-sans"},
        {"id": "temp", "type": "metric", "sensor": "liquid_temp", "label": "", "showLabel": False, "x": 160, "y": 142, "size": 88, "color": "#ffffff", "showUnit": True, "decimals": 1, "font": "noto-sans", "labelFont": "noto-sans"},
        {"id": "coolant-bar", "type": "bar", "sensor": "liquid_temp", "x": 160, "y": 197, "width": 196, "height": 6, "min": 20, "max": 60, "colorMode": "accent", "label": "COOLANT", "showLabel": True, "showValue": False, "font": "noto-sans", "labelFont": "noto-sans"},
        {"id": "min-temp", "type": "text", "text": f"{cold:.0f}°", "x": 72, "y": 212, "size": 10, "weight": "medium", "color": "#8899b0", "tracking": 0.6, "font": "noto-sans"},
        {"id": "max-temp", "type": "text", "text": f"{hot:.0f}°", "x": 248, "y": 212, "size": 10, "weight": "medium", "color": "#8899b0", "tracking": 0.6, "font": "noto-sans"},
        {"id": "pump", "type": "metric", "sensor": "pump_rpm", "label": "PUMP", "showLabel": True, "labelSize": 8.5, "labelColor": "#92a4be", "x": 111, "y": 256, "size": 12, "color": "#ffffff", "showUnit": True, "decimals": 0, "font": "noto-sans", "labelFont": "noto-sans"},
        {"id": "fan", "type": "metric", "sensor": "fan_rpm", "label": "FANS", "showLabel": True, "labelSize": 8.5, "labelColor": "#92a4be", "x": 209, "y": 256, "size": 12, "color": "#ffffff", "showUnit": True, "decimals": 0, "font": "noto-sans", "labelFont": "noto-sans"},
    ]
    return normalize_layout(
        {
            "background": "custom",
            "backgroundStyle": "gradient",
            "backgroundColor": "#080910",
            "backgroundBright": "#0e0d1b",
            "elements": elements,
        }
    )


# ---------------------------------------------------------------------------
# Sensor values and rendering
# ---------------------------------------------------------------------------


def sensor_raw(sensor_id: str, readings: Optional[dict], now=None) -> Optional[float]:
    if sensor_id == "time":
        return None
    r = readings or {}
    key = {
        "liquid_temp": "liquid_temp_c",
        "cpu_temp": "cpu_temp_c",
        "gpu_temp": "gpu_temp_c",
        "nvme_temp": "nvme_temp_c",
    }.get(sensor_id, sensor_id)
    value = r.get(key)
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def format_sensor_value(
    sensor_id: str,
    raw: Optional[float],
    unit: str,
    decimals: int,
    show_unit: bool,
    readings: Optional[dict] = None,
    now=None,
) -> str:
    from .renderer import convert_temp, fmt_temp

    sensor = SENSOR_BY_ID[sensor_id]
    kind = sensor["unit_kind"]
    if kind == "none":
        stamp = (now or datetime.datetime.now()).strftime("%H:%M")
        return stamp
    if raw is None:
        return "--"
    try:
        places = max(0, min(2, int(decimals)))
    except (TypeError, ValueError):
        places = 0
    if kind == "temp":
        value = convert_temp(raw, unit)
        text = f"{value:.{places}f}"
        if show_unit:
            text += "°F" if unit == "f" else "°C"
        return text
    if kind == "rpm":
        text = f"{int(round(raw)):,}"
        if show_unit:
            text += " rpm"
        return text
    text = f"{raw:.{places}f}"
    if show_unit:
        text += "%"
    return text


def _sensor_fraction(element: dict, raw: Optional[float]) -> float:
    if raw is None:
        return 0.0
    low = float(element["min"])
    high = float(element["max"])
    if high <= low:
        return 0.0
    return max(0.0, min(1.0, (raw - low) / (high - low)))


def _normalize_resolution(resolution) -> tuple[int, int]:
    try:
        w, h = int(resolution[0]), int(resolution[1])
    except (TypeError, ValueError, IndexError):
        return LCD_RESOLUTION
    if w < 16 or h < 16 or w > 2048 or h > 2048:
        return LCD_RESOLUTION
    return w, h


def logical_canvas(resolution) -> tuple[int, int]:
    """Return the logical widget canvas for a physical panel resolution."""
    w, h = _normalize_resolution(resolution)
    if w >= h:
        return 320, max(1, int(round(320.0 * h / w)))
    return max(1, int(round(320.0 * w / h))), 320


def _load_background_frames(filename: str, background_dir: Any, logical_size: tuple[int, int] = (320, 320)):
    """Decode an image/GIF background into cached logical-canvas RGB frames."""
    if not background_dir or not _BG_FILE_RE.match(filename or ""):
        return None
    from PIL import Image

    base = Path(background_dir).resolve()
    path = (base / filename).resolve()
    try:
        path.relative_to(base)
        stat = path.stat()
    except (ValueError, OSError):
        return None
    lw, lh = int(logical_size[0]), int(logical_size[1])
    key = (str(path), int(stat.st_mtime_ns), int(stat.st_size), lw, lh)
    with _BG_CACHE_LOCK:
        cached = _BG_CACHE.get(key)
        if cached is not None:
            return cached
    try:
        with Image.open(path) as im:
            n_frames = int(getattr(im, "n_frames", 1) or 1)
            frames = []
            durations = []
            step = max(1, n_frames // _BG_FRAME_LIMIT) if n_frames > _BG_FRAME_LIMIT else 1
            for index in range(0, n_frames, step):
                im.seek(index)
                try:
                    duration = float(im.info.get("duration", 100) or 100)
                except (TypeError, ValueError):
                    duration = 100.0
                frame = im.convert("RGBA")
                iw, ih = frame.size
                if iw <= 0 or ih <= 0:
                    continue
                scale = max(lw / iw, lh / ih)
                nw, nh = max(1, int(round(iw * scale))), max(1, int(round(ih * scale)))
                frame = frame.resize((nw, nh), Image.LANCZOS)
                left = max(0, (nw - lw) // 2)
                top = max(0, (nh - lh) // 2)
                frame = frame.crop((left, top, left + lw, top + lh))
                flat = Image.new("RGB", (lw, lh), (0, 0, 0))
                flat.paste(frame, mask=frame.split()[3])
                frames.append(flat)
                durations.append(duration * step)
    except Exception:
        return None
    if not frames:
        return None
    result = (frames, durations)
    with _BG_CACHE_LOCK:
        if len(_BG_CACHE) >= _BG_CACHE_LIMIT:
            oldest = next(iter(_BG_CACHE))
            _BG_CACHE.pop(oldest, None)
        _BG_CACHE[key] = result
    return result


def _ring_overlay_scaled(center, radius, width, pct, accent, canvas_w: int, canvas_h: int,
                         show_track: bool = True, start: float = 135.0,
                         span: float = 270.0, scale: int = 2):
    """Anti-aliased gradient ring on a transparent canvas of ``canvas_w`` x ``canvas_h``."""
    from PIL import Image, ImageDraw

    from . import renderer as R

    big_w, big_h = canvas_w * scale, canvas_h * scale
    layer = Image.new("RGBA", (big_w, big_h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    cx, cy, r, w = center[0] * scale, center[1] * scale, radius * scale, width * scale
    bbox = [cx - r, cy - r, cx + r, cy + r]
    if show_track:
        draw.arc(bbox, start, start + span, fill=(255, 255, 255, 26), width=max(1, int(round(w))))
    pct = max(0.0, min(1.0, pct))
    if pct > 0.003:
        a0 = math.radians(start)
        ex, ey = cx + r * math.cos(a0), cy + r * math.sin(a0)
        draw.ellipse([ex - w / 2, ey - w / 2, ex + w / 2, ey + w / 2], fill=R._rgba(accent, 220))
        steps = max(6, int(72 * pct))
        light = R.mix(accent, (255, 255, 255), 0.3)
        for i in range(steps):
            t0, t1 = i / steps, (i + 1) / steps
            s = start + span * pct * t0
            e = start + span * pct * t1
            draw.arc(bbox, s, e + 0.8, fill=R._rgba(R.mix(accent, light, t0), 255), width=max(1, int(round(w))))
        end_angle = math.radians(start + span * pct)
        px, py = cx + r * math.cos(end_angle), cy + r * math.sin(end_angle)
        draw.ellipse([px - w / 2, py - w / 2, px + w / 2, py + w / 2], fill=light + (255,))
    return layer.resize((canvas_w, canvas_h), Image.LANCZOS)


def render_custom(layout: Any, readings: Optional[dict], unit: str = "c",
                  accent: str = DEFAULT_ACCENT, now=None,
                  resolution: tuple[int, int] = LCD_RESOLUTION,
                  background_dir: Any = None) -> "Image.Image":
    """Render a custom widget at the panel's native resolution and aspect ratio."""
    from . import renderer as R

    R._require_pil()
    from PIL import Image, ImageDraw

    if unit not in ("c", "f"):
        unit = "c"
    width_px, height_px = _normalize_resolution(resolution)
    logical_w, logical_h = logical_canvas((width_px, height_px))
    sx = width_px / logical_w
    sy = height_px / logical_h
    s = min(sx, sy)
    normalized = normalize_layout(layout, canvas=(logical_w, logical_h))
    accent_rgb = R.hex_rgb(accent)
    light = R.readable(accent_rgb)
    r = R._safe_readings(readings)
    now = now or datetime.datetime.now()

    # -- Background: image / gif > custom colour > preset theme -------------
    bg_image = normalized.get("backgroundImage")
    frames_data = None
    if bg_image and bg_image.get("kind"):
        frames_data = _load_background_frames(bg_image["filename"], background_dir, (logical_w, logical_h))
    if frames_data:
        frames, durations = frames_data
        if len(frames) > 1:
            total = sum(durations) or 100.0
            elapsed = now.timestamp() * 1000.0 if hasattr(now, "timestamp") else 0.0
            t = elapsed % total
            idx = 0
            acc = 0.0
            for i, dur in enumerate(durations):
                acc += dur
                if t < acc:
                    idx = i
                    break
            bg_frame = frames[idx]
        else:
            bg_frame = frames[0]
        if bg_frame.size == (width_px, height_px):
            img_rgba = bg_frame.convert("RGBA")
        else:
            img_rgba = bg_frame.resize((width_px, height_px), Image.LANCZOS).convert("RGBA")
        dim = float(bg_image.get("dim", 0.35))
        if dim > 0:
            overlay = Image.new("RGBA", (width_px, height_px), (0, 0, 0, int(round(max(0.0, min(0.9, dim)) * 255))))
            img_rgba = Image.alpha_composite(img_rgba, overlay)
    elif normalized["background"] == "custom":
        base_rgb = R.hex_rgb(normalized["backgroundColor"])
        bright_rgb = R.hex_rgb(normalized["backgroundBright"])
        style = normalized["backgroundStyle"]
        if style == "solid":
            img_rgba = Image.new("RGBA", (width_px, height_px), base_rgb + (255,))
        elif style == "glow":
            base = Image.new("RGBA", (width_px, height_px), base_rgb + (255,))
            glow = R._glow_layer(
                (width_px, height_px), (width_px * 0.78, height_px * 0.22),
                max(width_px, height_px) * 0.75, bright_rgb, 0.95,
            )
            img_rgba = Image.alpha_composite(base, glow)
        else:
            img_rgba = R._gradient((width_px, height_px), base_rgb, bright_rgb).convert("RGBA")
    else:
        bg = BACKGROUND_BY_ID[normalized["background"]]
        base = R._gradient((width_px, height_px), R.hex_rgb(bg["top"]), R.hex_rgb(bg["bottom"]))
        img_rgba = R._composite(
            base,
            R._glow_layer((width_px, height_px), (238 / 320 * width_px, 76 / 320 * height_px), 220 * s, accent_rgb, 0.25),
            R._glow_layer((width_px, height_px), (74 / 320 * width_px, 250 / 320 * height_px), 205 * s, (109, 92, 255), 0.15),
        )
    img = img_rgba
    draw = ImageDraw.Draw(img)

    for element in normalized["elements"]:
        kind = element["type"]
        x, y = element["x"] * sx, element["y"] * sy
        if kind == "panel":
            fill = R.hex_rgb(element["fill"]) + (int(round(element["fillOpacity"] * 255)),)
            border = R.hex_rgb(element["border"]) + (int(round(element["borderOpacity"] * 255)),)
            w, h = element["width"] * s, element["height"] * s
            rad = max(0, int(round(element["radius"] * s)))
            layer = R._rounded_layer(
                (width_px, height_px),
                [x - w / 2, y - h / 2, x + w / 2, y + h / 2],
                rad,
                fill=fill,
                outline=border if element["borderWidth"] > 0 else None,
                width=max(1, int(round(element["borderWidth"] * s))) if element["borderWidth"] > 0 else 1,
            )
            img = Image.alpha_composite(img, layer)
            draw = ImageDraw.Draw(img)
            continue

        if kind == "ring":
            raw = sensor_raw(element["sensor"], readings, now)
            pct = _sensor_fraction(element, raw)
            color = accent_rgb if element["colorMode"] == "accent" else R.hex_rgb(element["color"])
            layer = _ring_overlay_scaled(
                (x, y), element["radius"] * s, element["thickness"] * s, pct, color,
                width_px, height_px, show_track=element["showTrack"],
            )
            img = Image.alpha_composite(img, layer)
            draw = ImageDraw.Draw(img)
            continue

        if kind == "bar":
            raw = sensor_raw(element["sensor"], readings, now)
            pct = _sensor_fraction(element, raw)
            color = accent_rgb if element["colorMode"] == "accent" else R.hex_rgb(element["color"])
            light_color = R.mix(color, (255, 255, 255), 0.32)
            w, h = element["width"] * s, element["height"] * s
            x0, x1 = x - w / 2, x + w / 2
            y0, y1 = y - h / 2, y + h / 2
            layer = Image.new("RGBA", (width_px, height_px), (0, 0, 0, 0))
            ld = ImageDraw.Draw(layer)
            rad = max(1, int(round(h / 2)))
            ld.rounded_rectangle([x0, y0, x1, y1], radius=rad, fill=(255, 255, 255, 30))
            if pct > 0.0:
                end_x = x0 + max(float(h), w * pct)
                ld.rounded_rectangle([x0, y0, min(x1, end_x), y1], radius=rad, fill=light_color + (255,))
            img = Image.alpha_composite(img, layer)
            draw = ImageDraw.Draw(img)
            baseline = y0 - 4 * s
            label_font = R._font("medium", max(6, int(round(9 * s))), element["labelFont"])
            value_font = R._font("bold", max(6, int(round(10 * s))), element["font"])
            if element["showLabel"] and element["label"]:
                R._draw_tracked(draw, (x0, baseline), element["label"], label_font, (148, 166, 190), tracking=1.0 * s, anchor="ls")
            if element["showValue"]:
                sensor = SENSOR_BY_ID[element["sensor"]]
                text = format_sensor_value(
                    element["sensor"], raw, unit, sensor["decimals"], True, readings=readings, now=now
                )
                draw.text((x1, baseline + 1 * s), text, font=value_font, fill=light_color, anchor="rs")
            continue

        if kind == "text":
            text = element["text"]
            if not text:
                continue
            font = R._font(element["weight"], max(6, int(round(element["size"] * s))), element["font"])
            color = R.hex_rgb(element["color"])
            tracking = element["tracking"] * s
            if tracking > 0.02:
                R._draw_tracked(draw, (x, y), text, font, color, tracking=tracking, anchor="mm")
            else:
                draw.text((x, y), text, font=font, fill=color, anchor="mm")
            continue

        # metric
        sensor_id = element["sensor"]
        raw = sensor_raw(sensor_id, readings, now)
        value_text = format_sensor_value(
            sensor_id, raw, unit, element["decimals"], element["showUnit"], readings=readings, now=now
        )
        text = f"{element['prefix']}{value_text}{element['suffix']}"
        scaled_size = element["size"] * s
        font = R._fit_font(
            draw, text, element["weight"], int(round(scaled_size)), 310 * s,
            min_size=max(4, int(round(6 * s))), family=element["font"],
        )
        color = R.hex_rgb(element["color"])
        draw.text((x, y), text, font=font, fill=color, anchor="mm")
        if element["showLabel"] and element["label"]:
            label_size = max(4, int(round(element["labelSize"] * s)))
            label_y = y - 0.37 * scaled_size - 0.55 * label_size - 3 * s
            label_font = R._font("medium", label_size, element["labelFont"])
            R._draw_tracked(
                draw, (x, label_y), element["label"], label_font,
                R.hex_rgb(element["labelColor"]), tracking=1.0 * s, anchor="mm",
            )
    return img.convert("RGB")


__all__ = [
    "CUSTOM_SENSORS",
    "WIDGET_BACKGROUNDS",
    "BACKGROUND_STYLES",
    "logical_canvas",
    "normalize_layout",
    "normalize_color",
    "normalize_background_image",
    "starter_layout",
    "template_layout",
    "render_custom",
    "format_sensor_value",
    "sensor_raw",
]
