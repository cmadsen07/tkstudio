"""Qt-side state for an open project: per-form undo stacks and selection.

The model stays the single source of truth. A :class:`FormSession` owns a
form's :class:`UndoStack` and emits ``changed`` after every command, undo or
redo; views re-read the model when they get it. Selection is by uid.
"""

from __future__ import annotations

import copy
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, Signal

from tkstudio_runtime.sheet.compiler import trigger_key

from ..codegen import (
    FileIO,
    GenerationReport,
    RenamePlan,
    analyze_project,
    ensure_handler,
    generate_project,
    plan_rename,
)
from ..codegen.events import form_scope, row_as_python
from ..codegen.naming import default_handler_name, event_def, handler_params, logic_path, ui_class, ui_module
from ..codegen.project import form_classes
from ..codegen.stubs import Stub, add_stubs, find_class_methods, logic_template
from ..design import ops
from ..model.commands import CommandError, RenameWidget, SetEventHandler, SetSheet, SetVarHandler, UndoStack
from ..model.errors import ModelError
from ..model.form import Form, WidgetNode
from ..model.io import ProjectFolder
from ..model.validation import Problem
from ..widgets.custom import folder_registry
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
    #: Ask the UI to open a handler: (handler name, target). The target is
    #: ``""`` for the project's default editor, ``"builtin"`` or ``"vscode"``.
    handler_requested = Signal(str, str)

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

    def rename_widget(self, uid: str, new_name: str) -> bool:
        """Rename a widget, offering to rename its handlers and ``self.<name>`` uses in the logic file.

        ``ProjectSession.confirm_rename`` decides (it shows the diff in the
        designer). The logic-file edit is not part of the undo history.
        """
        node = self.form.find(uid)
        if new_name == node.name:
            return True
        if new_name in self.form.names_in_use() or not new_name.isidentifier():
            return self.push(RenameWidget(self.form, uid, new_name))
        plan = plan_rename(self.project.folder, self.form_id, node, new_name, self.project.io)
        choice = "widget"
        if plan.handlers or plan.touches_code or plan.error:
            choice = self.project.confirm_rename(plan)
            if choice == "cancel":
                return False
        if choice == "all" and plan.handlers:
            self.stack.begin_macro(f"Rename {node.name} to {new_name}")
            ok = self.push(RenameWidget(self.form, uid, new_name))
            for event, _old, new in plan.handlers if ok else []:
                ok = self.push(SetEventHandler(self.form, uid, event, new))
                if not ok:
                    break
            if not ok:
                self.stack.abort_macro()
                return False
            self.stack.end_macro()
        elif not self.push(RenameWidget(self.form, uid, new_name)):
            return False
        if choice == "all" and plan.path is not None and plan.new_text is not None and plan.touches_code:
            self.project.io.write(plan.path, plan.new_text)
        return True


class ProjectSession(QObject):
    dirty_changed = Signal(bool)
    saved = Signal()

    def __init__(self, folder: ProjectFolder, registry: WidgetRegistry | None = None, parent: QObject | None = None):
        super().__init__(parent)
        self.folder = folder
        self.registry = registry or folder_registry(folder)
        self.forms: dict[str, FormSession] = {fid: FormSession(self, fid, form) for fid, form in folder.forms.items()}
        self._settings_dirty = bool(folder.migrated)
        self.prune_on_save = True
        #: How user-owned code files are read and written; the window routes
        #: them through open editor tabs.
        self.io = FileIO()
        #: Decides a rename that touches code: returns "all", "widget" or "cancel".
        self.confirm_rename: Callable[[RenamePlan], str] = lambda _plan: "all"
        self.last_report: GenerationReport | None = None

    @classmethod
    def open(cls, path: Path, registry: WidgetRegistry | None = None) -> ProjectSession:
        return cls(ProjectFolder.open(path), registry)

    @classmethod
    def create(cls, root: Path, name: str, package: str | None = None, *, ttk_theme: str = "clam") -> ProjectSession:
        return cls(ProjectFolder.create(root, name, package, ttk_theme=ttk_theme))

    @property
    def name(self) -> str:
        return self.folder.project.name

    def add_form(self, form_id: str, class_name: str, kind: str = "dialog", title: str = "") -> FormSession:
        """Add a new empty form (``toplevel`` or ``dialog``); saved with the project."""
        if kind not in ("toplevel", "dialog"):
            raise ValueError("a new form is a toplevel window or a dialog")
        if any(fs.form.meta.class_name == class_name for fs in self.forms.values()):
            raise ValueError(f"class {class_name!r} is already used by another form")
        form = Form.new(form_id, class_name, kind=kind, title=title or form_id)
        if kind == "dialog":
            form.meta.size = (360, 200)
            form.meta.resizable = (False, False)
        self.folder.add_form(form)
        fs = FormSession(self, form_id, form)
        self.forms[form_id] = fs
        self.mark_settings_dirty()
        return fs

    def remove_form(self, form_id: str) -> None:
        """Take a form out of the project; its files stay on disk."""
        self.folder.remove_form(form_id)
        del self.forms[form_id]
        self.mark_settings_dirty()

    @property
    def entry(self) -> FormSession:
        return self.forms[self.folder.project.entry_form]

    def mark_settings_dirty(self) -> None:
        self._settings_dirty = True
        self.dirty_changed.emit(True)

    def is_dirty(self) -> bool:
        return self._settings_dirty or any(not fs.stack.is_clean() for fs in self.forms.values())

    def problems(self) -> list[Problem]:
        out = self.folder.validate()
        try:
            out += analyze_project(self.folder, self.registry, self.io)
        except OSError as exc:
            out.append(Problem("warning", "code-read", f"cannot read code files: {exc}"))
        return out

    def save(self) -> GenerationReport:
        """Save the project and regenerate its code (UI modules, missing stubs)."""
        if self.prune_on_save:
            for fs in self.forms.values():
                fs.run(ops.prune_tracks, fs.stack, fs.form, self.registry)
        self.folder.save()
        for fs in self.forms.values():
            fs.stack.set_clean()
        self._settings_dirty = False
        self.last_report = generate_project(self.folder, self.registry, self.io)
        self.dirty_changed.emit(False)
        self.saved.emit()
        return self.last_report

    def convert_row(self, form_id: str, row_id: str) -> tuple[str, Path, int]:
        """Turn an event-sheet row into a Python handler with the same code, and disable the row.

        Only for events that have no Python handler yet. Returns (handler, logic file, line);
        raises ``ValueError`` with the reason when it cannot convert.
        """
        fs = self.forms[form_id]
        form = fs.form
        rows = copy.deepcopy(form.sheet)
        row = next((r for r in rows if r.get("id") == row_id), None)
        if row is None or row.get("kind") == "group":
            raise ValueError("choose an event-sheet row first")
        classes = form_classes(self.folder)
        name, event = trigger_key(row.get("trigger"), form_scope(self.folder.project, form, classes))
        body = tuple(row_as_python(self.folder.project, form, row, classes))
        if name.startswith("$"):
            var = name[1:]
            existing = form.var_events.get(var)
            handler = default_handler_name(var, "changed")
            params: tuple[str, ...] = ()
            bind: Any = SetVarHandler(form, var, handler)
        else:
            node = form.find_by_name(name)
            existing = node.events.get(event)
            handler = default_handler_name(name, event)
            params = handler_params(event_def(form, self.registry, node, event))
            bind = SetEventHandler(form, node.uid, event, handler)
        if existing is not None and existing.handler:
            raise ValueError(
                f"{event} on {name} already has the Python handler {existing.handler}; copy the row into it by hand"
            )
        path = self.folder.root / logic_path(self.folder.project.package, form_id)
        source = self.io.read(path)
        if source is None:
            source = logic_template(
                self.folder.project.package, ui_module(form_id), ui_class(form), form.meta.class_name, form.meta.title
            )
        doc = f"Converted from event-sheet row {row_id}" + (f": {row['comment']}" if row.get("comment") else ".")
        result = add_stubs(source, form.meta.class_name, [Stub(handler, params, doc, body)])
        if result.error:
            raise ValueError(f"the logic file cannot take the handler: {result.error}")
        row["enabled"] = False
        row["comment"] = (str(row.get("comment") or "") + f" (converted to {handler})").strip()
        fs.stack.begin_macro(f"Convert row {row_id} to Python")
        if not (fs.push(bind) and fs.push(SetSheet(form, rows, f"Convert row {row_id} to Python"))):
            fs.stack.abort_macro()
            raise ValueError("the binding could not be changed")
        fs.stack.end_macro()
        if result.changed:
            self.io.write(path, result.source)
        info = find_class_methods(result.source, form.meta.class_name)
        return handler, path, info.methods.get(handler, 1)

    def open_handler(self, form_id: str, handler: str) -> tuple[Path, int, str | None]:
        """Add ``handler``'s stub now if it is missing; returns (logic file, line, error)."""
        return ensure_handler(self.folder, self.registry, form_id, handler, self.io)
