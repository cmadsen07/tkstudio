"""Merge the three import sources into the lock, and report import problems.

Sources:

* **design**: the modules each widget type in use needs (its class module,
  ``requires`` and ``pyi_hints``).
* **static**: an ``ast`` scan of every module under ``src/`` and the custom
  widget folders.
* **runtime**: modules that dev runs reported loading beyond a bare tkinter
  app (``.tkstudio/trace/runtime.json``).

Each module is classified as stdlib, local, third-party or unresolved, using
a probe that runs inside the dev venv. Local modules are bundled by
following the entry point, so they are not written to the lock.
"""

from __future__ import annotations

import dataclasses
import json
import sys
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..model.io import ProjectFolder, atomic_write_text
from ..model.validation import ERROR, WARNING, Problem
from ..widgets.descriptor import WidgetRegistry
from .lock import ImportsLock, ModuleEntry
from .scan import ImportRef, scan_tree, top_level

__all__ = [
    "TRACE_FILE",
    "ImportRow",
    "TrackResult",
    "candidate_modules",
    "design_requires",
    "load_trace",
    "pip_name",
    "record_trace",
    "refresh",
    "summary",
    "track",
]

TRACE_FILE = ".tkstudio/trace/runtime.json"

#: Never worth tracking: the dev runtime itself, and interpreter internals.
_IGNORED_TOP = {"tkstudio_runtime", "__main__", "__mp_main__", "_tks_entry"}


@dataclass
class ImportRow:
    """One row of the Imports panel: the lock entry plus what the environment says about it."""

    entry: ModuleEntry
    why: list[str] = field(default_factory=list)
    version: str | None = None
    size: int | None = None
    installed: bool | None = None


@dataclass
class TrackResult:
    lock: ImportsLock
    rows: list[ImportRow]
    problems: list[Problem]
    #: The probe's answer, or ``None`` if it could not run.
    env: dict[str, Any] | None
    #: Top-level third-party names that are imported but not installed.
    missing: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """JSON-ready form (without the probe's stdlib list), for the designer's background refresh."""
        return {
            "lock": self.lock.to_dict(),
            "rows": [
                {
                    "entry": r.entry.to_dict(),
                    "why": r.why,
                    "version": r.version,
                    "size": r.size,
                    "installed": r.installed,
                }
                for r in self.rows
            ],
            "problems": [dataclasses.asdict(p) for p in self.problems],
            "missing": list(self.missing),
            "env": None if self.env is None else {k: v for k, v in self.env.items() if k != "stdlib"},
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> TrackResult:
        return cls(
            lock=ImportsLock.from_dict(data["lock"]),
            rows=[
                ImportRow(
                    entry=ModuleEntry.from_dict(r["entry"], "rows"),
                    why=list(r.get("why") or []),
                    version=r.get("version"),
                    size=r.get("size"),
                    installed=r.get("installed"),
                )
                for r in data.get("rows", [])
            ],
            problems=[Problem(**p) for p in data.get("problems", [])],
            env=data.get("env"),
            missing=list(data.get("missing") or []),
        )


# --------------------------------------------------------------------- sources


def design_requires(folder: ProjectFolder, registry: WidgetRegistry) -> dict[str, tuple[list[str], bool]]:
    """module -> ([why, ...], hidden) for every module the forms' widget types need."""
    out: dict[str, tuple[list[str], bool]] = {}

    def add(module: str, why: str, hidden: bool = False) -> None:
        whys, was_hidden = out.get(module, ([], False))
        if why not in whys:
            whys.append(why)
        out[module] = (whys, was_hidden or hidden)

    add("tkinter", "every TkStudio app")
    for fid, form in folder.forms.items():
        for node in form.widgets():
            if not registry.known(node.type):
                continue
            desc = registry.get(node.type)
            why = f"{node.name} ({node.type}) in form {fid}"
            if not desc.module.startswith("_tks_"):  # vendored into ui/: part of the app
                add(desc.module, why)
            for module in desc.requires:
                add(module, why)
            for module in desc.pyi_hints.get("hiddenimports", ()):
                add(module, why, hidden=True)
    return out


def load_trace(root: Path) -> set[str]:
    path = Path(root) / TRACE_FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return set()
    modules = data.get("modules") if isinstance(data, dict) else None
    return {m for m in modules if isinstance(m, str)} if isinstance(modules, list) else set()


def record_trace(root: Path, modules: Iterable[str]) -> bool:
    """Add ``modules`` to the project's runtime trace. Returns whether anything new was added."""
    known = load_trace(root)
    new = {m for m in modules if isinstance(m, str) and m} - known
    if not new:
        return False
    path = Path(root) / TRACE_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_text(path, json.dumps({"modules": sorted(known | new)}, indent=1) + "\n")
    return True


def _scan_roots(folder: ProjectFolder) -> list[Path]:
    roots = [folder.root / "src"]
    for rel in folder.project.custom_widgets:
        path = folder.root / rel
        if path.is_dir() and path not in roots:
            roots.append(path)
    return roots


# --------------------------------------------------------------------- merge


def _fmt_size(n: int) -> str:
    return f"{n / 1e6:.1f} MB" if n >= 1e6 else f"{n / 1e3:.0f} kB"


def track(
    folder: ProjectFolder,
    registry: WidgetRegistry,
    env: dict[str, Any] | None,
    *,
    previous: ImportsLock | None = None,
    trace: set[str] | None = None,
    dev_venv: bool = True,
) -> TrackResult:
    """Merge design, static and runtime imports into a new lock.

    ``env`` is the probe's answer for the dev interpreter (``None`` when it
    could not run: then nothing is reported as missing and versions come from
    ``previous``). ``dev_venv`` says whether that interpreter is the project's
    dev venv rather than TkStudio's own Python.
    """
    previous = previous or ImportsLock()
    trace = load_trace(folder.root) if trace is None else trace
    problems: list[Problem] = []

    refs, local, scan_errors = scan_tree(_scan_roots(folder), folder.root)
    design = design_requires(folder, registry)

    stdlib = set(env["stdlib"]) if env and isinstance(env.get("stdlib"), list) else set(sys.stdlib_module_names)
    env_modules: dict[str, Any] = env.get("modules", {}) if env else {}
    env_dists: dict[str, Any] = env.get("dists", {}) if env else {}

    # module -> (sources, why, refs)
    found: dict[str, tuple[set[str], list[str], list[ImportRef]]] = {}
    hidden_by_design: set[str] = set()

    def add(module: str, source: str, why: str, ref: ImportRef | None = None) -> None:
        sources, whys, rs = found.setdefault(module, (set(), [], []))
        sources.add(source)
        if why not in whys:
            whys.append(why)
        if ref is not None:
            rs.append(ref)

    for module, (whys, hidden) in design.items():
        for why in whys:
            add(module, "design", why)
        if hidden:
            hidden_by_design.add(module)
    for ref in refs:
        if top_level(ref.module) in local:
            continue
        add(ref.module, "static", f"{ref.file}:{ref.line}" + (" (optional)" if ref.optional else ""), ref)

    covered = {top_level(m) for m in found}
    for module in sorted(trace):
        top = top_level(module)
        if top in local or top in _IGNORED_TOP or top.startswith("_") or top in covered:
            continue
        # Only the top-level name of a package that nothing imports statically:
        # it was loaded dynamically (importlib.import_module, plugins), so
        # PyInstaller needs it as a hidden import and follows it from there.
        add(top, "runtime", "loaded at runtime in a dev run")
    for entry in previous.modules:
        if "runtime" in entry.source and entry.name not in found and top_level(entry.name) not in local:
            add(entry.name, "runtime", "loaded at runtime in an earlier dev run")
    for name in previous.manual_include:
        add(name, "manual", "added by hand (Add hidden import)")

    # Classify.
    lock = ImportsLock(
        python=(env or {}).get("minor") if dev_venv and env else previous.python,
        excludes=list(previous.excludes),
        manual_include=list(previous.manual_include),
        manual_exclude=list(previous.manual_exclude),
        extra=dict(previous.extra),
    )
    rows: list[ImportRow] = []
    missing: set[str] = set()
    names = set(found)
    for entry in previous.modules:
        if entry.status in ("pinned", "hidden", "excluded") and entry.name not in names:
            names.add(entry.name)
    for name in sorted(names):
        sources, whys, rs = found.get(name, (set(), [], []))
        prev = previous.entry(name)
        top = top_level(name)
        info = env_modules.get(top) or {}
        dist: str | None = None
        if top in stdlib:
            kind = "stdlib"
        elif env is None:
            kind = prev.kind if prev else "third-party"
            dist = prev.dist if prev else None
        elif info.get("found"):
            kind = "third-party"
            dists = info.get("dists") or []
            dist = dists[0] if dists else None
        else:
            kind = "unresolved"
        status = "auto"
        if prev is not None and prev.status != "auto":
            status = prev.status
        elif name in hidden_by_design or sources == {"runtime"} or "manual" in sources:
            status = "hidden"
        if not sources:
            sources = {"manual"} if prev is None else set(prev.source) or {"manual"}
            if status == "auto":
                continue
        entry = ModuleEntry(name=name, kind=kind, source=sorted(sources), status=status, dist=dist)
        lock.modules.append(entry)
        row = ImportRow(entry, why=list(whys) or ["kept by its status: " + status])
        if dist:
            dinfo = env_dists.get(dist) or {}
            row.version = dinfo.get("version") or previous.distributions.get(dist)
            row.size = dinfo.get("size")
            if row.version:
                lock.distributions[dist] = row.version
        row.installed = None if env is None else (kind != "unresolved")
        rows.append(row)

        if kind == "unresolved" and status != "excluded":
            missing.add(top)
            required = [r for r in rs if not r.optional]
            first = (required or rs or [None])[0]
            where = "the dev venv" if dev_venv else "TkStudio's Python (no dev venv yet)"
            problems.append(
                Problem(
                    ERROR if required or "design" in sources else WARNING,
                    "unresolved-import",
                    f"module {name!r} is not installed in {where}; install it from the Imports panel"
                    + (" (optional import)" if rs and not required else ""),
                    file=first.file if first else None,
                    line=first.line if first else None,
                )
            )
    # Distributions pinned before but no longer used are dropped; ones still
    # used keep their pin when the probe could not tell the version.
    for d, v in previous.distributions.items():
        if d not in lock.distributions and any(e.dist == d for e in lock.modules):
            lock.distributions[d] = v

    for file, err in scan_errors:
        problems.append(Problem(WARNING, "import-scan", f"imports not scanned: {err}", file=file))
    if env is not None and not env.get("tkinter", True):
        problems.append(
            Problem(
                ERROR,
                "tk-missing",
                "the dev Python has no tkinter. On Debian or Ubuntu: sudo apt install python3-tk",
            )
        )
    return TrackResult(lock=lock, rows=rows, problems=problems, env=env, missing=sorted(missing))


def summary(result: TrackResult) -> str:
    """One line such as ``12 modules (3 third-party, 1 unresolved), 4.2 MB of distributions``."""
    kinds: dict[str, int] = {}
    for e in result.lock.modules:
        kinds[e.kind] = kinds.get(e.kind, 0) + 1
    parts = [f"{kinds[k]} {k}" for k in ("third-party", "unresolved") if kinds.get(k)]
    sizes = {r.entry.dist: r.size or 0 for r in result.rows if r.entry.kind == "third-party" and r.entry.dist}
    size = sum(sizes.values())
    text = f"{len(result.lock.modules)} module(s)" + (f" ({', '.join(parts)})" if parts else "")
    if size:
        text += f", {_fmt_size(size)} of distributions"
    return text


def candidate_modules(folder: ProjectFolder, registry: WidgetRegistry, previous: ImportsLock | None = None) -> set[str]:
    """Top-level names the probe should look up: everything any source might put in the lock."""
    refs, local, _ = scan_tree(_scan_roots(folder), folder.root)
    names = {top_level(r.module) for r in refs}
    names.update(top_level(m) for m in design_requires(folder, registry))
    names.update(top_level(m) for m in load_trace(folder.root))
    if previous is not None:
        names.update(top_level(e.name) for e in previous.modules)
    return {n for n in names if n and n not in local and n not in _IGNORED_TOP}


def refresh(folder: ProjectFolder, registry: WidgetRegistry, *, save: bool = True) -> TrackResult:
    """Probe the dev interpreter, merge every source, and (with ``save``) write the lock if it changed."""
    from ..export.venv import CommandError, dev_python, probe
    from .lock import load_lock, save_lock

    try:
        previous = load_lock(folder.root)
    except ValueError as exc:  # SchemaError
        previous = None
        lock_problem: Problem | None = Problem(
            ERROR, "imports-lock", f"imports.lock.json is invalid and was rebuilt: {exc}"
        )
    else:
        lock_problem = None
    python = dev_python(folder.root, fallback=False)
    dev_venv = python is not None
    env: dict[str, Any] | None
    try:
        env = probe(python or Path(sys.executable), sorted(candidate_modules(folder, registry, previous)))
    except CommandError as exc:
        env = None
        lock_problem = Problem(WARNING, "imports-probe", f"could not inspect the dev Python: {exc}")
    result = track(folder, registry, env, previous=previous, dev_venv=dev_venv)
    if lock_problem is not None:
        result.problems.insert(0, lock_problem)
    if save:
        save_lock(folder.root, result.lock)
    return result


#: Import names whose pip distribution is named differently.
PIP_NAMES = {
    "yaml": "PyYAML",
    "PIL": "pillow",
    "cv2": "opencv-python",
    "sklearn": "scikit-learn",
    "skimage": "scikit-image",
    "bs4": "beautifulsoup4",
    "serial": "pyserial",
    "usb": "pyusb",
    "dateutil": "python-dateutil",
    "win32api": "pywin32",
    "win32con": "pywin32",
    "Crypto": "pycryptodome",
    "OpenGL": "PyOpenGL",
    "docx": "python-docx",
    "pptx": "python-pptx",
    "dotenv": "python-dotenv",
    "magic": "python-magic",
    "attr": "attrs",
    "google.protobuf": "protobuf",
    "visa": "pyvisa",
    "pyvisa": "pyvisa",
}


def pip_name(module: str) -> str:
    """The pip package that most likely provides ``module`` (its top-level name if unknown)."""
    return PIP_NAMES.get(module) or PIP_NAMES.get(top_level(module)) or top_level(module)
