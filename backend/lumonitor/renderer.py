"""LCD content rendering: live widgets, built-in backdrops and pixel packing.

Requires Pillow (install python3-pil / python-pillow / py3-pillow for your distro, or pip install Pillow).  All functions return upright
320x320 images; rotation for the cooler's orientation happens at upload time.
"""

from __future__ import annotations

import math
import random
from functools import lru_cache
from pathlib import Path
from typing import Optional

from . import fonts as font_registry
from .constants import (
    DEFAULT_ACCENT,
    LCD_RESOLUTION,
    LIBRARY,
    LIVE_TEMPLATES,
    TEMP_HOT_C,
    TEMP_OPTIMAL_C,
    TEMP_WARM_C,
)

try:  # Pillow is imported lazily-friendly
    from PIL import Image, ImageDraw, ImageFilter, ImageFont
    PIL_AVAILABLE = True
except Exception:  # pragma: no cover - exercised only without Pillow
    Image = ImageDraw = ImageFilter = ImageFont = None  # type: ignore
    PIL_AVAILABLE = False


class RendererError(Exception):
    pass


SIZE = LCD_RESOLUTION[0]
_FONT_DIR = Path(__file__).resolve().parents[2] / "frontend" / "fonts"
_FONT_FILES = {
    "light": "NotoSans-Light.ttf",
    "regular": "NotoSans-Regular.ttf",
    "medium": "NotoSans-Medium.ttf",
    "bold": "NotoSans-Bold.ttf",
}

WHITE = (244, 247, 252)
MUTED = (143, 157, 181)
FAINT = (92, 106, 130)
GREEN = (52, 211, 153)
AMBER = (251, 191, 36)
RED = (251, 113, 133)


# ---------------------------------------------------------------------------
# Small utilities
# ---------------------------------------------------------------------------


def _require_pil() -> None:
    if not PIL_AVAILABLE:
        raise RendererError(
            "Pillow is required for LCD rendering. Install Pillow with your distro's package manager "
            "(python3-pil, python-pillow or py3-pillow) or run: python3 -m pip install --user Pillow"
        )


@lru_cache(maxsize=1024)
def _font(weight: str, size: int, family: str = font_registry.DEFAULT_FONT_ID):
    _require_pil()
    path = font_registry.resolve_font_path(family, weight)
    try:
        return ImageFont.truetype(path, size)
    except OSError:
        try:
            return ImageFont.truetype(str(_FONT_DIR / _FONT_FILES.get(weight, _FONT_FILES["regular"])), size)
        except OSError:
            try:
                return ImageFont.truetype("DejaVuSans.ttf", size)
            except OSError:
                return ImageFont.load_default(size=size)


def hex_rgb(value: str) -> tuple[int, int, int]:
    text = (value or DEFAULT_ACCENT).strip().lstrip("#")
    if len(text) == 3:
        text = "".join(ch * 2 for ch in text)
    try:
        return (int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16))
    except (ValueError, IndexError):
        return hex_rgb(DEFAULT_ACCENT)


def mix(c1: tuple[int, int, int], c2: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    t = max(0.0, min(1.0, t))
    return tuple(round(c1[i] + (c2[i] - c1[i]) * t) for i in range(3))  # type: ignore


def _rgba(c: tuple[int, int, int], a: int) -> tuple[int, int, int, int]:
    return (c[0], c[1], c[2], max(0, min(255, int(a))))


def convert_temp(temp_c: Optional[float], unit: str) -> Optional[float]:
    if temp_c is None:
        return None
    return temp_c * 9.0 / 5.0 + 32.0 if unit == "f" else temp_c


def fmt_temp(
    temp_c: Optional[float],
    unit: str = "c",
    *,
    decimals: int = 1,
    degree: bool = True,
    space: bool = False,
) -> str:
    value = convert_temp(temp_c, unit)
    symbol = ("°" + ("F" if unit == "f" else "C")) if degree else ""
    if space and symbol:
        symbol = " " + symbol
    if value is None:
        return "--" + symbol
    return f"{value:.{decimals}f}{symbol}"


def temp_status(temp_c: Optional[float]) -> tuple[str, tuple[int, int, int]]:
    if temp_c is None:
        return "OFFLINE", FAINT
    if temp_c < TEMP_OPTIMAL_C:
        return "OPTIMAL", GREEN
    if temp_c < TEMP_WARM_C:
        return "WARM", AMBER
    if temp_c < TEMP_HOT_C:
        return "HOT", (251, 146, 60)
    return "CRITICAL", RED


def _gradient(size: tuple[int, int], top: tuple[int, int, int],
              bottom: tuple[int, int, int]) -> "Image.Image":
    w, h = size
    strip = Image.new("RGB", (1, h))
    pixels = []
    for y in range(h):
        t = y / max(1, h - 1)
        pixels.append(tuple(round(top[i] + (bottom[i] - top[i]) * t) for i in range(3)))
    strip.putdata(pixels)
    return strip.resize((w, h), Image.BILINEAR).convert("RGBA")


@lru_cache(maxsize=96)
def _glow_layer(size: tuple[int, int], center: tuple[float, float], radius: float,
                color: tuple[int, int, int], strength: float = 1.0) -> "Image.Image":
    """Soft radial light, computed small and upscaled for speed."""
    w, h = size
    sw, sh = 80, 80
    layer = Image.new("RGBA", (sw, sh), (0, 0, 0, 0))
    cx = center[0] / w * sw
    cy = center[1] / h * sh
    rx = max(1.0, radius / w * sw)
    ry = max(1.0, radius / h * sh)
    pixels = []
    for y in range(sh):
        dy = (y + 0.5 - cy) / ry
        for x in range(sw):
            dx = (x + 0.5 - cx) / rx
            d = math.sqrt(dx * dx + dy * dy)
            if d >= 1.0:
                pixels.append((0, 0, 0, 0))
            else:
                falloff = (1.0 - d) ** 2.2
                pixels.append(_rgba(color, int(255 * strength * falloff)))
    layer.putdata(pixels)
    return layer.resize(size, Image.BICUBIC)


def _composite(base: "Image.Image", *layers: "Image.Image") -> "Image.Image":
    img = base.convert("RGBA")
    for layer in layers:
        img = Image.alpha_composite(img, layer.convert("RGBA"))
    return img


def _draw_tracked(draw: "ImageDraw.ImageDraw", xy: tuple[float, float], text: str,
                  font, fill, tracking: float = 0.0, anchor: str = "la") -> float:
    """Draw text with letter spacing. Supports horizontal left/center/right anchors."""
    widths = [draw.textlength(ch, font=font) for ch in text]
    total = sum(widths) + tracking * max(0, len(text) - 1)
    x, y = xy
    horiz = anchor[0]
    if horiz == "m":
        x -= total / 2
    elif horiz == "r":
        x -= total
    vert = anchor[1] if len(anchor) > 1 else "a"
    for ch, width in zip(text, widths):
        draw.text((x, y), ch, font=font, fill=fill, anchor="l" + vert)
        x += width + tracking
    return total


def _fit_font(draw: "ImageDraw.ImageDraw", text: str, weight: str, max_size: int,
              max_width: float, min_size: int = 12, family: str = font_registry.DEFAULT_FONT_ID):
    size = max_size
    while size > min_size:
        font = _font(weight, size, family)
        if draw.textlength(text, font=font) <= max_width:
            return font
        size -= 1
    return _font(weight, min_size, family)


def _base_canvas(top=(7, 10, 19), bottom=(12, 19, 34)) -> "Image.Image":
    return _gradient((SIZE, SIZE), top, bottom)


def _rounded_layer(size: tuple[int, int], box, radius: int, fill=None, outline=None,
                   width: int = 1) -> "Image.Image":
    layer = Image.new("RGBA", size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    draw.rounded_rectangle(box, radius=radius, fill=fill, outline=outline, width=width)
    return layer


def readable(accent: tuple[int, int, int]) -> tuple[int, int, int]:
    """A lighter accent tint that stays legible on a dark background."""
    return mix(accent, (255, 255, 255), 0.38)


def _safe_readings(readings: Optional[dict]) -> dict:
    r = readings or {}

    def get(name):
        value = r.get(name)
        return value

    return {
        "liquid_temp_c": get("liquid_temp_c"),
        "pump_rpm": get("pump_rpm"),
        "pump_duty": get("pump_duty"),
        "fan_rpm": get("fan_rpm"),
        "fan_duty": get("fan_duty"),
        "cpu_temp_c": get("cpu_temp_c"),
        "cpu_load": get("cpu_load"),
        "gpu_temp_c": get("gpu_temp_c"),
        "gpu_load": get("gpu_load"),
        "mem_used_pct": get("mem_used_pct"),
    }


def _unit_symbol(unit: str) -> str:
    return "°F" if unit == "f" else "°C"


def _ring_overlay(center: tuple[float, float], radius: float, width: float, pct: float,
                  accent: tuple[int, int, int], start: float = 135.0, span: float = 270.0,
                  scale: int = 2) -> "Image.Image":
    """Anti-aliased gradient progress ring on a transparent 320x320 layer."""
    big = SIZE * scale
    layer = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    cx, cy, r, w = center[0] * scale, center[1] * scale, radius * scale, width * scale
    bbox = [cx - r, cy - r, cx + r, cy + r]
    draw.arc(bbox, start, start + span, fill=(255, 255, 255, 26), width=int(w))
    pct = max(0.0, min(1.0, pct))
    if pct > 0.003:
        # start cap
        a0 = math.radians(start)
        ex, ey = cx + r * math.cos(a0), cy + r * math.sin(a0)
        draw.ellipse([ex - w / 2, ey - w / 2, ex + w / 2, ey + w / 2], fill=_rgba(accent, 220))
        steps = max(6, int(72 * pct))
        light = mix(accent, (255, 255, 255), 0.3)
        for i in range(steps):
            t0 = i / steps
            t1 = (i + 1) / steps
            s = start + span * pct * t0
            e = start + span * pct * t1
            draw.arc(bbox, s, e + 0.8, fill=_rgba(mix(accent, light, t0), 255), width=int(w))
        end_angle = math.radians(start + span * pct)
        px, py = cx + r * math.cos(end_angle), cy + r * math.sin(end_angle)
        draw.ellipse([px - w / 2, py - w / 2, px + w / 2, py + w / 2], fill=light + (255,))
    return layer.resize((SIZE, SIZE), Image.LANCZOS)


# ---------------------------------------------------------------------------
# Live templates
# ---------------------------------------------------------------------------


def _template_thermal(r: dict, unit: str, accent: tuple[int, int, int]) -> "Image.Image":
    """Circular-safe liquid temperature ring with compact pump / fan / CPU stats."""
    base = _base_canvas((7, 10, 19), (11, 17, 31))
    light = readable(accent)
    temp = r["liquid_temp_c"]
    pct = 0.0 if temp is None else (temp - 15.0) / (TEMP_HOT_C - 15.0)
    layers = [
        _glow_layer((SIZE, SIZE), (72, 246), 220, accent, 0.32),
        _glow_layer((SIZE, SIZE), (248, 74), 190, (109, 92, 255), 0.22),
        _ring_overlay((160, 142), 96, 10, pct, accent),
    ]
    dividers = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    dd = ImageDraw.Draw(dividers)
    for x in (123, 197):
        dd.line([(x, 246), (x, 277)], fill=(255, 255, 255, 28), width=1)
    layers.append(dividers)
    img = _composite(base, *layers)
    draw = ImageDraw.Draw(img)

    _draw_tracked(draw, (160, 98), f"LIQUID TEMP · {_unit_symbol(unit)}",
                  _font("medium", 12), (172, 186, 208), tracking=1.3, anchor="ma")
    number = "--.-" if temp is None else f"{convert_temp(temp, unit):.1f}"
    num_font = _fit_font(draw, number, "bold", 84, 162)
    draw.text((160, 142), number, font=num_font, fill=WHITE, anchor="mm")

    # Status pill inside the ring
    status, status_color = temp_status(temp)
    pill_font = _font("bold", 10)
    tw = sum(draw.textlength(ch, font=pill_font) for ch in status) + 1.0 * (len(status) - 1)
    pill_w = max(78, tw + 38)
    x0 = 160 - pill_w / 2
    pill = _rounded_layer(
        (SIZE, SIZE), [x0, 180, x0 + pill_w, 204], 12,
        fill=_rgba(accent, 38), outline=_rgba(accent, 112), width=1,
    )
    img = Image.alpha_composite(img, pill)
    draw = ImageDraw.Draw(img)
    draw.ellipse([x0 + 13, 189, x0 + 20, 196], fill=status_color)
    _draw_tracked(draw, (x0 + 27, 192), status, pill_font, light, tracking=1.0, anchor="lm")

    # Bottom stats row, kept inside the circular visible area
    cols = [
        ("PUMP", f"{r['pump_rpm']} rpm" if r["pump_rpm"] is not None else "--"),
        ("FAN", f"{r['fan_rpm']} rpm" if r["fan_rpm"] is not None else "--"),
        ("CPU", fmt_temp(r["cpu_temp_c"], unit, decimals=0)),
    ]
    for idx, (label, value) in enumerate(cols):
        cx = 86 + idx * 74
        _draw_tracked(draw, (cx, 250), label, _font("medium", 10), FAINT, tracking=1.1, anchor="ma")
        draw.text((cx, 272), value, font=_font("bold", 14), fill=WHITE, anchor="mm")
    return img.convert("RGB")


@lru_cache(maxsize=8)
def _aurora_background(accent_hex: str) -> "Image.Image":
    accent = hex_rgb(accent_hex)
    img = _gradient((SIZE, SIZE), (4, 8, 22), (10, 26, 40)).convert("RGBA")
    rnd = random.Random(4711)
    stars = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    sd = ImageDraw.Draw(stars)
    for _ in range(92):
        x = rnd.uniform(2, SIZE - 2)
        y = rnd.uniform(2, SIZE - 2)
        radius = rnd.choice([0.6, 0.7, 0.8, 1.0, 1.3])
        alpha = rnd.randint(45, 190)
        sd.ellipse([x - radius, y - radius, x + radius, y + radius], fill=(225, 238, 255, alpha))
    img = Image.alpha_composite(img, stars)

    def ribbon_layer(scale_down: int, blur: float) -> "Image.Image":
        small = SIZE // scale_down
        layer = Image.new("RGBA", (small, small), (0, 0, 0, 0))
        d = ImageDraw.Draw(layer)

        def curve(color, base_y, amp, freq, phase, width, alpha_shift=0.0):
            points = []
            for xi in range(-8, small + 9, 2):
                t = xi / small
                y = base_y + amp * math.sin(freq * t * math.tau + phase) + 18 * t + 76 * t * t
                points.append((xi, y + alpha_shift))
            d.line(points, fill=_rgba(color, 140), width=width, joint="curve")
            for x, y in points:
                rr = width / 2
                d.ellipse([x - rr, y - rr, x + rr, y + rr], fill=_rgba(color, 140))

        curve((52, 211, 153), 66, 17, 0.9, 0.4, max(4, 15 // scale_down))
        curve(mix(accent, (34, 211, 238), 0.35), 86, 20, 0.8, 2.2, max(4, 13 // scale_down))
        curve((139, 92, 246), 100, 16, 0.7, 4.0, max(4, 12 // scale_down))
        if blur > 0:
            layer = layer.filter(ImageFilter.GaussianBlur(blur))
        return layer.resize((SIZE, SIZE), Image.BICUBIC)

    glow = ribbon_layer(4, 4.0)
    sharp = ribbon_layer(2, 0.8)
    img = Image.alpha_composite(img, glow)
    img = Image.alpha_composite(img, glow)
    img = Image.alpha_composite(img, sharp)
    # Subtle darker centre-bottom so the hero readout always stays legible.
    img = Image.alpha_composite(img, _glow_layer((SIZE, SIZE), (160, 330), 250, (3, 8, 18), 0.42))
    return img


def _template_aurora(r: dict, unit: str, accent: tuple[int, int, int], accent_hex: str) -> "Image.Image":
    """Circular-safe aurora hero: brand at the top, big temperature in the middle, CPU/GPU chips below."""
    img = _aurora_background(accent_hex).copy()
    light = readable(accent)

    # Centered brand row near the top of the circle
    brand = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    bd = ImageDraw.Draw(brand)
    brand_font = _font("bold", 12)
    brand_text = "LUMonitor"
    brand_w = sum(bd.textlength(ch, font=brand_font) for ch in brand_text) + 1.7 * (len(brand_text) - 1)
    suffix_font = _font("medium", 10.5)
    suffix = "·  LIQUID"
    suffix_w = bd.textlength(suffix, font=suffix_font)
    total_w = 13 + 7 + brand_w + 8 + suffix_w
    start_x = 160 - total_w / 2
    bd.ellipse([start_x, 44, start_x + 13, 57], outline=light + (255,), width=2)
    bd.ellipse([start_x + 3.5, 47.5, start_x + 9.5, 53.5], fill=light + (255,))
    _draw_tracked(bd, (start_x + 20, 51), brand_text, brand_font, (236, 243, 253), tracking=1.7, anchor="lm")
    bd.text((start_x + 20 + brand_w + 8, 51.5), suffix, font=suffix_font, fill=(166, 188, 210), anchor="lm")

    # Glass chips for CPU and GPU in the lower half
    chips = [
        ("CPU", r["cpu_temp_c"], r["cpu_load"], 66, 154),
        ("GPU", r["gpu_temp_c"], r["gpu_load"], 166, 254),
    ]
    for label, temp_c, load, x0, x1 in chips:
        chip = _rounded_layer(
            (SIZE, SIZE), [x0, 222, x1, 268], 14,
            fill=(7, 13, 26, 186), outline=(255, 255, 255, 38), width=1,
        )
        brand = Image.alpha_composite(brand, chip)

    img = Image.alpha_composite(img, brand).convert("RGB")
    draw = ImageDraw.Draw(img)

    _draw_tracked(draw, (160, 104), "LIQUID TEMPERATURE", _font("medium", 11), light, tracking=1.7, anchor="mm")
    temp = r["liquid_temp_c"]
    value = fmt_temp(temp, unit, decimals=1, space=False)
    val_font = _fit_font(draw, value, "bold", 56, 214)
    draw.text((160, 144), value, font=val_font, fill=WHITE, anchor="mm")

    status, color = temp_status(temp)
    sub = status.title()
    if r["pump_rpm"] is not None:
        sub += f" · {r['pump_rpm']} rpm"
    sub_font = _font("regular", 12)
    dot_r = 3
    sub_w = dot_r * 2 + 7 + draw.textlength(sub, font=sub_font)
    sx = 160 - sub_w / 2
    draw.ellipse([sx, 180 - dot_r, sx + dot_r * 2, 180 + dot_r], fill=color)
    draw.text((sx + dot_r * 2 + 7, 180.5), sub, font=sub_font, fill=(178, 196, 214), anchor="lm")

    for label, temp_c, load, x0, x1 in chips:
        head = label + (f" · {float(load):.0f}%" if load is not None else "")
        _draw_tracked(draw, (x0 + 10, 236), head, _font("medium", 9), (150, 170, 194), tracking=1.0, anchor="lm")
        draw.text((x0 + 10, 253), fmt_temp(temp_c, unit, decimals=0), font=_font("bold", 18), fill=WHITE, anchor="lm")
    return img


def _template_stack(r: dict, unit: str, accent: tuple[int, int, int], now=None) -> "Image.Image":
    """Circular-safe compact sensor table."""
    import datetime

    base = _base_canvas((7, 10, 18), (12, 17, 29))
    light = readable(accent)
    card = _rounded_layer(
        (SIZE, SIZE), [44, 82, 276, 150], 16,
        fill=_rgba(mix(accent, (10, 18, 32), 0.70), 228),
        outline=_rgba(accent, 92), width=1,
    )
    img = _composite(
        base,
        _glow_layer((SIZE, SIZE), (244, 246), 210, accent, 0.20),
        _glow_layer((SIZE, SIZE), (76, 74), 180, (109, 92, 255), 0.12),
        card,
    ).convert("RGB")
    draw = ImageDraw.Draw(img)

    _draw_tracked(draw, (160, 47), "SYSTEM MONITOR", _font("bold", 12), (238, 244, 252), tracking=1.5, anchor="mm")
    stamp = (now or datetime.datetime.now()).strftime("%H:%M")
    _draw_tracked(draw, (160, 65), stamp, _font("medium", 10), (138, 154, 178), tracking=1.1, anchor="mm")

    # Highlighted liquid temperature card
    _draw_tracked(draw, (58, 100), "LIQUID TEMP", _font("medium", 10), light, tracking=1.3, anchor="lm")
    draw.text((58, 120), "Coolant loop", font=_font("regular", 10.5), fill=(170, 188, 210), anchor="lm")
    temp = r["liquid_temp_c"]
    value = fmt_temp(temp, unit, decimals=1)
    val_font = _fit_font(draw, value, "bold", 32, 112)
    draw.text((262, 115), value, font=val_font, fill=WHITE, anchor="rm")

    rows = [
        ("CPU", f"{r['cpu_load']:.0f}% load" if r["cpu_load"] is not None else "", r["cpu_temp_c"], True),
        ("GPU", f"{r['gpu_load']:.0f}% load" if r["gpu_load"] is not None else "", r["gpu_temp_c"], True),
        ("PUMP", f"{r['pump_rpm']} rpm" if r["pump_rpm"] is not None else "", r["pump_duty"], False),
        ("FAN", f"{r['fan_rpm']} rpm" if r["fan_rpm"] is not None else "", r["fan_duty"], False),
    ]
    centers = [170, 198, 226, 254]
    for idx, (label, detail, value, is_temp) in enumerate(rows):
        cy = centers[idx]
        draw.text((66, cy), label, font=_font("medium", 13), fill=(224, 232, 245), anchor="lm")
        if detail:
            draw.text((118, cy + 1), detail, font=_font("regular", 11.5), fill=(132, 150, 176), anchor="lm")
        text = fmt_temp(value, unit, decimals=0) if is_temp else (f"{value}%" if value is not None else "--")
        draw.text((254, cy), text, font=_font("bold", 19), fill=WHITE, anchor="rm")
        if idx < len(rows) - 1:
            y_line = (centers[idx] + centers[idx + 1]) / 2
            draw.line([(66, y_line), (254, y_line)], fill=(38, 47, 64), width=1)
    return img


def _template_pulse(r: dict, unit: str, accent: tuple[int, int, int]) -> "Image.Image":
    """Circular-safe bold readout with a coolant bar and two compact speed cards."""
    base = _base_canvas((8, 9, 16), (14, 13, 27))
    light = readable(accent)
    temp = r["liquid_temp_c"]
    status, color = temp_status(temp)
    cards_spec = [
        ("PUMP", r["pump_rpm"], r["pump_duty"], 62, 158),
        ("FANS", r["fan_rpm"], r["fan_duty"], 162, 258),
    ]
    chip = _rounded_layer((SIZE, SIZE), [76, 42, 180, 68], 13, fill=_rgba(accent, 244))
    cards = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    for _, _, _, x0, x1 in cards_spec:
        card_layer = _rounded_layer(
            (SIZE, SIZE), [x0, 228, x1, 272], 13,
            fill=(19, 24, 41, 214), outline=(255, 255, 255, 34), width=1,
        )
        cards = Image.alpha_composite(cards, card_layer)
    img = _composite(
        base,
        _glow_layer((SIZE, SIZE), (236, 80), 210, accent, 0.34),
        _glow_layer((SIZE, SIZE), (76, 256), 190, (109, 92, 255), 0.20),
        chip,
        cards,
    ).convert("RGB")
    draw = ImageDraw.Draw(img)

    _draw_tracked(draw, (128, 55), "LIQUID TEMP", _font("bold", 10), (6, 12, 18), tracking=1.05, anchor="mm")
    dot_color = mix(color, (255, 255, 255), 0.25)
    draw.ellipse([191, 51, 199, 59], fill=dot_color)
    _draw_tracked(draw, (206, 55), status, _font("bold", 10), light, tracking=1.0, anchor="lm")

    # Giant centered value with a superscript unit
    number = "--.-" if temp is None else f"{convert_temp(temp, unit):.1f}"
    num_font = _fit_font(draw, number, "bold", 92, 200)
    unit_font = _font("bold", 27)
    num_w = draw.textlength(number, font=num_font)
    unit_w = draw.textlength(_unit_symbol(unit), font=unit_font)
    total_w = num_w + 7 + unit_w
    start_x = 160 - total_w / 2
    draw.text((start_x, 142), number, font=num_font, fill=WHITE, anchor="lm")
    draw.text((start_x + num_w + 7, 134), _unit_symbol(unit), font=unit_font, fill=light, anchor="lm")

    # Coolant progress bar
    bar_l, bar_r, y_bar = 62, 258, 194
    draw.rounded_rectangle([bar_l, y_bar, bar_r, y_bar + 6], radius=3, fill=(42, 46, 62))
    pct = 0.0 if temp is None else max(0.0, min(1.0, (temp - 20.0) / (60.0 - 20.0)))
    if pct > 0.0:
        end_x = bar_l + max(8.0, (bar_r - bar_l) * pct)
        draw.rounded_rectangle([bar_l, y_bar, end_x, y_bar + 6], radius=3, fill=light)
        draw.ellipse([end_x - 5.5, y_bar - 2.5, end_x + 5.5, y_bar + 8.5], fill=(250, 252, 255))
    draw.text((bar_l, 212), f"{convert_temp(20.0, unit):.0f}°", font=_font("medium", 10), fill=(136, 152, 178), anchor="lm")
    draw.text((bar_r, 212), f"{convert_temp(60.0, unit):.0f}°", font=_font("medium", 10), fill=(136, 152, 178), anchor="rm")
    _draw_tracked(draw, (160, 212), "COOLANT", _font("medium", 9), (108, 124, 150), tracking=1.1, anchor="mm")

    for label, rpm, duty, x0, x1 in cards_spec:
        _draw_tracked(draw, (x0 + 10, 241), label, _font("medium", 9), (146, 164, 190), tracking=1.1, anchor="lm")
        rpm_text = f"{rpm} rpm" if rpm is not None else "--"
        draw.text((x0 + 10, 259), rpm_text, font=_font("bold", 11), fill=WHITE, anchor="lm")
        if duty is not None:
            draw.text((x1 - 10, 259), f"{duty}%", font=_font("bold", 10), fill=light, anchor="rm")
    return img


def _normalize_resolution(resolution) -> tuple[int, int]:
    try:
        w, h = int(resolution[0]), int(resolution[1])
    except (TypeError, ValueError, IndexError):
        return LCD_RESOLUTION
    if w < 16 or h < 16 or w > 2048 or h > 2048:
        return LCD_RESOLUTION
    return w, h


def render_live(
    template: str = "thermal",
    readings: Optional[dict] = None,
    unit: str = "c",
    accent: str = DEFAULT_ACCENT,
    now=None,
    custom: Optional[dict] = None,
    resolution: tuple[int, int] = LCD_RESOLUTION,
    background_dir=None,
    device_label: str = "MY COOLER",
) -> "Image.Image":
    """Render a live widget frame (upright RGB at the panel's resolution).

    Built-in templates are composed for the 320x320 reference canvas (kept
    inside the visible circle) and rescaled for other panels.  Custom widgets
    are rendered natively at the target resolution so text and gauges stay
    crisp on 640x640 displays.
    """
    _require_pil()
    res = _normalize_resolution(resolution)
    if template == "custom":
        from . import custom_widgets

        return custom_widgets.render_custom(
            custom, readings, unit=unit, accent=accent, now=now,
            resolution=res, background_dir=background_dir,
        )
    if template not in {t["id"] for t in LIVE_TEMPLATES}:
        template = "thermal"
    if unit not in ("c", "f"):
        unit = "c"
    if res[0] != res[1]:
        # Rectangular panels use landscape-adapted custom layouts so built-in
        # templates fill the 4:3 screen without cropping or stretching.
        from . import custom_widgets

        logical = custom_widgets.logical_canvas(res)
        layout = custom_widgets.template_layout(
            template, accent=accent, unit=unit, device_label=device_label, canvas=logical
        )
        return custom_widgets.render_custom(
            layout, readings, unit=unit, accent=accent, now=now,
            resolution=res, background_dir=background_dir,
        )
    accent_rgb = hex_rgb(accent)
    r = _safe_readings(readings)
    if template == "thermal":
        img = _template_thermal(r, unit, accent_rgb)
    elif template == "aurora":
        img = _template_aurora(r, unit, accent_rgb, accent or DEFAULT_ACCENT)
    elif template == "stack":
        img = _template_stack(r, unit, accent_rgb, now=now)
    else:
        img = _template_pulse(r, unit, accent_rgb)
    if img.size != res:
        img = img.resize(res, Image.LANCZOS)
    return img


# ---------------------------------------------------------------------------
# Built-in backdrops
# ---------------------------------------------------------------------------


def _bd_aurora() -> "Image.Image":
    img = _gradient((SIZE, SIZE), (3, 7, 20), (8, 20, 34))
    rnd = random.Random(1107)
    stars = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    sd = ImageDraw.Draw(stars)
    for _ in range(120):
        x, y = rnd.uniform(0, SIZE), rnd.uniform(0, 235)
        r = rnd.choice([0.5, 0.6, 0.8, 1.0, 1.4])
        sd.ellipse([x - r, y - r, x + r, y + r], fill=(228, 240, 255, rnd.randint(35, 190)))
    img = Image.alpha_composite(img, stars)

    def ribbons(blur: float, scale: int) -> "Image.Image":
        layer = Image.new("RGBA", (SIZE * scale, SIZE * scale), (0, 0, 0, 0))
        d = ImageDraw.Draw(layer)
        specs = [
            ((64, 255, 185), 205, 46, 1.6, 0.4, 44),
            ((42, 210, 235), 260, 55, 1.15, 2.1, 40),
            ((139, 92, 246), 320, 48, 0.9, 4.0, 36),
            ((255, 86, 170), 360, 34, 1.3, 5.5, 22),
        ]
        for color, base_y, amp, freq, phase, width in specs:
            pts = []
            for xi in range(-40, SIZE * scale + 41, 10):
                t = xi / (SIZE * scale)
                y = (base_y / SIZE) * SIZE * scale + amp * scale * math.sin(freq * t * math.tau + phase)
                y += (80 * scale) * (t * t) + 40 * scale * t
                pts.append((xi, y))
            d.line(pts, fill=color + (130,), width=width * scale, joint="curve")
            for x, y in pts:
                rr = width * scale / 2
                d.ellipse([x - rr, y - rr, x + rr, y + rr], fill=color + (130,))
            # curtain streaks
            for k in range(0, len(pts), 2):
                x, y = pts[k]
                length = (35 + 40 * math.sin(k * 1.7 + phase)) * scale
                d.line([(x, y), (x - 14 * scale, y + length)], fill=color + (28,), width=3 * scale)
        if blur > 0:
            layer = layer.filter(ImageFilter.GaussianBlur(blur * scale))
        return layer.resize((SIZE, SIZE), Image.LANCZOS)

    img = Image.alpha_composite(img, ribbons(18, 1))
    img = Image.alpha_composite(img, ribbons(18, 1))
    img = Image.alpha_composite(img, ribbons(3, 1))
    # Darken horizon for depth
    img = Image.alpha_composite(img, _glow_layer((SIZE, SIZE), (160, 380), 250, (2, 7, 16), 0.72))
    return img.convert("RGB")


def _bd_solar() -> "Image.Image":
    img = _gradient((SIZE, SIZE), (15, 6, 26), (55, 14, 36)).convert("RGBA")
    img = Image.alpha_composite(img, _glow_layer((SIZE, SIZE), (160, 165), 175, (255, 128, 44), 0.55))
    # Sun disc with radial gradient
    w = SIZE
    sun = Image.new("RGBA", (w, w), (0, 0, 0, 0))
    px = []
    cx, cy, radius = 160.0, 158.0, 88.0
    for y in range(w):
        for x in range(w):
            dx, dy = x - cx, y - cy
            d = math.hypot(dx, dy)
            if d <= radius:
                t = d / radius
                # vertical warm gradient, lighter at the top
                c = mix((255, 238, 164), (255, 96, 72), min(1.0, t * 0.85 + (y - (cy - radius)) / (radius * 3.2)))
                px.append((c[0], c[1], c[2], 255))
            else:
                px.append((0, 0, 0, 0))
    sun.putdata(px)
    img = Image.alpha_composite(img, sun)

    # Retro horizontal cut lines across the lower half of the sun
    stripes = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    sd = ImageDraw.Draw(stripes)
    y = 166
    gap = 7
    while y < 250:
        thickness = 2 + int((y - 166) / 14)
        sd.rectangle([0, y, SIZE, y + thickness], fill=(30, 10, 38, 235))
        y += gap
        gap += 1
    img = Image.alpha_composite(img, stripes)

    # Horizon glow line, silhouettes and water reflections on one overlay
    deco = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    d = ImageDraw.Draw(deco)
    rnd = random.Random(9)
    for _ in range(28):
        y = rnd.uniform(262, 314)
        half = rnd.uniform(10, 78) * (1.0 - abs(y - 288) / 60)
        x = 160 + rnd.uniform(-36, 36)
        alpha = rnd.randint(20, 76)
        d.line([(x - half, y), (x + half, y)], fill=(255, 150, 95, alpha), width=1)
    d.line([(0, 252), (SIZE, 252)], fill=(255, 160, 92, 90), width=1)
    d.polygon([(0, 320), (0, 278), (38, 262), (72, 276), (112, 258), (150, 280), (196, 260), (238, 278), (276, 264), (320, 280), (320, 320)],
              fill=(13, 8, 26, 255))
    img = Image.alpha_composite(img, deco)
    return img.convert("RGB")


def _bd_abyss() -> "Image.Image":
    img = _gradient((SIZE, SIZE), (3, 12, 28), (3, 26, 40)).convert("RGBA")
    img = Image.alpha_composite(img, _glow_layer((SIZE, SIZE), (160, 122), 190, (18, 160, 196), 0.55))
    img = Image.alpha_composite(img, _glow_layer((SIZE, SIZE), (160, 122), 80, (110, 240, 255), 0.85))
    # Orb core
    orb = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    od = ImageDraw.Draw(orb)
    od.ellipse([118, 80, 202, 164], fill=(178, 248, 255, 255))
    od.ellipse([132, 94, 188, 150], fill=(228, 253, 255, 255))
    orb = orb.filter(ImageFilter.GaussianBlur(22))
    img = Image.alpha_composite(img, orb)
    # Concentric rings, rendered at 2x for smooth lines
    scale = 2
    rings = Image.new("RGBA", (SIZE * scale, SIZE * scale), (0, 0, 0, 0))
    rd = ImageDraw.Draw(rings)
    cx, cy = 160 * scale, 122 * scale
    for i, radius in enumerate([66, 86, 110, 140, 176, 218]):
        r = radius * scale
        alpha = 96 - i * 12
        width = (3 if i in (0, 1) else 2) * scale
        bbox = [cx - r, cy - r, cx + r, cy + r]
        rd.arc(bbox, 198, 342, fill=(116, 228, 248, max(20, alpha)), width=width)
        rd.arc(bbox, 18, 162, fill=(116, 228, 248, max(16, alpha - 28)), width=width)
    rings = rings.resize((SIZE, SIZE), Image.LANCZOS)
    img = Image.alpha_composite(img, rings)
    # Wave lines at the bottom
    waves = Image.new("RGBA", (SIZE * scale, SIZE * scale), (0, 0, 0, 0))
    wd = ImageDraw.Draw(waves)
    for j in range(7):
        pts = []
        for xi in range(0, SIZE * scale + 1, 8):
            t = xi / (SIZE * scale)
            y = (242 + j * 11) * scale + math.sin(t * math.tau * 1.25 + j * 0.7) * (8 + j) * scale
            pts.append((xi, y))
        wd.line(pts, fill=(92, 210, 236, 44 + j * 9), width=2 * scale)
    waves = waves.resize((SIZE, SIZE), Image.LANCZOS)
    img = Image.alpha_composite(img, waves)
    # Floating dust particles
    rnd = random.Random(33)
    dust = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    d = ImageDraw.Draw(dust)
    for _ in range(36):
        x, y = rnd.uniform(10, 310), rnd.uniform(10, 310)
        rr = rnd.choice([0.7, 0.9, 1.2])
        d.ellipse([x - rr, y - rr, x + rr, y + rr], fill=(170, 238, 250, rnd.randint(25, 95)))
    img = Image.alpha_composite(img, dust)
    return img.convert("RGB")


def _bd_orchid() -> "Image.Image":
    img = _gradient((SIZE, SIZE), (12, 9, 28), (34, 14, 44)).convert("RGBA")
    blobs = Image.new("RGBA", (160, 160), (0, 0, 0, 0))
    bd = ImageDraw.Draw(blobs)
    bd.ellipse([-18, 20, 90, 128], fill=(124, 70, 255, 170))
    bd.ellipse([55, -24, 172, 94], fill=(255, 86, 178, 140))
    bd.ellipse([44, 62, 164, 182], fill=(78, 56, 224, 160))
    bd.ellipse([-34, 96, 74, 204], fill=(220, 72, 200, 110))
    blobs = blobs.filter(ImageFilter.GaussianBlur(19)).resize((SIZE, SIZE), Image.BICUBIC)
    img = Image.alpha_composite(img, blobs)
    # Soft glass orb in the centre
    orb = _glow_layer((SIZE, SIZE), (160, 148), 105, (255, 190, 245), 0.28)
    img = Image.alpha_composite(img, orb)
    scale = 2
    lines = Image.new("RGBA", (SIZE * scale, SIZE * scale), (0, 0, 0, 0))
    ld = ImageDraw.Draw(lines)
    r = 86 * scale
    cx, cy = 160 * scale, 148 * scale
    ld.ellipse([cx - r, cy - r, cx + r, cy + r], outline=(255, 232, 255, 108), width=2 * scale)
    r2 = 112 * scale
    ld.arc([cx - r2, cy - r2, cx + r2, cy + r2], 208, 328, fill=(255, 255, 255, 58), width=2 * scale)
    ld.arc([cx - r2, cy - r2, cx + r2, cy + r2], 22, 142, fill=(255, 255, 255, 34), width=2 * scale)
    lines = lines.resize((SIZE, SIZE), Image.LANCZOS)
    img = Image.alpha_composite(img, lines)
    rnd = random.Random(51)
    dust = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    d = ImageDraw.Draw(dust)
    for _ in range(44):
        x, y = rnd.uniform(8, 312), rnd.uniform(8, 312)
        rr = rnd.choice([0.6, 0.8, 1.1])
        d.ellipse([x - rr, y - rr, x + rr, y + rr], fill=(255, 240, 255, rnd.randint(40, 140)))
    img = Image.alpha_composite(img, dust)
    # subtle bottom fade
    img = Image.alpha_composite(img, _glow_layer((SIZE, SIZE), (160, 360), 190, (10, 8, 22), 0.55))
    return img.convert("RGB")


def _bd_glacier() -> "Image.Image":
    img = _gradient((SIZE, SIZE), (7, 19, 40), (70, 108, 142)).convert("RGBA")
    img = Image.alpha_composite(img, _glow_layer((SIZE, SIZE), (232, 74), 110, (255, 240, 214), 0.55))
    sky = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    sd = ImageDraw.Draw(sky)
    # faint stars up top
    rnd = random.Random(14)
    for _ in range(30):
        x, y = rnd.uniform(0, SIZE), rnd.uniform(0, 120)
        sd.ellipse([x, y, x + 1, y + 1], fill=(235, 245, 255, rnd.randint(30, 110)))
    sd.ellipse([232 - 25, 74 - 25, 232 + 25, 74 + 25], fill=(246, 244, 228, 245))
    img = Image.alpha_composite(img, sky)
    scale = 2
    layer = Image.new("RGBA", (SIZE * scale, SIZE * scale), (0, 0, 0, 0))
    ld = ImageDraw.Draw(layer)
    layers = [
        ([(0, 196), (52, 150), (94, 178), (148, 116), (204, 172), (252, 138), (320, 186), (320, 320), (0, 320)], (42, 68, 98, 235)),
        ([(0, 232), (44, 196), (100, 228), (160, 166), (214, 216), (270, 178), (320, 214), (320, 320), (0, 320)], (28, 52, 82, 245)),
        ([(0, 276), (70, 236), (126, 268), (190, 224), (252, 268), (320, 242), (320, 320), (0, 320)], (15, 34, 58, 255)),
    ]
    for pts, color in layers:
        ld.polygon([(x * scale, y * scale) for x, y in pts], fill=color)
    # snow caps on the two tallest peaks
    ld.polygon([(148 * scale, 116 * scale), (126 * scale, 144 * scale), (140 * scale, 139 * scale),
                (149 * scale, 150 * scale), (160 * scale, 138 * scale), (170 * scale, 146 * scale)],
               fill=(208, 228, 242, 225))
    ld.polygon([(160 * scale, 166 * scale), (134 * scale, 200 * scale), (150 * scale, 190 * scale),
                (160 * scale, 202 * scale), (172 * scale, 188 * scale), (184 * scale, 198 * scale)],
               fill=(188, 214, 232, 220))
    # valley mist
    layer = Image.alpha_composite(layer, _glow_layer((SIZE * scale, SIZE * scale), (160 * scale, 270 * scale), 220 * scale, (190, 216, 236), 0.22))
    layer = layer.resize((SIZE, SIZE), Image.LANCZOS)
    img = Image.alpha_composite(img, layer)
    return img.convert("RGB")


def _bd_graphite() -> "Image.Image":
    img = _gradient((SIZE, SIZE), (13, 14, 19), (31, 33, 43)).convert("RGBA")
    img = Image.alpha_composite(img, _glow_layer((SIZE, SIZE), (60, 40), 240, (120, 132, 160), 0.20))
    scale = 2
    layer = Image.new("RGBA", (SIZE * scale, SIZE * scale), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    # diagonal weave
    for i in range(-SIZE, SIZE * 2, 14):
        x = i * scale
        alpha = 16 + (abs(i) % 9)
        d.line([(x, 0), (x + SIZE * scale, SIZE * scale)], fill=(255, 255, 255, alpha), width=scale)
    for i in range(-SIZE, SIZE * 2, 22):
        x = i * scale
        d.line([(x, 0), (x + SIZE * scale, SIZE * scale)], fill=(10, 12, 18, 60), width=2 * scale)
    # brighter highlight diagonals
    for offset, alpha, width in [(-120, 50, 2), (30, 70, 2), (170, 40, 3)]:
        x = offset * scale
        d.line([(x, 0), (x + SIZE * scale, SIZE * scale)], fill=(196, 214, 236, alpha), width=width * scale)
    # geometric diamond
    cx, cy, r = 160 * scale, 160 * scale, 94 * scale
    d.polygon([(cx, cy - r), (cx + r, cy), (cx, cy + r), (cx - r, cy)], outline=(230, 238, 250, 130), width=2 * scale)
    r2 = 66 * scale
    d.polygon([(cx, cy - r2), (cx + r2, cy), (cx, cy + r2), (cx - r2, cy)], outline=(34, 211, 238, 120), width=2 * scale)
    d.line([(cx - r - 26 * scale, cy), (cx - r2 - 12 * scale, cy)], fill=(160, 176, 200, 90), width=2 * scale)
    d.line([(cx + r2 + 12 * scale, cy), (cx + r + 26 * scale, cy)], fill=(160, 176, 200, 90), width=2 * scale)
    layer = layer.resize((SIZE, SIZE), Image.LANCZOS)
    img = Image.alpha_composite(img, layer)
    # vignette
    img = Image.alpha_composite(img, _glow_layer((SIZE, SIZE), (160, 160), 240, (5, 6, 10), 0.30))
    return img.convert("RGB")


_BACKDROPS = {
    "aurora": _bd_aurora,
    "solar": _bd_solar,
    "abyss": _bd_abyss,
    "orchid": _bd_orchid,
    "glacier": _bd_glacier,
    "graphite": _bd_graphite,
}


def library_meta() -> list[dict]:
    return [
        {
            **item,
            "preview_url": f"/api/library/{item['id']}.png",
        }
        for item in LIBRARY
    ]


def _fit_cover(img: "Image.Image", resolution: tuple[int, int]) -> "Image.Image":
    """Scale-to-cover and centre-crop an image for the target panel aspect."""
    res = _normalize_resolution(resolution)
    if img.size == res:
        return img
    iw, ih = img.size
    scale = max(res[0] / iw, res[1] / ih)
    nw, nh = max(res[0], int(round(iw * scale))), max(res[1], int(round(ih * scale)))
    resized = img.resize((nw, nh), Image.LANCZOS)
    left = max(0, (nw - res[0]) // 2)
    top = max(0, (nh - res[1]) // 2)
    return resized.crop((left, top, left + res[0], top + res[1]))


def render_backdrop(item_id: str, resolution: tuple[int, int] = LCD_RESOLUTION) -> "Image.Image":
    _require_pil()
    fn = _BACKDROPS.get(item_id)
    if fn is None:
        raise KeyError(f"Unknown backdrop: {item_id}")
    return _fit_cover(fn(), resolution)


# ---------------------------------------------------------------------------
# Pixel packing & rotation
# ---------------------------------------------------------------------------


def rotate_cw(img: "Image.Image", orientation: int) -> "Image.Image":
    """Rotate an uploaded image to match the cooler's orientation setting."""
    code = (int(orientation) // 90) % 4
    if code == 0:
        return img
    # PIL rotate() is counter-clockwise, so -90 * code is clockwise.
    return img.rotate(code * -90, expand=False)


def prepare_raw_pixels(img: "Image.Image", orientation: int,
                       resolution: tuple[int, int] = LCD_RESOLUTION) -> bytes:
    """RGB(A) image -> rotated raw RGBX bytes (R, G, B, 0 per pixel)."""
    _require_pil()
    rgb = img.convert("RGB")
    if rgb.size != resolution:
        rgb = rgb.resize(resolution, Image.LANCZOS)
    rgb = rotate_cw(rgb, orientation)
    raw = rgb.tobytes()
    out = bytearray(len(raw) * 4 // 3)
    # Insert a zero byte after every RGB triple.
    out[0::4] = raw[0::3]
    out[1::4] = raw[1::3]
    out[2::4] = raw[2::3]
    return bytes(out)


def load_static_png(data: bytes, resolution: tuple[int, int] = LCD_RESOLUTION) -> "Image.Image":
    """Decode a base64-uploaded static image (PNG/JPEG/WebP), resized for the LCD."""
    import io

    _require_pil()
    res = _normalize_resolution(resolution)
    try:
        with Image.open(io.BytesIO(data)) as im:
            im.load()
            return im.convert("RGB").resize(res, Image.LANCZOS)
    except Exception as exc:
        raise RendererError(f"Could not read that image: {exc}") from exc


def prepare_gif(data: bytes, orientation: int,
                 resolution: tuple[int, int] = LCD_RESOLUTION) -> tuple[bytes, dict]:
    """Resize/rotate/optimise an animated GIF for the LCD.

    Returns (gif_bytes, info).  Raises RendererError if it cannot fit the
    cooler's ~24 MB memory limit.
    """
    import io

    _require_pil()
    source = io.BytesIO(data)
    try:
        with Image.open(source) as gif:
            if (gif.format or "").upper() != "GIF":
                raise RendererError("That file is not a GIF")
            n_frames = getattr(gif, "n_frames", 1)
            frames = []
            durations = []
            for idx in range(n_frames):
                gif.seek(idx)
                frame = gif.convert("RGBA").resize(resolution, Image.LANCZOS).rotate(
                    ((int(orientation) // 90) % 4) * -90, expand=False
                )
                frames.append(frame)
                durations.append(gif.info.get("duration", 100))
            loop = gif.info.get("loop", 0)
    except RendererError:
        raise
    except Exception as exc:
        raise RendererError(f"Could not read that GIF: {exc}") from exc

    if not frames:
        raise RendererError("The GIF has no frames")

    # Keep the frame count sane to stay within device memory.
    def encode(selected: list[int], dispose: int) -> bytes:
        out_frames = []
        for i in selected:
            fr = frames[i]
            # Composite on black so transparency doesn't turn into noise.
            bg = Image.new("RGB", resolution, (0, 0, 0))
            bg.paste(fr, mask=fr.split()[3])
            out_frames.append(bg.convert("P", palette=Image.ADAPTIVE, colors=256))
        buf = io.BytesIO()
        saved = out_frames[0]
        saved.info["loop"] = loop
        saved.info["duration"] = durations[selected[0]]
        saved.save(
            buf,
            format="GIF",
            interlace=False,
            save_all=True,
            append_images=out_frames[1:],
            loop=loop,
            duration=[max(20, int(durations[i])) for i in selected],
            disposal=dispose,
            optimize=True,
        )
        return buf.getvalue()

    all_indices = list(range(len(frames)))
    max_bytes = 24_300_000
    encoded = encode(all_indices, 2)
    dropped = 0
    if len(encoded) > max_bytes and len(frames) > 12:
        # Drop every other frame (halves smoothness, preserves duration).
        indices = all_indices[::2]
        dropped = len(frames) - len(indices)
        if dropped > 0:
            durations = [d * 2 for d in durations]
        encoded = encode(indices, 2)
    if len(encoded) > max_bytes:
        raise RendererError(
            f"This GIF is {len(encoded) / 1_000_000:.1f} MB after fitting to "
            f"{resolution[0]}×{resolution[1]}, which exceeds the cooler's ~24 MB LCD memory. "
            "Try a shorter or lower-frame-rate GIF."
        )
    info = {
        "frames": len(frames),
        "encoded_frames": len(indices) if dropped else len(frames),
        "duration_ms": sum(durations[: len(indices)]) if dropped else sum(durations),
        "bytes": len(encoded),
    }
    return encoded, info


def render_gif_first_frame(data: bytes, resolution: tuple[int, int] = LCD_RESOLUTION) -> Optional["Image.Image"]:
    import io

    _require_pil()
    try:
        with Image.open(io.BytesIO(data)) as gif:
            gif.seek(0)
            return gif.convert("RGB").resize(_normalize_resolution(resolution), Image.LANCZOS)
    except Exception:
        return None


def live_template_meta() -> list[dict]:
    return list(LIVE_TEMPLATES)
