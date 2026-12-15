"""The designer's main window: palette left, form tabs centre, object tree and properties right."""

from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import QByteArray, QMimeData, QPointF, QSettings, Qt, QTimer
from PySide6.QtGui import QAction, QCloseEvent, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDockWidget,
    QFileDialog,
    QLabel,
    QMainWindow,
    QMessageBox,
    QTabWidget,
    QWidget,
)

from .. import __version__
from ..design import ops
from ..design.layout import DropTarget
from ..model.commands import SetFormMeta, SetMenubar
from ..model.errors import ModelError
from ..model.form import WidgetNode
from .canvas import FormView
from .menubar_editor import MenubarEditor
from .new_project import NewProjectDialog
from .object_tree import ObjectTree
from .palette import MENUBAR_TYPE, Palette
from .problems import ProblemsPanel
from .property_panel import PropertyPanel
from .session import FormSession, ProjectSession

__all__ = ["CLIPBOARD_MIME", "MainWindow"]

CLIPBOARD_MIME = "application/x-tkstudio-widgets"
MAX_RECENT = 8


class MainWindow(QMainWindow):
    def __init__(self, settings: QSettings | None = None) -> None:
        super().__init__()
        self.settings = settings or QSettings("TkStudio", "TkStudio")
        self.project: ProjectSession | None = None
        self.views: dict[str, FormView] = {}
        self.resize(1400, 860)

        self.tabs = QTabWidget(self)
        self.tabs.setDocumentMode(True)
        self.setCentralWidget(self.tabs)
        self._placeholder = QLabel("Open or create a project (File menu) to start designing.")
        self._placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.tabs.addTab(self._placeholder, "Start")

        self.palette = Palette(self._registry())
        self.tree = ObjectTree()
        self.props = PropertyPanel()
        self.problems = ProblemsPanel()
        palette_dock = self._dock(self.palette, "Palette", Qt.DockWidgetArea.LeftDockWidgetArea)
        tree_dock = self._dock(self.tree, "Object tree", Qt.DockWidgetArea.RightDockWidgetArea)
        props_dock = self._dock(self.props, "Properties", Qt.DockWidgetArea.RightDockWidgetArea)
        problems_dock = self._dock(self.problems, "Problems", Qt.DockWidgetArea.BottomDockWidgetArea)
        self.resizeDocks([palette_dock, props_dock], [200, 380], Qt.Orientation.Horizontal)
        self.resizeDocks([tree_dock, props_dock], [220, 560], Qt.Orientation.Vertical)
        self.resizeDocks([problems_dock], [130], Qt.Orientation.Vertical)
        self.palette.activated.connect(self.add_from_palette)
        self.props.menubar_requested.connect(self.edit_menubar)
        self.props.theme_changed.connect(self.set_theme)
        self.problems.activated_problem.connect(self._goto_problem)
        self.tabs.currentChanged.connect(self._on_tab_changed)

        self._problems_timer = QTimer(self)
        self._problems_timer.setSingleShot(True)
        self._problems_timer.setInterval(250)
        self._problems_timer.timeout.connect(self.update_problems)

        self._build_actions()
        self._build_menus()
        self._build_toolbar()
        self.status_label = QLabel()
        self.statusBar().addPermanentWidget(self.status_label)
        self._sync_actions()
        self._update_title()

    # ------------------------------------------------------------ setup

    def _registry(self):
        from ..widgets.builtin import builtin_registry

        return self.project.registry if self.project else builtin_registry()

    def _dock(self, widget: QWidget, title: str, area: Qt.DockWidgetArea) -> QDockWidget:
        dock = QDockWidget(title, self)
        dock.setObjectName(title.replace(" ", "_"))
        dock.setWidget(widget)
        self.addDockWidget(area, dock)
        return dock

    def _act(
        self, text: str, slot, shortcut: QKeySequence | str | QKeySequence.StandardKey | None = None, tip: str = ""
    ) -> QAction:
        act = QAction(text, self)
        if shortcut is not None:
            act.setShortcut(QKeySequence(shortcut) if not isinstance(shortcut, QKeySequence) else shortcut)
        if tip:
            act.setStatusTip(tip)
            act.setToolTip(tip)
        act.triggered.connect(lambda _checked=False: slot())
        return act

    def _build_actions(self) -> None:
        K = QKeySequence.StandardKey
        self.a_new = self._act("&New project…", self.new_project, K.New)
        self.a_open = self._act("&Open project…", self.open_project_dialog, K.Open)
        self.a_save = self._act("&Save", self.save, K.Save)
        self.a_close = self._act("&Close project", self.close_project)
        self.a_quit = self._act("&Quit", self.close, K.Quit)
        self.a_undo = self._act("&Undo", lambda: self.current and self.current.stack.undo(), K.Undo)
        self.a_redo = self._act("&Redo", lambda: self.current and self.current.stack.redo(), K.Redo)
        self.a_cut = self._act("Cu&t", self.cut, K.Cut)
        self.a_copy = self._act("&Copy", self.copy, K.Copy)
        self.a_paste = self._act("&Paste", self.paste, K.Paste)
        self.a_duplicate = self._act("D&uplicate", self.duplicate, "Ctrl+D")
        self.a_delete = self._act("&Delete", lambda: self.current and self.current.delete_selection(), K.Delete)
        self.a_select_parent = self._act("Select &parent", self.select_parent, "Ctrl+Up")
        self.a_rename = self._act("&Rename", self.rename_selected, "F2")
        self.a_menubar = self._act("Edit &menubar…", self.edit_menubar)
        self.a_prune = self._act("Prune empty rows and columns", self.prune)
        self.a_prune_on_save = QAction("Prune empty trailing rows/columns on save", self)
        self.a_prune_on_save.setCheckable(True)
        self.a_prune_on_save.setChecked(self.settings.value("prune_on_save", True, type=bool))
        self.a_prune_on_save.toggled.connect(self._set_prune_on_save)
        self.a_zoom_reset = self._act(
            "Reset zoom", lambda: self.current_view and self.current_view.reset_zoom(), "Ctrl+0"
        )
        later = {
            "run": ("Run", "F5", "M3"),
            "wire": ("Wire mode", "F6", "M4"),
            "preview": ("Live preview", "F7", "M3"),
            "export": ("Export…", "Ctrl+E", "M5"),
        }
        self.later_actions: dict[str, QAction] = {}
        for key, (text, shortcut, milestone) in later.items():
            act = self._act(text, lambda: None, shortcut, f"{text} arrives in milestone {milestone}")
            act.setEnabled(False)
            self.later_actions[key] = act
        for act in (
            self.a_cut,
            self.a_copy,
            self.a_paste,
            self.a_duplicate,
            self.a_delete,
            self.a_select_parent,
            self.a_rename,
        ):
            act.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)

    def _build_menus(self) -> None:
        mb = self.menuBar()
        m = mb.addMenu("&File")
        m.addActions([self.a_new, self.a_open])
        self.recent_menu = m.addMenu("Open &recent")
        self.recent_menu.aboutToShow.connect(self._fill_recent)
        m.addSeparator()
        m.addActions([self.a_save, self.a_close])
        m.addSeparator()
        m.addAction(self.a_quit)
        e = mb.addMenu("&Edit")
        e.addActions([self.a_undo, self.a_redo])
        e.addSeparator()
        e.addActions([self.a_cut, self.a_copy, self.a_paste, self.a_duplicate, self.a_delete])
        e.addSeparator()
        e.addActions([self.a_select_parent, self.a_rename])
        f = mb.addMenu("F&orm")
        f.addAction(self.a_menubar)
        f.addSeparator()
        f.addActions([self.a_prune, self.a_prune_on_save])
        v = mb.addMenu("&View")
        v.addAction(self.a_zoom_reset)
        v.addSeparator()
        for dock in self.findChildren(QDockWidget):
            v.addAction(dock.toggleViewAction())
        r = mb.addMenu("&Run")
        r.addActions(list(self.later_actions.values()))
        h = mb.addMenu("&Help")
        h.addAction(self._act("About TkStudio", self._about))

    def _build_toolbar(self) -> None:
        tb = self.addToolBar("Main")
        tb.setObjectName("main_toolbar")
        tb.addActions([self.a_new, self.a_open, self.a_save])
        tb.addSeparator()
        tb.addActions([self.a_undo, self.a_redo])
        tb.addSeparator()
        tb.addActions(list(self.later_actions.values()))
        self.target = QComboBox()
        self.target.addItems(["Windows", "Linux"])
        self.target.setToolTip("Export target (export arrives in M5)")
        tb.addWidget(self.target)

    # ------------------------------------------------------------ project lifecycle

    @property
    def current(self) -> FormSession | None:
        view = self.current_view
        return view.session if view else None

    @property
    def current_view(self) -> FormView | None:
        widget = self.tabs.currentWidget()
        return widget if isinstance(widget, FormView) else None

    def load_project(self, session: ProjectSession) -> None:
        if self.project is not None:
            self._teardown()
        self.project = session
        session.prune_on_save = self.a_prune_on_save.isChecked()
        self.palette.registry = session.registry
        self.palette.populate(self.palette.search.text())
        self.tabs.blockSignals(True)
        self.tabs.clear()
        for fid, fs in session.forms.items():
            view = FormView(fs)
            view.status.connect(self.show_status)
            fs.error.connect(self.show_status)
            fs.changed.connect(self._schedule_problems)
            fs.changed.connect(self._sync_actions)
            fs.selection_changed.connect(self._sync_actions)
            fs.bridge.changed.connect(self._sync_actions)
            self.views[fid] = view
            self.tabs.addTab(view, f"{fs.form.meta.class_name} ({fid})")
        self.tabs.blockSignals(False)
        session.dirty_changed.connect(lambda _d: self._update_title())
        index = (
            list(session.forms).index(session.folder.project.entry_form)
            if session.folder.project.entry_form in session.forms
            else 0
        )
        self.tabs.setCurrentIndex(index)
        self._on_tab_changed(index)
        self._add_recent(session.folder.project_file)
        self.update_problems()
        self._update_title()

    def _teardown(self) -> None:
        self.tree.set_session(None)
        self.props.set_session(None)
        self.views.clear()
        self.tabs.clear()
        self.project = None

    def open_project(self, path: Path) -> bool:
        try:
            session = ProjectSession.open(Path(path))
        except (ModelError, OSError, ValueError) as exc:
            QMessageBox.critical(self, "Cannot open project", str(exc))
            return False
        if not self.maybe_save():
            return False
        self.load_project(session)
        return True

    def open_project_dialog(self) -> None:
        start = self.settings.value("last_dir", str(Path.home()))
        path, _ = QFileDialog.getOpenFileName(self, "Open TkStudio project", start, "TkStudio project (*.tkproj)")
        if path:
            self.settings.setValue("last_dir", str(Path(path).parent.parent))
            self.open_project(Path(path))

    def new_project(self) -> None:
        if not self.maybe_save():
            return
        dialog = NewProjectDialog(Path(self.settings.value("last_dir", str(Path.home()))), self)
        if not dialog.exec():
            return
        try:
            session = ProjectSession.create(
                dialog.folder(),
                dialog.name.text().strip(),
                dialog.package.text().strip(),
                ttk_theme=dialog.theme.currentText(),
            )
            form_class = dialog.form_class.text().strip()
            if form_class != session.entry.form.meta.class_name:
                session.entry.form.meta.class_name = form_class
                session.folder.save()
        except (ModelError, OSError, ValueError) as exc:
            QMessageBox.critical(self, "Cannot create project", str(exc))
            return
        self.settings.setValue("last_dir", str(dialog.folder().parent))
        self.load_project(session)

    def save(self) -> bool:
        if self.project is None:
            return True
        try:
            self.project.save()
        except OSError as exc:
            QMessageBox.critical(self, "Save failed", str(exc))
            return False
        self.show_status(f"Saved {self.project.folder.project_file.name}")
        self._update_title()
        return True

    def maybe_save(self) -> bool:
        """Ask to save unsaved changes. Returns False if the user cancelled."""
        if self.project is None or not self.project.is_dirty():
            return True
        answer = QMessageBox.question(
            self,
            "Unsaved changes",
            f"Save changes to {self.project.name}?",
            QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
        )
        if answer == QMessageBox.StandardButton.Cancel:
            return False
        if answer == QMessageBox.StandardButton.Save:
            return self.save()
        return True

    def close_project(self) -> None:
        if not self.maybe_save():
            return
        self._teardown()
        self.tabs.addTab(self._placeholder, "Start")
        self.problems.set_problems([])
        self._sync_actions()
        self._update_title()

    def closeEvent(self, event: QCloseEvent) -> None:
        if self.maybe_save():
            event.accept()
        else:
            event.ignore()

    # ------------------------------------------------------------ recent projects

    def recent(self) -> list[str]:
        value = self.settings.value("recent", [])
        if isinstance(value, str):
            value = [value]
        return [v for v in (value or []) if isinstance(v, str)]

    def _add_recent(self, path: Path) -> None:
        items = [str(path)] + [p for p in self.recent() if p != str(path)]
        self.settings.setValue("recent", items[:MAX_RECENT])

    def _fill_recent(self) -> None:
        self.recent_menu.clear()
        items = self.recent()
        if not items:
            self.recent_menu.addAction("(none)").setEnabled(False)
        for path in items:
            act = self.recent_menu.addAction(path)
            act.triggered.connect(lambda _c=False, path=path: self.open_project(Path(path)))

    # ------------------------------------------------------------ view sync

    def _on_tab_changed(self, _index: int) -> None:
        fs = self.current
        self.tree.set_session(fs)
        self.props.set_session(fs)
        self._sync_actions()

    def _sync_actions(self) -> None:
        fs = self.current
        has = fs is not None
        sel = bool(fs and [u for u in fs.selection if u != fs.form.root.uid])
        self.a_save.setEnabled(self.project is not None)
        self.a_close.setEnabled(self.project is not None)
        self.a_undo.setEnabled(bool(fs and fs.stack.can_undo()))
        self.a_redo.setEnabled(bool(fs and fs.stack.can_redo()))
        self.a_undo.setText(f"&Undo {fs.stack.undo_text()}".strip() if fs else "&Undo")
        self.a_redo.setText(f"&Redo {fs.stack.redo_text()}".strip() if fs else "&Redo")
        for act in (self.a_cut, self.a_copy, self.a_duplicate, self.a_delete, self.a_rename):
            act.setEnabled(sel)
        for act in (self.a_paste, self.a_menubar, self.a_prune, self.a_select_parent):
            act.setEnabled(has)
        self._update_status()

    def _update_title(self) -> None:
        if self.project is None:
            self.setWindowTitle(f"TkStudio {__version__}")
            return
        self.setWindowTitle(f"{self.project.name}[*] — TkStudio")
        self.setWindowModified(self.project.is_dirty())

    def _update_status(self) -> None:
        fs = self.current
        if fs is None:
            self.status_label.setText("")
            return
        node = fs.primary_node()
        if node is None or node.grid is None:
            self.status_label.setText(f"{fs.form.meta.class_name}  {fs.form.meta.size[0]}x{fs.form.meta.size[1]}")
        else:
            g = node.grid
            self.status_label.setText(
                f"{node.name}  row {g.row}, col {g.column}  span {g.rowspan}x{g.columnspan}  sticky {g.sticky or '-'}"
            )

    def show_status(self, text: str) -> None:
        self.statusBar().showMessage(text, 6000)

    def _schedule_problems(self) -> None:
        self._problems_timer.start()

    def update_problems(self) -> None:
        if self.project is not None:
            self.problems.set_problems(self.project.problems())

    def _goto_problem(self, form_id: str, uid: str) -> None:
        if self.project is None or form_id not in self.project.forms:
            return
        self.tabs.setCurrentWidget(self.views[form_id])
        self.project.forms[form_id].select(uid)

    # ------------------------------------------------------------ editing actions

    def add_from_palette(self, type_id: str) -> WidgetNode | None:
        """Palette double-click: add the widget to the selected container's first free cell."""
        fs = self.current
        if fs is None:
            return None
        if type_id == MENUBAR_TYPE:
            self.edit_menubar()
            return None
        container = ops.container_for_paste(fs.form, fs.primary, fs.registry)
        row, col = ops.first_free_cell(container)
        node = fs.run(
            ops.drop_new, fs.stack, fs.form, fs.registry, type_id, container.uid, DropTarget("cell", row, col)
        )
        if node is not None:
            fs.select(node.uid)
        return node

    def selected_nodes(self) -> list[WidgetNode]:
        fs = self.current
        if fs is None:
            return []
        return [fs.form.find(u) for u in fs.selection if u != fs.form.root.uid]

    def copy(self) -> None:
        nodes = self.selected_nodes()
        if not nodes:
            return
        data = json.dumps([n.to_dict() for n in nodes]).encode()
        mime = QMimeData()
        mime.setData(CLIPBOARD_MIME, QByteArray(data))
        mime.setText(data.decode())
        QApplication.clipboard().setMimeData(mime)

    def cut(self) -> None:
        self.copy()
        if self.current:
            self.current.delete_selection()

    def paste(self) -> list[WidgetNode]:
        fs = self.current
        mime = QApplication.clipboard().mimeData()
        if fs is None or mime is None or not mime.hasFormat(CLIPBOARD_MIME):
            return []
        try:
            nodes = [WidgetNode.from_dict(d, "clipboard") for d in json.loads(bytes(mime.data(CLIPBOARD_MIME).data()))]
        except (ModelError, ValueError) as exc:
            self.show_status(f"Cannot paste: {exc}")
            return []
        container = ops.container_for_paste(fs.form, fs.primary, fs.registry)
        pasted = fs.run(ops.paste_nodes, fs.stack, fs.form, fs.registry, nodes, container.uid) or []
        if pasted:
            fs.select([n.uid for n in pasted])
        return pasted

    def duplicate(self) -> list[WidgetNode]:
        fs = self.current
        nodes = self.selected_nodes()
        if fs is None or not nodes:
            return []
        parent = fs.form.parent_of(nodes[0].uid)
        assert parent is not None
        if fs.registry.get(parent.type).has_pages:
            parent = fs.form.parent_of(parent.uid) or fs.form.root
            nodes = [fs.form.parent_of(nodes[0].uid)]
        nodes = [n for n in nodes if fs.form.parent_of(n.uid) is fs.form.parent_of(nodes[0].uid)]
        copies = [n.clone() for n in nodes]
        for c in copies:
            c.grid = None  # duplicates go to free cells next to the originals
        pasted = fs.run(ops.paste_nodes, fs.stack, fs.form, fs.registry, copies, parent.uid) or []
        if pasted:
            fs.select([n.uid for n in pasted])
        return pasted

    def select_parent(self) -> None:
        fs = self.current
        if fs and fs.primary:
            parent = fs.form.parent_of(fs.primary)
            if parent is not None:
                fs.select(parent.uid)

    def rename_selected(self) -> None:
        fs = self.current
        if fs and fs.primary and fs.primary != fs.form.root.uid:
            self.tree.edit_name(fs.primary)

    def edit_menubar(self) -> None:
        fs = self.current
        if fs is None:
            return
        dialog = MenubarEditor(fs.form, self)
        if dialog.exec():
            new = dialog.result_menubar()
            if [m.to_dict() for m in new] != [m.to_dict() for m in fs.form.menubar]:
                fs.push(SetMenubar(fs.form, new))

    def prune(self) -> None:
        fs = self.current
        if fs:
            count = fs.run(ops.prune_tracks, fs.stack, fs.form, fs.registry) or 0
            self.show_status(f"Removed {count} empty row(s)/column(s)")

    def set_theme(self, theme: str) -> None:
        if self.project is None or self.project.folder.project.ttk_theme == theme:
            return
        self.project.folder.project.ttk_theme = theme
        self.project.mark_settings_dirty()
        for view in self.views.values():
            view.relayout()

    def _set_prune_on_save(self, on: bool) -> None:
        self.settings.setValue("prune_on_save", on)
        if self.project:
            self.project.prune_on_save = on

    def resize_form(self, width: int, height: int) -> None:
        fs = self.current
        if fs:
            fs.push(SetFormMeta(fs.form, "size", (width, height)))

    def _about(self) -> None:
        QMessageBox.about(
            self,
            "About TkStudio",
            f"TkStudio {__version__}\nA visual GUI builder for tkinter.\n\nMilestone M1: designer window.",
        )

    # ------------------------------------------------------------ test helpers

    def drop_at(self, type_id: str, x: float, y: float) -> bool:
        """Drop a palette widget at client coordinates of the current form (tests, scripting)."""
        view = self.current_view
        return bool(view and view.drop_new(type_id, QPointF(x, y)))
