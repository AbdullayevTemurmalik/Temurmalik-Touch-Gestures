"""Tests for pure-stdlib Linux input_event binary protocol decoding."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ttg.devices import ABS_MT_POSITION_X, ABS_MT_POSITION_Y, ABS_MT_SLOT, ABS_MT_TRACKING_ID, AxisBounds
from ttg.evdev_reader import EV_ABS, EV_KEY, EV_SYN, INPUT_EVENT_STRUCT, SYN_REPORT, BTN_LEFT, TouchProtocolDecoder


def _pack(ev_type: int, code: int, value: int, sec: int = 10, usec: int = 0) -> bytes:
    return INPUT_EVENT_STRUCT.pack(sec, usec, ev_type, code, value)


class TestEvdevDecoder(unittest.TestCase):
    def test_decode_mt_type_b_sequence(self) -> None:
        decoder = TouchProtocolDecoder(
            bounds_x=AxisBounds(0, 1000, 10),
            bounds_y=AxisBounds(0, 500, 10),
            supports_mt=True,
        )
        raw = b"".join(
            [
                _pack(EV_ABS, ABS_MT_SLOT, 0),
                _pack(EV_ABS, ABS_MT_TRACKING_ID, 42),
                _pack(EV_ABS, ABS_MT_POSITION_X, 950),
                _pack(EV_ABS, ABS_MT_POSITION_Y, 250),
                _pack(EV_SYN, SYN_REPORT, 0, sec=10, usec=1000),
                _pack(EV_ABS, ABS_MT_POSITION_Y, 100),
                _pack(EV_KEY, BTN_LEFT, 1),
                _pack(EV_SYN, SYN_REPORT, 0, sec=10, usec=2000),
                _pack(EV_ABS, ABS_MT_TRACKING_ID, -1),
                _pack(EV_KEY, BTN_LEFT, 0),
                _pack(EV_SYN, SYN_REPORT, 0, sec=10, usec=3000),
            ]
        )
        frames = list(decoder.decode_bytes(raw))
        self.assertEqual(len(frames), 3)
        self.assertEqual(frames[0].active_finger_count, 1)
        self.assertAlmostEqual(frames[0].contacts[0].nx, 0.95)
        self.assertAlmostEqual(frames[0].contacts[0].ny, 0.50)
        self.assertFalse(frames[0].button_pressed)

        self.assertAlmostEqual(frames[1].contacts[0].ny, 0.20)
        self.assertTrue(frames[1].button_pressed)

        self.assertEqual(len(frames[2].contacts), 0)
        self.assertFalse(frames[2].button_pressed)


if __name__ == "__main__":
    unittest.main()
