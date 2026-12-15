"""Preview and run modes.

Preview builds a form's generated UI class in a real Tk window with every
event handler switched off, and rebuilds it in place on ``preview.reload``.
Run mode starts the app the way ``python -m <package>`` does (or opens a
single non-entry form) with tracebacks forwarded to the designer.

In both modes an ``after(20)`` pump on the Tk main thread handles messages
from the designer and reports the window position.
"""

from __future__ import annotations

import contextlib
import importlib
import re
import runpy
import sys
import tkinter as tk
import types
from collections.abc import Callable
from tkinter import ttk
from typing import Any

from .client import IpcClient
from .errors import ErrorReporter
from .project import ProjectInfo

__all__ = ["DevRun", "find_form_class", "parse_position"]

PUMP_MS = 20
POSITION_EVERY = 25  # pump ticks between window position checks (about 0.5 s)
PREVIEW_PREFIX = "[Preview] "

_POSITION = re.compile(r"\+(-?\d+)\+(-?\d+)$")


def parse_position(text: str | None) -> tuple[int, int] | None:
    """``"X,Y"`` from the command line, or ``None``."""
    if not text:
        return None
    try:
        x, y = (int(v) for v in text.split(","))
    except ValueError:
        return None
    return x, y


def window_position(geometry: str) -> tuple[int, int] | None:
    """X and Y of a Tk ``wm geometry`` string such as ``480x320+100+-20``.

    Offsets from the right or bottom edge (``-X``) are not positions we can restore, so they give ``None``.
    """
    m = _POSITION.search(geometry)
    return (int(m.group(1)), int(m.group(2))) if m else None


def find_form_class(module: types.ModuleType, base: type | None = None) -> type:
    """The form class a module defines: its generated UI class, or with ``base``, a subclass of it."""
    for value in vars(module).values():
        if not isinstance(value, type) or value.__module__ != module.__name__:
            continue
        if base is not None:
            if issubclass(value, base) and value is not base:
                return value
        elif "_build_ui" in vars(value):
            return value
    what = f"a subclass of {base.__name__}" if base is not None else "a generated form class"
    raise LookupError(f"{module.__name__} defines no {what}")


def _no_handler(*_args: Any) -> None:
    return None


class DevRun:
    """One dev-run process: the Tk root, the IPC pump and error reporting."""

    def __init__(
        self,
        info: ProjectInfo,
        mode: str,
        form: str,
        client: IpcClient | None = None,
        position: tuple[int, int] | None = None,
    ) -> None:
        self.info = info
        self.mode = mode
        self.form = form
        self.client = client
        self.position = position
        self.reporter = ErrorReporter(info.root, client.send if client else None)
        self.root: tk.Tk | None = None
        self.form_obj: Any = None
        self._tick = 0
        self._last_position: tuple[int, int] | None = None
        self._restore: list[Callable[[], None]] = []
        self.builds = 0

    # ------------------------------------------------------------ messaging

    def send(self, msg_type: str, **fields: Any) -> None:
        if self.client is not None:
            self.client.send(msg_type, **fields)

    def log(self, text: str, level: str = "info") -> None:
        self.send("log", level=level, text=text)

    def attach(self, root: tk.Tk) -> None:
        """Start the pump on ``root`` and move it to the remembered position."""
        self.root = root
        if self.position is not None:
            x, y = self.position
            root.after_idle(lambda: root.wm_geometry(f"+{x}+{y}"))
        root.after(PUMP_MS, self._pump)

    def _pump(self) -> None:
        root = self.root
        if root is None:
            return
        try:
            exists = bool(root.winfo_exists())
        except tk.TclError:
            exists = False
        if not exists:
            return
        if self.client is not None:
            for msg in self.client.poll():
                self.handle(msg)
            if self.client.disconnected.is_set():
                self.quit()
                return
        self._tick += 1
        if self._tick % POSITION_EVERY == 0:
            self._report_position()
        if self.root is not None:
            root.after(PUMP_MS, self._pump)

    def _report_position(self) -> None:
        if self.root is None:
            return
        try:
            pos = window_position(self.root.wm_geometry())
        except tk.TclError:
            return
        if pos is not None and pos != self._last_position:
            self._last_position = pos
            self.send("window", x=pos[0], y=pos[1])

    def handle(self, msg: dict[str, Any]) -> None:
        kind = msg.get("type")
        if kind == "shutdown":
            self.quit()
        elif kind == "preview.reload" and self.mode == "preview":
            source = msg.get("source")
            self.build_preview(str(msg["form"]), source if isinstance(source, str) else None)
        # hello.ack needs no action; highlight arrives with wire mode (M4).

    def quit(self) -> None:
        if self.root is None:
            return
        self._report_position()
        root, self.root = self.root, None
        with contextlib.suppress(tk.TclError):
            root.destroy()

    # ------------------------------------------------------------ module loading

    def _purge(self) -> None:
        """Forget the project's modules so the next import reads them again."""
        pkg = self.info.package
        for name in [n for n in sys.modules if n == pkg or n.startswith(pkg + ".")]:
            del sys.modules[name]
        importlib.invalidate_caches()

    def load_ui_class(self, form: str, source: str | None = None) -> type:
        self._purge()
        name = self.info.ui_module(form)
        if source is None:
            module = importlib.import_module(name)
        else:
            importlib.import_module(f"{self.info.package}.ui")
            module = types.ModuleType(name)
            module.__file__ = f"<preview of {self.info.ui_file(form).relative_to(self.info.root).as_posix()}>"
            sys.modules[name] = module
            exec(compile(source, module.__file__, "exec"), module.__dict__)
        return find_form_class(module)

    # ------------------------------------------------------------ preview

    def _clear(self, root: tk.Tk) -> None:
        for child in root.winfo_children():
            child.destroy()
        root.configure(menu="")
        root.resizable(True, True)
        root.protocol("WM_DELETE_WINDOW", root.destroy)
        for i in range(10):
            root.rowconfigure(i, weight=0)
            root.columnconfigure(i, weight=0)

    def build_preview(self, form: str, source: str | None = None) -> bool:
        """(Re)build ``form`` in the preview window. Returns ``False`` if it failed."""
        root = self.root
        assert root is not None
        self.form = form
        self._clear(root)
        self.form_obj = None
        try:
            cls = self.load_ui_class(form, source)
            # No user logic in the preview: every event is routed to a no-op.
            base = next(c for c in cls.__mro__ if c.__name__ == "FormBase")
            base._tks_dispatch_hook = _no_handler
            if self.info.ttk_theme and form != self.info.entry_form:
                ttk.Style(root).theme_use(self.info.ttk_theme)
            self.form_obj = cls(root)
        except Exception:
            fields = self.reporter.report_current()
            self._clear(root)
            root.title(f"{PREVIEW_PREFIX}{form}: error")
            msg = ttk.Label(root, text=f"The preview could not be built:\n\n{fields['message']}", wraplength=420)
            msg.grid(padx=16, pady=16, sticky="nw")
            return False
        self.builds += 1
        root.title(PREVIEW_PREFIX + root.title())
        root.update_idletasks()
        self.send("geometry", form=form, widgets=self.geometry())
        self.log(f"preview of form {form!r} built")
        return True

    def geometry(self) -> dict[str, list[int]]:
        """uid -> [x, y, width, height] relative to the window, for every built widget."""
        out: dict[str, list[int]] = {}
        root, obj = self.root, self.form_obj
        if root is None or obj is None:
            return out
        rx, ry = root.winfo_rootx(), root.winfo_rooty()
        for name, uid in getattr(obj, "_tks_uids", {}).items():
            widget = getattr(obj, name, None)
            if isinstance(widget, tk.Misc):
                try:
                    out[uid] = [
                        widget.winfo_rootx() - rx,
                        widget.winfo_rooty() - ry,
                        widget.winfo_width(),
                        widget.winfo_height(),
                    ]
                except tk.TclError:
                    continue
        return out

    def run_preview(self) -> int:
        root = tk.Tk()
        self.attach(root)
        if self.client is None:
            self.build_preview(self.form)
        else:
            root.title(f"{PREVIEW_PREFIX}{self.form}")
            ttk.Label(root, text="Waiting for the designer…").grid(padx=16, pady=16)
        root.mainloop()
        return 0

    # ------------------------------------------------------------ run

    def _hook_tk(self) -> None:
        """Attach the pump to the first ``tk.Tk`` the app creates."""
        original = tk.Tk.__init__
        dev = self

        def init(tk_self: tk.Tk, *args: Any, **kwargs: Any) -> None:
            original(tk_self, *args, **kwargs)
            if dev.root is None and not dev._attached:
                dev._attached = True
                dev.attach(tk_self)

        self._attached = False
        tk.Tk.__init__ = init  # type: ignore[method-assign]
        self._restore.append(lambda: setattr(tk.Tk, "__init__", original))

    def run_app(self) -> int:
        """Run the app; returns the exit code (1 after an uncaught exception at startup)."""
        self._hook_tk()
        self.reporter.install()
        self._restore.append(self.reporter.uninstall)
        try:
            if self.form == self.info.entry_form:
                runpy.run_module(self.info.package, run_name="__main__", alter_sys=True)
            else:
                ui_cls = self.load_ui_class(self.form)
                logic = importlib.import_module(self.info.logic_module(self.form))
                cls = find_form_class(logic, ui_cls)
                root = tk.Tk()
                cls(root)
                root.mainloop()
        except SystemExit as exc:
            code = exc.code
            return code if isinstance(code, int) else (0 if code is None else 1)
        except BaseException:
            self.reporter.report_current()
            return 1
        finally:
            while self._restore:
                self._restore.pop()()
        return 0
