"""Four-edge touchpad gesture detection engine.

Supports two activation modes:
1. "double_tap" (default):
   - Double-tap (tap -> lift -> 2nd touch down within ~480ms) inside an edge
     zone, then slide while holding:
     * RIGHT EDGE (full height, bottom or top): up = Volume+, down = Volume-
     * LEFT EDGE  (full height, bottom or top): up = Brightness+, down = Brightness-
     * BOTTOM EDGE (center section):            right = Seek+, left = Seek-
     * TOP EDGE    (center section):            reserved custom zone
   - Single touches, normal cursor moves, and drags starting from the center
     NEVER trigger accidental gestures.
2. "edge_slide":
   - Instant single-finger slide starting inside an enabled edge zone.

Both modes immediately cancel on multi-touch (2+ fingers) so native Wayland/KDE
scrolling, pinch-zoom, and 3/4-finger workspace gestures always work untouched.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ttg.constants import EDGE_BOTTOM, EDGE_LEFT, EDGE_RIGHT, EDGE_TOP
from ttg.evdev_reader import TouchFrame


@dataclass(frozen=True)
class EdgeZoneGeometry:
    edge_x: float       # normalized width of LEFT/RIGHT zones
    edge_y: float       # normalized height of TOP/BOTTOM zones
    corner_pad_x: float # corner margin for TOP/BOTTOM center bands
    corner_pad_y: float # vertical margin for LEFT/RIGHT (0 so bottom/top ends work!)


@dataclass(frozen=True)
class GestureEvent:
    kind: str           # "armed" | "start" | "delta" | "end" | "cancel" | "sample"
    edge: str | None    # "right" | "left" | "bottom" | "top" | None
    action: str         # "volume" | "brightness" | "media_seek" | "custom" | ""
    direction: str      # "up" | "down" | "left" | "right" | ""
    nx: float
    ny: float
    delta_steps: float = 0.0   # continuous delta in action units (percent or seconds)
    raw_delta: float = 0.0     # normalized travel delta along edge axis
    timestamp: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "edge": self.edge,
            "action": self.action,
            "direction": self.direction,
            "nx": round(self.nx, 4),
            "ny": round(self.ny, 4),
            "delta_steps": round(self.delta_steps, 3),
            "raw_delta": round(self.raw_delta, 4),
            "timestamp": round(self.timestamp, 4),
        }


def compute_zone_geometry(sensitivity: int, width_mm: float = 118.0, height_mm: float = 72.0) -> EdgeZoneGeometry:
    """Map sensitivity (1..10) to balanced physical edge widths.

    - RIGHT & LEFT edges span full vertical height so double-tapping at the
      bottom-right / top-right (or bottom-left / top-left) works naturally.
    - BOTTOM & TOP edges span the middle band between left and right zones.
    """
    s = max(1, min(10, int(sensitivity)))
    # Physical width ~10mm (s=1) to ~28mm (s=10), default s=5 -> ~18mm (~15% X, ~24% Y)
    zone_mm = 10.0 + (s - 1) * 2.0
    edge_x = max(0.085, min(0.24, zone_mm / max(40.0, width_mm)))
    edge_y = max(0.12, min(0.30, zone_mm / max(30.0, height_mm)))
    return EdgeZoneGeometry(
        edge_x=edge_x,
        edge_y=edge_y,
        corner_pad_x=edge_x * 0.90,
        corner_pad_y=0.0,
    )


def classify_edge_zone(nx: float, ny: float, geom: EdgeZoneGeometry) -> str | None:
    """Return edge name if (nx, ny) lies in one of the four edge zones."""
    if nx >= (1.0 - geom.edge_x):
        return EDGE_RIGHT
    if nx <= geom.edge_x:
        return EDGE_LEFT
    if geom.corner_pad_x <= nx <= (1.0 - geom.corner_pad_x):
        if ny >= (1.0 - geom.edge_y):
            return EDGE_BOTTOM
        if ny <= geom.edge_y:
            return EDGE_TOP
    return None


class EdgeGestureEngine:
    """Stateful single-finger edge gesture recognizer (double-tap & slide or instant slide)."""

    IDLE = "idle"
    FIRST_TAP = "first_tap"
    ARMED = "armed"
    ACTIVE = "active"
    IGNORED = "ignored"

    MAX_FIRST_TAP_DURATION = 0.55   # seconds
    MAX_FIRST_TAP_DRIFT = 0.14      # normalized max finger drift to count as a tap
    MAX_DOUBLE_TAP_DIST = 0.28      # max distance between 1st tap and 2nd touch

    def __init__(self, settings: dict[str, Any], width_mm: float = 118.0, height_mm: float = 72.0) -> None:
        self.width_mm = width_mm
        self.height_mm = height_mm
        self.settings = settings
        self.geometry = compute_zone_geometry(settings.get("sensitivity", 5), width_mm, height_mm)

        self._state = self.IDLE
        self._tracking_id: int | None = None
        self._edge: str | None = None
        self._action: str = ""
        self._start_nx: float = 0.0
        self._start_ny: float = 0.0
        self._last_nx: float = 0.0
        self._last_ny: float = 0.0
        self._touch_start_ts: float = 0.0
        self._accum_units: float = 0.0
        self._emitted_any_delta: bool = False
        self._last_direction: str = ""
        self._last_tap: tuple[str, float, float, float] | None = None  # (edge, nx, ny, lift_ts)

    def update_settings(self, settings: dict[str, Any]) -> None:
        self.settings = settings
        self.geometry = compute_zone_geometry(settings.get("sensitivity", 5), self.width_mm, self.height_mm)

    def reset(self, clear_last_tap: bool = False) -> None:
        self._state = self.IDLE
        self._tracking_id = None
        self._edge = None
        self._action = ""
        self._accum_units = 0.0
        self._emitted_any_delta = False
        self._last_direction = ""
        if clear_last_tap:
            self._last_tap = None

    def _activation_mode(self) -> str:
        return "double_tap" if self.settings.get("activation_mode") == "double_tap" else "edge_slide"

    def _double_tap_window_s(self) -> float:
        ms = int(self.settings.get("double_tap_window_ms", 650) or 650)
        return max(0.25, min(1.0, ms / 1000.0))

    def _edge_enabled(self, edge: str) -> bool:
        edge_cfg = self.settings.get("edges", {}).get(edge, {})
        if self.settings.get("test_mode", False):
            return bool(edge_cfg.get("enabled", False)) or edge == EDGE_TOP
        return bool(edge_cfg.get("enabled", False))

    def _edge_action(self, edge: str) -> str:
        return str(self.settings.get("edges", {}).get(edge, {}).get("action", "custom"))

    def _is_palm(self, touch_major: int, pressure: int) -> bool:
        if not self.settings.get("palm_rejection", True):
            return False
        max_major = int(self.settings.get("max_touch_major", 0) or 0)
        if max_major > 0 and touch_major >= max_major:
            return True
        return False

    def _deadzone_for_edge(self, edge: str) -> tuple[float, float]:
        """Return (axis_activation_threshold, cross_axis_cancel_limit)."""
        sens = max(1, min(10, int(self.settings.get("sensitivity", 5))))
        base_mm = 3.2 if self._activation_mode() == "double_tap" else 4.2
        axis_mm = max(1.8, base_mm - (sens - 1) * 0.16)
        if edge in (EDGE_LEFT, EDGE_RIGHT):
            axis_thr = max(0.020, min(0.08, axis_mm / max(30.0, self.height_mm)))
            cross_thr = max(0.10, self.geometry.edge_x * 1.8)
        else:
            axis_thr = max(0.018, min(0.07, axis_mm / max(40.0, self.width_mm)))
            cross_thr = max(0.12, self.geometry.edge_y * 1.8)
        return axis_thr, cross_thr

    def _scale_delta(self, edge: str, dx: float, dy: float) -> tuple[float, str]:
        """Convert normalized motion delta into signed action units."""
        speed = float(self.settings.get("gesture_speed", 1.0))
        natural = bool(self.settings.get("natural_edge_direction", False))

        if edge in (EDGE_RIGHT, EDGE_LEFT):
            # Sliding UP on touchpad gives negative dy -> positive volume/brightness.
            travel = -dy if not natural else dy
            direction = "up" if dy < 0 else "down"
            return travel * 130.0 * speed, direction

        # Horizontal edges (BOTTOM media seek, TOP custom)
        travel = dx
        direction = "right" if dx > 0 else "left"
        interval = float(self.settings.get("media_seek_interval", 10))
        units = (travel / 0.10) * interval * speed
        return units, direction

    def _unit_step_threshold(self, edge: str) -> float:
        if edge == EDGE_RIGHT:
            return max(1.0, float(self.settings.get("volume_step", 4)))
        if edge == EDGE_LEFT:
            return max(1.0, float(self.settings.get("brightness_step", 5)))
        if edge == EDGE_BOTTOM:
            interval = float(self.settings.get("media_seek_interval", 10))
            return max(1.0, interval)
        return 5.0

    def _matches_last_tap(self, edge: str, nx: float, ny: float, ts: float) -> bool:
        if self._last_tap is None:
            return False
        prev_edge, prev_x, prev_y, lift_ts = self._last_tap
        if prev_edge != edge:
            return False
        dt = ts - lift_ts
        if dt < 0.0 or dt > self._double_tap_window_s():
            return False
        dist = ((nx - prev_x) ** 2 + (ny - prev_y) ** 2) ** 0.5
        return dist <= self.MAX_DOUBLE_TAP_DIST

    def process_frame(self, frame: TouchFrame, emit_samples: bool = False) -> list[GestureEvent]:
        """Feed one TouchFrame and return zero or more GestureEvents."""
        events: list[GestureEvent] = []
        mode = self._activation_mode()

        if not self.settings.get("enabled", True) and not self.settings.get("test_mode", False):
            if self._state == self.ACTIVE:
                events.append(
                    GestureEvent("cancel", self._edge, self._action, "", self._last_nx, self._last_ny, 0.0, 0.0, frame.timestamp)
                )
            self.reset(clear_last_tap=True)
            return events

        if frame.dropped:
            if self._state == self.ACTIVE:
                events.append(
                    GestureEvent("cancel", self._edge, self._action, "", self._last_nx, self._last_ny, 0.0, 0.0, frame.timestamp)
                )
            self.reset(clear_last_tap=True)
            return events

        # Multi-touch always cancels so 2/3/4-finger KDE gestures remain 100% untouched.
        if frame.active_finger_count > 1:
            if self._state == self.ACTIVE:
                events.append(
                    GestureEvent("cancel", self._edge, self._action, "", self._last_nx, self._last_ny, 0.0, 0.0, frame.timestamp)
                )
            self._state = self.IGNORED if frame.contacts else self.IDLE
            self._last_tap = None
            self._tracking_id = None
            self._edge = None
            self._action = ""
            self._accum_units = 0.0
            self._emitted_any_delta = False
            return events

        # In edge_slide mode, cancel only on multi-touch (2+ fingers) or inward drift,
        # so firm single-finger slides along the edge on a clickpad always work smoothly.

        # All fingers lifted
        if not frame.contacts:
            if self._state == self.FIRST_TAP and self._edge:
                duration = frame.timestamp - self._touch_start_ts
                drift = ((self._last_nx - self._start_nx) ** 2 + (self._last_ny - self._start_ny) ** 2) ** 0.5
                if duration <= self.MAX_FIRST_TAP_DURATION and drift <= self.MAX_FIRST_TAP_DRIFT:
                    self._last_tap = (self._edge, self._start_nx, self._start_ny, frame.timestamp)
                else:
                    self._last_tap = None
            elif self._state == self.ACTIVE and self._edge:
                if (
                    self._edge == EDGE_BOTTOM
                    and not self._emitted_any_delta
                    and abs(self._last_nx - self._start_nx) >= 0.020
                ):
                    interval = float(self.settings.get("media_seek_interval", 10))
                    sign = 1.0 if (self._last_nx - self._start_nx) > 0 else -1.0
                    direction = "right" if sign > 0 else "left"
                    events.append(
                        GestureEvent("delta", self._edge, self._action, direction, self._last_nx, self._last_ny, sign * interval, self._last_nx - self._start_nx, frame.timestamp)
                    )
                events.append(
                    GestureEvent("end", self._edge, self._action, self._last_direction, self._last_nx, self._last_ny, 0.0, 0.0, frame.timestamp)
                )
                self._last_tap = None
            elif self._state == self.ARMED:
                self._last_tap = None
            self.reset(clear_last_tap=False)
            return events

        contact = frame.contacts[0]
        if emit_samples:
            events.append(
                GestureEvent(
                    "sample",
                    self._edge or classify_edge_zone(contact.nx, contact.ny, self.geometry),
                    self._action,
                    self._last_direction,
                    contact.nx,
                    contact.ny,
                    0.0,
                    0.0,
                    frame.timestamp,
                )
            )

        if self._state == self.IGNORED:
            return events

        if self._is_palm(contact.touch_major, contact.pressure):
            if self._state == self.ACTIVE:
                events.append(
                    GestureEvent("cancel", self._edge, self._action, "", contact.nx, contact.ny, 0.0, 0.0, frame.timestamp)
                )
            self._state = self.IGNORED
            self._last_tap = None
            return events

        # Initial single-finger touchdown
        if self._state == self.IDLE:
            edge = classify_edge_zone(contact.nx, contact.ny, self.geometry)
            if edge is None or not self._edge_enabled(edge):
                self._state = self.IGNORED
                self._last_tap = None
                return events

            self._tracking_id = contact.tracking_id
            self._edge = edge
            self._action = self._edge_action(edge)
            self._start_nx = contact.nx
            self._start_ny = contact.ny
            self._last_nx = contact.nx
            self._last_ny = contact.ny
            self._touch_start_ts = frame.timestamp
            self._accum_units = 0.0
            self._emitted_any_delta = False
            self._last_direction = ""

            if mode == "double_tap":
                if self._matches_last_tap(edge, contact.nx, contact.ny, frame.timestamp):
                    self._state = self.ARMED
                    self._last_tap = None
                    events.append(
                        GestureEvent("armed", edge, self._action, "", contact.nx, contact.ny, 0.0, 0.0, frame.timestamp)
                    )
                else:
                    self._state = self.FIRST_TAP
            else:
                self._state = self.ARMED
            return events

        if contact.tracking_id != self._tracking_id or self._edge is None:
            if self._state == self.ACTIVE:
                events.append(
                    GestureEvent("cancel", self._edge, self._action, "", self._last_nx, self._last_ny, 0.0, 0.0, frame.timestamp)
                )
            self.reset(clear_last_tap=True)
            return events

        if self._state == self.FIRST_TAP:
            self._last_nx = contact.nx
            self._last_ny = contact.ny
            drift = ((contact.nx - self._start_nx) ** 2 + (contact.ny - self._start_ny) ** 2) ** 0.5
            if drift > self.MAX_FIRST_TAP_DRIFT:
                self._state = self.IGNORED
                self._last_tap = None
            return events

        if self._state == self.ARMED:
            dx_total = contact.nx - self._start_nx
            dy_total = contact.ny - self._start_ny
            axis_thr, cross_thr = self._deadzone_for_edge(self._edge)

            if self._edge in (EDGE_LEFT, EDGE_RIGHT):
                if abs(dx_total) > cross_thr and abs(dx_total) > abs(dy_total):
                    self._state = self.IGNORED
                    return events
                if abs(dy_total) >= axis_thr and abs(dy_total) >= abs(dx_total) * 1.1:
                    self._state = self.ACTIVE
                    self._last_nx = contact.nx
                    self._last_ny = contact.ny
                    delta_units, direction = self._scale_delta(self._edge, dx_total, dy_total)
                    self._last_direction = direction
                    events.append(
                        GestureEvent("start", self._edge, self._action, direction, contact.nx, contact.ny, 0.0, dy_total, frame.timestamp)
                    )
                    self._accum_units += delta_units
                    self._maybe_emit_delta(events, contact.nx, contact.ny, dy_total, direction, frame.timestamp)
            else:
                if abs(dy_total) > cross_thr and abs(dy_total) > abs(dx_total):
                    self._state = self.IGNORED
                    return events
                if abs(dx_total) >= axis_thr and abs(dx_total) >= abs(dy_total) * 1.1:
                    self._state = self.ACTIVE
                    self._last_nx = contact.nx
                    self._last_ny = contact.ny
                    delta_units, direction = self._scale_delta(self._edge, dx_total, dy_total)
                    self._last_direction = direction
                    events.append(
                        GestureEvent("start", self._edge, self._action, direction, contact.nx, contact.ny, 0.0, dx_total, frame.timestamp)
                    )
                    self._accum_units += delta_units
                    self._maybe_emit_delta(events, contact.nx, contact.ny, dx_total, direction, frame.timestamp)
            return events

        dx = contact.nx - self._last_nx
        dy = contact.ny - self._last_ny
        self._last_nx = contact.nx
        self._last_ny = contact.ny

        raw_delta = dy if self._edge in (EDGE_LEFT, EDGE_RIGHT) else dx
        if abs(raw_delta) < 0.0005:
            return events

        delta_units, direction = self._scale_delta(self._edge, dx, dy)
        self._last_direction = direction
        self._accum_units += delta_units
        self._maybe_emit_delta(events, contact.nx, contact.ny, raw_delta, direction, frame.timestamp)
        return events

    def _maybe_emit_delta(
        self,
        events: list[GestureEvent],
        nx: float,
        ny: float,
        raw_delta: float,
        direction: str,
        timestamp: float,
    ) -> None:
        if self._edge is None:
            return
        step = self._unit_step_threshold(self._edge)
        if abs(self._accum_units) < step:
            return
        steps_count = int(self._accum_units / step)
        emit_val = steps_count * step
        self._accum_units -= emit_val
        self._emitted_any_delta = True
        events.append(
            GestureEvent("delta", self._edge, self._action, direction, nx, ny, emit_val, raw_delta, timestamp)
        )
