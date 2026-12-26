#!/usr/bin/env python3
"""Lightweight Native Messaging host bridging Chrome/Firefox <-> TTG Unix socket."""

from __future__ import annotations

import json
import os
import socket
import struct
import sys
import threading
import time
from pathlib import Path
from typing import Any

RUNTIME_DIR = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}"))
SOCKET_PATH = RUNTIME_DIR / "temurmalik-touch-gestures.sock"

_stdout_lock = threading.Lock()


def write_native_message(payload: dict[str, Any]) -> None:
    encoded = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    with _stdout_lock:
        sys.stdout.buffer.write(struct.pack("<I", len(encoded)))
        sys.stdout.buffer.write(encoded)
        sys.stdout.buffer.flush()


def read_native_message() -> dict[str, Any] | None:
    raw_len = sys.stdin.buffer.read(4)
    if not raw_len or len(raw_len) < 4:
        return None
    length = struct.unpack("<I", raw_len)[0]
    if length == 0 or length > 1_048_576:
        return None
    raw_body = sys.stdin.buffer.read(length)
    if len(raw_body) < length:
        return None
    try:
        obj = json.loads(raw_body.decode("utf-8"))
        return obj if isinstance(obj, dict) else None
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None


def socket_bridge_loop(stop_event: threading.Event) -> None:
    while not stop_event.is_set():
        if not SOCKET_PATH.exists():
            time.sleep(2.0)
            continue
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
                sock.connect(str(SOCKET_PATH))
                sock.sendall(b'{"cmd":"register_browser"}\n')
                sock.settimeout(1.0)
                buf = b""
                while not stop_event.is_set():
                    try:
                        chunk = sock.recv(4096)
                    except socket.timeout:
                        continue
                    if not chunk:
                        break
                    buf += chunk
                    while b"\n" in buf:
                        line, buf = buf.split(b"\n", 1)
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            msg = json.loads(line.decode("utf-8"))
                        except (UnicodeDecodeError, json.JSONDecodeError):
                            continue
                        if isinstance(msg, dict) and msg.get("type") == "browser_command":
                            write_native_message(msg)
        except OSError:
            time.sleep(2.0)


def main() -> int:
    stop_event = threading.Event()
    worker = threading.Thread(target=socket_bridge_loop, args=(stop_event,), daemon=True)
    worker.start()

    try:
        while True:
            msg = read_native_message()
            if msg is None:
                break
            if msg.get("type") == "ping":
                write_native_message({"ok": True, "pong": True})
    finally:
        stop_event.set()
        worker.join(timeout=1.0)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
