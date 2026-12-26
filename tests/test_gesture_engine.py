"""Tests for the 4-edge gesture recognition state machine (double-tap & slide + edge_slide)."""

from __future__ import annotations

import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ttg.constants import DEFAULT_SETTINGS, EDGE_BOTTOM, EDGE_LEFT, EDGE_RIGHT, EDGE_TOP
from ttg.evdev_reader import TouchContact, TouchFrame
from ttg.gesture_engine import EdgeGestureEngine, classify_edge_zone, compute_zone_geometry


def _frame(ts: float, x: float, y: float, tid: int = 1, fingers: int = 1, btn: bool = False) -> TouchFrame:
    return TouchFrame(
        timestamp=ts,
        contacts=(TouchContact(tracking_id=tid, slot=0, nx=x, ny=y),),
        active_finger_count=fingers,
        button_pressed=btn,
    )


def _lift(ts: float) -> TouchFrame:
    return TouchFrame(timestamp=ts, contacts=(), active_finger_count=0, button_pressed=False)


def _double_tap_down(engine: EdgeGestureEngine, t0: float, x: float, y: float) -> list:
    engine.process_frame(_frame(t0, x, y, tid=1))
    engine.process_frame(_lift(t0 + 0.08))
    return engine.process_frame(_frame(t0 + 0.18, x, y, tid=2))


class TestGestureEngine(unittest.TestCase):
    def setUp(self) -> None:
        self.settings = copy.deepcopy(DEFAULT_SETTINGS)
        self.settings["activation_mode"] = "double_tap"
        self.engine = EdgeGestureEngine(self.settings, width_mm=118.0, height_mm=72.0)

    def test_zone_classification_full_side_edges_and_center_bottom(self) -> None:
        geom = compute_zone_geometry(5, 118.0, 72.0)
        # Right & left own the entire vertical strip (including bottom/top ends!)
        self.assertEqual(classify_edge_zone(0.96, 0.95, geom), EDGE_RIGHT)
        self.assertEqual(classify_edge_zone(0.96, 0.05, geom), EDGE_RIGHT)
        self.assertEqual(classify_edge_zone(0.03, 0.95, geom), EDGE_LEFT)
        self.assertEqual(classify_edge_zone(0.03, 0.05, geom), EDGE_LEFT)
        # Bottom & top own the middle band
        self.assertEqual(classify_edge_zone(0.50, 0.93, geom), EDGE_BOTTOM)
        self.assertEqual(classify_edge_zone(0.50, 0.05, geom), EDGE_TOP)
        # Center is untouched
        self.assertIsNone(classify_edge_zone(0.50, 0.50, geom))

    def test_right_bottom_double_tap_up_raises_volume(self) -> None:
        armed = _double_tap_down(self.engine, 0.0, 0.95, 0.90)
        self.assertTrue(any(e.kind == "armed" and e.edge == EDGE_RIGHT for e in armed))
        ev = self.engine.process_frame(_frame(0.24, 0.95, 0.60, tid=2))
        self.assertTrue(any(e.kind == "start" and e.edge == EDGE_RIGHT and e.direction == "up" for e in ev))
        deltas = [e for e in ev if e.kind == "delta"]
        self.assertTrue(len(deltas) >= 1 and all(e.delta_steps > 0 for e in deltas))
        ev_end = self.engine.process_frame(_lift(0.30))
        self.assertTrue(any(e.kind == "end" and e.edge == EDGE_RIGHT for e in ev_end))

    def test_right_top_double_tap_down_lowers_volume(self) -> None:
        armed = _double_tap_down(self.engine, 0.0, 0.95, 0.10)
        self.assertTrue(any(e.kind == "armed" and e.edge == EDGE_RIGHT for e in armed))
        ev = self.engine.process_frame(_frame(0.24, 0.95, 0.45, tid=2))
        deltas = [e for e in ev if e.kind == "delta"]
        self.assertTrue(len(deltas) >= 1 and all(e.delta_steps < 0 for e in deltas))

    def test_left_edge_double_tap_brightness_up_and_down(self) -> None:
        _double_tap_down(self.engine, 0.0, 0.04, 0.90)
        ev_up = self.engine.process_frame(_frame(0.24, 0.04, 0.55, tid=2))
        self.assertTrue(any(e.kind == "delta" and e.edge == EDGE_LEFT and e.delta_steps > 0 for e in ev_up))
        self.engine.process_frame(_lift(0.30))

        _double_tap_down(self.engine, 1.0, 0.04, 0.10)
        ev_down = self.engine.process_frame(_frame(1.24, 0.04, 0.45, tid=2))
        self.assertTrue(any(e.kind == "delta" and e.edge == EDGE_LEFT and e.delta_steps < 0 for e in ev_down))

    def test_bottom_center_double_tap_seek_right_and_left(self) -> None:
        # Continuous right drag
        _double_tap_down(self.engine, 0.0, 0.45, 0.92)
        ev_r = self.engine.process_frame(_frame(0.24, 0.72, 0.92, tid=2))
        self.assertTrue(any(e.kind == "delta" and e.edge == EDGE_BOTTOM and e.delta_steps > 10.0 for e in ev_r))
        self.engine.process_frame(_lift(0.30))

        # Quick left flick emits exact -seek_interval on lift
        _double_tap_down(self.engine, 1.0, 0.55, 0.92)
        self.engine.process_frame(_frame(1.22, 0.51, 0.92, tid=2))
        ev_l = self.engine.process_frame(_lift(1.26))
        deltas = [e for e in ev_l if e.kind == "delta"]
        self.assertEqual(len(deltas), 1)
        self.assertEqual(deltas[0].delta_steps, -10.0)
        self.assertEqual(deltas[0].direction, "left")

    def test_single_slide_without_double_tap_is_ignored(self) -> None:
        self.assertEqual(self.engine.process_frame(_frame(0.0, 0.95, 0.85)), [])
        self.assertEqual(self.engine.process_frame(_frame(0.04, 0.95, 0.40)), [])
        self.assertEqual(self.engine.process_frame(_lift(0.08)), [])

    def test_slow_gap_between_taps_does_not_arm(self) -> None:
        self.engine.process_frame(_frame(0.0, 0.95, 0.85, tid=1))
        self.engine.process_frame(_lift(0.08))
        # Wait 1.0s (> 480ms double-tap window)
        ev = self.engine.process_frame(_frame(1.08, 0.95, 0.85, tid=2))
        self.assertEqual(ev, [])

    def test_center_double_tap_never_triggers(self) -> None:
        self.assertEqual(_double_tap_down(self.engine, 0.0, 0.50, 0.50), [])
        self.assertEqual(self.engine.process_frame(_frame(0.24, 0.50, 0.20, tid=2)), [])

    def test_multitouch_cancels_active_gesture(self) -> None:
        _double_tap_down(self.engine, 0.0, 0.95, 0.85)
        ev_start = self.engine.process_frame(_frame(0.22, 0.95, 0.65, tid=2))
        self.assertTrue(any(e.kind == "start" for e in ev_start))
        ev_cancel = self.engine.process_frame(_frame(0.25, 0.95, 0.55, tid=2, fingers=2))
        self.assertTrue(any(e.kind == "cancel" for e in ev_cancel))

    def test_instant_edge_slide_mode_still_works(self) -> None:
        s = copy.deepcopy(self.settings)
        s["activation_mode"] = "edge_slide"
        self.engine.update_settings(s)
        self.engine.process_frame(_frame(0.0, 0.95, 0.80))
        ev = self.engine.process_frame(_frame(0.03, 0.95, 0.45))
        self.assertTrue(any(e.kind == "delta" and e.edge == EDGE_RIGHT and e.delta_steps > 0 for e in ev))

    def test_top_edge_reserved_visible_only_in_test_mode(self) -> None:
        self.assertEqual(_double_tap_down(self.engine, 0.0, 0.50, 0.05), [])
        self.engine.process_frame(_lift(0.25))

        s = copy.deepcopy(self.settings)
        s["test_mode"] = True
        self.engine.update_settings(s)
        armed = _double_tap_down(self.engine, 1.0, 0.50, 0.05)
        self.assertTrue(any(e.kind == "armed" and e.edge == EDGE_TOP for e in armed))


if __name__ == "__main__":
    unittest.main()
