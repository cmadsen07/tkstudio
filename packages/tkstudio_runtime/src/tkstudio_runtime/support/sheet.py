"""What event-sheet rows do to widgets and variables.

Both the dev interpreter and the code compiled into exported apps call these
helpers, so a sheet behaves the same in both. Widget "properties" in sheet
expressions (``@ent_name.text``) are read and written here: a few are
computed (``text``, ``value``, ``checked``, ``enabled``, ``visible``,
``selection``, ``items``, ``count``); any other name is a tk option.
"""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Any


class _Stop:
    """Returned by a compiled trigger after a ``stop`` action: the Python handler is skipped."""

    def __repr__(self) -> str:
        return "STOP"


STOP = _Stop()

_VAR_DEFAULTS: tuple[tuple[type, Any], ...] = (
    (tk.BooleanVar, False),
    (tk.IntVar, 0),
    (tk.DoubleVar, 0.0),
    (tk.StringVar, ""),
)


# ------------------------------------------------------------------ variables


def sheet_var(var: Any) -> Any:
    """The value of a variable: ``get()`` for tk Variables (a type default while its text is invalid)."""
    if isinstance(var, tk.Variable):
        try:
            return var.get()
        except (tk.TclError, ValueError):
            for cls, default in _VAR_DEFAULTS:
                if isinstance(var, cls):
                    return default
            return None
    return var


def sheet_set_var(owner: Any, name: str, value: Any) -> None:
    """Set variable ``var_<name>`` of a form or the app state."""
    attr = f"var_{name}"
    current = getattr(owner, attr)
    if isinstance(current, tk.Variable):
        current.set(value)
    else:
        setattr(owner, attr, value)


# ------------------------------------------------------------------ widgets


def sheet_outer(form: Any, name: str) -> Any:
    """The widget that takes the grid cell: a scrolled widget's wrapper frame, else the widget."""
    return getattr(form, f"_tks_frame_{name}", None) or getattr(form, name)


def _is_entry(w: Any) -> bool:
    return isinstance(w, (tk.Entry, ttk.Entry, tk.Spinbox))


def _is_ttk(w: Any) -> bool:
    return isinstance(w, ttk.Widget)


def _checked(w: Any) -> bool:
    var = str(w.cget("variable") or "")
    if var:
        try:
            return str(w.getvar(var)) == str(w.cget("onvalue"))
        except tk.TclError:
            return False
    return _is_ttk(w) and w.instate(["selected"])


def _items(w: Any) -> list[Any]:
    if isinstance(w, tk.Listbox):
        return list(w.get(0, "end"))
    if isinstance(w, ttk.Treeview):
        return [w.item(i, "text") or tuple(w.item(i, "values")) for i in w.get_children()]
    if isinstance(w, ttk.Combobox):
        return list(w.cget("values") or ())
    if isinstance(w, tk.Text):
        return w.get("1.0", "end-1c").splitlines()
    return []


def sheet_get(w: Any, prop: str) -> Any:
    """Read ``@widget.prop``."""
    if prop == "text":
        if isinstance(w, tk.Text):
            return w.get("1.0", "end-1c")
        if _is_entry(w):
            return w.get()
        return str(w.cget("text"))
    if prop == "value":
        if isinstance(w, (tk.Scale, ttk.Scale)):
            return w.get()
        if isinstance(w, ttk.Progressbar):
            return float(w.cget("value"))
        if isinstance(w, (tk.Checkbutton, ttk.Checkbutton)):
            return _checked(w)
        if isinstance(w, tk.Listbox):
            sel = w.curselection()
            return w.get(sel[0]) if sel else ""
        if _is_entry(w) or isinstance(w, tk.Text):
            return sheet_get(w, "text")
        return w.cget("value")
    if prop == "checked":
        return _checked(w)
    if prop == "enabled":
        if _is_ttk(w):
            return not w.instate(["disabled"])
        return str(w.cget("state")) != "disabled"
    if prop == "visible":
        return bool(w.winfo_manager())
    if prop == "selection":
        if isinstance(w, tk.Listbox):
            return [w.get(i) for i in w.curselection()]
        if isinstance(w, ttk.Treeview):
            return list(w.selection())
        return sheet_get(w, "text")
    if prop == "items":
        return _items(w)
    if prop == "count":
        return len(_items(w))
    value = w.cget(prop)
    return value if isinstance(value, (str, int, float, bool, tuple, list)) else str(value)


def _set_checked(w: Any, on: bool) -> None:
    var = str(w.cget("variable") or "")
    if var:
        w.setvar(var, w.cget("onvalue") if on else w.cget("offvalue"))
    elif _is_ttk(w):
        w.state(["selected" if on else "!selected"])
    elif on:
        w.select()
    else:
        w.deselect()


def _set_text(w: Any, value: Any) -> None:
    text = "" if value is None else str(value)
    if isinstance(w, tk.Text):
        w.delete("1.0", "end")
        w.insert("1.0", text)
    elif _is_entry(w):
        readonly = str(w.cget("state")) == "readonly"
        if readonly:
            w.configure(state="normal")
        w.delete(0, "end")
        w.insert(0, text)
        if readonly:
            w.configure(state="readonly")
    else:
        w.configure(text=text)


def sheet_set(w: Any, prop: str, value: Any) -> None:
    """Write ``@widget.prop`` (the ``widget.set`` action)."""
    if prop == "text":
        _set_text(w, value)
    elif prop == "value":
        if isinstance(w, (tk.Scale, ttk.Scale)):
            w.set(value)
        elif isinstance(w, ttk.Progressbar):
            w.configure(value=value)
        elif isinstance(w, (tk.Checkbutton, ttk.Checkbutton)):
            _set_checked(w, bool(value))
        else:
            _set_text(w, value)
    elif prop == "checked":
        _set_checked(w, bool(value))
    elif prop == "enabled":
        if _is_ttk(w):
            w.state(["!disabled" if value else "disabled"])
        else:
            w.configure(state="normal" if value else "disabled")
    elif prop == "visible":
        if value:
            w.grid()
        else:
            w.grid_remove()
    elif prop == "items":
        sheet_clear(w)
        for item in value or ():
            sheet_append(w, item)
    elif prop in ("selection", "count"):
        raise ValueError(f"@{prop} is read-only")
    else:
        w.configure(**{prop: value})


def sheet_show(w: Any) -> None:
    w.grid()


def sheet_hide(w: Any) -> None:
    w.grid_remove()


def sheet_focus(w: Any) -> None:
    w.focus_set()


def sheet_append(w: Any, value: Any) -> None:
    """``list.append``: add a line to a Listbox, Treeview, Combobox or Text."""
    if isinstance(w, tk.Listbox):
        w.insert("end", value)
    elif isinstance(w, ttk.Treeview):
        if isinstance(value, (list, tuple)):
            w.insert("", "end", values=tuple(value))
        else:
            w.insert("", "end", text=str(value))
    elif isinstance(w, ttk.Combobox):
        w.configure(values=(*tuple(w.cget("values") or ()), value))
    elif isinstance(w, tk.Text):
        if w.get("1.0", "end-1c"):
            w.insert("end", "\n")
        w.insert("end", str(value))
    else:
        raise TypeError(f"list.append does not work on {type(w).__name__}")


def sheet_clear(w: Any) -> None:
    """``list.clear``."""
    if isinstance(w, tk.Listbox):
        w.delete(0, "end")
    elif isinstance(w, ttk.Treeview):
        children = w.get_children()
        if children:
            w.delete(*children)
    elif isinstance(w, ttk.Combobox):
        w.configure(values=())
    elif isinstance(w, tk.Text):
        w.delete("1.0", "end")
    else:
        raise TypeError(f"list.clear does not work on {type(w).__name__}")


# ------------------------------------------------------------------ messages


def sheet_msg(form: Any, level: str, title: Any, message: Any) -> None:
    """``msg.show``: an info, warning or error message box over the form's window."""
    from tkinter import messagebox

    show = {"warning": messagebox.showwarning, "error": messagebox.showerror}.get(level, messagebox.showinfo)
    show(str(title), str(message), parent=form.master)


def sheet_ask(form: Any, title: Any, message: Any) -> bool:
    """``msg.ask``: a yes/no box; True for yes."""
    from tkinter import messagebox

    return bool(messagebox.askyesno(str(title), str(message), parent=form.master))
