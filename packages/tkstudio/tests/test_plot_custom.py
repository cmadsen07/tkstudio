"""M8: the Plot widget (vendored only when used) and custom widget descriptors."""

from __future__ import annotations

import importlib
import json
import os
import sys
from pathlib import Path

import pytest

from tkstudio.codegen import generate_project
from tkstudio.codegen.project import analyze_project, sync_vendored
from tkstudio.export.flatten import flatten
from tkstudio.imports import refresh
from tkstudio.model import GridCell, ProjectFolder, WidgetNode
from tkstudio.widgets import builtin_registry
from tkstudio.widgets.custom import folder_registry, parse_descriptor, project_registry
from tkstudio.widgets.sizes import natural_size

LED_PY = '''"""A round on/off light."""

import tkinter as tk


class Led(tk.Canvas):
    def __init__(self, master=None, *, color="#20c020", on=True, size=24, **kw):
        super().__init__(master, width=size, height=size, highlightthickness=0, **kw)
        self.color = color
        self.dot = self.create_oval(2, 2, size - 2, size - 2)
        self.set(on)

    def set(self, on):
        self.on = bool(on)
        self.itemconfigure(self.dot, fill=self.color if self.on else "#404040")
'''

LED_JSON = {
    "schema": 1,
    "class": "led:Led",
    "display": "LED",
    "prefix": "led",
    "size": [24, 24],
    "doc": "A round on/off light",
    "properties": [
        {"name": "color", "type": "color", "default": "#20c020"},
        {"name": "on", "type": "bool", "default": True, "group": "Behaviour"},
        {"name": "size", "type": "int", "default": 24, "min": 8},
    ],
    "events": [{"name": "<Button-1>", "default": True}],
    "initial": {"color": "#ff0000"},
}


def plot_project(root: Path, package: str, *, plot: bool = True, led: bool = False) -> ProjectFolder:
    folder = ProjectFolder.create(root, "Plotter", package)
    form = folder.forms["main"]
    form.root.grid_def.ensure_size(2, 1)
    children = [WidgetNode("ttk.Button", "btn_draw", props={"text": "Draw"}, grid=GridCell(0, 0))]
    if plot:
        children.append(
            WidgetNode(
                "plot.Plot",
                "plot_main",
                props={"width": 400, "height": 240, "title": "Signal", "xlabel": "t", "grid": True, "rows": 1},
                grid=GridCell(1, 0, sticky="nsew"),
            )
        )
    if led:
        widgets = root / "widgets"
        widgets.mkdir(parents=True, exist_ok=True)
        (widgets / "led.py").write_text(LED_PY, encoding="utf-8")
        (widgets / "led.widget.json").write_text(json.dumps(LED_JSON), encoding="utf-8")
        folder.project.custom_widgets = ["widgets"]
        form.root.grid_def.ensure_size(3, 1)
        children.append(WidgetNode("custom.Led", "led_1", props={"color": "#ff0000"}, grid=GridCell(2, 0)))
    form.root.children = children
    folder.save()
    return folder


def _import(folder: ProjectFolder, module: str, extra: list[Path] = ()):
    paths = [str(folder.root / "src"), *map(str, extra)]
    sys.path[:0] = paths
    try:
        return importlib.import_module(f"{folder.project.package}.{module}")
    finally:
        for p in paths:
            sys.path.remove(p)


def _forget(*names: str) -> None:
    for name in [n for n in sys.modules if any(n == p or n.startswith(p + ".") for p in names)]:
        del sys.modules[name]


# ------------------------------------------------------------------ plot codegen


def test_plot_codegen_vendors_plot_module_only_when_used(tmp_path):
    folder = plot_project(tmp_path / "p", "plotgen")
    reg = builtin_registry()
    report = generate_project(folder, reg)
    ui_dir = folder.root / "src" / "plotgen" / "ui"
    plot_file = ui_dir / "_tks_plot.py"
    assert plot_file.is_file()
    assert 'matplotlib.use("TkAgg")' in plot_file.read_text(encoding="utf-8")
    ui = (ui_dir / "ui_main.py").read_text(encoding="utf-8")
    assert "from plotgen.ui._tks_plot import PlotWidget" in ui
    assert "self.plot_main = PlotWidget(" in ui and "width=400" in ui and 'title="Signal"' in ui
    # The support module every app gets never mentions matplotlib.
    assert "matplotlib" not in (ui_dir / "_tks_support.py").read_text(encoding="utf-8")
    assert not [p for p in report.problems if p.severity == "error"]

    # Remove the plot: the vendored module goes too, so the app no longer needs matplotlib.
    form = folder.forms["main"]
    form.root.children = [c for c in form.root.children if c.type != "plot.Plot"]
    assert sync_vendored(folder, reg) == ["src/plotgen/ui/_tks_plot.py"]
    assert not plot_file.exists()


def test_plot_requires_matplotlib_in_imports(tmp_path):
    folder = plot_project(tmp_path / "p", "plotreq")
    reg = builtin_registry()
    generate_project(folder, reg)
    lock = refresh(folder, reg).lock
    entry = lock.entry("matplotlib.backends.backend_tkagg")
    assert entry is not None and "design" in entry.source
    excludes = set(lock.all_excludes())
    assert "matplotlib.backends.backend_qtagg" in excludes and "PySide6" in excludes


def test_plot_natural_size():
    desc = builtin_registry().get("plot.Plot")
    assert natural_size(desc, {"width": 300, "height": 200}) == (300, 200)
    assert natural_size(desc, {"width": 300, "height": 200, "toolbar": True}) == (300, 236)


def test_plot_widget_draws(tmp_path):
    pytest.importorskip("matplotlib")
    tkinter = pytest.importorskip("tkinter")
    try:
        root = tkinter.Tk()
    except tkinter.TclError as exc:
        pytest.skip(f"no display for Tk: {exc}")
    folder = plot_project(tmp_path / "p", "plotrun")
    generate_project(folder, builtin_registry())
    try:
        logic = _import(folder, "logic.main")
        form = logic.MainForm(root)
        plot = form.plot_main
        assert len(plot.axes) == 1 and plot.ax.get_title() == "Signal" and plot.ax.get_xlabel() == "t"
        plot.ax.plot([0, 1, 2], [0, 1, 4])
        plot.redraw()
        root.update()
        assert len(plot.ax.lines) == 1
        plot.clear()
        assert not plot.ax.lines and plot.ax.get_title() == "Signal"
        two = plot.__class__(root, rows=2, cols=2, title="Grid", logy=True, toolbar=True)
        assert len(two.axes) == 4 and two.axes[3].get_yscale() == "log" and two.toolbar is not None
        two.destroy()
    finally:
        root.destroy()
        _forget("plotrun")


# ------------------------------------------------------------------ custom widgets


def test_parse_descriptor_and_errors():
    desc = parse_descriptor(LED_JSON)
    assert desc.type_id == "custom.Led" and desc.category == "Custom" and desc.module == "led"
    assert desc.prop("size").minimum == 8 and desc.default_event.name == "<Button-1>"
    assert desc.initial == {"color": "#ff0000"} and desc.size_hint == (24, 24)
    for bad, words in (
        ({}, "module:Class"),
        ({"class": "led"}, "module:Class"),
        ({"class": "tkinter:Button"}, "reserved"),
        ({"class": "led:Led", "type": "ttk.Led"}, "custom.Name"),
        ({"class": "led:Led", "container": "pages"}, "container"),
        ({"class": "led:Led", "properties": [{"name": "bad name"}]}, "identifier"),
        ({"class": "led:Led", "properties": [{"name": "x", "type": "nope"}]}, "unknown property type"),
    ):
        with pytest.raises(ValueError, match=words):
            parse_descriptor(bad)


def test_custom_widget_registry_codegen_and_problems(tmp_path):
    folder = plot_project(tmp_path / "p", "ledapp", plot=False, led=True)
    (folder.root / "widgets" / "broken.widget.json").write_text("{not json", encoding="utf-8")
    (folder.root / "widgets" / "ghost.widget.json").write_text(json.dumps({"class": "ghost:Ghost"}), encoding="utf-8")
    reg = folder_registry(folder)
    assert reg.known("custom.Led") and reg.known("custom.Ghost")
    assert [d.type_id for d in reg.by_category()["Custom"]] == ["custom.Ghost", "custom.Led"]
    files = {f for f, _ in reg.problems}
    assert files == {"widgets/broken.widget.json", "widgets/ghost.widget.json"}
    assert any("ghost" in m for _, m in reg.problems)

    report = generate_project(folder, reg)
    ui = (folder.root / "src" / "ledapp" / "ui" / "ui_main.py").read_text(encoding="utf-8")
    assert "import led" in ui and "self.led_1 = led.Led(" in ui and 'color="#ff0000"' in ui
    assert not (folder.root / "src" / "ledapp" / "ui" / "_tks_plot.py").exists()
    assert not [p for p in report.problems if p.code == "codegen-unknown-type"]
    codes = [p.code for p in analyze_project(folder, reg)]
    assert codes.count("custom-widget") == 2

    # Without the descriptor the widget is an unknown type with a warning, but the form still loads.
    bare, _ = project_registry(folder.root, [])
    assert not bare.known("custom.Led")
    assert bare.get("custom.Led").category == "Custom"


def test_custom_widget_runs_and_exports(tmp_path):
    tkinter = pytest.importorskip("tkinter")
    folder = plot_project(tmp_path / "p", "ledrun", plot=False, led=True)
    reg = folder_registry(folder)
    generate_project(folder, reg)
    flat = flatten(folder, tmp_path / "build", reg)
    assert (flat.src / "led.py").is_file()
    try:
        root = tkinter.Tk()
    except tkinter.TclError as exc:
        pytest.skip(f"no display for Tk: {exc}")
    try:
        logic = _import(folder, "logic.main", [folder.root / "widgets"])
        form = logic.MainForm(root)
        assert form.led_1.color == "#ff0000" and form.led_1.on
    finally:
        root.destroy()
        _forget("ledrun", "led")


def test_runtime_puts_custom_widget_folders_on_the_path(tmp_path):
    from tkstudio_runtime.project import load_project

    folder = plot_project(tmp_path / "p", "ledpath", plot=False, led=True)
    info = load_project(folder.root)
    assert info.import_paths == [info.src, (folder.root / "widgets").resolve()]


# ------------------------------------------------------------------ real export (slow)


@pytest.mark.skipif(not os.environ.get("TKSTUDIO_EXPORT_TEST"), reason="set TKSTUDIO_EXPORT_TEST=1 for a real build")
def test_real_export_plot_app_has_no_qt_backends(tmp_path):
    """M8 done-when: an RF-style plot app exports with no Qt backends in the bundle."""
    pytest.importorskip("matplotlib")
    from tkstudio.export import ExportOptions, export_project, host_target
    from tkstudio.export.pipeline import build_dir

    folder = plot_project(tmp_path / "p", "rfplot")
    result = export_project(folder, builtin_registry(), ExportOptions(target=host_target(), mode="onedir"), print)
    assert result.ok, result.problems
    assert result.smoke is True
    work = build_dir(folder.root, host_target()) / "work"
    # PYZ-00.toc lists the Python modules in the bundle, one "('name'," entry each. (The Analysis
    # toc also lists the excludes, so only entries count.)
    pyz = next(work.rglob("PYZ-00.toc")).read_text(encoding="utf-8", errors="replace")
    assert "('matplotlib.backends.backend_tkagg'," in pyz
    for name in ("matplotlib.backends.backend_qtagg", "matplotlib.backends.backend_qt5agg", "PySide6", "PyQt5"):
        assert f"('{name}" not in pyz, f"{name} is in the bundle"
    internal = result.output.parent
    assert not [p for p in internal.rglob("*") if p.name in ("PySide6", "PyQt5", "PyQt6")]


# ------------------------------------------------------------------ designer (offscreen Qt)


def test_designer_plot_and_custom_widgets(window, qapp, tmp_path):
    pytest.importorskip("PySide6.QtWidgets")
    from PySide6.QtGui import QImage, QPainter

    root = window.project.folder.root
    widgets = root / "mywidgets"
    widgets.mkdir()
    (widgets / "led.py").write_text(LED_PY, encoding="utf-8")
    (widgets / "led.widget.json").write_text(json.dumps(LED_JSON), encoding="utf-8")
    assert window.add_custom_widget_folder(str(widgets))
    assert window.project.folder.project.custom_widgets == ["mywidgets"]
    assert window.project.is_dirty()
    palette_types = {d.type_id for d in window.palette.registry.by_category()["Custom"]}
    assert palette_types == {"custom.Led"}

    led = window.add_from_palette("custom.Led")
    plot = window.add_from_palette("plot.Plot")
    assert led.props.get("color") == "#ff0000" and plot.name.startswith("plot")
    # The canvas paints both without errors.
    view = window.views[window.current.form_id]
    image = QImage(800, 700, QImage.Format.Format_ARGB32)
    painter = QPainter(image)
    view.scene().render(painter) if hasattr(view, "scene") and view.scene() else view.render(painter)
    painter.end()
    assert window.save()
    ui_dir = root / "src" / window.project.folder.project.package / "ui"
    assert (ui_dir / "_tks_plot.py").is_file()

    # A broken descriptor shows up in Problems after a reload.
    (widgets / "bad.widget.json").write_text("[]", encoding="utf-8")
    assert window.reload_custom_widgets() == 1
    window.update_problems()
    assert any(p.code == "custom-widget" for p in window.problems.problems)
