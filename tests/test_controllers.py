"""Tests for Volume, Brightness, and Media controllers."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ttg.controllers import BrightnessController, MediaController, VolumeController
from ttg.controllers.media import format_seek_label


class TestControllers(unittest.TestCase):
    def test_volume_backend_reads_live(self) -> None:
        vol = VolumeController()
        self.assertTrue(vol.available(), "Expected wpctl or pactl on Parrot/KDE")
        pct = vol.get_percent()
        self.assertIsNotNone(pct)
        self.assertTrue(0 <= pct <= 150)

    def test_brightness_backend_reads_live(self) -> None:
        bri = BrightnessController()
        self.assertTrue(bri.available(), "Expected KDE ScreenBrightness backend")
        pct = bri.get_percent()
        self.assertIsNotNone(pct)
        self.assertTrue(0 <= pct <= 100)

    def test_media_seek_browser_callback_used(self) -> None:
        called: list[float] = []

        def fake_browser(delta: float) -> bool:
            called.append(delta)
            return True

        media = MediaController(browser_seek_callback=fake_browser)
        self.assertEqual(format_seek_label(10), "+10s")
        self.assertEqual(format_seek_label(-15), "-15s")
        res = media.seek(10.0, show_osd=False)
        # If no non-browser MPRIS player is actively Playing, browser callback handles seek.
        if res.get("target") == "browser_extension":
            self.assertEqual(called, [10.0])
            self.assertTrue(res["ok"])


if __name__ == "__main__":
    unittest.main()
