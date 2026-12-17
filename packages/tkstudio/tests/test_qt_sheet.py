"""Event-sheet dock (offscreen Qt): editing rows, wire mode, convert to Python."""

from __future__ import annotations

import json

import pytest

pytest.importorskip("PySide6.QtWidgets")
pytest.importorskip("pygments")

from tkstudio.codegen.naming import logic_path
from tkstudio.design import ops
from tkstudio.design.layout import DropTarget
from tkstudio.model import Variable
from tkstudio.model.sheet import sheet_path
from tkstudio.qt.sheet_panel import COLUMNS, ActionDialog, RowDialog, describe_action


def add(window, type_id, row, col=0):
    fs = window.current
    return ops.drop_new(fs.stack, fs.form, fs.registry, type_id, fs.form.root.uid, DropTarget("cell", row, col))


def cell(panel, row, column):
    return panel.table.item(row, COLUMNS.index(column)).text()


def pick(window, uid, shift=False):
    msg = {"v": 1, "type": "wire.pick", "id": 1, "uid": uid, "widget_type": "TButton", "shift": shift}
    window._on_runtime_message(window.app_runner, msg)


def test_add_edit_move_toggle_delete_and_undo(window, qapp):
    fs = window.current
    btn = add(window, "ttk.Button", 0)
    fs.form.variables.append(Variable("count", "int", 0))
    panel = window.sheet
    assert panel.session is fs

    def edit(row):
        row = dict(row)
        row["actions"] = [{"do": "var.set", "var": "count", "value": "$count + 1"}]
        row["comment"] = "count clicks"
        return row

    panel.edit_row = edit
    rid = panel.add_row({"kind": "event", "uid": btn.uid, "event": "command"})
    assert rid and fs.form.sheet[0]["id"] == rid
    assert cell(panel, 0, "Trigger") == f"{btn.name} > command"
    assert cell(panel, 0, "Actions") == "$count = $count + 1"
    assert cell(panel, 0, "Conditions") == "(always)"
    assert panel.rows_for(btn.name, "command") == [rid]

    group = panel.add_group()
    assert [r["id"] for r in fs.form.sheet] == [rid, group]
    assert panel.move_selected(-1)
    assert [r["id"] for r in fs.form.sheet] == [group, rid]

    panel.select(rid)
    assert panel.toggle_selected()
    assert fs.form.sheet[1]["enabled"] is False
    assert cell(panel, 1, "On") == "—"
    assert panel.rows_for(btn.name, "command") == []

    # Undo walks back through every step.
    fs.stack.undo()
    assert fs.form.sheet[1].get("enabled", True)
    panel.select(rid)
    assert panel.delete_selected()
    assert [r["id"] for r in fs.form.sheet] == [group]
    fs.stack.undo()
    assert len(fs.form.sheet) == 2

    # Saved next to the form file.
    assert window.save(restart=False)
    data = json.loads((window.project.folder.root / sheet_path(window.project.folder.form_paths["main"])).read_text())
    assert [r["id"] for r in data["rows"]] == [group, rid]


def test_bad_row_is_marked(window, qapp):
    fs = window.current
    btn = add(window, "ttk.Button", 0)
    panel = window.sheet
    panel.edit_row = lambda row: dict(row, actions=[{"do": "var.set", "var": "missing", "value": "1"}])
    panel.add_row({"kind": "event", "uid": btn.uid, "event": "command"})
    rid = fs.form.sheet[0]["id"]
    assert rid in panel.bad_rows
    assert "problem" in panel.hint.text()


def test_row_dialog_builds_rows_and_checks_them(window, qapp):
    fs = window.current
    ent = add(window, "ttk.Entry", 0)
    fs.form.variables.append(Variable("name", "str", ""))
    dialog = RowDialog(fs, {"id": "r1", "trigger": {"kind": "event", "uid": ent.uid, "event": "<Return>"}})
    assert dialog.event.currentText() == "<Return>"
    dialog.conditions.setPlainText(f"@{ent.name}.text.strip() != ''")
    dialog.actions.actions = [{"do": "var.set", "var": "name", "value": f"@{ent.name}.text"}]
    row = dialog.value()
    assert row["conditions"] == [{"expr": f"@{ent.name}.text.strip() != ''"}]
    assert dialog.problems() == []
    dialog.kind.setCurrentIndex(dialog.kind.findData("var.changed"))
    dialog.var.setCurrentText("name")
    assert dialog.value()["trigger"] == {"kind": "var.changed", "var": "name"}
    dialog.conditions.setPlainText("import os")
    assert dialog.problems()
    dialog.deleteLater()

    action = ActionDialog(fs, {"do": "widget.set", "uid": ent.uid, "prop": "text", "value": "'hi'"})
    assert action.value() == {"do": "widget.set", "uid": ent.uid, "prop": "text", "value": "'hi'"}
    assert describe_action(fs, action.value()) == f"@{ent.name}.text = 'hi'"
    action.deleteLater()


def test_wire_pick_on_a_sheet_only_event_selects_its_row(window, qapp):
    fs = window.current
    btn = add(window, "ttk.Button", 0)
    window.sheet.edit_row = lambda row: dict(row, actions=[{"do": "msg.show", "title": "'t'", "message": "'m'"}])
    rid = window.sheet.add_row({"kind": "event", "uid": btn.uid, "event": "command"})
    window.sheet.table.clearSelection()
    pick(window, btn.uid)
    assert "command" not in btn.events  # no Python handler was created
    assert window.sheet.selected_id() == rid

    # Ctrl+Shift+click with "Event-sheet row" on an event with no row adds one.
    window.choose_event = lambda fs, node: ("sheet", "<Button-3>")
    window.sheet.edit_row = lambda row: row
    pick(window, btn.uid, shift=True)
    assert fs.form.sheet[-1]["trigger"] == {"kind": "event", "uid": btn.uid, "event": "<Button-3>"}
    assert not window.project.is_dirty()  # saved


def test_convert_row_to_python(window, qapp):
    fs = window.current
    btn = add(window, "ttk.Button", 0)
    fs.form.variables.append(Variable("count", "int", 0))
    window.sheet.edit_row = lambda row: dict(
        row, actions=[{"do": "var.set", "var": "count", "value": "$count + 1"}], comment="bump"
    )
    rid = window.sheet.add_row({"kind": "event", "uid": btn.uid, "event": "command"})
    result = window.convert_row("main", rid)
    assert result is not None
    handler, _path, _line = result
    assert handler == f"on_{btn.name}_command"
    assert btn.events["command"].handler == handler
    assert fs.form.sheet[0]["enabled"] is False
    source = (window.project.folder.root / logic_path(window.project.folder.project.package, "main")).read_text()
    assert f"def {handler}(self):" in source
    assert "sheet_set_var(self, 'count', sheet_var(self.var_count) + 1)" in source
    # A second conversion refuses: the event has a Python handler now.
    fs.form.sheet[0]["enabled"] = True
    assert window.convert_row("main", rid) is None
    # One undo step restores both the row and the binding.
    fs.stack.undo()
    assert "command" not in btn.events or btn.events["command"].handler is None
