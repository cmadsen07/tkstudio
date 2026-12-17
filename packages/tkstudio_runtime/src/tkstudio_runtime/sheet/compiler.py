"""Compile a form's event sheet (``forms/<id>.events.json``) to Python methods.

The export compiler writes the result into ``ui/events_<form>.py``; the dev
interpreter (:mod:`.interp`) compiles the same JSON when the app starts and
runs it from memory. Rows for one trigger become one method that runs them
top to bottom::

    def _tks_rows_btn_ok_command(self, *args):
        # Row r1: Enable Save when a name is entered
        if len(sheet_var(self.var_name).strip()) > 0:
            sheet_set(self.btn_save, "state", "normal")
        else:
            sheet_set(self.btn_save, "state", "disabled")

A ``stop`` action returns ``STOP``, which skips later rows and the Python handler.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from .expr import ExprError, Parsed, Ref, parse, translate

__all__ = [
    "ACTIONS",
    "HELPERS",
    "CompiledSheet",
    "Scope",
    "SheetProblem",
    "compile_sheet",
    "method_name",
    "trigger_key",
]

#: Action kind -> (fields that hold expressions, fields that name things).
ACTIONS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "var.set": (("value",), ("var",)),
    "widget.set": (("value",), ("uid", "prop")),
    "widget.show": ((), ("uid",)),
    "widget.hide": ((), ("uid",)),
    "widget.focus": ((), ("uid",)),
    "list.append": (("value",), ("uid",)),
    "list.clear": ((), ("uid",)),
    "msg.show": (("title", "message"), ("level",)),
    "msg.ask": (("title", "message"), ("var",)),
    "call": ((), ("method",)),
    "form.open": ((), ("form", "into")),
    "form.close": (("result",), ()),
    "stop": ((), ()),
}

#: Support helpers compiled code may use; ``ui/events_<form>.py`` imports the ones it needs.
HELPERS = (
    "STOP",
    "sheet_append",
    "sheet_ask",
    "sheet_clear",
    "sheet_focus",
    "sheet_get",
    "sheet_hide",
    "sheet_msg",
    "sheet_outer",
    "sheet_set",
    "sheet_set_var",
    "sheet_show",
    "sheet_var",
)

_MSG_LEVELS = ("info", "warning", "error")


@dataclass
class Scope:
    """What the compiler needs to know about the form."""

    #: widget uid -> attribute name
    widgets: dict[str, str]
    #: the root container's name (form events are keyed by it)
    root: str
    #: variable name -> owner expression (``"self"`` or ``"self.app"``), ``None`` if undeclared
    var_owner: Callable[[str], str | None]
    #: form ids that ``form.open`` may name; ``None`` accepts any
    forms: set[str] | None = None
    #: form id -> (module, class) of its logic class, for ``form.open``
    form_classes: dict[str, tuple[str, str]] = field(default_factory=dict)

    @property
    def names(self) -> set[str]:
        return set(self.widgets.values())


@dataclass
class SheetProblem:
    row: str
    message: str
    severity: str = "error"


@dataclass
class CompiledSheet:
    #: (widget name or ``$var``, event) -> method name
    triggers: dict[tuple[str, str], str] = field(default_factory=dict)
    #: method name -> source lines (indented for a class body)
    methods: dict[str, list[str]] = field(default_factory=dict)
    problems: list[SheetProblem] = field(default_factory=list)
    #: line ranges of each row in :meth:`source`: (first, last, row id), 1-based
    row_lines: list[tuple[int, int, str]] = field(default_factory=list)
    helpers: set[str] = field(default_factory=set)
    uses_math: bool = False
    uses_messagebox: bool = False

    def source(self, indent: int = 1) -> str:
        """All methods as source text, each line indented by ``indent`` levels."""
        pad = "    " * indent
        lines: list[str] = []
        self.row_lines = []
        for name, body in self.methods.items():
            if lines:
                lines.append("")
            for text in body:
                if text.startswith("#ROW "):
                    self.row_lines.append((len(lines) + 1, len(lines) + 1, text[5:]))
                    continue
                lines.append(pad + text if text else "")
                if self.row_lines:
                    first, _last, row = self.row_lines[-1]
                    self.row_lines[-1] = (first, len(lines), row)
            _ = name
        return "\n".join(lines) + ("\n" if lines else "")

    def row_at(self, line: int) -> str | None:
        for first, last, row in self.row_lines:
            if first <= line <= last:
                return row
        return None


def _slug(text: str) -> str:
    out = "".join(ch.lower() if ch.isalnum() else "_" for ch in text.strip("<>$"))
    while "__" in out:
        out = out.replace("__", "_")
    return out.strip("_") or "event"


def method_name(name: str, event: str) -> str:
    """``_tks_rows_<name>_<event>``; variables become ``var_<name>``."""
    base = f"var_{name[1:]}" if name.startswith("$") else name
    return f"_tks_rows_{_slug(base)}_{_slug(event)}"


def trigger_key(trigger: Any, scope: Scope) -> tuple[str, str]:
    """``(widget name or $var, event)`` of a row's trigger. Raises ``ValueError``."""
    if not isinstance(trigger, dict):
        raise ValueError("the row has no trigger")
    kind = trigger.get("kind")
    if kind == "var.changed":
        var = trigger.get("var")
        if not isinstance(var, str) or not var:
            raise ValueError("the trigger names no variable")
        if scope.var_owner(var) is None:
            raise ValueError(f"unknown variable {var!r}")
        return (f"${var}", "changed")
    if kind == "form":
        event = trigger.get("event")
        if event not in ("opened", "closing"):
            raise ValueError("a form trigger is opened or closing")
        return (scope.root, str(event))
    if kind == "event":
        uid, event = trigger.get("uid"), trigger.get("event")
        if not isinstance(event, str) or not event:
            raise ValueError("the trigger names no event")
        name = scope.widgets.get(uid) if isinstance(uid, str) else None
        if name is None:
            raise ValueError("the trigger's widget no longer exists")
        return (name, event)
    raise ValueError(f"unknown trigger kind {kind!r}")


class _RowCompiler:
    def __init__(self, scope: Scope, out: CompiledSheet) -> None:
        self.scope = scope
        self.out = out

    def resolve(self, ref: Ref) -> str:
        if ref.kind == "var":
            owner = self.scope.var_owner(ref.name)
            if owner is None:
                raise ExprError(f"unknown variable ${ref.name}")
            self.out.helpers.add("sheet_var")
            return f"sheet_var({owner}.var_{ref.name})"
        if ref.name not in self.scope.names:
            raise ExprError(f"unknown widget @{ref.name}")
        self.out.helpers.add("sheet_get")
        return f"sheet_get(self.{ref.name}, {ref.prop!r})"

    def expr(self, text: Any, what: str) -> str:
        if isinstance(text, (int, float)) and not isinstance(text, bool):
            text = repr(text)
        if not isinstance(text, str):
            raise ExprError(f"{what} is missing")
        try:
            parsed: Parsed = parse(text)
        except ExprError as exc:
            raise ExprError(f"{what}: {exc}") from None
        if parsed.uses_math:
            self.out.uses_math = True
        try:
            return translate(parsed, self.resolve)
        except ExprError as exc:
            raise ExprError(f"{what}: {exc}") from None

    def widget(self, action: dict[str, Any]) -> str:
        name = self.scope.widgets.get(action.get("uid", ""))
        if name is None:
            raise ExprError(f"{action.get('do')}: the widget no longer exists")
        return name

    def owner(self, var: Any, what: str) -> str:
        if not isinstance(var, str) or not var:
            raise ExprError(f"{what}: no variable chosen")
        owner = self.scope.var_owner(var)
        if owner is None:
            raise ExprError(f"{what}: unknown variable {var!r}")
        return owner

    def action(self, action: Any) -> list[str]:
        if not isinstance(action, dict):
            raise ExprError("an action is not an object")
        do = action.get("do")
        h = self.out.helpers
        if do == "var.set":
            owner = self.owner(action.get("var"), "var.set")
            h.add("sheet_set_var")
            return [f"sheet_set_var({owner}, {action['var']!r}, {self.expr(action.get('value'), 'value')})"]
        if do == "widget.set":
            name = self.widget(action)
            prop = action.get("prop")
            if not isinstance(prop, str) or not prop.isidentifier():
                raise ExprError("widget.set: no property chosen")
            value = self.expr(action.get("value"), "value")
            if prop == "visible":
                h.update(("sheet_set", "sheet_outer"))
                return [f"sheet_set(sheet_outer(self, {name!r}), 'visible', {value})"]
            h.add("sheet_set")
            return [f"sheet_set(self.{name}, {prop!r}, {value})"]
        if do in ("widget.show", "widget.hide"):
            name = self.widget(action)
            helper = "sheet_show" if do == "widget.show" else "sheet_hide"
            h.update((helper, "sheet_outer"))
            return [f"{helper}(sheet_outer(self, {name!r}))"]
        if do == "widget.focus":
            h.add("sheet_focus")
            return [f"sheet_focus(self.{self.widget(action)})"]
        if do == "list.append":
            name = self.widget(action)
            h.add("sheet_append")
            return [f"sheet_append(self.{name}, {self.expr(action.get('value'), 'value')})"]
        if do == "list.clear":
            h.add("sheet_clear")
            return [f"sheet_clear(self.{self.widget(action)})"]
        if do == "msg.show":
            level = action.get("level", "info")
            if level not in _MSG_LEVELS:
                raise ExprError(f"msg.show: level must be one of {', '.join(_MSG_LEVELS)}")
            title = self.expr(action.get("title", "''"), "title")
            message = self.expr(action.get("message"), "message")
            h.add("sheet_msg")
            self.out.uses_messagebox = True
            return [f"sheet_msg(self, {level!r}, {title}, {message})"]
        if do == "msg.ask":
            owner = self.owner(action.get("var"), "msg.ask")
            title = self.expr(action.get("title", "''"), "title")
            message = self.expr(action.get("message"), "message")
            h.update(("sheet_ask", "sheet_set_var"))
            self.out.uses_messagebox = True
            return [f"sheet_set_var({owner}, {action['var']!r}, sheet_ask(self, {title}, {message}))"]
        if do == "call":
            method = action.get("method")
            if not isinstance(method, str) or not method.isidentifier() or method.startswith("_"):
                raise ExprError("call: the method must be a public method name of the form class")
            return [f"self.{method}()"]
        if do == "form.open":
            form = action.get("form")
            if not isinstance(form, str) or not form:
                raise ExprError("form.open: no form chosen")
            if self.scope.forms is not None and form not in self.scope.forms:
                raise ExprError(f"form.open: unknown form {form!r}")
            target = self.scope.form_classes.get(form)
            if target is None:
                raise ExprError(f"form.open: form {form!r} cannot be opened")
            module, cls = target
            into = action.get("into")
            if not into:
                return [f"from {module} import {cls}", f"self.open_form({cls})"]
            owner = self.owner(into, "form.open")
            h.add("sheet_set_var")
            return [f"from {module} import {cls}", f"sheet_set_var({owner}, {into!r}, self.open_form({cls}))"]
        if do == "form.close":
            result = action.get("result")
            if result is None or (isinstance(result, str) and not result.strip()):
                return ["self.close_form()"]
            return [f"self.close_form({self.expr(result, 'result')})"]
        if do == "stop":
            h.add("STOP")
            return ["return STOP"]
        raise ExprError(f"unknown action {do!r}")

    def block(self, actions: Any) -> list[str]:
        lines: list[str] = []
        for action in actions or []:
            lines.extend(self.action(action))
            if lines and lines[-1] == "return STOP":
                break
        return lines or ["pass"]

    def row(self, row: dict[str, Any]) -> list[str]:
        conditions = [
            self.expr(c.get("expr") if isinstance(c, dict) else c, f"condition {i + 1}")
            for i, c in enumerate(row.get("conditions") or [])
        ]
        then = self.block(row.get("actions"))
        otherwise = self.block(row.get("else")) if row.get("else") else None
        if not conditions:
            return then
        test = " and ".join(f"({c})" for c in conditions) if len(conditions) > 1 else conditions[0]
        lines = [f"if {test}:"] + ["    " + line for line in then]
        if otherwise is not None:
            lines += ["else:"] + ["    " + line for line in otherwise]
        return lines


def compile_sheet(rows: list[Any], scope: Scope) -> CompiledSheet:
    """Compile enabled rows (group headers and disabled rows are skipped).

    A row with an error is left out and reported in ``problems``; the rest still compile.
    """
    out = CompiledSheet()
    rc = _RowCompiler(scope, out)
    bodies: dict[tuple[str, str], list[str]] = {}
    for index, row in enumerate(rows or []):
        if not isinstance(row, dict):
            continue
        row_id = str(row.get("id") or f"#{index + 1}")
        if row.get("kind") == "group" or not row.get("enabled", True):
            continue
        try:
            key = trigger_key(row.get("trigger"), scope)
        except ValueError as exc:
            out.problems.append(SheetProblem(row_id, str(exc)))
            continue
        helpers_before = set(out.helpers)
        try:
            lines = rc.row(row)
        except ExprError as exc:
            out.helpers = helpers_before
            out.problems.append(SheetProblem(row_id, str(exc)))
            continue
        comment = str(row.get("comment") or "").replace("\n", " ").strip()
        body = bodies.setdefault(key, [])
        body.append(f"#ROW {row_id}")
        body.append(f"# Row {row_id}" + (f": {comment}" if comment else ""))
        body.extend(lines)
    used: set[str] = set()
    for (name, event), body in bodies.items():
        method = method_name(name, event)
        n = 2
        while method in used:
            method = f"{method_name(name, event)}_{n}"
            n += 1
        used.add(method)
        out.triggers[(name, event)] = method
        what = f"changes to {name[1:]}" if name.startswith("$") else f"{event} on {name}"
        out.methods[method] = [
            f"def {method}(self, *args):",
            f'    """Event sheet: {what}."""',
            *[("    " + line) if not line.startswith("#ROW ") else line for line in body],
        ]
    return out
