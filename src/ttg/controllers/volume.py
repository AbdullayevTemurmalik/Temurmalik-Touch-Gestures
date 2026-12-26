"""Volume controller backed by PipeWire/WirePlumber (wpctl) with pactl fallback."""

from __future__ import annotations

import logging
import re
import shutil
import subprocess
import time

logger = logging.getLogger("ttg.volume")


def _show_kde_volume_osd(percent: int, max_percent: int = 100) -> None:
    qdbus = shutil.which("qdbus6") or shutil.which("qdbus")
    if not qdbus:
        return
    try:
        subprocess.Popen(
            [
                qdbus,
                "org.kde.plasmashell",
                "/org/kde/osdService",
                "org.kde.osdService.volumeChanged",
                str(percent),
                str(max_percent),
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError:
        pass


class VolumeController:
    """Real-time smooth system audio volume controller."""

    def __init__(self) -> None:
        self._has_wpctl = shutil.which("wpctl") is not None
        self._has_pactl = shutil.which("pactl") is not None
        self.backend = "wpctl" if self._has_wpctl else ("pactl" if self._has_pactl else "none")
        self._cached_percent: float | None = None
        self._cache_ts: float = 0.0
        self._last_osd_ts: float = 0.0

    def available(self) -> bool:
        return self.backend != "none"

    def get_percent(self, use_cache: bool = False) -> int | None:
        now = time.monotonic()
        if use_cache and self._cached_percent is not None and (now - self._cache_ts) < 0.8:
            return int(round(self._cached_percent))

        val: float | None = None
        if self._has_wpctl:
            try:
                proc = subprocess.run(
                    ["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"],
                    capture_output=True,
                    text=True,
                    timeout=1.0,
                    check=False,
                )
                if proc.returncode == 0:
                    match = re.search(r"Volume:\s*([0-9]+(?:\.[0-9]+)?)", proc.stdout)
                    if match:
                        val = float(match.group(1)) * 100.0
            except (OSError, subprocess.SubprocessError) as exc:
                logger.warning("wpctl get-volume failed: %s", exc)
        elif self._has_pactl:
            try:
                proc = subprocess.run(
                    ["pactl", "get-sink-volume", "@DEFAULT_SINK@"],
                    capture_output=True,
                    text=True,
                    timeout=1.0,
                    check=False,
                )
                if proc.returncode == 0:
                    match = re.search(r"(\d+)%", proc.stdout)
                    if match:
                        val = float(match.group(1))
            except (OSError, subprocess.SubprocessError) as exc:
                logger.warning("pactl get-sink-volume failed: %s", exc)

        if val is not None:
            self._cached_percent = val
            self._cache_ts = now
            return int(round(val))
        return None

    def set_percent(self, percent: float, max_percent: int = 100, show_osd: bool = True) -> int | None:
        clamped = max(0.0, min(float(max_percent), float(percent)))
        target_int = int(round(clamped))

        ok = False
        if self._has_wpctl:
            try:
                proc = subprocess.run(
                    ["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", f"{clamped / 100.0:.3f}"],
                    capture_output=True,
                    text=True,
                    timeout=1.0,
                    check=False,
                )
                ok = proc.returncode == 0
                if not ok:
                    logger.warning("wpctl set-volume error: %s", proc.stderr.strip())
            except (OSError, subprocess.SubprocessError) as exc:
                logger.warning("wpctl set-volume exception: %s", exc)
        elif self._has_pactl:
            try:
                proc = subprocess.run(
                    ["pactl", "set-sink-volume", "@DEFAULT_SINK@", f"{target_int}%"],
                    capture_output=True,
                    text=True,
                    timeout=1.0,
                    check=False,
                )
                ok = proc.returncode == 0
            except (OSError, subprocess.SubprocessError) as exc:
                logger.warning("pactl set-sink-volume exception: %s", exc)

        if not ok:
            return None

        self._cached_percent = clamped
        self._cache_ts = time.monotonic()
        if show_osd:
            now = time.monotonic()
            if (now - self._last_osd_ts) >= 0.05:
                _show_kde_volume_osd(target_int, max_percent=max(100, max_percent))
                self._last_osd_ts = now
        return target_int

    def adjust(self, delta_percent: float, max_percent: int = 100, show_osd: bool = True) -> int | None:
        current = self.get_percent(use_cache=True)
        if current is None:
            # Fallback relative change
            if self._has_wpctl:
                sign = "+" if delta_percent >= 0 else "-"
                amt = abs(delta_percent) / 100.0
                try:
                    subprocess.run(
                        ["wpctl", "set-volume", "-l", f"{max_percent / 100.0:.2f}", "@DEFAULT_AUDIO_SINK@", f"{amt:.3f}{sign}"],
                        capture_output=True,
                        timeout=1.0,
                        check=False,
                    )
                    return self.get_percent(use_cache=False)
                except (OSError, subprocess.SubprocessError):
                    return None
            return None

        base = self._cached_percent if self._cached_percent is not None else float(current)
        return self.set_percent(base + delta_percent, max_percent=max_percent, show_osd=show_osd)

    def invalidate_cache(self) -> None:
        self._cached_percent = None
        self._cache_ts = 0.0
