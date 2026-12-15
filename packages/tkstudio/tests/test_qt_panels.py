"""Property panel, editors and menubar editor tests (offscreen Qt)."""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6.QtWidgets")

from PySide6.QtWidgets import QDialog, QInputDialog

from tkstudio.model import MenuItem, Variable, validate_form
from tkstudio.qt.editors import BoolEditor, ChoiceEditor, LineEditor, StickyPicker, format_pad, parse_pad
from tkstudio.qt.menubar_editor import MenubarEditor
from tkstudio.qt.mock import parse_tk_font


def test_widget_properties_roundtrip_through_panel(window):
    fs = window.current
    ent = window.add_from_palette("ttk.Entry")
    eds = window.props.editors
    assert {"identity:name", "grid:row", "grid:sticky", "prop:width", "prop:state", "event:<Return>"} <= set(eds)
    eds["prop:width"].commit(30)
    assert ent.props["width"] == 30
    eds["prop:width"].commit(20)  # back to the default: removed
    assert "width" not in ent.props
    eds["prop:state"].choose("readonly")
    assert ent.props["state"] == "readonly"
    eds["prop:state"].choose(None)
    assert "state" not in ent.props
    eds["prop:exportselection"].choose(False)
    assert ent.props["exportselection"] is False
    eds["prop:foreground"].commit("#ff0000")
    assert ent.props["foreground"] == "#ff0000"
    # Undo refreshes the editors in place.
    fs.stack.undo()
    assert eds["prop:foreground"].edit.text() == ""
    eds["identity:name"].commit("ent_name")
    assert ent.name == "ent_name"
    eds["identity:name"].commit("frm_root")  # taken: refused, panel shows the real name again
    assert ent.name == "ent_name" and eds["identity:name"].edit.text() == "ent_name"


def test_grid_group_edits(window):
    fs = window.current
    a = window.add_from_palette("ttk.Label")
    fs.select([])
    b = window.add_from_palette("ttk.Label")
    eds = window.props.editors
    eds["grid:column"].setValue(1)
    assert (b.grid.row, b.grid.column) == (1, 1)
    eds["grid:row"].setValue(0)
    assert (b.grid.row, b.grid.column) == (0, 1)
    fs.select(a.uid)
    eds = window.props.editors
    eds["grid:columnspan"].setValue(2)  # would cover b: refused and the spin box resets
    assert a.grid.columnspan == 1 and eds["grid:columnspan"].value() == 1
    eds["grid:padx"].commit("4 8")
    assert a.grid.padx == (4, 8)
    eds["grid:pady"].commit("3")
    assert a.grid.pady == 3
    eds["grid:ipadx"].setValue(2)
    assert a.grid.ipadx == 2
    picker = eds["grid:sticky"]
    picker._toggle("nw")
    assert a.grid.sticky == "nw"
    picker._fill("nsew")
    assert a.grid.sticky == "nsew"
    picker._toggle("")
    assert a.grid.sticky == ""
    assert validate_form(fs.form) == []


def test_tracks_table(window):
    fs = window.current
    fs.select([])
    table = window.props.editors["tracks:row"]
    assert table.rowCount() == 1
    assert table.set_cell(0, "minsize", "40")
    assert table.set_cell(0, "uniform", "grp")
    assert not table.set_cell(0, "weight", "abc")
    row = fs.form.root.grid_def.rows[0]
    assert (row.minsize, row.uniform) == (40, "grp")
    table.item(0, 3).setText("5")
    assert fs.form.root.grid_def.rows[0].pad == 5


def test_form_group_and_events(window):
    fs = window.current
    fs.select([])
    eds = window.props.editors
    eds["form:title"].commit("Settings")
    eds["form:width"].commit(640)
    eds["form:resizable_y"].choose(False)
    eds["form:class"].commit("1Bad")
    meta = fs.form.meta
    assert meta.title == "Settings" and meta.size == (640, 320) and meta.resizable == (True, False)
    assert meta.class_name == "MainForm"
    eds["event:closing"].commit("on_closing")
    assert fs.form.root.events["closing"].handler == "on_closing"
    eds = window.props.editors
    eds["event:closing"].commit("not valid")
    assert fs.form.root.events["closing"].handler == "on_closing"
    eds["event:closing"].commit(None)
    assert "closing" not in fs.form.root.events


def test_custom_event_sequence(window):
    btn = window.add_from_palette("ttk.Button")
    eds = window.props.editors
    eds["event:new"].setText("<Control-s>")
    eds["event:new"].returnPressed.emit()
    assert btn.events["<Control-s>"].handler == "on_btn_1_control_s"
    assert "event:<Control-s>" in window.props.editors


def test_page_group(window):
    fs = window.current
    nb = window.add_from_palette("ttk.Notebook")
    page = nb.children[1]
    fs.select(page.uid)
    eds = window.props.editors
    assert "grid:row" not in eds  # pages have no grid group
    eds["page:text"].commit("Advanced")
    assert page.props["page"]["text"] == "Advanced"
    eds["page:sticky"].choose("nsew")  # the default: not stored
    assert "sticky" not in page.props["page"]
    pw = window.add_from_palette("ttk.Panedwindow")
    fs.select(pw.children[0].uid)
    window.props.editors["page:weight"].commit(3)
    assert pw.children[0].props["page"]["weight"] == 3


def test_variable_binding_and_new_variable(window, monkeypatch):
    fs = window.current
    fs.form.variables.append(Variable("name", "str", ""))
    ent = window.add_from_palette("ttk.Entry")
    eds = window.props.editors
    combo = eds["prop:textvariable"].combo
    assert combo.findData("name") > 0
    combo.setCurrentIndex(combo.findData("name"))
    combo.activated.emit(combo.currentIndex())
    assert ent.props["textvariable"] == "name"
    chk = window.add_from_palette("ttk.Checkbutton")
    monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *a, **k: ("enabled", True)))
    window.props.editors["prop:variable"].new_requested.emit()
    assert chk.props["variable"] == "enabled"
    assert fs.form.variable("enabled").type == "bool"
    fs.stack.undo()
    assert "variable" not in chk.props and not any(v.name == "enabled" for v in fs.form.variables)


def test_multi_selection_align_and_distribute(window):
    fs = window.current
    a = window.add_from_palette("ttk.Label")
    fs.select([])
    b = window.add_from_palette("ttk.Label")
    fs.select([a.uid, b.uid])
    eds = window.props.editors
    assert "align:left" in eds and "prop:text" not in eds
    eds["align:fill_x"].click()
    assert a.grid.sticky == b.grid.sticky == "ew"
    eds["align:top"].click()
    assert a.grid.sticky == "new"
    eds["distribute:row"].click()
    rows = fs.form.root.grid_def.rows
    assert rows[0].uniform == rows[1].uniform is not None
    assert "2 widgets" in window.props.header.text()


def test_editors_unit(qapp):
    line = LineEditor("int")
    got = []
    line.committed.connect(got.append)
    line.set_value(5)
    line.edit.setText("7")
    line.edit.editingFinished.emit()
    line.edit.setText("")
    line.edit.editingFinished.emit()
    assert got == [7, None]
    floats = LineEditor("float")
    floats.set_value(2.0)
    assert floats.edit.text() == "2"
    lst = LineEditor("strlist")
    lst.set_value(["a", "b"])
    assert lst.edit.text() == "a, b" and lst.value() == ["a", "b"]
    pad = LineEditor("padding")
    pad.edit.setText("4, 6")
    assert pad.value() == "4 6"
    choice = ChoiceEditor(("a", "b"), "a")
    choice.set_value("zzz")  # unknown values are shown, not lost
    assert choice.value() == "zzz"
    assert BoolEditor(True).combo.itemText(0) == "(default: True)"
    sticky = StickyPicker()
    sticky.set_value("wens")
    assert sticky.value() == "nsew" and sticky.fills["nsew"].isChecked()
    assert parse_pad("4 8") == (4, 8) and parse_pad("") == 0 and parse_pad("x") is None
    assert format_pad((1, 2)) == "1 2"
    font = parse_tk_font("{Courier New} 12 bold italic", qapp.font())
    assert font.family() == "Courier New" and font.pointSize() == 12 and font.bold() and font.italic()
    assert parse_tk_font(("Arial", -14), qapp.font()).pixelSize() == 14


def test_menubar_editor(window, monkeypatch):
    fs = window.current
    editor = MenubarEditor(fs.form)
    file_menu = editor.add("cascade", top=True)
    editor.label.setText("File")
    editor._store_fields()
    editor.tree.setCurrentItem(editor.tree.topLevelItem(0))
    open_item = editor.add("command")
    editor.label.setText("Open")
    editor.accelerator.setText("Ctrl+O")
    editor.handler.setText("on_open")
    editor._store_fields()
    editor.add("separator")
    editor.add("checkbutton")
    editor.variable.setCurrentText("wrap")
    editor._store_fields()
    editor.move(-1)  # checkbutton above the separator
    kinds = [c.kind for c in file_menu.children]
    assert kinds == ["command", "checkbutton", "separator"]
    editor.delete()
    assert [c.kind for c in file_menu.children] == ["command", "separator"]
    editor.add("command", top=False)
    result = editor.result_menubar()
    assert result[0].label == "File" and result[0].children[0].handler == "on_open"
    assert open_item.accelerator == "Ctrl+O"
    assert fs.form.menubar == []  # the dialog edits a copy

    def fake_exec(self):
        self.menus = [MenuItem("cascade", "Help", children=[MenuItem("command", "About", handler="on_about")])]
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(MenubarEditor, "exec", fake_exec)
    window.add_from_palette("@menubar")
    assert fs.form.menubar[0].label == "Help"
    assert fs.stack.undo_text() == "Edit menubar"
    window.current_view.relayout()
    assert window.current_view.item.boundingRect().top() < -50
    assert validate_form(fs.form) == []
