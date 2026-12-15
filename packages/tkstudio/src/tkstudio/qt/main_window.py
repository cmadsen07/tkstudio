"""The designer's main window: palette left, form tabs centre, object tree and properties right."""

from __future__ import annotations

import dataclasses
import json
import time
from pathlib import Path

from PySide6.QtCore import QByteArray, QFileSystemWatcher, QMimeData, QPointF, QSettings, Qt, QTimer
from PySide6.QtGui import QAction, QCloseEvent, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDockWidget,
    QFileDialog,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTabBar,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from .. import __version__
from ..codegen import RenamePlan, ensure_support, generate_ui
from ..codegen.naming import logic_path
from ..codegen.project import FileIO
from ..design import ops
from ..design.layout import DropTarget
from ..model.commands import SetFormMeta, SetMenubar
from ..model.errors import ModelError
from ..model.form import WidgetNode
from ..model.io import atomic_write_text
from ..model.validation import Problem, has_errors, validate_form
from ..runner import RunConfig, runtime_problem
from .canvas import FormView
from .code_editor import CodePane
from .menubar_editor import MenubarEditor
from .new_project import NewProjectDialog
from .object_tree import ObjectTree
from .output import OutputPanel
from .palette import MENUBAR_TYPE, Palette
from .problems import ProblemsPanel
from .property_panel import PropertyPanel
from .runner import RunnerController
from .session import FormSession, ProjectSession

__all__ = ["CLIPBOARD_MIME", "MainWindow"]

CLIPBOARD_MIME = "application/x-tkstudio-widgets"
MAX_RECENT = 8
PREVIEW_DELAY_MS = 500
RESTART_DELAY_MS = 300
OWN_WRITE_GRACE_S = 1.5


class MainWindow(QMainWindow):
    def __init__(self, settings: QSettings | None = None) -> None:
        super().__init__()
        self.settings = settings or QSettings("TkStudio", "TkStudio")
        self.project: ProjectSession | None = None
        self._suppress_restart = False
        self._own_write_at = 0.0
        self.views: dict[str, FormView] = {}
        self.code_panes: dict[Path, CodePane] = {}
        self.resize(1400, 860)

        self.tabs = QTabWidget(self)
        self.tabs.setDocumentMode(True)
        self.tabs.setTabsClosable(True)
        self.tabs.tabCloseRequested.connect(self._close_tab)
        self.setCentralWidget(self.tabs)
        self._placeholder = QLabel("Open or create a project (File menu) to start designing.")
        self._placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._unclosable(self.tabs.addTab(self._placeholder, "Start"))

        self.palette = Palette(self._registry())
        self.tree = ObjectTree()
        self.props = PropertyPanel()
        self.problems = ProblemsPanel()
        self.output = OutputPanel()
        palette_dock = self._dock(self.palette, "Palette", Qt.DockWidgetArea.LeftDockWidgetArea)
        tree_dock = self._dock(self.tree, "Object tree", Qt.DockWidgetArea.RightDockWidgetArea)
        props_dock = self._dock(self.props, "Properties", Qt.DockWidgetArea.RightDockWidgetArea)
        problems_dock = self._dock(self.problems, "Problems", Qt.DockWidgetArea.BottomDockWidgetArea)
        output_dock = self._dock(self.output, "Output", Qt.DockWidgetArea.BottomDockWidgetArea)
        self.tabifyDockWidget(problems_dock, output_dock)
        problems_dock.raise_()
        self.output_dock = output_dock
        self.resizeDocks([palette_dock, props_dock], [200, 380], Qt.Orientation.Horizontal)
        self.resizeDocks([tree_dock, props_dock], [220, 560], Qt.Orientation.Vertical)
        self.resizeDocks([problems_dock], [160], Qt.Orientation.Vertical)
        self.palette.activated.connect(self.add_from_palette)
        self.props.menubar_requested.connect(self.edit_menubar)
        self.props.theme_changed.connect(self.set_theme)
        self.problems.activated_problem.connect(self._goto_problem)
        self.problems.activated_code.connect(lambda rel, line: self.open_project_file(rel, line))
        self.output.location_activated.connect(lambda path, line: self.jump_to(Path(path), line))
        self.props.editor_mode_changed.connect(self.set_editor_mode)
        self.tabs.currentChanged.connect(self._on_tab_changed)

        self._problems_timer = QTimer(self)
        self._problems_timer.setSingleShot(True)
        self._problems_timer.setInterval(250)
        self._problems_timer.timeout.connect(self.update_problems)

        # Dev runs: the app (F5) and the live preview (F7) are separate processes.
        #: Errors reported by the running app and by the preview, shown in Problems.
        self.runtime_problems: list[Problem] = []
        self.preview_problems: list[Problem] = []
        self.app_runner = RunnerController("app", self)
        self.preview_runner = RunnerController("preview", self)
        for runner in (self.app_runner, self.preview_runner):
            runner.output.connect(self.output.append_text)
            runner.error_reported.connect(lambda msg, runner=runner: self._on_runtime_error(runner, msg))
            runner.state_changed.connect(lambda _s: self._sync_actions())
            runner.message.connect(self._on_runtime_message)
        self.preview_runner.connected.connect(self.reload_preview)
        self.preview_runner.finished.connect(self._on_preview_finished)
        self.preview_form: str | None = None
        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(PREVIEW_DELAY_MS)
        self._preview_timer.timeout.connect(self.reload_preview)
        self._restart_timer = QTimer(self)
        self._restart_timer.setSingleShot(True)
        self._restart_timer.setInterval(RESTART_DELAY_MS)
        self._restart_timer.timeout.connect(self._restart_app)
        self.code_watcher = QFileSystemWatcher(self)
        self.code_watcher.fileChanged.connect(self._on_code_file_changed)
        self.code_watcher.directoryChanged.connect(self._on_code_file_changed)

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
        self.a_open_logic = self._act(
            "Open &logic file", self.open_logic, "F12", "Open the current form's logic file in the code editor"
        )
        self.a_open_logic_vscode = self._act(
            "Open logic file in &VS Code", lambda: self.open_logic("vscode"), "Shift+F12"
        )
        self.a_generate = self._act(
            "&Generate code", self.generate_code, "Ctrl+Shift+G", "Save and regenerate the UI code and stubs"
        )
        self.a_vscode_path = self._act("Set VS Code &path…", self.choose_vscode_path)
        self.a_zoom_reset = self._act(
            "Reset zoom", lambda: self.current_view and self.current_view.reset_zoom(), "Ctrl+0"
        )
        self.a_run = self._act("&Run", self.run_app, "F5", "Save, then run the app (restarts it if it is running)")
        self.a_stop = self._act("&Stop", self.stop_app, "Shift+F5", "Stop the running app")
        self.a_preview = QAction("Live &preview", self)
        self.a_preview.setCheckable(True)
        self.a_preview.setShortcut(QKeySequence("F7"))
        self.a_preview.setToolTip("Show the current form in a real tkinter window (no user logic runs)")
        self.a_preview.setStatusTip(self.a_preview.toolTip())
        self.a_preview.toggled.connect(self.set_preview)
        self.a_auto_refresh = QAction("Refresh preview while editing", self)
        self.a_auto_refresh.setCheckable(True)
        self.a_auto_refresh.setChecked(self.settings.value("preview_auto_refresh", True, type=bool))
        self.a_auto_refresh.setStatusTip("Rebuild the preview 0.5 s after each change, without saving")
        self.a_auto_refresh.toggled.connect(lambda on: self.settings.setValue("preview_auto_refresh", on))
        self.a_clear_output = self._act("Clear output", self.output.clear)
        later = {
            "wire": ("Wire mode", "F6", "M4"),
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
        c = mb.addMenu("&Code")
        c.addActions([self.a_open_logic, self.a_open_logic_vscode])
        c.addSeparator()
        c.addAction(self.a_generate)
        c.addSeparator()
        c.addAction(self.a_vscode_path)
        v = mb.addMenu("&View")
        v.addAction(self.a_zoom_reset)
        v.addSeparator()
        for dock in self.findChildren(QDockWidget):
            v.addAction(dock.toggleViewAction())
        r = mb.addMenu("&Run")
        r.addActions([self.a_run, self.a_stop])
        r.addSeparator()
        r.addActions([self.a_preview, self.a_auto_refresh])
        r.addSeparator()
        r.addAction(self.a_clear_output)
        r.addSeparator()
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
        tb.addActions([self.a_run, self.a_stop, self.a_preview])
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
        session.io = FileIO(read=self._read_code, write=self._write_code)
        session.confirm_rename = self.confirm_rename
        self.palette.registry = session.registry
        self.palette.populate(self.palette.search.text())
        self.tabs.blockSignals(True)
        self.tabs.clear()
        for fid, fs in session.forms.items():
            view = FormView(fs)
            view.status.connect(self.show_status)
            fs.error.connect(self.show_status)
            fs.changed.connect(self._schedule_problems)
            fs.changed.connect(lambda fid=fid: self._form_changed(fid))
            fs.changed.connect(self._sync_actions)
            fs.selection_changed.connect(self._sync_actions)
            fs.bridge.changed.connect(self._sync_actions)
            fs.handler_requested.connect(lambda handler, target, fid=fid: self.open_handler(fid, handler, target))
            self.views[fid] = view
            index = self.tabs.addTab(view, f"{fs.form.meta.class_name} ({fid})")
            self._unclosable(index)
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
        self.stop_runners(wait=True)
        self.runtime_problems = []
        self.preview_problems = []
        self.tree.set_session(None)
        self.props.set_session(None)
        self.views.clear()
        for pane in self.code_panes.values():
            pane.deleteLater()
        self.code_panes.clear()
        self.tabs.clear()
        self.project = None

    def _unclosable(self, index: int) -> None:
        bar = self.tabs.tabBar()
        for side in (QTabBar.ButtonPosition.RightSide, QTabBar.ButtonPosition.LeftSide):
            button = bar.tabButton(index, side)
            if button is not None:
                button.hide()
                bar.setTabButton(index, side, None)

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

    def save(self, restart: bool = True) -> bool:
        """Save open code files, then the project, then regenerate the code.

        A running app restarts and the live preview rebuilds, unless ``restart`` is False.
        """
        if self.project is None:
            return True
        self._suppress_restart = True  # one restart for the whole save, not one per file
        self._own_write_at = time.monotonic()
        try:
            for pane in self.code_panes.values():
                if pane.modified and not pane.save():
                    return False
            try:
                report = self.project.save()
            except OSError as exc:
                QMessageBox.critical(self, "Save failed", str(exc))
                return False
        finally:
            self._suppress_restart = False
            self._own_write_at = time.monotonic()
        self.show_status(f"Saved {self.project.folder.project_file.name}: {report.summary()}")
        self._update_title()
        self.update_problems()
        if restart:
            self._after_save()
        return True

    def is_dirty(self) -> bool:
        return self.project is not None and (
            self.project.is_dirty() or any(p.modified for p in self.code_panes.values())
        )

    def maybe_save(self) -> bool:
        """Ask to save unsaved changes. Returns False if the user cancelled."""
        if self.project is None or not self.is_dirty():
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
        self._unclosable(self.tabs.addTab(self._placeholder, "Start"))
        self.problems.set_problems([])
        self._sync_actions()
        self._update_title()

    def closeEvent(self, event: QCloseEvent) -> None:
        if self.maybe_save():
            self.stop_runners(wait=True)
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
        if self.current is None and self.tabs.currentWidget() in self.code_panes.values():
            return  # keep the last form's tree and properties beside a code tab
        fs = self.current
        self.tree.set_session(fs)
        self.props.set_session(fs)
        self._sync_actions()
        if fs is not None and self.preview_runner.is_active and fs.form_id != self.preview_form:
            self.reload_preview()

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
        for act in (self.a_open_logic, self.a_open_logic_vscode, self.a_generate, self.a_vscode_path):
            act.setEnabled(self.project is not None)
        self.a_run.setEnabled(self.project is not None)
        self.a_run.setText("&Restart" if self.app_runner.is_active else "&Run")
        self.a_stop.setEnabled(self.app_runner.is_active)
        self.a_preview.setEnabled(self.project is not None)
        self._update_status()

    def _update_title(self) -> None:
        if self.project is None:
            self.setWindowTitle(f"TkStudio {__version__}")
            return
        self.setWindowTitle(f"{self.project.name}[*] — TkStudio")
        self.setWindowModified(self.is_dirty())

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
            self.problems.set_problems(self.project.problems() + self.runtime_problems + self.preview_problems)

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
            f"TkStudio {__version__}\nA visual GUI builder for tkinter.\n\nMilestone M3: runner and live preview.",
        )

    # ------------------------------------------------------------ dev runs

    def _run_config(self, form: str, mode: str) -> RunConfig:
        assert self.project is not None
        return RunConfig(self.project.folder.root, form, mode)

    def run_app(self) -> bool:
        """F5: save, then start the app from its entry form (or restart it)."""
        if self.project is None:
            return False
        self._restart_timer.stop()
        # Always save: it also writes app.py, __main__.py and stubs the run needs.
        if not self.save(restart=False):
            return False
        self.runtime_problems = []
        self.update_problems()
        self.output.root = self.project.folder.root
        config = self._run_config(self.project.folder.project.entry_form, "run")
        self.app_runner.restart(config)
        self._watch_code()
        self._sync_actions()
        return True

    def stop_app(self) -> None:
        self._restart_timer.stop()
        self.app_runner.stop()

    def _restart_app(self) -> None:
        if self.project is not None and self.app_runner.is_active:
            self.output.append_text("Files changed; restarting the app.\n", "info")
            self.runtime_problems = []
            self.update_problems()
            self.app_runner.restart()

    def schedule_restart(self) -> None:
        """Restart a running app shortly (several saves in a row restart it once)."""
        if self.app_runner.is_active:
            self._restart_timer.start()

    def _after_save(self) -> None:
        self.schedule_restart()
        if self.preview_runner.is_active:
            self._preview_timer.stop()
            self.reload_preview()

    def _watch_code(self) -> None:
        """Watch the package's Python files so a save in VS Code restarts the app too."""
        if self.project is None:
            return
        pkg = self.project.folder.root / "src" / self.project.folder.project.package
        paths = [str(p) for p in (pkg, pkg / "logic") if p.is_dir()]
        paths += [str(p) for p in pkg.rglob("*.py") if p.is_file()]
        known = set(self.code_watcher.files()) | set(self.code_watcher.directories())
        new = [p for p in paths if p not in known]
        if new:
            self.code_watcher.addPaths(new)

    def _on_code_file_changed(self, _path: str) -> None:
        QTimer.singleShot(50, self._watch_code)
        # The designer's own save already restarts the app; this is for saves made elsewhere.
        if time.monotonic() - self._own_write_at > OWN_WRITE_GRACE_S:
            self.schedule_restart()

    def _on_runtime_message(self, msg: dict) -> None:
        if msg["type"] == "log":
            self.output.append_text(f"{msg['text']}\n", "info")

    def _on_runtime_error(self, runner: RunnerController, msg: dict) -> None:
        problem = runtime_problem(msg)
        if runner is self.preview_runner:
            problem = dataclasses.replace(problem, code="preview-error")
            self.preview_problems.append(problem)
        else:
            self.runtime_problems.append(problem)
        self.update_problems()
        where = f" ({problem.file}:{problem.line})" if problem.file else ""
        self.show_status(f"Runtime error: {problem.message}{where}")

    # ------------------------------------------------------------ live preview

    def set_preview(self, on: bool) -> None:
        """F7: open or close the live tkinter preview of the current form."""
        if self.a_preview.isChecked() != on:
            self.a_preview.setChecked(on)  # re-enters through toggled
            return
        if not on:
            self._preview_timer.stop()
            self.preview_runner.stop()
            return
        if self.project is None:
            self.a_preview.setChecked(False)
            return
        if self.preview_runner.is_active:
            return
        try:
            ensure_support(self.project.folder)
        except OSError as exc:
            self.show_status(f"Cannot write the support module: {exc}")
            self.a_preview.setChecked(False)
            return
        fs = self.current or self.project.entry
        self.preview_form = fs.form_id
        self.output.root = self.project.folder.root
        self.preview_runner.start(self._run_config(fs.form_id, "preview"))

    def _on_preview_finished(self, _code: int) -> None:
        self.preview_form = None
        if self.preview_problems:
            self.preview_problems = []
            self.update_problems()
        self._preview_timer.stop()
        if self.a_preview.isChecked():
            self.a_preview.blockSignals(True)
            self.a_preview.setChecked(False)
            self.a_preview.blockSignals(False)
        self._sync_actions()

    def _form_changed(self, fid: str) -> None:
        if self.preview_runner.is_active and fid == self.preview_form and self.a_auto_refresh.isChecked():
            self._preview_timer.start()

    def preview_source(self, fid: str) -> str | None:
        """The generated UI module for the form as it is now (saved or not); ``None`` if it has errors."""
        if self.project is None or fid not in self.project.forms:
            return None
        folder = self.project.folder
        form = folder.forms[fid]
        if has_errors(validate_form(form)):
            return None
        return generate_ui(folder.project, form, self.project.registry, source=folder.form_paths[fid]).text

    def reload_preview(self) -> bool:
        """Rebuild the preview from the current form (the form in the active tab)."""
        if self.project is None or not self.preview_runner.is_connected:
            return False
        fs = self.current
        fid = fs.form_id if fs is not None else (self.preview_form or self.project.folder.project.entry_form)
        source = self.preview_source(fid)
        if source is None:
            self.show_status("The preview was not refreshed because the form has errors (see Problems)")
            return False
        self.preview_form = fid
        if self.preview_problems:
            self.preview_problems = []
            self.update_problems()
        return self.preview_runner.send("preview.reload", form=fid, source=source)

    def stop_runners(self, wait: bool = False) -> None:
        self._restart_timer.stop()
        self._preview_timer.stop()
        for runner in (self.app_runner, self.preview_runner):
            if wait:
                runner.kill_now()
            else:
                runner.stop()
        if self.code_watcher.files():
            self.code_watcher.removePaths(self.code_watcher.files())
        if self.code_watcher.directories():
            self.code_watcher.removePaths(self.code_watcher.directories())

    # ------------------------------------------------------------ code

    def _read_code(self, path: Path) -> str | None:
        pane = self.code_panes.get(Path(path))
        if pane is not None:
            return pane.text()
        return FileIO().read(Path(path))

    def _write_code(self, path: Path, text: str) -> None:
        pane = self.code_panes.get(Path(path))
        if pane is not None:
            pane.replace_text(text)
        else:
            atomic_write_text(Path(path), text)

    def _form_of_logic(self, path: Path) -> str | None:
        if self.project is None:
            return None
        for fid in self.project.forms:
            if self.project.folder.root / logic_path(self.project.folder.project.package, fid) == path:
                return fid
        return None

    def open_code(self, path: Path, line: int | None = None, handler: str | None = None) -> CodePane:
        """Show ``path`` in a code tab (opening it if needed), at ``line`` or ``handler``."""
        path = Path(path)
        pane = self.code_panes.get(path)
        if pane is None:
            fid = self._form_of_logic(path)
            class_name = self.project.forms[fid].form.meta.class_name if self.project and fid else None
            pane = CodePane(path, class_name)
            pane.status.connect(self.show_status)
            pane.changed.connect(lambda pane=pane: self._on_code_changed(pane))
            pane.vscode_requested.connect(lambda p, line: self.open_in_vscode(Path(p), line))
            pane.saved.connect(self._on_pane_saved)
            self.code_panes[path] = pane
            self.tabs.addTab(pane, path.name)
        self.tabs.setCurrentWidget(pane)
        if handler and pane.goto_handler(handler):
            return pane
        if line:
            pane.editor.goto_line(line)
            pane.sync_handler_list()
        return pane

    def open_project_file(self, rel: str, line: int | None = None) -> CodePane | None:
        if self.project is None:
            return None
        return self.open_code(self.project.folder.root / rel, line)

    def _on_pane_saved(self) -> None:
        if not self._suppress_restart:
            self.schedule_restart()

    def _on_code_changed(self, pane: CodePane) -> None:
        index = self.tabs.indexOf(pane)
        if index >= 0:
            self.tabs.setTabText(index, pane.path.name + (" *" if pane.modified else ""))
        self._update_title()
        self._schedule_problems()

    def _close_tab(self, index: int) -> None:
        pane = self.tabs.widget(index)
        if not isinstance(pane, CodePane):
            return
        if pane.modified:
            answer = QMessageBox.question(
                self,
                "Unsaved changes",
                f"Save changes to {pane.path.name}?",
                QMessageBox.StandardButton.Save
                | QMessageBox.StandardButton.Discard
                | QMessageBox.StandardButton.Cancel,
            )
            if answer == QMessageBox.StandardButton.Cancel:
                return
            if answer == QMessageBox.StandardButton.Save and not pane.save():
                return
        self.close_code(pane)

    def close_code(self, pane: CodePane) -> None:
        self.code_panes.pop(pane.path, None)
        self.tabs.removeTab(self.tabs.indexOf(pane))
        pane.deleteLater()
        self._update_title()

    def editor_mode(self) -> str:
        return self.project.folder.project.editor.mode if self.project else "builtin"

    def open_in_vscode(self, path: Path, line: int = 1) -> bool:
        """Open ``path:line`` in VS Code. Falls back to the built-in editor if VS Code is missing."""
        from ..editor import open_in_vscode

        if self.project is None:
            return False
        pane = self.code_panes.get(Path(path))
        if pane is not None and pane.modified:
            pane.save()
        try:
            ok = open_in_vscode(
                path, line, configured=self.project.folder.project.editor.vscode_path, folder=self.project.folder.root
            )
        except OSError as exc:
            self.show_status(f"Could not start VS Code: {exc}")
            ok = False
        if not ok:
            self.show_status("VS Code was not found (Code > Set VS Code path…); opened the built-in editor instead")
            self.open_code(path, line)
            return False
        self.show_status(f"Opened {Path(path).name}:{line} in VS Code")
        return True

    def jump_to(self, path: Path, line: int, target: str = "") -> None:
        if (target or self.editor_mode()) == "vscode":
            self.open_in_vscode(path, line)
        else:
            self.open_code(path, line)

    def open_handler(self, form_id: str, handler: str, target: str = "") -> tuple[Path, int] | None:
        """Add ``handler``'s stub if it is missing and open it (double-click, → buttons)."""
        if self.project is None:
            return None
        try:
            path, line, error = self.project.open_handler(form_id, handler)
        except OSError as exc:
            self.show_status(f"Cannot open the logic file: {exc}")
            return None
        if error:
            self.show_status(f"Could not add {handler}: {error}")
        self.jump_to(path, line, target)
        self._schedule_problems()
        return path, line

    def open_logic(self, target: str = "") -> None:
        fs = self.current or (self.project.entry if self.project else None)
        if fs is None or self.project is None:
            return
        path = self.project.folder.root / logic_path(self.project.folder.project.package, fs.form_id)
        if not path.exists():
            self.generate_code()
        self.jump_to(path, 1, target)

    def generate_code(self) -> None:
        self.save()

    def set_editor_mode(self, mode: str) -> None:
        if self.project is None or mode not in ("builtin", "vscode"):
            return
        settings = self.project.folder.project.editor
        if settings.mode != mode:
            settings.mode = mode
            self.project.mark_settings_dirty()

    def choose_vscode_path(self) -> None:
        if self.project is None:
            return
        path, _ = QFileDialog.getOpenFileName(self, "VS Code executable (code or code.cmd)")
        if path:
            self.project.folder.project.editor.vscode_path = path
            self.project.mark_settings_dirty()

    def confirm_rename(self, plan: RenamePlan) -> str:
        """Ask how to rename a widget whose name is used in code: "all", "widget" or "cancel"."""
        dialog = RenameDialog(plan, self)
        dialog.exec()
        return dialog.choice

    # ------------------------------------------------------------ test helpers

    def drop_at(self, type_id: str, x: float, y: float) -> bool:
        """Drop a palette widget at client coordinates of the current form (tests, scripting)."""
        view = self.current_view
        return bool(view and view.drop_new(type_id, QPointF(x, y)))


class RenameDialog(QDialog):
    """Shows what renaming a widget changes in code, with the diff, before anything is applied."""

    def __init__(self, plan: RenamePlan, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Rename {plan.old_name} to {plan.new_name}")
        self.resize(720, 480)
        self.choice = "cancel"
        layout = QVBoxLayout(self)
        lines = []
        for event, old, new in plan.handlers:
            lines.append(f"Handler for {event}: {old} → {new}")
        if plan.error:
            lines.append(f"The logic file cannot be updated ({plan.error}); only the form would change.")
        elif plan.touches_code:
            lines.append("The logic file changes as shown below. Undo does not revert the code change.")
        text = QLabel("\n".join(lines) or "No code uses this name.")
        text.setWordWrap(True)
        layout.addWidget(text)
        diff = QPlainTextEdit(plan.diff or "(no change to the logic file)")
        diff.setReadOnly(True)
        diff.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        layout.addWidget(diff, 1)
        buttons = QDialogButtonBox()
        self.all_button = QPushButton("Rename widget and code")
        self.all_button.setEnabled(not plan.error)
        self.widget_button = QPushButton("Rename the widget only")
        buttons.addButton(self.all_button, QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.addButton(self.widget_button, QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.addButton(QDialogButtonBox.StandardButton.Cancel)
        self.all_button.clicked.connect(lambda: self._done("all"))
        self.widget_button.clicked.connect(lambda: self._done("widget"))
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        (self.widget_button if plan.error else self.all_button).setDefault(True)

    def _done(self, choice: str) -> None:
        self.choice = choice
        self.accept()
