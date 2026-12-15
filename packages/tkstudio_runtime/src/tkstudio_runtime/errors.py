"""Traceback capture for dev runs.

Uncaught exceptions (``sys.excepthook``, ``threading.excepthook`` and Tk's
``report_callback_exception``) are printed to stderr as usual, so they appear
in the designer's Output panel, and sent to the designer as an ``error``
message that points at the innermost frame inside the project.
"""

from __future__ import annotations

import sys
import threading
import traceback
from collections.abc import Callable
from pathlib import Path
from types import TracebackType
from typing import Any

__all__ = ["ErrorReporter", "error_fields", "project_location"]


def _relative(filename: str | None, root: Path) -> str | None:
    """``filename`` as a POSIX path relative to ``root``, or ``None`` if it is outside it."""
    if not filename or filename.startswith("<"):
        return None
    try:
        path = Path(filename).resolve()
        rel = path.relative_to(root)
    except (OSError, ValueError):
        return None
    if rel.parts and rel.parts[0] in (".tkstudio", ".venv", "venv"):
        return None
    return rel.as_posix()


def project_location(exc: BaseException | None, tb: TracebackType | None, root: Path) -> tuple[str | None, int | None]:
    """(project-relative file, line) of the innermost traceback frame inside ``root``.

    A ``SyntaxError`` in a project file points at the bad line itself.
    """
    root = root.resolve()
    if isinstance(exc, SyntaxError):
        rel = _relative(exc.filename, root)
        if rel is not None:
            return rel, exc.lineno
    found: tuple[str | None, int | None] = (None, None)
    for frame in traceback.extract_tb(tb):
        rel = _relative(frame.filename, root)
        if rel is not None:
            found = (rel, frame.lineno)
    return found


def error_fields(
    exc_type: type[BaseException], exc: BaseException | None, tb: TracebackType | None, root: Path
) -> dict[str, Any]:
    """The payload of an ``error`` message."""
    text = "".join(traceback.format_exception(exc_type, exc, tb))
    file, line = project_location(exc, tb, root)
    message = "".join(traceback.format_exception_only(exc_type, exc)).strip().splitlines()
    return {"traceback": text, "file": file, "line": line, "message": message[-1] if message else exc_type.__name__}


class ErrorReporter:
    """Prints uncaught exceptions and forwards them through ``send`` (``IpcClient.send`` or ``None``)."""

    def __init__(self, root: Path, send: Callable[..., Any] | None) -> None:
        self.root = Path(root)
        self.send = send
        self.count = 0
        self._saved: list[tuple[Any, str, Any]] = []

    def report(
        self, exc_type: type[BaseException], exc: BaseException | None, tb: TracebackType | None
    ) -> dict[str, Any]:
        self.count += 1
        fields = error_fields(exc_type, exc, tb, self.root)
        try:
            sys.stderr.write(fields["traceback"])
            sys.stderr.flush()
        except (OSError, ValueError, AttributeError):
            pass
        if self.send is not None:
            self.send("error", **fields)
        return fields

    def report_current(self) -> dict[str, Any]:
        """Report the exception being handled (call from an ``except`` block)."""
        exc_type, exc, tb = sys.exc_info()
        assert exc_type is not None
        return self.report(exc_type, exc, tb)

    def install(self) -> None:
        """Hook ``sys.excepthook``, ``threading.excepthook`` and every ``tkinter.Tk``."""
        import tkinter

        def tk_hook(_tk: Any, exc_type: Any, exc: Any, tb: Any) -> None:
            self.report(exc_type, exc, tb)

        def thread_hook(args: threading.ExceptHookArgs) -> None:
            if args.exc_type is SystemExit:
                return
            self.report(args.exc_type, args.exc_value, args.exc_traceback)

        self._patch(sys, "excepthook", lambda t, e, tb: self.report(t, e, tb))
        self._patch(threading, "excepthook", thread_hook)
        self._patch(tkinter.Tk, "report_callback_exception", tk_hook)

    def _patch(self, owner: Any, name: str, value: Any) -> None:
        self._saved.append((owner, name, owner.__dict__.get(name, getattr(owner, name))))
        setattr(owner, name, value)

    def uninstall(self) -> None:
        while self._saved:
            owner, name, value = self._saved.pop()
            setattr(owner, name, value)
