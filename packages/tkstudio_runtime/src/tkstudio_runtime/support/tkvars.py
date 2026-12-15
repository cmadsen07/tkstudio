"""Safe access to tkinter Variables."""

from __future__ import annotations

from typing import Any, TypeVar

T = TypeVar("T")


def safe_get(var: Any, default: T) -> Any | T:
    """``var.get()``, or ``default`` when the text is not valid for the variable type.

    ``IntVar``/``DoubleVar``/``BooleanVar.get()`` raise ``TclError`` (or
    ``ValueError``) while an Entry holds text like ``""`` or ``"1e"``.
    """
    try:
        return var.get()
    except ValueError:
        return default
    except Exception as exc:  # tkinter.TclError, without importing tkinter here
        if type(exc).__name__ == "TclError":
            return default
        raise
