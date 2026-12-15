"""What a wire-mode pick means: which widget, which event and which handler.

The running app reports ``wire.pick`` with a widget uid. This module, free of
Qt, finds the widget in the project's forms, lists its events for the event
chooser (Ctrl+Shift+click) and decides the handler a pick opens: the bound
one, or ``on_<name>_<event>`` for an event that has none yet.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from ..codegen.naming import FORM_EVENTS, default_handler_name
from ..model.form import Form, WidgetNode
from ..widgets.descriptor import WidgetRegistry

__all__ = ["EventChoice", "WireTarget", "default_wire_event", "event_choices", "find_widget", "wire_target"]


@dataclass(frozen=True)
class EventChoice:
    """One row of the event chooser."""

    event: str
    handler: str | None
    default: bool = False
    doc: str = ""

    @property
    def bound(self) -> bool:
        return self.handler is not None


@dataclass(frozen=True)
class WireTarget:
    """The handler a pick opens. ``new`` is True when the binding still has to be added."""

    form_id: str
    uid: str
    name: str
    event: str
    handler: str
    new: bool


def find_widget(forms: Mapping[str, Form], uid: str) -> tuple[str, WidgetNode] | None:
    """(form id, node) of the widget ``uid`` in any form, or ``None``."""
    for fid, form in forms.items():
        if form.contains(uid):
            return fid, form.find(uid)
    return None


def event_choices(form: Form, registry: WidgetRegistry, node: WidgetNode) -> list[EventChoice]:
    """The widget's events in descriptor order, then any other bound ones; each with its handler."""
    defs = FORM_EVENTS if node is form.root else registry.get(node.type).events
    out: list[EventChoice] = []
    seen: set[str] = set()
    for ev in defs:
        binding = node.events.get(ev.name)
        out.append(EventChoice(ev.name, binding.handler if binding else None, ev.default, ev.doc))
        seen.add(ev.name)
    for name, binding in node.events.items():
        if name not in seen:
            out.append(EventChoice(name, binding.handler))
    return out


def default_wire_event(form: Form, registry: WidgetRegistry, node: WidgetNode) -> str | None:
    """The event a plain Ctrl+click handles: the default event (``opened`` for the form), if any."""
    for choice in event_choices(form, registry, node):
        if choice.default:
            return choice.event
    return None


def wire_target(form_id: str, form: Form, node: WidgetNode, event: str) -> WireTarget:
    """The handler for ``event`` on ``node``: the bound one, or a new ``on_<name>_<event>``."""
    binding = node.events.get(event)
    if binding is not None and binding.handler:
        return WireTarget(form_id, node.uid, node.name, event, binding.handler, new=False)
    return WireTarget(form_id, node.uid, node.name, event, default_handler_name(node.name, event), new=True)
