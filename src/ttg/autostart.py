"""Autostart integration via XDG desktop entry and systemd --user service."""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
from pathlib import Path

from ttg.constants import (
    APP_NAME,
    AUTOSTART_DESKTOP_PATH,
    SYSTEMD_SERVICE_NAME,
    SYSTEMD_SERVICE_PATH,
)

logger = logging.getLogger("ttg.autostart")


def _project_src_dir() -> Path:
    return Path(__file__).resolve().parents[1]


def _service_exec_command() -> str:
    exe = shutil.which("ttg-service")
    if exe:
        return exe
    return f"{sys.executable} -m ttg.cli service"


def _gui_exec_command(tray_only: bool = True) -> str:
    exe = shutil.which("ttg-gui")
    flag = " --tray" if tray_only else ""
    if exe:
        return f"{exe}{flag}"
    return f"{sys.executable} -m ttg.cli gui{flag}"


def render_systemd_unit(src_dir: Path | None = None) -> str:
    src = str(src_dir or _project_src_dir())
    exec_cmd = _service_exec_command()
    return (
        "[Unit]\n"
        f"Description={APP_NAME} Background Service\n"
        "After=graphical-session.target pipewire.service\n"
        "PartOf=graphical-session.target\n"
        "\n"
        "[Service]\n"
        "Type=simple\n"
        f"Environment=PYTHONPATH={src}\n"
        "Environment=PYTHONUNBUFFERED=1\n"
        f"ExecStart={exec_cmd}\n"
        "Restart=on-failure\n"
        "RestartSec=2\n"
        "Nice=0\n"
        "\n"
        "[Install]\n"
        "WantedBy=graphical-session.target\n"
    )


def render_desktop_entry(tray_only: bool = True) -> str:
    exec_cmd = _gui_exec_command(tray_only=tray_only)
    return (
        "[Desktop Entry]\n"
        "Type=Application\n"
        f"Name={APP_NAME}\n"
        "Comment=macOS-style trackpad edge gestures for volume, brightness, and media seek\n"
        f"Exec={exec_cmd}\n"
        "Icon=input-touchpad\n"
        "Terminal=false\n"
        "Categories=Utility;Settings;HardwareSettings;\n"
        "StartupNotify=false\n"
        "X-KDE-autostart-after=panel\n"
    )


def install_systemd_service(enable: bool = True) -> bool:
    try:
        SYSTEMD_SERVICE_PATH.parent.mkdir(parents=True, exist_ok=True)
        SYSTEMD_SERVICE_PATH.write_text(render_systemd_unit(), encoding="utf-8")
        subprocess.run(["systemctl", "--user", "daemon-reload"], capture_output=True, check=False, timeout=5)
        if enable:
            subprocess.run(
                ["systemctl", "--user", "enable", SYSTEMD_SERVICE_NAME],
                capture_output=True,
                check=False,
                timeout=5,
            )
        return True
    except (OSError, subprocess.SubprocessError) as exc:
        logger.warning("Failed installing systemd service: %s", exc)
        return False


def set_autostart_enabled(enabled: bool, start_in_tray: bool = True) -> bool:
    """Enable or disable login autostart for both systemd user service and tray GUI."""
    ok = True
    try:
        if enabled:
            AUTOSTART_DESKTOP_PATH.parent.mkdir(parents=True, exist_ok=True)
            AUTOSTART_DESKTOP_PATH.write_text(render_desktop_entry(tray_only=start_in_tray), encoding="utf-8")
            os.chmod(AUTOSTART_DESKTOP_PATH, 0o644)
        elif AUTOSTART_DESKTOP_PATH.exists():
            AUTOSTART_DESKTOP_PATH.unlink()
    except OSError as exc:
        logger.warning("Failed updating desktop autostart: %s", exc)
        ok = False

    if shutil.which("systemctl"):
        try:
            if enabled:
                if not SYSTEMD_SERVICE_PATH.exists():
                    install_systemd_service(enable=True)
                else:
                    subprocess.run(
                        ["systemctl", "--user", "enable", SYSTEMD_SERVICE_NAME],
                        capture_output=True,
                        check=False,
                        timeout=5,
                    )
            else:
                subprocess.run(
                    ["systemctl", "--user", "disable", SYSTEMD_SERVICE_NAME],
                    capture_output=True,
                    check=False,
                    timeout=5,
                )
        except (OSError, subprocess.SubprocessError) as exc:
            logger.warning("Failed updating systemd autostart: %s", exc)
            ok = False
    return ok


def is_autostart_enabled() -> bool:
    if AUTOSTART_DESKTOP_PATH.exists():
        return True
    if shutil.which("systemctl"):
        try:
            proc = subprocess.run(
                ["systemctl", "--user", "is-enabled", SYSTEMD_SERVICE_NAME],
                capture_output=True,
                text=True,
                timeout=3,
                check=False,
            )
            return proc.stdout.strip() == "enabled"
        except (OSError, subprocess.SubprocessError):
            pass
    return False
