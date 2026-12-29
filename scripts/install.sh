#!/bin/sh
# LUMonitor — per-user installer for Linux desktops (Arch, Debian/Ubuntu, Fedora, openSUSE, Alpine, Void, ...).
#
# Usage:
#   ./scripts/install.sh                  install app, launcher, icons, desktop entry and udev rule
#   ./scripts/install.sh --no-udev        skip the udev permission rule
#   ./scripts/install.sh --install-deps   install missing Python/Pillow/Electron with your package manager
#   ./scripts/install.sh --check          report detected distro, package manager and dependencies
#
# Nothing is installed system-wide except the udev rule in /etc/udev/rules.d.
set -eu

HERE=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
INSTALL_UDEV=1
INSTALL_DEPS=0
CHECK_ONLY=0
for arg in "$@"; do
  case "$arg" in
    --no-udev) INSTALL_UDEV=0 ;;
    --install-deps) INSTALL_DEPS=1 ;;
    --check) CHECK_ONLY=1 ;;
    -h|--help)
      sed -n '2,10p' "$0" | sed 's/^# \{0,1\}//'
      exit 0
      ;;
    *) printf 'Unknown option: %s\n' "$arg" >&2; exit 2 ;;
  esac
done

DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
CONFIG_HOME="${XDG_CONFIG_HOME:-$HOME/.config}"
# Application code lives in its own directory so reinstalling/updating never
# touches user data (saved screens, widget backgrounds, cache) stored in
# ${DATA_HOME}/lumonitor.
APP_DIR="${LUMONITOR_INSTALL_DIR:-${DATA_HOME}/lumonitor/app}"
BIN_DIR="${HOME}/.local/bin"
LAUNCHER="${BIN_DIR}/lumonitor"
DESKTOP_DIR="${DATA_HOME}/applications"
ICON_BASE="${DATA_HOME}/icons/hicolor"

echo "LUMonitor installer"
echo "  Source:  ${HERE}"
echo "  App dir: ${APP_DIR}"

if [ ! -f "${HERE}/backend/server.py" ] || [ ! -f "${HERE}/package.json" ]; then
  echo "Run this script from a complete LUMonitor checkout." >&2
  exit 1
fi

# --- Helpers -----------------------------------------------------------------
have() { command -v "$1" >/dev/null 2>&1; }

distro_name() {
  if [ -r /etc/os-release ]; then
    (
      # shellcheck disable=SC1091
      . /etc/os-release
      printf '%s\n' "${PRETTY_NAME:-${NAME:-Linux}}"
    )
  else
    printf '%s\n' "Linux"
  fi
}

detect_package_manager() {
  if [ -n "${LUMONITOR_PM:-}" ]; then
    printf '%s\n' "$LUMONITOR_PM"
    return 0
  fi
  for pm in pacman apt-get dnf zypper apk xbps-install emerge eopkg tdnf; do
    if have "$pm"; then
      printf '%s\n' "$pm"
      return 0
    fi
  done
  return 1
}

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

can_elevate() {
  [ "$(id -u)" -eq 0 ] || [ -n "$ELEVATE" ]
}

run_elevated() {
  if [ "$(id -u)" -eq 0 ]; then
    "$@"
    return $?
  fi
  if [ -z "$ELEVATE" ]; then
    return 1
  fi
  case "$ELEVATE" in
    sudo)
      if [ -t 0 ] || [ -t 1 ]; then sudo "$@"; else sudo -n "$@"; fi
      ;;
    doas)
      doas "$@"
      ;;
    pkexec)
      pkexec "$@"
      ;;
  esac
}

pm_prepare() {
  case "$1" in
    apt-get) run_elevated env DEBIAN_FRONTEND=noninteractive apt-get update ;;
  esac
}

pm_install() {
  pm=$1
  shift
  case "$pm" in
    pacman) run_elevated pacman -S --needed --noconfirm "$@" ;;
    apt-get) run_elevated env DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends "$@" ;;
    dnf) run_elevated dnf install -y "$@" ;;
    zypper) run_elevated zypper --non-interactive install --auto-agree-with-licenses "$@" ;;
    apk) run_elevated apk add --no-cache "$@" ;;
    xbps-install) run_elevated xbps-install -Sy "$@" ;;
    emerge) run_elevated emerge --noreplace --ask=n "$@" ;;
    eopkg) run_elevated eopkg install -y "$@" ;;
    tdnf) run_elevated tdnf install -y "$@" ;;
    *) return 1 ;;
  esac
}

pm_core_packages() {
  case "$1" in
    pacman) printf '%s\n' "python python-pillow" ;;
    apt-get) printf '%s\n' "python3 python3-pil" ;;
    dnf) printf '%s\n' "python3 python3-pillow" ;;
    zypper) printf '%s\n' "python3 python3-Pillow" ;;
    apk) printf '%s\n' "python3 py3-pillow" ;;
    xbps-install) printf '%s\n' "python3 python3-Pillow" ;;
    emerge) printf '%s\n' "dev-lang/python dev-python/pillow" ;;
    eopkg) printf '%s\n' "python3 python3-pillow" ;;
    tdnf) printf '%s\n' "python3 python3-pillow" ;;
    *) return 1 ;;
  esac
}

pm_electron_package() {
  case "$1" in
    pacman | apt-get | dnf | zypper | apk | xbps-install | tdnf) printf '%s\n' "electron" ;;
    *) return 1 ;;
  esac
}

pm_hint() {
  case "$1" in
    pacman) printf '%s\n' "sudo pacman -S python python-pillow electron polkit" ;;
    apt-get) printf '%s\n' "sudo apt install python3 python3-pil electron (Electron may need an extra repository; the browser fallback works without it)" ;;
    dnf) printf '%s\n' "sudo dnf install python3 python3-pillow electron polkit" ;;
    zypper) printf '%s\n' "sudo zypper install python3 python3-Pillow electron polkit" ;;
    apk) printf '%s\n' "sudo apk add python3 py3-pillow electron polkit" ;;
    xbps-install) printf '%s\n' "sudo xbps-install -S python3 python3-Pillow electron polkit" ;;
    emerge) printf '%s\n' "sudo emerge dev-lang/python dev-python/pillow" ;;
    eopkg) printf '%s\n' "sudo eopkg install python3 python3-pillow" ;;
    tdnf) printf '%s\n' "sudo tdnf install python3 python3-pillow electron" ;;
    *) printf '%s\n' "Install Python 3.8+ and Pillow (pip install Pillow or your distro packages), and optionally Electron, using your system package manager." ;;
  esac
}

python_ok() {
  "$1" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 8) else 1)' >/dev/null 2>&1
}

python_has_pillow() {
  "$1" -c 'import PIL' >/dev/null 2>&1
}

detect_python() {
  if [ -n "${LUMONITOR_PYTHON:-}" ]; then
    if have "$LUMONITOR_PYTHON" || [ -x "$LUMONITOR_PYTHON" ]; then
      if python_ok "$LUMONITOR_PYTHON"; then
        printf '%s\n' "$LUMONITOR_PYTHON"
        return 0
      fi
    fi
  fi
  candidates=""
  if have python3; then
    candidates="${candidates} $(command -v python3)"
  fi
  candidates="${candidates} /usr/bin/python3 /usr/local/bin/python3"
  first=""
  for cand in $candidates; do
    [ -n "$cand" ] || continue
    if ! have "$cand" && [ ! -x "$cand" ]; then
      continue
    fi
    if python_ok "$cand"; then
      if [ -z "$first" ]; then
        first="$cand"
      fi
      if python_has_pillow "$cand"; then
        printf '%s\n' "$cand"
        return 0
      fi
    fi
  done
  if [ -n "$first" ]; then
    printf '%s\n' "$first"
    return 0
  fi
  return 1
}

detect_electron() {
  if [ -n "${LUMONITOR_ELECTRON:-}" ]; then
    if have "$LUMONITOR_ELECTRON" || [ -x "$LUMONITOR_ELECTRON" ]; then
      printf '%s\n' "$LUMONITOR_ELECTRON"
      return 0
    fi
  fi
  if have electron; then
    command -v electron
    return 0
  fi
  for cand in /usr/bin/electron /usr/local/bin/electron /usr/lib/electron/electron /usr/lib64/electron/electron /opt/electron/electron; do
    if [ -x "$cand" ]; then
      printf '%s\n' "$cand"
      return 0
    fi
  done
  return 1
}

manual_udev_command() {
  script=$1
  if [ "$(id -u)" -eq 0 ]; then
    printf "sh '%s'" "$script"
  elif have sudo; then
    printf "sudo sh '%s'" "$script"
  elif have doas; then
    printf "doas sh '%s'" "$script"
  elif have pkexec; then
    printf "pkexec sh '%s'" "$script"
  else
    printf "su -c \"sh '%s'\"" "$script"
  fi
}

print_environment() {
  elev_label="none"
  if [ "$(id -u)" -eq 0 ]; then
    elev_label="root"
  elif [ -n "$ELEVATE" ]; then
    elev_label="$ELEVATE"
  fi
  printf 'System:        %s\n' "$(distro_name)"
  printf 'Package mgr:   %s\n' "${PM:-not detected}"
  printf 'Elevation:     %s\n' "$elev_label"
  printf 'Python:        %s\n' "${PYTHON_BIN:-not found}"
  if [ -n "$PYTHON_BIN" ]; then
    if python_ok "$PYTHON_BIN"; then
      printf 'Python version: ok (3.8+)\n'
    else
      printf 'Python version: too old (3.8+ required)\n'
    fi
    if python_has_pillow "$PYTHON_BIN"; then
      printf 'Pillow:        available\n'
    else
      printf 'Pillow:        missing\n'
    fi
  fi
  electron_label="$ELECTRON_BIN"
  if [ -z "$electron_label" ]; then
    electron_label="not found (browser fallback will be used)"
  fi
  printf 'Electron:      %s\n' "$electron_label"
}

# --- Dependency detection ----------------------------------------------------
PM=$(detect_package_manager || true)
detect_elevate || true
PYTHON_BIN=$(detect_python || true)
ELECTRON_BIN=$(detect_electron || true)

if [ -z "$PYTHON_BIN" ]; then NEED_PY=1; else NEED_PY=0; fi
if [ -n "$PYTHON_BIN" ] && python_has_pillow "$PYTHON_BIN"; then NEED_PIL=0; else NEED_PIL=1; fi
if [ -z "$ELECTRON_BIN" ]; then NEED_ELECTRON=1; else NEED_ELECTRON=0; fi

if [ "$CHECK_ONLY" -eq 1 ]; then
  print_environment
  exit 0
fi

# --- Optional dependency installation ----------------------------------------
if [ "$INSTALL_DEPS" -eq 1 ]; then
  if [ "$NEED_PY" -eq 0 ] && [ "$NEED_PIL" -eq 0 ] && [ "$NEED_ELECTRON" -eq 0 ]; then
    echo
    echo "Python, Pillow and Electron are already available."
  else
    echo
    echo "Installing missing dependencies for $(distro_name)..."
  fi
  if [ "$NEED_PY" -eq 0 ] && [ "$NEED_PIL" -eq 0 ] && [ "$NEED_ELECTRON" -eq 0 ]; then
    : # nothing to install
  elif [ -z "$PM" ]; then
    echo "WARNING: No supported package manager was detected. Install Python 3.8+ and Pillow manually." >&2
  elif ! can_elevate; then
    echo "WARNING: Installing packages needs administrator rights. Re-run with sudo/doas, or install dependencies manually:" >&2
    echo "         $(pm_hint "$PM")" >&2
  else
    PREPARED=0
    if [ "$NEED_PY" -eq 1 ] || [ "$NEED_PIL" -eq 1 ]; then
      core_pkgs=$(pm_core_packages "$PM" || true)
      if [ -n "$core_pkgs" ]; then
        if [ "$PREPARED" -eq 0 ]; then
          pm_prepare "$PM" || true
          PREPARED=1
        fi
        printf '  Installing Python and Pillow with %s...\n' "$PM"
        # Intentional word splitting: package names are separate arguments.
        # shellcheck disable=SC2086
        if ! pm_install "$PM" $core_pkgs; then
          echo "WARNING: Package installation failed. Install Python 3.8+ and Pillow manually:" >&2
          echo "         $(pm_hint "$PM")" >&2
        fi
      fi
    fi
    if [ "$NEED_ELECTRON" -eq 1 ]; then
      e_pkg=$(pm_electron_package "$PM" || true)
      if [ -n "$e_pkg" ]; then
        if [ "$PREPARED" -eq 0 ]; then
          pm_prepare "$PM" || true
          PREPARED=1
        fi
        printf '  Installing Electron with %s...\n' "$PM"
        if ! pm_install "$PM" "$e_pkg"; then
          echo "NOTE: Electron is not available from the $PM repositories; the browser fallback will be used." >&2
        fi
      else
        echo "NOTE: No Electron package mapping for $PM; the browser fallback will be used unless Electron is installed manually." >&2
      fi
    fi
  fi
  PYTHON_BIN=$(detect_python || true)
  ELECTRON_BIN=$(detect_electron || true)
  if [ -z "$PYTHON_BIN" ]; then NEED_PY=1; else NEED_PY=0; fi
  if [ -n "$PYTHON_BIN" ] && python_has_pillow "$PYTHON_BIN"; then NEED_PIL=0; else NEED_PIL=1; fi
  if [ -z "$ELECTRON_BIN" ]; then NEED_ELECTRON=1; else NEED_ELECTRON=0; fi
fi

# --- Dependency warnings (distro-aware) --------------------------------------
if [ -z "$PYTHON_BIN" ]; then
  echo "WARNING: Python 3.8+ was not found. The backend needs Python 3 and Pillow." >&2
  echo "         $(pm_hint "$PM")" >&2
  echo "         Or re-run with --install-deps." >&2
elif ! python_ok "$PYTHON_BIN"; then
  echo "WARNING: $PYTHON_BIN is older than Python 3.8. Install a newer Python 3." >&2
elif ! python_has_pillow "$PYTHON_BIN"; then
  echo "WARNING: Python Pillow is missing. Live widgets, backdrops and image uploads need it." >&2
  echo "         $(pm_hint "$PM")" >&2
  echo "         Or re-run with --install-deps, or: $PYTHON_BIN -m pip install --user Pillow" >&2
fi
if [ -z "$ELECTRON_BIN" ]; then
  echo "NOTE: Electron was not found. LUMonitor will still install and run in your web browser." >&2
  echo "      For the desktop window and tray icon, install Electron or re-run with --install-deps." >&2
fi
DEFAULT_PYTHON="${PYTHON_BIN:-python3}"

# --- Copy application files --------------------------------------------------
mkdir -p "$(dirname "$APP_DIR")"
STAGING="${APP_DIR}.installing.$$"
rm -rf "$STAGING"
mkdir -p "$STAGING"
for item in backend frontend electron assets scripts udev package.json; do
  if [ -e "${HERE}/${item}" ]; then
    cp -R -p "${HERE}/${item}" "${STAGING}/"
  fi
done
for doc in README.md LICENSE NOTICE; do
  if [ -f "${HERE}/${doc}" ]; then
    cp -R -p "${HERE}/${doc}" "${STAGING}/"
  fi
done
# Drop caches and dev leftovers copied from a working tree.
find "$STAGING" -type d -name "__pycache__" -prune -exec rm -rf {} \; 2>/dev/null || true
find "$STAGING" -type d -name ".pytest_cache" -prune -exec rm -rf {} \; 2>/dev/null || true
chmod +x "${STAGING}/scripts/"*.sh "${STAGING}/backend/server.py" 2>/dev/null || true

rm -rf "$APP_DIR"
mv "$STAGING" "$APP_DIR"
echo "  Installed application files."

# --- Launcher ----------------------------------------------------------------
mkdir -p "$BIN_DIR"
cat > "$LAUNCHER" <<EOF
#!/bin/sh
# LUMonitor launcher (generated by scripts/install.sh)
set -e
APP_DIR="${APP_DIR}"
ELECTRON_BIN="${ELECTRON_BIN}"
PYTHON_BIN="\${LUMONITOR_PYTHON:-${DEFAULT_PYTHON}}"
if [ ! -x "\$PYTHON_BIN" ] && ! command -v "\$PYTHON_BIN" >/dev/null 2>&1; then
  PYTHON_BIN=python3
fi
if [ -n "\$ELECTRON_BIN" ] && [ -x "\$ELECTRON_BIN" ]; then
  LUMONITOR_PYTHON="\$PYTHON_BIN"
  export LUMONITOR_PYTHON
  exec "\$ELECTRON_BIN" "\$APP_DIR" "\$@"
fi
if command -v electron >/dev/null 2>&1; then
  LUMONITOR_PYTHON="\$PYTHON_BIN"
  export LUMONITOR_PYTHON
  exec electron "\$APP_DIR" "\$@"
fi
# Browser fallback when Electron is not installed: forward --demo if present.
DEMO=""
for arg in "\$@"; do
  if [ "\$arg" = "--demo" ]; then DEMO="--demo"; fi
done
echo "Electron not found — starting LUMonitor in your browser."
if [ -n "\$DEMO" ]; then
  exec "\$PYTHON_BIN" "\$APP_DIR/backend/server.py" --open --demo
fi
exec "\$PYTHON_BIN" "\$APP_DIR/backend/server.py" --open
EOF
chmod +x "$LAUNCHER"
# Remove launchers, menu entries and icons from the pre-rename app id.
rm -f "${BIN_DIR}/kraken-control" "${DESKTOP_DIR}/kraken-control.desktop" \
      "${CONFIG_HOME}/autostart/kraken-control.desktop" \
      "${ICON_BASE}/32x32/apps/kraken-control.png" "${ICON_BASE}/64x64/apps/kraken-control.png" \
      "${ICON_BASE}/128x128/apps/kraken-control.png" "${ICON_BASE}/256x256/apps/kraken-control.png" \
      "${ICON_BASE}/512x512/apps/kraken-control.png" "${ICON_BASE}/scalable/apps/kraken-control.svg"
echo "  Launcher: ${LAUNCHER}"

# --- Icons & desktop entry ----------------------------------------------------
mkdir -p "${ICON_BASE}/32x32/apps" "${ICON_BASE}/64x64/apps" "${ICON_BASE}/128x128/apps" \
         "${ICON_BASE}/256x256/apps" "${ICON_BASE}/512x512/apps" "${ICON_BASE}/scalable/apps"
for size in 32 64 128 256 512; do
  if [ -f "${APP_DIR}/assets/icon-${size}.png" ]; then
    cp -f "${APP_DIR}/assets/icon-${size}.png" "${ICON_BASE}/${size}x${size}/apps/lumonitor.png"
  fi
done
if [ -f "${APP_DIR}/assets/icon.svg" ]; then
  cp -f "${APP_DIR}/assets/icon.svg" "${ICON_BASE}/scalable/apps/lumonitor.svg"
fi

mkdir -p "$DESKTOP_DIR"
cat > "${DESKTOP_DIR}/lumonitor.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=LUMonitor
GenericName=Liquid Cooler Control
Comment=Control NZXT Kraken and ASUS Ryujin LCD displays, pumps and fans on Linux
Exec="${LAUNCHER}"
TryExec=${LAUNCHER}
Icon=lumonitor
Terminal=false
Categories=System;Monitor;Utility;
Keywords=NZXT;Kraken;Elite;ASUS;Ryujin;LCD;cooler;pump;fan;
StartupNotify=true
StartupWMClass=lumonitor
EOF
chmod 0644 "${DESKTOP_DIR}/lumonitor.desktop"
if have update-desktop-database; then
  update-desktop-database "$DESKTOP_DIR" >/dev/null 2>&1 || true
fi
if have gtk-update-icon-cache; then
  gtk-update-icon-cache -f -q -t "$ICON_BASE" >/dev/null 2>&1 || true
fi
# Refresh the KDE service/icon cache so menu entries and launchers update immediately.
if have kbuildsycoca6; then
  kbuildsycoca6 --noincremental >/dev/null 2>&1 || true
elif have kbuildsycoca5; then
  kbuildsycoca5 --noincremental >/dev/null 2>&1 || true
fi
echo "  Desktop entry and icons installed."

# --- udev permission rule -----------------------------------------------------
UDEV_OK=0
if [ "$INSTALL_UDEV" -eq 1 ]; then
  echo
  echo "Hardware access: installing the one-time udev rule (needs administrator rights)."
  if run_elevated sh "${APP_DIR}/scripts/install-udev.sh"; then
    UDEV_OK=1
  fi
  if [ "$UDEV_OK" -ne 1 ]; then
    echo
    echo "WARNING: The udev rule was not installed yet. Live telemetry still works, but LCD uploads"
    echo "         and fan/pump curves need it. You can also grant access from inside the app:"
    echo "         Settings → Device & access → Grant access."
    echo "         Or run: $(manual_udev_command "${APP_DIR}/scripts/install-udev.sh")"
  fi
else
  echo
  echo "Skipped the udev rule (--no-udev). Install it later from Settings → Device & access."
fi

echo
if [ "$UDEV_OK" -eq 1 ]; then
  echo "Done. LUMonitor is installed and hardware access is ready."
elif [ "$INSTALL_UDEV" -eq 0 ]; then
  echo "Done. LUMonitor is installed (udev rule step skipped)."
else
  echo "Done. LUMonitor is installed; one permission step is still pending (see above)."
fi
echo "Launch it from your application menu or run: ${LAUNCHER}"
echo "Uninstall with: sh '${APP_DIR}/scripts/uninstall.sh'"
