"""Designer side of M2: save generates code, double-click opens handlers, code tabs, renames."""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6.QtWidgets")
pytest.importorskip("pygments")

from PySide6.QtCore import QPointF

from tkstudio.codegen import find_class_methods
from tkstudio.codegen.naming import logic_path, ui_path
from tkstudio.design.layout import DropTarget
from tkstudio.qt.code_editor import CodePane


def add_button(window, row=0, col=0):
    fs = window.current
    from tkstudio.design import ops

    return ops.drop_new(fs.stack, fs.form, fs.registry, "ttk.Button", fs.form.root.uid, DropTarget("cell", row, col))


def paths(window, fid="main"):
    folder = window.project.folder
    pkg = folder.project.package
    return folder.root / ui_path(pkg, fid), folder.root / logic_path(pkg, fid)


def test_save_generates_code_and_stubs(window):
    node = add_button(window)
    fs = window.current
    from tkstudio.model.commands import SetEventHandler

    fs.push(SetEventHandler(fs.form, node.uid, "command", "on_go"))
    assert window.save()
    ui, logic = paths(window)
    assert ui.is_file() and logic.is_file()
    assert "def on_go(self):" in logic.read_text(encoding="utf-8")
    assert "stub" in window.statusBar().currentMessage()
    assert [p for p in window.problems.problems if p.code.startswith(("handler", "logic"))] == []


def test_double_click_creates_stub_and_opens_editor(window, qapp):
    node = add_button(window)
    view = window.current_view
    view.relayout()
    handler = view.bind_default_event(node.uid)
    assert handler == f"on_{node.name}_command"
    pane = window.tabs.currentWidget()
    assert isinstance(pane, CodePane)
    _ui, logic = paths(window)
    assert pane.path == logic
    text = logic.read_text(encoding="utf-8")
    line = find_class_methods(text, "MainForm").methods[handler]
    assert pane.editor.current_line() == line
    assert pane.text() == text and not pane.modified
    # A second double-click jumps to the same handler without adding another stub.
    window.tabs.setCurrentWidget(view)
    view.bind_default_event(node.uid)
    assert logic.read_text(encoding="utf-8").count(f"def {handler}(") == 1
    assert window.tabs.currentWidget() is pane


def test_stub_goes_into_a_modified_buffer(window):
    node = add_button(window)
    window.save()
    _ui, logic = paths(window)
    pane = window.open_code(logic)
    pane.editor.appendPlainText("# unsaved note")
    assert pane.modified
    disk_before = logic.read_text(encoding="utf-8")
    window.open_handler("main", f"on_{node.name}_command")
    # The user's unsaved buffer gets the stub; the disk is left until they save.
    assert f"def on_{node.name}_command" in pane.text() and "# unsaved note" in pane.text()
    assert logic.read_text(encoding="utf-8") == disk_before
    assert window.is_dirty()
    window.save()
    assert not pane.modified
    assert "# unsaved note" in logic.read_text(encoding="utf-8")


def test_external_edits_reload_or_show_banner(window, qapp):
    window.save()
    _ui, logic = paths(window)
    pane = window.open_code(logic)
    logic.write_text(pane.text() + "# external\n", encoding="utf-8")
    pane._on_file_changed(str(logic))
    assert pane.text().endswith("# external\n") and not pane.modified
    pane.editor.appendPlainText("# mine")
    logic.write_text(logic.read_text(encoding="utf-8") + "# external 2\n", encoding="utf-8")
    pane._on_file_changed(str(logic))
    assert not pane.banner.isHidden()
    assert "# mine" in pane.text()
    pane.reload()
    assert pane.text().endswith("# external 2\n") and pane.banner.isHidden()


def test_highlighter_formats_keywords(window):
    window.save()
    _ui, logic = paths(window)
    pane = window.open_code(logic)
    pane.editor.highlighter.relex()
    block = pane.editor.document().findBlockByNumber(
        next(i for i, line in enumerate(pane.text().splitlines()) if line.startswith("class "))
    )
    formats = block.layout().formats()
    assert any(r.start == 0 and r.length == len("class") for r in formats)


def test_go_to_handler_list(window):
    node = add_button(window)
    window.open_handler("main", f"on_{node.name}_command")
    pane = window.tabs.currentWidget()
    pane.refresh_handlers()
    names = [pane.handlers.itemText(i) for i in range(pane.handlers.count())]
    assert names == [f"on_{node.name}_command"]
    pane.editor.goto_line(1)
    pane._goto_selected_handler(0)
    assert pane.editor.current_line() == pane.handlers.itemData(0)


def test_property_panel_go_button(window):
    node = add_button(window)
    fs = window.current
    fs.select(node.uid)
    window.props.rebuild()
    window.props.editors["go:<Enter>"].click()
    assert node.events["<Enter>"].handler == f"on_{node.name}_enter"
    pane = window.tabs.currentWidget()
    assert isinstance(pane, CodePane)
    assert f"def on_{node.name}_enter(self, event):" in pane.text()


def test_vscode_target(window, monkeypatch):
    import tkstudio.editor.vscode as vscode

    launched = []
    monkeypatch.setattr(vscode, "find_vscode", lambda configured=None: "/opt/code")
    monkeypatch.setattr(vscode.subprocess, "Popen", lambda args, **kw: launched.append(args))
    node = add_button(window)
    window.set_editor_mode("vscode")
    assert window.project.folder.project.editor.mode == "vscode"
    window.open_handler("main", f"on_{node.name}_command")
    _ui, logic = paths(window)
    line = find_class_methods(logic.read_text(encoding="utf-8"), "MainForm").methods[f"on_{node.name}_command"]
    assert launched == [["/opt/code", str(window.project.folder.root), "--goto", f"{logic}:{line}:1"]]
    assert not any(isinstance(window.tabs.widget(i), CodePane) for i in range(window.tabs.count()))


def test_vscode_missing_falls_back(window, monkeypatch):
    import tkstudio.editor.vscode as vscode

    monkeypatch.setattr(vscode, "find_vscode", lambda configured=None: None)
    window.set_editor_mode("vscode")
    node = add_button(window)
    window.open_handler("main", f"on_{node.name}_command")
    assert isinstance(window.tabs.currentWidget(), CodePane)
    assert "VS Code was not found" in window.statusBar().currentMessage()


def test_rename_renames_handlers_and_code(window):
    node = add_button(window)
    old = node.name
    window.current_view.bind_default_event(node.uid)
    pane = window.tabs.currentWidget()
    pane.editor.appendPlainText(f"        self.{old}.configure(text='x')")
    pane.save()
    seen = []
    window.project.confirm_rename = lambda plan: seen.append(plan) or "all"
    fs = window.project.entry
    assert fs.rename_widget(node.uid, "btn_go")
    assert node.name == "btn_go" and node.events["command"].handler == "on_btn_go_command"
    assert "def on_btn_go_command(self):" in pane.text()
    assert "self.btn_go.configure(text='x')" in pane.text()
    assert seen and "+    def on_btn_go_command(self):" in seen[0].diff
    # Undo restores the model in one step; the code change stays (the dialog says so).
    fs.stack.undo()
    assert node.name == old and node.events["command"].handler == f"on_{old}_command"


def test_rename_cancel_and_widget_only(window):
    node = add_button(window)
    old = node.name
    window.current_view.bind_default_event(node.uid)
    _ui, logic = paths(window)
    before = logic.read_text(encoding="utf-8")
    fs = window.project.entry
    window.project.confirm_rename = lambda plan: "cancel"
    assert not fs.rename_widget(node.uid, "btn_x")
    assert node.name == old
    window.project.confirm_rename = lambda plan: "widget"
    assert fs.rename_widget(node.uid, "btn_x")
    assert node.name == "btn_x" and node.events["command"].handler == f"on_{old}_command"
    assert logic.read_text(encoding="utf-8") == before


def test_rename_without_code_does_not_ask(window):
    node = add_button(window)
    asked = []
    window.project.confirm_rename = lambda plan: asked.append(plan) or "cancel"
    assert window.current.rename_widget(node.uid, "btn_quiet")
    assert asked == [] and node.name == "btn_quiet"


def test_problems_open_code(window):
    node = add_button(window)
    window.save()
    _ui, logic = paths(window)
    logic.write_text(logic.read_text(encoding="utf-8") + "\n    def broken(self:\n", encoding="utf-8")
    from tkstudio.model.commands import SetEventHandler

    fs = window.current
    fs.push(SetEventHandler(fs.form, node.uid, "command", "on_go"))
    window.update_problems()
    codes = [p.code for p in window.problems.problems]
    assert "logic-syntax" in codes
    item = window.problems.topLevelItem(codes.index("logic-syntax"))
    window.problems.itemActivated.emit(item, 0)
    pane = window.tabs.currentWidget()
    assert isinstance(pane, CodePane) and pane.path == logic
    assert pane.editor.current_line() == len(logic.read_text(encoding="utf-8").splitlines())


def test_code_tab_keeps_form_panels(window):
    node = add_button(window)
    window.current.select(node.uid)
    window.open_handler("main", f"on_{node.name}_command")
    assert window.tree.session is window.project.entry
    assert window.props.session is window.project.entry


def test_open_logic_action(window):
    window.a_open_logic.trigger()
    _ui, logic = paths(window)
    pane = window.tabs.currentWidget()
    assert isinstance(pane, CodePane) and pane.path == logic and logic.is_file()


def test_canvas_double_click(window, qapp):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    node = add_button(window)
    view = window.current_view
    view.relayout()
    qapp.processEvents()
    r = view.layout_.rects[node.uid]
    pos = view.mapFromScene(QPointF(r.x + r.w / 2, r.y + r.h / 2))
    QTest.mouseDClick(view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, pos)
    assert node.events["command"].handler == f"on_{node.name}_command"
    assert isinstance(window.tabs.currentWidget(), CodePane)


def test_code_pane_keeps_crlf(window):
    window.save()
    _ui, logic = paths(window)
    logic.write_bytes(logic.read_text(encoding="utf-8").replace("\n", "\r\n").encode())
    pane = window.open_code(logic)
    assert "\r" not in pane.text()
    pane.editor.appendPlainText("# more")
    pane.save()
    data = logic.read_bytes().decode()
    assert data.endswith("# more") and "\n" not in data.replace("\r\n", "")


def test_ctrl_s_in_the_code_editor_saves_the_file(window, qapp, tmp_path):
    """Regression: the editor's Ctrl+S and the window's Save action used to be ambiguous, so neither ran."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    assert window.save()
    window.open_logic()
    pane = window.tabs.currentWidget()
    pane.editor.setFocus()
    pane.editor.moveCursor(pane.editor.textCursor().MoveOperation.End)
    pane.editor.insertPlainText("# edited\n")
    assert pane.modified
    saved = []
    pane.saved.connect(lambda: saved.append(True))
    QTest.keyClick(pane.editor, Qt.Key.Key_S, Qt.KeyboardModifier.ControlModifier)
    assert saved and not pane.modified
    assert pane.path.read_text(encoding="utf-8").endswith("# edited\n")
