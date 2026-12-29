"""ASUS Ryujin III support tests: profiles, protocol frames, host curves, rect UI data."""

import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "backend"))

from lumonitor import custom_widgets, curves, device_profiles, discovery, renderer  # noqa: E402
from lumonitor.asus_ryujin import AsusRyujinDevice  # noqa: E402
from lumonitor.controller import ApiError, Controller  # noqa: E402
from lumonitor.hardware import DevicePathInfo, UnsupportedFeatureError  # noqa: E402

READINGS = dict(liquid_temp_c=27.6, pump_rpm=1015, pump_duty=32, fan_rpm=512, fan_duty=20, cpu_temp_c=45.0, gpu_temp_c=48.0)


class FakeAsusHid:
    def __init__(self):
        self.fd = 1
        self.written = []
        self.replies = []

    def drain(self):
        return 0

    def write(self, data):
        data = bytes(data)
        self.written.append(data)
        if len(data) < 2:
            return
        if data[1] == 0x82:
            msg = bytearray(65)
            msg[0] = 0xEC
            msg[1] = 0x02
            msg[3:18] = b"AURJ3-TEST-0104  "
            self.replies.append(bytes(msg))
        elif data[1] == 0x99:
            self.replies.append(self._reply(0x19, {5: 27, 6: 4, 7: 0x60, 8: 0x09, 10: 0x84, 11: 0x03}))
        elif data[1] == 0x9A:
            self.replies.append(self._reply(0x1A, {4: 35, 5: 42}))

    @staticmethod
    def _reply(header, fields):
        msg = bytearray(65)
        msg[0] = 0xEC
        msg[1] = header
        for idx, value in fields.items():
            msg[idx] = value
        return bytes(msg)

    def read(self, timeout=1.0):
        if self.replies:
            return self.replies.pop(0)
        return None


class FakeAsusBulk:
    def __init__(self):
        self.writes = []

    def write(self, data, timeout_ms=5000):
        self.writes.append(bytes(data))
        return len(data)


class AsusProtocolTests(unittest.TestCase):
    def make_device(self, pid=0x1AA2):
        pid = pid
        info = DevicePathInfo(
            vendor_id=0x0B05,
            product_id=pid,
            hidraw_node="/dev/hidraw-test",
            usb_node="/dev/bus/usb-test",
            access="ready",
        )
        dev = AsusRyujinDevice(info)
        hid = FakeAsusHid()
        bulk = FakeAsusBulk()
        dev._hid = hid
        dev._bulk = bulk
        dev._ensure_bulk = lambda: bulk
        return dev, hid, bulk

    def test_profiles(self):
        for pid, model, res in ((0x1AA2, "Ryujin III 360", (320, 240)), (0x1ADA, "Ryujin III White", (320, 240)), (0x1ADE, "Ryujin III EVA", (320, 240)), (0x1BCB, "Ryujin III Extreme", (640, 480))):
            profile = device_profiles.profile_for_usb(0x0B05, pid)
            self.assertIsNotNone(profile)
            self.assertEqual(profile["driver"], "asus_ryujin")
            self.assertEqual(profile["model"], model)
            self.assertEqual(profile["resolution"], res)
            self.assertEqual(profile["shape"], "rect")
            self.assertFalse(profile["supports_gif"])
            self.assertFalse(profile["stored_curves"])
            self.assertTrue(profile["host_curves"])
            self.assertIn((0x0B05, pid), discovery.supported_usb_ids() if hasattr(discovery, "supported_usb_ids") else device_profiles.supported_usb_ids())

    def test_status_duty_and_fixed_speed_protocol(self):
        dev, hid, _bulk = self.make_device()
        status = dev.get_status_direct()
        self.assertEqual(status, {"liquid_temp_c": 27.4, "pump_rpm": 2400, "pump_duty": 35, "fan_rpm": 900, "fan_duty": 42})
        hid.written.clear()
        dev.set_fixed_speed("pump", 65)
        self.assertEqual(hid.written[-1][:5], bytes([0xEC, 0x1A, 0x01, 65, 42]))
        dev.set_fixed_speed("pump", 65)  # unchanged -> no new report
        self.assertEqual(len([w for w in hid.written if w[1] == 0x1A]), 1)
        dev.set_fixed_speed("fan", 50)
        self.assertEqual(hid.written[-1][:5], bytes([0xEC, 0x1A, 0x01, 35, 50]))
        # Host curve compatibility uses last known liquid temperature
        dev.set_speed_curve("pump", [20] * 19 + [45] + [80] * 20)
        self.assertEqual(dev._last_fixed["pump"], 20)  # liquid 27.4 -> index 7 -> 20 in this synthetic curve

    def test_lcd_settings_and_framebuffer_upload(self):
        dev, hid, bulk = self.make_device()
        info = dev.set_lcd_settings(brightness=80, orientation=90)
        self.assertEqual(info["brightness"], 80)
        self.assertEqual(info["orientation"], 90)
        self.assertEqual((info["width"], info["height"]), (320, 240))
        self.assertEqual(hid.written[-1][:8], bytes([0xEC, 0x5C, 0x01, 0x00, 0x00, 0x01, 0x00, 0x50]))
        raw = bytearray(320 * 240 * 4)
        raw[0:4] = bytes([10, 20, 30, 255])
        res = dev.upload_screen(bytes(raw), "raw")
        self.assertEqual(res["kind"], "raw")
        self.assertEqual(res["size_kib"], (320 * 240 * 3 + 1023) // 1024)
        # Mode switch + flush
        self.assertEqual(hid.written[-2][:3], bytes([0xEC, 0x51, 0x20]))
        self.assertEqual(hid.written[-1][:6], bytes([0xEC, 0x7F, 0x03, 0x00, 0x84, 0x03]))
        payload = b"".join(bulk.writes)
        self.assertEqual(len(payload), 320 * 240 * 3)
        self.assertEqual(payload[:3], bytes([30, 20, 10]))  # BGR for 320x240 Ryujin III
        with self.assertRaises(UnsupportedFeatureError):
            dev.upload_screen(b"GIF", "gif")
        hid.written.clear()
        dev.show_liquid_screen()
        self.assertEqual(hid.written[-1][:3], bytes([0xEC, 0x51, 0x04]))

    def test_extreme_uses_rgb_640x480(self):
        dev, _hid, bulk = self.make_device(0x1BCB)
        raw = bytearray(640 * 480 * 4)
        raw[0:4] = bytes([10, 20, 30, 255])
        res = dev.upload_screen(bytes(raw), "raw")
        payload = b"".join(bulk.writes)
        self.assertEqual(len(payload), 640 * 480 * 3)
        self.assertEqual(payload[:3], bytes([10, 20, 30]))  # RGB order for Extreme
        self.assertEqual(res["size_kib"], (640 * 480 * 3 + 1023) // 1024)


class RectWidgetTests(unittest.TestCase):
    def test_logical_canvas_and_normalization(self):
        self.assertEqual(custom_widgets.logical_canvas((320, 240)), (320, 240))
        self.assertEqual(custom_widgets.logical_canvas((640, 480)), (320, 240))
        self.assertEqual(custom_widgets.logical_canvas((240, 240)), (320, 320))
        layout = custom_widgets.normalize_layout(
            {"elements": [{"type": "text", "text": "x", "x": 500, "y": 500}, {"type": "metric", "sensor": "liquid_temp"}]},
            canvas=(320, 240),
        )
        self.assertEqual((layout["elements"][0]["x"], layout["elements"][0]["y"]), (320.0, 240.0))
        self.assertEqual((layout["elements"][1]["x"], layout["elements"][1]["y"]), (160.0, 120.0))

    def test_landscape_templates_and_live_rendering(self):
        for tid in ("thermal", "aurora", "stack", "pulse"):
            layout = custom_widgets.template_layout(tid, accent="#34d399", unit="c", device_label="MY RYUJIN", canvas=(320, 240))
            self.assertTrue(layout["elements"], tid)
            for el in layout["elements"]:
                self.assertGreaterEqual(el["x"], 0)
                self.assertLessEqual(el["x"], 320)
                self.assertGreaterEqual(el["y"], 0)
                self.assertLessEqual(el["y"], 240)
            for res in ((320, 240), (640, 480)):
                img = renderer.render_live(tid, READINGS, unit="c", accent="#34d399", resolution=res)
                self.assertEqual(img.size, res)
            img = custom_widgets.render_custom(layout, READINGS, resolution=(320, 240))
            self.assertEqual(img.size, (320, 240))
        # Solid custom background on a rectangular canvas fills the whole frame.
        solid = {"background": "custom", "backgroundStyle": "solid", "backgroundColor": "#123456", "elements": []}
        img = custom_widgets.render_custom(solid, READINGS, resolution=(640, 480))
        self.assertEqual(img.size, (640, 480))
        self.assertEqual(img.getpixel((639, 479)), (18, 52, 86))
        # Backdrops are cover-cropped rather than stretched.
        backdrop = renderer.render_backdrop("aurora", (320, 240))
        self.assertEqual(backdrop.size, (320, 240))


class AsusDemoControllerTests(unittest.TestCase):
    def test_demo_asus_state_templates_live_and_host_curves(self):
        profile = device_profiles.profile_by_key("ryujin3_360")
        with tempfile.TemporaryDirectory(prefix="lum-asus-") as tmp:
            base = Path(tmp)
            ctrl = Controller(demo=True, demo_profile=profile, config_dir=base / "cfg", data_dir=base / "data")
            try:
                state = ctrl.state()
                dev = state["device"]
                self.assertEqual(dev["vendor"], "ASUS")
                self.assertEqual(dev["model"], "Ryujin III 360")
                self.assertEqual(dev["shape"], "rect")
                self.assertEqual(dev["resolution"], [320, 240])
                self.assertEqual(dev["logicalSize"], [320, 240])
                self.assertEqual(dev["usb_id"], "0b05:1aa2")
                self.assertEqual(dev["screenLabel"], '3.5" LCD')
                self.assertTrue(dev["capabilities"]["hostCurves"])
                self.assertFalse(dev["capabilities"]["storedCurves"])
                self.assertFalse(dev["capabilities"]["gif"])
                layout = ctrl.widget_template_layout({"template": "pulse", "accent": "#22d3ee", "unit": "c"})["layout"]
                self.assertTrue(all(e["y"] <= 240 for e in layout["elements"]))
                state = ctrl.set_lcd_screen({"type": "live", "template": "custom", "accent": "#22d3ee", "refreshInterval": 3, "custom": layout, "widgetName": "Ryujin Test"})
                self.assertEqual(state["lcd"]["mode"], "live")
                self.assertEqual(ctrl._device.screen["size"], 320 * 240 * 4)
                # Host-evaluated pump curve
                state = ctrl.set_cooling("pump", {"mode": "curve", "preset": "performance"})
                curve = state["cooling"]["pump"]["curve"]
                expected0 = curves.duty_at(curve, "pump", temp_c=ctrl.readings["liquid_temp_c"])
                self.assertEqual(int(round(ctrl._device.pump_duty)), expected0)
                ctrl._poll_once()
                expected1 = curves.duty_at(curve, "pump", temp_c=ctrl._device.temp_c)
                self.assertEqual(int(round(ctrl._device.pump_duty)), expected1)
                # Fixed fan duty
                state = ctrl.set_cooling("fan", {"mode": "fixed", "fixed": 42})
                self.assertEqual(state["cooling"]["fan"]["mode"], "fixed")
                self.assertEqual(int(round(ctrl._device.fan_duty)), 42)
                # Firmware GIF is rejected on the ASUS model
                with self.assertRaises(ApiError) as ctx:
                    ctrl.set_lcd_screen({"type": "gif", "gifBase64": "R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw==", "name": "nope"})
                self.assertEqual(ctx.exception.code, "gif_unsupported")
                # Still images are rendered at the panel resolution
                from PIL import Image
                import io
                import base64

                buf = io.BytesIO()
                Image.new("RGB", (640, 480), (20, 40, 80)).save(buf, format="PNG")
                ctrl.set_lcd_screen({"type": "image", "pngBase64": base64.b64encode(buf.getvalue()).decode(), "name": "Still"})
                self.assertEqual(ctrl._device.screen["size"], 320 * 240 * 4)
            finally:
                ctrl.shutdown()


if __name__ == "__main__":
    unittest.main()
