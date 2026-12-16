"""Compile a form's event sheet into ``ui/events_<form>.py``.

The module holds ``class <Form>Events``, a mixin the generated UI class
inherits. Its ``_tks_sheet`` maps each trigger to a method holding the
compiled rows; ``FormBase._tks_fire`` runs them before the Python handler.
In dev runs the runtime interprets ``*.events.json`` instead (same compiler),
so sheet edits apply on the next restart without depending on this file.

For export (``export=True``) the module also gets one ``_tks_ev_*`` method
per routed event, and the UI module is generated to reference those methods
directly, so no ``_tks_dispatch`` call is left in the shipped code.
"""

from __future__ import annotations

from tkstudio_runtime.sheet.compiler import CompiledSheet, Scope, compile_sheet

from ..model.form import Form
from ..model.project import Project
from ..model.validation import ERROR, Problem
from .naming import ev_method, events_class, logic_module
from .uigen import py_literal, with_header

__all__ = ["compile_form_sheet", "events_source", "form_scope", "row_as_python", "sheet_problems"]


def form_scope(project: Project, form: Form, form_classes: dict[str, str] | None = None) -> Scope:
    """The compile scope of ``form`` from the model: widget names, variable owners, forms to open.

    ``form_classes`` maps form id -> logic class name; without it ``form.open`` rows report an error.
    """
    widgets = {node.uid: node.name for node in form.widgets()}
    own = {v.name for v in form.variables}
    app = {v.name for v in project.app_variables}

    def owner(name: str) -> str | None:
        if name in own:
            return "self"
        if name in app:
            return "self.app"
        return None

    classes = {fid: (f"{project.package}.logic.{logic_module(fid)}", cls) for fid, cls in (form_classes or {}).items()}
    return Scope(widgets, form.root.name, owner, set(classes), classes)


def compile_form_sheet(project: Project, form: Form, form_classes: dict[str, str] | None = None) -> CompiledSheet:
    """Compile ``form.sheet``. ``form_classes`` (form id -> logic class name) enables ``form.open``."""
    return compile_sheet(form.sheet, form_scope(project, form, form_classes))


def sheet_problems(form: Form, compiled: CompiledSheet) -> list[Problem]:
    return [
        Problem(ERROR, "sheet-row", f"event sheet row {p.row}: {p.message}", form.meta.id, path=f"sheet.{p.row}")
        for p in compiled.problems
    ]


def events_source(
    project: Project,
    form: Form,
    compiled: CompiledSheet,
    *,
    source: str,
    export: bool = False,
    keys: list[tuple[str, str]] | None = None,
    handlers: dict[tuple[str, str], str] | None = None,
) -> str:
    """The text of ``ui/events_<form>.py``.

    ``keys`` and ``handlers`` come from the UI generator; in export mode each
    key gets a ``_tks_ev_*`` method that runs the rows, then the handler.
    """
    helpers = set(compiled.helpers)
    ev_lines: list[str] = []
    if export:
        for name, event in keys or []:
            method = compiled.triggers.get((name, event))
            handler = (handlers or {}).get((name, event))
            ev_lines.append("")
            ev_lines.append(f"    def {ev_method(name, event)}(self, *args):")
            if method:
                helpers.add("STOP")
                ev_lines.append(f"        if self.{method}(*args) is STOP:")
                ev_lines.append("            return None")
            if handler:
                ev_lines.append(f"        return self.{handler}(*args)")
            else:
                ev_lines.append("        return None")
    lines = [f'"""Compiled event sheet of the {form.meta.class_name} form."""', ""]
    if compiled.uses_math:
        lines.append("import math")
    if helpers:
        lines.append(f"from {project.package}.ui._tks_support import {', '.join(sorted(helpers))}")
    if len(lines) > 2:
        lines += [""]
    lines += ["", f"class {events_class(form)}:"]
    lines.append(f'    """Rows of {form.meta.id}\'s event sheet, compiled to methods."""')
    lines.append("")
    if compiled.triggers:
        lines.append("    _tks_sheet = {")
        for (name, event), method in compiled.triggers.items():
            lines.append(f"        ({py_literal(name)}, {py_literal(event)}): {py_literal(method)},")
        lines.append("    }")
    else:
        lines.append("    _tks_sheet = {}")
    body = compiled.source(indent=1)
    if body:
        lines.append("")
        lines.append(body.rstrip("\n"))
    lines.extend(ev_lines)
    return with_header("\n".join(lines) + "\n", source)


def row_as_python(project: Project, form: Form, row: dict, form_classes: dict[str, str] | None = None) -> list[str]:
    """The statements of one row as plain Python for a handler ("convert row to Python").

    Starts with a local import of the support helpers it uses; ``stop`` becomes ``return``.
    Raises ``ValueError`` when the row does not compile.
    """
    single = dict(row, enabled=True)
    single.pop("kind", None)
    compiled = compile_sheet([single], form_scope(project, form, form_classes))
    if compiled.problems:
        raise ValueError(compiled.problems[0].message)
    (body,) = compiled.methods.values()
    lines = [line[4:] for line in body[2:] if not line.startswith("#ROW ")]
    lines = [line.replace("return STOP", "return") for line in lines]
    helpers = sorted(compiled.helpers - {"STOP"})
    head = [f"from {project.package}.ui._tks_support import {', '.join(helpers)}"] if helpers else []
    if compiled.uses_math:
        head.append("import math")
    return head + lines
