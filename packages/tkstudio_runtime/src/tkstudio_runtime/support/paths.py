"""Locate bundled data files in dev runs and in PyInstaller builds."""

from __future__ import annotations

import os
import sys
from pathlib import Path

ENV_PROJECT_ROOT = "TKSTUDIO_PROJECT_ROOT"


def _base_dir() -> Path:
    # PyInstaller sets sys._MEIPASS for one-file builds (temp unpack folder) and,
    # since PyInstaller 6, for one-dir builds (the _internal folder).
    meipass = getattr(sys, "_MEIPASS", None)
    if getattr(sys, "frozen", False):
        return Path(meipass) if meipass else Path(sys.executable).resolve().parent
    root = os.environ.get(ENV_PROJECT_ROOT)
    if root:
        return Path(root)
    project = _project_root_above(Path(__file__).resolve().parent)
    if project is not None:
        return project
    main = sys.modules.get("__main__")
    main_file = getattr(main, "__file__", None)
    return Path(main_file).resolve().parent if main_file else Path.cwd()


def _project_root_above(start: Path, levels: int = 4) -> Path | None:
    """The nearest folder at or above ``start`` holding a ``.tkproj`` file.

    TkStudio copies this module into ``src/<package>/ui/_tks_support.py``, so
    a generated app run with ``python -m <package>`` finds its project root
    three levels up. The installed runtime finds none and falls through.
    """
    for folder in [start, *start.parents][: levels + 1]:
        try:
            if any(folder.glob("*.tkproj")):
                return folder
        except OSError:
            return None
    return None


def resource_path(relative: str) -> str:
    """Absolute path of a data file given relative to the project (or bundle) root.

    ``resource_path("assets/logo.png")`` works unchanged in dev runs, one-dir
    builds and one-file builds. Absolute paths and ``..`` are refused so a
    bundle can never reach outside itself.
    """
    rel = Path(relative.replace("\\", "/"))
    # On Windows "/etc/passwd" is not absolute (no drive) but still escapes
    # via the drive root, and "C:x" is drive-relative, so refuse any anchor.
    if rel.anchor or ".." in rel.parts:
        raise ValueError(f"resource path must be relative and inside the project: {relative!r}")
    return str(_base_dir() / rel)
