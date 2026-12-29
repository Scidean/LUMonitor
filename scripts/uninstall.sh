#!/bin/sh
# LUMonitor — uninstall the per-user installation and (optionally) the udev rule.
#
# Usage:
#   ./scripts/uninstall.sh            remove app files; keep config, saved screens and udev rule
#   ./scripts/uninstall.sh --udev     also remove the udev rule (asks for administrator rights)
#   ./scripts/uninstall.sh --purge    also remove config and saved screens
set -eu

REMOVE_UDEV=0
PURGE=0
for arg in "$@"; do
  case "$arg" in
    --udev) REMOVE_UDEV=1 ;;
    --purge) PURGE=1 ;;
    -h|--help)
      sed -n '2,8p' "$0" | sed 's/^# \{0,1\}//'
      exit 0
      ;;
    *) printf 'Unknown option: %s\n' "$arg" >&2; exit 2 ;;
  esac
done

DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
CONFIG_HOME="${XDG_CONFIG_HOME:-$HOME/.config}"
APP_DIR="${LUMONITOR_INSTALL_DIR:-${DATA_HOME}/lumonitor/app}"
DATA_DIR="${DATA_HOME}/lumonitor"
LAUNCHER="${HOME}/.local/bin/lumonitor"
DESKTOP="${DATA_HOME}/applications/lumonitor.desktop"
ICON_BASE="${DATA_HOME}/icons/hicolor"
AUTOSTART="${CONFIG_HOME}/autostart/lumonitor.desktop"

have() { command -v "$1" >/dev/null 2>&1; }

ELEVATE=""
detect_elevate() {
  if [ "$(id -u)" -eq 0 ]; then
    ELEVATE=""
    return 0
  fi
  for tool in sudo doas pkexec; do
    if have "$tool"; then
      ELEVATE="$tool"
      return 0
    fi
  done
  ELEVATE=""
  return 1
}

run_elevated() {
  if [ "$(id -u)" -eq 0 ]; then
    "$@"
    return $?
  fi
  case "$ELEVATE" in
    sudo) sudo "$@" ;;
    doas) doas "$@" ;;
    pkexec) pkexec "$@" ;;
    *) return 1 ;;
  esac
}

echo "LUMonitor uninstaller"
rm -f "$LAUNCHER" "$DESKTOP" "$AUTOSTART"
rm -f "${ICON_BASE}/32x32/apps/lumonitor.png" "${ICON_BASE}/64x64/apps/lumonitor.png" \
      "${ICON_BASE}/128x128/apps/lumonitor.png" "${ICON_BASE}/256x256/apps/lumonitor.png" \
      "${ICON_BASE}/512x512/apps/lumonitor.png" "${ICON_BASE}/scalable/apps/lumonitor.svg"
# Also clear menu/launcher artifacts left by the pre-rename app id.
rm -f "${HOME}/.local/bin/kraken-control" "${DATA_HOME}/applications/kraken-control.desktop" \
      "${CONFIG_HOME}/autostart/kraken-control.desktop" \
      "${ICON_BASE}/32x32/apps/kraken-control.png" "${ICON_BASE}/64x64/apps/kraken-control.png" \
      "${ICON_BASE}/128x128/apps/kraken-control.png" "${ICON_BASE}/256x256/apps/kraken-control.png" \
      "${ICON_BASE}/512x512/apps/kraken-control.png" "${ICON_BASE}/scalable/apps/kraken-control.svg"
if have update-desktop-database; then
  update-desktop-database "${DATA_HOME}/applications" >/dev/null 2>&1 || true
fi
if have gtk-update-icon-cache; then
  gtk-update-icon-cache -f -q -t "$ICON_BASE" >/dev/null 2>&1 || true
fi
if have kbuildsycoca6; then
  kbuildsycoca6 --noincremental >/dev/null 2>&1 || true
elif have kbuildsycoca5; then
  kbuildsycoca5 --noincremental >/dev/null 2>&1 || true
fi

# Keep the udev helper available until after we've used it.
HELPER="${APP_DIR}/scripts/install-udev-remove.sh"
if [ "$REMOVE_UDEV" -eq 1 ]; then
  detect_elevate || true
  if [ -f "$HELPER" ]; then
    if ! run_elevated sh "$HELPER"; then
      echo "Could not remove the udev rule automatically; remove /etc/udev/rules.d/70-lumonitor.rules manually." >&2
    fi
  else
    echo "udev helper not found in ${APP_DIR}; remove /etc/udev/rules.d/70-lumonitor.rules manually if desired." >&2
  fi
fi

if [ -d "$APP_DIR" ]; then
  rm -rf "$APP_DIR"
  echo "Removed application files from ${APP_DIR}"
else
  echo "No application directory found at ${APP_DIR}"
fi

if [ "$PURGE" -eq 1 ]; then
  rm -rf "${CONFIG_HOME}/lumonitor" "${DATA_DIR}"
  rm -rf "${CONFIG_HOME}/kraken-control" "${DATA_HOME}/kraken-control"
  echo "Removed configuration and saved LCD screens."
else
  echo "Kept configuration and saved LCD screens (${CONFIG_HOME}/lumonitor, ${DATA_DIR})."
  echo "Use --purge next time or delete them manually to remove everything."
fi
# Tidy up the data directory if it is now empty.
rmdir "$DATA_DIR" 2>/dev/null || true
if [ "$REMOVE_UDEV" -eq 0 ]; then
  echo "Kept the udev rule. Use --udev to remove it."
fi
