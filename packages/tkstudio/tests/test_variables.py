"""M6: form and app variables, var.changed handlers, AppState codegen and the echo demo."""

from __future__ import annotations

import importlib
import sys

import pytest

from tkstudio.codegen import generate_project, generate_ui
from tkstudio.codegen.appstate import app_state_source
from tkstudio.codegen.project import form_stubs
from tkstudio.model import Form, GridCell, ProjectFolder, Variable, WidgetNode
from tkstudio.model.commands import AddVariable, RemoveVariable, SetVarHandler, SetVariable, UndoStack
from tkstudio.model.form import EventBinding
from tkstudio.model.validation import validate_project
from tkstudio.widgets import builtin_registry

REG = builtin_registry()


def echo_project(root, package: str = "echo") -> ProjectFolder:
    """Entry ↔ label echo: both bound to one form variable, plus an app variable and a changed handler."""
    folder = ProjectFolder.create(root, "Echo", package)
    form = folder.forms["main"]
    form.root.grid_def.ensure_size(3, 1)
    form.variables = [Variable("name", "str", "hello")]
    folder.project.app_variables = [Variable("count", "int", 0), Variable("history", "list", [], tk=False)]
    form.root.children = [
        WidgetNode("ttk.Entry", "ent_name", props={"textvariable": "name"}, grid=GridCell(0, 0)),
        WidgetNode("ttk.Label", "lbl_echo", props={"textvariable": "name"}, grid=GridCell(1, 0)),
        WidgetNode("ttk.Label", "lbl_count", props={"textvariable": "count"}, grid=GridCell(2, 0)),
    ]
    form.var_events = {"name": EventBinding("on_name_changed")}
    folder.save()
    return folder


# ------------------------------------------------------------------ model


def test_var_events_roundtrip_and_handlers(form):
    form.var_events = {"name": EventBinding("on_name_changed")}
    data = form.to_dict()
    assert data["var_events"] == {"name": {"handler": "on_name_changed"}}
    again = Form.from_dict(data)
    assert again.to_dict() == data
    assert again.handlers()["on_name_changed"] == [("$name", "changed")]
    # Not written when empty, so older files stay byte-identical.
    form.var_events = {}
    assert "var_events" not in form.to_dict()


def test_rename_variable_rewrites_bindings_and_undoes(form):
    form.find_by_name("ent_name").props["textvariable"] = "name"
    form.var_events = {"name": EventBinding("on_name_changed")}
    stack = UndoStack()
    stack.push(SetVariable(form, "name", Variable("user", "str", "x")))
    assert form.variable("user").default == "x"
    assert form.find_by_name("ent_name").props["textvariable"] == "user"
    assert list(form.var_events) == ["user"]
    stack.undo()
    assert form.variable("name").default == ""
    assert form.find_by_name("ent_name").props["textvariable"] == "name"
    assert list(form.var_events) == ["name"]


def test_set_variable_refusals(form):
    stack = UndoStack()
    with pytest.raises(ValueError, match="already exists"):
        stack.push(SetVariable(form, "name", Variable("freq_mhz", "str", "")))
    with pytest.raises(ValueError, match="cannot be tk"):
        stack.push(SetVariable(form, "name", Variable("name", "list", [], tk=True)))


def test_app_variable_commands(tmp_path):
    folder = echo_project(tmp_path / "p")
    project, form = folder.project, folder.forms["main"]
    stack = UndoStack()
    stack.push(AddVariable(form, Variable("theme", "str", "light"), project=project))
    assert [v.name for v in project.app_variables] == ["count", "history", "theme"]
    stack.push(SetVariable(form, "count", Variable("clicks", "int", 0), project=project, forms=[form]))
    assert form.find_by_name("lbl_count").props["textvariable"] == "clicks"
    stack.push(RemoveVariable(form, "theme", project=project))
    stack.push(SetVarHandler(form, "clicks", "on_clicks_changed"))
    assert form.var_events["clicks"].handler == "on_clicks_changed"
    while stack.can_undo():
        stack.undo()
    assert [v.name for v in project.app_variables] == ["count", "history"]
    assert form.find_by_name("lbl_count").props["textvariable"] == "count"
    assert "clicks" not in form.var_events


def test_validation_shadowing_and_unknown_var_event(tmp_path):
    folder = echo_project(tmp_path / "p")
    form = folder.forms["main"]
    form.variables.append(Variable("count", "int", 1))
    form.var_events["ghost"] = EventBinding("on_ghost_changed")
    codes = {p.code for p in validate_project(folder.project, folder.forms)}
    assert {"var-shadows-app", "var-event-unknown"} <= codes


# ------------------------------------------------------------------ codegen


def test_codegen_binds_app_variables_and_traces_changes(tmp_path):
    folder = echo_project(tmp_path / "p")
    out = generate_ui(folder.project, folder.forms["main"], REG, source="forms/main.form.json")
    assert out.problems == []
    text = out.text
    assert "from echo.ui._tks_app import AppState" in text
    assert "self.app = app if app is not None else AppState.of(master)" in text
    assert "textvariable=self.app.var_count" in text
    assert 'self._tks_trace(self.var_name, self._tks_dispatch("$name", "changed"))' in text
    assert '("$name", "changed"): "on_name_changed"' in text
    assert '_tks_form = "main"' in text
    stubs = {s.name: s for s in form_stubs(folder.forms["main"], REG)}
    assert stubs["on_name_changed"].params == ()
    assert "changes to variable name" in stubs["on_name_changed"].doc


def test_plain_variable_changes_cannot_be_traced(tmp_path):
    folder = echo_project(tmp_path / "p")
    folder.forms["main"].var_events["history"] = EventBinding("on_history_changed")
    out = generate_ui(folder.project, folder.forms["main"], REG, source="forms/main.form.json")
    assert [p.code for p in out.problems] == ["codegen-variable-plain"]
    assert "on_history_changed" not in out.text


def test_app_state_source():
    from tkstudio.model import Project

    project = Project(
        "Demo", "demo", app_variables=[Variable("n", "int", 3), Variable("d", "dict", {"a": 1}, tk=False)]
    )
    text = app_state_source(project)
    compile(text, "_tks_app.py", "exec")
    assert "class AppState(AppStateBase):" in text
    assert "self.var_n = tk.IntVar(master=master, value=3)" in text
    assert 'self.var_d = {"a": 1}' in text
    empty = app_state_source(Project("Demo", "demo"))
    assert "        pass" in empty


# ------------------------------------------------------------------ real tk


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


def _import(folder: ProjectFolder, module: str):
    src = str(folder.root / "src")
    sys.path.insert(0, src)
    try:
        return importlib.import_module(f"{folder.project.package}.{module}")
    finally:
        sys.path.remove(src)


def _forget(package: str) -> None:
    for name in [n for n in sys.modules if n == package or n.startswith(package + ".")]:
        del sys.modules[name]


def test_entry_label_echo_without_code(tmp_path, tk_root):
    """M6 done-when: typing in the entry shows in the label, with no user code."""
    import tkinter

    folder = echo_project(tmp_path / "p", "echo_tk")
    generate_project(folder, REG)
    try:
        logic = _import(folder, "logic.main")
        calls = []
        logic.MainForm.on_name_changed = lambda self: calls.append(self.var_name.get())
        top = tkinter.Toplevel(tk_root)
        form = logic.MainForm(top)
        top.update()
        assert form.lbl_echo.cget("text") == "hello"
        form.ent_name.delete(0, "end")
        form.ent_name.insert(0, "typed")
        top.update()
        assert form.lbl_echo.cget("text") == "typed"
        assert calls[-1] == "typed"
        # App variables are shared by every form on the same Tk.
        other = logic.MainForm(tkinter.Toplevel(tk_root))
        assert other.app is form.app
        form.app.var_count.set(5)
        assert other.lbl_count.cget("text") == "5"
        assert form.app.var_history == []
        # Closing a form removes its traces.
        other_calls = len(calls)
        other.master.destroy()
        form.var_name.set("again")
        assert len(calls) == other_calls + 1
        top.destroy()
    finally:
        _forget("echo_tk")


def test_varwatch_reports_values(tk_root):
    import tkinter

    from tkstudio_runtime.varwatch import VarWatch, describe_value

    sent = []

    class App:
        def __init__(self):
            self.var_count = tkinter.IntVar(master=tk_root, value=1)

    class FormLike:
        _tks_form = "main"

        def __init__(self, app):
            self.app = app
            self.var_name = tkinter.StringVar(master=tk_root, value="a")
            self.var_items = [1]

    app = App()
    watch = VarWatch(lambda kind, **f: sent.append((kind, f)))
    form = FormLike(app)
    watch.add_form(form)
    second = FormLike(app)
    second._tks_form = "other"
    watch.add_form(second)  # the app state is watched once
    values = {(f["scope"], f["form"], f["name"]): f["value"] for _k, f in sent}
    assert values[("form", "main", "name")] == "'a'"
    assert values[("app", "", "count")] == "1"
    assert values[("form", "main", "items")] == "[1]"
    assert sum(1 for _k, f in sent if f["scope"] == "app") == 1
    sent.clear()
    form.var_name.set("b")
    assert sent == [("var.changed", {"name": "name", "value": "'b'", "form": "main", "scope": "form"})]
    sent.clear()
    form.var_items.append(2)
    watch.poll()
    assert sent[0][1]["value"] == "[1, 2]"
    # An IntVar holding text is shown, not an exception.
    sent.clear()
    app.var_count._tk.call("set", app.var_count._name, "oops")
    assert "invalid" in sent[-1][1]["value"]
    assert describe_value("x" * 500).endswith("…")
