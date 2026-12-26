"""User-space settings manager with validation and atomic writes."""

from __future__ import annotations

import copy
import json
import os
import tempfile
from pathlib import Path
from typing import Any

from ttg.constants import (
    ALL_EDGES,
    CONFIG_PATH,
    DEFAULT_SETTINGS,
    MEDIA_SEEK_INTERVALS,
)


def _clamp_int(value: Any, low: int, high: int, fallback: int) -> int:
    try:
        num = int(round(float(value)))
    except (TypeError, ValueError):
        return fallback
    return max(low, min(high, num))


def _clamp_float(value: Any, low: float, high: float, fallback: float) -> float:
    try:
        num = float(value)
    except (TypeError, ValueError):
        return fallback
    return max(low, min(high, round(num, 2)))


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = copy.deepcopy(base)
    for key, val in override.items():
        if key in merged and isinstance(merged[key], dict) and isinstance(val, dict):
            merged[key] = _deep_merge(merged[key], val)
        elif key in merged:
            merged[key] = copy.deepcopy(val)
    return merged


def sanitize_settings(raw: dict[str, Any]) -> dict[str, Any]:
    """Validate and normalize settings dict without mutating input."""
    data = _deep_merge(DEFAULT_SETTINGS, raw if isinstance(raw, dict) else {})
    data["enabled"] = bool(data["enabled"])
    data["theme"] = data["theme"] if data["theme"] in ("dark", "light") else "dark"
    data["activation_mode"] = (
        data["activation_mode"]
        if data.get("activation_mode") in ("double_tap", "edge_slide")
        else DEFAULT_SETTINGS["activation_mode"]
    )
    data["double_tap_window_ms"] = _clamp_int(
        data.get("double_tap_window_ms"), 250, 1000, DEFAULT_SETTINGS["double_tap_window_ms"]
    )
    data["sensitivity"] = _clamp_int(data["sensitivity"], 1, 10, DEFAULT_SETTINGS["sensitivity"])
    data["gesture_speed"] = _clamp_float(data["gesture_speed"], 0.5, 2.5, DEFAULT_SETTINGS["gesture_speed"])

    interval = _clamp_int(data["media_seek_interval"], 5, 30, DEFAULT_SETTINGS["media_seek_interval"])
    data["media_seek_interval"] = min(MEDIA_SEEK_INTERVALS, key=lambda x: abs(x - interval))

    data["volume_step"] = _clamp_int(data["volume_step"], 1, 15, DEFAULT_SETTINGS["volume_step"])
    data["volume_max"] = _clamp_int(data["volume_max"], 50, 150, DEFAULT_SETTINGS["volume_max"])
    data["brightness_step"] = _clamp_int(data["brightness_step"], 1, 15, DEFAULT_SETTINGS["brightness_step"])
    data["brightness_min"] = _clamp_int(data["brightness_min"], 1, 30, DEFAULT_SETTINGS["brightness_min"])
    data["show_osd"] = bool(data["show_osd"])
    data["natural_edge_direction"] = bool(data["natural_edge_direction"])
    data["palm_rejection"] = bool(data["palm_rejection"])
    data["autostart"] = bool(data["autostart"])
    data["start_in_tray"] = bool(data["start_in_tray"])
    data["test_mode"] = bool(data["test_mode"])
    data["device_path"] = str(data["device_path"] or "auto")
    data["device_name"] = str(data["device_name"] or "")
    data["min_touch_pressure_ignore"] = _clamp_int(data["min_touch_pressure_ignore"], 0, 255, 0)
    data["max_touch_major"] = _clamp_int(data["max_touch_major"], 0, 4096, 0)

    clean_edges: dict[str, dict[str, Any]] = {}
    for edge in ALL_EDGES:
        edge_cfg = data["edges"].get(edge, {}) if isinstance(data.get("edges"), dict) else {}
        default_edge = DEFAULT_SETTINGS["edges"][edge]
        clean_edges[edge] = {
            "enabled": bool(edge_cfg.get("enabled", default_edge["enabled"])),
            "action": str(edge_cfg.get("action", default_edge["action"])),
        }
    data["edges"] = clean_edges
    return data


class SettingsManager:
    """Manages loading, updating, saving, and resetting JSON config."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or CONFIG_PATH
        self._data: dict[str, Any] = copy.deepcopy(DEFAULT_SETTINGS)
        self._mtime: float = 0.0
        self.load()

    def load(self) -> dict[str, Any]:
        if not self.path.exists():
            self._data = copy.deepcopy(DEFAULT_SETTINGS)
            self._mtime = 0.0
            return self.get_all()
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            self._data = sanitize_settings(raw)
            self._mtime = self.path.stat().st_mtime
        except (OSError, json.JSONDecodeError):
            self._data = copy.deepcopy(DEFAULT_SETTINGS)
        return self.get_all()

    def reload_if_changed(self) -> bool:
        """Reload config only if file mtime changed (no polling overhead)."""
        try:
            mtime = self.path.stat().st_mtime
        except OSError:
            return False
        if mtime != self._mtime:
            self.load()
            return True
        return False

    def save(self, new_settings: dict[str, Any] | None = None) -> dict[str, Any]:
        if new_settings is not None:
            self._data = sanitize_settings(new_settings)
        else:
            self._data = sanitize_settings(self._data)

        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(self._data, indent=2, ensure_ascii=False) + "\n"
        fd, tmp_name = tempfile.mkstemp(dir=str(self.path.parent), prefix=".config_", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as tmp_file:
                tmp_file.write(payload)
                tmp_file.flush()
                os.fsync(tmp_file.fileno())
            os.replace(tmp_name, self.path)
            self._mtime = self.path.stat().st_mtime
        finally:
            if os.path.exists(tmp_name):
                try:
                    os.unlink(tmp_name)
                except OSError:
                    pass
        return self.get_all()

    def get_all(self) -> dict[str, Any]:
        return copy.deepcopy(self._data)

    def get(self, key: str, default: Any = None) -> Any:
        return copy.deepcopy(self._data.get(key, default))

    def update(self, patch: dict[str, Any], save: bool = True) -> dict[str, Any]:
        merged = _deep_merge(self._data, patch)
        if save:
            return self.save(merged)
        self._data = sanitize_settings(merged)
        return self.get_all()

    def reset_defaults(self, save: bool = True) -> dict[str, Any]:
        defaults = copy.deepcopy(DEFAULT_SETTINGS)
        if save:
            return self.save(defaults)
        self._data = defaults
        return self.get_all()
