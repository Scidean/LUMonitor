"""Tests for multi-model NZXT Kraken profiles, stream encoders and widget backgrounds."""

import base64
import datetime
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "backend"))

from PIL import Image  # noqa: E402

from lumonitor import custom_widgets, hardware, q565, renderer  # noqa: E402
from lumonitor.constants import DEVICE_PROFILES, profile_for_pid  # noqa: E402
from lumonitor.controller import ApiError, Controller  # noqa: E402
from lumonitor.mock import MockKrakenZ  # noqa: E402

READINGS = dict(liquid_temp_c=27.6, pump_rpm=1015, pump_duty=32, fan_rpm=512, fan_duty=20, cpu_temp_c=45.0, gpu_temp_c=48.0, cpu_load=23.0, gpu_load=31.0)


class DeviceProfileTests(unittest.TestCase):
    def test_supported_nzxt_models(self):
        expected = {0x3008: ("z3", (320, 320), "circle"), 0x300C: ("elite_2023", (640, 640), "circle"), 0x300E: ("kraken_2023", (240, 240), "square"), 0x3012: ("elite_2024", (640, 640), "circle"), 0x3014: ("plus_2024", (240, 240), "square")}
        self.assertEqual(set(DEVICE_PROFILES), set(expected))
        for pid, (key, res, shape) in expected.items():
            profile = profile_for_pid(pid)
            self.assertEqual(profile["key"], key)
            self.assertEqual(profile["resolution"], res)
            self.assertEqual(profile["shape"], shape)
            self.assertIn("screen_label", profile)
            self.assertEqual(profile["supports_gif"], pid == 0x3008)
            self.assertIn(profile["lcd_mode"], ("buckets", "stream_rgb565", "stream_rgb888", "stream_q565"))
        self.assertEqual(profile_for_pid(0x9999)["pid"], 0x3008)

    def test_q565_roundtrip(self):
        pixels = [0, 0xFFFF, 0xF800, 0x07E0, 0x001F, 0x1234, 0x5678, 0x7BEF] * 40
        data = q565.encode_pixels(len(pixels), 1, pixels)
        self.assertTrue(data.startswith(b"q565"))
        self.assertEqual(data[-1], 0xFF)
        decoded = q565.decode_pixels(data)
        self.assertEqual(decoded, (len(pixels), 1, pixels))
        # A 640x640 RGBA frame encodes well under raw size.
        w = h = 640
        rgba = bytes([10, 15, 25, 255]) * (w * h // 2) + bytes([40, 80, 120, 255]) * (w * h - w * h // 2)
        enc = q565.encode_rgba(rgba, w, h)
        self.assertLess(len(enc), w * h * 2)
        self.assertEqual(enc[:8], b"q565" + (640).to_bytes(2, "little") * 2)
        self.assertIsNone(q565.decode_pixels(b"q565\x01\x00\x01\x00\xff"))

    def test_stream_pixel_converters(self):
        rgba = bytes([255, 0, 0, 0, 0, 255, 0, 0, 0, 0, 255, 0, 255, 255, 255, 0])
        # Big-endian RGB565: red, green, blue, white.
        self.assertEqual(hardware._rgba_to_rgb565be(rgba), bytes([0xF8, 0x00, 0x07, 0xE0, 0x00, 0x1F, 0xFF, 0xFF]))
        # Rgb888Le is B, G, R per pixel.
        self.assertEqual(hardware._rgba_to_bgr(rgba), bytes([0, 0, 255, 0, 255, 0, 255, 0, 0, 255, 255, 255]))

    def test_mock_profiles_use_their_panel_size(self):
        for pid, profile in DEVICE_PROFILES.items():
            mock = MockKrakenZ(pid)
            w, h = profile["resolution"]
            info = mock.get_lcd_info()
            self.assertEqual((info["width"], info["height"]), (w, h))
            frame = bytes(w * h * 4)
            res = mock.upload_screen(frame, "raw")
            self.assertEqual(res["size_kib"], (20 + len(frame) + 1023) // 1024)
            with self.assertRaises(ValueError):
                mock.upload_screen(frame[:-4], "raw")
            if profile["supports_gif"]:
                self.assertEqual(mock.upload_screen(b"GIF89a", "gif")["kind"], "gif")
            else:
                with self.assertRaises(ValueError):
                    mock.upload_screen(b"GIF89a", "gif")

    def test_streaming_transports_build_expected_frames(self):
        from lumonitor.hardware import DevicePathInfo, KrakenZDevice, UnsupportedFeatureError

        class DummyBulk:
            def __init__(self):
                self.writes = []

            def write(self, data, timeout_ms=5000):
                self.writes.append(bytes(data))
                return len(data)

        def make(pid):
            dev = KrakenZDevice(DevicePathInfo(product_id=pid))
            dev._lcd_width, dev._lcd_height = dev.profile["resolution"]
            dev._lcd_calls = []
            dev._bulk_dummy = DummyBulk()

            def cmd(payload, timeout=1.0):
                dev._lcd_calls.append(bytes(payload))
                return bytes([(payload[0] + 1) & 0xFF, payload[1]]) + bytes(13) + b"\x01" + bytes(48)

            dev._lcd_command = cmd
            dev._ensure_bulk = lambda: dev._bulk_dummy
            return dev

        # Kraken 2023 / Plus: RGB565BE stream, first frame doubled.
        d = make(0x300E)
        raw = bytes([255, 0, 0, 0]) * (240 * 240)
        res = d.upload_screen(raw, "raw")
        self.assertEqual(res["format"], 0x06)
        self.assertEqual(res["size_kib"], (20 + 240 * 240 * 2 + 1023) // 1024)
        starts = [c for c in d._lcd_calls if c[:2] == b"\x36\x01"]
        self.assertEqual(len(starts), 2)
        self.assertEqual(starts[0], bytes([0x36, 0x01, 0x00, 0x01, 0x06]))
        self.assertEqual(len(d._bulk_dummy.writes), 4)
        header = d._bulk_dummy.writes[0]
        self.assertEqual(len(header), 20)
        self.assertEqual(header[:12], hardware._MAGIC)
        self.assertEqual(header[12:16], bytes([0x06, 0, 0, 0]))
        self.assertEqual(int.from_bytes(header[16:20], "little"), 240 * 240 * 2)
        self.assertEqual(d._bulk_dummy.writes[1][:4], bytes([0xF8, 0x00, 0xF8, 0x00]))
        # Second frame is sent once.
        before = len(d._lcd_calls)
        d.upload_screen(raw, "raw")
        self.assertEqual(len([c for c in d._lcd_calls[before:] if c[:2] == b"\x36\x01"]), 1)
        with self.assertRaises(UnsupportedFeatureError):
            d.upload_screen(b"GIF89a", "gif")

        # Elite 2023: BGR888 stream format 0x09.
        d = make(0x300C)
        raw = bytes([10, 20, 30, 0]) * (640 * 640)
        res = d.upload_screen(raw, "raw")
        self.assertEqual(res["format"], 0x09)
        self.assertEqual(len(d._bulk_dummy.writes[1]), 640 * 640 * 3)
        self.assertEqual(d._bulk_dummy.writes[1][:3], bytes([30, 20, 10]))

        # Elite 2024: Q565 stream format 0x08.
        d = make(0x3012)
        res = d.upload_screen(raw, "raw")
        self.assertEqual(res["format"], 0x08)
        self.assertTrue(d._bulk_dummy.writes[1].startswith(b"q565"))
        self.assertIn(bytes([0x36, 0x01, 0x00, 0x01, 0x08]), d._lcd_calls)
        # One cancel before the first frame for the Q565 streaming path.
        self.assertEqual(d._lcd_calls[0], bytes([0x36, 0x03]))
        # Second frame does not re-cancel.
        d.upload_screen(raw, "raw")
        self.assertEqual(len([c for c in d._lcd_calls if c == bytes([0x36, 0x03])]), 1)



class DemoProfileControllerTests(unittest.TestCase):
    def _make(self, pid, base):
        return Controller(demo=True, demo_profile=pid, config_dir=base / "config", data_dir=base / "data")

    def test_each_profile_reports_shape_and_streams_live_at_resolution(self):
        for pid, raw_profile in DEVICE_PROFILES.items():
            profile = profile_for_pid(pid)
            with tempfile.TemporaryDirectory(prefix="lum-prof-") as tmp:
                ctrl = self._make(pid, Path(tmp))
                try:
                    state = ctrl.state()
                    dev = state["device"]
                    self.assertEqual(dev["shape"], profile["shape"])
                    self.assertEqual(dev["resolution"], list(profile["resolution"]))
                    self.assertEqual(dev["screenLabel"], profile["screen_label"])
                    self.assertEqual(dev["capabilities"]["gif"], profile["supports_gif"])
                    self.assertEqual(state["limits"]["resolution"], list(profile["resolution"]))
                    layout = custom_widgets.starter_layout("#22d3ee")
                    state = ctrl.set_lcd_screen(
                        {
                            "type": "live",
                            "template": "custom",
                            "accent": "#22d3ee",
                            "refreshInterval": 5,
                            "custom": layout,
                            "widgetName": "Profile Test",
                        }
                    )
                    w, h = profile["resolution"]
                    self.assertEqual(ctrl._device.screen["size"], w * h * 4)
                    self.assertEqual(ctrl._device.screen["kind"], "raw")
                    self.assertEqual(state["lcd"]["live"]["template"], "custom")
                    # Orientation re-upload still uses the same panel resolution.
                    ctrl.set_lcd_orientation(90)
                    self.assertEqual(ctrl._device.screen["size"], w * h * 4)
                finally:
                    ctrl.shutdown()

    def test_gif_upload_rejected_on_streaming_models(self):
        pid = 0x300E
        with tempfile.TemporaryDirectory(prefix="lum-gif-") as tmp:
            ctrl = self._make(pid, Path(tmp))
            try:
                with self.assertRaises(ApiError) as ctx:
                    ctrl.set_lcd_screen({"type": "gif", "gifBase64": "R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw==", "name": "nope"})
                self.assertEqual(ctx.exception.code, "gif_unsupported")
                # Still images work at the 240x240 panel resolution.
                img = Image.new("RGB", (500, 300), (20, 40, 80))
                buf = io.BytesIO()
                img.save(buf, format="PNG")
                state = ctrl.set_lcd_screen({"type": "image", "pngBase64": base64.b64encode(buf.getvalue()).decode(), "name": "Still"})
                self.assertEqual(state["lcd"]["mode"], "image")
                self.assertEqual(ctrl._device.screen["size"], 240 * 240 * 4)
                self.assertEqual(ctrl._device.screen["kind"], "raw")
                # Saved image re-applies at the same resolution.
                asset_id = state["lcd"]["assetId"]
                ctrl.set_lcd_screen({"type": "liquid"})
                state = ctrl.set_lcd_screen({"type": "asset", "assetId": asset_id})
                self.assertEqual(state["lcd"]["mode"], "image")
                self.assertEqual(ctrl._device.screen["size"], 240 * 240 * 4)
            finally:
                ctrl.shutdown()

    def test_widget_background_upload_template_and_persistence(self):
        with tempfile.TemporaryDirectory(prefix="lum-wbg-") as tmp:
            base = Path(tmp)
            ctrl = self._make(0x3008, base)
            try:
                # Template bases
                state = ctrl.state()
                self.assertEqual(len(state["liveTemplates"]), 4)
                for tpl in state["liveTemplates"]:
                    res = ctrl.widget_template_layout({"template": tpl["id"], "accent": "#22d3ee", "unit": "c"})
                    self.assertTrue(res["layout"]["elements"])
                layout = ctrl.widget_template_layout({"template": "aurora", "accent": "#f59e0b", "unit": "f"})["layout"]
                self.assertEqual(layout["background"], "custom")
                # Upload a GIF background
                frames = []
                for color in ((240, 40, 40), (40, 200, 90)):
                    frames.append(Image.new("RGB", (48, 48), color))
                buf = io.BytesIO()
                frames[0].save(buf, format="GIF", save_all=True, append_images=frames[1:], duration=500, loop=0)
                gif_bytes = buf.getvalue()
                up = ctrl.save_widget_background({"data": base64.b64encode(gif_bytes).decode(), "name": "loop.gif"})
                bg = up["backgroundImage"]
                self.assertEqual(bg["kind"], "gif")
                self.assertEqual(bg["frames"], 2)
                self.assertTrue((ctrl.widget_bg_dir / bg["filename"]).is_file())
                # Invalid uploads are rejected
                with self.assertRaises(ApiError):
                    ctrl.save_widget_background({"data": base64.b64encode(b"not an image").decode(), "name": "bad.png"})
                # Add background + custom colours + fonts to the template layout
                layout["backgroundImage"] = {**bg, "dim": 0.2}
                metric = next(e for e in layout["elements"] if e["type"] == "metric")
                metric["font"] = "ubuntu"
                metric["labelFont"] = "dejavu-sans-mono"
                layout["backgroundStyle"] = "glow"
                layout["backgroundColor"] = "#221144"
                layout["backgroundBright"] = "#ffaa33"
                saved = ctrl.save_widget({"name": "GIF Watch", "layout": layout})
                widget = saved["widget"]
                self.assertEqual(widget["layout"]["backgroundImage"]["filename"], bg["filename"])
                self.assertEqual(widget["layout"]["backgroundImage"]["dim"], 0.2)
                self.assertEqual(widget["layout"]["backgroundStyle"], "glow")
                self.assertEqual(widget["layout"]["backgroundColor"], "#221144")
                self.assertEqual(widget["layout"]["backgroundBright"], "#ffaa33")
                saved_metric = next(e for e in widget["layout"]["elements"] if e["type"] == "metric")
                self.assertEqual(saved_metric["font"], "ubuntu")
                self.assertEqual(saved_metric["labelFont"], "dejavu-sans-mono")
                # Apply the custom widget live
                state = ctrl.set_lcd_screen(
                    {
                        "type": "live",
                        "template": "custom",
                        "accent": "#22d3ee",
                        "refreshInterval": 5,
                        "custom": widget["layout"],
                        "widgetId": widget["id"],
                        "widgetName": widget["name"],
                    }
                )
                self.assertEqual(state["lcd"]["live"]["custom"]["backgroundImage"]["filename"], bg["filename"])
                self.assertEqual(ctrl._device.screen["size"], 320 * 320 * 4)
                # Fresh controller keeps the settings, fonts and background reference
                ctrl.shutdown()
                fresh = Controller(demo=True, config_dir=base / "config", data_dir=base / "data")
                try:
                    state = fresh.state()
                    live_layout = state["lcd"]["live"]["custom"]
                    self.assertEqual(live_layout["backgroundImage"]["filename"], bg["filename"])
                    self.assertEqual(live_layout["backgroundColor"], "#221144")
                    fresh_metric = next(e for e in live_layout["elements"] if e["type"] == "metric")
                    self.assertEqual(fresh_metric["font"], "ubuntu")
                    img = custom_widgets.render_custom(
                        live_layout,
                        READINGS,
                        resolution=(320, 320),
                        background_dir=fresh.widget_bg_dir,
                        now=datetime.datetime(2026, 1, 1, 12, 0, 0),
                    )
                    self.assertEqual(img.size, (320, 320))
                finally:
                    fresh.shutdown()
            finally:
                try:
                    ctrl.shutdown()
                except Exception:
                    pass

    def test_replacing_widget_background_cleans_unreferenced_file(self):
        with tempfile.TemporaryDirectory(prefix="lum-clean-") as tmp:
            ctrl = self._make(0x3008, Path(tmp))
            try:
                img = Image.new("RGB", (16, 16), (90, 50, 200))
                buf = io.BytesIO()
                img.save(buf, format="PNG")
                data = base64.b64encode(buf.getvalue()).decode()
                first = ctrl.save_widget_background({"data": data, "name": "one.png"})["backgroundImage"]
                layout = custom_widgets.starter_layout("#22d3ee")
                layout["backgroundImage"] = {**first, "dim": 0.3}
                saved = ctrl.save_widget({"name": "BG widget", "layout": layout})
                file1 = ctrl.widget_bg_dir / first["filename"]
                self.assertTrue(file1.is_file())
                # Replacing the background while the widget is not on the LCD removes the old file.
                second = ctrl.save_widget_background({"data": data, "name": "two.png"})["backgroundImage"]
                layout["backgroundImage"] = {**second, "dim": 0.3}
                ctrl.save_widget({"id": saved["widget"]["id"], "name": "BG widget", "layout": layout})
                self.assertFalse(file1.is_file())
                self.assertTrue((ctrl.widget_bg_dir / second["filename"]).is_file())
                # Deleting the widget removes its unused background too.
                ctrl.delete_widget(saved["widget"]["id"])
                self.assertFalse((ctrl.widget_bg_dir / second["filename"]).is_file())
            finally:
                ctrl.shutdown()


if __name__ == "__main__":
    unittest.main()
