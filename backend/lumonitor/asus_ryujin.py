"""ASUS Ryujin III liquid cooler transport (HID telemetry/cooling + LCD bulk frames).

Protocol adapted from the community liquidctl ``asus_ryujin`` driver and the
Ryujin III screen framebuffer protocol.  HID reports are 65 bytes with report
id ``0xEC``; the LCD is written through bulk OUT endpoint 0x01 and flushed
with HID command 0x7F.  Cooling is host-driven (fixed duties); curves are
evaluated by the controller and sent as duties.
"""

from __future__ import annotations

import glob
import os
import threading
import time
from typing import Optional

from . import device_profiles
from .hardware import (
    DevicePathInfo,
    KrakenError,
    ProtocolError,
    UnsupportedFeatureError,
    _BulkChannel,
    _HidChannel,
    _read_sysfs,
)

_REPORT_SIZE = 65
_PREFIX = 0xEC

_REQ_FIRMWARE = (0x82, 0x02)
_REQ_STATUS = (0x99, 0x19)
_REQ_DUTY = (0x9A, 0x1A)
_CMD_SET_COOLER_SPEED = 0x1A
_CMD_SWITCH_DISPLAY_MODE = 0x51
_CMD_SET_DISPLAY_OPTION = 0x5C
_CMD_FLUSH_FRAMEBUFFER = 0x7F
_DISPLAY_MODE_ANIMATION = 0x04
_DISPLAY_MODE_FRAMEBUFFER = 0x20


def _u16le(buf, offset: int) -> int:
    return int(buf[offset]) | (int(buf[offset + 1]) << 8)


class AsusRyujinDevice:
    """ASUS Ryujin III (360 / White / EVA / Extreme) cooler."""

    def __init__(self, info: DevicePathInfo):
        self.info = info
        self.vendor_id = info.vendor_id if info.vendor_id else device_profiles.ASUS_VENDOR_ID
        self.product_id = info.product_id
        self.profile = device_profiles.profile_for_usb(self.vendor_id, self.product_id) or device_profiles.profile_for_demo(self.product_id)
        self._hid: Optional[_HidChannel] = None
        self._bulk: Optional[_BulkChannel] = None
        self._io_lock = threading.RLock()
        self._firmware: Optional[str] = None
        self._lcd_width, self._lcd_height = self.profile["resolution"]
        self._brightness = 50
        self._orientation = 0
        self._last_temp_c: Optional[float] = None
        self._last_fixed: dict[str, int] = {}
        self._last_error: Optional[str] = None
        self._streaming = False

    # -- lifecycle ---------------------------------------------------------

    @property
    def is_open(self) -> bool:
        return self._hid is not None and self._hid.fd is not None

    def open(self) -> None:
        with self._io_lock:
            if self.is_open:
                return
            candidates = list(self.info.hidraw_candidates or [])
            if self.info.hidraw_node and self.info.hidraw_node not in candidates:
                candidates.insert(0, self.info.hidraw_node)
            if not candidates:
                raise KrakenError("No hidraw node found for the ASUS cooler")
            last_error: Optional[Exception] = None
            for node in candidates:
                hid: Optional[_HidChannel] = None
                try:
                    hid = _HidChannel(node, report_size=_REPORT_SIZE)
                    self._hid = hid
                    hid.drain()
                    msg = self._request(*_REQ_FIRMWARE)
                    raw = bytes(msg[3:18]).split(b"\x00", 1)[0]
                    self._firmware = raw.decode("ascii", errors="replace").strip() or None
                    self.info.hidraw_node = node
                    self.info.hidraw_name = os.path.basename(node)
                    return
                except Exception as exc:  # try the next HID interface candidate
                    last_error = exc
                    if hid is not None:
                        hid.close()
                    self._hid = None
            if isinstance(last_error, KrakenError):
                raise last_error
            raise KrakenError(f"Could not initialize the ASUS cooler: {last_error}")

    def close(self) -> None:
        with self._io_lock:
            if self._bulk is not None:
                try:
                    self._bulk.close()
                except Exception:
                    pass
                self._bulk = None
            if self._hid is not None:
                try:
                    self._hid.close()
                except Exception:
                    pass
                self._hid = None
            self._streaming = False

    @property
    def firmware(self) -> Optional[str]:
        return self._firmware

    # -- HID transport -----------------------------------------------------

    def _ensure_hid(self) -> _HidChannel:
        if self._hid is None or self._hid.fd is None:
            raise KrakenError("Device is not open")
        return self._hid

    def _send(self, payload) -> None:
        data = bytes([_PREFIX]) + bytes(payload)
        self._ensure_hid().write(data)

    def _request(self, request_header: int, response_header: int, timeout: float = 1.0, retries: int = 1) -> bytes:
        hid = self._ensure_hid()
        data = bytes([_PREFIX, request_header & 0xFF])
        for _attempt in range(retries + 1):
            hid.drain()
            hid.write(data)
            deadline = time.monotonic() + timeout
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                reply = hid.read(remaining)
                if reply is None:
                    break
                if len(reply) >= 3 and reply[0] == _PREFIX and reply[1] == response_header:
                    return reply
        raise ProtocolError(
            f"No matching reply from the ASUS cooler for command {request_header:#04x}"
        )

    # -- telemetry ---------------------------------------------------------

    def _get_cooler_duty(self) -> tuple[int, int]:
        msg = self._request(*_REQ_DUTY)
        return int(msg[4]), int(msg[5])

    def _get_cooler_status(self) -> tuple[float, int, int]:
        msg = self._request(*_REQ_STATUS)
        temp_off = int(self.profile.get("temp_offset", 5))
        pump_off = int(self.profile.get("pump_speed_offset", 7))
        fan_off = int(self.profile.get("pump_fan_speed_offset", 10))
        temp_c = round(msg[temp_off] + msg[temp_off + 1] / 10.0, 1)
        pump_rpm = _u16le(msg, pump_off)
        fan_rpm = _u16le(msg, fan_off)
        return temp_c, pump_rpm, fan_rpm

    def get_status_direct(self) -> dict:
        with self._io_lock:
            pump_duty, fan_duty = self._get_cooler_duty()
            temp_c, pump_rpm, fan_rpm = self._get_cooler_status()
            self._last_temp_c = temp_c
            return {
                "liquid_temp_c": temp_c,
                "pump_rpm": pump_rpm,
                "pump_duty": pump_duty,
                "fan_rpm": fan_rpm,
                "fan_duty": fan_duty,
            }

    def get_lcd_info(self) -> dict:
        with self._io_lock:
            return {
                "brightness": self._brightness,
                "orientation": self._orientation,
                "orientation_code": self._orientation // 90,
                "width": self._lcd_width,
                "height": self._lcd_height,
            }

    def set_lcd_settings(self, *, brightness: Optional[int] = None, orientation: Optional[int] = None) -> dict:
        with self._io_lock:
            info = self.get_lcd_info()
            new_brightness = info["brightness"] if brightness is None else int(brightness)
            new_orientation = info["orientation"] if orientation is None else int(orientation)
            if not 0 <= new_brightness <= 100:
                raise ValueError("Brightness must be between 0 and 100")
            if new_orientation not in (0, 90, 180, 270):
                raise ValueError("Orientation must be 0, 90, 180 or 270 degrees")
            code = new_orientation // 90
            # EC 5C 01 00 00 <orientation> 00 <brightness>
            self._send([_CMD_SET_DISPLAY_OPTION, 0x01, 0x00, 0x00, code, 0x00, new_brightness])
            self._brightness = new_brightness
            self._orientation = new_orientation
            return {
                "brightness": new_brightness,
                "orientation": new_orientation,
                "orientation_code": code,
                "width": self._lcd_width,
                "height": self._lcd_height,
            }

    # -- cooling -----------------------------------------------------------

    def set_fixed_speed(self, channel: str, duty: float) -> None:
        if channel not in ("pump", "fan"):
            raise ValueError("Unknown ASUS cooling channel")
        clean = int(round(max(0.0, min(100.0, float(duty)))))
        with self._io_lock:
            if self._last_fixed.get(channel) == clean:
                return
            pump_duty, fan_duty = self._get_cooler_duty()
            if channel == "pump":
                pump_duty = clean
            else:
                fan_duty = clean
            # Keep the paired duty in sync with what the cooler currently runs.
            self._send([_CMD_SET_COOLER_SPEED, int(self.profile.get("duty_channel", 1)), pump_duty, fan_duty])
            self._last_fixed[channel] = clean

    def set_speed_curve(self, channel: str, duties: list[int]) -> None:
        """Host-curve compatibility: use the last known liquid temperature."""
        if channel not in ("pump", "fan"):
            raise ValueError("Unknown ASUS cooling channel")
        if not duties:
            raise ValueError("Expected duty curve points")
        temp = self._last_temp_c
        if temp is None:
            idx = 0
        else:
            idx = max(0, min(len(duties) - 1, int(round(temp)) - 20))
        self.set_fixed_speed(channel, duties[idx])

    # -- LCD ---------------------------------------------------------------

    def _bulk_interface(self) -> int:
        usb_sysfs = getattr(self.info, "usb_sysfs", "") or ""
        if usb_sysfs:
            for iface in sorted(glob.glob(usb_sysfs + ":*")):
                cls = _read_sysfs(os.path.join(iface, "bInterfaceClass"))
                if cls and cls.lower() != "03":
                    num = _read_sysfs(os.path.join(iface, "bInterfaceNumber"))
                    try:
                        return int(num or os.path.basename(iface).rsplit(".", 1)[-1], 16)
                    except ValueError:
                        continue
        return int(self.profile.get("bulk_interface", 0))

    def _ensure_bulk(self) -> _BulkChannel:
        if self._bulk is None:
            interface = self._bulk_interface()
            endpoint = int(self.profile.get("bulk_endpoint", 0x01))
            self._bulk = _BulkChannel(self.info.usb_node, interface=interface, endpoint=endpoint)
        return self._bulk

    def show_liquid_screen(self) -> None:
        with self._io_lock:
            self._send([_CMD_SWITCH_DISPLAY_MODE, _DISPLAY_MODE_ANIMATION])
            self._streaming = False

    def _write_framebuffer(self, pixels: bytes) -> None:
        self._send([_CMD_SWITCH_DISPLAY_MODE, _DISPLAY_MODE_FRAMEBUFFER])
        time.sleep(0.08)
        bulk = self._ensure_bulk()
        chunk = max(1024, int(self.profile.get("bulk_chunk", 64 * 1024)))
        for offset in range(0, len(pixels), chunk):
            bulk.write(pixels[offset:offset + chunk])
        self._send([_CMD_FLUSH_FRAMEBUFFER, 0x03, 0x00, 0x84, 0x03])
        time.sleep(0.02)

    def upload_screen(self, payload: bytes, kind: str) -> dict:
        if kind != "raw":
            raise UnsupportedFeatureError(
                "This ASUS cooler accepts live/static frames but not firmware GIF files."
            )
        data = bytes(payload)
        width, height = self._lcd_width, self._lcd_height
        if len(data) != width * height * 4:
            raise ValueError(f"Raw LCD frame must be {width * height * 4} bytes")
        red = data[0::4]
        green = data[1::4]
        blue = data[2::4]
        out = bytearray(width * height * 3)
        order = self.profile.get("lcd_pixel_order", "bgr")
        if order == "rgb":
            out[0::3] = red
            out[1::3] = green
            out[2::3] = blue
        else:
            out[0::3] = blue
            out[1::3] = green
            out[2::3] = red
        with self._io_lock:
            try:
                self._write_framebuffer(bytes(out))
            except Exception as exc:
                self._streaming = False
                self._last_error = str(exc)
                raise
            self._streaming = True
            return {
                "bucket": None,
                "size_kib": (len(out) + 1023) // 1024,
                "kind": "raw",
                "format": "framebuffer",
            }
