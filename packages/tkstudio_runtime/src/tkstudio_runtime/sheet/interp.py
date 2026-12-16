"""The dev-run event-sheet interpreter.

When TkStudio runs the app (run and wire modes), ``FormBase._tks_dispatch_hook``
points here. For each form class the interpreter reads the form's
``*.events.json``, compiles it with the same compiler the export uses, and
runs the rows for an event before the Python handler. An exception in a row
is re-raised as :class:`SheetRowError`, naming the row.
"""

from __future__ import annotations

import importlib
import json
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .compiler import HELPERS, CompiledSheet, Scope, compile_sheet

__all__ = ["SheetInterpreter", "SheetRowError", "load_rows", "scope_for"]


class SheetRowError(RuntimeError):
    """An event-sheet row raised an exception."""

    def __init__(self, form: str, row: str, exc: BaseException) -> None:
        super().__init__(f"event sheet of form {form!r}, row {row}: {type(exc).__name__}: {exc}")
        self.form = form
        self.row = row


def load_rows(path: Path) -> list[Any]:
    """The rows of an ``*.events.json`` file; ``[]`` if it does not exist."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    rows = data.get("rows") if isinstance(data, dict) else None
    return rows if isinstance(rows, list) else []


def scope_for(form: Any, form_classes: dict[str, tuple[str, str]] | None = None) -> Scope:
    """A compile scope from a live form instance (dev runs have ``_tks_uids``)."""
    widgets = {uid: name for name, uid in getattr(form, "_tks_uids", {}).items()}

    def owner(name: str) -> str | None:
        if hasattr(form, f"var_{name}"):
            return "self"
        app = getattr(form, "app", None)
        if app is not None and hasattr(app, f"var_{name}"):
            return "self.app"
        return None

    classes = form_classes or {}
    return Scope(widgets, getattr(form, "_tks_root", ""), owner, set(classes) or None, classes)


class _Compiled:
    def __init__(self, sheet: CompiledSheet, functions: dict[str, Callable[..., Any]], form_id: str) -> None:
        self.sheet = sheet
        self.functions = functions
        self.form_id = form_id


class SheetInterpreter:
    """Runs event-sheet rows for the forms of one project."""

    def __init__(
        self,
        sheet_file: Callable[[str], Path],
        form_classes: dict[str, tuple[str, str]] | None = None,
        on_problem: Callable[[str, str, str], None] | None = None,
    ) -> None:
        self.sheet_file = sheet_file
        self.form_classes = form_classes or {}
        #: Called with (form id, row id, message) for rows that do not compile.
        self.on_problem = on_problem
        self._cache: dict[type, _Compiled] = {}

    def compiled(self, form: Any) -> _Compiled:
        cls = type(form)
        found = self._cache.get(cls)
        if found is None:
            found = self._cache[cls] = self._compile(form)
        return found

    def _compile(self, form: Any) -> _Compiled:
        form_id = getattr(form, "_tks_form", "") or ""
        rows = load_rows(self.sheet_file(form_id)) if form_id else []
        sheet = compile_sheet(rows, scope_for(form, self.form_classes))
        if self.on_problem is not None:
            for problem in sheet.problems:
                self.on_problem(form_id, problem.row, problem.message)
        base = next((c for c in type(form).__mro__ if c.__name__ == "FormBase"), object)
        support = sys.modules.get(base.__module__)
        namespace: dict[str, Any] = {name: getattr(support, name) for name in HELPERS if hasattr(support, name)}
        if sheet.uses_math:
            namespace["math"] = importlib.import_module("math")
        source = sheet.source(indent=0)
        if source:
            exec(compile(source, f"<event sheet {form_id}>", "exec"), namespace)
        functions = {method: namespace[method] for method in sheet.triggers.values() if method in namespace}
        return _Compiled(sheet, functions, form_id)

    def run_rows(self, form: Any, name: str, event: str, args: tuple[Any, ...]) -> Any:
        """Run the rows for ``(name, event)``; returns their result (``STOP`` or ``None``)."""
        compiled = self.compiled(form)
        method = compiled.sheet.triggers.get((name, event))
        if method is None:
            return None
        try:
            return compiled.functions[method](form, *args)
        except SheetRowError:
            raise
        except Exception as exc:
            tb = exc.__traceback__
            line = None
            while tb is not None:
                if tb.tb_frame.f_code.co_filename == f"<event sheet {compiled.form_id}>":
                    line = tb.tb_lineno
                tb = tb.tb_next
            row = compiled.sheet.row_at(line) if line else None
            raise SheetRowError(compiled.form_id, row or "?", exc) from exc

    def dispatch(self, form: Any, name: str, event: str, handler: str | None, args: tuple[Any, ...]) -> Any:
        """``FormBase._tks_dispatch_hook``: sheet rows, then the Python handler unless a row stopped."""
        result = self.run_rows(form, name, event, args)
        if type(result).__name__ == "_Stop":
            return None
        if handler is None:
            return None
        method = getattr(form, handler, None)
        if method is None:
            raise AttributeError(
                f"{type(form).__name__}.{handler} is not defined; it handles {event!r} on {name!r}. "
                "Save the project in TkStudio to add its stub."
            )
        return method(*args)
