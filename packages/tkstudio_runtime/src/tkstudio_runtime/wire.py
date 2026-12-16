"""Mapping tk widgets back to form uids: wire mode, preview selection, highlights.

Generated forms call ``FormBase._tks_built()`` once their widgets exist. The
dev runtime hooks that call and registers the form in a :class:`WidgetIndex`,
which maps tk widget paths to the uids in the form's ``_tks_uids``.

Wire mode (:class:`WireMode`) puts the ``TkStudioWire`` bindtag first on every
widget of every registered form. With the wire modifier held (Ctrl by
default) a click is reported to the designer and ``"break"`` stops it, so the
widget's own class bindings never see it and a Button's command never runs.
While the modifier is held the widget under the pointer gets an outline.

The preview (:class:`PreviewSelect`) instead reports plain clicks, without
stopping them, so clicking a widget in the preview selects it in the designer.
"""

from __future__ import annotations

import contextlib
import sys
import tkinter as tk
from collections.abc import Callable
from typing import Any

__all__ = [
    "MODIFIERS",
    "PREVIEW_TAG",
    "WIRE_TAG",
    "Overlay",
    "PreviewSelect",
    "WidgetIndex",
    "WireMode",
    "allow_designer_foreground",
]

WIRE_TAG = "TkStudioWire"
PREVIEW_TAG = "TkStudioPreview"

#: Wire modifier name -> (Tk event modifier, keysyms of the key itself).
MODIFIERS: dict[str, tuple[str, tuple[str, ...]]] = {
    "Control": ("Control", ("Control_L", "Control_R")),
    "Alt": ("Alt", ("Alt_L", "Alt_R")),
}

#: ``event.state`` bit of each modifier. Alt is Mod1 on X11 and its own bit on Windows and macOS.
_STATE_BITS = {
    "Control": 0x0004,
    "Alt": 0x20000 if sys.platform in ("win32", "darwin") else 0x0008,
}

#: Prefixes of the helper widgets codegen adds around a widget (scrolled wrapper frame and scrollbars).
_HELPER_PREFIXES = ("_tks_frame_", "_tks_vscroll_", "_tks_hscroll_")


class WidgetIndex:
    """tk widget paths of registered forms -> (uid, widget name)."""

    def __init__(self) -> None:
        self.forms: list[Any] = []
        self._by_path: dict[str, tuple[str, str]] = {}
        self._by_uid: dict[str, tk.Misc] = {}
        self._outer: dict[str, tk.Misc] = {}

    def clear(self) -> None:
        self.forms.clear()
        self._by_path.clear()
        self._by_uid.clear()
        self._outer.clear()

    def add_form(self, form: Any) -> None:
        """Register every widget named in ``form._tks_uids`` (and its codegen helpers)."""
        self.forms.append(form)
        for name, uid in getattr(form, "_tks_uids", {}).items():
            widget = getattr(form, name, None)
            if not isinstance(widget, tk.Misc):
                continue
            self._by_path[str(widget)] = (uid, name)
            self._by_uid[uid] = widget
            self._outer[uid] = widget
            for prefix in _HELPER_PREFIXES:
                helper = getattr(form, prefix + name, None)
                if isinstance(helper, tk.Misc):
                    self._by_path[str(helper)] = (uid, name)
                    if prefix == "_tks_frame_":
                        self._outer[uid] = helper

    def resolve(self, widget: tk.Misc | str | None) -> tuple[str, str] | None:
        """(uid, name) of ``widget`` or its nearest registered parent, by Tk path."""
        if widget is None:
            return None
        path = str(widget)
        while path:
            found = self._by_path.get(path)
            if found is not None:
                return found
            if path == ".":
                return None
            path = path.rsplit(".", 1)[0] or "."
        return None

    def widget(self, uid: str) -> tk.Misc | None:
        """The widget for ``uid``, or ``None`` if it is not built (or was destroyed)."""
        w = self._by_uid.get(uid)
        if w is None:
            return None
        try:
            return w if w.winfo_exists() else None
        except tk.TclError:
            return None

    def outer(self, uid: str) -> tk.Misc | None:
        """What occupies the widget's grid cell: its scroll wrapper frame if it has one."""
        w = self._outer.get(uid)
        if w is None:
            return None
        try:
            return w if w.winfo_exists() else None
        except tk.TclError:
            return None

    def uids(self) -> list[str]:
        return list(self._by_uid)

    def toplevels(self) -> list[tk.Misc]:
        """The distinct toplevel windows holding registered forms."""
        out: dict[str, tk.Misc] = {}
        for form in self.forms:
            master = getattr(form, "master", None)
            if isinstance(master, tk.Misc):
                with contextlib.suppress(tk.TclError):
                    top = master.winfo_toplevel()
                    out[str(top)] = top
        return list(out.values())


def shown(widget: tk.Misc) -> bool:
    """Whether ``widget`` is laid out in its window: managed, and not on a hidden notebook page.

    This does not depend on the window being mapped yet, so it gives the same
    answer right after a build as later (``winfo_ismapped`` is false on Windows
    until the window first appears).
    """
    try:
        w = widget
        while w is not None and w.winfo_class() not in ("Tk", "Toplevel"):
            if not w.winfo_manager():
                return False
            parent = w.master
            if parent is not None and parent.winfo_class() == "TNotebook" and parent.select() != str(w):
                return False
            w = parent
    except tk.TclError:
        return False
    return True


def descendants(widget: tk.Misc) -> list[tk.Misc]:
    """``widget`` and every widget below it, in creation order."""
    out = [widget]
    stack = [widget]
    while stack:
        w = stack.pop()
        try:
            children = w.winfo_children()
        except tk.TclError:
            continue
        out.extend(children)
        stack.extend(children)
    return out


def tag_first(widget: tk.Misc, tag: str) -> bool:
    """Put ``tag`` first in ``widget``'s bindtags. Returns ``True`` if it was added now."""
    try:
        tags = widget.bindtags()
    except tk.TclError:
        return False
    if tags and tags[0] == tag:
        return False
    widget.bindtags((tag, *[t for t in tags if t != tag]))
    return True


def tag_tree(root: tk.Misc, tag: str) -> int:
    """Tag ``root`` and all its descendants; returns how many widgets got the tag now."""
    return sum(tag_first(w, tag) for w in descendants(root))


class Overlay:
    """A coloured outline drawn around a widget with four thin frames.

    The frames are children of the widget's toplevel, placed and raised above
    everything else there. They are recreated when the toplevel's contents are
    rebuilt (the preview clears its window on every reload).
    """

    def __init__(self, name: str, color: str, thickness: int = 2) -> None:
        self.name = name
        self.color = color
        self.thickness = thickness
        self.target: tk.Misc | None = None
        self._frames: list[tk.Frame] = []

    def _ensure(self, top: tk.Misc) -> list[tk.Frame]:
        alive: list[tk.Frame] = []
        for f in self._frames:
            with contextlib.suppress(tk.TclError):
                if f.winfo_exists() and str(f.winfo_toplevel()) == str(top):
                    alive.append(f)
        if len(alive) == 4:
            return alive
        for f in self._frames:
            with contextlib.suppress(tk.TclError):
                f.destroy()
        self._frames = []
        for side in "nsew":
            name = f"_tks_{self.name}_{side}"
            stale = top.children.get(name)
            if stale is not None:
                with contextlib.suppress(tk.TclError):
                    stale.destroy()
            self._frames.append(tk.Frame(top, name=name, background=self.color, borderwidth=0))
        return self._frames

    def show(self, widget: tk.Misc | None) -> bool:
        """Outline ``widget`` (``None`` hides). Returns ``False`` if it is not on screen."""
        if widget is None:
            self.hide()
            return False
        try:
            if not widget.winfo_exists() or not shown(widget):
                self.hide()
                return False
            top = widget.winfo_toplevel()
            x = widget.winfo_rootx() - top.winfo_rootx()
            y = widget.winfo_rooty() - top.winfo_rooty()
            w, h = widget.winfo_width(), widget.winfo_height()
            t = self.thickness
            frames = self._ensure(top)
            places = (
                (x, y, w, t),  # n
                (x, y + h - t, w, t),  # s
                (x + w - t, y, t, h),  # e
                (x, y, t, h),  # w
            )
            for frame, (fx, fy, fw, fh) in zip(frames, places, strict=True):
                frame.place(in_=top, x=fx, y=fy, width=max(fw, 1), height=max(fh, 1))
                frame.lift()
        except tk.TclError:
            self.hide()
            return False
        self.target = widget
        return True

    def refresh(self) -> None:
        """Follow the target after the window was resized or relaid out."""
        if self.target is not None:
            self.show(self.target)

    def forget(self) -> None:
        """Drop the frames and the target (they belong to a window that is going away)."""
        self.target = None
        self._frames = []

    def hide(self) -> None:
        self.target = None
        for f in self._frames:
            with contextlib.suppress(tk.TclError):
                f.place_forget()

    def owns(self, widget: Any) -> bool:
        return any(str(widget) == str(f) for f in self._frames)


def allow_designer_foreground() -> None:
    """On Windows, let another process (the designer) take the foreground after our click.

    Windows only lets the process that received the last input bring a window
    to the front; without this the designer would only flash in the taskbar.
    """
    if sys.platform != "win32":
        return
    with contextlib.suppress(Exception):
        import ctypes

        ctypes.windll.user32.AllowSetForegroundWindow(-1)  # ASFW_ANY


class WireMode:
    """The ``TkStudioWire`` bindings: report modifier+click, outline what is under the pointer."""

    def __init__(
        self,
        index: WidgetIndex,
        send: Callable[..., Any],
        modifier: str = "Control",
        hover_color: str = "#ff8c00",
    ) -> None:
        if modifier not in MODIFIERS:
            raise ValueError(f"unknown wire modifier {modifier!r} (use one of {', '.join(MODIFIERS)})")
        self.index = index
        self.send = send
        self.modifier = modifier
        self.hover = Overlay("wire", hover_color)
        self._bound: set[str] = set()
        self.picks = 0

    def _held(self, event: tk.Event) -> bool:
        state = event.state if isinstance(event.state, int) else 0
        return bool(state & _STATE_BITS[self.modifier])

    def install(self, root: tk.Misc) -> None:
        """Bind the wire tag on ``root``'s interpreter (once) and tag every registered form's widgets."""
        interp = str(root.tk)
        if interp not in self._bound:
            self._bound.add(interp)
            mod, keys = MODIFIERS[self.modifier]
            root.bind_class(WIRE_TAG, f"<{mod}-Button-1>", lambda e: self._click(e, shift=False))
            root.bind_class(WIRE_TAG, f"<{mod}-Shift-Button-1>", lambda e: self._click(e, shift=True))
            for seq in (
                f"<{mod}-ButtonRelease-1>",
                f"<{mod}-Shift-ButtonRelease-1>",
                f"<{mod}-B1-Motion>",
            ):
                root.bind_class(WIRE_TAG, seq, lambda _e: "break")
            root.bind_class(WIRE_TAG, "<Motion>", self._motion, add=True)
            for key in keys:
                root.bind_all(f"<KeyPress-{key}>", self._key_down, add=True)
                root.bind_all(f"<KeyRelease-{key}>", lambda _e: self.hover.hide(), add=True)
        self.retag()

    def retag(self) -> int:
        """Tag the widgets of every registered form, including ones created since the last call."""
        count = 0
        for top in self.index.toplevels():
            count += tag_tree(top, WIRE_TAG)
        return count

    def _pick_target(self, widget: Any) -> tuple[str, str, tk.Misc] | None:
        if self.hover.owns(widget):
            widget = self.hover.target
        found = self.index.resolve(widget)
        if found is None:
            return None
        uid, name = found
        w = self.index.widget(uid)
        return (uid, name, w) if w is not None else None

    def _click(self, event: tk.Event, shift: bool) -> str:
        target = self._pick_target(event.widget)
        if target is not None:
            uid, name, w = target
            try:
                cls = w.winfo_class()
            except tk.TclError:
                cls = ""
            self.picks += 1
            allow_designer_foreground()
            self.send("wire.pick", uid=uid, widget_type=cls, shift=shift, name=name)
        return "break"

    def _under_pointer(self, any_widget: tk.Misc) -> tk.Misc | None:
        try:
            x, y = any_widget.winfo_pointerxy()
            return any_widget.winfo_containing(x, y)
        except (tk.TclError, KeyError):
            return None

    def _show_hover(self, widget: Any) -> None:
        target = self._pick_target(widget)
        if target is None:
            self.hover.hide()
            return
        outer = self.index.outer(target[0]) or target[2]
        if self.hover.target is not outer:
            self.hover.show(outer)

    def _motion(self, event: tk.Event) -> None:
        if self._held(event):
            self._show_hover(event.widget)
        elif self.hover.target is not None:
            self.hover.hide()

    def _key_down(self, event: tk.Event) -> None:
        self.retag()
        widget = event.widget if isinstance(event.widget, tk.Misc) else None
        under = self._under_pointer(widget) if widget is not None else None
        if under is not None:
            self._show_hover(under)


class PreviewSelect:
    """``TkStudioPreview`` bindings: a plain click in the preview selects the widget in the designer."""

    def __init__(self, index: WidgetIndex, send: Callable[..., Any]) -> None:
        self.index = index
        self.send = send
        self._bound: set[str] = set()

    def install(self, root: tk.Misc) -> None:
        interp = str(root.tk)
        if interp not in self._bound:
            self._bound.add(interp)
            root.bind_class(PREVIEW_TAG, "<Button-1>", self._click)
        for top in self.index.toplevels():
            tag_tree(top, PREVIEW_TAG)

    def _click(self, event: tk.Event) -> None:
        found = self.index.resolve(event.widget)
        if found is not None:
            self.send("select", uid=found[0], name=found[1])
