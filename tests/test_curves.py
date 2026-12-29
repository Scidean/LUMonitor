"""Unit tests for curve validation and interpolation."""

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "backend"))

from lumonitor import curves  # noqa: E402
from lumonitor.constants import PRESETS  # noqa: E402


class CurveTests(unittest.TestCase):
    def test_preset_expands_to_40_points_and_ends_at_100(self):
        for channel in ("pump", "fan"):
            for name in PRESETS[channel]:
                pts = curves.preset_points(channel, name)
                duties = curves.interpolate_duties(pts, channel)
                self.assertEqual(len(duties), 40)
                self.assertEqual(duties[-1], 100)
                self.assertEqual(curves.detect_preset(pts, channel), name)
                lo = 20 if channel == "pump" else 0
                self.assertTrue(all(lo <= d <= 100 for d in duties), (channel, name, duties))

    def test_pump_balanced_values(self):
        duties = curves.interpolate_duties(PRESETS["pump"]["balanced"]["points"], "pump")
        temps = list(range(20, 60))
        mapping = dict(zip(temps, duties))
        self.assertEqual(mapping[20], 35)
        self.assertEqual(mapping[30], 45)
        self.assertEqual(mapping[35], 55)
        self.assertEqual(mapping[40], 70)
        self.assertEqual(mapping[45], 85)
        self.assertEqual(mapping[50], 100)
        self.assertEqual(mapping[59], 100)

    def test_implicit_safety_ramp_to_100_at_59(self):
        pts = [[20, 30], [30, 50]]
        duties = curves.interpolate_duties(pts, "fan")
        mapping = dict(zip(range(20, 60), duties))
        self.assertEqual(mapping[20], 30)
        self.assertEqual(mapping[30], 50)
        self.assertEqual(mapping[59], 100)
        # Linear ramp from 50% at 30 C to 100% at 59 C.
        expected_45 = round(50 + (100 - 50) * (45 - 30) / 29)
        self.assertEqual(mapping[45], expected_45)
        # Monotonic non-decreasing
        for a, b in zip(duties, duties[1:]):
            self.assertLessEqual(a, b)

    def test_flat_before_first_point(self):
        duties = curves.interpolate_duties([[40, 60], [50, 80]], "fan")
        mapping = dict(zip(range(20, 60), duties))
        self.assertEqual(mapping[20], 60)
        self.assertEqual(mapping[39], 60)
        self.assertEqual(mapping[40], 60)
        self.assertEqual(mapping[50], 80)
        self.assertEqual(mapping[59], 100)

    def test_fixed_duties(self):
        duties = curves.fixed_duties(60, "pump")
        self.assertEqual(duties, [60] * 39 + [100])
        self.assertEqual(curves.fixed_duties(0, "fan"), [0] * 39 + [100])
        self.assertEqual(curves.fixed_duties(100, "fan"), [100] * 40)

    def test_fixed_duty_bounds(self):
        with self.assertRaises(ValueError):
            curves.fixed_duties(19, "pump")
        with self.assertRaises(ValueError):
            curves.fixed_duties(101, "pump")
        with self.assertRaises(ValueError):
            curves.fixed_duties(-1, "fan")

    def test_clean_points_sorts_and_rounds(self):
        pts = curves.clean_points([[50, 100], [20, 30], [35, 60]], "pump")
        self.assertEqual(pts, [[20, 30], [35, 60], [50, 100]])
        pts = curves.clean_points([[45.2, 59.6], [25.4, 39.4]], "fan")
        self.assertEqual(pts, [[25, 39], [45, 60]])

    def test_clean_points_rejects_bad_input(self):
        bad_cases = [
            [[20, 40]],  # too few
            [[20, 40]] + [[20 + i, 50] for i in range(10)],  # too many
            [[20, 10], [30, 40]],  # pump below 20
            [[19, 40], [30, 50]],  # temp below 20
            [[20, 40], [59, 50]],  # 59 reserved for safety
            [[20, 40], [20, 50]],  # duplicate temperature
            [[20, 40], [30, 101]],  # duty too high
            [[20, "x"], [30, 50]],  # non-numeric
            ["nope", [30, 50]],
        ]
        for pts in bad_cases:
            with self.subTest(pts=pts):
                with self.assertRaises(ValueError):
                    curves.clean_points(pts, "pump")
        # Fan may run at 0%
        self.assertEqual(curves.clean_points([[20, 0], [30, 50]], "fan"), [[20, 0], [30, 50]])

    def test_detect_custom(self):
        self.assertEqual(curves.detect_preset([[20, 33], [40, 77]], "pump"), "custom")


if __name__ == "__main__":
    unittest.main()
