"""Shared constants, paths, and default configuration."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

APP_ID = "temurmalik-touch-gestures"
APP_NAME = "Temurmalik Touch Gestures"
VERSION = "1.0.0"

HOME_DIR = Path.home()
XDG_CONFIG_HOME = Path(os.environ.get("XDG_CONFIG_HOME", HOME_DIR / ".config"))
XDG_STATE_HOME = Path(os.environ.get("XDG_STATE_HOME", HOME_DIR / ".local" / "state"))
XDG_DATA_HOME = Path(os.environ.get("XDG_DATA_HOME", HOME_DIR / ".local" / "share"))
XDG_RUNTIME_DIR = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}"))

CONFIG_DIR = XDG_CONFIG_HOME / APP_ID
CONFIG_PATH = CONFIG_DIR / "config.json"
STATE_DIR = XDG_STATE_HOME / APP_ID
LOG_PATH = STATE_DIR / "ttg.log"
AUTOSTART_DIR = XDG_CONFIG_HOME / "autostart"
AUTOSTART_DESKTOP_PATH = AUTOSTART_DIR / f"{APP_ID}.desktop"
SYSTEMD_USER_DIR = XDG_CONFIG_HOME / "systemd" / "user"
SYSTEMD_SERVICE_NAME = f"{APP_ID}.service"
SYSTEMD_SERVICE_PATH = SYSTEMD_USER_DIR / SYSTEMD_SERVICE_NAME
IPC_SOCKET_PATH = XDG_RUNTIME_DIR / f"{APP_ID}.sock"

EDGE_RIGHT = "right"
EDGE_LEFT = "left"
EDGE_BOTTOM = "bottom"
EDGE_TOP = "top"
ALL_EDGES = (EDGE_RIGHT, EDGE_LEFT, EDGE_BOTTOM, EDGE_TOP)

MEDIA_SEEK_INTERVALS = (5, 10, 15, 30)

DEFAULT_SETTINGS: dict[str, Any] = {
    "enabled": True,
    "theme": "dark",
    "activation_mode": "edge_slide",  # "edge_slide" (instant slide) | "double_tap" (2x tap & slide)
    "double_tap_window_ms": 650,      # max ms between 1st tap lift and 2nd touch
    "edges": {
        EDGE_RIGHT: {"enabled": True, "action": "volume"},
        EDGE_LEFT: {"enabled": True, "action": "brightness"},
        EDGE_BOTTOM: {"enabled": True, "action": "media_seek"},
        EDGE_TOP: {"enabled": False, "action": "custom"},
    },
    "sensitivity": 5,          # 1 (narrowest edge) .. 10 (widest edge)
    "gesture_speed": 1.0,      # 0.5 .. 2.5 multiplier
    "media_seek_interval": 10, # seconds: 5, 10, 15, 30
    "volume_step": 5,          # percent per step: 1 .. 15
    "volume_max": 100,         # cap max volume at 100%
    "brightness_step": 5,      # percent per step: 1 .. 15
    "brightness_min": 5,       # avoid accidental pitch-black screen
    "show_osd": True,
    "device_path": "auto",     # "auto" or "/dev/input/eventX"
    "device_name": "",
    "natural_edge_direction": False,  # False = slide up raises volume/brightness
    "palm_rejection": True,
    "min_touch_pressure_ignore": 0,   # 0 = auto / disabled if hardware doesn't report
    "max_touch_major": 0,             # 0 = disabled unless set
    "autostart": True,
    "start_in_tray": True,
    "test_mode": False,
}
