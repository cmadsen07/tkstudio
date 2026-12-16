"""Variables panel (offscreen Qt)."""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6.QtWidgets")

from tkstudio.model import Variable
from tkstudio.qt.variables_panel import COLUMNS, VariableDialog, parse_default


def _cell(panel, row, column):
    return panel.table.item(row, COLUMNS.index(column)).text()


def test_add_edit_delete_form_and_app_variables(window):
    fs = window.current
    panel = window.variables
    answers = [(Variable("name", "str", "hi"), "form"), (Variable("count", "int", 0), "app")]
    panel.ask = lambda var, scope, fixed: answers.pop(0)
    assert panel.add_variable() and panel.add_variable()
    assert fs.form.variable("name").default == "hi"
    assert [v.name for v in window.project.folder.project.app_variables] == ["count"]
    assert panel.table.rowCount() == 2
    assert _cell(panel, 1, "Scope") == "app"

    # Bind a label to the app variable: the property panel lists it.
    lbl = window.add_from_palette("ttk.Label")
    combo = window.props.editors["prop:textvariable"].combo
    assert combo.findData("count") > 0 and combo.findData("name") > 0

    # Renaming the app variable rewrites the binding.
    fs.form.find(lbl.uid).props["textvariable"] = "count"
    panel.select("app", "count")
    panel.ask = lambda var, scope, fixed: (Variable("clicks", "int", 2), scope)
    assert panel.edit_selected()
    assert lbl.props["textvariable"] == "clicks"
    assert window.project.folder.project.app_variables[0].default == 2

    # On change → binds on_<name>_changed and opens it in the editor.
    panel.select("form", "name")
    opened = []
    panel.handler_requested.disconnect()
    panel.handler_requested.connect(lambda fid, h: opened.append((fid, h)))
    assert panel.handle_changes() == "on_name_changed"
    assert opened == [("main", "on_name_changed")]
    assert _cell(panel, 0, "On change") == "on_name_changed"

    # Delete removes the binding too, as one undo step.
    panel.select("form", "name")
    assert panel.delete_selected()
    assert not fs.form.variables and "name" not in fs.form.var_events
    fs.stack.undo()
    assert fs.form.variable("name") and fs.form.var_events["name"].handler == "on_name_changed"


def test_live_values(window):
    fs = window.current
    panel = window.variables
    fs.form.variables.append(Variable("name", "str", ""))
    panel.refresh()
    panel.on_var_changed({"name": "name", "value": "'typed'", "form": "main", "scope": "form"})
    assert _cell(panel, 0, "Value") == "'typed'"
    window._on_runtime_message(
        window.app_runner, {"type": "var.changed", "name": "name", "value": "'x'", "form": "main", "scope": "form"}
    )
    assert _cell(panel, 0, "Value") == "'x'"
    panel.clear_live()
    assert _cell(panel, 0, "Value") == ""


def test_dialog_and_parse_default(qapp):
    assert parse_default("int", " 4 ") == 4
    assert parse_default("bool", "yes") is True
    assert parse_default("list", "[1, 2]") == [1, 2]
    with pytest.raises(ValueError):
        parse_default("dict", "[1]")
    dialog = VariableDialog(None, "form")
    dialog.name.setText("speed")
    dialog.type.setCurrentText("float")
    dialog.default.setText("1.5")
    assert dialog.values() == (Variable("speed", "float", 1.5, tk=True), "form")
    dialog.type.setCurrentText("list")
    assert not dialog.tk.isChecked() and not dialog.tk.isEnabled()
    dialog.name.setText("1bad")
    dialog._accept()
    assert "identifier" in dialog.error.text()
