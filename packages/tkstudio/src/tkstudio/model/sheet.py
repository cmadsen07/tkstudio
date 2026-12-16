"""Event-sheet documents (``forms/<id>.events.json``) on the designer side.

Rows stay plain JSON dicts (the shape the runtime compiler reads), held on
:attr:`Form.sheet`. This module loads and saves them, makes new rows, and
rewrites references when a widget or variable is renamed.
"""

from __future__ import annotations

import copy
from pathlib import PurePosixPath
from typing import Any

from tkstudio_runtime.sheet.expr import ExprError, rename_refs

from .errors import SchemaError
from .ids import new_uid

__all__ = [
    "SHEET_SCHEMA",
    "new_row",
    "rename_variable_in_rows",
    "rename_widget_in_rows",
    "rows_from_dict",
    "rows_to_dict",
    "sheet_path",
]

SHEET_SCHEMA = 1
#: Action fields that hold expressions (``$var`` and ``@widget.prop`` may appear in them).
EXPR_FIELDS = ("value", "title", "message")


def sheet_path(form_path: str) -> str:
    """``forms/main.form.json`` -> ``forms/main.events.json``."""
    path = PurePosixPath(form_path)
    name = path.name
    base = name[: -len(".form.json")] if name.endswith(".form.json") else path.stem
    return str(path.with_name(f"{base}.events.json"))


def new_row(trigger: dict[str, Any] | None = None, *, kind: str = "row", comment: str = "") -> dict[str, Any]:
    """A new enabled row (or a group header with ``kind="group"``)."""
    row: dict[str, Any] = {"id": "r" + new_uid()[-8:].lower(), "enabled": True}
    if kind == "group":
        row["kind"] = "group"
        row["comment"] = comment or "Group"
        return row
    row["comment"] = comment
    row["trigger"] = copy.deepcopy(trigger) if trigger else {"kind": "form", "event": "opened"}
    row["conditions"] = []
    row["actions"] = []
    return row


def rows_to_dict(rows: list[dict[str, Any]]) -> dict[str, Any]:
    return {"schema": SHEET_SCHEMA, "rows": copy.deepcopy(rows)}


def rows_from_dict(data: Any, path: str = "") -> list[dict[str, Any]]:
    if not isinstance(data, dict):
        raise SchemaError("an event sheet must be a JSON object", path)
    schema = data.get("schema", SHEET_SCHEMA)
    if schema != SHEET_SCHEMA:
        raise SchemaError(f"expected event-sheet schema {SHEET_SCHEMA}, got {schema}", path)
    rows = data.get("rows", [])
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        raise SchemaError("rows must be a list of objects", path)
    return copy.deepcopy(rows)


def _rewrite(rows: list[dict[str, Any]], kind: str, old: str, new: str) -> bool:
    changed = False

    def fix(text: Any) -> Any:
        nonlocal changed
        if not isinstance(text, str):
            return text
        try:
            out = rename_refs(text, kind, old, new)
        except ExprError:
            return text
        if out != text:
            changed = True
        return out

    for row in rows:
        for cond in row.get("conditions") or []:
            if isinstance(cond, dict):
                cond["expr"] = fix(cond.get("expr"))
        for block in ("actions", "else"):
            for action in row.get(block) or []:
                if not isinstance(action, dict):
                    continue
                for key in EXPR_FIELDS:
                    if key in action:
                        action[key] = fix(action[key])
                if kind == "var" and action.get("var") == old:
                    action["var"] = new
                    changed = True
        trigger = row.get("trigger")
        is_var_trigger = isinstance(trigger, dict) and trigger.get("kind") == "var.changed"
        if kind == "var" and is_var_trigger and trigger.get("var") == old:
            trigger["var"] = new
            changed = True
    return changed


def rename_widget_in_rows(rows: list[dict[str, Any]], old: str, new: str) -> bool:
    """Rewrite ``@old.prop`` in every expression. Actions name widgets by uid, so they need nothing."""
    return _rewrite(rows, "prop", old, new)


def rename_variable_in_rows(rows: list[dict[str, Any]], old: str, new: str) -> bool:
    """Rewrite ``$old``, ``var.changed`` triggers and the variable fields of actions."""
    return _rewrite(rows, "var", old, new)
