"""Controller tests in demo mode (no hardware needed)."""

import base64
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "backend"))

from PIL import Image, ImageDraw  # noqa: E402

from lumonitor import curves, custom_widgets  # noqa: E402
from lumonitor.controller import (  # noqa: E402
    ApiError,
    Controller,
    LEGACY_AUTOSTART_NAME,
    MIGRATION_MARKER,
    default_config,
)
from lumonitor.mock import MockKrakenZ  # noqa: E402


def png_base64(width=900, height=600):
    img = Image.new("RGB", (width, height), (18, 36, 70))
    d = ImageDraw.Draw(img)
    d.ellipse([200, 100, 700, 500], fill=(34, 211, 238))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode()


def gif_base64(frames=6, size=120):
    imgs = []
    for i in range(frames):
        im = Image.new("RGB", (size, size), (10 + i * 25, 30, 70))
        ImageDraw.Draw(im).ellipse([20 + i * 5, 20, 80 + i * 5, 80], fill=(250, 140, 40))
        imgs.append(im)
    buf = io.BytesIO()
    imgs[0].save(buf, format="GIF", save_all=True, append_images=imgs[1:], duration=80, loop=0)
    return base64.b64encode(buf.getvalue()).decode(), buf.getvalue()


class DemoControllerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="lum-test-")
        base = Path(self.tmp.name)
        self.config_dir = base / "config"
        self.data_dir = base / "data"
        self.xdg_config = base / "xdg-config"
        self._old_xdg = os.environ.get("XDG_CONFIG_HOME")
        self._old_home = os.environ.get("HOME")
        os.environ["XDG_CONFIG_HOME"] = str(self.xdg_config)
        self.ctrl = Controller(demo=True, config_dir=self.config_dir, data_dir=self.data_dir)

    def tearDown(self):
        self.ctrl.shutdown()
        if self._old_xdg is None:
            os.environ.pop("XDG_CONFIG_HOME", None)
        else:
            os.environ["XDG_CONFIG_HOME"] = self._old_xdg
        if self._old_home is None:
            os.environ.pop("HOME", None)
        else:
            os.environ["HOME"] = self._old_home
        self.tmp.cleanup()

    def test_initial_state_is_liquid_and_configured(self):
        state = self.ctrl.state()
        self.assertTrue(state["demo"])
        self.assertEqual(state["device"]["access"], "demo")
        self.assertTrue(state["device"]["connected"])
        self.assertEqual(state["lcd"]["mode"], "liquid")
        self.assertTrue(state["lcd"]["configured"])
        self.assertEqual(state["lcd"]["brightness"], 70)
        self.assertEqual(state["lcd"]["orientation"], 0)
        self.assertGreater(len(state["history"]), 100)
        self.assertIsNotNone(state["readings"]["liquid_temp_c"])
        self.assertTrue((self.config_dir / "config.json").exists())
        # Persisted config should mark LCD configured and liquid.
        self.assertTrue(state["lcd"]["configured"])

    def test_live_screen_and_rotation(self):
        state = self.ctrl.set_lcd_screen({"type": "live", "template": "aurora", "accent": "#8b5cf6", "refreshInterval": 5})
        lcd = state["lcd"]
        self.assertEqual(lcd["mode"], "live")
        self.assertIn("Aurora", lcd["activeTitle"])
        self.assertEqual(lcd["live"]["template"], "aurora")
        self.assertEqual(lcd["live"]["accent"], "#8b5cf6")
        self.assertEqual(lcd["live"]["refreshInterval"], 5)
        self.assertIsNone(lcd["live"]["custom"])
        mock = self.ctrl._device
        self.assertIsInstance(mock, MockKrakenZ)
        self.assertEqual(mock.screen["kind"], "raw")
        uploads = mock.screen["uploads"]
        # Brightness does not re-upload; orientation does.
        state = self.ctrl.set_lcd_brightness(35)
        self.assertEqual(state["lcd"]["brightness"], 35)
        self.assertEqual(mock.brightness, 35)
        self.assertEqual(mock.screen["uploads"], uploads)
        state = self.ctrl.set_lcd_orientation(180)
        self.assertEqual(state["lcd"]["orientation"], 180)
        self.assertEqual(mock.orientation, 180)
        self.assertEqual(state["lcd"]["mode"], "live")
        self.assertGreater(mock.screen["uploads"], uploads)
        # Invalid values
        with self.assertRaises(ApiError):
            self.ctrl.set_lcd_brightness(101)
        with self.assertRaises(ApiError):
            self.ctrl.set_lcd_orientation(45)
        with self.assertRaises(ApiError):
            self.ctrl.set_lcd_screen({"type": "live", "template": "nope", "accent": "#22d3ee", "refreshInterval": 5})
        with self.assertRaises(ApiError):
            self.ctrl.set_lcd_screen({"type": "live", "template": "thermal", "accent": "#22d3ee", "refreshInterval": 2})

    def test_image_upload_crop_saved_and_reapplied(self):
        state = self.ctrl.set_lcd_screen({"type": "image", "pngBase64": png_base64(), "name": "Mountain <Test>"})
        self.assertEqual(state["lcd"]["mode"], "image")
        self.assertEqual(state["lcd"]["activeTitle"], "Mountain <Test>")
        self.assertEqual(len(state["assets"]), 1)
        asset = state["assets"][0]
        self.assertEqual(asset["kind"], "image")
        path = self.data_dir / "assets" / asset["filename"]
        self.assertTrue(path.exists())
        with Image.open(path) as saved:
            self.assertEqual(saved.size, (320, 320))
        mock = self.ctrl._device
        self.assertEqual(mock.screen["kind"], "raw")
        self.assertEqual(mock.screen["size"], 320 * 320 * 4)
        # Applying another source then re-applying the saved asset works.
        state = self.ctrl.set_lcd_screen({"type": "builtin", "id": "solar"})
        self.assertEqual(state["lcd"]["mode"], "builtin")
        self.assertEqual(state["lcd"]["activeTitle"], "Solar Flare")
        self.assertEqual(len(state["assets"]), 1)
        state = self.ctrl.set_lcd_screen({"type": "asset", "assetId": asset["id"]})
        self.assertEqual(state["lcd"]["mode"], "image")
        self.assertEqual(state["lcd"]["assetId"], asset["id"])
        # Bad data is rejected without creating assets
        with self.assertRaises(ApiError):
            self.ctrl.set_lcd_screen({"type": "image", "pngBase64": "!!!notbase64", "name": "bad"})
        with self.assertRaises(ApiError):
            self.ctrl.set_lcd_screen({"type": "image", "pngBase64": base64.b64encode(b"not an image").decode()})
        self.assertEqual(len(self.ctrl.state()["assets"]), 1)

    def test_gif_upload_and_delete_active_asset(self):
        b64, raw_gif = gif_base64()
        state = self.ctrl.set_lcd_screen({"type": "gif", "gifBase64": b64, "name": "Orbit"})
        self.assertEqual(state["lcd"]["mode"], "gif")
        asset = state["assets"][0]
        self.assertEqual(asset["kind"], "gif")
        self.assertEqual(asset["frames"], 6)
        path = self.data_dir / "assets" / asset["filename"]
        self.assertEqual(path.read_bytes(), raw_gif)
        mock = self.ctrl._device
        self.assertEqual(mock.screen["kind"], "gif")
        self.assertGreater(mock.screen["size"], 6)  # processed GIF
        # Delete the active asset -> falls back to liquid and removes its file.
        state = self.ctrl.delete_asset(asset["id"])
        self.assertEqual(state["lcd"]["mode"], "liquid")
        self.assertEqual(state["assets"], [])
        self.assertFalse(path.exists())
        with self.assertRaises(ApiError):
            self.ctrl.delete_asset(asset["id"])

    def test_cooling_curves_fixed_and_validation(self):
        state = self.ctrl.set_cooling("pump", {"mode": "curve", "preset": "silent"})
        pump = state["cooling"]["pump"]
        self.assertTrue(pump["configured"])
        self.assertEqual(pump["preset"], "silent")
        mock = self.ctrl._device
        expected = curves.interpolate_duties(curves.preset_points("pump", "silent"), "pump")
        self.assertEqual(mock.curves["pump"], expected)
        # Custom curve
        pts = [[20, 40], [30, 55], [45, 85], [50, 100]]
        state = self.ctrl.set_cooling("pump", {"mode": "curve", "curve": pts})
        self.assertEqual(state["cooling"]["pump"]["preset"], "custom")
        self.assertEqual(state["cooling"]["pump"]["curve"], pts)
        self.assertEqual(mock.curves["pump"], curves.interpolate_duties(pts, "pump"))
        # Fan fixed
        state = self.ctrl.set_cooling("fan", {"mode": "fixed", "fixed": 45})
        self.assertEqual(state["cooling"]["fan"]["mode"], "fixed")
        self.assertEqual(state["cooling"]["fan"]["fixed"], 45)
        self.assertEqual(mock.curves["fan"], [45] * 39 + [100])
        # Switching back to curve retains the remembered curve points.
        state = self.ctrl.set_cooling("fan", {"mode": "curve", "preset": "performance"})
        self.assertEqual(state["cooling"]["fan"]["preset"], "performance")
        state = self.ctrl.set_cooling("fan", {"mode": "fixed", "fixed": 50})
        self.assertEqual(state["cooling"]["fan"]["fixed"], 50)
        self.assertEqual(len(state["cooling"]["fan"]["curve"]), 6)  # preserved UI curve
        # Max reset
        state = self.ctrl.reset_cooling("fan")
        self.assertEqual(state["cooling"]["fan"]["fixed"], 100)
        self.assertEqual(mock.curves["fan"], [100] * 40)
        # Validation
        with self.assertRaises(ApiError):
            self.ctrl.set_cooling("pump", {"mode": "curve", "curve": [[20, 5], [30, 40]]})
        with self.assertRaises(ApiError):
            self.ctrl.set_cooling("fan", {"mode": "fixed", "fixed": 120})
        with self.assertRaises(ApiError):
            self.ctrl.set_cooling("bogus", {"mode": "fixed", "fixed": 50})
        with self.assertRaises(ApiError):
            self.ctrl.set_cooling("fan", {"mode": "curve", "curve": [[20, 50]]})

    def test_settings_and_autostart(self):
        state = self.ctrl.update_settings({"unit": "f", "restoreOnExit": False, "closeToTray": False})
        self.assertEqual(state["settings"]["unit"], "f")
        self.assertFalse(state["settings"]["restoreOnExit"])
        self.assertFalse(state["settings"]["closeToTray"])
        # Changed unit while in live mode should re-render with the new unit.
        state = self.ctrl.set_lcd_screen({"type": "live", "template": "thermal", "accent": "#22d3ee", "refreshInterval": 3})
        uploads = state["lcd"]["uploadCount"]
        state = self.ctrl.update_settings({"unit": "c"})
        self.assertEqual(state["settings"]["unit"], "c")
        self.assertGreater(state["lcd"]["uploadCount"], uploads)
        # Autostart desktop entry (and cleanup of a legacy pre-rename entry)
        legacy_autostart = self.xdg_config / "autostart" / LEGACY_AUTOSTART_NAME
        legacy_autostart.parent.mkdir(parents=True, exist_ok=True)
        legacy_autostart.write_text("legacy")
        state = self.ctrl.update_settings({"autostart": True})
        self.assertTrue(state["settings"]["autostart"])
        autostart = self.xdg_config / "autostart" / "lumonitor.desktop"
        self.assertTrue(autostart.exists())
        self.assertFalse(legacy_autostart.exists())
        content = autostart.read_text()
        self.assertIn("--minimized", content)
        self.assertIn("Name=LUMonitor", content)
        legacy_autostart.write_text("legacy")
        state = self.ctrl.update_settings({"autostart": False})
        self.assertFalse(autostart.exists())
        self.assertFalse(legacy_autostart.exists())
        # Invalid settings
        with self.assertRaises(ApiError):
            self.ctrl.update_settings({"unit": "kelvin"})
        with self.assertRaises(ApiError):
            self.ctrl.update_settings({"closeToTray": "yes"})
        with self.assertRaises(ApiError):
            self.ctrl.update_settings({"unknown": True})
        state = self.ctrl.reset_preferences()
        self.assertEqual(state["settings"]["unit"], "c")
        self.assertTrue(state["settings"]["closeToTray"])
        self.assertTrue(state["settings"]["restoreOnExit"])
        self.assertFalse(state["settings"]["autostart"])

    def test_persistence_and_reapply_on_restart(self):
        self.ctrl.set_lcd_brightness(38)
        self.ctrl.set_lcd_orientation(270)
        self.ctrl.set_lcd_screen({"type": "live", "template": "pulse", "accent": "#34d399", "refreshInterval": 10})
        self.ctrl.set_cooling("pump", {"mode": "curve", "preset": "performance"})
        self.ctrl.set_cooling("fan", {"mode": "fixed", "fixed": 42})
        self.ctrl.set_lcd_screen({"type": "builtin", "id": "glacier"})
        # Re-apply live so config ends in live mode with all visual settings.
        self.ctrl.set_lcd_screen({"type": "live", "template": "pulse", "accent": "#34d399", "refreshInterval": 10})
        self.ctrl.shutdown()

        # Fresh controller from the same config/data directories.
        fresh = Controller(demo=True, config_dir=self.config_dir, data_dir=self.data_dir)
        try:
            state = fresh.state()
            self.assertEqual(state["lcd"]["mode"], "live")
            self.assertEqual(state["lcd"]["brightness"], 38)
            self.assertEqual(state["lcd"]["orientation"], 270)
            self.assertEqual(
                state["lcd"]["live"],
                {"template": "pulse", "accent": "#34d399", "refreshInterval": 10, "custom": None, "widgetId": None, "widgetName": None},
            )
            self.assertEqual(state["cooling"]["pump"]["preset"], "performance")
            self.assertEqual(state["cooling"]["fan"]["fixed"], 42)
            self.assertEqual(state["cooling"]["fan"]["mode"], "fixed")
            mock = fresh._device
            self.assertEqual(mock.brightness, 38)
            self.assertEqual(mock.orientation, 270)
            self.assertEqual(mock.screen["kind"], "raw")
            self.assertEqual(mock.curves["pump"], curves.interpolate_duties(curves.preset_points("pump", "performance"), "pump"))
            self.assertEqual(mock.curves["fan"], [42] * 39 + [100])
        finally:
            fresh.shutdown()

    def test_custom_widget_save_apply_and_persist(self):
        layout = custom_widgets.starter_layout("#22d3ee")
        # Make it clearly distinct: ocean background + a custom text line.
        layout["background"] = "ocean"
        layout["elements"].append({"id": "note", "type": "text", "text": "DEEP BLUE", "x": 160, "y": 78, "size": 12, "weight": "bold", "color": "#67e8f9", "tracking": 1.5})
        res = self.ctrl.save_widget({"name": "Night Watch", "layout": layout})
        widget = res["widget"]
        self.assertEqual(widget["name"], "Night Watch")
        self.assertEqual(widget["layout"]["background"], "ocean")
        self.assertEqual(len(widget["layout"]["elements"]), 7)
        self.assertEqual(len(res["state"]["widgets"]), 1)
        wid = widget["id"]
        # Update the same widget in place (same id, still one widget).
        layout["elements"][0]["thickness"] = 14
        res = self.ctrl.save_widget({"id": wid, "name": "Night Watch 2", "layout": layout})
        self.assertEqual(res["widget"]["id"], wid)
        self.assertEqual(len(res["state"]["widgets"]), 1)
        self.assertEqual(res["widget"]["layout"]["elements"][0]["thickness"], 14)
        # Invalid / empty widgets are rejected.
        with self.assertRaises(ApiError):
            self.ctrl.save_widget({"name": "Empty", "layout": {"background": "obsidian", "elements": []}})
        with self.assertRaises(ApiError):
            self.ctrl.save_widget({"name": "Junk", "layout": {"elements": [{"type": "nonsense"}]}})
        # Apply the custom widget live.
        state = self.ctrl.set_lcd_screen({
            "type": "live",
            "template": "custom",
            "accent": "#22d3ee",
            "refreshInterval": 5,
            "custom": res["widget"]["layout"],
            "widgetId": wid,
            "widgetName": "Night Watch 2",
        })
        lcd = state["lcd"]
        self.assertEqual(lcd["mode"], "live")
        self.assertEqual(lcd["activeTitle"], "Night Watch 2 · Live")
        self.assertEqual(lcd["live"]["template"], "custom")
        self.assertEqual(lcd["live"]["widgetId"], wid)
        self.assertEqual(lcd["live"]["widgetName"], "Night Watch 2")
        self.assertEqual(lcd["live"]["custom"]["background"], "ocean")
        self.assertEqual(lcd["live"]["refreshInterval"], 5)
        mock = self.ctrl._device
        self.assertEqual(mock.screen["kind"], "raw")
        self.assertEqual(mock.screen["size"], 320 * 320 * 4)
        uploads = mock.screen["uploads"]
        # Orientation re-upload still renders the custom layout.
        state = self.ctrl.set_lcd_orientation(90)
        self.assertEqual(state["lcd"]["live"]["template"], "custom")
        self.assertGreater(mock.screen["uploads"], uploads)
        # Missing / empty custom layout is rejected.
        with self.assertRaises(ApiError):
            self.ctrl.set_lcd_screen({"type": "live", "template": "custom", "accent": "#22d3ee", "refreshInterval": 3})
        with self.assertRaises(ApiError):
            self.ctrl.set_lcd_screen({"type": "live", "template": "custom", "accent": "#22d3ee", "refreshInterval": 3, "custom": {"elements": []}})
        # Unknown sensor ids and bad colors are sanitized rather than crashing.
        dirty = {
            "background": "not-a-theme",
            "elements": [
                {"id": "x", "type": "metric", "sensor": "nope", "x": 999, "y": -5, "size": 9999, "color": "red", "decimals": 99},
                {"id": "x", "type": "ring", "sensor": "cpu_load", "min": 50, "max": 10, "radius": -5, "thickness": 999},
                {"id": "bad", "type": "unknown"},
                "junk",
            ],
        }
        state = self.ctrl.set_lcd_screen({"type": "live", "template": "custom", "accent": "#8b5cf6", "refreshInterval": 3, "custom": dirty, "widgetName": "Sanitized"})
        custom = state["lcd"]["live"]["custom"]
        self.assertEqual(custom["background"], "obsidian")
        self.assertEqual(len(custom["elements"]), 2)
        self.assertEqual(custom["elements"][0]["sensor"], "liquid_temp")
        self.assertEqual(custom["elements"][0]["color"], "#f4f7fc")
        self.assertEqual(custom["elements"][0]["x"], 320)
        self.assertEqual(custom["elements"][1]["min"], 0)
        self.assertEqual(custom["elements"][1]["max"], 100)
        # Re-select the saved Night Watch layout, then delete the saved widget:
        res2 = self.ctrl.save_widget({"name": "Final Watch", "layout": layout})
        wid2 = res2["widget"]["id"]
        self.ctrl.set_lcd_screen({"type": "live", "template": "custom", "accent": "#22d3ee", "refreshInterval": 5, "custom": res2["widget"]["layout"], "widgetId": wid2, "widgetName": "Final Watch"})
        state = self.ctrl.delete_widget(wid2)
        self.assertNotIn(wid2, [w["id"] for w in state["widgets"]])
        self.assertEqual(state["lcd"]["mode"], "live")
        self.assertEqual(state["lcd"]["live"]["template"], "custom")
        self.assertIsNone(state["lcd"]["live"]["widgetId"])
        self.assertEqual(state["lcd"]["live"]["widgetName"], "Final Watch")
        self.assertEqual(state["lcd"]["live"]["custom"]["background"], "ocean")
        with self.assertRaises(ApiError):
            self.ctrl.delete_widget(wid2)
        # Persistence: a fresh controller re-applies the custom live widget.
        self.ctrl.shutdown()
        fresh = Controller(demo=True, config_dir=self.config_dir, data_dir=self.data_dir)
        try:
            state = fresh.state()
            self.assertEqual(state["lcd"]["mode"], "live")
            self.assertEqual(state["lcd"]["activeTitle"], "Final Watch · Live")
            self.assertEqual(state["lcd"]["live"]["template"], "custom")
            self.assertEqual(state["lcd"]["live"]["custom"]["background"], "ocean")
            self.assertEqual(len(state["lcd"]["live"]["custom"]["elements"]), 7)
            self.assertEqual(state["lcd"]["orientation"], 90)
            self.assertEqual(fresh._device.screen["kind"], "raw")
        finally:
            fresh.shutdown()

    def test_state_contains_template_and_asset_urls(self):
        state = self.ctrl.state()
        self.assertEqual(len(state["liveTemplates"]), 4)
        self.assertEqual(len(state["library"]), 6)
        for item in state["library"]:
            self.assertTrue(item["preview_url"].endswith(".png"))
        self.assertEqual(len(state["accents"]), 6)
        self.assertEqual(len(state["customSensors"]), 12)
        self.assertEqual(len(state["widgetBackgrounds"]), 6)
        self.assertEqual(state["widgets"], [])
        self.assertIn("presets", state)
        self.assertIn("setup", state)


class LegacyMigrationTests(unittest.TestCase):
    def test_legacy_settings_assets_and_marker(self):
        with tempfile.TemporaryDirectory(prefix="lum-migrate-") as tmp:
            base = Path(tmp)
            xdg_config = base / "config"
            xdg_data = base / "data"
            old_cfg_dir = xdg_config / "kraken-control"
            old_cfg_dir.mkdir(parents=True)
            legacy_cfg = default_config()
            legacy_cfg["general"]["unit"] = "f"
            legacy_cfg["general"]["autostart"] = True
            (old_cfg_dir / "config.json").write_text(json.dumps(legacy_cfg))
            old_data = xdg_data / "kraken-control"
            (old_data / "assets").mkdir(parents=True)
            (old_data / "assets" / "saved-abc.png").write_bytes(b"legacy-png")
            (old_data / "widget_backgrounds").mkdir()
            (old_data / "widget_backgrounds" / "wbg-x.gif").write_bytes(b"GIF89a-legacy")
            (old_data / "cache").mkdir()
            (old_data / "cache" / "thumb.png").write_bytes(b"legacy-cache")
            (old_data / "backend").mkdir()
            (old_data / "backend" / "server.py").write_text("# old app code should not be copied")
            # The new app directory already has its own icon assets: merging must keep them.
            new_data = xdg_data / "lumonitor"
            (new_data / "assets").mkdir(parents=True)
            (new_data / "assets" / "icon-32.png").write_bytes(b"new-icon")

            saved = {k: os.environ.get(k) for k in ("XDG_CONFIG_HOME", "XDG_DATA_HOME")}
            os.environ["XDG_CONFIG_HOME"] = str(xdg_config)
            os.environ["XDG_DATA_HOME"] = str(xdg_data)
            ctrl = Controller()
            try:
                self.assertIn("Migrated legacy", ctrl._migration_note or "")
                self.assertEqual(ctrl.config_dir, xdg_config / "lumonitor")
                self.assertEqual(ctrl.data_dir, xdg_data / "lumonitor")
                self.assertEqual(ctrl.config["general"]["unit"], "f")
                self.assertTrue((ctrl.config_dir / "config.json").exists())
                self.assertEqual((ctrl.data_dir / "assets" / "saved-abc.png").read_bytes(), b"legacy-png")
                self.assertEqual((ctrl.data_dir / "assets" / "icon-32.png").read_bytes(), b"new-icon")
                self.assertEqual((ctrl.data_dir / "widget_backgrounds" / "wbg-x.gif").read_bytes(), b"GIF89a-legacy")
                self.assertEqual((ctrl.data_dir / "cache" / "thumb.png").read_bytes(), b"legacy-cache")
                self.assertFalse((ctrl.data_dir / "backend").exists())
                self.assertTrue((ctrl.data_dir / MIGRATION_MARKER).exists())

                # Autostart writes the new entry and removes the legacy one.
                legacy_autostart = xdg_config / "autostart" / LEGACY_AUTOSTART_NAME
                legacy_autostart.parent.mkdir(parents=True)
                legacy_autostart.write_text("legacy")
                ctrl._write_autostart(True)
                self.assertFalse(legacy_autostart.exists())
                new_autostart = xdg_config / "autostart" / "lumonitor.desktop"
                self.assertTrue(new_autostart.exists())
                self.assertIn("Name=LUMonitor", new_autostart.read_text())
                ctrl._write_autostart(False)
                self.assertFalse(new_autostart.exists())

                # A later launch keeps the newer config and does not re-run migration.
                ctrl.shutdown()
                (ctrl.config_dir / "config.json").write_text(json.dumps({"general": {"unit": "c"}}))
                ctrl2 = Controller()
                try:
                    self.assertIsNone(ctrl2._migration_note)
                    self.assertEqual(ctrl2.config["general"]["unit"], "c")
                finally:
                    ctrl2.shutdown()
            finally:
                ctrl.shutdown()
                for key, value in saved.items():
                    if value is None:
                        os.environ.pop(key, None)
                    else:
                        os.environ[key] = value


if __name__ == "__main__":
    unittest.main()
