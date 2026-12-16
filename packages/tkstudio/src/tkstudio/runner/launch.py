"""How the designer starts ``python -m tkstudio_runtime.run`` for a project.

The runner uses the project's dev venv (``.tkstudio/venv``) when it exists,
and otherwise the designer's own interpreter. Either way the installed
``tkstudio_runtime`` sources are put first on ``PYTHONPATH``: the runtime is
standard library only, so any Python 3.11+ can import it, and the designer
and runtime always speak the same protocol version.
"""

from __future__ import annotations

import os
import secrets
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import tkstudio_runtime
from tkstudio_runtime.protocol import ENV_PORT, ENV_TOKEN

from ..model.validation import ERROR, Problem

__all__ = [
    "DEV_VENV",
    "RunConfig",
    "build_command",
    "build_env",
    "dev_python",
    "new_token",
    "runtime_problem",
    "runtime_src_dir",
]

#: The project's dev venv, relative to the project folder.
DEV_VENV = ".tkstudio/venv"


@dataclass(frozen=True)
class RunConfig:
    """What to launch: a project, one of its forms, and the mode."""

    root: Path
    form: str
    mode: str  # "preview", "run" or "wire"
    python: Path | None = None
    position: tuple[int, int] | None = None
    #: Key held while clicking in wire mode: "Control" or "Alt".
    wire_modifier: str = "Control"


def _venv_python(venv: Path) -> Path:
    return venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def dev_python(root: Path) -> Path:
    """The interpreter dev runs use: the project's dev venv if present, else the designer's own Python."""
    candidate = _venv_python(Path(root) / DEV_VENV)
    if candidate.is_file():
        return candidate
    return Path(sys.executable)


def runtime_src_dir() -> Path:
    """The folder that holds the ``tkstudio_runtime`` package."""
    return Path(tkstudio_runtime.__file__).resolve().parent.parent


def new_token() -> str:
    return secrets.token_hex(16)


def build_command(config: RunConfig) -> list[str]:
    python = config.python or dev_python(config.root)
    cmd = [
        str(python),
        "-m",
        "tkstudio_runtime.run",
        "--project",
        str(config.root),
        "--form",
        config.form,
        "--mode",
        config.mode,
    ]
    if config.position is not None:
        cmd += ["--position", f"{config.position[0]},{config.position[1]}"]
    if config.mode == "wire" and config.wire_modifier != "Control":
        cmd += ["--wire-modifier", config.wire_modifier]
    return cmd


def build_env(base: Mapping[str, str], config: RunConfig, port: int, token: str) -> dict[str, str]:
    """The runner's environment: ``base`` plus IPC settings, unbuffered UTF-8 output and the runtime path."""
    env = dict(base)
    env[ENV_PORT] = str(port)
    env[ENV_TOKEN] = token
    env["PYTHONUNBUFFERED"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    paths = [str(runtime_src_dir()), str(Path(config.root) / "src")]
    if env.get("PYTHONPATH"):
        paths.append(env["PYTHONPATH"])
    env["PYTHONPATH"] = os.pathsep.join(paths)
    # A designer launched from a venv must not leak it into the project's interpreter.
    env.pop("PYTHONHOME", None)
    return env


def runtime_problem(msg: Mapping[str, Any]) -> Problem:
    """A Problems-panel entry for an ``error`` message from the runtime."""
    message = str(msg.get("message") or "").strip()
    if not message:
        lines = str(msg.get("traceback") or "").strip().splitlines()
        message = lines[-1] if lines else "unknown error"
    file = msg.get("file")
    line = msg.get("line")
    return Problem(
        ERROR,
        "runtime-error",
        message,
        file=file if isinstance(file, str) and file else None,
        line=line if isinstance(line, int) and not isinstance(line, bool) else None,
    )
