"""Undoable model edits.

Every change the designer makes to a form goes through a :class:`Command`
pushed onto an :class:`UndoStack`. Commands are Qt-free, so they can be tested
without a display. The designer wraps the same stack with
:mod:`tkstudio.qt.undo_bridge` to drive Qt's undo/redo actions.

Commands follow the QUndoCommand shape: ``redo()`` applies, ``undo()`` reverts,
``merge_id``/``merge_with`` combine consecutive edits (e.g. typing into a
property field becomes one undo step). A command validates in ``redo()`` before
mutating, so a failed command leaves the model untouched and is not pushed.
"""

from __future__ import annotations

import copy
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from .form import TK_VARIABLE_TYPES, EventBinding, Form, GridCell, TrackDef, Variable, WidgetNode
from .menu import MenuItem
from .project import Project
from .sheet import rename_variable_in_rows, rename_widget_in_rows
from .validation import is_identifier

__all__ = [
    "VARIABLE_PROPS",
    "AddVariable",
    "AddWidget",
    "Command",
    "CommandError",
    "InsertTrack",
    "MacroCommand",
    "MoveWidget",
    "RemoveTrack",
    "RemoveVariable",
    "RemoveWidget",
    "RenameWidget",
    "SetEventHandler",
    "SetFormMeta",
    "SetGrid",
    "SetMenubar",
    "SetProperty",
    "SetSheet",
    "SetTrack",
    "SetVarHandler",
    "SetVariable",
    "UndoStack",
]


class CommandError(ValueError):
    """A command cannot be applied to the current model state."""


class Command:
    """Base class. Subclasses implement ``redo`` and ``undo``."""

    text: str = ""
    #: Commands with the same non-negative merge id may be merged by ``merge_with``.
    merge_id: int = -1

    def redo(self) -> None:  # pragma: no cover - abstract
        raise NotImplementedError

    def undo(self) -> None:  # pragma: no cover - abstract
        raise NotImplementedError

    def merge_with(self, other: Command) -> bool:
        """Absorb ``other`` (already applied) into this command. Return True if merged."""
        return False


@dataclass
class MacroCommand(Command):
    """Several commands applied and undone as one step."""

    text: str = ""
    children: list[Command] = field(default_factory=list)

    def redo(self) -> None:
        for cmd in self.children:
            cmd.redo()

    def undo(self) -> None:
        for cmd in reversed(self.children):
            cmd.undo()


class UndoStack:
    """Linear undo history with merging, macros, a clean marker and a size limit."""

    def __init__(self, limit: int = 500) -> None:
        if limit < 1:
            raise ValueError("limit must be >= 1")
        self._commands: list[Command] = []
        self._index = 0  # number of applied commands
        self._clean = 0  # index at which the document matches disk; -1 = unreachable
        self._limit = limit
        self._macro: list[MacroCommand] = []
        self._listeners: list[Callable[[UndoStack], None]] = []

    # ---- observers

    def subscribe(self, fn: Callable[[UndoStack], None]) -> Callable[[], None]:
        """Call ``fn(stack)`` after every change. Returns an unsubscribe function."""
        self._listeners.append(fn)
        return lambda: self._listeners.remove(fn)

    def _notify(self) -> None:
        for fn in list(self._listeners):
            fn(self)

    # ---- state

    @property
    def index(self) -> int:
        return self._index

    def __len__(self) -> int:
        return len(self._commands)

    def can_undo(self) -> bool:
        return self._index > 0 and not self._macro

    def can_redo(self) -> bool:
        return self._index < len(self._commands) and not self._macro

    def undo_text(self) -> str:
        return self._commands[self._index - 1].text if self.can_undo() else ""

    def redo_text(self) -> str:
        return self._commands[self._index].text if self.can_redo() else ""

    def is_clean(self) -> bool:
        return self._clean == self._index

    def set_clean(self) -> None:
        self._clean = self._index
        self._notify()

    def clear(self) -> None:
        self._commands.clear()
        self._index = 0
        self._clean = 0
        self._macro.clear()
        self._notify()

    # ---- editing

    def push(self, cmd: Command) -> None:
        """Apply ``cmd`` and record it. If ``redo`` raises, nothing is recorded."""
        cmd.redo()
        if self._macro:
            self._macro[-1].children.append(cmd)
            return
        self._record(cmd)

    def _record(self, cmd: Command) -> None:
        if self._index < len(self._commands):
            del self._commands[self._index :]
            if self._clean > self._index:
                self._clean = -1
        top = self._commands[-1] if self._commands else None
        if (
            top is not None
            and cmd.merge_id >= 0
            and top.merge_id == cmd.merge_id
            and self._clean != self._index  # never merge across a save point
            and top.merge_with(cmd)
        ):
            self._notify()
            return
        self._commands.append(cmd)
        self._index += 1
        overflow = len(self._commands) - self._limit
        if overflow > 0:
            del self._commands[:overflow]
            self._index -= overflow
            self._clean = self._clean - overflow if self._clean >= overflow else -1
        self._notify()

    def begin_macro(self, text: str) -> None:
        self._macro.append(MacroCommand(text=text))

    def end_macro(self) -> None:
        if not self._macro:
            raise RuntimeError("end_macro without begin_macro")
        macro = self._macro.pop()
        if not macro.children:
            return
        if self._macro:
            self._macro[-1].children.append(macro)
        else:
            self._record(macro)

    def abort_macro(self) -> None:
        """Undo everything in the open macro and discard it."""
        if not self._macro:
            raise RuntimeError("abort_macro without begin_macro")
        self._macro.pop().undo()

    def undo(self) -> None:
        if not self.can_undo():
            return
        self._index -= 1
        self._commands[self._index].undo()
        self._notify()

    def redo(self) -> None:
        if not self.can_redo():
            return
        self._commands[self._index].redo()
        self._index += 1
        self._notify()


# --------------------------------------------------------------------- helpers


def _container(form: Form, uid: str) -> WidgetNode:
    node = form.find(uid)
    if node.grid_def is None:
        raise CommandError(f"{node.name!r} is not a container")
    return node


def _check_free_name(form: Form, name: str, *, ignore_uid: str | None = None) -> None:
    if not is_identifier(name):
        raise CommandError(f"{name!r} is not a valid Python identifier")
    for node in form.widgets():
        if node.name == name and node.uid != ignore_uid:
            raise CommandError(f"the name {name!r} is already used")


# -------------------------------------------------------------------- widgets


class AddWidget(Command):
    def __init__(self, form: Form, parent_uid: str, node: WidgetNode, index: int | None = None) -> None:
        self.form = form
        self.parent_uid = parent_uid
        self.node = node
        self.index = index
        self.text = f"Add {node.name}"

    def redo(self) -> None:
        parent = _container(self.form, self.parent_uid)
        existing = {n.uid for n in self.form.widgets()}
        names = self.form.names_in_use()
        for n, _, _ in self.node.walk():
            if n.uid in existing:
                raise CommandError(f"uid {n.uid} already exists in the form")
            if n.name in names:
                raise CommandError(f"the name {n.name!r} is already used")
            names.add(n.name)
        if self.node.grid is None:
            raise CommandError("a child widget needs a grid position")
        index = len(parent.children) if self.index is None else self.index
        parent.children.insert(index, self.node)
        self.index = index

    def undo(self) -> None:
        parent = self.form.find(self.parent_uid)
        parent.children.remove(self.node)


class RemoveWidget(Command):
    def __init__(self, form: Form, uid: str) -> None:
        self.form = form
        self.uid = uid
        self.parent_uid: str | None = None
        self.index = -1
        self.node: WidgetNode | None = None
        self.text = "Delete widget"

    def redo(self) -> None:
        parent = self.form.parent_of(self.uid)
        if parent is None:
            raise CommandError("the root container cannot be deleted")
        node = self.form.find(self.uid)
        self.parent_uid = parent.uid
        self.index = parent.children.index(node)
        self.node = node
        self.text = f"Delete {node.name}"
        parent.children.pop(self.index)

    def undo(self) -> None:
        assert self.node is not None and self.parent_uid is not None
        self.form.find(self.parent_uid).children.insert(self.index, self.node)


class MoveWidget(Command):
    """Re-parent and/or re-position a widget."""

    def __init__(self, form: Form, uid: str, new_parent_uid: str, grid: GridCell, index: int | None = None) -> None:
        self.form = form
        self.uid = uid
        self.new_parent_uid = new_parent_uid
        self.new_grid = copy.deepcopy(grid)
        self.new_index = index
        self.old_parent_uid: str | None = None
        self.old_index = -1
        self.old_grid: GridCell | None = None
        self.text = "Move widget"

    def redo(self) -> None:
        old_parent = self.form.parent_of(self.uid)
        if old_parent is None:
            raise CommandError("the root container cannot be moved")
        node = self.form.find(self.uid)
        new_parent = _container(self.form, self.new_parent_uid)
        if any(n.uid == self.new_parent_uid for n, _, _ in node.walk()):
            raise CommandError("a widget cannot be moved into itself")
        self.old_parent_uid = old_parent.uid
        self.old_index = old_parent.children.index(node)
        self.old_grid = copy.deepcopy(node.grid)
        self.text = f"Move {node.name}"
        old_parent.children.pop(self.old_index)
        index = len(new_parent.children) if self.new_index is None else min(self.new_index, len(new_parent.children))
        new_parent.children.insert(index, node)
        node.grid = copy.deepcopy(self.new_grid)

    def undo(self) -> None:
        assert self.old_parent_uid is not None
        node = self.form.find(self.uid)
        self.form.find(self.new_parent_uid).children.remove(node)
        self.form.find(self.old_parent_uid).children.insert(self.old_index, node)
        node.grid = copy.deepcopy(self.old_grid)


_UNSET = object()


class SetProperty(Command):
    """Set (or with ``value=None`` and ``remove=True``, delete) a widget property.

    Consecutive edits of the same property of the same widget merge into one
    undo step when ``mergeable`` is true (used while typing in a field).
    """

    merge_id = 1

    def __init__(
        self, form: Form, uid: str, key: str, value: Any, *, remove: bool = False, mergeable: bool = False
    ) -> None:
        self.form = form
        self.uid = uid
        self.key = key
        self.value = copy.deepcopy(value)
        self.remove = remove
        self.mergeable = mergeable
        self._captured = False
        self.had = False
        self.old: Any = None
        self.text = f"Set {key}"

    def redo(self) -> None:
        node = self.form.find(self.uid)
        if not self._captured:
            self._captured = True
            self.had = self.key in node.props
            self.old = copy.deepcopy(node.props[self.key]) if self.had else None
        if self.remove:
            node.props.pop(self.key, None)
        else:
            node.props[self.key] = copy.deepcopy(self.value)

    def undo(self) -> None:
        node = self.form.find(self.uid)
        if self.had:
            node.props[self.key] = copy.deepcopy(self.old)
        else:
            node.props.pop(self.key, None)

    def merge_with(self, other: Command) -> bool:
        if not (isinstance(other, SetProperty) and self.mergeable and other.mergeable):
            return False
        if other.form is not self.form or (other.uid, other.key) != (self.uid, self.key):
            return False
        self.value = other.value
        self.remove = other.remove
        return True


class SetGrid(Command):
    merge_id = 2

    def __init__(self, form: Form, uid: str, grid: GridCell, *, mergeable: bool = False) -> None:
        self.form = form
        self.uid = uid
        self.grid = copy.deepcopy(grid)
        self.mergeable = mergeable
        self.old: GridCell | None = None
        self.text = "Change grid position"

    def redo(self) -> None:
        node = self.form.find(self.uid)
        if self.form.parent_of(self.uid) is None:
            raise CommandError("the root container has no grid position")
        if self.old is None:
            self.old = copy.deepcopy(node.grid)
        node.grid = copy.deepcopy(self.grid)

    def undo(self) -> None:
        self.form.find(self.uid).grid = copy.deepcopy(self.old)

    def merge_with(self, other: Command) -> bool:
        if not (isinstance(other, SetGrid) and self.mergeable and other.mergeable):
            return False
        if other.form is not self.form or other.uid != self.uid:
            return False
        self.grid = other.grid
        return True


class RenameWidget(Command):
    def __init__(self, form: Form, uid: str, new_name: str) -> None:
        self.form = form
        self.uid = uid
        self.new_name = new_name
        self.old_name: str | None = None
        self.text = f"Rename to {new_name}"

    def redo(self) -> None:
        node = self.form.find(self.uid)
        _check_free_name(self.form, self.new_name, ignore_uid=self.uid)
        self.old_name = node.name
        self.old_sheet = copy.deepcopy(self.form.sheet)
        node.name = self.new_name
        rename_widget_in_rows(self.form.sheet, self.old_name, self.new_name)

    def undo(self) -> None:
        assert self.old_name is not None
        self.form.find(self.uid).name = self.old_name
        self.form.sheet = self.old_sheet


class SetEventHandler(Command):
    """Bind ``event`` of a widget to ``handler``; ``handler=None`` removes the binding."""

    def __init__(self, form: Form, uid: str, event: str, handler: str | None) -> None:
        self.form = form
        self.uid = uid
        self.event = event
        self.handler = handler
        self.old: EventBinding | None = None
        self.had = False
        self.text = f"Bind {event}" if handler else f"Unbind {event}"

    def redo(self) -> None:
        if self.handler is not None and not is_identifier(self.handler):
            raise CommandError(f"{self.handler!r} is not a valid handler name")
        node = self.form.find(self.uid)
        self.had = self.event in node.events
        self.old = copy.deepcopy(node.events.get(self.event))
        if self.handler is None:
            node.events.pop(self.event, None)
        else:
            node.events[self.event] = EventBinding(handler=self.handler)

    def undo(self) -> None:
        node = self.form.find(self.uid)
        if self.had:
            node.events[self.event] = copy.deepcopy(self.old)  # type: ignore[assignment]
        else:
            node.events.pop(self.event, None)


# ------------------------------------------------------------------ variables


#: Widget properties that name a variable. Renaming a variable rewrites them.
VARIABLE_PROPS = ("textvariable", "variable", "listvariable")


def _var_list(form: Form, project: Project | None) -> list[Variable]:
    """The list a variable command edits: the form's, or the project's app variables."""
    return project.app_variables if project is not None else form.variables


class AddVariable(Command):
    """Declare a variable on ``form``, or an app variable when ``project`` is given."""

    def __init__(self, form: Form, variable: Variable, index: int | None = None, *, project: Project | None = None):
        self.form = form
        self.project = project
        self.variable = variable
        self.index = index
        self.text = f"Add variable {variable.name}"

    def redo(self) -> None:
        variables = _var_list(self.form, self.project)
        if not is_identifier(self.variable.name):
            raise CommandError(f"{self.variable.name!r} is not a valid identifier")
        if any(v.name == self.variable.name for v in variables):
            raise CommandError(f"variable {self.variable.name!r} already exists")
        index = len(variables) if self.index is None else self.index
        variables.insert(index, self.variable)
        self.index = index

    def undo(self) -> None:
        _var_list(self.form, self.project).remove(self.variable)


class RemoveVariable(Command):
    """Delete a variable. Bindings to it are left for validation to report."""

    def __init__(self, form: Form, name: str, *, project: Project | None = None) -> None:
        self.form = form
        self.project = project
        self.name = name
        self.index = -1
        self.variable: Variable | None = None
        self.text = f"Delete variable {name}"

    def redo(self) -> None:
        variables = _var_list(self.form, self.project)
        found = [v for v in variables if v.name == self.name]
        if not found:
            raise CommandError(f"no variable {self.name!r}")
        self.variable = found[0]
        self.index = variables.index(self.variable)
        variables.pop(self.index)

    def undo(self) -> None:
        assert self.variable is not None
        _var_list(self.form, self.project).insert(self.index, self.variable)


class SetVariable(Command):
    """Replace a variable's declaration (type, default, tk flag, name).

    A rename rewrites the references to it: bound widget properties, menu
    entries and ``var_events`` in ``form`` (form scope) or in every form of
    ``forms`` (app scope, where a form variable of the same name does not shadow it).
    """

    def __init__(
        self,
        form: Form,
        name: str,
        new: Variable,
        *,
        project: Project | None = None,
        forms: list[Form] | None = None,
    ) -> None:
        self.form = form
        self.project = project
        self.name = name
        self.new = copy.deepcopy(new)
        self.forms = forms if forms is not None else [form]
        self.before: list[tuple[Form, dict[str, Any], list[dict[str, Any]]]] = []
        self.old: Variable | None = None
        self.index = -1
        self.text = f"Edit variable {name}"

    def _targets(self) -> list[Form]:
        if self.project is None:
            return [self.form]
        return [f for f in self.forms if not any(v.name == self.name for v in f.variables)]

    def redo(self) -> None:
        variables = _var_list(self.form, self.project)
        found = [v for v in variables if v.name == self.name]
        if not found:
            raise CommandError(f"no variable {self.name!r}")
        new_name = self.new.name
        if not is_identifier(new_name):
            raise CommandError(f"{new_name!r} is not a valid identifier")
        if new_name != self.name and any(v.name == new_name for v in variables):
            raise CommandError(f"variable {new_name!r} already exists")
        if self.new.tk and self.new.type not in TK_VARIABLE_TYPES:
            raise CommandError(f"{self.new.type} variables cannot be tk Variables")
        self.old = found[0]
        self.index = variables.index(self.old)
        self.before = []
        if new_name != self.name:
            for form in self._targets():
                self.before.append((form, form.to_dict(), copy.deepcopy(form.sheet)))
                _rename_variable_refs(form, self.name, new_name)
        variables[self.index] = copy.deepcopy(self.new)

    def undo(self) -> None:
        assert self.old is not None
        _var_list(self.form, self.project)[self.index] = self.old
        for form, data, sheet in reversed(self.before):
            restored = Form.from_dict(data)
            form.root = restored.root
            form.menubar = restored.menubar
            form.var_events = restored.var_events
            form.sheet = sheet


def _rename_variable_refs(form: Form, old: str, new: str) -> None:
    for node in form.widgets():
        for key in VARIABLE_PROPS:
            if node.props.get(key) == old:
                node.props[key] = new
    for item in form.menu_items():
        if item.variable == old:
            item.variable = new
    if old in form.var_events:
        form.var_events = {(new if k == old else k): v for k, v in form.var_events.items()}
    rename_variable_in_rows(form.sheet, old, new)


class SetSheet(Command):
    """Replace a form's event-sheet rows (every sheet edit is one of these)."""

    def __init__(self, form: Form, rows: list[dict[str, Any]], text: str = "Edit event sheet") -> None:
        self.form = form
        self.rows = copy.deepcopy(rows)
        self.old: list[dict[str, Any]] = []
        self.text = text

    def redo(self) -> None:
        self.old = self.form.sheet
        self.form.sheet = copy.deepcopy(self.rows)

    def undo(self) -> None:
        self.form.sheet = self.old


class SetVarHandler(Command):
    """Bind the ``changed`` event of variable ``name`` to ``handler`` (``None`` unbinds)."""

    def __init__(self, form: Form, name: str, handler: str | None) -> None:
        self.form = form
        self.name = name
        self.handler = handler
        self.old: EventBinding | None = None
        self.text = f"Bind {name} changed" if handler else f"Unbind {name} changed"

    def redo(self) -> None:
        if self.handler is not None and not is_identifier(self.handler):
            raise CommandError(f"{self.handler!r} is not a valid handler name")
        self.old = copy.deepcopy(self.form.var_events.get(self.name))
        if self.handler is None:
            self.form.var_events.pop(self.name, None)
        else:
            self.form.var_events[self.name] = EventBinding(handler=self.handler)

    def undo(self) -> None:
        if self.old is None:
            self.form.var_events.pop(self.name, None)
        else:
            self.form.var_events[self.name] = copy.deepcopy(self.old)


# --------------------------------------------------------------------- tracks


def _tracks(node: WidgetNode, axis: str) -> list[TrackDef]:
    if axis not in ("row", "col"):
        raise CommandError("axis must be 'row' or 'col'")
    assert node.grid_def is not None
    return node.grid_def.rows if axis == "row" else node.grid_def.cols


class InsertTrack(Command):
    """Insert a row/column at ``index`` and shift children at or after it."""

    def __init__(self, form: Form, container_uid: str, axis: str, index: int, track: TrackDef | None = None) -> None:
        self.form = form
        self.uid = container_uid
        self.axis = axis
        self.index = index
        self.track = track or TrackDef()
        self.grids: dict[str, GridCell] = {}
        self.text = f"Insert {'row' if axis == 'row' else 'column'}"

    def redo(self) -> None:
        node = _container(self.form, self.uid)
        tracks = _tracks(node, self.axis)
        if not 0 <= self.index <= len(tracks):
            raise CommandError("track index out of range")
        self.grids = {c.uid: copy.deepcopy(c.grid) for c in node.children if c.grid is not None}
        tracks.insert(self.index, copy.deepcopy(self.track))
        for child in node.children:
            assert child.grid is not None
            if self.axis == "row":
                if child.grid.row >= self.index:
                    child.grid.row += 1
                elif child.grid.row + child.grid.rowspan > self.index:
                    child.grid.rowspan += 1
            else:
                if child.grid.column >= self.index:
                    child.grid.column += 1
                elif child.grid.column + child.grid.columnspan > self.index:
                    child.grid.columnspan += 1

    def undo(self) -> None:
        node = self.form.find(self.uid)
        _tracks(node, self.axis).pop(self.index)
        for child in node.children:
            if child.uid in self.grids:
                child.grid = copy.deepcopy(self.grids[child.uid])


class RemoveTrack(Command):
    """Remove an empty row/column and shift children after it back by one.

    Refuses when a widget sits only in that track; spanning widgets shrink.
    """

    def __init__(self, form: Form, container_uid: str, axis: str, index: int) -> None:
        self.form = form
        self.uid = container_uid
        self.axis = axis
        self.index = index
        self.removed: TrackDef | None = None
        self.grids: dict[str, GridCell] = {}
        self.text = f"Delete {'row' if axis == 'row' else 'column'}"

    def redo(self) -> None:
        node = _container(self.form, self.uid)
        tracks = _tracks(node, self.axis)
        if not 0 <= self.index < len(tracks):
            raise CommandError("track index out of range")
        for child in node.children:
            assert child.grid is not None
            start, span = (
                (child.grid.row, child.grid.rowspan)
                if self.axis == "row"
                else (child.grid.column, child.grid.columnspan)
            )
            if start == self.index and span == 1:
                raise CommandError(
                    f"{child.name!r} is in this {'row' if self.axis == 'row' else 'column'}; move it first"
                )
        self.grids = {c.uid: copy.deepcopy(c.grid) for c in node.children if c.grid is not None}
        self.removed = tracks.pop(self.index)
        for child in node.children:
            g = child.grid
            assert g is not None
            if self.axis == "row":
                if g.row > self.index:
                    g.row -= 1
                elif g.row <= self.index < g.row + g.rowspan:
                    g.rowspan -= 1
            else:
                if g.column > self.index:
                    g.column -= 1
                elif g.column <= self.index < g.column + g.columnspan:
                    g.columnspan -= 1

    def undo(self) -> None:
        node = self.form.find(self.uid)
        assert self.removed is not None
        _tracks(node, self.axis).insert(self.index, self.removed)
        for child in node.children:
            if child.uid in self.grids:
                child.grid = copy.deepcopy(self.grids[child.uid])


class SetTrack(Command):
    merge_id = 3

    def __init__(
        self, form: Form, container_uid: str, axis: str, index: int, track: TrackDef, *, mergeable: bool = False
    ) -> None:
        self.form = form
        self.uid = container_uid
        self.axis = axis
        self.index = index
        self.track = copy.deepcopy(track)
        self.mergeable = mergeable
        self.old: TrackDef | None = None
        self.text = f"Change {'row' if axis == 'row' else 'column'} {index}"

    def redo(self) -> None:
        node = _container(self.form, self.uid)
        tracks = _tracks(node, self.axis)
        if not 0 <= self.index < len(tracks):
            raise CommandError("track index out of range")
        if self.old is None:
            self.old = copy.deepcopy(tracks[self.index])
        tracks[self.index] = copy.deepcopy(self.track)

    def undo(self) -> None:
        _tracks(self.form.find(self.uid), self.axis)[self.index] = copy.deepcopy(self.old)  # type: ignore[call-overload]

    def merge_with(self, other: Command) -> bool:
        if not (isinstance(other, SetTrack) and self.mergeable and other.mergeable):
            return False
        if other.form is not self.form or (other.uid, other.axis, other.index) != (self.uid, self.axis, self.index):
            return False
        self.track = other.track
        return True


# ----------------------------------------------------------------------- meta


class SetFormMeta(Command):
    """Set one field of the form's metadata (title, size, resizable, kind, class_name)."""

    _FIELDS: frozenset[str] = frozenset({"title", "size", "resizable", "kind", "class_name"})
    merge_id = 4

    def __init__(self, form: Form, field_name: str, value: Any, *, mergeable: bool = False) -> None:
        if field_name not in self._FIELDS:
            raise CommandError(f"cannot set form field {field_name!r}")
        self.form = form
        self.field_name = field_name
        self.value = value
        self.mergeable = mergeable
        self.old: Any = _UNSET
        self.text = f"Set form {field_name}"

    def redo(self) -> None:
        if self.field_name == "class_name" and not is_identifier(self.value):
            raise CommandError(f"{self.value!r} is not a valid class name")
        if self.old is _UNSET:
            self.old = getattr(self.form.meta, self.field_name)
        setattr(self.form.meta, self.field_name, self.value)

    def undo(self) -> None:
        setattr(self.form.meta, self.field_name, self.old)

    def merge_with(self, other: Command) -> bool:
        if not (isinstance(other, SetFormMeta) and self.mergeable and other.mergeable):
            return False
        if other.form is not self.form or other.field_name != self.field_name:
            return False
        self.value = other.value
        return True


class SetMenubar(Command):
    """Replace the form's whole menubar (the menubar editor commits as one step)."""

    def __init__(self, form: Form, menubar: list[MenuItem]) -> None:
        self.form = form
        self.new = copy.deepcopy(menubar)
        self.old: list[MenuItem] | None = None
        self.text = "Edit menubar"

    def redo(self) -> None:
        if self.old is None:
            self.old = copy.deepcopy(self.form.menubar)
        self.form.menubar = copy.deepcopy(self.new)

    def undo(self) -> None:
        assert self.old is not None
        self.form.menubar = copy.deepcopy(self.old)
