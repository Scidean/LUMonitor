"""Protocol tests for KrakenZDevice using a simulated HID + bulk transport.

These tests exercise the real request/reply matching, LCD bucket rotation,
GIF handling and cooling reports without touching hardware.
"""

import os
import sys
import unittest
from collections import deque

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "backend"))

from lumonitor import curves  # noqa: E402
from lumonitor.hardware import (  # noqa: E402
    DevicePathInfo,
    KrakenZDevice,
    ProtocolError,
    _KIND_GIF,
    _KIND_RAW,
    _MAGIC,
)


class FakeKraken:
    """Tiny model of the cooler firmware as seen over HID + bulk."""

    def __init__(self):
        self.reports = deque()
        self.writes = []
        self.bulk_writes = []
        self.firmware = (2, 13, 7)  # bytes 17, 18, 19; byte 16 is a decoy 9
        self.brightness = 65
        self.orientation_code = 1
        self.mode = 2  # liquid
        self.active_bucket = None
        self.buckets = {}  # index -> {start,size,data,kind}
        self.armed = None
        self.transfer_header = b""
        self.transfer_payload = bytearray()
        self.transfer_active = False
        self.curves = {}
        self.extra_replies = []  # queued before the next real reply (e.g. 0x75 status)

    # -- reply helpers -----------------------------------------------------

    def _reply(self, ident, sub, code=1, fill=None):
        msg = bytearray(64)
        msg[0] = ident
        msg[1] = sub
        msg[14] = code
        if fill:
            for index, value in fill.items():
                msg[index] = value
        return bytes(msg)

    def queue(self, report):
        self.reports.append(report)

    # -- HID commands ------------------------------------------------------

    def handle(self, raw):
        data = bytes(raw).ljust(64, b"\x00")
        self.writes.append(data)
        out_id, sub = data[0], data[1]
        if self.extra_replies:
            self.queue(self.extra_replies.pop(0))
        if (out_id, sub) == (0x10, 0x01):
            self.queue(self._reply(0x11, 0x01, fill={16: 9, 17: self.firmware[0], 18: self.firmware[1], 19: self.firmware[2]}))
        elif (out_id, sub) == (0x30, 0x01):
            self.queue(
                self._reply(
                    0x31,
                    0x01,
                    fill={
                        20: 320 & 0xFF,
                        21: 320 >> 8,
                        22: 320 & 0xFF,
                        23: 320 >> 8,
                        0x18: self.brightness,
                        0x1A: self.orientation_code,
                    },
                )
            )
        elif (out_id, sub) == (0x30, 0x02):
            # Write-only report; no reply is sent by real firmware.
            self.brightness = data[3]
            self.orientation_code = data[7] & 0x03
        elif (out_id, sub) == (0x74, 0x01):
            fill = {15: 26, 16: 4, 17: 981 & 0xFF, 18: 981 >> 8, 19: 25, 23: 550 & 0xFF, 24: 550 >> 8, 25: 20}
            self.queue(self._reply(0x75, 0x01, fill=fill))
        elif out_id == 0x72:
            self.curves[(data[1], data[2], data[3])] = list(data[4:44])
            # no reply, like real firmware writes
        elif (out_id, sub) == (0x38, 0x01):
            mode = data[2]
            bucket = data[3]
            if mode == 2:
                self.mode = 2
                self.active_bucket = None
                self.queue(self._reply(0x39, 0x01, 1))
            elif mode == 4:
                if bucket in self.buckets and self.buckets[bucket].get("data") is not None:
                    self.mode = 4
                    self.active_bucket = bucket
                    self.queue(self._reply(0x39, 0x01, 1))
                else:
                    self.queue(self._reply(0x39, 0x01, 0x09))
            else:
                self.queue(self._reply(0x39, 0x01, 0x09))
        elif (out_id, sub) == (0x32, 0x02):
            bucket = data[2]
            if self.mode == 4 and self.active_bucket == bucket:
                self.queue(self._reply(0x33, 0x02, 0x09))
            else:
                self.buckets.pop(bucket, None)
                self.queue(self._reply(0x33, 0x02, 0x01))
        elif (out_id, sub) == (0x32, 0x01):
            bucket, end, start_lo, start_hi, size_lo, size_hi, flag = data[2:9]
            if bucket in self.buckets:
                self.queue(self._reply(0x33, 0x01, 0x09))
            elif end != bucket + 1 or flag != 1:
                self.queue(self._reply(0x33, 0x01, 0x09))
            else:
                self.buckets[bucket] = {
                    "start": start_lo | (start_hi << 8),
                    "size": size_lo | (size_hi << 8),
                    "data": None,
                }
                self.queue(self._reply(0x33, 0x01, 0x01))
        elif (out_id, sub) == (0x36, 0x03):
            self.armed = None
            self.queue(self._reply(0x37, 0x03, 0x01))
        elif (out_id, sub) == (0x36, 0x01):
            bucket = data[2]
            if bucket not in self.buckets:
                self.queue(self._reply(0x37, 0x01, 0x09))
                return
            self.armed = bucket
            self.transfer_header = b""
            self.transfer_payload = bytearray()
            self.transfer_active = False
            self.queue(self._reply(0x37, 0x01, 0x01))
        elif (out_id, sub) == (0x36, 0x02):
            if self.armed is None or len(self.transfer_header) != 20:
                self.queue(self._reply(0x37, 0x02, 0x09))
                return
            length = int.from_bytes(self.transfer_header[16:20], "little")
            if length != len(self.transfer_payload):
                self.queue(self._reply(0x37, 0x02, 0x09))
                return
            kind = self.transfer_header[12]
            self.buckets[self.armed]["data"] = bytes(self.transfer_payload)
            self.buckets[self.armed]["kind"] = kind
            self.armed = None
            self.queue(self._reply(0x37, 0x02, 0x01))
        else:
            raise AssertionError(f"Unexpected HID command: {data[:8].hex(' ')}")

    # -- bulk --------------------------------------------------------------

    def bulk(self, data):
        self.bulk_writes.append(bytes(data))
        if self.armed is None:
            raise AssertionError("Bulk write without an armed bucket")
        if not self.transfer_active:
            # First bulk write must be the 20-byte header as its own transfer.
            if len(data) != 20:
                raise AssertionError("Header must be its own 20-byte bulk transfer")
            self.transfer_header = bytes(data)
            self.transfer_active = True
        else:
            if len(data) > 512:
                raise AssertionError("Payload chunk larger than 512 bytes")
            self.transfer_payload.extend(data)


class FakeHid:
    def __init__(self, model):
        self.model = model
        self.fd = 1

    def drain(self):
        return 0

    def write(self, data):
        self.model.handle(data)

    def read(self, timeout=1.0):
        if self.model.reports:
            return self.model.reports.popleft()
        return None


class FakeBulk:
    def __init__(self, model):
        self.model = model

    def write(self, data, timeout_ms=5000):
        self.model.bulk(data)
        return len(data)


def make_device():
    model = FakeKraken()
    info = DevicePathInfo(
        hidraw_node="/dev/hidraw-test",
        usb_node="/dev/bus/usb-test",
        hwmon_dir="/sys/class/hwmon/hwmon-test",  # skip 0x70 init
        access="ready",
    )
    dev = KrakenZDevice(info)
    dev._hid = FakeHid(model)
    dev._bulk = FakeBulk(model)
    # Lightweight open without touching real nodes: replay the info query.
    msg = dev._request([0x10, 0x01], expect_ok=False)
    dev._firmware = f"{msg[17]}.{msg[18]}.{msg[19]}"
    dev._query_lcd_info()
    return dev, model


RAW_FRAME = bytes(range(256)) * 1600  # 409,600 bytes exactly


class ProtocolTests(unittest.TestCase):
    def test_firmware_lcd_info_and_status(self):
        dev, model = make_device()
        self.assertEqual(dev.firmware, "2.13.7")
        info = dev.get_lcd_info()
        self.assertEqual(info["brightness"], 65)
        self.assertEqual(info["orientation"], 90)
        self.assertEqual((info["width"], info["height"]), (320, 320))
        status = dev.get_status_direct()
        self.assertEqual(status["liquid_temp_c"], 26.4)
        self.assertEqual(status["pump_rpm"], 981)
        self.assertEqual(status["pump_duty"], 25)
        self.assertEqual(status["fan_rpm"], 550)
        self.assertEqual(status["fan_duty"], 20)

    def test_request_skips_unsolicited_status_report(self):
        dev, model = make_device()
        model.extra_replies.append(bytes([0x75, 0x01]) + bytes(62))
        info = dev.get_lcd_info()
        self.assertEqual(info["brightness"], 65)
        # The unsolicited status report was skipped and the matching 0x31 0x01 reply was used.
        self.assertEqual(len(model.reports), 0)

    def test_request_rejects_failed_result_code(self):
        dev, model = make_device()
        model.queue(bytes([0x75, 0x01]) + bytes(62))
        # show_liquid_screen expects 0x39 0x01; force a rejection
        original = model.handle

        def rejecting(raw):
            original(raw)
            if raw[0] == 0x38:
                msg = bytearray(model.reports.pop())
                msg[14] = 0x09
                model.reports.append(bytes(msg))

        model.handle = rejecting
        with self.assertRaises(ProtocolError):
            dev.show_liquid_screen()

    def test_set_lcd_settings_preserves_other_field(self):
        dev, model = make_device()
        info = dev.set_lcd_settings(brightness=42)
        self.assertEqual(info["brightness"], 42)
        self.assertEqual(info["orientation"], 90)  # preserved
        write = [w for w in model.writes if w[0] == 0x30 and w[1] == 0x02][-1]
        self.assertEqual(list(write[:8]), [0x30, 0x02, 0x01, 42, 0x00, 0x00, 0x01, 1])
        # write-only command must not leave an unread reply behind
        self.assertEqual(len(model.reports), 0)
        info = dev.set_lcd_settings(orientation=270)
        self.assertEqual(info["brightness"], 42)  # preserved
        self.assertEqual(info["orientation"], 270)
        write = [w for w in model.writes if w[0] == 0x30 and w[1] == 0x02][-1]
        self.assertEqual(list(write[:8]), [0x30, 0x02, 0x01, 42, 0x00, 0x00, 0x01, 3])
        with self.assertRaises(ValueError):
            dev.set_lcd_settings(brightness=101)
        with self.assertRaises(ValueError):
            dev.set_lcd_settings(orientation=45)

    def test_speed_curve_report(self):
        dev, model = make_device()
        duties = curves.interpolate_duties([[20, 35], [40, 70], [50, 100]], "pump")
        dev.set_speed_curve("pump", duties)
        write = [w for w in model.writes if w[0] == 0x72][-1]
        self.assertEqual(len(write), 64)
        self.assertEqual(list(write[:4]), [0x72, 0x01, 0x00, 0x00])
        self.assertEqual(list(write[4:44]), duties)
        self.assertEqual(write[44:], bytes(20))
        self.assertEqual(model.curves[(1, 0, 0)], duties)
        dev.set_speed_curve("fan", curves.fixed_duties(45, "fan"))
        write = [w for w in model.writes if w[0] == 0x72][-1]
        self.assertEqual(list(write[:4]), [0x72, 0x02, 0x00, 0x00])
        self.assertEqual(list(write[4:44]), [45] * 39 + [100])
        with self.assertRaises(ValueError):
            dev.set_speed_curve("pump", [10] * 40)
        with self.assertRaises(ValueError):
            dev.set_speed_curve("fan", [50] * 39)

    def test_raw_upload_first_frame_and_rotation(self):
        dev, model = make_device()
        start_idx = len(model.writes)
        result = dev.upload_screen(RAW_FRAME, "raw")
        upload_writes = model.writes[start_idx:]
        self.assertEqual(result["bucket"], 0)
        self.assertEqual(result["size_kib"], 401)
        self.assertEqual(model.mode, 4)
        self.assertEqual(model.active_bucket, 0)
        bucket = model.buckets[0]
        self.assertEqual(bucket["start"], 0)
        self.assertEqual(bucket["size"], 401)
        self.assertEqual(bucket["kind"], _KIND_RAW)
        self.assertEqual(bucket["data"], RAW_FRAME)
        # Header is a separate 20-byte bulk transfer and payload is 512-byte chunks.
        self.assertEqual(model.bulk_writes[0], _MAGIC + bytes([_KIND_RAW, 0, 0, 0]) + len(RAW_FRAME).to_bytes(4, "little"))
        self.assertEqual(len(model.bulk_writes), 1 + 800)
        self.assertTrue(all(len(x) == 512 for x in model.bulk_writes[1:]))
        # Bucket 0 is on screen; 15 other buckets were allocated? Only bucket 0 exists after reset.
        self.assertEqual(set(model.buckets.keys()), {0})
        # The first upload resets storage via liquid mode, uses 0x36 0x03 and ends by
        # switching to the uploaded bucket.
        self.assertEqual(upload_writes[0][0:2], bytes([0x38, 0x01]))
        self.assertEqual(upload_writes[0][2], 0x02)
        self.assertTrue(any(w[0:2] == bytes([0x36, 0x03]) for w in upload_writes))
        self.assertEqual(upload_writes[-1][0:4], bytes([0x38, 0x01, 0x04, 0x00]))

    def test_raw_upload_alternates_two_buckets(self):
        dev, model = make_device()
        dev.upload_screen(RAW_FRAME, "raw")
        # Second upload must go to bucket 1 without wiping storage again.
        writes_before = len(model.writes)
        dev.upload_screen(bytes([7]) * len(RAW_FRAME), "raw")
        new_writes = model.writes[writes_before:]
        self.assertFalse(any(w[0] == 0x38 and w[2] == 0x02 for w in new_writes), "second upload should not reset to liquid")
        self.assertEqual(model.active_bucket, 1)
        self.assertEqual(model.buckets[1]["start"], 512)
        self.assertEqual(model.buckets[1]["size"], 401)
        # Third upload targets bucket 0, which is no longer active, and succeeds.
        dev.upload_screen(bytes([9]) * len(RAW_FRAME), "raw")
        self.assertEqual(model.active_bucket, 0)
        self.assertEqual(model.buckets[0]["start"], 0)
        self.assertEqual(model.buckets[0]["data"], bytes([9]) * len(RAW_FRAME))
        # Bucket 1 still holds the previous frame.
        self.assertEqual(model.buckets[1]["data"], bytes([7]) * len(RAW_FRAME))

    def test_large_gif_gets_whole_memory_then_small_upload_resets(self):
        dev, model = make_device()
        gif = b"GIF89a" + os.urandom(1_200_000)  # ~1.2 MB, larger than a 512 KiB small slot
        result = dev.upload_screen(gif, "gif")
        self.assertEqual(result["kind"], "gif")
        self.assertEqual(result["bucket"], 0)
        size_kib = (20 + len(gif) + 1023) // 1024
        self.assertEqual(result["size_kib"], size_kib)
        self.assertEqual(model.buckets[0]["start"], 0)
        self.assertEqual(model.buckets[0]["size"], size_kib)
        self.assertEqual(model.buckets[0]["kind"], _KIND_GIF)
        self.assertEqual(model.buckets[0]["data"], gif)
        # Next raw frame must reset storage before using bucket 0.
        dev.upload_screen(RAW_FRAME, "raw")
        self.assertEqual(model.active_bucket, 0)
        self.assertEqual(model.buckets[0]["size"], 401)
        self.assertEqual(model.buckets[0]["kind"], _KIND_RAW)

    def test_show_liquid_then_upload(self):
        dev, model = make_device()
        dev.show_liquid_screen()
        self.assertEqual(model.mode, 2)
        self.assertEqual(model.active_bucket, None)
        dev.upload_screen(RAW_FRAME, "raw")
        self.assertEqual(model.mode, 4)
        self.assertEqual(model.active_bucket, 0)

    def test_rejects_bad_payload_sizes(self):
        dev, model = make_device()
        with self.assertRaises(ValueError):
            dev.upload_screen(b"short", "raw")
        with self.assertRaises(ValueError):
            dev.upload_screen(b"x" * (24_320_001), "gif")
        with self.assertRaises(ValueError):
            dev.upload_screen(RAW_FRAME, "bmp")


if __name__ == "__main__":
    unittest.main()
