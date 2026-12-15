"""Runtime side of the IPC link: a TCP client to the designer.

A reader thread decodes incoming lines into a :class:`queue.Queue`. The Tk
main thread drains it with :meth:`IpcClient.poll` from an ``after`` pump, so
Tk is never touched from another thread. :meth:`IpcClient.send` may be called
from any thread.
"""

from __future__ import annotations

import contextlib
import itertools
import os
import queue
import socket
import sys
import threading
from collections.abc import Mapping
from typing import Any

from . import __version__
from .protocol import ENV_PORT, ENV_TOKEN, LineBuffer, ProtocolError, decode, encode

__all__ = ["IpcClient"]


class IpcClient:
    """A connected link to the designer."""

    def __init__(self, sock: socket.socket) -> None:
        self._sock = sock
        self._ids = itertools.count(1)
        self._send_lock = threading.Lock()
        self._queue: queue.Queue[dict[str, Any]] = queue.Queue()
        #: Set when the designer closed the connection (or it broke).
        self.disconnected = threading.Event()
        self._reader = threading.Thread(target=self._read_loop, name="tkstudio-ipc", daemon=True)
        self._reader.start()

    @classmethod
    def connect(cls, port: int, host: str = "127.0.0.1", timeout: float = 5.0) -> IpcClient:
        sock = socket.create_connection((host, port), timeout=timeout)
        sock.settimeout(None)
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        return cls(sock)

    @classmethod
    def from_env(cls, mode: str, form: str, env: Mapping[str, str] | None = None) -> IpcClient | None:
        """Connect and say hello if the designer passed a port; ``None`` when run standalone."""
        env = os.environ if env is None else env
        port = env.get(ENV_PORT)
        if not port:
            return None
        try:
            client = cls.connect(int(port))
        except (OSError, ValueError) as exc:
            print(f"tkstudio_runtime: cannot reach the designer on port {port}: {exc}", file=sys.stderr)
            return None
        client.send(
            "hello",
            token=env.get(ENV_TOKEN, ""),
            runtime_version=__version__,
            pid=os.getpid(),
            mode=mode,
            form=form,
        )
        return client

    # ------------------------------------------------------------ sending

    def send(self, msg_type: str, **fields: Any) -> bool:
        """Send one message. Returns ``False`` once the link is gone."""
        if self.disconnected.is_set():
            return False
        with self._send_lock:
            data = encode(msg_type, next(self._ids), **fields)
            try:
                self._sock.sendall(data)
            except OSError:
                self.disconnected.set()
                return False
        return True

    # ------------------------------------------------------------ receiving

    def _read_loop(self) -> None:
        buf = LineBuffer()
        try:
            while True:
                data = self._sock.recv(65536)
                if not data:
                    break
                for line in buf.feed(data):
                    try:
                        self._queue.put(decode(line))
                    except ProtocolError as exc:
                        print(f"tkstudio_runtime: ignored a bad message: {exc}", file=sys.stderr)
        except (OSError, ProtocolError):
            pass
        finally:
            self.disconnected.set()

    def poll(self) -> list[dict[str, Any]]:
        """Messages received since the last poll (never blocks)."""
        out: list[dict[str, Any]] = []
        while True:
            try:
                out.append(self._queue.get_nowait())
            except queue.Empty:
                return out

    def wait(self, timeout: float) -> dict[str, Any] | None:
        """The next message, waiting up to ``timeout`` seconds (for tests and the handshake)."""
        try:
            return self._queue.get(timeout=timeout)
        except queue.Empty:
            return None

    def close(self) -> None:
        self.disconnected.set()
        with contextlib.suppress(OSError):
            self._sock.shutdown(socket.SHUT_RDWR)
        with contextlib.suppress(OSError):
            self._sock.close()
