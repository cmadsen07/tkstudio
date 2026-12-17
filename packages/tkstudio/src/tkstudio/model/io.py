"""Reading and writing project folders.

All writes are atomic: content goes to a temporary file in the target folder,
is flushed to disk, and then replaces the original with ``os.replace``. A crash
mid-save leaves either the old or the new file, never a truncated one.
"""

from __future__ import annotations

import contextlib
import json
import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

from .errors import NotFoundError, SchemaError
from .form import Form
from .project import Project
from .schema import load_form_dict, load_project_dict
from .sheet import rows_from_dict, rows_to_dict, sheet_path
from .validation import Problem, is_identifier, validate_project

__all__ = [
    "FORM_SUFFIX",
    "PROJECT_SUFFIX",
    "ProjectFolder",
    "atomic_write_text",
    "dump_json",
    "read_json",
]

PROJECT_SUFFIX = ".tkproj"
FORM_SUFFIX = ".form.json"

_GITIGNORE = """\
# TkStudio: build output, venvs and caches are disposable
.tkstudio/*
!.tkstudio/imports.lock.json
__pycache__/
*.pyc
dist/
"""


def atomic_write_text(path: Path, text: str) -> None:
    """Write ``text`` (UTF-8, ``\\n`` newlines) to ``path`` atomically."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(tmp)
        raise


def dump_json(data: Any) -> str:
    """Stable JSON text: 2-space indent, insertion order kept, trailing newline."""
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def read_json(path: Path) -> Any:
    try:
        text = Path(path).read_text(encoding="utf-8")
    except FileNotFoundError:
        raise NotFoundError(f"file not found: {path}") from None
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise SchemaError(f"invalid JSON at line {exc.lineno}, column {exc.colno}: {exc.msg}", str(path)) from None


def _posix_rel(path: str) -> PurePosixPath:
    rel = PurePosixPath(path.replace("\\", "/"))
    if rel.is_absolute() or ".." in rel.parts:
        raise SchemaError(f"path {path!r} must be relative and inside the project")
    return rel


@dataclass
class ProjectFolder:
    """A project on disk: the ``.tkproj`` file plus its forms.

    ``forms`` maps form id -> :class:`Form`; ``form_paths`` maps form id -> the
    POSIX path (relative to ``root``) it is stored at.
    """

    root: Path
    project_file: Path
    project: Project
    forms: dict[str, Form] = field(default_factory=dict)
    form_paths: dict[str, str] = field(default_factory=dict)
    migrated: set[str] = field(default_factory=set)

    # ------------------------------------------------------------------ create

    @classmethod
    def create(cls, root: Path, name: str, package: str | None = None, *, ttk_theme: str = "clam") -> ProjectFolder:
        """Create a new project folder with one empty ``main`` form.

        Refuses to touch a folder that already holds a ``.tkproj`` file.
        """
        root = Path(root).resolve()
        package = package or "".join(ch if ch.isalnum() else "_" for ch in name.lower()).strip("_") or "app"
        if not is_identifier(package):
            raise ValueError(f"package name {package!r} is not a valid Python identifier")
        if root.exists() and any(root.glob(f"*{PROJECT_SUFFIX}")):
            raise FileExistsError(f"{root} already contains a TkStudio project")

        form = Form.new("main", "MainForm", title=name)
        project = Project(
            name=name, package=package, entry_form="main", forms=["forms/main.form.json"], ttk_theme=ttk_theme
        )
        project.export["windows"].version_info.product = name

        folder = cls(
            root=root,
            project_file=root / f"{package}{PROJECT_SUFFIX}",
            project=project,
            forms={"main": form},
            form_paths={"main": "forms/main.form.json"},
        )
        pkg = root / "src" / package
        for sub in ("ui", "logic"):
            (pkg / sub).mkdir(parents=True, exist_ok=True)
            init = pkg / sub / "__init__.py"
            if not init.exists():
                atomic_write_text(init, "")
        if not (pkg / "__init__.py").exists():
            atomic_write_text(pkg / "__init__.py", f'"""{name}."""\n')
        (root / "assets").mkdir(exist_ok=True)
        (root / ".tkstudio").mkdir(exist_ok=True)
        gitignore = root / ".gitignore"
        if not gitignore.exists():
            atomic_write_text(gitignore, _GITIGNORE)
        folder.save()
        return folder

    # -------------------------------------------------------------------- load

    @classmethod
    def find_project_file(cls, path: Path) -> Path:
        path = Path(path)
        if path.is_file():
            if path.suffix != PROJECT_SUFFIX:
                raise NotFoundError(f"{path} is not a {PROJECT_SUFFIX} file")
            return path.resolve()
        candidates = sorted(path.glob(f"*{PROJECT_SUFFIX}"))
        if not candidates:
            raise NotFoundError(f"no {PROJECT_SUFFIX} file in {path}")
        if len(candidates) > 1:
            names = ", ".join(c.name for c in candidates)
            raise NotFoundError(f"several project files in {path}: {names}; open one explicitly")
        return candidates[0].resolve()

    @classmethod
    def open(cls, path: Path) -> ProjectFolder:
        """Open a project from its folder or ``.tkproj`` file.

        Older schemas are migrated in memory; the ids of migrated documents are
        listed in ``migrated`` ("project" or a form id) and saved on next save.
        """
        project_file = cls.find_project_file(path)
        root = project_file.parent
        project, project_migrated = load_project_dict(read_json(project_file))
        folder = cls(root=root, project_file=project_file, project=project)
        if project_migrated:
            folder.migrated.add("project")
        for rel in project.forms:
            form_path = root / _posix_rel(rel)
            try:
                form, form_migrated = load_form_dict(read_json(form_path))
            except SchemaError as exc:
                raise SchemaError(str(exc), rel) from None
            fid = form.meta.id
            if fid in folder.forms:
                raise SchemaError(f"form id {fid!r} is used by both {folder.form_paths[fid]} and {rel}")
            folder.forms[fid] = form
            folder.form_paths[fid] = str(_posix_rel(rel))
            sheet_file = root / _posix_rel(sheet_path(rel))
            if sheet_file.is_file():
                try:
                    form.sheet = rows_from_dict(read_json(sheet_file), sheet_path(rel))
                except SchemaError as exc:
                    raise SchemaError(str(exc), sheet_path(rel)) from None
            if form_migrated:
                folder.migrated.add(fid)
        return folder

    # -------------------------------------------------------------------- save

    def form_file(self, form_id: str) -> Path:
        return self.root / _posix_rel(self.form_paths[form_id])

    def save(self, form_ids: set[str] | None = None) -> None:
        """Write the project file and the given forms (all forms if ``None``)."""
        self.project.forms = [self.form_paths[fid] for fid in self.form_paths]
        targets = set(self.forms) if form_ids is None else set(form_ids)
        for fid in sorted(targets):
            atomic_write_text(self.form_file(fid), dump_json(self.forms[fid].to_dict()))
            sheet_file = self.root / _posix_rel(sheet_path(self.form_paths[fid]))
            if self.forms[fid].sheet or sheet_file.exists():
                atomic_write_text(sheet_file, dump_json(rows_to_dict(self.forms[fid].sheet)))
        atomic_write_text(self.project_file, dump_json(self.project.to_dict()))
        self.migrated.clear()

    # ------------------------------------------------------------------- forms

    def add_form(self, form: Form, rel_path: str | None = None) -> None:
        fid = form.meta.id
        if fid in self.forms:
            raise ValueError(f"form {fid!r} already exists")
        rel = rel_path or f"forms/{fid}.form.json"
        if rel in self.form_paths.values():
            raise ValueError(f"{rel} is already used by another form")
        self.forms[fid] = form
        self.form_paths[fid] = str(_posix_rel(rel))

    def remove_form(self, form_id: str, *, delete_file: bool = False) -> None:
        if form_id == self.project.entry_form:
            raise ValueError("cannot remove the entry form")
        path = self.form_file(form_id)
        del self.forms[form_id]
        del self.form_paths[form_id]
        if delete_file and path.exists():
            path.unlink()

    def validate(self) -> list[Problem]:
        return validate_project(self.project, self.forms)
