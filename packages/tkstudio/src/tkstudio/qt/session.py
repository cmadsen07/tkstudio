"""Qt-side state for an open project: per-form undo stacks and selection.

The model stays the single source of truth. A :class:`FormSession` owns a
form's :class:`UndoStack` and emits ``changed`` after every command, undo or
redo; views re-read the model when they get it. Selection is by uid.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, Signal

from ..design import ops
from ..model.commands import CommandError, UndoStack
from ..model.errors import ModelError
from ..model.form import Form, WidgetNode
from ..model.io import ProjectFolder
from ..model.validation import Problem
from ..widgets.builtin import builtin_registry
from ..widgets.descriptor import WidgetDescriptor, WidgetRegistry
from .undo_bridge import UndoBridge

__all__ = ["FormSession", "ProjectSession"]


class FormSession(QObject):
    changed = Signal()
    selection_changed = Signal()
    #: A user action was refused; the text says why.
    error = Signal(str)
    #: Ask the UI to show the Events tab for a widget (double-click).
    events_requested = Signal(str)

    def __init__(self, project: ProjectSession, form_id: str, form: Form) -> None:
        super().__init__(project)
        self.project = project
        self.form_id = form_id
        self.form = form
        self.stack = UndoStack()
        self.bridge = UndoBridge(self.stack, self)
        self.selection: list[str] = []
        self.active_pages: dict[str, str] = {}
        self._unsubscribe = self.stack.subscribe(lambda _s: self._on_stack())

    @property
    def registry(self) -> WidgetRegistry:
        return self.project.registry

    def desc(self, node: WidgetNode | str) -> WidgetDescriptor:
        if isinstance(node, str):
            node = self.form.find(node)
        return self.registry.get(node.type)

    def _on_stack(self) -> None:
        alive = [u for u in self.selection if self.form.contains(u)]
        if alive != self.selection:
            self.selection = alive
            self.selection_changed.emit()
        self.changed.emit()
        self.project.dirty_changed.emit(self.project.is_dirty())

    # ---------------------------------------------------------- selection

    @property
    def primary(self) -> str | None:
        return self.selection[-1] if self.selection else None

    def primary_node(self) -> WidgetNode | None:
        uid = self.primary
        return self.form.find(uid) if uid and self.form.contains(uid) else None

    def select(self, uids: list[str] | str | None) -> None:
        if uids is None:
            uids = []
        elif isinstance(uids, str):
            uids = [uids]
        uids = [u for u in dict.fromkeys(uids) if self.form.contains(u)]
        for uid in uids:
            self._reveal(uid)
        if uids != self.selection:
            self.selection = uids
            self.selection_changed.emit()

    def toggle(self, uid: str) -> None:
        if uid in self.selection:
            self.select([u for u in self.selection if u != uid])
        else:
            self.select([*self.selection, uid])

    def _reveal(self, uid: str) -> None:
        """Make the notebook pages holding ``uid`` the active ones."""
        child = uid
        parent = self.form.parent_of(uid)
        changed = False
        while parent is not None:
            if self.registry.get(parent.type).mock == "notebook" and self.active_pages.get(parent.uid) != child:
                self.active_pages[parent.uid] = child
                changed = True
            child = parent.uid
            parent = self.form.parent_of(parent.uid)
        if changed:
            self.changed.emit()

    def set_active_page(self, notebook_uid: str, page_uid: str) -> None:
        if self.active_pages.get(notebook_uid) != page_uid:
            self.active_pages[notebook_uid] = page_uid
            self.changed.emit()

    # ---------------------------------------------------------- editing

    def run(self, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        """Call an editing operation; report a refusal through ``error`` instead of raising."""
        try:
            return fn(*args, **kwargs)
        except (CommandError, ModelError) as exc:
            self.error.emit(str(exc))
            return None

    def push(self, cmd: Any) -> bool:
        try:
            self.stack.push(cmd)
        except (CommandError, ModelError) as exc:
            self.error.emit(str(exc))
            return False
        return True

    def delete_selection(self) -> None:
        self.run(ops.delete_widgets, self.stack, self.form, list(self.selection))


class ProjectSession(QObject):
    dirty_changed = Signal(bool)
    saved = Signal()

    def __init__(self, folder: ProjectFolder, registry: WidgetRegistry | None = None, parent: QObject | None = None):
        super().__init__(parent)
        self.folder = folder
        self.registry = registry or builtin_registry()
        self.forms: dict[str, FormSession] = {fid: FormSession(self, fid, form) for fid, form in folder.forms.items()}
        self._settings_dirty = bool(folder.migrated)
        self.prune_on_save = True

    @classmethod
    def open(cls, path: Path, registry: WidgetRegistry | None = None) -> ProjectSession:
        return cls(ProjectFolder.open(path), registry)

    @classmethod
    def create(cls, root: Path, name: str, package: str | None = None, *, ttk_theme: str = "clam") -> ProjectSession:
        return cls(ProjectFolder.create(root, name, package, ttk_theme=ttk_theme))

    @property
    def name(self) -> str:
        return self.folder.project.name

    @property
    def entry(self) -> FormSession:
        return self.forms[self.folder.project.entry_form]

    def mark_settings_dirty(self) -> None:
        self._settings_dirty = True
        self.dirty_changed.emit(True)

    def is_dirty(self) -> bool:
        return self._settings_dirty or any(not fs.stack.is_clean() for fs in self.forms.values())

    def problems(self) -> list[Problem]:
        return self.folder.validate()

    def save(self) -> None:
        if self.prune_on_save:
            for fs in self.forms.values():
                fs.run(ops.prune_tracks, fs.stack, fs.form, self.registry)
        self.folder.save()
        for fs in self.forms.values():
            fs.stack.set_clean()
        self._settings_dirty = False
        self.dirty_changed.emit(False)
        self.saved.emit()
