"""Designer <-> runtime IPC protocol (newline-delimited JSON over localhost TCP).

Pure standard library and free of tkinter, so the PySide6 designer imports the
same definitions. Every message is one JSON object on one line::

    {"v": 1, "type": "wire.pick", "id": 7, "uid": "01JF3X..."}

``v`` is the protocol version, ``type`` one of :data:`MESSAGE_TYPES`, ``id`` a
per-sender increasing integer. Unknown fields are ignored for forward
compatibility; unknown types are rejected.
"""

from __future__ import annotations

import json
from typing import Any

__all__ = [
    "ENV_PORT",
    "ENV_SMOKE",
    "ENV_TOKEN",
    "MAX_LINE_BYTES",
    "MESSAGE_TYPES",
    "PROTOCOL_VERSION",
    "LineBuffer",
    "ProtocolError",
    "decode",
    "encode",
]

PROTOCOL_VERSION = 1

ENV_PORT = "TKSTUDIO_PORT"
ENV_TOKEN = "TKSTUDIO_TOKEN"
ENV_SMOKE = "TKSTUDIO_SMOKE"

MAX_LINE_BYTES = 1 << 20  # 1 MiB per message

#: type -> (direction, required fields). Direction: "r2d" runtime->designer, "d2r", or "both".
MESSAGE_TYPES: dict[str, tuple[str, tuple[str, ...]]] = {
    "hello": ("r2d", ("token", "runtime_version", "pid", "mode", "form")),
    "hello.ack": ("d2r", ("protocol",)),
    "wire.pick": ("r2d", ("uid", "widget_type", "shift")),  # also "name"
    "select": ("r2d", ("uid",)),  # also "name"
    "highlight": ("d2r", ("uid",)),
    "preview.reload": ("d2r", ("form",)),  # optional "source": generated UI module text
    "geometry": ("r2d", ("widgets",)),  # also "form" and "size": [width, height] of the window
    "geometry.request": ("d2r", ()),  # ask for a fresh geometry message
    "error": ("r2d", ("traceback", "file", "line")),  # also "message"; file/line may be null
    "window": ("r2d", ("x", "y")),  # top-level window position, so a restart reopens it there
    "log": ("r2d", ("level", "text")),
    "var.changed": ("r2d", ("name", "value")),  # also "form" (form id, "" for app) and "scope" (form|app)
    "imports.trace": ("r2d", ("modules",)),
    "shutdown": ("d2r", ()),
}


class ProtocolError(ValueError):
    """A line is not a valid protocol message."""


def encode(msg_type: str, msg_id: int, **fields: Any) -> bytes:
    """Encode one message as a UTF-8 line ending in ``\\n``."""
    spec = MESSAGE_TYPES.get(msg_type)
    if spec is None:
        raise ProtocolError(f"unknown message type {msg_type!r}")
    missing = [f for f in spec[1] if f not in fields]
    if missing:
        raise ProtocolError(f"{msg_type}: missing field(s) {', '.join(missing)}")
    for reserved in ("v", "type", "id"):
        if reserved in fields:
            raise ProtocolError(f"field name {reserved!r} is reserved")
    payload = {"v": PROTOCOL_VERSION, "type": msg_type, "id": msg_id, **fields}
    data = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8") + b"\n"
    if len(data) > MAX_LINE_BYTES:
        raise ProtocolError(f"{msg_type}: message is {len(data)} bytes, limit {MAX_LINE_BYTES}")
    return data


def decode(line: bytes | str) -> dict[str, Any]:
    """Decode and validate one line (with or without the trailing newline)."""
    if isinstance(line, bytes):
        if len(line) > MAX_LINE_BYTES:
            raise ProtocolError("message too long")
        try:
            line = line.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ProtocolError(f"not UTF-8: {exc}") from None
    try:
        msg = json.loads(line)
    except json.JSONDecodeError as exc:
        raise ProtocolError(f"invalid JSON: {exc.msg}") from None
    if not isinstance(msg, dict):
        raise ProtocolError("message must be a JSON object")
    version = msg.get("v")
    if version != PROTOCOL_VERSION:
        raise ProtocolError(f"unsupported protocol version {version!r}")
    msg_type = msg.get("type")
    spec = MESSAGE_TYPES.get(msg_type) if isinstance(msg_type, str) else None
    if spec is None:
        raise ProtocolError(f"unknown message type {msg_type!r}")
    msg_id = msg.get("id")
    if isinstance(msg_id, bool) or not isinstance(msg_id, int):
        raise ProtocolError("id must be an integer")
    missing = [f for f in spec[1] if f not in msg]
    if missing:
        raise ProtocolError(f"{msg_type}: missing field(s) {', '.join(missing)}")
    return msg


class LineBuffer:
    """Accumulates bytes from a socket and yields complete lines.

    Raises :class:`ProtocolError` if a line grows past :data:`MAX_LINE_BYTES`
    without a newline, so a misbehaving peer cannot exhaust memory.
    """

    def __init__(self) -> None:
        self._buf = bytearray()

    def feed(self, data: bytes) -> list[bytes]:
        self._buf.extend(data)
        lines: list[bytes] = []
        while True:
            nl = self._buf.find(b"\n")
            if nl < 0:
                break
            lines.append(bytes(self._buf[:nl]))
            del self._buf[: nl + 1]
        if len(self._buf) > MAX_LINE_BYTES:
            self._buf.clear()
            raise ProtocolError("line exceeds size limit")
        return [ln for ln in lines if ln.strip()]
