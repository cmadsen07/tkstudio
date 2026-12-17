"""``.tkstudio/imports.lock.json``: the tracked imports of a project.

The lock is the one file under ``.tkstudio/`` that belongs in git. It drives
the dev venv, the build venv and the PyInstaller spec. Its content is sorted
and carries no timestamps or line numbers, so it only changes when the
project's imports do.
"""

from __future__ import annotations

import copy
import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..model import _parse as p
from ..model.errors import SchemaError
from ..model.io import atomic_write_text, dump_json

__all__ = [
    "DEFAULT_EXCLUDES",
    "KINDS",
    "LOCK_FILE",
    "LOCK_SCHEMA",
    "SOURCES",
    "STATUSES",
    "ImportsLock",
    "ModuleEntry",
    "load_lock",
    "save_lock",
]

LOCK_SCHEMA = 1
LOCK_FILE = ".tkstudio/imports.lock.json"

KINDS = ("stdlib", "third-party", "local", "unresolved")
SOURCES = ("design", "static", "runtime", "manual")
#: auto: bundled because something uses it. hidden: also passed to PyInstaller
#: as a hidden import. pinned: kept even when nothing uses it any more.
#: excluded: passed to PyInstaller as an exclude.
STATUSES = ("auto", "hidden", "pinned", "excluded")

#: Excluded from every build unless the project removes them (Imports panel).
DEFAULT_EXCLUDES = (
    "PySide2",
    "PySide6",
    "PyQt5",
    "PyQt6",
    "IPython",
    "jupyter_client",
    "jupyter_core",
    "ipykernel",
    "notebook",
    "tkinter.test",
    "lib2to3",
    "pydoc_data",
    "matplotlib.backends.backend_qtagg",
    "matplotlib.backends.backend_qt5agg",
    "matplotlib.backends.backend_qtcairo",
    "matplotlib.backends.backend_qt5cairo",
    "matplotlib.backends.backend_qt",
    "matplotlib.backends.backend_qt5",
    "matplotlib.backends.backend_gtk3agg",
    "matplotlib.backends.backend_gtk3cairo",
    "matplotlib.backends.backend_gtk4agg",
    "matplotlib.backends.backend_gtk4cairo",
    "matplotlib.backends.backend_wxagg",
    "matplotlib.backends.backend_wxcairo",
    "matplotlib.backends.backend_wx",
    "matplotlib.backends.backend_macosx",
    "matplotlib.backends.backend_webagg",
    "matplotlib.backends.backend_nbagg",
)


@dataclass
class ModuleEntry:
    name: str
    kind: str
    source: list[str] = field(default_factory=list)
    status: str = "auto"
    dist: str | None = None

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"name": self.name, "kind": self.kind, "source": sorted(set(self.source))}
        if self.dist:
            out["dist"] = self.dist
        out["status"] = self.status
        return out

    @classmethod
    def from_dict(cls, data: Any, path: str) -> ModuleEntry:
        d = p.require_mapping(data, path)
        kind = p.get_str(d, "kind", path, "stdlib")
        status = p.get_str(d, "status", path, "auto")
        if kind not in KINDS:
            raise SchemaError(f"unknown kind {kind!r}", p.join(path, "kind"))
        if status not in STATUSES:
            raise SchemaError(f"unknown status {status!r}", p.join(path, "status"))
        source = p.get_list(d, "source", path, [])
        if not all(isinstance(s, str) for s in source):
            raise SchemaError("expected a list of strings", p.join(path, "source"))
        dist = d.get("dist")
        if dist is not None and not isinstance(dist, str):
            raise SchemaError("expected a string", p.join(path, "dist"))
        return cls(name=p.get_str(d, "name", path), kind=kind, source=list(source), status=status, dist=dist)


def _str_list(d: dict[str, Any], key: str, path: str) -> list[str]:
    items = p.get_list(d, key, path, [])
    for i, item in enumerate(items):
        if not isinstance(item, str):
            raise SchemaError("expected a string", p.join(p.join(path, key), i))
    return list(items)


@dataclass
class ImportsLock:
    #: Python minor version of the dev venv the lock was made with, e.g. "3.12".
    python: str | None = None
    #: distribution -> pinned version
    distributions: dict[str, str] = field(default_factory=dict)
    modules: list[ModuleEntry] = field(default_factory=list)
    excludes: list[str] = field(default_factory=lambda: list(DEFAULT_EXCLUDES))
    manual_include: list[str] = field(default_factory=list)
    manual_exclude: list[str] = field(default_factory=list)
    extra: dict[str, Any] = field(default_factory=dict)

    def entry(self, name: str) -> ModuleEntry | None:
        for e in self.modules:
            if e.name == name:
                return e
        return None

    # ----------------------------------------------------------- what a build uses

    def hiddenimports(self) -> list[str]:
        names = {e.name for e in self.modules if e.status == "hidden"}
        names.update(self.manual_include)
        return sorted(names - set(self.all_excludes()))

    def all_excludes(self) -> list[str]:
        names = set(self.excludes) | set(self.manual_exclude)
        names.update(e.name for e in self.modules if e.status == "excluded")
        return sorted(names)

    def build_distributions(self) -> dict[str, str]:
        """Distributions a build venv installs: those of third-party modules that are not excluded."""
        wanted = {e.dist for e in self.modules if e.kind == "third-party" and e.dist and e.status != "excluded"}
        return {d: v for d, v in sorted(self.distributions.items()) if d in wanted}

    def requirements(self) -> list[str]:
        return [f"{d}=={v}" for d, v in self.build_distributions().items()]

    def env_hash(self, extra: str = "") -> str:
        """Hash of what a venv built from this lock contains (for reuse checks)."""
        text = json.dumps([self.python, self.requirements(), extra], sort_keys=True)
        return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]

    # ----------------------------------------------------------------- serialise

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "schema": LOCK_SCHEMA,
            "python": self.python,
            "distributions": dict(sorted(self.distributions.items())),
            "modules": [e.to_dict() for e in sorted(self.modules, key=lambda e: e.name)],
            "excludes": sorted(set(self.excludes)),
            "manual": {"include": sorted(set(self.manual_include)), "exclude": sorted(set(self.manual_exclude))},
        }
        out.update(copy.deepcopy(self.extra))
        return out

    @classmethod
    def from_dict(cls, data: Any, path: str = "") -> ImportsLock:
        d = p.require_mapping(data, path)
        schema = p.get_int(d, "schema", path)
        if schema != LOCK_SCHEMA:
            raise SchemaError(f"expected schema {LOCK_SCHEMA}, got {schema}", p.join(path, "schema"))
        python = d.get("python")
        if python is not None and not isinstance(python, str):
            raise SchemaError("expected a string or null", p.join(path, "python"))
        dists = p.get_mapping(d, "distributions", path, {})
        for k, v in dists.items():
            if not isinstance(v, str):
                raise SchemaError("expected a version string", p.join(p.join(path, "distributions"), k))
        mod_path = p.join(path, "modules")
        manual_path = p.join(path, "manual")
        manual = p.get_mapping(d, "manual", path, {})
        return cls(
            python=python,
            distributions=dict(dists),
            modules=[
                ModuleEntry.from_dict(m, p.join(mod_path, i)) for i, m in enumerate(p.get_list(d, "modules", path, []))
            ],
            excludes=_str_list(d, "excludes", path) if "excludes" in d else list(DEFAULT_EXCLUDES),
            manual_include=_str_list(manual, "include", manual_path),
            manual_exclude=_str_list(manual, "exclude", manual_path),
            extra=copy.deepcopy(p.extras(d, {"schema", "python", "distributions", "modules", "excludes", "manual"})),
        )


def load_lock(root: Path) -> ImportsLock | None:
    """The project's lock, or ``None`` if it has none yet. Raises :class:`SchemaError` if it is invalid."""
    path = Path(root) / LOCK_FILE
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise SchemaError(f"{LOCK_FILE} is not valid JSON: {exc.msg}") from None
    return ImportsLock.from_dict(data)


def save_lock(root: Path, lock: ImportsLock) -> bool:
    """Write the lock if its content changed. Returns whether it was written."""
    path = Path(root) / LOCK_FILE
    text = dump_json(lock.to_dict())
    try:
        if path.read_text(encoding="utf-8") == text:
            return False
    except FileNotFoundError:
        pass
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_text(path, text)
    return True
