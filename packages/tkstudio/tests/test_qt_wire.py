"""Designer side of M4: wire picks, two-way selection with the preview, Compare with preview."""

from __future__ import annotations

import json
import subprocess
import sys
import time

import pytest

pytest.importorskip("PySide6.QtWidgets")
pytest.importorskip("pygments")

from tkstudio.codegen.naming import logic_path
from tkstudio.design import ops
from tkstudio.design.layout import DropTarget
from tkstudio.model.commands import SetEventHandler
from tkstudio.qt.code_editor import CodePane


def add(window, type_id, row, col=0):
    fs = window.current
    return ops.drop_new(fs.stack, fs.form, fs.registry, type_id, fs.form.root.uid, DropTarget("cell", row, col))


def pick(window, uid, shift=False):
    msg = {"v": 1, "type": "wire.pick", "id": 1, "uid": uid, "widget_type": "TButton", "shift": shift}
    window._on_runtime_message(window.app_runner, msg)


def logic_file(window):
    folder = window.project.folder
    return folder.root / logic_path(folder.project.package, "main")


def saved_events(window, uid):
    form_file = window.project.folder.form_paths["main"]
    data = json.loads((window.project.folder.root / form_file).read_text(encoding="utf-8"))

    def walk(node):
        yield node
        for child in node.get("children", []):
            yield from walk(child)

    return next(n for n in walk(data["root"]) if n["uid"] == uid).get("events", {})


def test_pick_creates_binding_saves_and_opens_the_stub(window, qapp):
    btn = add(window, "ttk.Button", 0)
    pick(window, btn.uid)
    handler = f"on_{btn.name}_command"
    assert btn.events["command"].handler == handler
    # Mapped in the form file on disk, and the stub is in the logic file.
    assert saved_events(window, btn.uid) == {"command": {"handler": handler}}
    assert f"def {handler}(self):" in logic_file(window).read_text(encoding="utf-8")
    pane = window.tabs.currentWidget()
    assert isinstance(pane, CodePane) and pane.path == logic_file(window)
    line = pane.editor.textCursor().blockNumber()
    assert f"def {handler}" in pane.editor.document().findBlockByNumber(line).text()
    assert window.current is None  # the code tab is in front
    assert window.project.forms["main"].selection == [btn.uid]
    assert not window.project.is_dirty()
    # The Events tab of the widget is shown.
    assert window.props.tabs.currentIndex() == window.props.tabs.count() - 1


def test_pick_jumps_to_an_existing_handler_without_rebinding(window, qapp):
    btn = add(window, "ttk.Button", 0)
    fs = window.current
    fs.push(SetEventHandler(fs.form, btn.uid, "command", "do_save"))
    assert window.save()
    depth = fs.stack.index
    pick(window, btn.uid)
    assert btn.events["command"].handler == "do_save"
    assert fs.stack.index == depth  # nothing new on the undo stack
    pane = window.tabs.currentWidget()
    line = pane.editor.textCursor().blockNumber()
    assert "def do_save" in pane.editor.document().findBlockByNumber(line).text()


def test_shift_pick_asks_for_the_event(window, qapp):
    btn = add(window, "ttk.Button", 0)
    asked = []

    def choose(fs, node):
        asked.append(node.uid)
        return "<Button-3>"

    window.choose_event = choose
    pick(window, btn.uid, shift=True)
    assert asked == [btn.uid]
    assert btn.events["<Button-3>"].handler == f"on_{btn.name}_button_3"
    assert "command" not in btn.events
    # Cancelling the chooser changes nothing.
    window.choose_event = lambda fs, node: None
    pick(window, btn.uid, shift=True)
    assert set(btn.events) == {"<Button-3>"}


def test_pick_without_default_event_asks_and_unknown_uid_is_reported(window, qapp):
    frame = add(window, "ttk.Frame", 0)
    asked = []
    window.choose_event = lambda fs, node: asked.append(node.name)
    pick(window, frame.uid)
    assert asked == [frame.name]
    pick(window, "01NOTAWIDGET")
    assert "no longer in the project" in window.statusBar().currentMessage()


def test_pick_on_the_form_opens_opened(window, qapp):
    root = window.current.form.root
    pick(window, root.uid)
    assert root.events["opened"].handler == f"on_{root.name}_opened"


def test_event_chooser_dialog(qapp):
    from tkstudio.qt.wire_dialogs import EventChooserDialog
    from tkstudio.runner import EventChoice

    dialog = EventChooserDialog(
        "btn_go",
        [EventChoice("<Button-1>", None), EventChoice("command", "on_go", default=True, doc="Clicked")],
    )
    assert dialog.chosen_event() == "command"  # the default is preselected
    assert "on_go" in dialog.list.item(1).text()
    assert "unbound" in dialog.list.item(0).text()
    assert not dialog.sheet.isEnabled()
    dialog.list.setCurrentRow(0)
    assert dialog.chosen_event() == "<Button-1>"
    dialog.deleteLater()


def test_wire_modifier_setting(window, qapp):
    assert window.wire_modifier() == "Control"
    assert window._run_config("main", "wire").wire_modifier == "Control"
    window.wire_modifier_actions["Alt"].trigger()
    assert window.wire_modifier() == "Alt"
    assert window.settings.value("wire_modifier") == "Alt"
    assert window._run_config("main", "wire").wire_modifier == "Alt"
    assert "Alt+click" in window.a_wire.toolTip()


def test_preview_select_and_highlight(window, qapp):
    btn = add(window, "ttk.Button", 0)
    sent = []
    window.preview_form = "main"
    window.preview_runner._socket = object()  # pretend connected
    window.preview_runner.send = lambda kind, **f: sent.append((kind, f)) or True
    try:
        msg = {"v": 1, "type": "select", "id": 1, "uid": btn.uid}
        window._on_runtime_message(window.preview_runner, msg)
        assert window.current.selection == [btn.uid]
        assert ("highlight", {"uid": btn.uid}) in sent
        # A select from the app runner (not the preview) is ignored.
        window.current.select([])
        window._on_runtime_message(window.app_runner, msg)
        assert window.current.selection == []
        assert sent[-1] == ("highlight", {"uid": None})
        # Unknown uids are ignored.
        window._on_runtime_message(window.preview_runner, {**msg, "uid": "nope"})
        assert window.current.selection == []
    finally:
        window.preview_runner._socket = None
        del window.preview_runner.send


def test_geometry_report_from_a_message(window, qapp):
    btn = add(window, "ttk.Button", 0)
    lbl = add(window, "ttk.Label", 1)
    window._geometry_pending = True
    window.preview_form = "main"
    msg = {
        "v": 1,
        "type": "geometry",
        "id": 1,
        "form": "main",
        "size": [480, 320],
        "widgets": {btn.uid: [500, 500, 10, 10], lbl.uid: [0, 0, 0, 0]},
    }
    window._on_runtime_message(window.preview_runner, msg)
    dialog = window.geometry_dialog
    assert dialog is not None and dialog.isVisible()
    assert not window._geometry_pending
    by_name = {d.name: d for d in dialog.diffs}
    assert by_name[btn.name].status == "moved+resized"
    view = window.views["main"]
    assert btn.uid in view.geometry_overlay
    view.grab()  # the overlay paints
    dialog.outline.setChecked(False)
    assert view.geometry_overlay == {}
    dialog.outline.setChecked(True)
    assert btn.uid in view.geometry_overlay
    row = next(i for i, d in enumerate(dialog.diffs) if d.uid == lbl.uid)
    dialog.table.cellDoubleClicked.emit(row, 0)
    assert window.current.selection == [lbl.uid]
    # Editing the form clears the stale overlay.
    add(window, "ttk.Label", 2)
    assert view.geometry_overlay == {}
    dialog.close()


# ------------------------------------------------------------------ real processes


def _tk_ok() -> bool:
    code = "import tkinter; tkinter.Tk().destroy()"
    try:
        return subprocess.run([sys.executable, "-c", code], capture_output=True, timeout=30).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


needs_tk = pytest.mark.skipif(not _tk_ok(), reason="Tk cannot open a window here")


def wait_for(qapp, cond, timeout=20.0) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        qapp.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    return False


@needs_tk
def test_wire_mode_round_trip(window, qapp):
    """F6 runs the app in wire mode; a Ctrl+click in it opens the handler and the command does not run."""
    btn = add(window, "ttk.Button", 0)
    fs = window.current
    root = fs.form.root
    fs.push(SetEventHandler(fs.form, btn.uid, "command", "on_go"))
    fs.push(SetEventHandler(fs.form, root.uid, "opened", "on_opened"))
    assert window.save()
    logic = logic_file(window)
    text = logic.read_text(encoding="utf-8")
    text = text.replace(f'"""Handle command on {btn.name}."""', "print('COMMAND RAN', flush=True)")
    ctrl_click = (
        f"self.master.update(); w = self.{btn.name}; "
        "[w.event_generate(s, x=4, y=4, state=4) for s in ('<ButtonPress-1>', '<ButtonRelease-1>')]; "
        "print('ctrl-clicked', flush=True)"
    )
    text = text.replace('"""Handle the form\'s opened event."""', ctrl_click)
    assert "ctrl-clicked" in text and "COMMAND RAN" in text
    logic.write_text(text, encoding="utf-8")

    picks = []
    window.app_runner.message.connect(lambda m: m["type"] == "wire.pick" and picks.append(m))
    try:
        window.a_wire.trigger()  # F6
        assert window.app_mode() == "wire"
        assert window.a_wire.isChecked()
        assert wait_for(qapp, lambda: picks)
        assert picks[0]["uid"] == btn.uid
        assert wait_for(qapp, lambda: "ctrl-clicked" in window.output.toPlainText())
        assert "COMMAND RAN" not in window.output.toPlainText()
        pane = window.tabs.currentWidget()
        assert isinstance(pane, CodePane)
        line = pane.editor.textCursor().blockNumber()
        assert "def on_go" in pane.editor.document().findBlockByNumber(line).text()
        # F6 again restarts the app in run mode.
        window.a_wire.trigger()
        assert window.app_mode() == "run"
        assert not window.a_wire.isChecked()
    finally:
        window.stop_runners(wait=True)


@needs_tk
def test_compare_with_preview_opens_the_preview_and_reports(window, qapp):
    btn = add(window, "ttk.Button", 0)
    add(window, "ttk.Entry", 1)
    try:
        window.compare_with_preview()
        assert window.a_preview.isChecked()
        assert wait_for(qapp, lambda: window.geometry_dialog is not None and window.geometry_dialog.isVisible())
        dialog = window.geometry_dialog
        assert {d.uid for d in dialog.diffs if d.real is not None} >= {btn.uid}
        # A second compare asks the running preview for fresh numbers.
        dialog.diffs = []
        window.compare_with_preview()
        assert wait_for(qapp, lambda: dialog.diffs)
    finally:
        window.stop_runners(wait=True)
