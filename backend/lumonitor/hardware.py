"""Low-level NZXT Kraken LCD transport (hidraw + usbfs) and protocol.

Supports the NZXT Kraken LCD families listed in ``DEVICE_PROFILES``: the Z3
family (bucketed RGBX/GIF uploads) and the 2023 / 2023 Elite / 2024 Elite /
Plus families (bucket-free streaming in RGB565, BGR888 or Q565).

Only the Python standard library is used.  Interface 1 (HID) stays bound to
the kernel and is accessed through /dev/hidrawN; interface 0 (vendor specific,
bulk OUT endpoint 0x02) is driven through usbfs ioctls.

Protocol notes
--------------
* Every HID report is 64 bytes: byte 0 is the report ID, byte 1 the
  sub-command.  Replies echo (report ID + 1, sub-command) and carry a result
  code in byte 14 (0x01 = accepted).  Unsolicited reports are skipped.
* LCD content is uploaded to 16 memory buckets over the bulk endpoint:
  HID arm commands, a 20-byte bulk header as its own transfer, then 512-byte
  bulk transfers of the payload.  The bucket that is currently shown cannot be
  deleted, so live updates alternate between two buckets.
"""

from __future__ import annotations

import ctypes
import errno
import fcntl
import glob
import os
import select
import struct
import threading
import time
from dataclasses import dataclass, asdict, field
from typing import Optional

from . import q565
from .constants import (
    BULK_BUFFER_SIZE,
    CHANNELS,
    CRITICAL_TEMP_C,
    CURVE_MIN_TEMP_C,
    CURVE_POINT_COUNT,
    DEVICE_PROFILES,
    LCD_MAX_GIF_BYTES,
    LCD_RESOLUTION,
    LCD_TOTAL_MEMORY_KIB,
    PRODUCT_ID,
    SUPPORTED_PRODUCT_IDS,
    VENDOR_ID,
    profile_for_pid,
)
from .sensors import find_kraken_hwmon

REPORT_SIZE = 64
BUCKET_COUNT = 16
BUCKET_SLOT_KIB = 512  # fixed regions for buckets 0 and 1 (static/live frames)

_MAGIC = bytes([0x12, 0xFA, 0x01, 0xE8, 0xAB, 0xCD, 0xEF, 0x98, 0x76, 0x54, 0x32, 0x10])
_KIND_GIF = 0x01
_KIND_RAW = 0x02
_OK = 0x01


class KrakenError(Exception):
    """Base error for device access and protocol failures."""


class DeviceNotFound(KrakenError):
    pass


class PermissionProblem(KrakenError):
    pass


class ProtocolError(KrakenError):
    pass


def _read_sysfs(path: str) -> str:
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            return fh.read().strip()
    except OSError:
        return ""


def _read_int_sysfs(path: str, base: int = 10) -> Optional[int]:
    value = _read_sysfs(path)
    if not value:
        return None
    try:
        return int(value, base)
    except ValueError:
        return None


# ---------------------------------------------------------------------------
# Discovery
# ---------------------------------------------------------------------------


@dataclass
class DevicePathInfo:
    product_id: int = PRODUCT_ID
    vendor_id: int = VENDOR_ID
    usb_sysfs: str = ""
    busnum: int = 0
    devnum: int = 0
    serial: str = ""
    product: str = ""
    manufacturer: str = ""
    bcd_device: str = ""
    hidraw_name: str = ""
    hidraw_node: str = ""
    usb_node: str = ""
    hid_device_real: str = ""
    hid_driver: str = ""
    hwmon_dir: Optional[str] = None
    hwmon_name: str = ""
    hidraw_ok: bool = False
    usb_ok: bool = False
    access: str = "not_found"
    hidraw_candidates: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        data = asdict(self)
        data.pop("usb_sysfs", None)
        data.pop("hid_device_real", None)
        data.pop("hidraw_candidates", None)
        return data


def _find_hidraws(usb_sysfs: str) -> list[tuple[str, str, str, str]]:
    """Return all HID raw nodes as (name, sysfs dir, HID dev realpath, interface)."""
    results: list[tuple[str, str, str, str]] = []
    for iface in sorted(glob.glob(os.path.join(usb_sysfs, os.path.basename(usb_sysfs) + ":*"))):
        if _read_sysfs(os.path.join(iface, "bInterfaceClass")) != "03":
            continue
        for hidraw_sysfs in sorted(glob.glob(os.path.join(iface, "*", "hidraw", "hidraw*"))):
            hiddev = os.path.realpath(os.path.dirname(os.path.dirname(hidraw_sysfs)))
            if _read_sysfs(os.path.join(hidraw_sysfs, "dev")):
                results.append((os.path.basename(hidraw_sysfs), hidraw_sysfs, hiddev, os.path.basename(iface)))
    return results


def _find_hidraw(usb_sysfs: str) -> tuple[Optional[str], Optional[str], str]:
    """Return (hidraw name, hidraw sysfs dir, HID device realpath)."""
    nodes = _find_hidraws(usb_sysfs)
    if nodes:
        name, hidraw_sysfs, hiddev, _iface = nodes[0]
        return name, hidraw_sysfs, hiddev
    return None, None, ""


def find_kraken() -> Optional[DevicePathInfo]:
    """Locate the first supported NZXT Kraken LCD cooler and its device nodes."""
    for path in sorted(glob.glob("/sys/bus/usb/devices/*")):
        vid = _read_sysfs(os.path.join(path, "idVendor"))
        if not vid:
            continue
        pid = _read_sysfs(os.path.join(path, "idProduct"))
        try:
            pid_int = int(pid, 16)
            if int(vid, 16) != VENDOR_ID or pid_int not in DEVICE_PROFILES:
                continue
        except ValueError:
            continue

        busnum = _read_int_sysfs(os.path.join(path, "busnum")) or 0
        devnum = _read_int_sysfs(os.path.join(path, "devnum")) or 0
        info = DevicePathInfo(
            product_id=pid_int,
            usb_sysfs=os.path.realpath(path),
            busnum=busnum,
            devnum=devnum,
            serial=_read_sysfs(os.path.join(path, "serial")),
            product=_read_sysfs(os.path.join(path, "product")),
            manufacturer=_read_sysfs(os.path.join(path, "manufacturer")),
            bcd_device=_read_sysfs(os.path.join(path, "bcdDevice")),
            usb_node=f"/dev/bus/usb/{busnum:03d}/{devnum:03d}" if busnum and devnum else "",
        )
        nodes = _find_hidraws(path)
        hidraw_name = nodes[0][0] if nodes else None
        hiddev = nodes[0][2] if nodes else ""
        info.vendor_id = VENDOR_ID
        info.hidraw_name = hidraw_name or ""
        info.hidraw_node = f"/dev/{hidraw_name}" if hidraw_name else ""
        info.hidraw_candidates = [f"/dev/{node[0]}" for node in nodes]
        info.hid_device_real = hiddev
        if hiddev:
            hid_driver_link = os.path.join(hiddev, "driver")
            if os.path.islink(hid_driver_link):
                info.hid_driver = os.path.basename(os.path.realpath(hid_driver_link))
        if not info.hid_driver:
            iface_dir = os.path.join(path, os.path.basename(path) + ":1.1")
            if os.path.islink(os.path.join(iface_dir, "driver")):
                info.hid_driver = os.path.basename(os.path.realpath(os.path.join(iface_dir, "driver")))
        hwmon = find_kraken_hwmon(hiddev) if hiddev else None
        if hwmon:
            info.hwmon_dir = hwmon
            info.hwmon_name = _read_sysfs(os.path.join(hwmon, "name"))

        exists_hid = bool(info.hidraw_node) and os.path.exists(info.hidraw_node)
        exists_usb = bool(info.usb_node) and os.path.exists(info.usb_node)
        info.hidraw_ok = exists_hid and os.access(info.hidraw_node, os.R_OK | os.W_OK)
        info.usb_ok = exists_usb and os.access(info.usb_node, os.R_OK | os.W_OK)
        if exists_hid and exists_usb and info.hidraw_ok and info.usb_ok:
            info.access = "ready"
        elif not exists_hid or not exists_usb:
            info.access = "nodes_missing"
        else:
            info.access = "permission_denied"
        return info
    return None


# ---------------------------------------------------------------------------
# HID channel
# ---------------------------------------------------------------------------


class _HidChannel:
    def __init__(self, path: str, report_size: int = REPORT_SIZE):
        self.path = path
        self.report_size = int(report_size)
        flags = os.O_RDWR | os.O_NONBLOCK
        if hasattr(os, "O_CLOEXEC"):
            flags |= os.O_CLOEXEC
        try:
            self.fd = os.open(path, flags)
        except PermissionError:
            raise PermissionProblem(
                f"Permission denied opening {path}. Install the LUMonitor udev rule to grant access."
            ) from None
        except FileNotFoundError:
            raise DeviceNotFound(f"{path} disappeared. Is the cooler still connected?") from None
        except OSError as exc:
            raise KrakenError(f"Could not open {path}: {exc}") from None

    def close(self) -> None:
        if self.fd is not None:
            try:
                os.close(self.fd)
            finally:
                self.fd = None

    def drain(self) -> int:
        dropped = 0
        while dropped < 128:
            try:
                r, _, _ = select.select([self.fd], [], [], 0)
            except (OSError, ValueError):
                return dropped
            if not r:
                return dropped
            try:
                data = os.read(self.fd, self.report_size)
            except BlockingIOError:
                return dropped
            except OSError:
                return dropped
            if not data:
                return dropped
            dropped += 1
        return dropped

    def write(self, data: bytes) -> None:
        if not data:
            raise ValueError("empty HID report")
        size = self.report_size
        buf = bytes(data).ljust(size, b"\x00")
        if len(buf) != size:
            raise ValueError(f"HID report too long: {len(data)} > {size}")
        deadline = time.monotonic() + 1.5
        while True:
            try:
                written = os.write(self.fd, buf)
                if written != size:
                    raise KrakenError(f"Short HID write: {written} of {size} bytes")
                return
            except BlockingIOError:
                if time.monotonic() > deadline:
                    raise KrakenError("Timed out writing to the cooler's HID interface") from None
                select.select([], [self.fd], [], 0.05)
            except InterruptedError:
                continue
            except PermissionError:
                raise PermissionProblem(f"Permission denied writing to {self.path}") from None
            except OSError as exc:
                raise KrakenError(f"HID write failed: {exc}") from None

    def read(self, timeout: float = 1.0) -> Optional[bytes]:
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None
            try:
                r, _, _ = select.select([self.fd], [], [], remaining)
            except InterruptedError:
                continue
            except (OSError, ValueError) as exc:
                raise KrakenError(f"HID read failed: {exc}") from None
            if not r:
                return None
            try:
                data = os.read(self.fd, self.report_size)
            except BlockingIOError:
                continue
            except InterruptedError:
                continue
            except OSError as exc:
                raise KrakenError(f"HID read failed: {exc}") from None
            if data:
                return data


# ---------------------------------------------------------------------------
# usbfs bulk channel
# ---------------------------------------------------------------------------


def _ioc(direction: int, typ: str, nr: int, size: int) -> int:
    return (direction << 30) | (size << 16) | (ord(typ) << 8) | nr


class _BulkTransfer(ctypes.Structure):
    _fields_ = [
        ("ep", ctypes.c_uint),
        ("len", ctypes.c_uint),
        ("timeout", ctypes.c_uint),
        ("data", ctypes.c_void_p),
    ]


USBDEVFS_BULK = _ioc(3, "U", 2, ctypes.sizeof(_BulkTransfer))
USBDEVFS_CLAIMINTERFACE = _ioc(2, "U", 15, ctypes.sizeof(ctypes.c_uint))
USBDEVFS_RELEASEINTERFACE = _ioc(2, "U", 16, ctypes.sizeof(ctypes.c_uint))


class _BulkChannel:
    def __init__(self, path: str, interface: int = 0, endpoint: int = 0x02):
        self.path = path
        self.interface = interface
        self.endpoint = endpoint
        self._claimed = False
        if not os.path.exists(path):
            raise PermissionProblem(f"USB device node {path} is missing. Reconnect the cooler.")
        try:
            self.fd = os.open(path, os.O_RDWR | (getattr(os, "O_CLOEXEC", 0)))
        except PermissionError:
            raise PermissionProblem(
                f"Permission denied opening {path}. Install the LUMonitor udev rule to upload LCD content."
            ) from None
        except FileNotFoundError:
            raise DeviceNotFound(f"{path} disappeared") from None
        except OSError as exc:
            raise KrakenError(f"Could not open {path}: {exc}") from None
        try:
            self._claim()
        except Exception:
            os.close(self.fd)
            self.fd = None
            raise

    def _claim(self) -> None:
        if self._claimed:
            return
        arg = struct.pack("I", self.interface)
        try:
            fcntl.ioctl(self.fd, USBDEVFS_CLAIMINTERFACE, arg)
        except OSError as exc:
            if exc.errno == errno.EBUSY:
                raise KrakenError(
                    "The cooler's LCD interface is busy (claimed by another program)."
                ) from None
            if exc.errno in (errno.EACCES, errno.EPERM):
                raise PermissionProblem(
                    f"Permission denied claiming USB interface {self.interface} on {self.path}."
                ) from None
            raise KrakenError(f"Could not claim USB interface {self.interface}: {exc}") from None
        self._claimed = True

    def _release(self) -> None:
        if self._claimed and self.fd is not None:
            try:
                fcntl.ioctl(self.fd, USBDEVFS_RELEASEINTERFACE, struct.pack("I", self.interface))
            except OSError:
                pass
            self._claimed = False

    def close(self) -> None:
        if self.fd is not None:
            self._release()
            try:
                os.close(self.fd)
            finally:
                self.fd = None

    def write(self, data: bytes, timeout_ms: int = 5000) -> int:
        """Send one bulk OUT transfer.  A transfer boundary is significant."""
        if not data:
            return 0
        buf = ctypes.create_string_buffer(bytes(data), len(data))
        xfer = _BulkTransfer(
            ep=self.endpoint,
            len=len(data),
            timeout=timeout_ms,
            data=ctypes.cast(buf, ctypes.c_void_p),
        )
        try:
            written = fcntl.ioctl(self.fd, USBDEVFS_BULK, xfer)
        except OSError as exc:
            if exc.errno == errno.EPIPE:
                raise KrakenError(
                    "The bulk endpoint stalled. The cooler rejected the transfer; reconnecting may help."
                ) from None
            if exc.errno == errno.ETIMEDOUT:
                raise KrakenError("Bulk transfer timed out while uploading to the LCD.") from None
            raise KrakenError(f"Bulk transfer failed: {exc}") from None
        if written != len(data):
            raise KrakenError(f"Short bulk transfer: {written} of {len(data)} bytes")
        return written


# ---------------------------------------------------------------------------
# Device
# ---------------------------------------------------------------------------


class UnsupportedFeatureError(KrakenError):
    """A capability this cooler model does not provide (e.g. firmware GIFs)."""


def _rgba_to_bgr(data: bytes) -> bytes:
    """RGBA bytes -> Rgb888Le (B, G, R byte order)."""
    red = data[0::4]
    green = data[1::4]
    blue = data[2::4]
    out = bytearray(len(red) * 3)
    out[0::3] = blue
    out[1::3] = green
    out[2::3] = red
    return bytes(out)


def _rgba_to_rgb565be(data: bytes) -> bytes:
    """RGBA bytes -> big-endian RGB565 pixels."""
    red = data[0::4]
    green = data[1::4]
    blue = data[2::4]
    out = bytearray(len(red) * 2)
    out[0::2] = bytes(((rv & 0xF8) | (gv >> 5)) for rv, gv in zip(red, green))
    out[1::2] = bytes((((gv & 0x1C) << 3) | (bv >> 3)) for gv, bv in zip(green, blue))
    return bytes(out)


class KrakenZDevice:
    """A supported NZXT Kraken LCD cooler (Z3 / 2023 / Elite / Plus)."""

    def __init__(self, info: DevicePathInfo):
        self.info = info
        self.profile = profile_for_pid(info.product_id)
        self._hid: Optional[_HidChannel] = None
        self._bulk: Optional[_BulkChannel] = None
        self._io_lock = threading.RLock()
        self._firmware: Optional[str] = None
        self._lcd_brightness = 50
        self._lcd_orientation_code = 0
        self._lcd_width, self._lcd_height = self.profile["resolution"]
        # Small double-buffer state (Z3 bucket transport)
        self._small_ready = False
        self._active_bucket: Optional[int] = None
        self._last_error: Optional[str] = None
        # Streaming transport state (2023 / Elite / Plus families)
        self._streaming = False
        self._stream_primed = False

    # -- lifecycle ---------------------------------------------------------

    @property
    def is_open(self) -> bool:
        return self._hid is not None and self._hid.fd is not None

    def open(self) -> None:
        with self._io_lock:
            if self.is_open:
                return
            if not self.info.hidraw_node:
                raise DeviceNotFound("No hidraw node found for the cooler")
            hid = _HidChannel(self.info.hidraw_node)
            try:
                self._hid = hid
                hid.drain()
                if not self.info.hwmon_dir:
                    # No nzxt_kraken3 kernel driver initialized the device: do it ourselves.
                    hid.write(bytes([0x70, 0x02, 0x01, 0xB8, 0x01]))
                    hid.write(bytes([0x70, 0x01]))
                    time.sleep(0.05)
                fw = self._request([0x10, 0x01], expect_ok=False)
                self._firmware = f"{fw[17]}.{fw[18]}.{fw[19]}"
                info = self._query_lcd_info()
                self._lcd_brightness = info["brightness"]
                self._lcd_orientation_code = info["orientation"] // 90
                self._lcd_width = info["width"]
                self._lcd_height = info["height"]
            except Exception:
                self.close()
                raise

    def close(self) -> None:
        with self._io_lock:
            if self._bulk is not None:
                self._bulk.close()
                self._bulk = None
            if self._hid is not None:
                self._hid.close()
                self._hid = None
            self._small_ready = False
            self._active_bucket = None
            self._streaming = False
            self._stream_primed = False

    def _ensure_hid(self) -> _HidChannel:
        if self._hid is None or self._hid.fd is None:
            raise KrakenError("Device is not open")
        return self._hid

    def _ensure_bulk(self) -> _BulkChannel:
        if self._bulk is None:
            self._bulk = _BulkChannel(self.info.usb_node, interface=0, endpoint=0x02)
        return self._bulk

    # -- request / reply ---------------------------------------------------

    def _request(
        self,
        cmd,
        *,
        timeout: float = 1.5,
        retries: int = 2,
        expect_ok: bool = True,
    ) -> bytes:
        """Send one HID report and wait for its own echo reply.

        Replies use report ID (cmd[0] + 1) and the same sub-command.  Anything
        else (notably 0x75 status reports) is skipped.
        """
        hid = self._ensure_hid()
        data = bytes(cmd)
        want = ((data[0] + 1) & 0xFF, data[1])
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
                if len(reply) > 14 and reply[0] == want[0] and reply[1] == want[1]:
                    if expect_ok and reply[14] != _OK:
                        raise ProtocolError(
                            f"Cooler rejected command {data[:4].hex(' ')} (result 0x{reply[14]:02x})"
                        )
                    return reply
                # Unsolicited or stale report: discard and keep reading.
        raise ProtocolError(f"No matching reply from the cooler for command {data[:4].hex(' ')}")

    def _write_only(self, data) -> None:
        hid = self._ensure_hid()
        hid.write(bytes(data))

    # -- information -------------------------------------------------------

    @property
    def firmware(self) -> Optional[str]:
        return self._firmware

    def get_lcd_info(self) -> dict:
        with self._io_lock:
            return self._query_lcd_info()

    def _query_lcd_info(self) -> dict:
        msg = self._request([0x30, 0x01], expect_ok=False)
        fallback_w, fallback_h = self.profile["resolution"]
        width = int.from_bytes(msg[20:22], "little") or fallback_w
        height = int.from_bytes(msg[22:24], "little") or fallback_h
        if width < 16 or height < 16 or width > 2048 or height > 2048:
            width, height = fallback_w, fallback_h
        brightness = int(msg[0x18])
        code = int(msg[0x1A]) & 0x03
        self._lcd_brightness = brightness
        self._lcd_orientation_code = code
        self._lcd_width, self._lcd_height = width, height
        return {
            "brightness": brightness,
            "orientation": code * 90,
            "orientation_code": code,
            "width": width,
            "height": height,
        }

    def get_status_direct(self) -> dict:
        with self._io_lock:
            msg = self._request([0x74, 0x01], expect_ok=False)
            faulty = msg[15] == 0xFF and msg[16] == 0xFF
            if faulty:
                raise ProtocolError(
                    "The cooler reported an invalid temperature. Check its SATA power connection."
                )
            return {
                "liquid_temp_c": round(msg[15] + msg[16] / 10.0, 1),
                "pump_rpm": msg[17] | (msg[18] << 8),
                "pump_duty": int(msg[19]),
                "fan_rpm": msg[23] | (msg[24] << 8),
                "fan_duty": int(msg[25]),
            }

    def read_bucket_info(self, index: int) -> dict:
        """Diagnostic only: returns the raw bucket geometry."""
        with self._io_lock:
            r = self._request([0x30, 0x04, index], expect_ok=False)
            return {
                "index": r[14],
                "occupied": any(r[15:32]),
                "start_kib": int.from_bytes(r[17:19], "little"),
                "size_kib": int.from_bytes(r[19:21], "little"),
            }

    # -- cooling -----------------------------------------------------------

    def set_speed_curve(self, channel: str, duties: list[int]) -> None:
        """Write a complete 40-point duty curve (temperatures 20..59 C)."""
        if channel not in CHANNELS:
            raise ValueError("Unknown channel")
        if len(duties) != CURVE_POINT_COUNT:
            raise ValueError(f"Expected {CURVE_POINT_COUNT} duty points")
        ch = CHANNELS[channel]
        clean = []
        for idx, value in enumerate(duties):
            duty = int(round(float(value)))
            if duty < ch["min_duty"] or duty > ch["max_duty"]:
                raise ValueError(
                    f"{ch['label']} duty at {CURVE_MIN_TEMP_C + idx} C is outside "
                    f"{ch['min_duty']}..{ch['max_duty']}%"
                )
            clean.append(duty)
        if channel == "pump":
            clean = [max(20, d) for d in clean]
        clean[-1] = 100  # safety: critical temperature always forces 100 %
        if self.profile.get("curve_style") == "2023":
            channel_id = [0x01, 0x01, 0x00] if channel == "pump" else [0x02, 0x01, 0x01]
        else:
            channel_id = list(ch["id"])
        report = [0x72] + channel_id + clean
        with self._io_lock:
            self._write_only(report)
            time.sleep(0.02)

    # -- LCD settings ------------------------------------------------------

    def set_lcd_settings(self, *, brightness: Optional[int] = None,
                         orientation: Optional[int] = None) -> dict:
        """Set brightness and/or orientation, preserving the other value."""
        with self._io_lock:
            info = self._query_lcd_info()
            new_brightness = info["brightness"] if brightness is None else int(brightness)
            new_orientation = info["orientation"] if orientation is None else int(orientation)
            if not 0 <= new_brightness <= 100:
                raise ValueError("Brightness must be between 0 and 100")
            if new_orientation not in (0, 90, 180, 270):
                raise ValueError("Orientation must be 0, 90, 180 or 270 degrees")
            code = new_orientation // 90
            # Brightness and orientation share one write-only report.
            self._write_only([0x30, 0x02, 0x01, new_brightness, 0x00, 0x00, 0x01, code])
            time.sleep(0.06)
            self._lcd_brightness = new_brightness
            self._lcd_orientation_code = code
            return {
                "brightness": new_brightness,
                "orientation": new_orientation,
                "orientation_code": code,
                "width": info["width"],
                "height": info["height"],
            }

    # -- LCD content -------------------------------------------------------

    def show_liquid_screen(self) -> None:
        with self._io_lock:
            self._lcd_command([0x38, 0x01, 0x02, 0x00])
            self._active_bucket = None
            self._streaming = False
            self._stream_primed = False

    # -- LCD command helpers ----------------------------------------------

    def _lcd_command(self, payload, timeout: float = 1.0) -> bytes:
        """Send an LCD-control HID report and validate its matching reply.

        Kraken Elite (2023) firmware 2.x reports success with result code 0x05
        instead of 0x01 and may answer refusals with a 0xff report, so for that
        family any matching non-error reply is accepted.
        """
        data = bytes(payload)
        flexible = self.profile.get("lcd_mode") == "stream_rgb888"
        if not flexible:
            return self._request(data, timeout=timeout, expect_ok=True)
        hid = self._ensure_hid()
        want = ((data[0] + 1) & 0xFF, data[1])
        for _attempt in range(3):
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
                if len(reply) >= 16 and reply[0] == 0xFF:
                    # Refusal report echoes the command at [14..15].
                    if reply[14] == data[0] and reply[15] == data[1]:
                        raise ProtocolError(
                            f"Cooler rejected LCD command {data[:4].hex(' ')} (result 0x{reply[14]:02x})"
                        )
                    continue
                if len(reply) > 14 and reply[0] == want[0] and reply[1] == want[1]:
                    if reply[14] == 0xFF:
                        raise ProtocolError(
                            f"Cooler rejected LCD command {data[:4].hex(' ')} (result 0xff)"
                        )
                    return reply
        raise ProtocolError(f"No matching reply from the cooler for command {data[:4].hex(' ')}")

    def _send_stream_once(self, data: bytes, fmt: int) -> None:
        """One bucket-free frame transfer: arm, 20-byte header, pixels, end."""
        self._lcd_command([0x36, 0x01, 0x00, 0x01, fmt])
        header = _MAGIC + bytes([fmt, 0, 0, 0]) + len(data).to_bytes(4, "little")
        bulk = self._ensure_bulk()
        bulk.write(header)
        chunk = max(1, int(self.profile.get("bulk_chunk", BULK_BUFFER_SIZE)))
        for offset in range(0, len(data), chunk):
            bulk.write(data[offset:offset + chunk])
        self._lcd_command([0x36, 0x02])

    def _stream_frame(self, data: bytes, fmt: int) -> None:
        mode = self.profile.get("lcd_mode")
        if mode == "stream_rgb565":
            # 2023 / Plus firmware 2.x path: send the first frame twice after
            # initialisation to prime the framebuffer swap.
            self._send_stream_once(data, fmt)
            if not self._stream_primed:
                self._send_stream_once(data, fmt)
            self._stream_primed = True
            self._streaming = True
            return
        if not self._streaming:
            try:
                self._lcd_command([0x36, 0x03], timeout=0.5)
            except Exception:
                pass
        try:
            self._send_stream_once(data, fmt)
        except Exception:
            try:
                self._lcd_command([0x36, 0x03], timeout=0.5)
            except Exception:
                pass
            self._send_stream_once(data, fmt)
        self._streaming = True

    def _delete_bucket(self, index: int) -> bool:
        reply = self._request([0x32, 0x02, index], expect_ok=False)
        return reply[14] == _OK

    def _reset_storage(self) -> None:
        """Return to the firmware screen and wipe every bucket."""
        self._request([0x38, 0x01, 0x02, 0x00])
        self._active_bucket = None
        self._small_ready = False
        time.sleep(0.08)
        for index in range(BUCKET_COUNT):
            for _ in range(2):
                try:
                    if not self._delete_bucket(index):
                        break
                except ProtocolError:
                    break

    def _bulk_write(self, data: bytes) -> None:
        self._ensure_bulk().write(data)

    def _write_bucket(self, index: int, start_kib: int, header: bytes,
                      payload: bytes, size_kib: int) -> None:
        bulk = self._ensure_bulk()
        self._request([0x36, 0x03], expect_ok=False)
        # An occupied bucket needs deleting twice; an empty one refuses.
        for _ in range(2):
            if not self._delete_bucket(index):
                break
        self._request(
            [
                0x32, 0x01, index, index + 1,
                start_kib & 0xFF, (start_kib >> 8) & 0xFF,
                size_kib & 0xFF, (size_kib >> 8) & 0xFF,
                0x01,
            ]
        )
        self._request([0x36, 0x01, index])
        # The 20-byte header must be a short bulk transfer of its own.
        bulk.write(header)
        for offset in range(0, len(payload), BULK_BUFFER_SIZE):
            bulk.write(payload[offset:offset + BULK_BUFFER_SIZE])
        self._request([0x36, 0x02])
        time.sleep(0.05)
        self._request([0x38, 0x01, 0x04, index])

    def upload_screen(self, payload: bytes, kind: str) -> dict:
        """Upload and display raw RGBA pixels or (Z3 only) a GIF.

        ``payload`` for kind="raw" must be width*height*4 bytes (R, G, B, 0
        per pixel in the cooler's current orientation).  Streaming models
        convert the frame to their on-wire format internally.
        """
        if kind not in ("raw", "gif"):
            raise ValueError("kind must be 'raw' or 'gif'")
        data = bytes(payload)
        width, height = self._lcd_width, self._lcd_height
        mode = self.profile.get("lcd_mode", "buckets")
        if kind == "raw" and len(data) != width * height * 4:
            raise ValueError(f"Raw LCD frame must be {width * height * 4} bytes")
        if mode == "buckets":
            return self._upload_buckets(data, kind, width, height)
        if kind == "gif":
            raise UnsupportedFeatureError(
                "This cooler streams frames and does not accept firmware GIF files. "
                "Use an image or a live widget instead."
            )
        fmt = int(self.profile.get("lcd_format", 0x02))
        if mode == "stream_rgb565":
            wire = _rgba_to_rgb565be(data)
        elif mode == "stream_rgb888":
            wire = _rgba_to_bgr(data)
        elif mode == "stream_q565":
            wire = q565.encode_rgba(data, width, height)
        else:
            raise ValueError(f"Unsupported LCD transport: {mode}")
        with self._io_lock:
            try:
                self._stream_frame(wire, fmt)
            except Exception as exc:
                self._streaming = False
                self._stream_primed = False
                self._last_error = str(exc)
                raise
            size_kib = (20 + len(wire) + 1023) // 1024
            return {"bucket": None, "size_kib": size_kib, "kind": kind, "format": fmt}

    def _upload_buckets(self, data: bytes, kind: str, width: int, height: int) -> dict:
        if kind == "gif" and not self.profile.get("supports_gif", True):
            raise UnsupportedFeatureError("This cooler model does not accept GIF files.")
        if kind == "gif" and len(data) > LCD_MAX_GIF_BYTES:
            raise ValueError("GIF is larger than the 24 MB LCD limit")
        header = _MAGIC + bytes([_KIND_GIF if kind == "gif" else _KIND_RAW, 0, 0, 0]) + len(data).to_bytes(4, "little")
        size_kib = (len(header) + len(data) + 1023) // 1024
        if size_kib > LCD_TOTAL_MEMORY_KIB:
            raise ValueError("Payload does not fit in the cooler's LCD memory")

        with self._io_lock:
            try:
                if kind == "raw" and size_kib <= BUCKET_SLOT_KIB:
                    if not self._small_ready:
                        self._reset_storage()
                        self._small_ready = True
                        self._active_bucket = None
                    slot = 0 if self._active_bucket != 0 else 1
                    target = slot
                    start_kib = slot * BUCKET_SLOT_KIB
                    self._write_bucket(target, start_kib, header, data, size_kib)
                    self._active_bucket = target
                else:
                    # GIFs (up to 24 MB) and any oversized payload get the whole memory.
                    self._reset_storage()
                    self._write_bucket(0, 0, header, data, size_kib)
                    self._active_bucket = 0
                    self._small_ready = False
            except Exception as exc:
                self._small_ready = False
                self._last_error = str(exc)
                raise
            return {"bucket": self._active_bucket, "size_kib": size_kib, "kind": kind}
