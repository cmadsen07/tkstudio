"""Generated apps against real tkinter: build, route events, and run with ``python -m``.

Skipped when tkinter or a display is unavailable.
"""

from __future__ import annotations

import importlib
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tkstudio.codegen import generate_project
from tkstudio.design import ops
from tkstudio.design.layout import DropTarget
from tkstudio.model import ProjectFolder
from tkstudio.model.commands import UndoStack
from tkstudio.model.form import EventBinding
from tkstudio.widgets import BUILTIN_DESCRIPTORS, builtin_registry

tkinter = pytest.importorskip("tkinter")

REG = builtin_registry()


@pytest.fixture(scope="module")
def tk_root():
    try:
        r = tkinter.Tk()
    except tkinter.TclError as exc:
        pytest.skip(f"no display for Tk: {exc}")
    r.withdraw()
    yield r
    r.destroy()


@pytest.fixture
def import_project():
    """Import modules from generated projects; forget them afterwards."""
    added: list[str] = []
    packages: list[str] = []

    def load(folder: ProjectFolder, module: str):
        src = str(folder.root / "src")
        if src not in sys.path:
            sys.path.insert(0, src)
            added.append(src)
        packages.append(folder.project.package)
        return importlib.import_module(f"{folder.project.package}.{module}")

    yield load
    for src in added:
        sys.path.remove(src)
    for name in list(sys.modules):
        if any(name == p or name.startswith(p + ".") for p in packages):
            del sys.modules[name]


def test_rich_app_builds_and_routes_events(tmp_path, tk_root, import_project, make_rich):
    folder = make_rich(tmp_path / "rich", "richtk")
    generate_project(folder, REG)
    logic = import_project(folder, "logic.main")
    calls: list[tuple] = []

    class Recorded(logic.MainForm):
        pass

    for handler in folder.forms["main"].handlers():

        def record(self, *args, _name=handler):
            calls.append((_name, *args))
            return False if _name == "on_form_closing" else None

        setattr(Recorded, handler, record)

    top = tkinter.Toplevel(tk_root)
    form = Recorded(top)
    top.update()
    assert ("on_form_opened",) in calls
    assert top.title() == "Rich Demo"
    assert form.ent_name.get() == "world"
    assert str(form.btn_ok.cget("state")) == "disabled"
    assert [form.nb.tab(t, "text") for t in form.nb.tabs()] == ["General", "Advanced"]
    assert form.lst_items.master is form._tks_frame_lst_items
    assert form.tree.heading("a", "text") == "a"
    assert form.var_items == [1, 2]

    calls.clear()
    form.chk_agree.invoke()
    assert form.var_agree.get() is True
    assert calls == [("on_chk_agree_command",)]

    calls.clear()
    form.var_name.set("there")
    assert calls == [("on_ent_name_changed",)]

    calls.clear()
    assert form.ent_name.bind("<Return>")  # key events need focus, so only check the binding here
    form.lst_items.event_generate("<<ListboxSelect>>")
    top.update()
    assert [c[0] for c in calls] == ["on_lst_items_listboxselect"]
    assert isinstance(calls[0][1], tkinter.Event)

    calls.clear()
    menu = top.nametowidget(top["menu"])
    file_menu = top.nametowidget(menu.entrycget(0, "menu"))
    file_menu.invoke(0)
    assert calls == [("on_open",)]

    # A closing handler that returns False keeps the window open.
    calls.clear()
    form._tks_close()
    assert calls == [("on_form_closing",)] and top.winfo_exists()

    # A handler that is mapped but missing fails with a clear message.
    form._tks_handlers = {("scl", "command"): "on_nothing"}
    with pytest.raises(AttributeError, match="on_nothing is not defined"):
        form._tks_dispatch("scl", "command")("1.0")
    top.destroy()


def test_every_builtin_widget_builds(tmp_path, tk_root, import_project):
    """All built-ins in one form, each with its initial props and default event bound."""
    folder = ProjectFolder.create(tmp_path / "all", "All Widgets", "allwidgets")
    form = folder.forms["main"]
    stack = UndoStack()
    for i, desc in enumerate(BUILTIN_DESCRIPTORS):
        node = ops.drop_new(stack, form, REG, desc.type_id, form.root.uid, DropTarget("cell", i // 4, i % 4))
        ev = desc.default_event
        if ev is not None and ev.kind != "changed":
            node.events[ev.name] = EventBinding(f"on_{node.name}_default")
    folder.save()
    report = generate_project(folder, REG)
    assert report.problems == []
    logic = import_project(folder, "logic.main")
    top = tkinter.Toplevel(tk_root)
    built = logic.MainForm(top)
    top.update()
    for node in form.widgets():
        assert getattr(built, node.name).winfo_exists(), node.name
    top.destroy()


def test_python_m_runs_the_app(rich):
    """M2's acceptance check: the generated app runs with ``python -m <package>``."""
    generate_project(rich, REG)
    env = {**os.environ, "TKSTUDIO_SMOKE": "1"}
    env.pop("PYTHONPATH", None)
    proc = subprocess.run(
        [sys.executable, "-m", "richdemo"],
        cwd=rich.root / "src",
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    if "couldn't connect to display" in proc.stderr or "no display" in proc.stderr.lower():
        pytest.skip("no display for Tk")
    assert proc.returncode == 0, proc.stderr
    assert proc.stderr == ""


def test_resource_path_finds_the_project_root(rich, import_project):
    generate_project(rich, REG)
    support = import_project(rich, "ui._tks_support")
    os.environ.pop("TKSTUDIO_PROJECT_ROOT", None)
    assert Path(support.resource_path("assets/logo.png")) == rich.root.resolve() / "assets" / "logo.png"
