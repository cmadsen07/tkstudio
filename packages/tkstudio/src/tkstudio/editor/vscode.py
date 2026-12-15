"""Open a file at a line in VS Code: ``code --goto file:line:col``."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

__all__ = ["find_vscode", "open_in_vscode", "vscode_command"]


def _candidates() -> list[Path]:
    if sys.platform == "win32":
        out = []
        for env in ("LOCALAPPDATA", "ProgramFiles", "ProgramFiles(x86)"):
            base = os.environ.get(env)
            if base:
                sub = "Programs/Microsoft VS Code" if env == "LOCALAPPDATA" else "Microsoft VS Code"
                out.append(Path(base) / sub / "bin" / "code.cmd")
        return out
    return [
        Path("/usr/bin/code"),
        Path("/usr/local/bin/code"),
        Path("/snap/bin/code"),
        Path("/usr/share/code/bin/code"),
    ]


def find_vscode(configured: str | None = None) -> str | None:
    """The VS Code command: the configured path if it exists, else ``code`` on PATH or a usual install."""
    if configured:
        path = Path(configured).expanduser()
        if path.is_file():
            return str(path)
        found = shutil.which(configured)
        return found
    found = shutil.which("code")
    if found:
        return found
    for candidate in _candidates():
        if candidate.is_file():
            return str(candidate)
    return None


def vscode_command(
    exe: str, path: Path | str, line: int = 1, column: int = 1, folder: Path | str | None = None
) -> list[str]:
    """The argument list that opens ``path`` at ``line``:``column``, in ``folder``'s window if given."""
    args = [exe]
    if folder is not None:
        args.append(str(folder))
    args += ["--goto", f"{path}:{max(line, 1)}:{max(column, 1)}"]
    return args


def open_in_vscode(
    path: Path | str, line: int = 1, column: int = 1, *, configured: str | None = None, folder: Path | str | None = None
) -> bool:
    """Start VS Code at ``path:line:column``. Returns False if VS Code was not found."""
    exe = find_vscode(configured)
    if exe is None:
        return False
    kwargs: dict = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    if sys.platform == "win32":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    else:
        kwargs["start_new_session"] = True
    subprocess.Popen(vscode_command(exe, path, line, column, folder), **kwargs)
    return True
