"""Live variable values for the designer's Variables panel (run and wire modes).

Every tk Variable a form or the app state declares (``var_<name>``) is traced,
and each write is sent as ``var.changed``. Plain variables cannot be traced,
so their values are sampled on each report instead.
"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from typing import Any

__all__ = ["VarWatch", "describe_value"]

MAX_VALUE_CHARS = 200


def describe_value(value: Any) -> str:
    """A short display string for a variable's value."""
    try:
        text = repr(value)
    except Exception as exc:  # a broken __repr__ in user data
        text = f"<unprintable {type(value).__name__}: {exc}>"
    return text if len(text) <= MAX_VALUE_CHARS else text[: MAX_VALUE_CHARS - 1] + "…"


def _read(var: Any) -> str:
    if isinstance(var, tk.Variable):
        try:
            return describe_value(var.get())
        except (tk.TclError, ValueError) as exc:
            # IntVar/DoubleVar holding text that is not a number.
            raw = var._tk.globalgetvar(var._name)  # type: ignore[attr-defined]
            return f"{describe_value(raw)} (invalid: {exc})"
    return describe_value(var)


def _variables(obj: Any) -> dict[str, Any]:
    return {k[4:]: v for k, v in vars(obj).items() if k.startswith("var_")}


class VarWatch:
    """Sends ``var.changed`` for the variables of every form it is given."""

    def __init__(self, send: Callable[..., None]) -> None:
        self.send = send
        self._apps: set[int] = set()
        #: (form id, scope, name) -> last value sent, for plain variables.
        self._plain: dict[tuple[str, str, str], tuple[Any, str]] = {}

    def add_form(self, form: Any) -> None:
        form_id = getattr(form, "_tks_form", "") or type(form).__name__
        self._watch(form, form_id, "form")
        app = getattr(form, "app", None)
        if app is not None and id(app) not in self._apps:
            self._apps.add(id(app))
            self._watch(app, "", "app")

    def _watch(self, owner: Any, form_id: str, scope: str) -> None:
        for name, var in _variables(owner).items():
            value = _read(var)
            if isinstance(var, tk.Variable):
                var.trace_add("write", lambda *_a, v=var, n=name: self._send(form_id, scope, n, _read(v)))
            else:
                self._plain[(form_id, scope, name)] = (owner, value)
            self._send(form_id, scope, name, value)

    def poll(self) -> None:
        """Report plain variables whose value changed since the last poll."""
        for key, (owner, last) in list(self._plain.items()):
            form_id, scope, name = key
            value = _read(getattr(owner, f"var_{name}", None))
            if value != last:
                self._plain[key] = (owner, value)
                self._send(form_id, scope, name, value)

    def _send(self, form_id: str, scope: str, name: str, value: str) -> None:
        self.send("var.changed", name=name, value=value, form=form_id, scope=scope)

    def clear(self) -> None:
        self._apps.clear()
        self._plain.clear()
