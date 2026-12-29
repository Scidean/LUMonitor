"""Unit tests for custom widget layout validation and Pillow rendering."""

import datetime
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "backend"))

from PIL import Image  # noqa: E402

from lumonitor import custom_widgets, fonts, renderer  # noqa: E402
from lumonitor.constants import MAX_WIDGET_ELEMENTS  # noqa: E402

READINGS = dict(
    liquid_temp_c=27.6,
    pump_rpm=1015,
    pump_duty=32,
    fan_rpm=512,
    fan_duty=20,
    cpu_temp_c=45.0,
    cpu_load=23.0,
    gpu_temp_c=48.0,
    gpu_load=31.0,
    mem_used_pct=44.0,
    nvme_temp_c=38.0,
)


class CustomWidgetTests(unittest.TestCase):
    def test_starter_layout_is_valid_and_renders(self):
        layout = custom_widgets.starter_layout("#22d3ee")
        normalized = custom_widgets.normalize_layout(layout)
        self.assertEqual(normalized["background"], "obsidian")
        self.assertEqual(len(normalized["elements"]), 6)
        img = custom_widgets.render_custom(normalized, READINGS, unit="c", accent="#22d3ee")
        self.assertIsInstance(img, Image.Image)
        self.assertEqual(img.size, (320, 320))
        self.assertEqual(img.mode, "RGB")
        # Different unit and missing readings must not crash.
        img_f = custom_widgets.render_custom(normalized, READINGS, unit="f", accent="#8b5cf6")
        self.assertEqual(img_f.size, (320, 320))
        img_empty = custom_widgets.render_custom(normalized, None, unit="c")
        self.assertEqual(img_empty.size, (320, 320))

    def test_normalize_handles_hostile_or_broken_input(self):
        dirty = {
            "background": "bogus",
            "elements": [
                {"id": "a", "type": "metric", "sensor": "evil", "x": 9999, "y": -40, "size": 100000, "color": "red", "decimals": 50, "weight": "italic", "prefix": "\x00P", "suffix": "!" * 50},
                {"id": "a", "type": "ring", "sensor": "cpu_temp", "min": 90, "max": 10, "radius": 400, "thickness": -5, "colorMode": "weird", "color": "#abc"},
                {"id": "b", "type": "bar", "sensor": "pump_rpm", "width": 2, "height": 900, "showLabel": "yes", "showValue": 1},
                {"id": "c", "type": "text", "text": "x" * 500, "size": 3, "tracking": 99, "weight": "bold"},
                {"id": "d", "type": "panel", "width": 500, "height": 1, "radius": -10, "fillOpacity": 9, "borderOpacity": -2, "borderWidth": 99},
                {"id": "e", "type": "not-real"},
                None,
                42,
            ],
        }
        normalized = custom_widgets.normalize_layout(dirty)
        self.assertEqual(normalized["background"], "obsidian")
        els = normalized["elements"]
        self.assertEqual([e["type"] for e in els], ["metric", "ring", "bar", "text", "panel"])
        # Duplicate ids are made unique.
        ids = [e["id"] for e in els]
        self.assertEqual(len(ids), len(set(ids)))
        metric = els[0]
        self.assertEqual(metric["sensor"], "liquid_temp")
        self.assertEqual(metric["x"], 320)
        self.assertEqual(metric["y"], 0)
        self.assertLessEqual(metric["size"], 150)
        self.assertEqual(metric["color"], "#f4f7fc")
        self.assertEqual(metric["decimals"], 2)
        self.assertEqual(metric["weight"], "bold")
        self.assertEqual(metric["prefix"], "P")  # control character stripped
        ring = els[1]
        self.assertEqual(ring["min"], 20)
        self.assertEqual(ring["max"], 100)  # cpu_temp defaults when min >= max
        self.assertLessEqual(ring["radius"], 156)
        self.assertGreaterEqual(ring["thickness"], 2)
        self.assertEqual(ring["color"], "#aabbcc")  # short hex expanded
        bar = els[2]
        self.assertEqual(bar["width"], 20)
        self.assertEqual(bar["height"], 28)
        self.assertTrue(bar["showLabel"])  # "yes" -> True
        text = els[3]
        self.assertEqual(len(text["text"]), 64)
        self.assertGreaterEqual(text["size"], 8)
        self.assertLessEqual(text["tracking"], 8)
        panel = els[4]
        self.assertEqual(panel["width"], 320)
        self.assertEqual(panel["height"], 12)
        self.assertEqual(panel["radius"], 0)
        self.assertEqual(panel["fillOpacity"], 1)
        self.assertEqual(panel["borderOpacity"], 0)
        self.assertEqual(panel["borderWidth"], 6)

    def test_element_cap(self):
        raw = {"elements": [{"type": "text", "text": f"t{i}"} for i in range(MAX_WIDGET_ELEMENTS + 20)]}
        normalized = custom_widgets.normalize_layout(raw)
        self.assertEqual(len(normalized["elements"]), MAX_WIDGET_ELEMENTS)

    def test_all_element_types_render_with_units_and_missing_sensor(self):
        layout = {
            "background": "ocean",
            "elements": [
                {"id": "panel", "type": "panel", "x": 160, "y": 250, "width": 200, "height": 50, "radius": 14, "fill": "#0b1322", "fillOpacity": 0.8, "border": "#67e8f9", "borderOpacity": 0.4, "borderWidth": 1},
                {"id": "ring", "type": "ring", "sensor": "liquid_temp", "x": 160, "y": 120, "radius": 80, "thickness": 8, "min": 15, "max": 60, "colorMode": "custom", "color": "#f472b6", "showTrack": False},
                {"id": "bar", "type": "bar", "sensor": "pump_duty", "x": 160, "y": 205, "width": 160, "height": 8, "min": 20, "max": 100, "colorMode": "accent", "label": "PUMP DUTY", "showLabel": True, "showValue": True},
                {"id": "text", "type": "text", "text": "HELLO", "x": 160, "y": 44, "size": 14, "color": "#ffffff", "tracking": 2.0, "weight": "bold"},
                {"id": "t", "type": "metric", "sensor": "liquid_temp", "label": "LIQUID", "showLabel": True, "labelSize": 10, "x": 160, "y": 120, "size": 44, "decimals": 1, "showUnit": True, "prefix": "", "suffix": ""},
                {"id": "rpm", "type": "metric", "sensor": "pump_rpm", "label": "PUMP", "showLabel": True, "x": 100, "y": 250, "size": 20, "showUnit": True, "decimals": 0},
                {"id": "pct", "type": "metric", "sensor": "gpu_load", "label": "", "showLabel": False, "x": 220, "y": 250, "size": 20, "showUnit": True, "decimals": 1},
                {"id": "clock", "type": "metric", "sensor": "time", "label": "", "showLabel": False, "x": 160, "y": 276, "size": 14, "showUnit": True},
            ],
        }
        for unit in ("c", "f"):
            img = custom_widgets.render_custom(layout, READINGS, unit=unit, accent="#22d3ee")
            self.assertEqual(img.size, (320, 320))
            # A missing sensor should still render cleanly.
            partial = dict(READINGS)
            partial["gpu_load"] = None
            img2 = custom_widgets.render_custom(layout, partial, unit=unit)
            self.assertEqual(img2.size, (320, 320))

    def test_public_render_live_dispatches_custom(self):
        layout = custom_widgets.starter_layout("#34d399")
        img = renderer.render_live("custom", READINGS, unit="c", accent="#34d399", custom=layout)
        self.assertEqual(img.size, (320, 320))
        # An unknown template falls back to Thermal rather than crashing.
        fallback = renderer.render_live("does-not-exist", READINGS, unit="c", accent="#22d3ee")
        self.assertEqual(fallback.size, (320, 320))

    def test_format_sensor_values(self):
        self.assertEqual(custom_widgets.format_sensor_value("liquid_temp", 27.64, "c", 1, True), "27.6°C")
        self.assertEqual(custom_widgets.format_sensor_value("liquid_temp", 27.64, "f", 1, False), "81.8")
        self.assertEqual(custom_widgets.format_sensor_value("pump_rpm", 1015.2, "c", 0, True), "1,015 rpm")
        self.assertEqual(custom_widgets.format_sensor_value("cpu_load", 23.4, "c", 0, True), "23%")
        self.assertEqual(custom_widgets.format_sensor_value("cpu_temp", None, "c", 0, True), "--")
        self.assertRegex(custom_widgets.format_sensor_value("time", None, "c", 0, True), r"^\d\d:\d\d$")

    def test_custom_background_fields_and_image_normalization(self):
        layout = custom_widgets.normalize_layout(
            {
                "background": "custom",
                "backgroundStyle": "glow",
                "backgroundColor": "#102030",
                "backgroundBright": "#f0a",
                "backgroundImage": {"filename": "wbg-abc123.gif", "name": "Loopy", "dim": 0.35},
                "elements": [{"type": "text", "text": "Hi"}],
            }
        )
        self.assertEqual(layout["background"], "custom")
        self.assertEqual(layout["backgroundStyle"], "glow")
        self.assertEqual(layout["backgroundColor"], "#102030")
        self.assertEqual(layout["backgroundBright"], "#ff00aa")
        self.assertEqual(layout["backgroundImage"]["kind"], "gif")
        self.assertEqual(layout["backgroundImage"]["filename"], "wbg-abc123.gif")
        self.assertEqual(layout["backgroundImage"]["dim"], 0.35)
        # Invalid style / image paths are sanitized.
        bad = custom_widgets.normalize_layout(
            {
                "background": "custom",
                "backgroundStyle": "neon",
                "backgroundColor": "nope",
                "backgroundBright": 123,
                "backgroundImage": {"filename": "../../etc/passwd", "kind": "gif"},
                "elements": [],
            }
        )
        self.assertEqual(bad["backgroundStyle"], "gradient")
        self.assertEqual(bad["backgroundColor"], "#0b111f")
        self.assertEqual(bad["backgroundBright"], "#1f3b66")
        self.assertIsNone(bad["backgroundImage"])
        # Image kind follows the extension.
        png = custom_widgets.normalize_layout({"backgroundImage": {"filename": "wbg-ok.png"}})
        self.assertEqual(png["backgroundImage"]["kind"], "image")

    def test_custom_background_rendering_and_resolutions(self):
        solid = {
            "background": "custom",
            "backgroundStyle": "solid",
            "backgroundColor": "#0a141e",
            "backgroundBright": "#ffffff",
            "elements": [],
        }
        img = custom_widgets.render_custom(solid, READINGS)
        self.assertEqual(img.getpixel((0, 0)), (10, 20, 30))
        self.assertEqual(img.getpixel((319, 319)), (10, 20, 30))
        grad = dict(solid, backgroundStyle="gradient", backgroundColor="#000000", backgroundBright="#ffffff")
        img = custom_widgets.render_custom(grad, READINGS)
        top = sum(img.getpixel((160, 2)))
        bottom = sum(img.getpixel((160, 317)))
        self.assertLess(top, 40)
        self.assertGreater(bottom, 700)
        glow = dict(solid, backgroundStyle="glow", backgroundColor="#000000", backgroundBright="#ffffff")
        img = custom_widgets.render_custom(glow, READINGS)
        # Bright glow around (78%, 22%) is much brighter than the opposite corner.
        bright = sum(img.getpixel((250, 70)))
        dark = sum(img.getpixel((20, 300)))
        self.assertGreater(bright, dark + 120)
        # Non-320 panels render natively at their own resolution.
        for res in ((240, 240), (640, 640)):
            out = custom_widgets.render_custom(grad, READINGS, resolution=res)
            self.assertEqual(out.size, res)
            self.assertEqual(out.mode, "RGB")
            self.assertLess(sum(out.getpixel((res[0] // 2, 2))), 60)
            self.assertGreater(sum(out.getpixel((res[0] // 2, res[1] - 3))), 650)

    def test_background_image_and_gif_rendering(self):
        with tempfile.TemporaryDirectory(prefix="lum-bg-") as tmp:
            path = Path(tmp) / "wbg-test.gif"
            f1 = Image.new("RGB", (32, 32), (255, 0, 0))
            f2 = Image.new("RGB", (32, 32), (0, 255, 0))
            f1.save(path, format="GIF", save_all=True, append_images=[f2], duration=400, loop=0)
            layout = {
                "background": "custom",
                "backgroundColor": "#000000",
                "backgroundImage": {"filename": "wbg-test.gif", "kind": "gif", "dim": 0.0},
                "elements": [],
            }
            t0 = datetime.datetime(2026, 1, 1, 12, 0, 0)
            img_a = custom_widgets.render_custom(layout, READINGS, now=t0, resolution=(64, 64), background_dir=tmp)
            img_b = custom_widgets.render_custom(layout, READINGS, now=t0 + datetime.timedelta(milliseconds=420), resolution=(64, 64), background_dir=tmp)
            a = img_a.getpixel((32, 32))
            b = img_b.getpixel((32, 32))
            self.assertGreater(a[0], 200)
            self.assertLess(a[1], 40)
            self.assertGreater(b[1], 200)
            self.assertLess(b[0], 40)
            # Dimming darkens the background.
            dimmed = {**layout, "backgroundImage": {**layout["backgroundImage"], "dim": 0.75}}
            img_d = custom_widgets.render_custom(dimmed, READINGS, now=t0, resolution=(64, 64), background_dir=tmp)
            d = img_d.getpixel((32, 32))
            self.assertLess(d[0], a[0] - 100)
            # Missing image falls back to the colour background.
            missing = {**layout, "backgroundStyle": "solid", "backgroundColor": "#123456", "backgroundImage": {"filename": "wbg-nope.png", "dim": 0.0}}
            img_m = custom_widgets.render_custom(missing, READINGS, resolution=(64, 64), background_dir=tmp)
            self.assertEqual(img_m.getpixel((32, 32)), (18, 52, 86))

    def test_fonts_normalization_and_rendering(self):
        self.assertEqual(fonts.normalize_font_id("dejavu-sans-mono"), "dejavu-sans-mono")
        self.assertEqual(fonts.normalize_font_id("not-a-font"), "noto-sans")
        self.assertEqual(fonts.normalize_font_id(None), "noto-sans")
        available = fonts.available_fonts()
        ids = [item["id"] for item in available]
        self.assertIn("noto-sans", ids)
        for item in available:
            self.assertTrue(os.path.exists(fonts.resolve_font_path(item["id"], "bold")))
        layout = custom_widgets.normalize_layout(
            {
                "elements": [
                    {"type": "text", "text": "Hi", "font": "ubuntu"},
                    {"type": "metric", "label": "CPU", "font": "dejavu-sans-mono", "labelFont": "liberation-serif"},
                    {"type": "bar", "label": "FAN", "font": "hack", "labelFont": "unknown"},
                ]
            }
        )
        els = layout["elements"]
        self.assertEqual(els[0]["font"], "ubuntu")
        self.assertEqual(els[1]["font"], "dejavu-sans-mono")
        self.assertEqual(els[1]["labelFont"], "liberation-serif")
        self.assertEqual(els[2]["font"], "hack")
        self.assertEqual(els[2]["labelFont"], "noto-sans")
        # Every available font renders without error.
        for item in available:
            one = {"elements": [{"type": "metric", "sensor": "liquid_temp", "label": "TEMP", "showLabel": True, "font": item["id"], "labelFont": item["id"], "x": 160, "y": 160, "size": 60}]}
            img = custom_widgets.render_custom(one, READINGS, accent="#22d3ee")
            self.assertEqual(img.size, (320, 320))

    def test_builtin_template_bases(self):
        for tid in ("thermal", "aurora", "stack", "pulse"):
            layout = custom_widgets.template_layout(tid, accent="#34d399", unit="f", device_label="MY KRAKEN 2023")
            self.assertTrue(layout["elements"], tid)
            ids = [e["id"] for e in layout["elements"]]
            self.assertEqual(len(ids), len(set(ids)))
            for el in layout["elements"]:
                self.assertGreaterEqual(el["x"], 0)
                self.assertLessEqual(el["x"], 320)
                self.assertGreaterEqual(el["y"], 0)
                self.assertLessEqual(el["y"], 320)
            for res in ((320, 320), (240, 240), (640, 640)):
                img = renderer.render_live("custom", READINGS, unit="f", accent="#34d399", custom=layout, resolution=res)
                self.assertEqual(img.size, res)
        aurora = custom_widgets.template_layout("aurora")
        self.assertEqual(aurora["background"], "custom")


if __name__ == "__main__":
    unittest.main()
