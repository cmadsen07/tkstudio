"""The app from docs/example-app.md, built the way the guide builds it, must work.

Temperature converter: an entry bound to a variable, an event-sheet row that
converts on every keystroke, a Python handler that keeps a history, and a
settings dialog that returns the number of decimals into an app variable.
"""

from __future__ import annotations

import importlib
import os
import sys

import pytest

from tkstudio.codegen import generate_project
from tkstudio.export import ExportOptions, export_project, host_target
from tkstudio.model import Form, GridCell, ProjectFolder, Variable, WidgetNode
from tkstudio.model.form import EventBinding, TrackDef
from tkstudio.widgets import builtin_registry

REG = builtin_registry()

CONVERT_ROW_ACTIONS = [
    {
        "do": "widget.set",
        "prop": "text",
        "value": "format(float($celsius) * 9 / 5 + 32, '.' + str($decimals) + 'f') + ' °F'",
    }
]
VALID = "$celsius.strip().lstrip('-').replace('.', '', 1).isdigit()"

MAIN_HANDLERS = """
    def on_btn_add_command(self):
        self.lst_history.insert("end", f"{self.var_celsius.get()} °C = {self.lbl_result.cget('text')}")

    def on_btn_settings_command(self):
        from {pkg}.logic.settings import SettingsDialog

        decimals = self.open_form(SettingsDialog, decimals=self.app.var_decimals.get())
        if decimals is not None:
            self.app.var_decimals.set(decimals)
"""

SETTINGS_HANDLERS = """
    def on_frm_root_opened(self):
        self.spn_decimals.set(getattr(self, "decimals", 1))

    def on_btn_ok_command(self):
        self.close_form(int(self.spn_decimals.get()))

    def on_btn_cancel_command(self):
        self.close_form()
"""


def build_example(root, package: str = "temp_converter") -> ProjectFolder:
    folder = ProjectFolder.create(root, "Temp Converter", package)
    folder.project.app_variables = [Variable("decimals", "int", 1)]
    main = folder.forms["main"]
    main.meta.title = "Temperature converter"
    main.meta.size = (360, 300)
    main.variables = [Variable("celsius", "str", "20")]
    grid = main.root.grid_def
    grid.ensure_size(4, 2)
    grid.rows[3] = TrackDef(weight=1)
    grid.cols[1] = TrackDef(weight=1)
    ent = WidgetNode("ttk.Entry", "ent_celsius", props={"textvariable": "celsius"}, grid=GridCell(0, 1, sticky="ew"))
    lbl = WidgetNode("ttk.Label", "lbl_result", props={"text": "68.0 °F"}, grid=GridCell(1, 0, columnspan=2))
    main.root.children = [
        WidgetNode("ttk.Label", "lbl_celsius", props={"text": "Celsius:"}, grid=GridCell(0, 0, sticky="w")),
        ent,
        lbl,
        WidgetNode("ttk.Button", "btn_add", props={"text": "Add to history"}, grid=GridCell(2, 0)),
        WidgetNode("ttk.Button", "btn_settings", props={"text": "Settings…"}, grid=GridCell(2, 1, sticky="e")),
        WidgetNode("tk.Listbox", "lst_history", props={"height": 6}, grid=GridCell(3, 0, columnspan=2, sticky="nsew")),
    ]
    main.find_by_name("btn_add").events["command"] = EventBinding("on_btn_add_command")
    main.find_by_name("btn_settings").events["command"] = EventBinding("on_btn_settings_command")
    otherwise = [{"do": "widget.set", "uid": lbl.uid, "prop": "text", "value": "'Type a number'"}]
    main.sheet = [
        {
            "id": f"r{i}",
            "trigger": {"kind": "var.changed", "var": var},
            "conditions": [{"expr": VALID}],
            "actions": [dict(a, uid=lbl.uid) for a in CONVERT_ROW_ACTIONS],
            "else": otherwise,
            "comment": comment,
        }
        for i, (var, comment) in enumerate((("celsius", "convert as you type"), ("decimals", "new precision")))
    ]

    settings = Form.new("settings", "SettingsDialog", kind="dialog", title="Settings")
    settings.meta.size, settings.meta.resizable = (260, 110), (False, False)
    settings.root.grid_def.ensure_size(2, 2)
    settings.root.children = [
        WidgetNode("ttk.Label", "lbl_decimals", props={"text": "Decimals:"}, grid=GridCell(0, 0)),
        WidgetNode("ttk.Spinbox", "spn_decimals", props={"from_": 0.0, "to": 4.0, "width": 5}, grid=GridCell(0, 1)),
        WidgetNode("ttk.Button", "btn_ok", props={"text": "OK"}, grid=GridCell(1, 0)),
        WidgetNode("ttk.Button", "btn_cancel", props={"text": "Cancel"}, grid=GridCell(1, 1)),
    ]
    settings.root.events["opened"] = EventBinding("on_frm_root_opened")
    settings.find_by_name("btn_ok").events["command"] = EventBinding("on_btn_ok_command")
    settings.find_by_name("btn_cancel").events["command"] = EventBinding("on_btn_cancel_command")
    folder.add_form(settings)
    folder.save()
    report = generate_project(folder, REG)
    assert not [p for p in report.problems if p.severity == "error"], report.problems

    logic = folder.root / "src" / package / "logic"
    for fid, handlers in (("main", MAIN_HANDLERS), ("settings", SETTINGS_HANDLERS)):
        path = logic / f"{fid}.py"
        text = path.read_text(encoding="utf-8")
        cut = text.index("    def on_")  # the generated stubs come last; replace them with real bodies
        path.write_text(text[:cut].rstrip("\n") + "\n" + handlers.replace("{pkg}", package), encoding="utf-8")
    return folder


def _walk(widget):
    yield widget
    for child in widget.winfo_children():
        yield from _walk(child)


def test_example_app_works(tmp_path):
    tkinter = pytest.importorskip("tkinter")
    try:
        root = tkinter.Tk()
    except tkinter.TclError as exc:
        pytest.skip(f"no display for Tk: {exc}")
    folder = build_example(tmp_path / "p", "temp_example")
    sys.path.insert(0, str(folder.root / "src"))
    try:
        logic = importlib.import_module("temp_example.logic.main")
        form = logic.MainForm(root)
        root.update()
        form.var_celsius.set("100")
        assert form.lbl_result.cget("text") == "212.0 °F"
        form.var_celsius.set("abc")
        assert form.lbl_result.cget("text") == "Type a number"
        form.var_celsius.set("-40")
        form.btn_add.invoke()
        assert form.lst_history.get(0) == "-40 °C = -40.0 °F"

        def choose_three():
            dialog = next(w for w in root.winfo_children() if w.winfo_class() == "Toplevel")
            spin = next(w for w in _walk(dialog) if w.winfo_class() == "TSpinbox")
            assert spin.get() == "1"
            spin.set("3")
            next(w for w in _walk(dialog) if w.winfo_class() == "TButton" and w.cget("text") == "OK").invoke()

        root.after(300, choose_three)
        form.btn_settings.invoke()
        assert form.app.var_decimals.get() == 3
        assert form.lbl_result.cget("text") == "-40.000 °F"  # the decimals row re-ran
    finally:
        sys.path.remove(str(folder.root / "src"))
        for name in [n for n in sys.modules if n.startswith("temp_example")]:
            del sys.modules[name]
        root.destroy()


@pytest.mark.skipif(not os.environ.get("TKSTUDIO_EXPORT_TEST"), reason="set TKSTUDIO_EXPORT_TEST=1 for a real build")
def test_real_export_example_app(tmp_path):
    folder = build_example(tmp_path / "p", "temp_export")
    result = export_project(folder, REG, ExportOptions(target=host_target(), mode="onefile"), print)
    assert result.ok, result.problems
    assert result.smoke is True
