"""Passive, read-only Linux evdev multi-touch Type B event decoder.

CRITICAL SAFETY:
- Opens /dev/input/eventX strictly with os.O_RDONLY | os.O_NONBLOCK.
- NEVER calls EVIOCGRAB, so Wayland/KWin cursor movement, clicks, and
  native multi-finger gestures continue working unimpeded even if this
  service crashes.
"""

from __future__ import annotations

import errno
import os
import struct
from dataclasses import dataclass, field
from typing import Iterator

from ttg.devices import (
    ABS_MT_POSITION_X,
    ABS_MT_POSITION_Y,
    ABS_MT_SLOT,
    ABS_MT_TRACKING_ID,
    ABS_X,
    ABS_Y,
    AxisBounds,
    read_axis_bounds,
)

# Linux 64-bit struct input_event: (tv_sec, tv_usec, type, code, value)
INPUT_EVENT_STRUCT = struct.Struct("llHHi")
INPUT_EVENT_SIZE = INPUT_EVENT_STRUCT.size

EV_SYN = 0x00
EV_KEY = 0x01
EV_ABS = 0x03

SYN_REPORT = 0x00
SYN_DROPPED = 0x03

ABS_MT_TOUCH_MAJOR = 0x30
ABS_MT_PRESSURE = 0x3A

BTN_LEFT = 0x110
BTN_RIGHT = 0x111
BTN_MIDDLE = 0x112
BTN_TOUCH = 0x14A
BTN_TOOL_FINGER = 0x145
BTN_TOOL_QUINTTAP = 0x148
BTN_TOOL_DOUBLETAP = 0x14D
BTN_TOOL_TRIPLETAP = 0x14E
BTN_TOOL_QUADTAP = 0x14F


@dataclass
class SlotState:
    tracking_id: int = -1
    x: int = 0
    y: int = 0
    touch_major: int = 0
    pressure: int = 0

    @property
    def active(self) -> bool:
        return self.tracking_id >= 0


@dataclass(frozen=True)
class TouchContact:
    tracking_id: int
    slot: int
    nx: float  # normalized 0.0 .. 1.0 (left -> right)
    ny: float  # normalized 0.0 .. 1.0 (top -> bottom)
    touch_major: int = 0
    pressure: int = 0


@dataclass(frozen=True)
class TouchFrame:
    timestamp: float
    contacts: tuple[TouchContact, ...]
    active_finger_count: int
    button_pressed: bool
    dropped: bool = False


@dataclass
class TouchProtocolDecoder:
    """Stateful decoder turning raw (sec, usec, type, code, value) events into TouchFrames."""

    bounds_x: AxisBounds
    bounds_y: AxisBounds
    supports_mt: bool = True
    _current_slot: int = 0
    _slots: dict[int, SlotState] = field(default_factory=dict)
    _fallback_slot: SlotState = field(default_factory=SlotState)
    _fallback_touch: bool = False
    _btn_left: bool = False
    _btn_right: bool = False
    _btn_middle: bool = False
    _tool_counts: set[int] = field(default_factory=set)
    _dropped: bool = False

    def _norm_x(self, raw_x: int) -> float:
        return max(0.0, min(1.0, (raw_x - self.bounds_x.minimum) / self.bounds_x.span))

    def _norm_y(self, raw_y: int) -> float:
        return max(0.0, min(1.0, (raw_y - self.bounds_y.minimum) / self.bounds_y.span))

    def _slot(self, index: int) -> SlotState:
        slot = self._slots.get(index)
        if slot is None:
            slot = SlotState()
            self._slots[index] = slot
        return slot

    def feed_event(self, ev_sec: int, ev_usec: int, ev_type: int, code: int, value: int) -> TouchFrame | None:
        timestamp = ev_sec + ev_usec / 1_000_000.0

        if ev_type == EV_ABS:
            if self.supports_mt:
                if code == ABS_MT_SLOT:
                    self._current_slot = max(0, value)
                elif code == ABS_MT_TRACKING_ID:
                    slot = self._slot(self._current_slot)
                    slot.tracking_id = value
                elif code == ABS_MT_POSITION_X:
                    self._slot(self._current_slot).x = value
                elif code == ABS_MT_POSITION_Y:
                    self._slot(self._current_slot).y = value
                elif code == ABS_MT_TOUCH_MAJOR:
                    self._slot(self._current_slot).touch_major = value
                elif code == ABS_MT_PRESSURE:
                    self._slot(self._current_slot).pressure = value
            else:
                if code == ABS_X:
                    self._fallback_slot.x = value
                elif code == ABS_Y:
                    self._fallback_slot.y = value
                elif code == ABS_MT_PRESSURE:
                    self._fallback_slot.pressure = value
            return None

        if ev_type == EV_KEY:
            if code == BTN_LEFT:
                self._btn_left = value != 0
            elif code == BTN_RIGHT:
                self._btn_right = value != 0
            elif code == BTN_MIDDLE:
                self._btn_middle = value != 0
            elif code == BTN_TOUCH:
                self._fallback_touch = value != 0
                if not self.supports_mt:
                    self._fallback_slot.tracking_id = 1 if self._fallback_touch else -1
            elif code in (BTN_TOOL_FINGER, BTN_TOOL_DOUBLETAP, BTN_TOOL_TRIPLETAP, BTN_TOOL_QUADTAP, BTN_TOOL_QUINTTAP):
                if value != 0:
                    self._tool_counts.add(code)
                else:
                    self._tool_counts.discard(code)
            return None

        if ev_type == EV_SYN:
            if code == SYN_DROPPED:
                self._dropped = True
                return None
            if code == SYN_REPORT:
                frame = self._build_frame(timestamp)
                self._dropped = False
                return frame

        return None

    def _build_frame(self, timestamp: float) -> TouchFrame:
        contacts: list[TouchContact] = []
        if self.supports_mt:
            for slot_idx in sorted(self._slots):
                slot = self._slots[slot_idx]
                if slot.active:
                    contacts.append(
                        TouchContact(
                            tracking_id=slot.tracking_id,
                            slot=slot_idx,
                            nx=self._norm_x(slot.x),
                            ny=self._norm_y(slot.y),
                            touch_major=slot.touch_major,
                            pressure=slot.pressure,
                        )
                    )
        elif self._fallback_slot.active:
            contacts.append(
                TouchContact(
                    tracking_id=self._fallback_slot.tracking_id,
                    slot=0,
                    nx=self._norm_x(self._fallback_slot.x),
                    ny=self._norm_y(self._fallback_slot.y),
                    touch_major=self._fallback_slot.touch_major,
                    pressure=self._fallback_slot.pressure,
                )
            )

        tool_finger_hint = 0
        if BTN_TOOL_QUINTTAP in self._tool_counts:
            tool_finger_hint = 5
        elif BTN_TOOL_QUADTAP in self._tool_counts:
            tool_finger_hint = 4
        elif BTN_TOOL_TRIPLETAP in self._tool_counts:
            tool_finger_hint = 3
        elif BTN_TOOL_DOUBLETAP in self._tool_counts:
            tool_finger_hint = 2
        elif BTN_TOOL_FINGER in self._tool_counts:
            tool_finger_hint = 1

        return TouchFrame(
            timestamp=timestamp,
            contacts=tuple(contacts),
            active_finger_count=max(len(contacts), tool_finger_hint),
            button_pressed=(self._btn_left or self._btn_right or self._btn_middle),
            dropped=self._dropped,
        )

    def decode_bytes(self, data: bytes) -> Iterator[TouchFrame]:
        """Yield TouchFrames from raw evdev byte chunks."""
        usable = len(data) - (len(data) % INPUT_EVENT_SIZE)
        for offset in range(0, usable, INPUT_EVENT_SIZE):
            ev_sec, ev_usec, ev_type, code, value = INPUT_EVENT_STRUCT.unpack_from(data, offset)
            frame = self.feed_event(ev_sec, ev_usec, ev_type, code, value)
            if frame is not None:
                yield frame


class EvdevTouchpadReader:
    """Event-driven, read-only touchpad reader backed by an OS file descriptor."""

    def __init__(self, device_path: str, width_mm: float = 110.0, height_mm: float = 70.0) -> None:
        self.device_path = device_path
        self.width_mm = width_mm
        self.height_mm = height_mm
        self.fd: int | None = None
        self.decoder: TouchProtocolDecoder | None = None
        self.bounds_x: AxisBounds | None = None
        self.bounds_y: AxisBounds | None = None
        self.supports_mt: bool = False
        self._remainder = b""

    def open(self) -> None:
        if self.fd is not None:
            return
        fd = os.open(self.device_path, os.O_RDONLY | os.O_NONBLOCK)
        try:
            bounds_x, bounds_y, supports_mt = read_axis_bounds(fd, self.width_mm, self.height_mm)
        except Exception:
            os.close(fd)
            raise
        self.fd = fd
        self.bounds_x = bounds_x
        self.bounds_y = bounds_y
        self.supports_mt = supports_mt
        self.decoder = TouchProtocolDecoder(bounds_x=bounds_x, bounds_y=bounds_y, supports_mt=supports_mt)
        self._remainder = b""

    def read_frames(self) -> list[TouchFrame]:
        """Drain all currently queued events without blocking."""
        if self.fd is None or self.decoder is None:
            return []

        frames: list[TouchFrame] = []
        while True:
            try:
                chunk = os.read(self.fd, INPUT_EVENT_SIZE * 64)
            except OSError as exc:
                if exc.errno in (errno.EAGAIN, errno.EWOULDBLOCK):
                    break
                raise
            if not chunk:
                break

            buf = self._remainder + chunk
            usable = len(buf) - (len(buf) % INPUT_EVENT_SIZE)
            self._remainder = buf[usable:]
            if usable:
                frames.extend(self.decoder.decode_bytes(buf[:usable]))
        return frames

    def close(self) -> None:
        if self.fd is not None:
            try:
                os.close(self.fd)
            except OSError:
                pass
            self.fd = None
        self.decoder = None
        self._remainder = b""
