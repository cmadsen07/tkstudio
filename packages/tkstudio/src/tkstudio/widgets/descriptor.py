"""Widget descriptors: everything TkStudio knows about one widget type.

The palette, property panel, mock canvas, code generator, preview builder and
import tracker all read descriptors, so adding a widget type never touches the
core code. Descriptors are plain data with no Qt or tkinter imports.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from typing import Any

__all__ = [
    "APPLY_MODES",
    "CATEGORIES",
    "CONTAINER_KINDS",
    "EVENT_KINDS",
    "GROUPS",
    "PROP_TYPES",
    "EventDef",
    "PropertyDef",
    "WidgetDescriptor",
    "WidgetRegistry",
]

#: Property value types. ``strlist`` (a list of strings, e.g. Combobox values)
#: and ``padding`` (tk padding: one to four integers) extend the spec's list.
PROP_TYPES = ("str", "int", "float", "bool", "color", "font", "enum", "image", "variable", "strlist", "padding")
#: Property panel groups, in display order. Identity and Grid are built in.
GROUPS = ("Appearance", "Behaviour", "Data", "Page")
#: Whether a property is passed to the constructor or set with ``configure``
#: after construction (needed when an option depends on another widget).
APPLY_MODES = ("constructor", "configure", "designer")
#: ``command``: the widget's ``command=`` option. ``bind``: a bind sequence.
#: ``changed``: a trace on the widget's variable.
EVENT_KINDS = ("command", "bind", "changed")
#: ``grid``: children are laid out on the container's grid.
#: ``pages``: children are pages (Notebook tabs, PanedWindow panes), each a
#: grid container itself; their grid position only records page order.
CONTAINER_KINDS = ("", "grid", "pages")
CATEGORIES = ("tk", "ttk", "Plot", "Custom")


@dataclass(frozen=True)
class PropertyDef:
    """One editable widget option.

    ``default`` is the value tk uses when the option is not given; a property
    equal to its default is not stored in the form file. ``None`` means "tk
    decides" (no meaningful designer default).
    """

    name: str
    type: str
    default: Any = None
    group: str = "Appearance"
    apply: str = "constructor"
    choices: tuple[str, ...] = ()
    #: For ``variable`` properties: which variable types may be bound.
    var_types: tuple[str, ...] = ()
    minimum: float | None = None
    maximum: float | None = None
    label: str = ""
    doc: str = ""

    def __post_init__(self) -> None:
        if self.type not in PROP_TYPES:
            raise ValueError(f"{self.name}: unknown property type {self.type!r}")
        if self.apply not in APPLY_MODES:
            raise ValueError(f"{self.name}: unknown apply mode {self.apply!r}")
        if self.type == "enum" and not self.choices:
            raise ValueError(f"{self.name}: enum properties need choices")

    @property
    def tk_option(self) -> str:
        """The Tcl option name (``from_`` is ``-from`` in Tcl)."""
        return self.name.rstrip("_")

    @property
    def display(self) -> str:
        return self.label or self.name.rstrip("_")


@dataclass(frozen=True)
class EventDef:
    name: str
    kind: str = "bind"
    default: bool = False
    doc: str = ""
    #: Handler parameters after ``self``. ``None`` derives them from ``kind``
    #: (``event`` for bind sequences, none for commands and traces).
    params: tuple[str, ...] | None = None

    def __post_init__(self) -> None:
        if self.kind not in EVENT_KINDS:
            raise ValueError(f"{self.name}: unknown event kind {self.kind!r}")


@dataclass(frozen=True)
class WidgetDescriptor:
    type_id: str
    display: str
    category: str
    #: Import path of the class, ``module:Class``.
    cls: str
    name_prefix: str
    icon: str = ""
    properties: tuple[PropertyDef, ...] = ()
    events: tuple[EventDef, ...] = ()
    container: str = ""
    #: Properties a new widget starts with (e.g. a button's text).
    initial: dict[str, Any] = field(default_factory=dict)
    #: For ``pages`` containers: options of the ``add()`` call for each page,
    #: stored in the page's ``props["page"]`` mapping.
    page_properties: tuple[PropertyDef, ...] = ()
    #: How many pages a new container of this kind starts with.
    initial_pages: int = 0
    #: Modules needed at runtime (feeds import tracking).
    requires: tuple[str, ...] = ("tkinter",)
    #: PyInstaller hints: ``hiddenimports``, ``excludes``, ``datas``.
    pyi_hints: dict[str, tuple[str, ...]] = field(default_factory=dict)
    #: Natural size in pixels when no text or size option says otherwise.
    size_hint: tuple[int, int] = (80, 24)
    #: Name of the Qt mock painter; the generic labelled box if empty.
    mock: str = ""
    #: Code generation template or hook name (used from M2).
    codegen: str = ""
    #: Whether the widget takes the ``scroll`` property (x, y or both
    #: scrollbars added by codegen).
    scrollable: bool = False
    doc: str = ""

    def __post_init__(self) -> None:
        if self.container not in CONTAINER_KINDS:
            raise ValueError(f"{self.type_id}: unknown container kind {self.container!r}")
        names = [pd.name for pd in self.properties]
        if len(names) != len(set(names)):
            raise ValueError(f"{self.type_id}: duplicate property names")
        defaults = [e for e in self.events if e.default]
        if len(defaults) > 1:
            raise ValueError(f"{self.type_id}: more than one default event")

    @property
    def is_container(self) -> bool:
        return bool(self.container)

    @property
    def has_pages(self) -> bool:
        return self.container == "pages"

    @property
    def module(self) -> str:
        return self.cls.partition(":")[0]

    @property
    def class_name(self) -> str:
        return self.cls.partition(":")[2]

    def prop(self, name: str) -> PropertyDef | None:
        for pd in self.properties:
            if pd.name == name:
                return pd
        return None

    def page_prop(self, name: str) -> PropertyDef | None:
        for pd in self.page_properties:
            if pd.name == name:
                return pd
        return None

    def event(self, name: str) -> EventDef | None:
        for ev in self.events:
            if ev.name == name:
                return ev
        return None

    @property
    def default_event(self) -> EventDef | None:
        for ev in self.events:
            if ev.default:
                return ev
        return None

    def groups(self) -> Iterator[tuple[str, list[PropertyDef]]]:
        """Properties grouped for the property panel, in :data:`GROUPS` order."""
        for group in GROUPS:
            props = [pd for pd in self.properties if pd.group == group]
            if props:
                yield group, props


class WidgetRegistry:
    """All widget types known to a project: built-ins plus custom widgets."""

    def __init__(self, descriptors: Iterable[WidgetDescriptor] = ()) -> None:
        self._by_id: dict[str, WidgetDescriptor] = {}
        #: (descriptor file, message) for custom widgets that could not be loaded.
        self.problems: list[tuple[str, str]] = []
        for desc in descriptors:
            self.register(desc)

    def register(self, desc: WidgetDescriptor, *, replace: bool = False) -> None:
        if desc.type_id in self._by_id and not replace:
            raise ValueError(f"widget type {desc.type_id!r} is already registered")
        self._by_id[desc.type_id] = desc

    def __contains__(self, type_id: object) -> bool:
        return type_id in self._by_id

    def __iter__(self) -> Iterator[WidgetDescriptor]:
        return iter(self._by_id.values())

    def __len__(self) -> int:
        return len(self._by_id)

    def get(self, type_id: str) -> WidgetDescriptor:
        """The descriptor for ``type_id``, or a generic one for unknown types.

        Unknown types (e.g. a custom widget whose descriptor is missing) still
        load and display as a labelled box, so a form never fails to open.
        """
        desc = self._by_id.get(type_id)
        if desc is not None:
            return desc
        module, _, cls = type_id.rpartition(".")
        return WidgetDescriptor(
            type_id=type_id,
            display=cls or type_id,
            category="Custom",
            cls=f"{module}:{cls}" if module else type_id,
            name_prefix="w",
            doc="Unknown widget type: no descriptor is registered for it.",
        )

    def known(self, type_id: str) -> bool:
        return type_id in self._by_id

    def by_category(self) -> dict[str, list[WidgetDescriptor]]:
        out: dict[str, list[WidgetDescriptor]] = {c: [] for c in CATEGORIES}
        for desc in self._by_id.values():
            out.setdefault(desc.category, []).append(desc)
        return out

    def search(self, text: str) -> list[WidgetDescriptor]:
        needle = text.strip().lower()
        if not needle:
            return list(self._by_id.values())
        return [
            d
            for d in self._by_id.values()
            if needle in d.display.lower() or needle in d.type_id.lower() or needle in d.category.lower()
        ]
