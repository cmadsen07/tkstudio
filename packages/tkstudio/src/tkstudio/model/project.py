"""Project document model (the ``.tkproj`` file)."""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Any

from . import _parse as p
from .errors import SchemaError
from .form import Variable

__all__ = [
    "EDITOR_MODES",
    "EXPORT_MODES",
    "EXPORT_TARGETS",
    "PROJECT_SCHEMA",
    "EditorSettings",
    "ExportProfile",
    "Project",
    "VersionInfo",
]

PROJECT_SCHEMA = 1
EXPORT_TARGETS = ("windows", "linux")
EXPORT_MODES = ("onefile", "onedir")
EDITOR_MODES = ("builtin", "vscode")


@dataclass
class VersionInfo:
    """Windows version resource fields. Ignored for Linux targets."""

    company: str = ""
    product: str = ""
    description: str = ""
    file_version: str = "1.0.0"
    copyright: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "company": self.company,
            "product": self.product,
            "description": self.description,
            "file_version": self.file_version,
            "copyright": self.copyright,
        }

    @classmethod
    def from_dict(cls, data: Any, path: str) -> VersionInfo:
        d = p.require_mapping(data, path)
        return cls(
            company=p.get_str(d, "company", path, ""),
            product=p.get_str(d, "product", path, ""),
            description=p.get_str(d, "description", path, ""),
            file_version=p.get_str(d, "file_version", path, "1.0.0"),
            copyright=p.get_str(d, "copyright", path, ""),
        )


@dataclass
class ExportProfile:
    """Export settings for one target OS."""

    mode: str = "onefile"
    console: bool = False
    icon: str | None = None
    splash: str | None = None
    version_info: VersionInfo = field(default_factory=VersionInfo)
    data_files: list[tuple[str, str]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "console": self.console,
            "icon": self.icon,
            "splash": self.splash,
            "version_info": self.version_info.to_dict(),
            "data_files": [[src, dst] for src, dst in self.data_files],
        }

    @classmethod
    def from_dict(cls, data: Any, path: str) -> ExportProfile:
        d = p.require_mapping(data, path)
        for key in ("icon", "splash"):
            if d.get(key) is not None and not isinstance(d[key], str):
                raise SchemaError("expected a path string or null", p.join(path, key))
        files_path = p.join(path, "data_files")
        data_files: list[tuple[str, str]] = []
        for i, item in enumerate(p.get_list(d, "data_files", path, [])):
            if not (isinstance(item, list) and len(item) == 2 and all(isinstance(s, str) for s in item)):
                raise SchemaError("expected [source, destination] strings", p.join(files_path, i))
            data_files.append((item[0], item[1]))
        vi = d.get("version_info")
        return cls(
            mode=p.get_str(d, "mode", path, "onefile"),
            console=p.get_bool(d, "console", path, False),
            icon=d.get("icon"),
            splash=d.get("splash"),
            version_info=VersionInfo() if vi is None else VersionInfo.from_dict(vi, p.join(path, "version_info")),
            data_files=data_files,
        )


@dataclass
class EditorSettings:
    mode: str = "builtin"
    vscode_path: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {"mode": self.mode, "vscode_path": self.vscode_path}

    @classmethod
    def from_dict(cls, data: Any, path: str) -> EditorSettings:
        d = p.require_mapping(data, path)
        vs = d.get("vscode_path")
        if vs is not None and not isinstance(vs, str):
            raise SchemaError("expected a path string or null", p.join(path, "vscode_path"))
        return cls(mode=p.get_str(d, "mode", path, "builtin"), vscode_path=vs)


_PROJECT_KEYS = {
    "schema",
    "name",
    "package",
    "python",
    "entry_form",
    "forms",
    "app_variables",
    "custom_widgets",
    "ttk_theme",
    "editor",
    "export",
}


@dataclass
class Project:
    """Project settings. Paths are POSIX-style and relative to the project folder."""

    name: str
    package: str
    python: str = ">=3.11"
    entry_form: str = "main"
    forms: list[str] = field(default_factory=list)
    app_variables: list[Variable] = field(default_factory=list)
    custom_widgets: list[str] = field(default_factory=list)
    ttk_theme: str = "clam"
    editor: EditorSettings = field(default_factory=EditorSettings)
    export: dict[str, ExportProfile] = field(default_factory=dict)
    extra: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for target in EXPORT_TARGETS:
            self.export.setdefault(target, ExportProfile(mode="onefile" if target == "windows" else "onedir"))

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "schema": PROJECT_SCHEMA,
            "name": self.name,
            "package": self.package,
            "python": self.python,
            "entry_form": self.entry_form,
            "forms": list(self.forms),
            "app_variables": [v.to_dict() for v in self.app_variables],
            "custom_widgets": list(self.custom_widgets),
            "ttk_theme": self.ttk_theme,
            "editor": self.editor.to_dict(),
            "export": {k: v.to_dict() for k, v in self.export.items()},
        }
        out.update(copy.deepcopy(self.extra))
        return out

    @classmethod
    def from_dict(cls, data: Any, path: str = "") -> Project:
        d = p.require_mapping(data, path)
        schema = p.get_int(d, "schema", path)
        if schema != PROJECT_SCHEMA:
            raise SchemaError(f"expected schema {PROJECT_SCHEMA}, got {schema}", p.join(path, "schema"))

        def str_list(key: str) -> list[str]:
            items = p.get_list(d, key, path, [])
            for i, item in enumerate(items):
                if not isinstance(item, str):
                    raise SchemaError("expected a string", p.join(p.join(path, key), i))
            return list(items)

        av_path = p.join(path, "app_variables")
        ex_path = p.join(path, "export")
        editor = d.get("editor")
        return cls(
            name=p.get_str(d, "name", path),
            package=p.get_str(d, "package", path),
            python=p.get_str(d, "python", path, ">=3.11"),
            entry_form=p.get_str(d, "entry_form", path, "main"),
            forms=str_list("forms"),
            app_variables=[
                Variable.from_dict(v, p.join(av_path, i))
                for i, v in enumerate(p.get_list(d, "app_variables", path, []))
            ],
            custom_widgets=str_list("custom_widgets"),
            ttk_theme=p.get_str(d, "ttk_theme", path, "clam"),
            editor=EditorSettings() if editor is None else EditorSettings.from_dict(editor, p.join(path, "editor")),
            export={
                k: ExportProfile.from_dict(v, p.join(ex_path, k))
                for k, v in p.get_mapping(d, "export", path, {}).items()
            },
            extra=copy.deepcopy(p.extras(d, _PROJECT_KEYS)),
        )
