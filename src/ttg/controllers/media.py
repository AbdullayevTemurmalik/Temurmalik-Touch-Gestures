"""Unified media seek controller: Browser Native Messaging bridge + MPRIS2 DBus + playerctl."""

from __future__ import annotations

import logging
import shutil
import subprocess
import time
from typing import Any, Callable

logger = logging.getLogger("ttg.media")

try:
    import dbus  # type: ignore[import-not-found]
except ImportError:
    dbus = None


def _show_kde_media_osd(seconds: float) -> None:
    qdbus = shutil.which("qdbus6") or shutil.which("qdbus")
    if not qdbus:
        return
    sec_int = int(round(seconds))
    if sec_int == 0:
        return
    icon = "media-seek-forward" if sec_int > 0 else "media-seek-backward"
    label = f"+{sec_int} s" if sec_int > 0 else f"{sec_int} s"
    try:
        subprocess.Popen(
            [
                qdbus,
                "org.kde.plasmashell",
                "/org/kde/osdService",
                "org.kde.osdService.showText",
                icon,
                label,
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError:
        pass


def format_seek_label(seconds: float) -> str:
    sec_int = int(round(seconds))
    return f"+{sec_int}s" if sec_int >= 0 else f"{sec_int}s"


class MediaController:
    """Seeks active media via Browser Extension bridge or MPRIS2 players (VLC, mpv, browsers)."""

    def __init__(self, browser_seek_callback: Callable[[float], bool] | None = None) -> None:
        self._browser_seek_cb = browser_seek_callback
        self._has_playerctl = shutil.which("playerctl") is not None
        self._bus = None
        self._last_osd_ts: float = 0.0
        if dbus is not None:
            try:
                self._bus = dbus.SessionBus()
            except Exception:
                self._bus = None

    def set_browser_callback(self, callback: Callable[[float], bool] | None) -> None:
        self._browser_seek_cb = callback

    def list_mpris_players(self) -> list[dict[str, Any]]:
        players: list[dict[str, Any]] = []
        if self._bus is None:
            return players
        try:
            dbus_obj = self._bus.get_object("org.freedesktop.DBus", "/org/freedesktop/DBus")
            dbus_iface = dbus.Interface(dbus_obj, "org.freedesktop.DBus")
            for name in dbus_iface.ListNames():
                s_name = str(name)
                if not s_name.startswith("org.mpris.MediaPlayer2.") or s_name.endswith(".playerctld"):
                    continue
                status = "Unknown"
                can_seek = True
                title = ""
                try:
                    p_obj = self._bus.get_object(s_name, "/org/mpris/MediaPlayer2")
                    props = dbus.Interface(p_obj, "org.freedesktop.DBus.Properties")
                    status = str(props.Get("org.mpris.MediaPlayer2.Player", "PlaybackStatus"))
                    try:
                        can_seek = bool(props.Get("org.mpris.MediaPlayer2.Player", "CanSeek"))
                    except Exception:
                        can_seek = True
                    try:
                        meta = props.Get("org.mpris.MediaPlayer2.Player", "Metadata")
                        title = str(meta.get("xesam:title", "")) if meta else ""
                    except Exception:
                        title = ""
                except Exception:
                    continue
                players.append(
                    {
                        "bus_name": s_name,
                        "short_name": s_name.replace("org.mpris.MediaPlayer2.", ""),
                        "status": status,
                        "can_seek": can_seek,
                        "title": title,
                    }
                )
        except Exception as exc:
            logger.warning("Failed listing MPRIS players: %s", exc)

        # Playing players first, then Paused, then others; prefer VLC/mpv/browsers if tied.
        def sort_key(item: dict[str, Any]) -> tuple[int, int, str]:
            st = item["status"]
            st_rank = 0 if st == "Playing" else (1 if st == "Paused" else 2)
            can_rank = 0 if item["can_seek"] else 1
            return (st_rank, can_rank, item["short_name"])

        players.sort(key=sort_key)
        return players

    def seek(self, delta_seconds: float, show_osd: bool = True) -> dict[str, Any]:
        """Seek forward/backward by delta_seconds. Returns result metadata."""
        if abs(delta_seconds) < 0.25:
            return {"ok": False, "target": "none", "delta_seconds": 0.0}

        # 1. Try connected MPRIS players first if one is actively Playing (e.g. VLC, mpv, Spotify).
        players = self.list_mpris_players()
        playing_mpris = [p for p in players if p["status"] == "Playing" and p["can_seek"]]

        # Prefer browser extension when a playing MPRIS player IS a browser or no MPRIS is playing.
        if self._browser_seek_cb is not None:
            is_non_browser_playing = any(
                not any(b in p["short_name"].lower() for b in ("chromium", "chrome", "firefox", "brave", "opera"))
                for p in playing_mpris
            )
            if not is_non_browser_playing:
                if self._browser_seek_cb(delta_seconds):
                    self._maybe_osd(delta_seconds, show_osd)
                    return {"ok": True, "target": "browser_extension", "delta_seconds": round(delta_seconds, 1)}

        # 2. MPRIS2 direct D-Bus Seek (microseconds)
        target_player = playing_mpris[0] if playing_mpris else (players[0] if players else None)
        if target_player and self._bus is not None:
            try:
                p_obj = self._bus.get_object(target_player["bus_name"], "/org/mpris/MediaPlayer2")
                player_iface = dbus.Interface(p_obj, "org.mpris.MediaPlayer2.Player")
                offset_us = int(round(delta_seconds * 1_000_000))
                player_iface.Seek(dbus.Int64(offset_us))
                self._maybe_osd(delta_seconds, show_osd)
                return {
                    "ok": True,
                    "target": f"mpris:{target_player['short_name']}",
                    "delta_seconds": round(delta_seconds, 1),
                    "title": target_player.get("title", ""),
                }
            except Exception as exc:
                logger.warning("MPRIS Seek failed on %s: %s", target_player["bus_name"], exc)

        # 3. playerctl CLI fallback
        if self._has_playerctl:
            sign = "+" if delta_seconds >= 0 else "-"
            amount = f"{abs(delta_seconds):.1f}{sign}"
            try:
                proc = subprocess.run(
                    ["playerctl", "position", amount],
                    capture_output=True,
                    text=True,
                    timeout=1.0,
                    check=False,
                )
                if proc.returncode == 0:
                    self._maybe_osd(delta_seconds, show_osd)
                    return {"ok": True, "target": "playerctl", "delta_seconds": round(delta_seconds, 1)}
            except (OSError, subprocess.SubprocessError) as exc:
                logger.warning("playerctl seek failed: %s", exc)

        # 4. Final fallback to browser extension even if a non-browser MPRIS failed
        if self._browser_seek_cb is not None and self._browser_seek_cb(delta_seconds):
            self._maybe_osd(delta_seconds, show_osd)
            return {"ok": True, "target": "browser_extension", "delta_seconds": round(delta_seconds, 1)}

        return {"ok": False, "target": "no_active_player", "delta_seconds": round(delta_seconds, 1)}

    def _maybe_osd(self, delta_seconds: float, show_osd: bool) -> None:
        if not show_osd:
            return
        now = time.monotonic()
        if (now - self._last_osd_ts) >= 0.08:
            _show_kde_media_osd(delta_seconds)
            self._last_osd_ts = now
