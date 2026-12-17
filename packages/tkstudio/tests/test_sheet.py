"""M7: event sheets. Expression language, compiler, codegen, IO, renames and golden equivalence.

The golden test runs every action type twice against real Tk: once through the
code compiled into ``ui/events_main.py`` (what an exported app runs) and once
through the dev interpreter reading ``forms/main.events.json``, and compares
the widget and variable state.
"""

from __future__ import annotations

import importlib
import json
import sys

import pytest

from tkstudio.codegen import generate_project
from tkstudio.codegen.project import write_form_code
from tkstudio.export.flatten import flatten, verify
from tkstudio.model import GridCell, GridDef, ProjectFolder, TrackDef, Variable, WidgetNode
from tkstudio.model.commands import RenameWidget, SetSheet, SetVariable, UndoStack
from tkstudio.model.form import EventBinding
from tkstudio.model.sheet import new_row, sheet_path
from tkstudio.widgets import builtin_registry
from tkstudio_runtime.sheet import ExprError, compile_sheet, parse, references, rename_refs
from tkstudio_runtime.sheet.compiler import Scope

REG = builtin_registry()


# ------------------------------------------------------------------ expressions


@pytest.mark.parametrize(
    "text",
    [
        "$count + 1",
        "len($name.strip()) > 0",
        "f'Hello {$name}!'",
        "@ent.text == '' or not @chk.checked",
        "math.sqrt($count) if $count > 0 else 0",
        "round(max(1, 2.5), 1)",
        "$items[0] if $items else 'none'",
        "'$not_a_ref' + \"@neither.ref\"",
        "str($count) in ('1', '2')",
    ],
)
def test_valid_expressions(text):
    parse(text)


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("__import__('os')", "can be called"),
        ("open('x')", "can be called"),
        ("x + 1", "unknown name"),
        ("$a.__class__", "not allowed"),
        ("$a.mro()", "not allowed"),
        ("(lambda: 1)()", "can be called"),
        ("lambda: 1", "Lambda"),
        ("[x for x in $a]", "ListComp"),
        ("int(x=1)", "keyword"),
        ("math.__dict__", "not allowed"),
        ("@ent", "widget.property"),
        ("$", "variable name"),
        ("'open", "not closed"),
        ("1 +", "syntax"),
        ("", "empty"),
    ],
)
def test_rejected_expressions(text, message):
    with pytest.raises(ExprError, match=message):
        parse(text)


def test_references_and_rename():
    text = "f'{$name}: {@lbl.text}' + '$name' + @lbl2.text"
    assert [r.text() for r in references(text)] == ["$name", "@lbl.text", "@lbl2.text"]
    assert rename_refs(text, "var", "name", "user") == "f'{$user}: {@lbl.text}' + '$name' + @lbl2.text"
    assert rename_refs(text, "prop", "lbl", "title") == "f'{$name}: {@title.text}' + '$name' + @lbl2.text"


def _scope(**variables):
    return Scope({"u1": "btn", "u2": "lbl"}, "frm_root", lambda n: variables.get(n))


def test_compiler_output_and_problems():
    rows = [
        {
            "id": "r1",
            "comment": "count clicks",
            "trigger": {"kind": "event", "uid": "u1", "event": "command"},
            "conditions": [{"expr": "$count < 3"}],
            "actions": [
                {"do": "var.set", "var": "count", "value": "$count + 1"},
                {"do": "stop"},
                {"do": "widget.focus", "uid": "u2"},
            ],
            "else": [{"do": "widget.set", "uid": "u2", "prop": "text", "value": "'done'"}],
        },
        {"id": "r2", "enabled": False, "trigger": {"kind": "event", "uid": "u1", "event": "command"}, "actions": []},
        {"id": "g1", "kind": "group", "comment": "Group"},
        {"id": "r3", "trigger": {"kind": "event", "uid": "gone", "event": "command"}},
        {"id": "r4", "trigger": {"kind": "form", "event": "opened"}, "actions": [{"do": "var.set", "var": "x"}]},
        {"id": "r5", "trigger": {"kind": "var.changed", "var": "count"}, "conditions": ["@nope.text"]},
    ]
    out = compile_sheet(rows, _scope(count="self.app"))
    assert out.triggers == {("btn", "command"): "_tks_rows_btn_command"}
    source = out.source()
    assert "        # Row r1: count clicks" in source
    assert "if sheet_var(self.app.var_count) < 3:" in source
    assert "sheet_set_var(self.app, 'count', sheet_var(self.app.var_count) + 1)" in source
    assert "return STOP" in source and "sheet_focus" not in source  # nothing after stop
    assert "sheet_set(self.lbl, 'text', 'done')" in source
    first = source.splitlines().index("        # Row r1: count clicks") + 1
    assert out.row_at(first) == out.row_at(first + 1) == "r1"
    assert {p.row: p.message for p in out.problems} == {
        "r3": "the trigger's widget no longer exists",
        "r4": "var.set: unknown variable 'x'",
        "r5": "condition 1: unknown widget @nope",
    }


# ------------------------------------------------------------------ project


def sheet_project(root, package: str = "sheetdemo") -> ProjectFolder:
    """A form with one of each widget a sheet action can touch, and rows for every action type."""
    folder = ProjectFolder.create(root, "Sheet Demo", package)
    form = folder.forms["main"]
    form.root.grid_def = GridDef(rows=[TrackDef() for _ in range(6)], cols=[TrackDef(), TrackDef()])
    form.variables = [
        Variable("name", "str", "Ada"),
        Variable("count", "int", 0),
        Variable("flag", "bool", False),
        Variable("answer", "bool", False),
        Variable("log", "list", [], tk=False),
    ]
    folder.project.app_variables = [Variable("total", "float", 1.5)]
    w = [
        WidgetNode("ttk.Entry", "ent", props={"textvariable": "name"}, grid=GridCell(0, 0)),
        WidgetNode("ttk.Label", "lbl", props={"text": "?"}, grid=GridCell(0, 1)),
        WidgetNode("ttk.Button", "btn", props={"text": "Go"}, grid=GridCell(1, 0)),
        WidgetNode("ttk.Checkbutton", "chk", props={"variable": "flag"}, grid=GridCell(1, 1)),
        WidgetNode("tk.Listbox", "lst", props={"scroll": "y"}, grid=GridCell(2, 0)),
        WidgetNode("ttk.Treeview", "tv", props={"columns": ["a", "b"]}, grid=GridCell(2, 1)),
        WidgetNode("ttk.Progressbar", "pb", grid=GridCell(3, 0)),
        WidgetNode("ttk.Scale", "scl", grid=GridCell(3, 1)),
        WidgetNode("ttk.Combobox", "cmb", grid=GridCell(4, 0)),
        WidgetNode("tk.Text", "txt", grid=GridCell(4, 1)),
        WidgetNode("ttk.Label", "lbl_len", grid=GridCell(5, 0)),
        WidgetNode("ttk.Button", "btn_stop", props={"text": "Stop"}, grid=GridCell(5, 1)),
    ]
    form.root.children = w
    uid = {node.name: node.uid for node in w}
    btn = {"kind": "event", "uid": uid["btn"], "event": "command"}
    form.sheet = [
        {"id": "g1", "kind": "group", "comment": "Button"},
        {
            "id": "r1",
            "enabled": True,
            "comment": "count and greet",
            "trigger": btn,
            "conditions": [],
            "actions": [
                {"do": "var.set", "var": "count", "value": "$count + 1"},
                {"do": "var.set", "var": "total", "value": "$total * 2"},
                {"do": "var.set", "var": "log", "value": "$log + [$count]"},
                {"do": "widget.set", "uid": uid["lbl"], "prop": "text", "value": "f'Hello {$name} #{$count}'"},
                {"do": "widget.set", "uid": uid["pb"], "prop": "value", "value": "$count * 10"},
                {"do": "widget.set", "uid": uid["scl"], "prop": "value", "value": "math.sqrt(16)"},
                {"do": "widget.set", "uid": uid["cmb"], "prop": "items", "value": "['a', 'b', $name]"},
                {"do": "list.append", "uid": uid["lst"], "value": "$name.upper()"},
                {"do": "list.append", "uid": uid["tv"], "value": "($name, $count)"},
                {"do": "list.append", "uid": uid["txt"], "value": "'line ' + str($count)"},
            ],
        },
        {
            "id": "r2",
            "enabled": True,
            "trigger": btn,
            "conditions": [{"expr": "@chk.checked"}],
            "actions": [
                {"do": "widget.hide", "uid": uid["lst"]},
                {"do": "widget.set", "uid": uid["ent"], "prop": "enabled", "value": "False"},
            ],
            "else": [
                {"do": "widget.show", "uid": uid["lst"]},
                {"do": "widget.set", "uid": uid["ent"], "prop": "enabled", "value": "True"},
                {"do": "list.clear", "uid": uid["tv"]},
            ],
        },
        {
            "id": "r3",
            "enabled": True,
            "trigger": btn,
            "conditions": [{"expr": "$count >= 2"}],
            "actions": [
                {"do": "msg.show", "level": "warning", "title": "'Note'", "message": "f'count is {$count}'"},
                {"do": "msg.ask", "var": "answer", "title": "'Ask'", "message": "'Really?'"},
                {"do": "call", "method": "bump"},
                {"do": "widget.focus", "uid": uid["ent"]},
            ],
        },
        {"id": "r4", "enabled": False, "trigger": btn, "actions": [{"do": "var.set", "var": "count", "value": "99"}]},
        {
            "id": "r5",
            "enabled": True,
            "trigger": {"kind": "var.changed", "var": "name"},
            "actions": [{"do": "widget.set", "uid": uid["lbl_len"], "prop": "text", "value": "len($name)"}],
        },
        {
            "id": "r6",
            "enabled": True,
            "trigger": {"kind": "event", "uid": uid["btn_stop"], "event": "command"},
            "actions": [{"do": "var.set", "var": "count", "value": "-1"}, {"do": "stop"}],
        },
        {
            "id": "r7",
            "enabled": True,
            "trigger": {"kind": "event", "uid": uid["btn_stop"], "event": "command"},
            "actions": [{"do": "var.set", "var": "count", "value": "-2"}],
        },
    ]
    form.find(uid["btn"]).events["command"] = EventBinding("on_btn_command")
    form.find(uid["btn_stop"]).events["command"] = EventBinding("on_btn_stop_command")
    folder.save()
    return folder


def test_sheet_file_roundtrip_and_rename(tmp_path):
    folder = sheet_project(tmp_path / "p")
    path = folder.root / sheet_path(folder.form_paths["main"])
    assert path.name == "main.events.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["schema"] == 1 and [r["id"] for r in data["rows"]][:2] == ["g1", "r1"]
    again = ProjectFolder.open(folder.root)
    form = again.forms["main"]
    assert form.sheet == folder.forms["main"].sheet

    stack = UndoStack()
    stack.push(RenameWidget(form, form.find_by_name("chk").uid, "chk_on"))
    assert form.sheet[2]["conditions"][0]["expr"] == "@chk_on.checked"
    stack.push(SetVariable(form, "name", Variable("user", "str", "Ada")))
    assert form.sheet[5]["trigger"]["var"] == "user"
    assert "$user" in form.sheet[1]["actions"][3]["value"]
    stack.push(SetSheet(form, [new_row()]))
    assert len(form.sheet) == 1 and form.sheet[0]["trigger"] == {"kind": "form", "event": "opened"}
    while stack.can_undo():
        stack.undo()
    assert form.sheet == folder.forms["main"].sheet


def test_codegen_wires_sheet_triggers(tmp_path):
    folder = sheet_project(tmp_path / "p")
    form = folder.forms["main"]
    form.find_by_name("btn").events.clear()
    ui, events, problems = write_form_code(folder, REG, "main")
    assert problems == []
    assert "from sheetdemo.ui.events_main import MainFormEvents" in ui
    # Sheet rows alone are enough to wire an event.
    assert 'command=self._tks_dispatch("btn", "command")' in ui
    assert 'self._tks_trace(self.var_name, self._tks_dispatch("$name", "changed"))' in ui
    assert "class MainFormEvents:" in events
    assert '("btn", "command"): "_tks_rows_btn_command",' in events
    assert "import math" in events
    compile(events, "events_main.py", "exec")
    # Export mode: direct methods, no _tks_dispatch left.
    ui_x, events_x, _ = write_form_code(folder, REG, "main", export=True)
    assert "_tks_dispatch" not in ui_x and "_tks_dispatch" not in events_x
    assert "command=self._tks_ev_btn_command" in ui_x
    assert "def _tks_ev_btn_stop_command(self, *args):" in events_x
    assert "return self.on_btn_stop_command(*args)" in events_x


def test_invalid_row_is_a_problem_and_blocks_nothing_else(tmp_path):
    folder = sheet_project(tmp_path / "p")
    folder.forms["main"].sheet[1]["actions"][0]["value"] = "$count +"
    _ui, events, problems = write_form_code(folder, REG, "main")
    assert [p.code for p in problems] == ["sheet-row"]
    assert "row r1" in problems[0].message
    assert "# Row r1" not in events and "# Row r2" in events


def test_flatten_compiles_dispatch_away(tmp_path):
    folder = sheet_project(tmp_path / "p")
    generate_project(folder, REG)
    flat = flatten(folder, tmp_path / "build", REG)
    assert flat.compiled == ["main"]
    assert verify(flat.src) == []
    ui = (flat.src / "sheetdemo" / "ui" / "ui_main.py").read_text(encoding="utf-8")
    assert "_tks_dispatch" not in ui and "_tks_uids" not in ui
    # Without the registry (M5 behaviour) the dispatch calls stay and verify says so.
    flat2 = flatten(folder, tmp_path / "build2")
    assert any("_tks_dispatch" in issue for issue in verify(flat2.src))


# ------------------------------------------------------------------ golden equivalence (real Tk)


@pytest.fixture
def tk_root():
    tkinter = pytest.importorskip("tkinter")
    try:
        root = tkinter.Tk()
    except tkinter.TclError as exc:
        pytest.skip(f"no display for Tk: {exc}")
    root.withdraw()
    yield root
    root.destroy()


def _snapshot(form) -> dict:
    from tkstudio_runtime.support.sheet import sheet_get

    names = ["ent", "lbl", "chk", "lst", "tv", "pb", "scl", "cmb", "txt", "lbl_len"]
    out: dict = {}
    for name in names:
        w = getattr(form, name)
        out[name] = {
            "text": sheet_get(w, "text") if name not in ("lst", "tv", "pb", "scl", "chk") else None,
            "value": sheet_get(w, "value") if name in ("pb", "scl", "chk") else None,
            "items": sheet_get(w, "items") if name in ("lst", "tv", "cmb", "txt") else None,
            "enabled": sheet_get(w, "enabled"),
            "visible": sheet_get(form._tks_frame_lst if name == "lst" else w, "visible"),
        }
    out["vars"] = {
        "name": form.var_name.get(),
        "count": form.var_count.get(),
        "flag": form.var_flag.get(),
        "answer": form.var_answer.get(),
        "log": list(form.var_log),
        "total": form.app.var_total.get(),
    }
    return out


def _drive(form, root) -> None:
    form.btn.invoke()
    form.var_flag.set(True)
    form.btn.invoke()
    form.var_name.set("Grace")
    form.var_flag.set(False)
    form.btn.invoke()
    root.update()
    form.btn_stop.invoke()


def test_golden_interpreter_matches_compiled(tmp_path, tk_root, monkeypatch):
    """M7 done-when: the same sheet behaves identically in dev (interpreted) and in the exe (compiled)."""
    import tkinter
    from tkinter import messagebox

    from tkstudio_runtime.project import load_project
    from tkstudio_runtime.sheet.interp import SheetInterpreter

    folder = sheet_project(tmp_path / "p", "sheet_golden")
    generate_project(folder, REG)
    calls: list = []
    monkeypatch.setattr(messagebox, "showwarning", lambda *a, **k: calls.append(("warning", a[:2])))
    monkeypatch.setattr(messagebox, "askyesno", lambda *a, **k: calls.append(("ask", a[:2])) or True)
    src = str(folder.root / "src")
    sys.path.insert(0, src)
    try:
        logic = importlib.import_module("sheet_golden.logic.main")
        support = importlib.import_module("sheet_golden.ui._tks_support")
        cls = logic.MainForm
        cls.on_btn_command = lambda self: calls.append("handler")
        cls.on_btn_stop_command = lambda self: calls.append("stop handler")
        cls.bump = lambda self: calls.append("bump")

        results = []
        for mode in ("compiled", "interpreted"):
            calls.clear()
            if mode == "interpreted":
                info = load_project(folder.root)
                interp = SheetInterpreter(info.sheet_file)
                support.FormBase._tks_dispatch_hook = interp.dispatch
            top = tkinter.Toplevel(tk_root)
            form = cls(top)
            top.update()
            _drive(form, top)
            results.append((_snapshot(form), list(calls)))
            support.FormBase._tks_dispatch_hook = None
            top.destroy()
            if hasattr(tk_root, "_tks_app_state"):
                del tk_root._tks_app_state
        compiled, interpreted = results
        assert compiled == interpreted
        state, log = compiled
        # And the state is what the rows say.
        assert state["vars"]["count"] == -1  # btn_stop: r6 ran, stop skipped r7 and the handler
        assert log.count("handler") == 3 and "stop handler" not in log
        assert log.count("bump") == 2 and ("warning", ("Note", "count is 2")) in log
        assert state["vars"]["answer"] is True and state["vars"]["log"] == [1, 2, 3]
        assert state["vars"]["total"] == 12.0
        assert state["lbl"]["text"] == "Hello Grace #3"
        assert state["lbl_len"]["text"] == "5"
        assert state["lst"]["items"] == ["ADA", "ADA", "GRACE"] and state["lst"]["visible"] is True
        assert state["tv"]["items"] == []  # the third click ran r2's else branch, which clears it
        assert state["txt"]["items"] == ["line 1", "line 2", "line 3"]
        assert state["cmb"]["items"] == ["a", "b", "Grace"]
        assert state["pb"]["value"] == 30.0 and state["scl"]["value"] == 1.0  # clamped to the default 0..1 range
        assert state["ent"]["enabled"] is True
    finally:
        sys.path.remove(src)
        for name in [n for n in sys.modules if n.startswith("sheet_golden")]:
            del sys.modules[name]


def test_interpreter_names_the_failing_row(tmp_path, tk_root):
    import tkinter

    from tkstudio_runtime.project import load_project
    from tkstudio_runtime.sheet.interp import SheetInterpreter, SheetRowError

    folder = sheet_project(tmp_path / "p", "sheet_err")
    form_model = folder.forms["main"]
    form_model.sheet[1]["actions"].insert(0, {"do": "var.set", "var": "count", "value": "1 / 0"})
    folder.save()
    generate_project(folder, REG)
    src = str(folder.root / "src")
    sys.path.insert(0, src)
    try:
        logic = importlib.import_module("sheet_err.logic.main")
        top = tkinter.Toplevel(tk_root)
        form = logic.MainForm(top)
        problems = []
        interp = SheetInterpreter(load_project(folder.root).sheet_file, on_problem=lambda *a: problems.append(a))
        with pytest.raises(SheetRowError, match="row r1: ZeroDivisionError"):
            interp.run_rows(form, "btn", "command", ())
        assert problems == []
        top.destroy()
    finally:
        sys.path.remove(src)
        for name in [n for n in sys.modules if n.startswith("sheet_err")]:
            del sys.modules[name]
