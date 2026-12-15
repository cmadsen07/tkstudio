"""Process control and the IPC server for one dev-run process (preview or run).

The controller listens on 127.0.0.1 with an ephemeral port, starts
``python -m tkstudio_runtime.run`` with the port and a random token in its
environment, and accepts exactly one connection whose ``hello`` carries that
token. Stopping is a ``shutdown`` message, then terminate after 2 s, then kill
after 2 more.
"""

from __future__ import annotations

import contextlib
import itertools
import os
from dataclasses import replace
from typing import Any

from PySide6.QtCore import QObject, QProcess, QProcessEnvironment, QTimer, Signal
from PySide6.QtNetwork import QHostAddress, QTcpServer, QTcpSocket

from tkstudio_runtime.protocol import PROTOCOL_VERSION, LineBuffer, ProtocolError, decode, encode

from ..runner import RunConfig, build_command, build_env, new_token

__all__ = ["RunnerController"]

STOP_GRACE_MS = 2000


class RunnerController(QObject):
    #: Text from the process: (text, stream) with stream "stdout", "stderr" or "info".
    output = Signal(str, str)
    #: The runtime connected and said hello.
    connected = Signal()
    #: Any message from the runtime after the handshake.
    message = Signal(dict)
    #: An ``error`` message (also emitted through ``message``).
    error_reported = Signal(dict)
    #: The process ended: exit code (-1 if it crashed or never started).
    finished = Signal(int)
    #: "idle", "starting", "running" or "stopping".
    state_changed = Signal(str)

    def __init__(self, name: str, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.name = name
        self.config: RunConfig | None = None
        self.state = "idle"
        self.position: tuple[int, int] | None = None
        self._ids = itertools.count(1)
        self._token = ""
        self._socket: QTcpSocket | None = None
        self._buffer = LineBuffer()
        self._restart_pending = False
        self._server = QTcpServer(self)
        self._server.newConnection.connect(self._on_connection)
        self._process: QProcess | None = None
        self._stop_timer = QTimer(self)
        self._stop_timer.setSingleShot(True)
        self._stop_timer.timeout.connect(self._escalate)
        self._stop_stage = 0

    # ------------------------------------------------------------ state

    @property
    def is_active(self) -> bool:
        return self.state != "idle"

    @property
    def is_connected(self) -> bool:
        return self._socket is not None

    def _set_state(self, state: str) -> None:
        if state != self.state:
            self.state = state
            self.state_changed.emit(state)

    # ------------------------------------------------------------ start / stop

    def start(self, config: RunConfig) -> bool:
        """Start a process for ``config``. Returns False if one is already active."""
        if self.is_active:
            return False
        self.config = config
        if not self._server.isListening() and not self._server.listen(QHostAddress.SpecialAddress.LocalHost, 0):
            self.output.emit(f"Cannot open the IPC port: {self._server.errorString()}\n", "info")
            return False
        self._token = new_token()
        self._buffer = LineBuffer()
        if self.position is not None and config.position is None:
            config = replace(config, position=self.position)
        cmd = build_command(config)
        env = QProcessEnvironment()
        for key, value in build_env(os.environ, config, self._server.serverPort(), self._token).items():
            env.insert(key, value)
        proc = QProcess(self)
        proc.setProgram(cmd[0])
        proc.setArguments(cmd[1:])
        proc.setProcessEnvironment(env)
        proc.setWorkingDirectory(str(config.root))
        proc.readyReadStandardOutput.connect(lambda: self._read(proc, "stdout"))
        proc.readyReadStandardError.connect(lambda: self._read(proc, "stderr"))
        proc.finished.connect(lambda code, _status: self._on_finished(proc, code))
        proc.errorOccurred.connect(lambda err: self._on_error(proc, err))
        self._process = proc
        self._stop_stage = 0
        self._set_state("starting")
        self.output.emit(f"▶ {config.mode} {config.form}: {' '.join(cmd)}\n", "info")
        proc.start()
        return True

    def stop(self) -> None:
        """Ask the app to quit; terminate after 2 s and kill after 4 s if it does not."""
        self._restart_pending = False
        self._begin_stop()

    def _begin_stop(self) -> None:
        if self._process is None or self.state == "stopping":
            return
        self._set_state("stopping")
        self._stop_stage = 0
        if not self.send("shutdown"):
            self._stop_stage = 1
            self._process.terminate()
        self._stop_timer.start(STOP_GRACE_MS)

    def _escalate(self) -> None:
        proc = self._process
        if proc is None:
            return
        if self._stop_stage == 0:
            self._stop_stage = 1
            self.output.emit("The app did not quit; terminating it.\n", "info")
            proc.terminate()
            self._stop_timer.start(STOP_GRACE_MS)
        else:
            self.output.emit("The app did not terminate; killing it.\n", "info")
            proc.kill()

    def restart(self, config: RunConfig | None = None) -> None:
        """Stop the running process (if any) and start again, with ``config`` or the last one."""
        if config is not None:
            self.config = config
        if self.config is None:
            return
        if not self.is_active:
            self.start(self.config)
            return
        self._restart_pending = True
        self._begin_stop()

    def kill_now(self) -> None:
        """Kill without waiting (designer shutdown)."""
        self._restart_pending = False
        proc = self._process
        if proc is not None:
            self.send("shutdown")
            if not proc.waitForFinished(500):
                proc.kill()
                proc.waitForFinished(1000)

    # ------------------------------------------------------------ process events

    def _read(self, proc: QProcess, stream: str) -> None:
        data = proc.readAllStandardOutput() if stream == "stdout" else proc.readAllStandardError()
        text = bytes(data.data()).decode("utf-8", errors="replace")
        if text:
            self.output.emit(text.replace("\r\n", "\n"), stream)

    def _on_error(self, proc: QProcess, err: QProcess.ProcessError) -> None:
        if err == QProcess.ProcessError.FailedToStart and proc is self._process:
            self.output.emit(f"Could not start {proc.program()}: {proc.errorString()}\n", "info")
            self._on_finished(proc, -1)

    def _on_finished(self, proc: QProcess, code: int) -> None:
        if proc is not self._process:
            return
        self._read(proc, "stdout")
        self._read(proc, "stderr")
        self._stop_timer.stop()
        self._process = None
        if self._socket is not None:
            sock, self._socket = self._socket, None
            with contextlib.suppress(RuntimeError):  # already deleted after a disconnect
                sock.abort()
        proc.deleteLater()
        self._set_state("idle")
        self.output.emit(f"■ {self.name} ended (exit code {code})\n", "info")
        self.finished.emit(code)
        if self._restart_pending and self.config is not None:
            self._restart_pending = False
            self.start(self.config)

    # ------------------------------------------------------------ IPC

    def _on_connection(self) -> None:
        while self._server.hasPendingConnections():
            sock = self._server.nextPendingConnection()
            if self._socket is not None or self._process is None:
                sock.abort()
                sock.deleteLater()
                continue
            buffer = LineBuffer()
            sock.readyRead.connect(lambda sock=sock, buffer=buffer: self._handshake(sock, buffer))
            sock.disconnected.connect(sock.deleteLater)

    def _handshake(self, sock: QTcpSocket, buffer: LineBuffer) -> None:
        """The first line must be a ``hello`` with our token; anything else drops the connection."""
        if self._socket is sock:
            self._on_ready_read()
            return
        try:
            lines = buffer.feed(bytes(sock.readAll().data()))
            if not lines:
                return
            hello = decode(lines[0])
        except ProtocolError:
            sock.abort()
            return
        if hello["type"] != "hello" or hello.get("token") != self._token or self._socket is not None:
            sock.abort()
            return
        self._socket = sock
        self._buffer = buffer
        sock.disconnected.connect(lambda sock=sock: self._on_socket_closed(sock))
        self._set_state("running")
        self.send("hello.ack", protocol=PROTOCOL_VERSION)
        self.connected.emit()
        for line in lines[1:]:
            self._dispatch(line)

    def _on_socket_closed(self, sock: QTcpSocket) -> None:
        if self._socket is sock:
            self._socket = None

    def _on_ready_read(self) -> None:
        sock = self._socket
        if sock is None:
            return
        try:
            lines = self._buffer.feed(bytes(sock.readAll().data()))
        except ProtocolError as exc:
            self.output.emit(f"IPC: {exc}\n", "info")
            return
        for line in lines:
            self._dispatch(line)

    def _dispatch(self, line: bytes) -> None:
        try:
            msg = decode(line)
        except ProtocolError as exc:
            self.output.emit(f"IPC: ignored a bad message: {exc}\n", "info")
            return
        kind = msg["type"]
        if kind == "window":
            with contextlib.suppress(TypeError, ValueError):
                self.position = (int(msg["x"]), int(msg["y"]))
        elif kind == "error":
            self.error_reported.emit(msg)
        self.message.emit(msg)

    def send(self, msg_type: str, **fields: Any) -> bool:
        sock = self._socket
        if sock is None:
            return False
        sock.write(encode(msg_type, next(self._ids), **fields))
        sock.flush()
        return True
