"""Packaging and cross-distribution sanity tests (no hardware needed)."""

import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from PIL import Image  # noqa: E402


class PackagingTests(unittest.TestCase):
    def test_shell_scripts_are_posix_sh(self):
        scripts = [
            ROOT / "run.sh",
            ROOT / "scripts" / "install.sh",
            ROOT / "scripts" / "uninstall.sh",
            ROOT / "scripts" / "install-udev.sh",
            ROOT / "scripts" / "install-udev-remove.sh",
        ]
        for script in scripts:
            text = script.read_text(encoding="utf-8")
            self.assertTrue(text.startswith("#!/bin/sh\n"), f"{script.name} must use /bin/sh")
            for bashism in ("BASH_SOURCE", "pipefail", "[[", "=~", "function "):
                self.assertNotIn(bashism, text, f"{script.name} contains bashism {bashism!r}")
            self.assertTrue(os.access(script, os.X_OK), f"{script.name} should be executable")

    def test_installer_knows_common_linux_package_managers(self):
        text = (ROOT / "scripts" / "install.sh").read_text(encoding="utf-8")
        for manager in ("pacman", "apt-get", "dnf", "zypper", "apk", "xbps-install", "emerge"):
            self.assertIn(manager, text)
        for helper in ("sudo", "doas", "pkexec"):
            self.assertIn(helper, text)
        self.assertIn("--install-deps", text)
        self.assertIn("--check", text)

    def test_udev_rule_is_distro_group_agnostic(self):
        text = (ROOT / "udev" / "70-lumonitor.rules").read_text(encoding="utf-8")
        self.assertNotIn("GROUP=", text)
        self.assertNotIn('"wheel"', text)
        self.assertNotIn('"plugdev"', text)
        self.assertIn('TAG+="uaccess"', text)
        for vid_pid in ("3008", "300c", "300e", "3012", "3014", "1aa2", "1ada", "1ade", "1bcb"):
            self.assertIn(vid_pid, text)

    def test_prism_icon_assets_exist_at_all_sizes(self):
        svg = (ROOT / "assets" / "icon.svg").read_text(encoding="utf-8")
        self.assertIn("prism", svg.lower())
        self.assertIn('viewBox="0 0 64 64"', svg)
        for size in (32, 64, 128, 256, 512):
            path = ROOT / "assets" / f"icon-{size}.png"
            self.assertTrue(path.is_file(), f"missing {path.name}")
            with Image.open(path) as img:
                self.assertEqual(img.size, (size, size))
                self.assertEqual(img.mode, "RGBA")
        # The web UI favicon and app icon must use the same artwork as the app icon.
        for size in (64, 128, 256):
            self.assertEqual(
                (ROOT / "frontend" / "img" / f"icon-{size}.png").read_bytes(),
                (ROOT / "assets" / f"icon-{size}.png").read_bytes(),
                f"frontend/img/icon-{size}.png is out of sync with assets",
            )


if __name__ == "__main__":
    unittest.main()
