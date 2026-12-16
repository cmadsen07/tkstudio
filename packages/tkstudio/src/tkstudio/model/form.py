"""Form document model: widgets, grid layout, events and variables.

The model is plain Python with no Qt or tkinter imports, so it can be used by
the designer, the code generator, the exporter and the tests alike. Mutations
from the UI go through :mod:`tkstudio.model.commands` so they can be undone.
"""

from __future__ import annotations

import copy
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

from . import _parse as p
from .errors import NotFoundError, SchemaError
from .ids import new_uid
from .menu import MenuItem

__all__ = [
    "FORM_KINDS",
    "FORM_SCHEMA",
    "VARIABLE_TYPES",
    "EventBinding",
    "Form",
    "FormMeta",
    "GridCell",
    "GridDef",
    "Pad",
    "TrackDef",
    "Variable",
    "WidgetNode",
    "var_key",
]

FORM_SCHEMA = 1
FORM_KINDS = ("root", "toplevel", "dialog")
VARIABLE_TYPES = ("str", "int", "float", "bool", "list", "dict")
TK_VARIABLE_TYPES = ("str", "int", "float", "bool")

Pad = int | tuple[int, int]


def _read_pad(data: dict[str, Any], key: str, path: str) -> Pad:
    value = data.get(key, 0)
    where = p.join(path, key)
    if isinstance(value, bool):
        raise SchemaError("expected an integer or [before, after]", where)
    if isinstance(value, int):
        return value
    if (
        isinstance(value, list)
        and len(value) == 2
        and all(isinstance(v, int) and not isinstance(v, bool) for v in value)
    ):
        return (value[0], value[1])
    raise SchemaError("expected an integer or [before, after]", where)


def _write_pad(value: Pad) -> int | list[int]:
    return list(value) if isinstance(value, tuple) else value


# --------------------------------------------------------------------------- grid


@dataclass
class GridCell:
    """Where a widget sits in its parent's grid (the arguments to ``grid()``)."""

    row: int = 0
    column: int = 0
    rowspan: int = 1
    columnspan: int = 1
    sticky: str = ""
    padx: Pad = 0
    pady: Pad = 0
    ipadx: int = 0
    ipady: int = 0

    def cells(self) -> Iterator[tuple[int, int]]:
        """Every (row, column) this widget occupies."""
        for r in range(self.row, self.row + max(self.rowspan, 1)):
            for c in range(self.column, self.column + max(self.columnspan, 1)):
                yield (r, c)

    def to_dict(self) -> dict[str, Any]:
        return {
            "row": self.row,
            "column": self.column,
            "rowspan": self.rowspan,
            "columnspan": self.columnspan,
            "sticky": self.sticky,
            "padx": _write_pad(self.padx),
            "pady": _write_pad(self.pady),
            "ipadx": self.ipadx,
            "ipady": self.ipady,
        }

    @classmethod
    def from_dict(cls, data: Any, path: str) -> GridCell:
        d = p.require_mapping(data, path)
        return cls(
            row=p.get_int(d, "row", path),
            column=p.get_int(d, "column", path),
            rowspan=p.get_int(d, "rowspan", path, 1),
            columnspan=p.get_int(d, "columnspan", path, 1),
            sticky=p.get_str(d, "sticky", path, ""),
            padx=_read_pad(d, "padx", path),
            pady=_read_pad(d, "pady", path),
            ipadx=p.get_int(d, "ipadx", path, 0),
            ipady=p.get_int(d, "ipady", path, 0),
        )


@dataclass
class TrackDef:
    """Settings for one grid row or column (``rowconfigure``/``columnconfigure``)."""

    weight: int = 0
    minsize: int = 0
    uniform: str | None = None
    pad: int = 0

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"weight": self.weight}
        if self.minsize:
            out["minsize"] = self.minsize
        if self.uniform is not None:
            out["uniform"] = self.uniform
        if self.pad:
            out["pad"] = self.pad
        return out

    @classmethod
    def from_dict(cls, data: Any, path: str) -> TrackDef:
        d = p.require_mapping(data, path)
        uniform = d.get("uniform")
        if uniform is not None and not isinstance(uniform, str):
            raise SchemaError("expected a string or null", p.join(path, "uniform"))
        return cls(
            weight=p.get_int(d, "weight", path, 0),
            minsize=p.get_int(d, "minsize", path, 0),
            uniform=uniform,
            pad=p.get_int(d, "pad", path, 0),
        )


@dataclass
class GridDef:
    """The grid a container lays its children out in."""

    rows: list[TrackDef] = field(default_factory=list)
    cols: list[TrackDef] = field(default_factory=list)

    def ensure_size(self, rows: int, cols: int) -> None:
        """Grow the track lists so at least ``rows`` x ``cols`` tracks exist."""
        while len(self.rows) < rows:
            self.rows.append(TrackDef())
        while len(self.cols) < cols:
            self.cols.append(TrackDef())

    def to_dict(self) -> dict[str, Any]:
        return {
            "rows": [t.to_dict() for t in self.rows],
            "cols": [t.to_dict() for t in self.cols],
        }

    @classmethod
    def from_dict(cls, data: Any, path: str) -> GridDef:
        d = p.require_mapping(data, path)
        rows = p.get_list(d, "rows", path, [])
        cols = p.get_list(d, "cols", path, [])
        return cls(
            rows=[TrackDef.from_dict(t, p.join(p.join(path, "rows"), i)) for i, t in enumerate(rows)],
            cols=[TrackDef.from_dict(t, p.join(p.join(path, "cols"), i)) for i, t in enumerate(cols)],
        )


# ------------------------------------------------------------------------ widgets


@dataclass
class EventBinding:
    """What an event is wired to. Event-sheet rows live in ``*.events.json``."""

    handler: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {"handler": self.handler}

    @classmethod
    def from_dict(cls, data: Any, path: str) -> EventBinding:
        d = p.require_mapping(data, path)
        handler = d.get("handler")
        if handler is not None and not isinstance(handler, str):
            raise SchemaError("expected a string or null", p.join(path, "handler"))
        return cls(handler=handler)


_WIDGET_KEYS = {"uid", "name", "type", "props", "grid", "grid_def", "events", "children"}


@dataclass
class WidgetNode:
    """One widget. ``uid`` never changes; ``name`` is the Python attribute name.

    ``grid`` is ``None`` only for a form's root container. ``grid_def`` is set
    for containers (they own a grid and may have children).
    """

    type: str
    name: str
    uid: str = field(default_factory=new_uid)
    props: dict[str, Any] = field(default_factory=dict)
    grid: GridCell | None = None
    grid_def: GridDef | None = None
    events: dict[str, EventBinding] = field(default_factory=dict)
    children: list[WidgetNode] = field(default_factory=list)
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def is_container(self) -> bool:
        return self.grid_def is not None

    def walk(self, depth: int = 0) -> Iterator[tuple[WidgetNode, WidgetNode | None, int]]:
        """Depth-first ``(node, parent, depth)``; this node's parent is ``None``."""
        stack: list[tuple[WidgetNode, WidgetNode | None, int]] = [(self, None, depth)]
        while stack:
            node, parent, d = stack.pop()
            yield node, parent, d
            for child in reversed(node.children):
                stack.append((child, node, d + 1))

    def clone(self, *, new_uids: bool = False) -> WidgetNode:
        """Deep copy. With ``new_uids`` every node in the subtree gets a fresh uid."""
        dup = copy.deepcopy(self)
        if new_uids:
            for node, _, _ in dup.walk():
                node.uid = new_uid()
        return dup

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"uid": self.uid, "name": self.name, "type": self.type}
        if self.props:
            out["props"] = copy.deepcopy(self.props)
        if self.grid is not None:
            out["grid"] = self.grid.to_dict()
        if self.grid_def is not None:
            out["grid_def"] = self.grid_def.to_dict()
        if self.events:
            out["events"] = {k: v.to_dict() for k, v in self.events.items()}
        if self.grid_def is not None or self.children:
            out["children"] = [c.to_dict() for c in self.children]
        out.update(copy.deepcopy(self.extra))
        return out

    @classmethod
    def from_dict(cls, data: Any, path: str) -> WidgetNode:
        d = p.require_mapping(data, path)
        grid = d.get("grid")
        grid_def = d.get("grid_def")
        events = p.get_mapping(d, "events", path, {})
        children = p.get_list(d, "children", path, [])
        props = p.get_mapping(d, "props", path, {})
        ev_path = p.join(path, "events")
        ch_path = p.join(path, "children")
        return cls(
            uid=p.get_str(d, "uid", path),
            name=p.get_str(d, "name", path),
            type=p.get_str(d, "type", path),
            props=copy.deepcopy(props),
            grid=None if grid is None else GridCell.from_dict(grid, p.join(path, "grid")),
            grid_def=None if grid_def is None else GridDef.from_dict(grid_def, p.join(path, "grid_def")),
            events={k: EventBinding.from_dict(v, p.join(ev_path, k)) for k, v in events.items()},
            children=[cls.from_dict(c, p.join(ch_path, i)) for i, c in enumerate(children)],
            extra=copy.deepcopy(p.extras(d, _WIDGET_KEYS)),
        )


# ---------------------------------------------------------------------- variables


@dataclass
class Variable:
    """A named form- or app-level variable.

    With ``tk`` true it becomes a ``StringVar``/``IntVar``/``DoubleVar``/
    ``BooleanVar`` that widgets can bind to; otherwise a plain attribute.
    """

    name: str
    type: str = "str"
    default: Any = ""
    tk: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "type": self.type, "default": copy.deepcopy(self.default), "tk": self.tk}

    @classmethod
    def from_dict(cls, data: Any, path: str) -> Variable:
        d = p.require_mapping(data, path)
        if "default" not in d:
            raise SchemaError("required field is missing", p.join(path, "default"))
        return cls(
            name=p.get_str(d, "name", path),
            type=p.get_str(d, "type", path),
            default=copy.deepcopy(d["default"]),
            tk=p.get_bool(d, "tk", path, True),
        )


# --------------------------------------------------------------------------- form


@dataclass
class FormMeta:
    id: str
    class_name: str
    kind: str = "root"
    title: str = ""
    size: tuple[int, int] = (480, 320)
    resizable: tuple[bool, bool] = (True, True)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "class": self.class_name,
            "kind": self.kind,
            "title": self.title,
            "size": list(self.size),
            "resizable": list(self.resizable),
        }

    @classmethod
    def from_dict(cls, data: Any, path: str) -> FormMeta:
        d = p.require_mapping(data, path)
        size = p.get_list(d, "size", path, [480, 320])
        if len(size) != 2 or not all(isinstance(v, int) and not isinstance(v, bool) for v in size):
            raise SchemaError("expected [width, height] integers", p.join(path, "size"))
        resizable = p.get_list(d, "resizable", path, [True, True])
        if len(resizable) != 2 or not all(isinstance(v, bool) for v in resizable):
            raise SchemaError("expected [x, y] booleans", p.join(path, "resizable"))
        return cls(
            id=p.get_str(d, "id", path),
            class_name=p.get_str(d, "class", path),
            kind=p.get_str(d, "kind", path, "root"),
            title=p.get_str(d, "title", path, ""),
            size=(size[0], size[1]),
            resizable=(resizable[0], resizable[1]),
        )


_FORM_KEYS = {"schema", "form", "variables", "root", "menubar", "var_events"}


def var_key(name: str) -> str:
    """The dispatch key of a variable's ``changed`` event: ``$name``."""
    return f"${name}"


@dataclass
class Form:
    meta: FormMeta
    root: WidgetNode
    variables: list[Variable] = field(default_factory=list)
    #: Top-level menus (cascades). Empty means the form has no menubar.
    menubar: list[MenuItem] = field(default_factory=list)
    #: Variable name -> binding of its ``changed`` event (form or app variables).
    var_events: dict[str, EventBinding] = field(default_factory=dict)
    #: Event-sheet rows (JSON dicts). Stored in ``<form>.events.json``, not in the form file.
    sheet: list[dict[str, Any]] = field(default_factory=list)
    extra: dict[str, Any] = field(default_factory=dict)

    # ---- construction

    @classmethod
    def new(cls, form_id: str, class_name: str | None = None, *, kind: str = "root", title: str = "") -> Form:
        """A new empty form whose root is a ``ttk.Frame`` filling the window."""
        class_name = class_name or "".join(part.capitalize() for part in form_id.split("_")) + "Form"
        root = WidgetNode(
            type="ttk.Frame",
            name="frm_root",
            grid=None,
            grid_def=GridDef(rows=[TrackDef(weight=1)], cols=[TrackDef(weight=1)]),
        )
        return cls(meta=FormMeta(id=form_id, class_name=class_name, kind=kind, title=title or form_id), root=root)

    # ---- queries

    def walk(self) -> Iterator[tuple[WidgetNode, WidgetNode | None, int]]:
        return self.root.walk()

    def widgets(self) -> Iterator[WidgetNode]:
        for node, _, _ in self.walk():
            yield node

    def find(self, uid: str) -> WidgetNode:
        for node in self.widgets():
            if node.uid == uid:
                return node
        raise NotFoundError(f"no widget with uid {uid} in form {self.meta.id!r}")

    def find_by_name(self, name: str) -> WidgetNode:
        for node in self.widgets():
            if node.name == name:
                return node
        raise NotFoundError(f"no widget named {name!r} in form {self.meta.id!r}")

    def parent_of(self, uid: str) -> WidgetNode | None:
        """The parent of ``uid``; ``None`` for the root. Raises if not found."""
        for node, parent, _ in self.walk():
            if node.uid == uid:
                return parent
        raise NotFoundError(f"no widget with uid {uid} in form {self.meta.id!r}")

    def contains(self, uid: str) -> bool:
        return any(node.uid == uid for node in self.widgets())

    def variable(self, name: str) -> Variable:
        for var in self.variables:
            if var.name == name:
                return var
        raise NotFoundError(f"no variable {name!r} in form {self.meta.id!r}")

    def handlers(self) -> dict[str, list[tuple[str, str]]]:
        """Handler name -> list of (widget or menu item uid, event) bound to it.

        Menu entries report the event ``"command"``.
        """
        out: dict[str, list[tuple[str, str]]] = {}
        for node in self.widgets():
            for event, binding in node.events.items():
                if binding.handler:
                    out.setdefault(binding.handler, []).append((node.uid, event))
        for item in self.menu_items():
            if item.handler:
                out.setdefault(item.handler, []).append((item.uid, "command"))
        for name, binding in self.var_events.items():
            if binding.handler:
                out.setdefault(binding.handler, []).append((var_key(name), "changed"))
        return out

    def menu_items(self) -> Iterator[MenuItem]:
        for top in self.menubar:
            for item, _ in top.walk():
                yield item

    def names_in_use(self) -> set[str]:
        return {node.name for node in self.widgets()}

    def unique_name(self, base: str) -> str:
        """``base`` if free, else ``base_2``, ``base_3`` ..."""
        used = self.names_in_use()
        if base not in used:
            return base
        n = 2
        while f"{base}_{n}" in used:
            n += 1
        return f"{base}_{n}"

    # ---- serialization

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "schema": FORM_SCHEMA,
            "form": self.meta.to_dict(),
            "variables": [v.to_dict() for v in self.variables],
            "root": self.root.to_dict(),
        }
        if self.menubar:
            out["menubar"] = [m.to_dict() for m in self.menubar]
        if self.var_events:
            out["var_events"] = {k: v.to_dict() for k, v in self.var_events.items()}
        out.update(copy.deepcopy(self.extra))
        return out

    @classmethod
    def from_dict(cls, data: Any, path: str = "") -> Form:
        """Parse a form document that is already at :data:`FORM_SCHEMA`.

        Use :func:`tkstudio.model.schema.load_form_dict` to migrate older documents.
        """
        d = p.require_mapping(data, path)
        schema = p.get_int(d, "schema", path)
        if schema != FORM_SCHEMA:
            raise SchemaError(f"expected schema {FORM_SCHEMA}, got {schema}", p.join(path, "schema"))
        variables = p.get_list(d, "variables", path, [])
        v_path = p.join(path, "variables")
        m_path = p.join(path, "menubar")
        ve_path = p.join(path, "var_events")
        return cls(
            meta=FormMeta.from_dict(p.get_mapping(d, "form", path), p.join(path, "form")),
            root=WidgetNode.from_dict(p.get_mapping(d, "root", path), p.join(path, "root")),
            variables=[Variable.from_dict(v, p.join(v_path, i)) for i, v in enumerate(variables)],
            menubar=[
                MenuItem.from_dict(m, p.join(m_path, i)) for i, m in enumerate(p.get_list(d, "menubar", path, []))
            ],
            var_events={
                k: EventBinding.from_dict(v, p.join(ve_path, k))
                for k, v in p.get_mapping(d, "var_events", path, {}).items()
            },
            extra=copy.deepcopy(p.extras(d, _FORM_KEYS)),
        )
