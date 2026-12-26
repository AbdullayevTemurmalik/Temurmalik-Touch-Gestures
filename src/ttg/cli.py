"""CLI entry points: ttg-service, ttg-gui, ttg-cli."""

from __future__ import annotations

import argparse
import json
import sys

from ttg.constants import APP_NAME, VERSION
from ttg.controllers import BrightnessController, MediaController, VolumeController
from ttg.devices import list_touchpads
from ttg.ipc import send_ipc_request


def run_service() -> None:
    from ttg.service import GestureService

    service = GestureService()
    raise SystemExit(service.run())


def run_gui() -> None:
    from ttg.gui.main_window import launch_gui

    parser = argparse.ArgumentParser(description=f"{APP_NAME} Settings GUI")
    parser.add_argument("--tray", action="store_true", help="Start minimized in system tray")
    args = parser.parse_args()
    raise SystemExit(launch_gui(start_in_tray=args.tray))


def _print_diagnostics() -> int:
    devices = list_touchpads()
    vol = VolumeController()
    bri = BrightnessController()
    media = MediaController()

    report = {
        "app": APP_NAME,
        "version": VERSION,
        "touchpads": [d.to_dict() for d in devices],
        "volume": {"backend": vol.backend, "percent": vol.get_percent()},
        "brightness": {"backend": bri.backend, "percent": bri.get_percent()},
        "mpris_players": media.list_mpris_players(),
        "service_status": send_ipc_request({"cmd": "get_status"}),
    }
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


def run_cli() -> None:
    parser = argparse.ArgumentParser(prog="ttg-cli", description=f"{APP_NAME} command-line utility")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("diag", help="Show hardware, backend, and service diagnostics")
    sub.add_parser("status", help="Query running background service status")
    sub.add_parser("devices", help="List detected touchpad devices")
    sub.add_parser("stop", help="Stop running background service")
    sub.add_parser("reload", help="Reload settings in running service")
    sub.add_parser("service", help="Run background service in foreground")

    gui_p = sub.add_parser("gui", help="Launch settings GUI")
    gui_p.add_argument("--tray", action="store_true", help="Start minimized in system tray")

    sim_p = sub.add_parser("simulate", help="Trigger a test gesture event through the running service")
    sim_p.add_argument("edge", choices=["right", "left", "bottom", "top"])
    sim_p.add_argument("delta", type=float)

    sub.add_parser("monitor", help="Print live touchpad touch zones and gesture events in terminal")

    args = parser.parse_args()

    if args.command == "service":
        run_service()
    elif args.command == "gui":
        from ttg.gui.main_window import launch_gui
        raise SystemExit(launch_gui(start_in_tray=args.tray))
    elif args.command == "diag":
        raise SystemExit(_print_diagnostics())
    elif args.command == "devices":
        print(json.dumps([d.to_dict() for d in list_touchpads()], indent=2, ensure_ascii=False))
    elif args.command == "status":
        res = send_ipc_request({"cmd": "get_status"})
        if res is None:
            print("Service is not running.", file=sys.stderr)
            raise SystemExit(1)
        print(json.dumps(res, indent=2, ensure_ascii=False))
    elif args.command == "stop":
        res = send_ipc_request({"cmd": "stop"})
        print(json.dumps(res or {"ok": False, "error": "Service not running"}, indent=2))
    elif args.command == "reload":
        res = send_ipc_request({"cmd": "reload_settings"})
        print(json.dumps(res or {"ok": False, "error": "Service not running"}, indent=2))
    elif args.command == "simulate":
        direction = "up" if args.edge in ("left", "right") and args.delta >= 0 else (
            "down" if args.edge in ("left", "right") else ("right" if args.delta >= 0 else "left")
        )
        res = send_ipc_request({"cmd": "simulate_gesture", "edge": args.edge, "delta": args.delta, "direction": direction})
        print(json.dumps(res or {"ok": False, "error": "Service not running"}, indent=2))
    elif args.command == "monitor":
        import select
        from ttg.devices import select_touchpad
        from ttg.evdev_reader import EvdevTouchpadReader
        from ttg.gesture_engine import EdgeGestureEngine, classify_edge_zone
        from ttg.settings import SettingsManager

        dev = select_touchpad()
        if not dev:
            print("No touchpad detected.", file=sys.stderr)
            raise SystemExit(1)
        settings = SettingsManager().get_all()
        engine = EdgeGestureEngine(settings, width_mm=dev.width_mm, height_mm=dev.height_mm)
        reader = EvdevTouchpadReader(dev.event_path, dev.width_mm, dev.height_mm)
        reader.open()
        print(f"Monitoring {dev.name} ({dev.event_path}) [mode={settings['activation_mode']}] — Ctrl+C to stop")
        print(f"Zones: edge_x={engine.geometry.edge_x:.2f}, edge_y={engine.geometry.edge_y:.2f}")
        last_pos_state = None
        try:
            while True:
                rd, _, _ = select.select([reader.fd], [], [], 0.5)
                if not rd:
                    continue
                for frame in reader.read_frames():
                    if frame.contacts:
                        c = frame.contacts[0]
                        zone = classify_edge_zone(c.nx, c.ny, engine.geometry)
                        sig = (zone, frame.active_finger_count, frame.button_pressed, round(c.nx, 1), round(c.ny, 1))
                        if sig != last_pos_state:
                            print(f"  touch: ({c.nx:.2f}, {c.ny:.2f}) zone={zone} fingers={frame.active_finger_count} btn={frame.button_pressed}")
                            last_pos_state = sig
                    elif last_pos_state is not None:
                        print("  lift")
                        last_pos_state = None
                    for ev in engine.process_frame(frame):
                        print(f"  >>> GESTURE: {ev.kind.upper()} edge={ev.edge} dir={ev.direction} delta={ev.delta_steps:+.1f}")
        except KeyboardInterrupt:
            pass
        finally:
            reader.close()


if __name__ == "__main__":
    run_cli()
