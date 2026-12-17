"""Just enough of a project's ``.tkproj`` for dev runs (standard library only).

The runtime never imports the designer, so it reads the few settings it needs
straight from the JSON files.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

__all__ = ["ProjectInfo", "ProjectLoadError", "load_project"]


class ProjectLoadError(Exception):
    """The project folder or its files cannot be used."""


@dataclass
class ProjectInfo:
    root: Path
    package: str
    entry_form: str
    ttk_theme: str = ""
    #: form id -> class name of the form's logic class
    forms: dict[str, str] = field(default_factory=dict)
    #: form id -> project-relative path of its form file
    form_files: dict[str, str] = field(default_factory=dict)
    #: Project-relative custom widget folders (on ``sys.path`` in dev runs).
    custom_widgets: list[str] = field(default_factory=list)

    @property
    def src(self) -> Path:
        return self.root / "src"

    @property
    def import_paths(self) -> list[Path]:
        """``src/`` then each custom widget folder that exists."""
        paths = [self.src]
        for rel in self.custom_widgets:
            path = (self.root / rel).resolve()
            if path.is_dir() and path not in paths:
                paths.append(path)
        return paths

    def ui_module(self, form: str) -> str:
        return f"{self.package}.ui.ui_{form}"

    def logic_module(self, form: str) -> str:
        return f"{self.package}.logic.{form}"

    def sheet_file(self, form: str) -> Path:
        """``forms/<id>.events.json``: the form's event sheet (next to its form file)."""
        rel = self.form_files.get(form, f"forms/{form}.form.json")
        name = rel.rsplit("/", 1)[-1]
        base = name[: -len(".form.json")] if name.endswith(".form.json") else name.rsplit(".", 1)[0]
        return (
            self.root / rel.rsplit("/", 1)[0] / f"{base}.events.json"
            if "/" in rel
            else self.root / f"{base}.events.json"
        )

    def ui_file(self, form: str) -> Path:
        return self.src / self.package / "ui" / f"ui_{form}.py"


def _project_file(path: Path) -> Path:
    if path.is_file():
        return path
    if not path.is_dir():
        raise ProjectLoadError(f"{path} does not exist")
    found = sorted(path.glob("*.tkproj"))
    if len(found) != 1:
        raise ProjectLoadError(f"{path} must hold exactly one .tkproj file, found {len(found)}")
    return found[0]


def _read(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ProjectLoadError(f"cannot read {path}: {exc}") from None
    if not isinstance(data, dict):
        raise ProjectLoadError(f"{path} is not a JSON object")
    return data


def load_project(path: Path) -> ProjectInfo:
    """Read a project folder or ``.tkproj`` file."""
    pfile = _project_file(Path(path))
    data = _read(pfile)
    package = data.get("package")
    if not isinstance(package, str) or not package.isidentifier():
        raise ProjectLoadError(f"{pfile.name}: 'package' is missing or not a Python identifier")
    info = ProjectInfo(
        root=pfile.parent.resolve(),
        package=package,
        entry_form=str(data.get("entry_form") or "main"),
        ttk_theme=str(data.get("ttk_theme") or ""),
        custom_widgets=[str(r) for r in data.get("custom_widgets") or [] if isinstance(r, str)],
    )
    for rel in data.get("forms") or []:
        if not isinstance(rel, str):
            continue
        form = _read(info.root / rel).get("form") or {}
        fid, cls = form.get("id"), form.get("class")
        if isinstance(fid, str) and isinstance(cls, str):
            info.forms[fid] = cls
            info.form_files[fid] = rel
    return info
