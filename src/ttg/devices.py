"""Touchpad device discovery and capability inspection (pure stdlib)."""

from __future__ import annotations

import fcntl
import os
import re
import struct
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

# Linux ioctl macros for x86_64/arm64 (standard asm-generic/ioctl.h)
_IOC_NRBITS = 8
_IOC_TYPEBITS = 8
_IOC_SIZEBITS = 14
_IOC_NRSHIFT = 0
_IOC_TYPESHIFT = _IOC_NRSHIFT + _IOC_NRBITS
_IOC_SIZESHIFT = _IOC_TYPESHIFT + _IOC_TYPEBITS
_IOC_DIRSHIFT = _IOC_SIZESHIFT + _IOC_SIZEBITS
_IOC_READ = 2

ABS_X = 0x00
ABS_Y = 0x01
ABS_MT_SLOT = 0x2F
ABS_MT_POSITION_X = 0x35
ABS_MT_POSITION_Y = 0x36
ABS_MT_TRACKING_ID = 0x39

_ABSINFO_STRUCT = struct.Struct("6i")  # value, minimum, maximum, fuzz, flat, resolution


def _ior(ioc_type: str, nr: int, size: int) -> int:
    return (
        (_IOC_READ << _IOC_DIRSHIFT)
        | (ord(ioc_type) << _IOC_TYPESHIFT)
        | (nr << _IOC_NRSHIFT)
        | (size << _IOC_SIZESHIFT)
    )


def eviocgabs(abs_code: int) -> int:
    return _ior("E", 0x40 + abs_code, _ABSINFO_STRUCT.size)


@dataclass(frozen=True)
class AxisBounds:
    minimum: int
    maximum: int
    resolution: int = 0

    @property
    def span(self) -> int:
        return max(1, self.maximum - self.minimum)


@dataclass(frozen=True)
class TouchpadDevice:
    name: str
    event_path: str
    sysfs_path: str
    vendor: str
    product: str
    width_mm: float
    height_mm: float
    readable: bool
    supports_mt: bool
    is_touchpad: bool

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _has_bit(hex_mask: str, bit: int) -> bool:
    """Parse Linux /proc/bus/input/devices multi-word hex bitmask."""
    words = hex_mask.strip().split()
    if not words:
        return False
    # Kernel prints most-significant 64-bit word first on 64-bit Linux.
    word_bits = 64 if struct.calcsize("P") == 8 else 32
    word_idx = bit // word_bits
    bit_idx = bit % word_bits
    if word_idx >= len(words):
        return False
    try:
        word_val = int(words[len(words) - 1 - word_idx], 16)
    except ValueError:
        return False
    return bool(word_val & (1 << bit_idx))


def _query_udev_dimensions(event_path: str) -> tuple[float, float, bool]:
    """Read physical dimensions and ID_INPUT_TOUCHPAD tag from udevadm."""
    width_mm = 0.0
    height_mm = 0.0
    is_touchpad = False
    try:
        proc = subprocess.run(
            ["udevadm", "info", "--query=property", f"--name={event_path}"],
            capture_output=True,
            text=True,
            timeout=2.0,
            check=False,
        )
        if proc.returncode == 0:
            for line in proc.stdout.splitlines():
                if line == "ID_INPUT_TOUCHPAD=1":
                    is_touchpad = True
                elif line.startswith("ID_INPUT_WIDTH_MM="):
                    try:
                        width_mm = float(line.split("=", 1)[1].strip())
                    except ValueError:
                        pass
                elif line.startswith("ID_INPUT_HEIGHT_MM="):
                    try:
                        height_mm = float(line.split("=", 1)[1].strip())
                    except ValueError:
                        pass
    except (OSError, subprocess.SubprocessError):
        pass
    return width_mm, height_mm, is_touchpad


def read_axis_bounds(fd: int, width_mm: float = 0.0, height_mm: float = 0.0) -> tuple[AxisBounds, AxisBounds, bool]:
    """Query X/Y absolute axis bounds using EVIOCGABS (prefers MT axes)."""
    supports_mt = False
    try:
        raw_x = fcntl.ioctl(fd, eviocgabs(ABS_MT_POSITION_X), bytes(_ABSINFO_STRUCT.size))
        raw_y = fcntl.ioctl(fd, eviocgabs(ABS_MT_POSITION_Y), bytes(_ABSINFO_STRUCT.size))
        _, min_x, max_x, _, _, res_x = _ABSINFO_STRUCT.unpack(raw_x)
        _, min_y, max_y, _, _, res_y = _ABSINFO_STRUCT.unpack(raw_y)
        if max_x > min_x and max_y > min_y:
            supports_mt = True
            return (
                AxisBounds(min_x, max_x, res_x),
                AxisBounds(min_y, max_y, res_y),
                supports_mt,
            )
    except OSError:
        pass

    raw_x = fcntl.ioctl(fd, eviocgabs(ABS_X), bytes(_ABSINFO_STRUCT.size))
    raw_y = fcntl.ioctl(fd, eviocgabs(ABS_Y), bytes(_ABSINFO_STRUCT.size))
    _, min_x, max_x, _, _, res_x = _ABSINFO_STRUCT.unpack(raw_x)
    _, min_y, max_y, _, _, res_y = _ABSINFO_STRUCT.unpack(raw_y)

    if res_x <= 0 and width_mm > 0 and max_x > min_x:
        res_x = int(round((max_x - min_x) / width_mm))
    if res_y <= 0 and height_mm > 0 and max_y > min_y:
        res_y = int(round((max_y - min_y) / height_mm))

    return AxisBounds(min_x, max_x, res_x), AxisBounds(min_y, max_y, res_y), supports_mt


def list_touchpads(proc_devices_path: Path = Path("/proc/bus/input/devices")) -> list[TouchpadDevice]:
    """Discover all touchpad input devices from /proc/bus/input/devices + udev."""
    if not proc_devices_path.exists():
        return []

    raw_text = proc_devices_path.read_text(encoding="utf-8", errors="replace")
    devices: list[TouchpadDevice] = []

    for block in raw_text.strip().split("\n\n"):
        name = ""
        vendor = ""
        product = ""
        sysfs = ""
        handlers = ""
        abs_mask = ""
        ev_mask = ""

        for line in block.splitlines():
            if line.startswith("I:"):
                vm = re.search(r"Vendor=([0-9a-fA-F]+)", line)
                pm = re.search(r"Product=([0-9a-fA-F]+)", line)
                vendor = vm.group(1) if vm else ""
                product = pm.group(1) if pm else ""
            elif line.startswith("N: Name="):
                name = line.split("=", 1)[1].strip().strip('"')
            elif line.startswith("S: Sysfs="):
                sysfs = line.split("=", 1)[1].strip()
            elif line.startswith("H: Handlers="):
                handlers = line.split("=", 1)[1].strip()
            elif line.startswith("B: ABS="):
                abs_mask = line.split("=", 1)[1].strip()
            elif line.startswith("B: EV="):
                ev_mask = line.split("=", 1)[1].strip()

        ev_match = re.search(r"\b(event\d+)\b", handlers)
        if not ev_match:
            continue

        event_path = f"/dev/input/{ev_match.group(1)}"
        has_abs = _has_bit(ev_mask, 0x03)
        supports_mt = _has_bit(abs_mask, ABS_MT_POSITION_X) and _has_bit(abs_mask, ABS_MT_POSITION_Y)
        name_lower = name.lower()
        looks_like_touchpad = any(tok in name_lower for tok in ("touchpad", "trackpad", "synaptics", "clickpad"))

        # Exclude companion mouse devices on the same I2C controller
        if "mouse" in name_lower and not looks_like_touchpad:
            continue

        if not (has_abs and (looks_like_touchpad or supports_mt)):
            continue

        width_mm, height_mm, udev_is_touchpad = _query_udev_dimensions(event_path)
        is_tp = udev_is_touchpad or looks_like_touchpad
        if not is_tp:
            continue

        readable = os.access(event_path, os.R_OK)
        devices.append(
            TouchpadDevice(
                name=name or event_path,
                event_path=event_path,
                sysfs_path=sysfs,
                vendor=vendor,
                product=product,
                width_mm=width_mm or 110.0,
                height_mm=height_mm or 70.0,
                readable=readable,
                supports_mt=supports_mt,
                is_touchpad=is_tp,
            )
        )

    devices.sort(key=lambda d: (not d.supports_mt, not d.readable, d.event_path))
    return devices


def select_touchpad(preferred_path: str = "auto", preferred_name: str = "") -> TouchpadDevice | None:
    """Choose the best touchpad matching user preference."""
    touchpads = list_touchpads()
    if not touchpads:
        return None

    if preferred_path and preferred_path != "auto":
        for dev in touchpads:
            if dev.event_path == preferred_path:
                return dev

    if preferred_name:
        for dev in touchpads:
            if dev.name == preferred_name:
                return dev

    return touchpads[0]
