"""Size report and build history for exports.

After PyInstaller runs, its table-of-contents files (``work/<App>/*.toc``)
list every Python module, binary and data file that went into the bundle.
:func:`size_report` groups them by top-level package and sums the files'
sizes on disk. The groups are estimates (Python modules are counted at their
source size, the bundle stores compressed bytecode); the total is the real
size of the output. Each build appends an entry to
``.tkstudio/build/<target>/build-history.json``, and :func:`explain` turns the
difference between two entries into plain sentences: which options changed and
which packages grew, shrank, appeared or disappeared. Qt-free.
"""

from __future__ import annotations

import ast
import datetime as _dt
import json
import os
import sys
import sysconfig
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..model.io import atomic_write_text

__all__ = [
    "HISTORY_FILE",
    "HISTORY_LIMIT",
    "BuildRecord",
    "append_history",
    "explain",
    "fmt_size",
    "load_history",
    "size_report",
]

HISTORY_FILE = "build-history.json"
HISTORY_LIMIT = 30

#: Group names for files that are not part of a third-party package.
STDLIB = "Python standard library"
RUNTIME = "Python runtime"
TCLTK = "Tcl/Tk"
SYSTEM = "system libraries"
APP = "your app"
#: Folder names of vendored libraries -> the import name they belong to.
ALIASES = {"pillow": "PIL", "Pillow": "PIL", "opencv_python": "cv2", "scikit_learn": "sklearn", "PyYAML": "yaml"}


def fmt_size(n: float) -> str:
    sign = "-" if n < 0 else ""
    n = abs(n)
    if n >= 1e6:
        return f"{sign}{n / 1e6:.1f} MB"
    if n >= 1e3:
        return f"{sign}{n / 1e3:.0f} kB"
    return f"{sign}{n:.0f} B"


def _stdlib_dirs() -> list[str]:
    dirs = {sysconfig.get_paths().get("stdlib", ""), sysconfig.get_paths().get("platstdlib", "")}
    dirs.add(os.path.dirname(os.__file__))
    return [os.path.normcase(os.path.abspath(d)) for d in dirs if d]


def _entries(value: Any) -> list[tuple[str, str, str]]:
    """Every ``(name, source path, type code)`` triple anywhere in a parsed toc."""
    out: list[tuple[str, str, str]] = []
    if isinstance(value, (list, tuple)):
        if (
            len(value) == 3
            and all(isinstance(v, str) for v in value)
            and value[2].isupper()
            and value[2].replace("_", "").isalpha()
        ):
            out.append((value[0], value[1], value[2]))
        else:
            for item in value:
                out.extend(_entries(item))
    return out


def _read_toc(path: Path) -> list[tuple[str, str, str]]:
    try:
        return _entries(ast.literal_eval(path.read_text(encoding="utf-8", errors="replace")))
    except (OSError, ValueError, SyntaxError, MemoryError, RecursionError):
        return []


def _group_module(name: str, source: str, package: str, stdlib: list[str]) -> str:
    top = name.split(".", 1)[0]
    if top == package:
        return APP
    if top.startswith(("pyimod", "_pyi", "pyi_")):
        return RUNTIME
    src = os.path.normcase(os.path.abspath(source)) if source else ""
    if "site-packages" not in src and "dist-packages" not in src and any(src.startswith(d) for d in stdlib):
        return STDLIB
    if top in ("tkinter", "_tkinter"):
        return STDLIB
    return top


def _group_file(dest: str, kind: str) -> str:
    parts = dest.replace("\\", "/").split("/")
    first = parts[0]
    low = first.lower()
    if low in ("_tcl_data", "_tk_data", "tcl", "tk", "tcl8") or low.startswith(
        ("tcl8", "tk8", "libtcl", "libtk", "tcl8")
    ):
        return TCLTK
    if low.startswith(("libpython", "python3", "python")) or low in ("base_library.zip", "lib-dynload"):
        return RUNTIME
    if len(parts) == 1:
        if kind == "EXTENSION":  # top-level extension module: _ssl.pyd, _tkinter.so ...
            return TCLTK if "tkinter" in low else RUNTIME
        return SYSTEM
    for suffix in (".libs", ".dylibs", "-libs"):
        if first.endswith(suffix):
            first = first[: -len(suffix)]
    if first.endswith((".dist-info", ".egg-info")):
        first = first.split("-", 1)[0]
    return ALIASES.get(first, first)


def size_report(work: Path, package: str) -> dict[str, int]:
    """Bytes per group (top-level package, "Python standard library", "Tcl/Tk", …), largest first.

    ``work`` is PyInstaller's work folder for the app (``.../work/<App>``). Files are
    counted once even when several tocs list them.
    """
    stdlib = _stdlib_dirs()
    groups: dict[str, int] = {}
    seen: set[tuple[str, str]] = set()
    tocs = sorted(Path(work).glob("*.toc"))
    for toc in tocs:
        for name, source, kind in _read_toc(toc):
            key = (name, kind if kind in ("PYMODULE", "PYSOURCE") else "FILE")
            if key in seen or kind in ("OPTION", "DEPENDENCY", "SYMLINK", "PYZ", "PKG"):
                continue
            seen.add(key)
            try:
                size = os.path.getsize(source) if source and os.path.isfile(source) else 0
            except OSError:
                size = 0
            if not size:
                continue
            if kind in ("PYMODULE", "PYSOURCE"):
                group = _group_module(name, source, package, stdlib)
                if kind == "PYSOURCE" and name.startswith("pyi_"):
                    group = RUNTIME
                elif kind == "PYSOURCE":
                    group = APP
            else:
                group = _group_file(name, kind)
            groups[group] = groups.get(group, 0) + size
    return dict(sorted(groups.items(), key=lambda kv: (-kv[1], kv[0])))


@dataclass
class BuildRecord:
    """One entry of ``build-history.json``."""

    time: str
    target: str
    mode: str
    size: int
    console: bool = False
    safe_mode: bool = False
    splash: bool = False
    version: str = ""
    excludes: list[str] = field(default_factory=list)
    datas: list[str] = field(default_factory=list)
    groups: dict[str, int] = field(default_factory=dict)

    @classmethod
    def now(cls, **kw: Any) -> BuildRecord:
        stamp = _dt.datetime.now().replace(microsecond=0).isoformat(sep=" ")
        return cls(time=stamp, **kw)

    def to_dict(self) -> dict[str, Any]:
        return {
            "time": self.time,
            "target": self.target,
            "mode": self.mode,
            "size": self.size,
            "console": self.console,
            "safe_mode": self.safe_mode,
            "splash": self.splash,
            "version": self.version,
            "excludes": sorted(self.excludes),
            "datas": sorted(self.datas),
            "groups": dict(self.groups),
        }

    @classmethod
    def from_dict(cls, d: Any) -> BuildRecord | None:
        if not isinstance(d, dict) or not isinstance(d.get("size"), int):
            return None
        groups = d.get("groups") if isinstance(d.get("groups"), dict) else {}
        return cls(
            time=str(d.get("time", "")),
            target=str(d.get("target", "")),
            mode=str(d.get("mode", "")),
            size=int(d["size"]),
            console=bool(d.get("console", False)),
            safe_mode=bool(d.get("safe_mode", False)),
            splash=bool(d.get("splash", False)),
            version=str(d.get("version", "")),
            excludes=[str(x) for x in d.get("excludes") or []],
            datas=[str(x) for x in d.get("datas") or []],
            groups={str(k): int(v) for k, v in groups.items() if isinstance(v, int)},
        )


def load_history(build: Path) -> list[BuildRecord]:
    """The builds recorded in ``build``'s history, oldest first."""
    try:
        data = json.loads((Path(build) / HISTORY_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    builds = data.get("builds") if isinstance(data, dict) else None
    records = [BuildRecord.from_dict(b) for b in builds or []]
    return [r for r in records if r is not None]


def append_history(build: Path, record: BuildRecord) -> list[BuildRecord]:
    history = [*load_history(build), record][-HISTORY_LIMIT:]
    data = {"schema": 1, "builds": [r.to_dict() for r in history]}
    atomic_write_text(Path(build) / HISTORY_FILE, json.dumps(data, indent=1) + "\n")
    return history


def _names(items: list[str], limit: int = 4) -> str:
    shown = ", ".join(items[:limit])
    return shown + (f" and {len(items) - limit} more" if len(items) > limit else "")


def explain(prev: BuildRecord | None, cur: BuildRecord, *, top: int = 8, threshold: int = 50_000) -> list[str]:
    """Plain sentences on why ``cur`` differs in size from ``prev`` (the previous build of the target)."""
    lines: list[str] = []
    if prev is None:
        lines.append(f"First recorded build: {fmt_size(cur.size)}.")
        biggest = list(cur.groups.items())[:top]
        if biggest:
            lines.append("Largest parts: " + ", ".join(f"{name} {fmt_size(size)}" for name, size in biggest) + ".")
        return lines
    delta = cur.size - prev.size
    sign = "+" if delta >= 0 else ""
    lines.append(f"Size {fmt_size(prev.size)} -> {fmt_size(cur.size)} ({sign}{fmt_size(delta)}) since {prev.time}.")
    if prev.mode != cur.mode:
        lines.append(
            f"Mode changed from {prev.mode} to {cur.mode}: a one-file build is one compressed executable, "
            "a one-folder build stores the same files uncompressed, so their sizes are not comparable."
        )
    if prev.safe_mode != cur.safe_mode:
        lines.append(
            "Safe mode is on: the default excludes (Qt bindings, IPython, unused matplotlib backends, …) were "
            "not applied, which usually makes the build larger."
            if cur.safe_mode
            else "Safe mode is off again: the default excludes were applied."
        )
    added = sorted(set(cur.excludes) - set(prev.excludes))
    removed = sorted(set(prev.excludes) - set(cur.excludes))
    if added:
        lines.append(f"Newly excluded: {_names(added)}.")
    if removed:
        lines.append(f"No longer excluded: {_names(removed)}.")
    new_data = sorted(set(cur.datas) - set(prev.datas))
    gone_data = sorted(set(prev.datas) - set(cur.datas))
    if new_data:
        lines.append(f"Data files added: {_names(new_data)}.")
    if gone_data:
        lines.append(f"Data files removed: {_names(gone_data)}.")
    if prev.splash != cur.splash:
        lines.append(
            "A splash screen was added (it bundles Tcl/Tk for the bootloader)."
            if cur.splash
            else "The splash screen was removed."
        )
    if prev.console != cur.console:
        lines.append(f"Console window {'on' if cur.console else 'off'} (no effect on size).")
    changes: list[tuple[int, str]] = []
    for name in set(prev.groups) | set(cur.groups):
        a, b = prev.groups.get(name, 0), cur.groups.get(name, 0)
        if abs(b - a) < threshold:
            continue
        if not a:
            text = f"+{fmt_size(b)} {name} (new in this build)"
        elif not b:
            text = f"-{fmt_size(a)} {name} (no longer bundled)"
        else:
            text = f"{'+' if b > a else ''}{fmt_size(b - a)} {name} ({fmt_size(a)} -> {fmt_size(b)})"
        changes.append((abs(b - a), text))
    changes.sort(key=lambda c: -c[0])
    if changes:
        lines.append("Biggest changes (estimated from the bundled files):")
        lines.extend(f"  {text}" for _, text in changes[:top])
        if len(changes) > top:
            lines.append(f"  … and {len(changes) - top} smaller changes")
    elif abs(delta) >= threshold:
        lines.append("No package changed noticeably; the difference is in compression or the bootloader.")
    else:
        lines.append("No noticeable change.")
    return lines


def python_tag() -> str:
    return "{}.{}".format(*sys.version_info[:2])
