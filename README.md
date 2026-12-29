# LUMonitor

A local-first Linux control center for **liquid coolers with LCD screens** — NZXT Kraken Z53/Z63/Z73, Kraken (2023), Kraken Elite (2023), Kraken Elite (2024), Kraken Plus (2025), and ASUS Ryujin III (360 / White / EVA / Extreme) — built as a replacement for vendor bloatware on KDE/Linux.

It shows live coolant, pump, fan, CPU and GPU telemetry, draws a real-time temperature history, lets you design **what appears on the cooler's round, square or rectangular LCD** — including building your own custom widgets with custom colours, images/GIFs and fonts — and gives you real pump and fan curve control, with everything running locally in a desktop app with a tray icon.

> Unofficial community software. Not affiliated with or endorsed by NZXT or ASUS.

---

## What it can do

### Overview dashboard
- Live coolant temperature gauge with safety status (Optimal / Warm / Hot / Critical).
- Pump and radiator-fan RPM + duty, CPU and GPU temperatures, utilization, load and VRAM.
- CPU / GPU / liquid temperature history chart with 1 / 5 / 10 minute windows and hover inspection.
- Quick card for the current LCD screen with a **Show liquid temp** shortcut.

### Supported devices
LUMonitor reads the cooler's USB vendor/product ID, resolution, screen shape and capabilities automatically and adapts previews, the widget builder, cooling controls and LCD uploads to the panel. The device registry is multi-vendor (`device_profiles.py` + `discovery.py`) and ready for more families.

| Model | USB ID | LCD | Shape | LCD transport | Cooling curves |
| --- | --- | --- | --- | --- | --- |
| NZXT Kraken Z53 / Z63 / Z73 | `1e71:3008` | 320×320 | round 60 mm | 16 memory buckets (RGBX + GIF) | Stored in cooler |
| NZXT Kraken Elite (2023) | `1e71:300c` | 640×640 | round 60 mm | streamed BGR888 frames | Stored in cooler |
| NZXT Kraken (2023) | `1e71:300e` | 240×240 | square 39 mm | streamed RGB565 frames | Stored in cooler |
| NZXT Kraken Elite (2024) | `1e71:3012` | 640×640 | round 69 mm | streamed Q565 frames | Stored in cooler |
| NZXT Kraken Plus (2025) | `1e71:3014` | 240×240 | square 39 mm | streamed RGB565 frames | Stored in cooler |
| ASUS Ryujin III 360 | `0b05:1aa2` | 320×240 | rectangular 3.5″ | BGR framebuffer over bulk EP 0x01 | Host-driven |
| ASUS Ryujin III White | `0b05:1ada` | 320×240 | rectangular 3.5″ | BGR framebuffer over bulk EP 0x01 | Host-driven |
| ASUS Ryujin III EVA | `0b05:1ade` | 320×240 | rectangular 3.5″ | BGR framebuffer over bulk EP 0x01 | Host-driven |
| ASUS Ryujin III Extreme | `0b05:1bcb` | 640×480 | rectangular 3.5″ | RGB framebuffer over bulk EP 0x01 | Host-driven |

The Z3 family is hardware-verified. The other NZXT models use their documented streaming LCD transports, and the ASUS Ryujin III family uses the community liquidctl HID protocol plus the Ryujin III framebuffer protocol. These non-Z3 paths are implemented from community documentation and tested in simulation, but have not been tested on physical hardware here. On Ryujin III the pump/fan duties are host-driven: the controller evaluates your curve every poll tick and sends the resulting duty (keep the app running for variable curves). Firmware GIF files are Z3-only; ASUS and other NZXT models accept still images and live-rendered frames. The udev rule covers all listed USB IDs.

### LCD Studio
Every LCD preview, crop editor, GIF preview, template thumbnail and widget canvas automatically switches between a **round bezel** (Z series, Elite), a **rounded square bezel** (Kraken 2023 / Plus), and a **rectangular bezel** (ASUS Ryujin III), using the panel's real resolution and aspect ratio (240×240, 320×320, 640×640, 320×240 or 640×480). Square/round panels use a logical 320×320 canvas; rectangular panels use a landscape logical canvas (320×240 for 4:3) with adapted built-in templates, snap-grid axes and image cropping. Widgets are rendered natively at the panel resolution so text and gauges stay crisp (including 640×640 and 640×480).
- **Liquid Temp** — the cooler firmware's own built-in screen (the liquid-temperature display on NZXT Kraken, the ROG animation on ASUS Ryujin III). It keeps working even when the app is closed.
- **Live Widgets** — four built-in templates rendered on your PC and pushed to the LCD:
  - *Thermal* — focused liquid temperature ring with pump, fan and CPU stats.
  - *Aurora* — a centred liquid readout over an aurora-inspired background with CPU/GPU chips.
  - *Sensor Stack* — every vital, stacked for a quick glance.
  - *Pulse* — bold liquid readout with a coolant bar and pump/fan cards.
  - Six accent colours, °C/°F, and 3 / 5 / 10 / 30 second refresh intervals.
  - **Customize any built-in template**: every built-in template card has a **Customize** button that loads an editable copy of that layout into the widget builder (name, background, elements and text can then be changed and saved as your own widget).
- **Custom widget builder** — design your own round, square or rectangular widget from scratch:
  - Add **metrics** (12 sensors: liquid/CPU/GPU/NVMe temperatures, pump & fan RPM and duty, CPU/GPU load, memory use, clock), **text**, **ring gauges**, **progress bars**, and **glass panels**.
  - Drag coloured handles directly on the live preview, or enter exact X/Y coordinates in the inspector.
  - Snapping guides while dragging: quarter lines (¼, ½, ¾ of the screen, both axes) by default — hold **Shift** to bypass snapping, or hold **Ctrl** for the finer every-8th grid.
  - Full **undo / redo** history (toolbar or Ctrl+Z / Ctrl+Shift+Z) covering moves, adds, deletes, layer order, properties, colours, backgrounds, images, fonts and name.
  - **Backgrounds**: six built-in themes, **custom flat / gradient / glow colours** (pick a base colour and a brighter colour with the in-app colour picker), or **your own background image or animated GIF behind the widgets** with a **Dim** slider. GIF backgrounds advance on each live refresh.
  - **Fonts**: choose a font for text elements, metric sensor readings, metric labels and bar labels independently. Select from bundled **Noto Sans** plus curated system fonts discovered through fontconfig (DejaVu, Liberation, Ubuntu, Hack, Inconsolata, Adwaita, Noto Mono/Serif and more when installed).
  - **Colour picker**: every colour swatch opens an in-app picker with saturation/value field, hue slider, hex input, presets, recent colours and a working **Pick from screen** eyedropper. It replaces Chromium's native colour popup (whose eyedropper requested screen share and closed itself); on KDE the screen is captured with Spectacle without a portal prompt, with `grim` / `gnome-screenshot` / `scrot` / ImageMagick `import` and Electron `desktopCapturer` as fallbacks. LUMonitor hides itself while capturing so the picker dialog is not in the screenshot.
  - Tune sensor ranges, units, decimals, prefixes/suffixes, font sizes, weights, colours, letter spacing, corner radius, opacity, borders and accent vs. custom colours.
  - Reorder layers (front → back), duplicate or delete elements, and see the exact backend-rendered output as you edit.
  - Save widgets to **My widgets**, edit or delete them, and apply them with **Save & apply to LCD**.
  - The safe area is shown as a dashed circle on round panels or a dashed rounded outline on square and rectangular panels.
- **Images** — drag & drop PNG / JPG / WebP, crop in a preview matching your screen shape with zoom, pan, cover/contain fit, name it, and upload at the panel's resolution. You can also pick one of six built-in procedural backdrops (Aurora Veil, Solar Flare, Abyss, Orchid Haze, Glacier, Graphite).
- **GIFs** — on the Z3 family, drop an animated GIF; it is resized to 320×320, rotated to your orientation, and optimised to fit the cooler's ~24 MB LCD memory. The cooler plays it by itself. Other models stream rendered frames instead of accepting GIF files, so the GIF tab explains that and points you to live widgets with GIF backgrounds.
- **Brightness & orientation** (0 / 90 / 180 / 270°) for every screen; uploaded and live content is rotated on the PC to stay upright on the pump.
- **My screens** — uploaded images and GIFs are saved so you can re-apply or delete them with one click.

### Cooling
- **Pump** and **Fans** channels, each with:
  - Interactive duty curve editor: drag points, double-click to add, right-click / Delete to remove, arrow keys to nudge. Curves map liquid temperature (°C) to duty %.
  - Presets: Silent, Balanced, Performance (plus Custom).
  - Fixed speed mode with a slider (pump 20–100 %, fans 0–100 %).
  - Live current-temperature marker on the graph and live RPM / duty readouts.
  - **Set 100 %** shortcut.
- Safety built in: the pump never goes below 20 %, and both channels are forced to 100 % at **59 °C** liquid temperature. Every curve ends with an explicit safety ramp to 100 % at 59 °C.
- Applied curves are saved and automatically re-applied whenever LUMonitor connects to the cooler.

### Desktop integration
- Frameless Electron window with a KDE-friendly tray icon: Show window, jump to sections, switch back to liquid temperature, or quit. Closing the window keeps live widgets running in the tray (configurable).
- **Launch at login** toggle (starts minimized in the tray).
- **Restore liquid screen on quit** toggle (default on) so the LCD never freezes on a stale live frame when the app isn't running.
- One-time permission setup from inside the app: **Grant access** installs a small udev rule with KDE's polkit dialog, or you can run one command manually.

### Privacy & security
- Backend binds only to `127.0.0.1` on an ephemeral port and requires a random per-run token, exchanged for an `HttpOnly`, `SameSite=Strict` cookie. Mutating requests also need `X-Lumonitor-Request: 1`.
- No cloud, no account, no telemetry. Saved screens and settings live in your home directory.

---

## Requirements

LUMonitor runs on any modern Linux distribution (Arch, Debian/Ubuntu/Mint/Pop!_OS, Fedora/RHEL/Nobara, openSUSE, Alpine, Void, Gentoo, …) on x86_64 or aarch64. It is a per-user install using standard XDG directories and freedesktop desktop/icon files; the installer and helpers are POSIX `sh` scripts, so bash is not required.

- **Python 3.8+ with Pillow** (LCD rendering, GIF optimisation and image processing).
- **Electron** (optional): provides the desktop window and tray icon. Without Electron, the launcher still works and opens the UI in your default web browser (keep the tab open for live widgets).
- **Privilege helper** (`sudo`, `doas`, or polkit `pkexec`) for the one-time udev rule. In-app **Grant access** uses `pkexec`; otherwise run the one-line manual command shown in the app.
- **NZXT Kraken**: Linux with the in-tree `nzxt_kraken3` hwmon driver (Linux 6.10+; verified on 7.3). It provides coolant temperature, pump/fan RPM and duties through `/sys/class/hwmon`.
- **ASUS Ryujin III**: no extra kernel driver is required; telemetry and cooling run over the device's HID interface (covered by the same udev rule).

The installer can detect your package manager and install the missing Python/Pillow (and Electron, where your distro packages it) automatically:

```bash
sh scripts/install.sh --install-deps
```

Or install the packages yourself. Typical package names:

| Distribution family | Core packages (Python + Pillow) | Optional desktop packages |
| --- | --- | --- |
| Arch / Manjaro / EndeavourOS | `python python-pillow` | `electron polkit` |
| Debian / Ubuntu / Mint / Pop!_OS | `python3 python3-pil` | `electron` (if available in your release) or `pkexec` |
| Fedora / RHEL / Nobara | `python3 python3-pillow` | `electron polkit` |
| openSUSE | `python3 python3-Pillow` | `electron polkit` |
| Alpine | `python3 py3-pillow` | `electron polkit` |
| Void | `python3 python3-Pillow` | `electron polkit` |
| Gentoo | `dev-lang/python dev-python/pillow` | Electron via your overlay/package |

Alternatively, install Pillow with `python3 -m pip install --user Pillow`. After installing, `sh scripts/install.sh --check` reports the detected distro, package manager, Python/Pillow and Electron.

---

## Install

From this folder:

```bash
sh scripts/install.sh
# or let the installer add missing Python/Pillow/Electron packages:
sh scripts/install.sh --install-deps
```

The installer:

1. Detects your distribution's package manager (pacman, apt, dnf, zypper, apk, xbps, emerge, eopkg, tdnf) if `--install-deps` is used; missing dependencies are reported with the right command for your distro otherwise.
2. Copies the app into `~/.local/share/lumonitor/app` (separate from your saved screens and backgrounds, so reinstalling or updating never deletes user data).
3. Creates the launcher `~/.local/bin/lumonitor` (Electron desktop app if available, otherwise browser UI) and the application-menu entry and icons (`~/.local/share/applications/lumonitor.desktop`).
4. Installs `/etc/udev/rules.d/70-lumonitor.rules` using `sudo`, `doas` or `pkexec` (one password prompt), removes any legacy `70-kraken-control.rules`, reloads udev rules and refreshes permissions on the connected cooler.

**Upgrading from Kraken Control:** on first launch LUMonitor copies `~/.config/kraken-control/config.json` and saved screens/backgrounds from `~/.local/share/kraken-control` into the new locations automatically, and the installer removes the old launcher, menu entry and autostart file. Your active LCD widget and cooling curves are preserved.

Options:

```bash
sh scripts/install.sh --no-udev        # skip automatic udev rule installation; grant access in-app later
sh scripts/install.sh --install-deps   # install missing Python/Pillow/Electron with the detected package manager
sh scripts/install.sh --check          # show detected distro, package manager and dependency status
```

Environment overrides: `LUMONITOR_INSTALL_DIR` (custom app directory), `LUMONITOR_PYTHON` (Python interpreter) and `LUMONITOR_ELECTRON` (Electron binary).

If you skip the udev step, or the prompt is declined, you can finish the permission step inside the app: **Settings → Device & access → Grant access** (or the banner on any page). A polkit authorization dialog installs the rule when `pkexec` is available. Manual alternative (works with `sudo`, `doas`, or as root):

```bash
sudo sh ~/.local/share/lumonitor/app/scripts/install-udev.sh
```

### Run without installing

```bash
./run.sh            # desktop app from the checkout
./run.sh --demo     # simulated cooler (use --demo-model kraken_2023, elite_2024, ryujin3_360, etc.), no hardware needed
```

The demo mode uses a separate config folder and never touches your real settings or cooler.

```bash
# Browser UI without Electron:
LUMONITOR_BROWSER=1 ./run.sh --demo
```

---

## First run

1. Launch **LUMonitor** from the application menu or run `~/.local/bin/lumonitor`.
2. On the first launch, if the udev rule is not in place yet, you'll see real telemetry already (the kernel hwmon files are world-readable) plus a **Grant access** prompt. Telemetry works immediately; LCD control and fan/pump curves need the permission step.
3. Once access is granted, LUMonitor applies its first-run defaults: it switches the LCD to the firmware **liquid temperature** screen and reads the current brightness and orientation (it does not change them yet). You can then pick any screen in **LCD Studio**. If your cooler's current screen was something custom, LUMonitor shows that state as unavailable until access is granted, then reflects what is actually on it.
4. Pump and fan curves are **not** changed on first run — the cards show “Cooler default” with the cooler's own behavior. Click **Apply** on a curve when you want LUMonitor to manage it.

---

## Using LUMonitor

### LCD Studio
- Pick a source tab on the right. The large left preview updates as you stage a change; the badge tells you whether it is **On display** or **Preview · not applied**.
- **Live Widget**: choose a built-in template (or one of your own widgets), accent and refresh rate, then **Apply live widget**. Frames are rendered locally with Pillow at the panel's native resolution and uploaded every few seconds. The interval options start at 3 s to leave comfortable USB headroom. Press **Customize** on any built-in template to open an editable copy in the widget builder.
- **Custom widgets**: in the Live tab press **New widget**, the **Customize** button on a built-in template, or the pencil icon on a saved widget to open the Widget builder:
  1. Name the widget and pick a background: a built-in theme, **Custom** (Solid / Gradient / Glow with base and brighter colours), or the image button at the end of the background swatches to upload a PNG/JPG/WebP/GIF behind the widgets (with a Dim slider). Selecting a theme or Custom colour clears an image background; use Remove on the image bar to go back.
  2. Add elements from the palette on the left — *Metric*, *Text*, *Ring gauge*, *Bar* or *Panel*.
  3. Drag a coloured handle on the preview to move that element. Handles sit at each element's centre; numeric X/Y fields are also in the inspector. While dragging, guides appear at every quarter of the screen (25%, 50% and 75% vertically and horizontally) and the element snaps to the nearest guide. Hold **Ctrl** while dragging to switch to the finer grid at every 8th of the screen (12.5%, 25%, 37.5%, 50%, 62.5%, 75% and 87.5%); hold **Shift** to bypass snapping and place elements freely. Pressing or releasing Ctrl/Shift mid-drag updates snapping immediately (Shift wins if both are held).
  4. Undo and redo any change with the toolbar buttons or **Ctrl+Z** / **Ctrl+Shift+Z** (Ctrl+Y also redoes). A drag, slider sweep, checkbox toggle, layer move, background change or deletion is one undo step; continuous typing or colour-picking coalesces into a single step.
  5. Select an element (handle or layer row) to edit its properties in the right-hand inspector. For rings and bars, the min/max range is entered in the selected unit (°F values are converted automatically when the app is showing °F). Text elements, metric values, metric labels and bar labels each have their own **Font** selector.
  6. Click any colour swatch to open the in-app colour picker. Use the SV field, hue slider, hex box, presets, recent colours, or **Pick from screen**. On Wayland/KDE the screen is captured through Spectacle; the app hides itself for a moment so the capture shows the desktop, not the picker dialog.
  7. Reorder layers with the arrows (top of the list = drawn last / in front), duplicate or delete elements. *Panel* elements are added at the back so they can act as cards; delete is disabled when only one element remains.
  8. Press **Save widget** to keep it in **My widgets**, or **Save & apply to LCD** to save and switch the cooler to it immediately. A saved widget can be selected like a template and applied later, edited, or deleted; it is also restored automatically if it was active when the app closed.
  - Keep important content inside the dashed safe-area guide. Pixels outside the physical bezel are hidden.
- **Image**: drop an image or click the drop zone. Use Cover/Contain, zoom slider or mouse wheel, and drag to reposition inside the crop preview. Name it and click **Upload & apply image**. Or just click a built-in backdrop and **Apply backdrop**.
- **GIF**: on the Z3 family, drop a `.gif`. It previews immediately; click **Upload & apply GIF**. It is resized to 320×320 and optimised; if it is larger than the cooler's ~24 MB limit even after optimisation you'll get a clear error and can shorten/re-export it. On other models (NZXT 2023+/Elite/Plus and ASUS Ryujin III) the GIF tab explains that firmware GIF upload isn't supported and suggests a live widget with a GIF background or a still image.
- **Brightness** saves automatically as you slide. **Orientation** applies immediately and re-uploads the active screen rotated.
- **My screens** holds your uploads. Deleting the active screen returns the LCD to liquid temperature.

### Cooling curves
- The graph is interactive: drag a point to move it (temperatures stay ordered, values snap to whole % and °C), double-click the graph to add a point, right-click a point (or select and press Delete / Backspace) to remove it, arrow keys nudge the selected point.
- The dashed amber line is the mandatory safety ramp to 100 % at 59 °C. You cannot edit below 20 °C or above 58 °C — 59 °C is reserved for the 100 % safety point.
- Click **Apply to pump / Apply to fans** to write the curve to the cooler. **Unsaved changes** appears whenever the staged curve differs from what is applied.
- **Set 100 %** overrides a channel with a flat 100 % curve.

### Settings
- **Temperature unit** °C / °F is used across the UI and live LCD widgets.
- **Launch at login** creates `~/.config/autostart/lumonitor.desktop` (starts minimized).
- **Minimize to tray on close** keeps live widgets updating when the window is closed.
- **Restore liquid screen on quit** switches back to the firmware temperature screen when the app exits (and on system shutdown). The saved screen is re-applied next time you start the app.
- **Device & access** shows live permission state, hardware details, paths and the diagnostics log.

---

## How it works

- **Telemetry**: reads coolant temperature, pump RPM/duty, and fan RPM/duty from the `nzxt_kraken3` hwmon driver. CPU comes from `coretemp` / `k10temp` / thermal zones, GPU from `nvidia-smi` or `amdgpu` hwmon, NVMe from its hwmon sensor.
- **Control over USB**:
  - Interface 1 is HID and stays bound to the kernel; reports go through `/dev/hidrawN` (64-byte numbered reports, 64-byte responses matched by `(report id + 1, sub-command)` with status in byte 14).
  - Interface 0 is vendor-specific with a bulk OUT endpoint `0x02`; it is claimed through usbfs ioctls on `/dev/bus/usb/BBB/DDD` (no libusb/pyusb needed).
  - On the Z3 family, LCD images go into 16 memory buckets of 24,320 KiB. Static/live frames alternate between two 512 KiB slots so the bucket currently on screen is never overwritten; the switch is tear-free. GIFs get the whole memory. The 20-byte upload header is sent as its own short bulk transfer, then data in 512-byte transfers, exactly as the firmware expects.
  - On Kraken (2023) / Plus, frames are streamed bucket-free as RGB565 big-endian (`0x06`) through a `36 01 00 01 06` transfer; on Kraken Elite (2023) firmware 2.x as BGR888 (`0x09`); on Kraken Elite (2024) as Q565 (`0x08`, a QOI-style compressed RGB565 format implemented in `q565.py`). Streaming never touches the flash-backed memory buckets.
  - Pump/fan curves are 40-byte duty arrays for liquid temperatures 20–59 °C, sent in a `0x72` report; 2023+ models use the `01 01 00` / `02 01 01` channel tuples, Z3 uses `01 00 00` / `02 00 00`.
- **Screen-aware composition**: built-in templates and starter layouts stay inside the visible circle on round panels; square panels (Kraken 2023 / Plus) show the full square; rectangular panels (ASUS Ryujin III) use landscape layouts sized to 4:3. The widget builder uses the panel's logical canvas (320×320, 320×240, etc.), snap grids along each axis, and its preview stage matches the physical aspect ratio. Custom widgets are rendered natively at 240×240, 320×320, 640×640, 320×240 or 640×480.
- **Performance**: static frontend assets are cached in memory with mtime validation; rendered custom widgets use a single RGBA compositing pass instead of full-frame colour conversions per element; glow layers, fonts, font discovery and background image/GIF frames are cached; GIF background frames are decoded once at logical size; host-curve duties are only written when they change; LCD preview resolution checks reuse the already-known device profile.
- **No kernel patches, no daemons**: the only system-wide artifact is the udev rule.

### File locations

| What | Where |
| --- | --- |
| Application files | `~/.local/share/lumonitor/app/` |
| Launcher | `~/.local/bin/lumonitor` |
| Settings & saved screen metadata | `~/.config/lumonitor/config.json` |
| Saved images / GIFs | `~/.local/share/lumonitor/assets/` |
| Custom widget backgrounds | `~/.local/share/lumonitor/widget_backgrounds/` |
| Electron backend log | `~/.config/LUMonitor/backend.log` |
| udev rule | `/etc/udev/rules.d/70-lumonitor.rules` |

---

## Uninstall

```bash
sh ~/.local/share/lumonitor/app/scripts/uninstall.sh            # app files; keeps settings, screens and udev rule
sh ~/.local/share/lumonitor/app/scripts/uninstall.sh --udev     # also remove the udev rule (asks for admin rights)
sh ~/.local/share/lumonitor/app/scripts/uninstall.sh --purge    # also remove config + saved screens
```

Or from the checkout: `./scripts/uninstall.sh --udev --purge`.

---

## Troubleshooting

**“One-time setup: grant your user access” won't go away**
- Click **Grant access** and enter your login password in the system polkit dialog (installed with `pkexec` on most desktops).
- Or run `sudo sh ~/.local/share/lumonitor/app/scripts/install-udev.sh` (use `doas` instead of `sudo` if that is what your distro provides).
- Verify with `ls -l /dev/hidraw6 /dev/bus/usb/001/008` and `getfacl /dev/hidraw6`: your user should have `rw`. Access is granted to the active session through udev `uaccess` ACLs (logind or elogind), not a distro-specific group.
- On minimal systems without logind/elogind `uaccess` support, add a udev rule with your user's group or grant access manually.
- Press **Rescan device** or wait a couple of seconds; the app reconnects automatically. A replug also works.

**I clicked Apply but the LCD didn't change**
- Check the diagnostics log at the bottom of Settings; real device errors appear there.
- Make sure no other tool (NZXT CAM in a VM, another Kraken script, CoolerControl/liquidctl) is using the cooler. Only one program should own the LCD at a time.
- Large GIFs near 24 MB take several seconds to upload. Wait for the “LCD updated” toast.
- If the device ever becomes stuck after unplugging, rescan or replug its USB header.

**The display doesn't show my temperature**
- Open **LCD Display → Liquid Temp → Show liquid temperature** (or the Overview card's **Show liquid temp** button). Once access is granted, the app's first-run default is also the firmware liquid screen.
- The firmware temperature screen always stays live, even with the app closed.

**No CPU / GPU temperature**
- CPU requires a hwmon driver (`coretemp` for Intel, `k10temp` for AMD).
- NVIDIA GPUs use `nvidia-smi` (install the NVIDIA driver). AMD uses `amdgpu` hwmon. Other GPUs simply show `--`.

**Window doesn't appear on launch**
- It may have started hidden in the tray from the last `--minimized` session (check your system tray / “Launch at login”). Run `lumonitor` from a terminal or left-click the tray icon.
- Check `~/.config/LUMonitor/backend.log`; make sure Python 3.8+, Pillow and (for the window/tray) Electron are installed. `sh scripts/install.sh --check` shows what was detected.
- On GNOME, tray icons need the AppIndicator/KStatusNotifierItem extension; the window itself works without it.

**App menu or taskbar still shows the old icon after upgrading**
- Desktop shells cache launcher icons in memory. KDE Plasma may keep the previous icon for an already-running window/panel until the shell reloads its icon cache:
  ```bash
  kbuildsycoca6 --noincremental
  gtk-update-icon-cache -f -t ~/.local/share/icons/hicolor
  systemctl --user restart plasma-plasmashell.service   # or log out and back in
  ```
- On GNOME/XFCE, log out and back in if the old icon is still shown; the icon files in `~/.local/share/icons/hicolor` are already the Prism Beam artwork.

**Kernel driver isn't loaded**
- For NZXT coolers, `nzxt_kraken3` is in-tree on modern kernels. Check `ls /sys/class/hwmon/*/name` for `z53`; if missing, load `modprobe nzxt_kraken3` and make sure the pump's USB header and SATA power are connected. Without the driver the app can still talk to the LCD and cooling over HID directly once permitted, but telemetry is reduced.
- ASUS Ryujin III coolers do not use `nzxt_kraken3`; they report telemetry directly over HID. If no cooler is detected, check that the USB header and SATA/power cables are connected and rescan.

---

## Development

```
backend/
  server.py            local HTTP/SSE server, token/cookie auth, static UI
  lumonitor/
    hardware.py        NZXT hidraw + usbfs transport, discovery helpers, NZXT LCD protocols
    asus_ryujin.py     ASUS Ryujin III HID telemetry/cooling + LCD framebuffer driver
    device_profiles.py unified multi-vendor VID/PID profile registry
    discovery.py       multi-vendor USB/HID/usbfs discovery and device factory
    controller.py      device lifecycle, polling, LCD/cooling/settings logic, persistence, host curves
    renderer.py        Pillow live templates, backdrops, GIF optimisation, pixel packing
    custom_widgets.py  custom widget layout validation, backgrounds/fonts, template bases, Pillow renderer
    fonts.py           bundled + fontconfig-discovered font catalogue
    q565.py            Q565 encoder/decoder for Kraken Elite (2024) frames
    curves.py          curve validation, 40-point interpolation and single-point duty evaluation
    sensors.py         hwmon and CPU/GPU/NVMe/memory telemetry
    mock.py            simulated cooler models (demo) and demo sensors
    constants.py       presets, templates, accents, limits, NZXT device profiles
frontend/              no-build ES modules + CSS (incl. widget-builder.js, color-picker.js), bundled Noto Sans fonts
electron/              main process (backend child process, tray, window) + preload bridge
scripts/               install, uninstall, install-udev, run helpers
tests/                 unit/protocol/controller tests and dev helpers
udev/                  udev rule template
```

Run the test suite (no hardware needed):

```bash
python3 -m unittest discover -s tests -p 'test_*.py' -v
```

Run the backend standalone in demo:

```bash
python3 backend/server.py --demo --port 8787 --config-dir /tmp/lum-demo-config --data-dir /tmp/lum-demo-data
# optional: add --demo-model kraken_2023 | elite_2023 | elite_2024 | plus_2025 | ryujin3_360 | ryujin3_white | ryujin3_eva | ryujin3_extreme
# open the printed http://127.0.0.1:8787/?token=... URL
```

Protocol implementation was informed by the community reverse-engineering of the NZXT Kraken Z / 2023 / Elite / Plus families (liquidctl, `krakenlcd`, camless protocol notes, the in-kernel `nzxt-kraken3` driver) and the ASUS Ryujin III cooler/LCD protocol (liquidctl `asus_ryujin` and the Ryujin III framebuffer work). All code here is an independent implementation. Non-Z3 and ASUS LCD/cooling paths have not been tested on physical hardware in this project; bug reports from owners of those models are welcome.

### Credits & licenses

- Application code: MIT (see `LICENSE`).
- Noto Sans fonts bundled in `frontend/fonts/`: SIL Open Font License 1.1 (see `frontend/fonts/OFL.txt`). System fonts are discovered from fontconfig at runtime and are not redistributed.
- Protocol knowledge: liquidctl contributors, `krakenlcd`, camless contributors, and the Linux `nzxt-kraken3` hwmon driver authors.
