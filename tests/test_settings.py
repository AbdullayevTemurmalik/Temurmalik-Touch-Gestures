"""Tests for SettingsManager validation, atomic persistence, and reset."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ttg.constants import DEFAULT_SETTINGS
from ttg.settings import SettingsManager, sanitize_settings


class TestSettings(unittest.TestCase):
    def test_sanitize_clamps_out_of_range(self) -> None:
        cleaned = sanitize_settings(
            {
                "theme": "invalid",
                "activation_mode": "unknown",
                "double_tap_window_ms": 10,
                "sensitivity": 999,
                "gesture_speed": 0.01,
                "media_seek_interval": 17,
                "volume_step": -5,
                "brightness_step": 50,
            }
        )
        self.assertEqual(cleaned["theme"], "dark")
        self.assertEqual(cleaned["activation_mode"], "edge_slide")
        self.assertEqual(cleaned["double_tap_window_ms"], 250)
        self.assertEqual(cleaned["sensitivity"], 10)
        self.assertEqual(cleaned["gesture_speed"], 0.5)
        self.assertEqual(cleaned["media_seek_interval"], 15)
        self.assertEqual(cleaned["volume_step"], 1)
        self.assertEqual(cleaned["brightness_step"], 15)

    def test_save_reload_reset(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "config.json"
            mgr = SettingsManager(cfg)
            self.assertEqual(mgr.get("media_seek_interval"), 10)

            mgr.update({"sensitivity": 8, "edges": {"left": {"enabled": False}}})
            reloaded = SettingsManager(cfg)
            self.assertEqual(reloaded.get("sensitivity"), 8)
            self.assertFalse(reloaded.get("edges")["left"]["enabled"])
            self.assertTrue(reloaded.get("edges")["right"]["enabled"])

            reloaded.reset_defaults()
            self.assertEqual(reloaded.get_all(), DEFAULT_SETTINGS)


if __name__ == "__main__":
    unittest.main()
