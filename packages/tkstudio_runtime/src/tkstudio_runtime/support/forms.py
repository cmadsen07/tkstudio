"""Base class of every generated form UI class.

Generated ``ui_<form>.py`` modules subclass :class:`FormBase`. It routes
widget events to handler methods of the user's logic class, so the generated
code never names a handler directly and a missing handler fails with a clear
message instead of an ``AttributeError`` at build time.
"""

from __future__ import annotations

import contextlib
import importlib
import os
import tkinter as tk
from collections.abc import Callable
from typing import Any, ClassVar

from .sheet import STOP

ENV_SMOKE = "TKSTUDIO_SMOKE"


def close_splash() -> None:
    """Close the splash screen of a PyInstaller build. Does nothing in dev or without a splash.

    ``pyi_splash`` exists only inside a build that has a splash screen, so it is
    looked up by name rather than imported at the top of the module.
    """
    try:
        splash = importlib.import_module("pyi_splash")
    except ImportError:
        return
    with contextlib.suppress(Exception):  # already closed, or the splash failed to start
        splash.close()


class FormBase:
    """Event routing shared by generated forms.

    ``_tks_handlers`` maps ``(widget name or menu uid, event)`` to the handler
    method name; the generated subclass fills it in. The dev runtime may set
    ``FormBase._tks_dispatch_hook`` to run event-sheet rows before the handler,
    and ``FormBase._tks_build_hook`` to see each form once its widgets exist
    (wire mode and the preview use it to map widgets back to their uids).
    """

    #: The form's id (``main`` for ``forms/main.form.json``).
    _tks_form: ClassVar[str] = ""
    #: ``root`` (the entry window), ``toplevel`` (a second window) or ``dialog`` (modal, returns a result).
    _tks_kind: ClassVar[str] = "root"
    #: What a dialog hands back to the form that opened it (see :meth:`close_form`).
    result: Any = None
    #: The form whose :meth:`open_form` opened this one; ``None`` for the entry form.
    opener: Any = None
    #: Name of the form's root container; form events are keyed by it.
    _tks_root: ClassVar[str] = ""
    _tks_uids: ClassVar[dict[str, str]] = {}
    _tks_handlers: ClassVar[dict[tuple[str, str], str]] = {}
    #: ``(widget name or $variable, event)`` -> method of the compiled event-sheet mixin.
    _tks_sheet: ClassVar[dict[tuple[str, str], str]] = {}
    _tks_dispatch_hook: ClassVar[Callable[..., Any] | None] = None
    _tks_build_hook: ClassVar[Callable[[Any], None] | None] = None

    def _tks_dispatch(self, name: str, event: str) -> Callable[..., Any]:
        """A callable for a tk ``command=``, ``bind`` or trace that runs the event's sheet rows and handler."""

        def call(*args: Any) -> Any:
            return self._tks_call(name, event, args)

        return call

    def _tks_call(self, name: str, event: str, args: tuple[Any, ...]) -> Any:
        """Run event ``(name, event)`` now: through the dev hook when TkStudio runs the app, else :meth:`_tks_fire`."""
        handler = self._tks_handlers.get((name, event))
        hook = FormBase._tks_dispatch_hook
        if hook is not None:
            return hook(self, name, event, handler, args)
        return self._tks_fire(name, event, handler, args)

    def _tks_fire(self, name: str, event: str, handler: str | None, args: tuple[Any, ...]) -> Any:
        """The compiled event-sheet rows for the event (if any), then the Python handler.

        A ``stop`` action in the rows skips the handler.
        """
        rows = self._tks_sheet.get((name, event))
        if rows is not None and getattr(self, rows)(*args) is STOP:
            return None
        if handler is None:
            return None
        method = getattr(self, handler, None)
        if method is None:
            raise AttributeError(
                f"{type(self).__name__}.{handler} is not defined; it handles {event!r} on {name!r}. "
                "Save the project in TkStudio to add its stub."
            )
        return method(*args)

    def _tks_built(self) -> None:
        """Called by the generated ``__init__`` after ``_build_ui``; a no-op outside TkStudio's dev runs."""
        hook = FormBase._tks_build_hook
        if hook is not None:
            hook(self)

    def _tks_trace(self, var: Any, callback: Callable[[], Any]) -> str:
        """Call ``callback()`` whenever ``var`` is written.

        The trace is removed when the form's window is destroyed, so a closed
        ``Toplevel`` form stops reacting to app variables it shared.
        """
        name = var.trace_add("write", lambda *_args: callback())
        traces = self.__dict__.get("_tks_traces")
        if traces is None:
            traces = self.__dict__["_tks_traces"] = []
            master = self.master

            def untrace(event: Any) -> None:
                if event.widget is master:
                    for v, n in traces:
                        with contextlib.suppress(Exception):  # the interpreter may already be gone
                            v.trace_remove("write", n)
                    traces.clear()

            master.bind("<Destroy>", untrace, add="+")
        traces.append((var, name))
        return name

    # ------------------------------------------------------------ multiple forms

    def open_form(self, form_class: type, *, modal: bool | None = None, **kwargs: Any) -> Any:
        """Open another form in a new ``Toplevel`` window.

        ``form_class`` is the other form's logic class (``from myapp.logic.settings import
        SettingsDialog``). A ``dialog`` form (or ``modal=True``) is modal: this call waits
        until it closes and returns its :attr:`result`. Any other form opens beside this
        one and the call returns the new form. Extra keyword arguments become attributes
        of the new form before its ``opened`` event, e.g. ``open_form(Settings, user=name)``.
        """
        top = tk.Toplevel(self.master)
        if modal is None:
            modal = getattr(form_class, "_tks_kind", "toplevel") == "dialog"
        form = form_class.__new__(form_class)
        form.opener = self
        for key, value in kwargs.items():
            setattr(form, key, value)
        form.__init__(top, app=getattr(self, "app", None))
        if not modal:
            return form
        top.transient(self.master.winfo_toplevel())
        top.wait_visibility()
        with contextlib.suppress(tk.TclError):  # another grab may be active
            top.grab_set()
        top.focus_set()
        self.master.wait_window(top)
        return form.result

    def close_form(self, result: Any = None) -> None:
        """Close this form's window. For a dialog, ``result`` is what :meth:`open_form` returns."""
        if result is not None:
            self.result = result
        self.master.destroy()

    def _tks_close(self) -> None:
        """WM_DELETE_WINDOW: a ``closing`` handler that returns ``False`` keeps the window open."""
        if self._tks_call(self._tks_root, "closing", ()) is False:
            return
        self.master.destroy()

    def _tks_smoke(self) -> None:
        """Close a PyInstaller splash screen once the form is up; with ``TKSTUDIO_SMOKE`` set,
        quit 2 s after start (export smoke test)."""
        self.master.after_idle(close_splash)
        if os.environ.get(ENV_SMOKE):
            self.master.after(2000, self.master.quit)


class AppStateBase:
    """Base of the generated ``AppState``: app variables shared by every form.

    One instance exists per Tk interpreter. Forms get it as ``self.app``, and
    tk-backed app variables are created on the root ``Tk`` so every
    ``Toplevel`` form shares them.
    """

    def __init__(self, master: Any) -> None:
        self.master = master
        self._build(master)

    def _build(self, master: Any) -> None:
        """Create the app variables; the generated subclass fills it in."""

    @classmethod
    def of(cls, master: Any) -> AppStateBase:
        """The app state of ``master``'s Tk interpreter, created on first use."""
        root = master._root()
        state = getattr(root, "_tks_app_state", None)
        if not isinstance(state, cls):
            state = cls(root)
            root._tks_app_state = state
        return state
