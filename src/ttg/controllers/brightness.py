"""Screen brightness controller for KDE Plasma 6 Wayland with multi-backend fallbacks.

Backend priority (no root required on KDE Plasma 6):
1. org.kde.ScreenBrightness DBus (Plasma 6 native, zero subprocess latency)
2. org.kde.Solid.PowerManagement BrightnessControl DBus (Plasma 5/6 compat)
3. brightnessctl CLI (if installed)
4. ddcutil CLI (external monitors over DDC/CI, if installed)
5. Direct /sys/class/backlight/* write (if user has write permission)
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

logger = logging.getLogger("ttg.brightness")

try:
    import dbus  # type: ignore[import-not-found]
except ImportError:
    dbus = None


def _show_kde_brightness_osd(percent: int) -> None:
    qdbus = shutil.which("qdbus6") or shutil.which("qdbus")
    if not qdbus:
        return
    try:
        subprocess.Popen(
            [
                qdbus,
                "org.kde.plasmashell",
                "/org/kde/osdService",
                "org.kde.osdService.brightnessChanged",
                str(percent),
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError:
        pass


class BrightnessController:
    """Smooth backlight controller supporting internal laptop & external displays."""

    def __init__(self) -> None:
        self.backend: str = "none"
        self._bus = None
        self._plasma6_path: str | None = None
        self._plasma6_max: int = 10000
        self._legacy_iface = None
        self._legacy_max: int = 100
        self._sysfs_dir: Path | None = None
        self._sysfs_max: int = 100
        self._cached_percent: float | None = None
        self._cache_ts: float = 0.0
        self._last_osd_ts: float = 0.0
        self.detect_backend()

    def detect_backend(self) -> str:
        # 1. KDE Plasma 6 native org.kde.ScreenBrightness
        if dbus is not None:
            try:
                bus = dbus.SessionBus()
                root_obj = bus.get_object("org.kde.ScreenBrightness", "/org/kde/ScreenBrightness")
                props = dbus.Interface(root_obj, "org.freedesktop.DBus.Properties")
                names = list(props.Get("org.kde.ScreenBrightness", "DisplaysDBusNames"))
                chosen_path = None
                chosen_max = 10000
                for name in names:
                    path = f"/org/kde/ScreenBrightness/{name}"
                    d_obj = bus.get_object("org.kde.ScreenBrightness", path)
                    d_props = dbus.Interface(d_obj, "org.freedesktop.DBus.Properties")
                    is_internal = bool(d_props.Get("org.kde.ScreenBrightness.Display", "IsInternal"))
                    max_val = int(d_props.Get("org.kde.ScreenBrightness.Display", "MaxBrightness"))
                    if chosen_path is None or is_internal:
                        chosen_path = path
                        chosen_max = max(1, max_val)
                        if is_internal:
                            break
                if chosen_path:
                    self._bus = bus
                    self._plasma6_path = chosen_path
                    self._plasma6_max = chosen_max
                    self.backend = "kde_screenbrightness"
                    return self.backend
            except Exception:
                pass

            # 2. Legacy PowerDevil BrightnessControl
            try:
                bus = dbus.SessionBus()
                obj = bus.get_object(
                    "org.kde.Solid.PowerManagement",
                    "/org/kde/Solid/PowerManagement/Actions/BrightnessControl",
                )
                iface = dbus.Interface(obj, "org.kde.Solid.PowerManagement.Actions.BrightnessControl")
                max_val = int(iface.brightnessMax())
                if max_val > 0:
                    self._bus = bus
                    self._legacy_iface = iface
                    self._legacy_max = max_val
                    self.backend = "kde_powerdevil"
                    return self.backend
            except Exception:
                pass

        # 3. brightnessctl CLI
        if shutil.which("brightnessctl"):
            self.backend = "brightnessctl"
            return self.backend

        # 4. Direct writable sysfs backlight
        backlight_root = Path("/sys/class/backlight")
        if backlight_root.exists():
            for dev_dir in sorted(backlight_root.iterdir()):
                bright_file = dev_dir / "brightness"
                max_file = dev_dir / "max_brightness"
                if bright_file.exists() and max_file.exists() and os.access(bright_file, os.W_OK):
                    try:
                        self._sysfs_max = max(1, int(max_file.read_text(encoding="utf-8").strip()))
                        self._sysfs_dir = dev_dir
                        self.backend = f"sysfs:{dev_dir.name}"
                        return self.backend
                    except (OSError, ValueError):
                        pass

        # 5. ddcutil (external monitors)
        if shutil.which("ddcutil"):
            self.backend = "ddcutil"
            return self.backend

        self.backend = "none"
        return self.backend

    def available(self) -> bool:
        return self.backend != "none"

    def get_percent(self, use_cache: bool = False) -> int | None:
        now = time.monotonic()
        if use_cache and self._cached_percent is not None and (now - self._cache_ts) < 0.8:
            return int(round(self._cached_percent))

        pct: float | None = None
        if self.backend == "kde_screenbrightness" and self._bus and self._plasma6_path:
            try:
                d_obj = self._bus.get_object("org.kde.ScreenBrightness", self._plasma6_path)
                d_props = dbus.Interface(d_obj, "org.freedesktop.DBus.Properties")
                cur = int(d_props.Get("org.kde.ScreenBrightness.Display", "Brightness"))
                pct = (cur / self._plasma6_max) * 100.0
            except Exception as exc:
                logger.warning("kde_screenbrightness get failed: %s", exc)
        elif self.backend == "kde_powerdevil" and self._legacy_iface:
            try:
                cur = int(self._legacy_iface.brightness())
                pct = (cur / self._legacy_max) * 100.0
            except Exception as exc:
                logger.warning("kde_powerdevil get failed: %s", exc)
        elif self.backend == "brightnessctl":
            try:
                proc = subprocess.run(
                    ["brightnessctl", "-m"],
                    capture_output=True,
                    text=True,
                    timeout=1.0,
                    check=False,
                )
                if proc.returncode == 0:
                    match = re.search(r",(\d+)%,", proc.stdout)
                    if match:
                        pct = float(match.group(1))
            except (OSError, subprocess.SubprocessError) as exc:
                logger.warning("brightnessctl get failed: %s", exc)
        elif self.backend.startswith("sysfs:") and self._sysfs_dir:
            try:
                cur = int((self._sysfs_dir / "brightness").read_text(encoding="utf-8").strip())
                pct = (cur / self._sysfs_max) * 100.0
            except (OSError, ValueError) as exc:
                logger.warning("sysfs brightness get failed: %s", exc)
        elif self.backend == "ddcutil":
            try:
                proc = subprocess.run(
                    ["ddcutil", "getvcp", "10", "--brief"],
                    capture_output=True,
                    text=True,
                    timeout=2.0,
                    check=False,
                )
                if proc.returncode == 0:
                    parts = proc.stdout.strip().split()
                    if len(parts) >= 5:
                        cur, max_v = int(parts[3]), max(1, int(parts[4]))
                        pct = (cur / max_v) * 100.0
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                logger.warning("ddcutil get failed: %s", exc)

        if pct is not None:
            self._cached_percent = max(0.0, min(100.0, pct))
            self._cache_ts = now
            return int(round(self._cached_percent))
        return None

    def set_percent(self, percent: float, min_percent: int = 5, show_osd: bool = True) -> int | None:
        clamped = max(float(min_percent), min(100.0, float(percent)))
        target_int = int(round(clamped))
        ok = False

        if self.backend == "kde_screenbrightness" and self._bus and self._plasma6_path:
            try:
                raw_target = int(round((clamped / 100.0) * self._plasma6_max))
                d_obj = self._bus.get_object("org.kde.ScreenBrightness", self._plasma6_path)
                d_iface = dbus.Interface(d_obj, "org.kde.ScreenBrightness.Display")
                # flags=1 suppresses double OSD if PowerDevil emits its own; we show clean OSD if requested.
                d_iface.SetBrightness(dbus.Int32(raw_target), dbus.UInt32(1 if show_osd else 0))
                ok = True
            except Exception as exc:
                logger.warning("kde_screenbrightness set failed: %s", exc)
        elif self.backend == "kde_powerdevil" and self._legacy_iface:
            try:
                raw_target = int(round((clamped / 100.0) * self._legacy_max))
                if show_osd:
                    self._legacy_iface.setBrightness(dbus.Int32(raw_target))
                else:
                    self._legacy_iface.setBrightnessSilent(dbus.Int32(raw_target))
                ok = True
            except Exception as exc:
                logger.warning("kde_powerdevil set failed: %s", exc)
        elif self.backend == "brightnessctl":
            try:
                proc = subprocess.run(
                    ["brightnessctl", "set", f"{target_int}%"],
                    capture_output=True,
                    timeout=1.0,
                    check=False,
                )
                ok = proc.returncode == 0
            except (OSError, subprocess.SubprocessError) as exc:
                logger.warning("brightnessctl set failed: %s", exc)
        elif self.backend.startswith("sysfs:") and self._sysfs_dir:
            try:
                raw_target = max(1, int(round((clamped / 100.0) * self._sysfs_max)))
                (self._sysfs_dir / "brightness").write_text(f"{raw_target}\n", encoding="utf-8")
                ok = True
            except OSError as exc:
                logger.warning("sysfs brightness set failed: %s", exc)
        elif self.backend == "ddcutil":
            try:
                proc = subprocess.run(
                    ["ddcutil", "setvcp", "10", str(target_int)],
                    capture_output=True,
                    timeout=2.0,
                    check=False,
                )
                ok = proc.returncode == 0
            except (OSError, subprocess.SubprocessError) as exc:
                logger.warning("ddcutil set failed: %s", exc)

        if not ok:
            return None

        self._cached_percent = clamped
        self._cache_ts = time.monotonic()
        if show_osd and self.backend not in ("kde_powerdevil",):
            now = time.monotonic()
            if (now - self._last_osd_ts) >= 0.05:
                _show_kde_brightness_osd(target_int)
                self._last_osd_ts = now
        return target_int

    def adjust(self, delta_percent: float, min_percent: int = 5, show_osd: bool = True) -> int | None:
        current = self.get_percent(use_cache=True)
        if current is None:
            return None
        base = self._cached_percent if self._cached_percent is not None else float(current)
        return self.set_percent(base + delta_percent, min_percent=min_percent, show_osd=show_osd)

    def invalidate_cache(self) -> None:
        self._cached_percent = None
        self._cache_ts = 0.0
