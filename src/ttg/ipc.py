"""Lightweight newline-delimited JSON IPC over Unix domain socket."""

from __future__ import annotations

import errno
import json
import os
import socket
from pathlib import Path
from typing import Any

from ttg.constants import IPC_SOCKET_PATH


class IPCServer:
    """Non-blocking Unix domain socket server managed inside an epoll/selector loop."""

    def __init__(self, socket_path: Path | None = None) -> None:
        self.socket_path = socket_path or IPC_SOCKET_PATH
        self.sock: socket.socket | None = None
        self.clients: dict[int, socket.socket] = {}
        self.buffers: dict[int, bytes] = {}
        self.subscribers: set[int] = set()
        self.browser_clients: set[int] = set()

    def start(self) -> None:
        self.socket_path.parent.mkdir(parents=True, exist_ok=True)
        if self.socket_path.exists():
            try:
                self.socket_path.unlink()
            except OSError:
                pass
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.bind(str(self.socket_path))
        os.chmod(self.socket_path, 0o600)
        sock.listen(16)
        sock.setblocking(False)
        self.sock = sock

    def accept_client(self) -> int | None:
        if self.sock is None:
            return None
        try:
            conn, _ = self.sock.accept()
        except OSError as exc:
            if exc.errno in (errno.EAGAIN, errno.EWOULDBLOCK):
                return None
            raise
        conn.setblocking(False)
        fd = conn.fileno()
        self.clients[fd] = conn
        self.buffers[fd] = b""
        return fd

    def read_messages(self, fd: int) -> tuple[list[dict[str, Any]], bool]:
        """Return (messages, disconnected)."""
        conn = self.clients.get(fd)
        if conn is None:
            return [], True

        messages: list[dict[str, Any]] = []
        disconnected = False
        while True:
            try:
                chunk = conn.recv(4096)
            except OSError as exc:
                if exc.errno in (errno.EAGAIN, errno.EWOULDBLOCK):
                    break
                disconnected = True
                break
            if not chunk:
                disconnected = True
                break
            self.buffers[fd] = self.buffers.get(fd, b"") + chunk
            while b"\n" in self.buffers[fd]:
                line, self.buffers[fd] = self.buffers[fd].split(b"\n", 1)
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line.decode("utf-8"))
                    if isinstance(obj, dict):
                        messages.append(obj)
                except (UnicodeDecodeError, json.JSONDecodeError):
                    pass

        if disconnected:
            self.close_client(fd)
        return messages, disconnected

    def send_to(self, fd: int, payload: dict[str, Any]) -> bool:
        conn = self.clients.get(fd)
        if conn is None:
            return False
        raw = (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")
        try:
            conn.sendall(raw)
            return True
        except OSError:
            self.close_client(fd)
            return False

    def broadcast(self, payload: dict[str, Any], target_fds: set[int] | None = None) -> None:
        fds = list(self.subscribers if target_fds is None else target_fds)
        if not fds:
            return
        raw = (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")
        for fd in fds:
            conn = self.clients.get(fd)
            if conn is None:
                continue
            try:
                conn.sendall(raw)
            except OSError:
                self.close_client(fd)

    def has_subscribers(self) -> bool:
        return bool(self.subscribers)

    def has_browser_clients(self) -> bool:
        return bool(self.browser_clients)

    def close_client(self, fd: int) -> None:
        self.subscribers.discard(fd)
        self.browser_clients.discard(fd)
        self.buffers.pop(fd, None)
        conn = self.clients.pop(fd, None)
        if conn is not None:
            try:
                conn.close()
            except OSError:
                pass

    def close(self) -> None:
        for fd in list(self.clients):
            self.close_client(fd)
        if self.sock is not None:
            try:
                self.sock.close()
            except OSError:
                pass
            self.sock = None
        if self.socket_path.exists():
            try:
                self.socket_path.unlink()
            except OSError:
                pass


def send_ipc_request(payload: dict[str, Any], socket_path: Path | None = None, timeout: float = 0.8) -> dict[str, Any] | None:
    """One-shot synchronous request/response helper for CLI and quick actions."""
    target = socket_path or IPC_SOCKET_PATH
    if not target.exists():
        return None
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(timeout)
            sock.connect(str(target))
            sock.sendall((json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8"))
            data = b""
            while b"\n" not in data:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                data += chunk
            line = data.split(b"\n", 1)[0].strip()
            if not line:
                return None
            obj = json.loads(line.decode("utf-8"))
            return obj if isinstance(obj, dict) else None
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return None
