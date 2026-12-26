"""Tests for Unix domain socket IPC server & client roundtrip."""

from __future__ import annotations

import json
import selectors
import socket
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ttg.ipc import IPCServer, send_ipc_request


class TestIPC(unittest.TestCase):
    def test_request_response_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sock_path = Path(tmp) / "test.sock"
            server = IPCServer(sock_path)
            server.start()
            stop = threading.Event()

            def serve() -> None:
                sel = selectors.DefaultSelector()
                assert server.sock is not None
                sel.register(server.sock.fileno(), selectors.EVENT_READ, data="accept")
                try:
                    while not stop.is_set():
                        for key, _ in sel.select(timeout=0.1):
                            if key.data == "accept":
                                cfd = server.accept_client()
                                if cfd is not None:
                                    sel.register(cfd, selectors.EVENT_READ, data="client")
                            else:
                                msgs, disc = server.read_messages(key.fd)
                                for m in msgs:
                                    server.send_to(key.fd, {"ok": True, "echo": m.get("cmd")})
                                if disc:
                                    sel.unregister(key.fd)
                finally:
                    sel.close()
                    server.close()

            t = threading.Thread(target=serve, daemon=True)
            t.start()
            try:
                resp = send_ipc_request({"cmd": "ping"}, socket_path=sock_path, timeout=1.0)
                self.assertEqual(resp, {"ok": True, "echo": "ping"})
            finally:
                stop.set()
                t.join(timeout=1.5)


if __name__ == "__main__":
    unittest.main()
