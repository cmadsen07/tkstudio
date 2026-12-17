"""Background jobs: ``tkstudio`` CLI commands run as subprocesses.

Creating venvs, installing packages, scanning imports and exporting take
from a fraction of a second to minutes. They run as ``python -m tkstudio
<command> --emit-result`` in a :class:`QProcess` rather than in a thread, so
Python's garbage collector never runs Qt (or Tk) cleanup off the GUI thread,
and a crash in a build tool cannot take the designer down. Output lines are
streamed to the Output panel; the last line carries the result as JSON.
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass

from PySide6.QtCore import QObject, QProcess, QProcessEnvironment, Signal

from ..cli import RESULT_MARK

__all__ = ["Job", "JobOutcome", "JobRunner", "cli_args"]


def cli_args(command: str, *args: str) -> list[str]:
    """Arguments for ``python -m tkstudio <command> ... --emit-result``."""
    return ["-m", "tkstudio", command, *args, "--emit-result"]


@dataclass
class JobOutcome:
    title: str
    ok: bool
    code: int
    #: The command's result (decoded JSON), or None.
    result: object = None
    #: The last output lines, for a failure message.
    tail: str = ""
    cancelled: bool = False


class Job(QObject):
    """One ``tkstudio`` subprocess. ``line`` streams output, ``done`` delivers the :class:`JobOutcome`."""

    line = Signal(str)
    done = Signal(object)

    def __init__(self, title: str, args: list[str], parent: QObject | None = None, *, python: str | None = None):
        super().__init__(parent)
        self.title = title
        self.args = args
        self.python = python or sys.executable
        self.proc = QProcess(self)
        self.proc.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        env = QProcessEnvironment.systemEnvironment()
        env.insert("PYTHONUNBUFFERED", "1")
        env.insert("PYTHONIOENCODING", "utf-8")
        env.insert("PYTHONUTF8", "1")
        self.proc.setProcessEnvironment(env)
        self.proc.readyReadStandardOutput.connect(self._read)
        self.proc.finished.connect(self._finished)
        self.proc.errorOccurred.connect(self._error)
        self._buf = b""
        self._lines: list[str] = []
        self.result: object = None
        self.outcome: JobOutcome | None = None
        self._cancelled = False

    def start(self) -> None:
        self.proc.start(self.python, self.args)

    def is_running(self) -> bool:
        return self.proc.state() != QProcess.ProcessState.NotRunning

    def cancel(self) -> None:
        if self.is_running():
            self._cancelled = True
            # kill() rather than terminate(): a console process on Windows ignores WM_CLOSE.
            self.proc.kill()

    def wait(self, ms: int = 30000) -> bool:
        if self.outcome is not None or not self.is_running():
            return True
        return self.proc.waitForFinished(ms)

    def _handle_line(self, text: str) -> None:
        if text.startswith(RESULT_MARK):
            try:
                self.result = json.loads(text[len(RESULT_MARK) :])
            except json.JSONDecodeError:
                self.result = None
            return
        self._lines.append(text)
        del self._lines[:-40]
        self.line.emit(text)

    def _read(self) -> None:
        self._buf += bytes(self.proc.readAllStandardOutput().data())
        *lines, self._buf = self._buf.split(b"\n")
        for raw in lines:
            self._handle_line(raw.decode("utf-8", errors="replace").rstrip("\r"))

    def _finished(self, code: int, _status: QProcess.ExitStatus) -> None:
        if self.outcome is not None:
            return
        self._read()
        if self._buf:
            self._handle_line(self._buf.decode("utf-8", errors="replace").rstrip("\r"))
            self._buf = b""
        tail = "\n".join(self._lines[-5:])
        self.outcome = JobOutcome(
            self.title, code == 0 and not self._cancelled, code, self.result, tail, self._cancelled
        )
        self.done.emit(self.outcome)

    def _error(self, error: QProcess.ProcessError) -> None:
        if error == QProcess.ProcessError.FailedToStart and self.outcome is None:
            self.outcome = JobOutcome(self.title, False, -1, None, f"could not start {self.python}")
            self.done.emit(self.outcome)


class JobRunner(QObject):
    """Runs one long job at a time (dev venv, install, export)."""

    started = Signal(str)
    line = Signal(str)
    finished = Signal(object)  # JobOutcome

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.job: Job | None = None

    @property
    def busy(self) -> bool:
        return self.job is not None

    def start(self, title: str, args: list[str]) -> Job | None:
        if self.busy:
            return None
        job = Job(title, args, self)
        job.line.connect(self.line)
        job.done.connect(self._done)
        self.job = job
        self.started.emit(title)
        job.start()
        return job

    def _done(self, outcome: JobOutcome) -> None:
        job, self.job = self.job, None
        self.finished.emit(outcome)
        if job is not None:
            job.deleteLater()

    def cancel(self) -> None:
        if self.job is not None:
            self.job.cancel()

    def wait(self, ms: int = 30000) -> bool:
        return self.job.wait(ms) if self.job is not None else True
