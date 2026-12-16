"""Semantic validation of forms and projects.

Parsing (``from_dict``) checks structure and types. Validation checks
meaning: valid identifiers, unique names and uids, grid overlaps, variable
defaults matching their type, and so on. Results feed the Problems panel, and
export refuses to run while any ``error`` remains.
"""

from __future__ import annotations

import keyword
import re
from dataclasses import dataclass
from typing import Any

from .form import FORM_KINDS, TK_VARIABLE_TYPES, VARIABLE_TYPES, Form, GridCell, Variable, WidgetNode
from .ids import is_uid
from .menu import MENU_KINDS, MenuItem
from .project import EDITOR_MODES, EXPORT_MODES, EXPORT_TARGETS, Project

__all__ = ["Problem", "has_errors", "is_identifier", "validate_form", "validate_project"]

ERROR = "error"
WARNING = "warning"

_STICKY_RE = re.compile(r"^[nsew]*$")
_PY_SPEC_RE = re.compile(r"^>=\s*3\.(\d+)$")
_RESERVED_NAMES = {"app", "master", "root", "self"}
_RESERVED_PREFIXES = ("_tks_", "var_")
MIN_PYTHON_MINOR = 11


@dataclass(frozen=True)
class Problem:
    severity: str
    code: str
    message: str
    form: str | None = None
    uid: str | None = None
    path: str | None = None
    #: Project-relative POSIX path and 1-based line, for problems in source files.
    file: str | None = None
    line: int | None = None

    def __str__(self) -> str:
        loc = self.file and (f"{self.file}:{self.line}" if self.line else self.file)
        where = " ".join(x for x in (self.form and f"[{self.form}]", self.path, loc) if x)
        return f"{self.severity}: {self.code}: {self.message}" + (f" ({where})" if where else "")


def is_identifier(name: object) -> bool:
    return isinstance(name, str) and name.isidentifier() and not keyword.iskeyword(name)


def has_errors(problems: list[Problem]) -> bool:
    return any(pr.severity == ERROR for pr in problems)


def _check_default(var: Variable) -> bool:
    value = var.default
    if var.type == "str":
        return isinstance(value, str)
    if var.type == "int":
        return isinstance(value, int) and not isinstance(value, bool)
    if var.type == "float":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if var.type == "bool":
        return isinstance(value, bool)
    if var.type == "list":
        return isinstance(value, list)
    if var.type == "dict":
        return isinstance(value, dict)
    return False


def _validate_variables(variables: list[Variable], form: str | None, base: str) -> list[Problem]:
    out: list[Problem] = []
    seen: set[str] = set()
    for i, var in enumerate(variables):
        path = f"{base}[{i}]"
        if not is_identifier(var.name):
            out.append(Problem(ERROR, "var-name", f"{var.name!r} is not a valid Python identifier", form, path=path))
        elif var.name in seen:
            out.append(Problem(ERROR, "var-duplicate", f"variable {var.name!r} is declared twice", form, path=path))
        seen.add(var.name)
        if var.type not in VARIABLE_TYPES:
            out.append(Problem(ERROR, "var-type", f"unknown variable type {var.type!r}", form, path=path))
            continue
        if var.tk and var.type not in TK_VARIABLE_TYPES:
            out.append(Problem(ERROR, "var-tk-type", f"{var.type} variables cannot be tk Variables", form, path=path))
        if not _check_default(var):
            out.append(
                Problem(
                    ERROR, "var-default", f"default {var.default!r} does not match type {var.type}", form, path=path
                )
            )
    return out


def _validate_grid_cell(cell: GridCell, form: str, uid: str, path: str) -> list[Problem]:
    out: list[Problem] = []
    if cell.row < 0 or cell.column < 0:
        out.append(Problem(ERROR, "grid-negative", "row and column must be >= 0", form, uid, path))
    if cell.rowspan < 1 or cell.columnspan < 1:
        out.append(Problem(ERROR, "grid-span", "rowspan and columnspan must be >= 1", form, uid, path))
    if not _STICKY_RE.match(cell.sticky) or len(set(cell.sticky)) != len(cell.sticky):
        out.append(
            Problem(
                ERROR,
                "grid-sticky",
                f"sticky {cell.sticky!r} must use each of n, s, e, w at most once",
                form,
                uid,
                path,
            )
        )
    for name in ("padx", "pady"):
        value = getattr(cell, name)
        parts = value if isinstance(value, tuple) else (value,)
        if any(v < 0 for v in parts):
            out.append(Problem(ERROR, "grid-pad", f"{name} must be >= 0", form, uid, path))
    if cell.ipadx < 0 or cell.ipady < 0:
        out.append(Problem(ERROR, "grid-pad", "ipadx and ipady must be >= 0", form, uid, path))
    return out


def _validate_children(node: WidgetNode, form: str, path: str) -> list[Problem]:
    out: list[Problem] = []
    if node.children and node.grid_def is None:
        out.append(
            Problem(ERROR, "not-container", f"{node.name!r} has children but is not a container", form, node.uid, path)
        )
        return out
    occupied: dict[tuple[int, int], str] = {}
    max_row = max_col = 0
    for i, child in enumerate(node.children):
        cpath = f"{path}.children[{i}]"
        if child.grid is None:
            out.append(Problem(ERROR, "grid-missing", f"{child.name!r} has no grid position", form, child.uid, cpath))
            continue
        out.extend(_validate_grid_cell(child.grid, form, child.uid, f"{cpath}.grid"))
        max_row = max(max_row, child.grid.row + child.grid.rowspan)
        max_col = max(max_col, child.grid.column + child.grid.columnspan)
        for cell in child.grid.cells():
            other = occupied.get(cell)
            if other is not None:
                out.append(
                    Problem(
                        ERROR,
                        "grid-overlap",
                        f"{child.name!r} overlaps {other!r} at row {cell[0]}, column {cell[1]}",
                        form,
                        child.uid,
                        f"{cpath}.grid",
                    )
                )
                break
            occupied[cell] = child.name
    if (
        node.grid_def is not None
        and node.children
        and (max_row > len(node.grid_def.rows) or max_col > len(node.grid_def.cols))
    ):
        out.append(
            Problem(
                WARNING,
                "grid-undeclared-track",
                f"children of {node.name!r} use rows/columns beyond its grid definition; they default to weight 0",
                form,
                node.uid,
                f"{path}.grid_def",
            )
        )
    return out


def _validate_menubar(form: Form, uids: set[str]) -> list[Problem]:
    fid = form.meta.id
    out: list[Problem] = []
    for i, top in enumerate(form.menubar):
        if top.kind != "cascade":
            out.append(
                Problem(
                    ERROR,
                    "menu-top",
                    "top-level menubar entries must be menus (cascades)",
                    fid,
                    top.uid,
                    f"menubar[{i}]",
                )
            )
    stack: list[tuple[MenuItem, str]] = [(m, f"menubar[{i}]") for i, m in enumerate(form.menubar)]
    while stack:
        item, path = stack.pop()
        if not is_uid(item.uid):
            out.append(Problem(ERROR, "uid-invalid", f"{item.uid!r} is not a valid uid", fid, item.uid, path))
        elif item.uid in uids:
            out.append(Problem(ERROR, "uid-duplicate", f"uid {item.uid} is used twice", fid, item.uid, path))
        uids.add(item.uid)
        if item.kind not in MENU_KINDS:
            out.append(Problem(ERROR, "menu-kind", f"unknown menu entry kind {item.kind!r}", fid, item.uid, path))
            continue
        if item.kind != "separator" and not item.label.strip():
            out.append(Problem(WARNING, "menu-label", "menu entry has no label", fid, item.uid, path))
        if item.handler is not None and not is_identifier(item.handler):
            out.append(
                Problem(
                    ERROR, "handler-name", f"handler {item.handler!r} is not a valid identifier", fid, item.uid, path
                )
            )
        if (
            item.kind in ("checkbutton", "radiobutton")
            and item.variable is not None
            and not is_identifier(item.variable)
        ):
            out.append(
                Problem(
                    ERROR, "menu-variable", f"variable {item.variable!r} is not a valid identifier", fid, item.uid, path
                )
            )
        if item.children and item.kind != "cascade":
            out.append(Problem(ERROR, "menu-children", "only menus can contain entries", fid, item.uid, path))
        for j, child in enumerate(item.children):
            stack.append((child, f"{path}.children[{j}]"))
    return out


def validate_form(form: Form) -> list[Problem]:
    fid = form.meta.id
    out: list[Problem] = []
    meta = form.meta
    if not is_identifier(meta.id):
        out.append(
            Problem(ERROR, "form-id", f"form id {meta.id!r} must be a valid Python identifier", fid, path="form.id")
        )
    if not is_identifier(meta.class_name):
        out.append(
            Problem(
                ERROR, "form-class", f"class name {meta.class_name!r} is not a valid identifier", fid, path="form.class"
            )
        )
    if meta.kind not in FORM_KINDS:
        out.append(Problem(ERROR, "form-kind", f"kind must be one of {', '.join(FORM_KINDS)}", fid, path="form.kind"))
    if meta.size[0] <= 0 or meta.size[1] <= 0:
        out.append(Problem(ERROR, "form-size", "width and height must be > 0", fid, path="form.size"))
    if form.root.grid is not None:
        out.append(
            Problem(
                WARNING, "root-grid", "the root container's grid position is ignored", fid, form.root.uid, "root.grid"
            )
        )
    if form.root.grid_def is None:
        out.append(Problem(ERROR, "root-container", "the root widget must be a container", fid, form.root.uid, "root"))

    out.extend(_validate_variables(form.variables, fid, "variables"))

    uids: set[str] = set()
    names: set[str] = set()
    # Build paths alongside the walk.
    stack: list[tuple[WidgetNode, str]] = [(form.root, "root")]
    while stack:
        node, path = stack.pop()
        if not is_uid(node.uid):
            out.append(Problem(ERROR, "uid-invalid", f"{node.uid!r} is not a valid uid", fid, node.uid, path))
        elif node.uid in uids:
            out.append(Problem(ERROR, "uid-duplicate", f"uid {node.uid} is used twice", fid, node.uid, path))
        uids.add(node.uid)
        if not is_identifier(node.name):
            out.append(
                Problem(ERROR, "name-invalid", f"{node.name!r} is not a valid Python identifier", fid, node.uid, path)
            )
        elif node.name in _RESERVED_NAMES or node.name.startswith(_RESERVED_PREFIXES):
            out.append(Problem(ERROR, "name-reserved", f"{node.name!r} is reserved", fid, node.uid, path))
        elif node.name in names:
            out.append(
                Problem(ERROR, "name-duplicate", f"widget name {node.name!r} is used twice", fid, node.uid, path)
            )
        names.add(node.name)
        if not node.type:
            out.append(Problem(ERROR, "type-missing", "widget type is empty", fid, node.uid, path))
        for event, binding in node.events.items():
            if binding.handler is not None and not is_identifier(binding.handler):
                out.append(
                    Problem(
                        ERROR,
                        "handler-name",
                        f"handler {binding.handler!r} for {event!r} is not a valid identifier",
                        fid,
                        node.uid,
                        f"{path}.events.{event}",
                    )
                )
        out.extend(_validate_children(node, fid, path))
        for i, child in reversed(list(enumerate(node.children))):
            stack.append((child, f"{path}.children[{i}]"))

    out.extend(_validate_menubar(form, uids))

    for name, binding in form.var_events.items():
        if binding.handler is not None and not is_identifier(binding.handler):
            out.append(
                Problem(
                    ERROR,
                    "handler-name",
                    f"handler {binding.handler!r} for changes to {name!r} is not a valid identifier",
                    fid,
                    path=f"var_events.{name}",
                )
            )

    var_attrs = {f"var_{v.name}" for v in form.variables}
    for handler in form.handlers():
        if handler in names or handler in var_attrs:
            out.append(
                Problem(ERROR, "handler-clash", f"handler {handler!r} has the same name as a widget or variable", fid)
            )
    return out


def validate_project(project: Project, forms: dict[str, Form] | None = None) -> list[Problem]:
    """Validate project settings, and every form in ``forms`` (id -> form) if given."""
    out: list[Problem] = []
    if not project.name.strip():
        out.append(Problem(ERROR, "project-name", "project name is empty", path="name"))
    if not is_identifier(project.package):
        out.append(
            Problem(ERROR, "package-name", f"package {project.package!r} is not a valid identifier", path="package")
        )
    elif project.package != project.package.lower():
        out.append(Problem(WARNING, "package-case", "package names are conventionally lower case", path="package"))
    match = _PY_SPEC_RE.match(project.python.strip())
    if not match:
        out.append(Problem(ERROR, "python-spec", "python must be of the form '>=3.N'", path="python"))
    elif int(match.group(1)) < MIN_PYTHON_MINOR:
        out.append(Problem(ERROR, "python-spec", f"TkStudio requires Python >= 3.{MIN_PYTHON_MINOR}", path="python"))
    if project.editor.mode not in EDITOR_MODES:
        out.append(
            Problem(ERROR, "editor-mode", f"editor mode must be one of {', '.join(EDITOR_MODES)}", path="editor.mode")
        )
    for target, profile in project.export.items():
        path = f"export.{target}"
        if target not in EXPORT_TARGETS:
            out.append(Problem(ERROR, "export-target", f"unknown export target {target!r}", path=path))
        if profile.mode not in EXPORT_MODES:
            out.append(
                Problem(ERROR, "export-mode", f"mode must be one of {', '.join(EXPORT_MODES)}", path=f"{path}.mode")
            )
        for i, (src, dst) in enumerate(profile.data_files):
            if not src.strip() or src.startswith(("/", "\\")) or ".." in src.replace("\\", "/").split("/"):
                out.append(
                    Problem(
                        ERROR, "data-file", f"{src!r} must be a path inside the project", path=f"{path}.data_files[{i}]"
                    )
                )
            if dst.startswith(("/", "\\")) or ".." in dst.replace("\\", "/").split("/"):
                out.append(
                    Problem(ERROR, "data-file", f"destination {dst!r} must be relative", path=f"{path}.data_files[{i}]")
                )
    if len(set(project.forms)) != len(project.forms):
        out.append(Problem(ERROR, "form-duplicate", "a form file is listed twice", path="forms"))
    out.extend(_validate_variables(project.app_variables, None, "app_variables"))

    if forms is not None:
        if project.entry_form not in forms:
            out.append(
                Problem(ERROR, "entry-form", f"entry form {project.entry_form!r} does not exist", path="entry_form")
            )
        classes: dict[str, str] = {}
        for fid, form in forms.items():
            out.extend(validate_form(form))
            other = classes.get(form.meta.class_name)
            if other is not None:
                out.append(
                    Problem(
                        ERROR,
                        "class-duplicate",
                        f"forms {other!r} and {fid!r} share class {form.meta.class_name!r}",
                        fid,
                    )
                )
            classes[form.meta.class_name] = fid
        app_names = {v.name for v in project.app_variables}
        for fid, form in forms.items():
            for var in form.variables:
                if var.name in app_names:
                    out.append(
                        Problem(
                            WARNING,
                            "var-shadows-app",
                            f"form variable {var.name!r} hides the app variable of the same name in this form",
                            fid,
                        )
                    )
            known = {v.name for v in form.variables} | app_names
            for name in form.var_events:
                if name not in known:
                    out.append(
                        Problem(
                            WARNING,
                            "var-event-unknown",
                            f"a handler is bound to changes of {name!r}, which is not a declared variable",
                            fid,
                            path=f"var_events.{name}",
                        )
                    )
        entry = forms.get(project.entry_form)
        if entry is not None and entry.meta.kind != "root":
            out.append(Problem(ERROR, "entry-kind", "the entry form must have kind 'root'", project.entry_form))
        for fid, form in forms.items():
            if fid != project.entry_form and form.meta.kind == "root":
                out.append(Problem(ERROR, "multiple-roots", "only the entry form may have kind 'root'", fid))
    return out


def problems_as_dicts(problems: list[Problem]) -> list[dict[str, Any]]:
    return [pr.__dict__.copy() for pr in problems]
