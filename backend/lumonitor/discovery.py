"""USB discovery and device factory for all supported cooler families."""

from __future__ import annotations

import glob
import os
from typing import Optional

from . import device_profiles
from .hardware import (
    DevicePathInfo,
    KrakenError,
    KrakenZDevice,
    _find_hidraws,
    _read_int_sysfs,
    _read_sysfs,
)
from .sensors import find_kraken_hwmon


def _inspect_usb(path: str, vendor_id: int, product_id: int, profile: dict) -> DevicePathInfo:
    busnum = _read_int_sysfs(os.path.join(path, "busnum")) or 0
    devnum = _read_int_sysfs(os.path.join(path, "devnum")) or 0
    info = DevicePathInfo(
        product_id=product_id,
        vendor_id=vendor_id,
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
    candidates = [f"/dev/{node[0]}" for node in nodes]
    info.hidraw_candidates = candidates
    info.hidraw_name = nodes[0][0] if nodes else ""
    info.hidraw_node = candidates[0] if candidates else ""
    hiddev = nodes[0][2] if nodes else ""
    info.hid_device_real = hiddev
    if hiddev:
        driver_link = os.path.join(hiddev, "driver")
        if os.path.islink(driver_link):
            info.hid_driver = os.path.basename(os.path.realpath(driver_link))
    if not info.hid_driver:
        for iface in sorted(glob.glob(os.path.join(path, os.path.basename(path) + ":*"))):
            driver_link = os.path.join(iface, "driver")
            if os.path.islink(driver_link):
                info.hid_driver = os.path.basename(os.path.realpath(driver_link))
                break
    # Prefer an accessible hidraw candidate as the primary node.
    for node in candidates:
        if os.path.exists(node) and os.access(node, os.R_OK | os.W_OK):
            info.hidraw_node = node
            info.hidraw_name = os.path.basename(node)
            break
    if hiddev:
        hwmon = find_kraken_hwmon(hiddev)
        if hwmon:
            info.hwmon_dir = hwmon
            info.hwmon_name = _read_sysfs(os.path.join(hwmon, "name"))

    exists_hid = any(os.path.exists(node) for node in candidates)
    exists_usb = bool(info.usb_node) and os.path.exists(info.usb_node)
    hid_accessible = any(
        os.path.exists(node) and os.access(node, os.R_OK | os.W_OK) for node in candidates
    )
    usb_accessible = bool(info.usb_node) and os.path.exists(info.usb_node) and os.access(info.usb_node, os.R_OK | os.W_OK)
    info.hidraw_ok = hid_accessible
    info.usb_ok = usb_accessible
    if not exists_hid or not exists_usb:
        info.access = "nodes_missing"
    elif hid_accessible and usb_accessible:
        info.access = "ready"
    else:
        info.access = "permission_denied"
    return info


def list_supported_devices() -> list[DevicePathInfo]:
    found: list[DevicePathInfo] = []
    for path in sorted(glob.glob("/sys/bus/usb/devices/*")):
        vid = _read_sysfs(os.path.join(path, "idVendor"))
        pid = _read_sysfs(os.path.join(path, "idProduct"))
        if not vid or not pid:
            continue
        try:
            vendor_id = int(vid, 16)
            product_id = int(pid, 16)
        except ValueError:
            continue
        profile = device_profiles.profile_for_usb(vendor_id, product_id)
        if not profile:
            continue
        found.append(_inspect_usb(path, vendor_id, product_id, profile))
    return found


def find_supported_device() -> Optional[DevicePathInfo]:
    """Return the first supported cooler (preferring one that is accessible)."""
    devices = list_supported_devices()
    if not devices:
        return None
    for device in devices:
        if device.access == "ready":
            return device
    return devices[0]


def create_device(info: DevicePathInfo):
    profile = device_profiles.profile_for_usb(info.vendor_id, info.product_id)
    if not profile:
        profile = device_profiles.profile_for_demo(info.product_id)
    driver = profile.get("driver")
    if driver == "nzxt":
        return KrakenZDevice(info)
    if driver == "asus_ryujin":
        from .asus_ryujin import AsusRyujinDevice

        return AsusRyujinDevice(info)
    raise KrakenError(f"Unsupported device driver: {driver}")
