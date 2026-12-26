"""Headless event-driven background service (0% CPU idle via epoll/selectors)."""

from __future__ import annotations

import errno
import logging
import os
import selectors
import signal
import time
from typing import Any

from ttg.constants import EDGE_BOTTOM, EDGE_LEFT, EDGE_RIGHT, EDGE_TOP, IPC_SOCKET_PATH
from ttg.controllers import BrightnessController, MediaController, VolumeController
from ttg.devices import TouchpadDevice, list_touchpads, select_touchpad
from ttg.evdev_reader import EvdevTouchpadReader
from ttg.gesture_engine import EdgeGestureEngine, GestureEvent
from ttg.ipc import IPCServer
from ttg.logger import setup_logger
from ttg.settings import SettingsManager

logger = logging.getLogger("ttg.service")


class GestureService:
    """Monitors touchpad passively and executes volume/brightness/media gestures."""

    def __init__(self, settings_manager: SettingsManager | None = None) -> None:
        setup_logger("ttg")
        self.settings_mgr = settings_manager or SettingsManager()
        self.settings = self.settings_mgr.get_all()
        self.volume = VolumeController()
        self.brightness = BrightnessController()
        self.ipc = IPCServer(IPC_SOCKET_PATH)
        self.media = MediaController(browser_seek_callback=self._send_browser_seek)

        self.selector = selectors.DefaultSelector()
        self.reader: EvdevTouchpadReader | None = None
        self.device: TouchpadDevice | None = None
        self.engine = EdgeGestureEngine(self.settings)

        self.running = False
        self.device_state = "initializing"  # ready | permission_denied | no_device | disconnected | error
        self.last_error = ""
        self._next_reconnect_at = 0.0
        self._reconnect_delay = 1.0
        self._last_sample_broadcast = 0.0
        self._last_action_values: dict[str, Any] = {
            "volume": None,
            "brightness": None,
            "media_seek": None,
        }

    def _send_browser_seek(self, delta_seconds: float) -> bool:
        if not self.ipc.has_browser_clients():
            return False
        payload = {
            "type": "browser_command",
            "command": "seek",
            "delta_seconds": round(float(delta_seconds), 2),
        }
        self.ipc.broadcast(payload, target_fds=set(self.ipc.browser_clients))
        return self.ipc.has_browser_clients()

    def _status_payload(self) -> dict[str, Any]:
        return {
            "type": "status",
            "running": self.running,
            "enabled": bool(self.settings.get("enabled", True)),
            "test_mode": bool(self.settings.get("test_mode", False)),
            "device_state": self.device_state,
            "last_error": self.last_error,
            "device": self.device.to_dict() if self.device else None,
            "volume_backend": self.volume.backend,
            "volume_percent": self.volume.get_percent(use_cache=True),
            "brightness_backend": self.brightness.backend,
            "brightness_percent": self.brightness.get_percent(use_cache=True),
            "mpris_players": self.media.list_mpris_players(),
            "browser_clients": len(self.ipc.browser_clients),
            "settings": self.settings,
            "last_values": self._last_action_values,
        }

    def _broadcast_status(self) -> None:
        if self.ipc.has_subscribers():
            self.ipc.broadcast(self._status_payload())

    def _close_reader(self) -> None:
        if self.reader is not None:
            if self.reader.fd is not None:
                try:
                    self.selector.unregister(self.reader.fd)
                except (KeyError, ValueError, OSError):
                    pass
            self.reader.close()
            self.reader = None

    def _try_open_device(self) -> bool:
        self._close_reader()
        preferred_path = str(self.settings.get("device_path", "auto"))
        preferred_name = str(self.settings.get("device_name", ""))
        device = select_touchpad(preferred_path=preferred_path, preferred_name=preferred_name)
        self.device = device

        if device is None:
            self.device_state = "no_device"
            self.last_error = "No touchpad device detected."
            self._schedule_reconnect(5.0)
            self._broadcast_status()
            return False

        if not os.access(device.event_path, os.R_OK):
            self.device_state = "permission_denied"
            self.last_error = (
                f"Read permission denied for {device.event_path} ({device.name}). "
                "Apply the read-only udev rule (install.sh --setup-udev) to enable live gestures."
            )
            logger.warning(self.last_error)
            self._schedule_reconnect(5.0)
            self._broadcast_status()
            return False

        reader = EvdevTouchpadReader(device.event_path, device.width_mm, device.height_mm)
        try:
            reader.open()
        except PermissionError:
            self.device_state = "permission_denied"
            self.last_error = f"Permission denied opening {device.event_path}."
            logger.warning(self.last_error)
            self._schedule_reconnect(5.0)
            self._broadcast_status()
            return False
        except OSError as exc:
            self.device_state = "error"
            self.last_error = f"Failed opening {device.event_path}: {exc}"
            logger.error(self.last_error)
            self._schedule_reconnect(3.0)
            self._broadcast_status()
            return False

        self.reader = reader
        self.engine = EdgeGestureEngine(self.settings, width_mm=device.width_mm, height_mm=device.height_mm)
        self.selector.register(reader.fd, selectors.EVENT_READ, data="touchpad")
        self.device_state = "ready"
        self.last_error = ""
        self._reconnect_delay = 1.0
        self._next_reconnect_at = 0.0
        logger.info(
            "Listening passively on %s (%s, %.0fx%.0fmm, MT=%s, X=%s..%s, Y=%s..%s)",
            device.event_path,
            device.name,
            device.width_mm,
            device.height_mm,
            reader.supports_mt,
            reader.bounds_x.minimum if reader.bounds_x else "?",
            reader.bounds_x.maximum if reader.bounds_x else "?",
            reader.bounds_y.minimum if reader.bounds_y else "?",
            reader.bounds_y.maximum if reader.bounds_y else "?",
        )
        self._broadcast_status()
        return True

    def _schedule_reconnect(self, delay: float | None = None) -> None:
        wait = delay if delay is not None else min(10.0, self._reconnect_delay)
        self._next_reconnect_at = time.monotonic() + wait
        if delay is None:
            self._reconnect_delay = min(10.0, self._reconnect_delay * 1.5)

    def _handle_gesture_event(self, event: GestureEvent) -> None:
        now = time.monotonic()
        test_mode = bool(self.settings.get("test_mode", False))
        show_osd = bool(self.settings.get("show_osd", True)) and not test_mode

        if event.kind == "sample":
            if not self.ipc.has_subscribers() or (now - self._last_sample_broadcast) < 0.025:
                return
            self._last_sample_broadcast = now
            self.ipc.broadcast({"type": "gesture_event", "event": event.to_dict(), "test_mode": test_mode})
            return

        if event.kind == "armed":
            logger.info("Gesture ARMED on %s edge at (%.2f, %.2f)", event.edge, event.nx, event.ny)
        elif event.kind == "start":
            logger.info("Gesture START on %s edge (%s)", event.edge, event.direction)
            if event.edge == EDGE_RIGHT:
                self.volume.invalidate_cache()
            elif event.edge == EDGE_LEFT:
                self.brightness.invalidate_cache()
        elif event.kind == "end":
            logger.info("Gesture END on %s edge", event.edge)
        elif event.kind == "cancel":
            logger.info("Gesture CANCEL on %s edge", event.edge)

        result_info: dict[str, Any] = {}
        if event.kind == "delta":
            if event.edge == EDGE_RIGHT:
                if test_mode:
                    result_info = {"simulated": True, "label": f"Volume {event.delta_steps:+.0f}%"}
                else:
                    new_vol = self.volume.adjust(
                        event.delta_steps,
                        max_percent=int(self.settings.get("volume_max", 100)),
                        show_osd=show_osd,
                    )
                    if new_vol is not None:
                        self._last_action_values["volume"] = new_vol
                        result_info = {"value": new_vol, "label": f"{new_vol}%"}
                        logger.info("Volume adjusted (%+.1f%%) -> %d%%", event.delta_steps, new_vol)
            elif event.edge == EDGE_LEFT:
                if test_mode:
                    result_info = {"simulated": True, "label": f"Brightness {event.delta_steps:+.0f}%"}
                else:
                    new_bri = self.brightness.adjust(
                        event.delta_steps,
                        min_percent=int(self.settings.get("brightness_min", 5)),
                        show_osd=show_osd,
                    )
                    if new_bri is not None:
                        self._last_action_values["brightness"] = new_bri
                        result_info = {"value": new_bri, "label": f"{new_bri}%"}
                        logger.info("Brightness adjusted (%+.1f%%) -> %d%%", event.delta_steps, new_bri)
            elif event.edge == EDGE_BOTTOM:
                if test_mode:
                    result_info = {"simulated": True, "label": f"Seek {event.delta_steps:+.0f}s"}
                else:
                    res = self.media.seek(event.delta_steps, show_osd=show_osd)
                    self._last_action_values["media_seek"] = res
                    sec_i = int(round(event.delta_steps))
                    result_info = {**res, "label": f"{sec_i:+d}s"}
                    logger.info("Media seek (%+ds) -> %s", sec_i, res.get("target"))
            elif event.edge == EDGE_TOP:
                result_info = {"label": "Custom (reserved)"}

        if self.ipc.has_subscribers():
            self.ipc.broadcast(
                {
                    "type": "gesture_event",
                    "event": event.to_dict(),
                    "result": result_info,
                    "test_mode": test_mode,
                }
            )

    def _apply_settings(self, new_settings: dict[str, Any], persist: bool = True) -> None:
        old_device_path = self.settings.get("device_path", "auto")
        if persist:
            self.settings = self.settings_mgr.save(new_settings)
        else:
            self.settings = new_settings
        self.engine.update_settings(self.settings)
        if self.settings.get("device_path", "auto") != old_device_path:
            self._try_open_device()
        else:
            self._broadcast_status()

    def _handle_ipc_message(self, fd: int, msg: dict[str, Any]) -> None:
        cmd = str(msg.get("cmd", ""))
        if cmd == "subscribe":
            self.ipc.subscribers.add(fd)
            self.ipc.send_to(fd, self._status_payload())
        elif cmd == "register_browser":
            self.ipc.browser_clients.add(fd)
            logger.info("Browser Native Messaging client connected (total=%d)", len(self.ipc.browser_clients))
            self.ipc.send_to(fd, {"ok": True, "type": "registered", "role": "browser"})
            self._broadcast_status()
        elif cmd == "get_status":
            self.ipc.send_to(fd, self._status_payload())
        elif cmd == "list_devices":
            self.ipc.send_to(fd, {"ok": True, "devices": [d.to_dict() for d in list_touchpads()]})
        elif cmd == "update_settings":
            patch = msg.get("patch")
            if isinstance(patch, dict):
                merged = self.settings_mgr.update(patch, save=True)
                self._apply_settings(merged, persist=False)
                self.ipc.send_to(fd, {"ok": True, "settings": self.settings})
            else:
                self.ipc.send_to(fd, {"ok": False, "error": "Missing patch dict"})
        elif cmd == "reload_settings":
            loaded = self.settings_mgr.load()
            self._apply_settings(loaded, persist=False)
            self.ipc.send_to(fd, {"ok": True, "settings": self.settings})
        elif cmd == "reset_settings":
            defaults = self.settings_mgr.reset_defaults(save=True)
            self._apply_settings(defaults, persist=False)
            self.ipc.send_to(fd, {"ok": True, "settings": self.settings})
        elif cmd == "simulate_gesture":
            # Safe manual trigger for testing HUD/controllers from CLI or GUI.
            edge = str(msg.get("edge", ""))
            delta = float(msg.get("delta", 0))
            direction = str(msg.get("direction", ""))
            fake_event = GestureEvent("delta", edge, self.settings["edges"].get(edge, {}).get("action", ""), direction, 0.5, 0.5, delta, 0.1, time.monotonic())
            self._handle_gesture_event(fake_event)
            self.ipc.send_to(fd, {"ok": True, "simulated_on": edge, "delta": delta})
        elif cmd == "ping":
            self.ipc.send_to(fd, {"ok": True, "pong": True})
        elif cmd == "stop":
            self.ipc.send_to(fd, {"ok": True, "stopping": True})
            self.running = False
        else:
            self.ipc.send_to(fd, {"ok": False, "error": f"Unknown command: {cmd}"})

    def _close_ipc_client(self, fd: int) -> None:
        was_browser = fd in self.ipc.browser_clients
        try:
            self.selector.unregister(fd)
        except (KeyError, ValueError, OSError):
            pass
        self.ipc.close_client(fd)
        if was_browser:
            logger.info("Browser Native Messaging client disconnected (remaining=%d)", len(self.ipc.browser_clients))
            self._broadcast_status()

    def run(self) -> int:
        self.ipc.start()
        assert self.ipc.sock is not None
        self.selector.register(self.ipc.sock.fileno(), selectors.EVENT_READ, data="ipc_accept")
        self.running = True

        def _handle_sig(signum: int, _frame: Any) -> None:
            logger.info("Received signal %d, shutting down cleanly.", signum)
            self.running = False

        signal.signal(signal.SIGTERM, _handle_sig)
        signal.signal(signal.SIGINT, _handle_sig)

        self._try_open_device()
        logger.info("Service started (IPC=%s, volume=%s, brightness=%s)", self.ipc.socket_path, self.volume.backend, self.brightness.backend)

        try:
            while self.running:
                timeout = 0.5
                if self.reader is None and self._next_reconnect_at > 0:
                    timeout = max(0.1, min(0.5, self._next_reconnect_at - time.monotonic()))
                events = self.selector.select(timeout=timeout)

                if not events and self.reader is None and time.monotonic() >= self._next_reconnect_at:
                    self._try_open_device()
                    continue

                for key, _mask in events:
                    tag = key.data
                    if tag == "ipc_accept":
                        while True:
                            client_fd = self.ipc.accept_client()
                            if client_fd is None:
                                break
                            self.selector.register(client_fd, selectors.EVENT_READ, data="ipc_client")
                    elif tag == "ipc_client":
                        messages, disconnected = self.ipc.read_messages(key.fd)
                        for msg in messages:
                            self._handle_ipc_message(key.fd, msg)
                        if disconnected:
                            try:
                                self.selector.unregister(key.fd)
                            except (KeyError, ValueError, OSError):
                                pass
                            self._broadcast_status()
                    elif tag == "touchpad" and self.reader is not None:
                        try:
                            frames = self.reader.read_frames()
                        except OSError as exc:
                            if exc.errno in (errno.ENODEV, errno.EIO, errno.EBADF):
                                logger.warning("Touchpad disconnected (%s); will reconnect.", exc)
                                self.device_state = "disconnected"
                                self.last_error = str(exc)
                                self._close_reader()
                                self._schedule_reconnect(1.5)
                                self._broadcast_status()
                                continue
                            logger.error("Unexpected evdev read error: %s", exc)
                            continue

                        emit_samples = self.ipc.has_subscribers()
                        for frame in frames:
                            for g_event in self.engine.process_frame(frame, emit_samples=emit_samples):
                                self._handle_gesture_event(g_event)
        finally:
            self._close_reader()
            self.ipc.close()
            self.selector.close()
            logger.info("Service stopped.")
        return 0
