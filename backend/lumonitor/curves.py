"""Pump and fan curve validation and interpolation."""

from __future__ import annotations

from typing import Iterable, Optional

from .constants import (
    CHANNELS,
    CRITICAL_TEMP_C,
    CURVE_MIN_TEMP_C,
    CURVE_POINT_COUNT,
    MAX_CURVE_POINTS,
    MAX_USER_TEMP_C,
    PRESETS,
)


def _clamp(value: float, low: int, high: int) -> int:
    return int(max(low, min(high, round(value))))


def clean_points(points: Iterable, channel: str) -> list[list[int]]:
    """Validate and normalize user curve points.

    Points are (liquid temperature in C, duty in percent). User points stop at
    58 C; the last degree up to 59 C / 100 % is owned by the safety ramp.
    """
    if channel not in CHANNELS:
        raise ValueError("Unknown channel")
    ch = CHANNELS[channel]
    dmin, dmax = ch["min_duty"], ch["max_duty"]

    cleaned: list[tuple[int, int]] = []
    try:
        raw = list(points)
    except TypeError as exc:
        raise ValueError("Curve points must be a list of [temperature, duty] pairs") from exc
    if len(raw) < 2 or len(raw) > MAX_CURVE_POINTS:
        raise ValueError(f"A curve needs between 2 and {MAX_CURVE_POINTS} points")

    for idx, item in enumerate(raw, start=1):
        if not isinstance(item, (list, tuple)) or len(item) != 2:
            raise ValueError(f"Point {idx} must be [temperature, duty]")
        try:
            temp = float(item[0])
            duty = float(item[1])
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Point {idx} contains a non-numeric value") from exc
        if temp != temp or duty != duty:  # NaN
            raise ValueError(f"Point {idx} contains an invalid value")
        if temp < CURVE_MIN_TEMP_C or temp > MAX_USER_TEMP_C:
            raise ValueError(
                f"Point {idx}: temperature must be between {CURVE_MIN_TEMP_C} and {MAX_USER_TEMP_C} C"
            )
        if duty < dmin or duty > dmax:
            raise ValueError(f"Point {idx}: pump duty must be between {dmin} and {dmax}%"
                             if channel == "pump" else
                             f"Point {idx}: duty must be between {dmin} and {dmax}%")
        cleaned.append((round(temp), _clamp(duty, dmin, dmax)))

    cleaned.sort(key=lambda p: p[0])
    for a, b in zip(cleaned, cleaned[1:]):
        if a[0] == b[0]:
            raise ValueError(f"Only one point can exist at {a[0]} C")
    return [[t, d] for t, d in cleaned]


def _duty_from_clean(pts: list[list[int]], channel: str, t: float) -> int:
    ch = CHANNELS[channel]
    dmin, dmax = ch["min_duty"], ch["max_duty"]
    if t <= pts[0][0]:
        return _clamp(pts[0][1], dmin, dmax)
    if t >= CRITICAL_TEMP_C:
        return 100
    last_t, last_d = pts[-1]
    if t > last_t:
        # Linear ramp from the final user point up to 59 C / 100 %.
        span = CRITICAL_TEMP_C - last_t
        frac = (t - last_t) / span
        return _clamp(last_d + (100 - last_d) * frac, dmin, dmax)
    for (t0, d0), (t1, d1) in zip(pts, pts[1:]):
        if t0 <= t <= t1:
            if t1 == t0:
                return _clamp(d1, dmin, dmax)
            frac = (t - t0) / (t1 - t0)
            return _clamp(d0 + (d1 - d0) * frac, dmin, dmax)
    return _clamp(pts[-1][1], dmin, dmax)


def interpolate_duties(points: Iterable, channel: str) -> list[int]:
    """Expand user points into the 40 duties the cooler expects (20..59 C).

    The last entry (59 C) is always 100 %. If the user's curve ends below
    100 %, it ramps smoothly into that safety point.
    """
    pts = clean_points(points, channel)
    duties = [_duty_from_clean(pts, channel, t) for t in range(CURVE_MIN_TEMP_C, CRITICAL_TEMP_C + 1)]
    assert len(duties) == CURVE_POINT_COUNT
    duties[-1] = 100
    return duties


def duty_at(points: Iterable, channel: str, temp_c: Optional[float] = None,
            liquid_temp_c: Optional[float] = None) -> int:
    """Evaluate a curve at one liquid temperature (used by host-driven devices)."""
    if temp_c is None:
        temp_c = liquid_temp_c
    pts = clean_points(points, channel)
    if temp_c is None:
        return 100
    return _duty_from_clean(pts, channel, float(temp_c))


def fixed_duties(duty: float, channel: str) -> list[int]:
    """Fixed duty as a flat 40-point curve with 100 % at the critical temp."""
    if channel not in CHANNELS:
        raise ValueError("Unknown channel")
    ch = CHANNELS[channel]
    dmin, dmax = ch["min_duty"], ch["max_duty"]
    try:
        value = float(duty)
    except (TypeError, ValueError) as exc:
        raise ValueError("Duty must be a number") from exc
    if value != value:
        raise ValueError("Duty must be a number")
    if value < dmin or value > dmax:
        if channel == "pump":
            raise ValueError(f"Pump duty must be between {dmin} and {dmax}%")
        raise ValueError(f"Fan duty must be between {dmin} and {dmax}%")
    d = _clamp(value, dmin, dmax)
    return [d] * (CURVE_POINT_COUNT - 1) + [100]


def detect_preset(points: Iterable, channel: str) -> str:
    """Return the matching preset id, or 'custom'."""
    try:
        pts = clean_points(points, channel)
    except ValueError:
        return "custom"
    for preset_id, preset in PRESETS.get(channel, {}).items():
        if [list(p) for p in preset["points"]] == pts:
            return preset_id
    return "custom"


def preset_points(channel: str, preset: str) -> list[list[int]]:
    if channel not in PRESETS or preset not in PRESETS[channel]:
        raise ValueError("Unknown preset")
    return [list(p) for p in PRESETS[channel][preset]["points"]]
