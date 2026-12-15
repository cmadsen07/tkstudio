"""Names and paths shared by code generation, the stub manager and the designer."""

from __future__ import annotations

from ..model.form import Form, WidgetNode
from ..model.menu import MenuItem
from ..widgets.descriptor import EventDef, WidgetRegistry

__all__ = [
    "FORM_EVENTS",
    "default_handler_name",
    "event_def",
    "event_slug",
    "handler_params",
    "logic_module",
    "logic_path",
    "support_path",
    "ui_class",
    "ui_module",
    "ui_path",
]

#: Events of the form itself. They are stored on the root container's events.
FORM_EVENTS: tuple[EventDef, ...] = (
    EventDef("opened", "bind", default=True, params=(), doc="The form was built and shown"),
    EventDef("closing", "bind", params=(), doc="The window is closing; return False from the handler to keep it open"),
    EventDef("<Configure>", "bind", doc="The window was resized or moved"),
)


def event_slug(event: str) -> str:
    """``<<ComboboxSelected>>`` -> ``comboboxselected``; ``<Double-Button-1>`` -> ``double_button_1``."""
    out = "".join(ch.lower() if ch.isalnum() else "_" for ch in event.strip("<>"))
    while "__" in out:
        out = out.replace("__", "_")
    return out.strip("_") or "event"


def default_handler_name(widget_name: str, event: str) -> str:
    """``on_<name>_<event>``, the name double-click and Ctrl+click give a new handler."""
    return f"on_{widget_name}_{event_slug(event)}"


def event_def(form: Form, registry: WidgetRegistry, node: WidgetNode, event: str) -> EventDef:
    """The descriptor's definition of ``event``; a plain bind for hand-typed sequences."""
    if node is form.root:
        for ev in FORM_EVENTS:
            if ev.name == event:
                return ev
        return EventDef(event, "bind")
    found = registry.get(node.type).event(event)
    return found if found is not None else EventDef(event, "bind")


def handler_params(ev: EventDef | None) -> tuple[str, ...]:
    """Parameters (after ``self``) a handler for ``ev`` receives.

    Bind sequences pass the tk event, ``command`` callbacks pass nothing (a
    Scale passes its value, declared in the descriptor), and variable traces
    pass nothing because the generated trace drops tk's arguments.
    """
    if ev is None:
        return ()
    if ev.params is not None:
        return ev.params
    return ("event",) if ev.kind == "bind" else ()


def menu_params(_item: MenuItem) -> tuple[str, ...]:
    return ()


def ui_module(form_id: str) -> str:
    return f"ui_{form_id}"


def ui_class(form: Form) -> str:
    return f"{form.meta.class_name}UI"


def logic_module(form_id: str) -> str:
    return form_id


def ui_path(package: str, form_id: str) -> str:
    """POSIX path, relative to the project root, of a form's generated UI module."""
    return f"src/{package}/ui/{ui_module(form_id)}.py"


def logic_path(package: str, form_id: str) -> str:
    """POSIX path, relative to the project root, of a form's user logic module."""
    return f"src/{package}/logic/{logic_module(form_id)}.py"


def support_path(package: str) -> str:
    return f"src/{package}/ui/_tks_support.py"
