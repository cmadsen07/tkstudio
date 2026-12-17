"""Virtual environments: the project's dev venv and the per-target build venvs.

Venvs are created with ``uv`` when it is on PATH (fast, and it caches
wheels), otherwise with ``python -m venv`` and ``pip``. Set
``TKSTUDIO_NO_UV=1`` to force the fallback. Both use the interpreter that
runs TkStudio (its base interpreter when TkStudio itself runs in a venv), so
dev runs and builds use the same Python minor version.

Every command's output is passed line by line to a ``log`` callback, and a
:class:`Cancel` can stop it.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

__all__ = [
    "DEV_VENV",
    "LEGACY_DEV_VENV",
    "Cancel",
    "Cancelled",
    "CommandError",
    "Log",
    "base_python",
    "create_venv",
    "dev_python",
    "dev_venv_dir",
    "find_uv",
    "host_target",
    "install",
    "probe",
    "run_logged",
    "venv_python",
]

Log = Callable[[str], None]


def host_target() -> str:
    """The export target this machine builds natively: ``"windows"`` or ``"linux"``."""
    return "windows" if os.name == "nt" else "linux"


#: The project's dev venv, relative to the project folder. One per OS, so a
#: project folder shared between Windows and Linux (WSL, a network drive) works on both.
DEV_VENV = f".tkstudio/venv-dev-{host_target()}"
#: Where M3 looked for a dev venv; still used if it exists and the new one does not.
LEGACY_DEV_VENV = ".tkstudio/venv"


class CommandError(RuntimeError):
    """A command failed; ``code`` is its exit code."""

    def __init__(self, message: str, code: int | None = None) -> None:
        super().__init__(message)
        self.code = code


class Cancelled(RuntimeError):
    """The user cancelled a long-running step."""


class Cancel:
    """Thread-safe cancel flag; :func:`run_logged` terminates its process when it is set."""

    def __init__(self) -> None:
        self._event = threading.Event()

    def set(self) -> None:
        self._event.set()

    def is_set(self) -> bool:
        return self._event.is_set()

    def check(self) -> None:
        if self._event.is_set():
            raise Cancelled("cancelled")


def venv_python(venv: Path) -> Path:
    return Path(venv) / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def dev_venv_dir(root: Path) -> Path:
    return Path(root) / DEV_VENV


def dev_python(root: Path, *, fallback: bool = True) -> Path | None:
    """The interpreter dev runs use: the project's dev venv, else (with ``fallback``) TkStudio's own Python."""
    for rel in (DEV_VENV, LEGACY_DEV_VENV):
        candidate = venv_python(Path(root) / rel)
        if candidate.is_file():
            return candidate
    return Path(sys.executable) if fallback else None


def base_python() -> Path:
    """The interpreter new venvs are made from."""
    base = getattr(sys, "_base_executable", None) or sys.executable
    return Path(base) if Path(base).is_file() else Path(sys.executable)


def find_uv() -> str | None:
    if os.environ.get("TKSTUDIO_NO_UV"):
        return None
    return shutil.which("uv")


def _clean_env(env: Mapping[str, str] | None) -> dict[str, str]:
    out = dict(os.environ if env is None else env)
    # The designer may run inside its own venv; never leak it into a child venv.
    for key in ("PYTHONHOME", "PYTHONPATH", "VIRTUAL_ENV", "__PYVENV_LAUNCHER__"):
        out.pop(key, None)
    out["PYTHONUNBUFFERED"] = "1"
    out["PYTHONIOENCODING"] = "utf-8"
    return out


def run_logged(
    cmd: Sequence[str | os.PathLike[str]],
    log: Log,
    *,
    cwd: Path | None = None,
    env: Mapping[str, str] | None = None,
    cancel: Cancel | None = None,
    timeout: float | None = None,
    check: bool = True,
) -> int:
    """Run ``cmd``, passing each output line (stdout and stderr merged) to ``log``. Returns the exit code."""
    args = [str(c) for c in cmd]
    log("$ " + subprocess.list2cmdline(args))
    try:
        proc = subprocess.Popen(
            args,
            cwd=str(cwd) if cwd else None,
            env=_clean_env(env),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
    except OSError as exc:
        raise CommandError(f"cannot start {args[0]}: {exc}") from None

    def watch() -> None:
        while proc.poll() is None:
            if cancel is not None and cancel.is_set():
                proc.terminate()
                return
            threading.Event().wait(0.1)

    watcher = threading.Thread(target=watch, daemon=True)
    watcher.start()
    timer: threading.Timer | None = None
    timed_out = threading.Event()
    if timeout is not None:

        def kill() -> None:
            timed_out.set()
            proc.kill()

        timer = threading.Timer(timeout, kill)
        timer.daemon = True
        timer.start()
    try:
        assert proc.stdout is not None
        for line in proc.stdout:
            log(line.rstrip("\r\n"))
        code = proc.wait()
    finally:
        if timer is not None:
            timer.cancel()
    if cancel is not None and cancel.is_set():
        raise Cancelled("cancelled")
    if timed_out.is_set():
        raise CommandError(f"{Path(args[0]).name} did not finish within {timeout:.0f} s", code)
    if check and code != 0:
        raise CommandError(f"{Path(args[0]).name} exited with code {code}", code)
    return code


def create_venv(venv: Path, log: Log, *, python: Path | None = None, cancel: Cancel | None = None) -> Path:
    """Create ``venv`` (replacing a broken one) and return its interpreter."""
    venv = Path(venv)
    python = python or base_python()
    if venv.exists() and not venv_python(venv).is_file():
        shutil.rmtree(venv)
    venv.parent.mkdir(parents=True, exist_ok=True)
    uv = find_uv()
    if uv:
        run_logged([uv, "venv", "--quiet", "--python", python, venv], log, cancel=cancel)
    else:
        run_logged([python, "-m", "venv", venv], log, cancel=cancel)
    exe = venv_python(venv)
    if not exe.is_file():
        raise CommandError(f"no interpreter at {exe} after creating the venv")
    return exe


def install(python: Path, requirements: Sequence[str], log: Log, *, cancel: Cancel | None = None) -> None:
    """Install ``requirements`` (``name==version`` or bare names) into the venv of ``python``."""
    if not requirements:
        return
    uv = find_uv()
    if uv:
        run_logged([uv, "pip", "install", "--python", python, *requirements], log, cancel=cancel)
    else:
        run_logged(
            [python, "-m", "pip", "install", "--disable-pip-version-check", "--no-input", *requirements],
            log,
            cancel=cancel,
        )


PROBE_SCRIPT = Path(__file__).resolve().parent.parent / "imports" / "_probe.py"


def probe(python: Path, modules: Sequence[str] = (), *, timeout: float = 60) -> dict[str, Any]:
    """Run the import probe in ``python`` (see ``imports/_probe.py``) and return its answer."""
    request = json.dumps({"modules": sorted(set(modules))})
    try:
        proc = subprocess.run(
            [str(python), "-I", str(PROBE_SCRIPT)],
            input=request,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=timeout,
            env=_clean_env(None),
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise CommandError(f"cannot probe {python}: {exc}") from None
    if proc.returncode != 0:
        tail = (proc.stderr or "").strip().splitlines()[-1:] or ["no output"]
        raise CommandError(f"probe in {python} failed: {tail[0]}", proc.returncode)
    try:
        answer = json.loads(proc.stdout)
    except json.JSONDecodeError:
        raise CommandError(f"probe in {python} gave no valid answer") from None
    if not isinstance(answer, dict):
        raise CommandError(f"probe in {python} gave no valid answer")
    return answer
