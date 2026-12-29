#!/bin/sh
# Remove the LUMonitor udev rule. Must be run as root.
set -eu

DEST="/etc/udev/rules.d/70-lumonitor.rules"
LEGACY="/etc/udev/rules.d/70-kraken-control.rules"

have() { command -v "$1" >/dev/null 2>&1; }

if [ "$(id -u)" -ne 0 ]; then
  printf "This helper must run as root. Use: sudo sh '%s'\n" "$0" >&2
  exit 1
fi

if [ -f "$DEST" ]; then
  rm -f "$DEST"
  printf 'Removed %s\n' "$DEST"
else
  printf 'No LUMonitor udev rule was installed at %s\n' "$DEST"
fi
if [ -f "$LEGACY" ]; then
  rm -f "$LEGACY"
  printf 'Removed legacy %s\n' "$LEGACY"
fi

if have udevadm; then
  udevadm control --reload-rules || true
  for hidraw in /sys/class/hidraw/hidraw*; do
    [ -e "$hidraw" ] || continue
    if grep -qiE 'HID_ID=.*(1E71:0000(3008|300C|300E|3012|3014)|0B05:0000(1AA2|1ADA|1ADE|1BCB))' "${hidraw}/device/uevent" 2>/dev/null; then
      udevadm trigger --action=change "$hidraw" || true
    fi
  done
  for usbdev in /sys/bus/usb/devices/*; do
    [ -f "${usbdev}/idVendor" ] || continue
    [ -f "${usbdev}/idProduct" ] || continue
    vendor=$(tr '[:upper:]' '[:lower:]' < "${usbdev}/idVendor")
    product=$(tr '[:upper:]' '[:lower:]' < "${usbdev}/idProduct")
    match=0
    case "$vendor" in
      1e71)
        case "$product" in
          3008|300c|300e|3012|3014) match=1 ;;
        esac
        ;;
      0b05)
        case "$product" in
          1aa2|1ada|1ade|1bcb) match=1 ;;
        esac
        ;;
    esac
    if [ "$match" -eq 1 ]; then
      udevadm trigger --action=change "$usbdev" || true
    fi
  done
  udevadm settle --timeout=5 2>/dev/null || true
fi

printf 'udev rules reloaded.\n'
