"""Unified multi-vendor device profiles (USB VID/PID -> capabilities)."""

from __future__ import annotations

import copy
from typing import Any, Optional

from .constants import DEVICE_PROFILES, profile_for_pid

NZXT_VENDOR_ID = 0x1E71
ASUS_VENDOR_ID = 0x0B05

# ASUS Ryujin III family.  Cooling/telemetry follows the community liquidctl
# driver; LCD framebuffer support follows the Ryujin III screen protocol
# (320x240 BGR for 360/EVA/White, 640x480 RGB for Extreme).
_ASUS_COMMON = {
    "vendor": "ASUS",
    "vendor_id": ASUS_VENDOR_ID,
    "driver": "asus_ryujin",
    "family": "ASUS Ryujin III",
    "shape": "rect",
    "screen_mm": 88.9,
    "screen_in": 3.5,
    "screen_shape_name": "rectangular",
    "bulk_chunk": 64 * 1024,
    "lcd_mode": "framebuffer",
    "lcd_format": 0,
    "supports_gif": False,
    "curve_style": "asus",
    "stored_curves": False,
    "host_curves": True,
    "verified": False,
    "temp_offset": 5,
    "pump_speed_offset": 7,
    "pump_fan_speed_offset": 10,
    "duty_channel": 1,
    "bulk_interface": 0,
    "bulk_endpoint": 0x01,
}

_OTHER_PROFILES: dict[tuple[int, int], dict[str, Any]] = {
    (ASUS_VENDOR_ID, 0x1AA2): {
        **_ASUS_COMMON,
        "pid": 0x1AA2,
        "key": "ryujin3_360",
        "model": "Ryujin III 360",
        "short_model": "Ryujin III 360",
        "resolution": (320, 240),
        "screen_label": '3.5" LCD',
        "lcd_pixel_order": "bgr",
    },
    (ASUS_VENDOR_ID, 0x1ADA): {
        **_ASUS_COMMON,
        "pid": 0x1ADA,
        "key": "ryujin3_white",
        "model": "Ryujin III White",
        "short_model": "Ryujin III White",
        "resolution": (320, 240),
        "screen_label": '3.5" LCD',
        "lcd_pixel_order": "bgr",
    },
    (ASUS_VENDOR_ID, 0x1ADE): {
        **_ASUS_COMMON,
        "pid": 0x1ADE,
        "key": "ryujin3_eva",
        "model": "Ryujin III EVA",
        "short_model": "Ryujin III EVA",
        "resolution": (320, 240),
        "screen_label": '3.5" LCD',
        "lcd_pixel_order": "bgr",
    },
    (ASUS_VENDOR_ID, 0x1BCB): {
        **_ASUS_COMMON,
        "pid": 0x1BCB,
        "key": "ryujin3_extreme",
        "model": "Ryujin III Extreme",
        "short_model": "Ryujin III Extreme",
        "resolution": (640, 480),
        "screen_label": '3.5" LCD',
        "lcd_pixel_order": "rgb",
    },
}


def _with_nzxt_fields(profile: dict) -> dict:
    out = copy.deepcopy(profile)
    out.update(
        vendor="NZXT",
        vendor_id=NZXT_VENDOR_ID,
        driver="nzxt",
        stored_curves=True,
        host_curves=False,
        lcd_pixel_order="rgba",
    )
    return out


def _all_profiles() -> dict[tuple[int, int], dict]:
    merged: dict[tuple[int, int], dict] = {}
    for pid in DEVICE_PROFILES:
        merged[(NZXT_VENDOR_ID, pid)] = _with_nzxt_fields(profile_for_pid(pid))
    for key, profile in _OTHER_PROFILES.items():
        merged[key] = copy.deepcopy(profile)
    return merged


ALL_PROFILES = _all_profiles()


def profile_for_usb(vendor_id: int, product_id: int) -> Optional[dict]:
    profile = ALL_PROFILES.get((int(vendor_id), int(product_id)))
    return copy.deepcopy(profile) if profile else None


def profile_by_key(key: str) -> Optional[dict]:
    for profile in ALL_PROFILES.values():
        if profile.get("key") == key:
            return copy.deepcopy(profile)
    return None


def profile_for_demo(value: Any) -> dict:
    """Resolve a demo profile from pid, profile key, profile dict or None."""
    if isinstance(value, dict) and value.get("resolution"):
        return copy.deepcopy(value)
    if isinstance(value, str):
        found = profile_by_key(value)
        if found:
            return found
        try:
            value = int(value, 16) if value.startswith("0x") else int(value)
        except ValueError:
            value = None
    if isinstance(value, int):
        for (vid, pid), profile in ALL_PROFILES.items():
            if pid == value and vid == NZXT_VENDOR_ID:
                return copy.deepcopy(profile)
        for (vid, pid), profile in ALL_PROFILES.items():
            if pid == value:
                return copy.deepcopy(profile)
    return _with_nzxt_fields(profile_for_pid(0x3008))


def supported_usb_ids() -> list[tuple[int, int]]:
    return sorted(ALL_PROFILES.keys())


def is_nzxt(profile: dict) -> bool:
    return profile.get("vendor_id") == NZXT_VENDOR_ID
