#!/bin/sh
# Install the LUMonitor udev rule. Must be run as root (install.sh and the
# app's "Grant access" button invoke this via sudo / doas / pkexec).
set -eu

RULE_NAME="70-lumonitor.rules"
DEST="/etc/udev/rules.d/${RULE_NAME}"
HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
APP_ROOT=$(CDPATH= cd -- "${HERE}/.." && pwd)
SRC="${APP_ROOT}/udev/${RULE_NAME}"

have() { command -v "$1" >/dev/null 2>&1; }

if [ "$(id -u)" -ne 0 ]; then
  printf "This helper must run as root. Use: sudo sh '%s' (or let LUMonitor prompt via pkexec).\n" "$0" >&2
  exit 1
fi

if [ ! -f "$SRC" ]; then
  printf 'Rule source not found: %s\n' "$SRC" >&2
  exit 1
fi

mkdir -p /etc/udev/rules.d
cp "$SRC" "$DEST"
chmod 0644 "$DEST"
printf 'Installed %s\n' "$DEST"
# Remove the rule installed by the pre-rename app id.
LEGACY="/etc/udev/rules.d/70-kraken-control.rules"
if [ -f "$LEGACY" ]; then
  rm -f "$LEGACY"
  printf 'Removed legacy %s\n' "$LEGACY"
fi

if have udevadm; then
  udevadm control --reload-rules || true

  # Re-apply permissions to existing matching devices without a replug.
  for hidraw in /sys/class/hidraw/hidraw*; do
    [ -e "$hidraw" ] || continue
    if grep -qiE 'HID_ID=.*(1E71:0000(3008|300C|300E|3012|3014)|0B05:0000(1AA2|1ADA|1ADE|1BCB))' "${hidraw}/device/uevent" 2>/dev/null; then
      udevadm trigger --action=change "$hidraw" || true
    fi
  done

  for usbdev in /sys/bus/usb/devices/*; do
    [ -f "${usbdev}/idVendor" ] || continue
    [ -f "${usbdev}/idProduct" ] || continue
    case "$(tr '[:upper:]' '[:lower:]' < "${usbdev}/idVendor")" in
      1e71)
        case "$(tr '[:upper:]' '[:lower:]' < "${usbdev}/idProduct")" in
          3008|300c|300e|3012|3014) udevadm trigger --action=change "$usbdev" || true ;;
        esac
        ;;
      0b05)
        case "$(tr '[:upper:]' '[:lower:]' < "${usbdev}/idProduct")" in
          1aa2|1ada|1ade|1bcb) udevadm trigger --action=change "$usbdev" || true ;;
        esac
        ;;
    esac
  done

  udevadm settle --timeout=5 2>/dev/null || true
else
  printf 'NOTE: udevadm was not found; the rule will take effect when udev starts.\n'
fi

printf 'udev rules reloaded. Supported coolers (NZXT Kraken / ASUS Ryujin III) are now accessible to the active desktop user.\n'
