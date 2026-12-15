from __future__ import annotations

import pytest

from tkstudio.model import Form, GridCell, GridDef, TrackDef, Variable, WidgetNode


@pytest.fixture
def form() -> Form:
    """A small form: root grid 2x2 with a label, an entry and a button frame."""
    f = Form.new("main", "MainForm", title="Demo")
    f.root.grid_def = GridDef(rows=[TrackDef(), TrackDef(weight=1)], cols=[TrackDef(), TrackDef(weight=1)])
    f.root.children = [
        WidgetNode(type="ttk.Label", name="lbl_name", props={"text": "Name"}, grid=GridCell(0, 0, sticky="w")),
        WidgetNode(type="ttk.Entry", name="ent_name", grid=GridCell(0, 1, sticky="ew", padx=(4, 0))),
        WidgetNode(
            type="ttk.Frame",
            name="frm_buttons",
            grid=GridCell(1, 0, columnspan=2, sticky="se"),
            grid_def=GridDef(rows=[TrackDef()], cols=[TrackDef(), TrackDef()]),
            children=[
                WidgetNode(type="ttk.Button", name="btn_ok", props={"text": "OK"}, grid=GridCell(0, 0)),
                WidgetNode(type="ttk.Button", name="btn_cancel", props={"text": "Cancel"}, grid=GridCell(0, 1)),
            ],
        ),
    ]
    f.variables = [Variable("name", "str", ""), Variable("freq_mhz", "float", 2400.0)]
    return f


# --------------------------------------------------------------------- Qt


@pytest.fixture(scope="session")
def qapp():
    """A QApplication on the offscreen platform (skips when PySide6 is missing)."""
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    qt_widgets = pytest.importorskip("PySide6.QtWidgets")
    app = qt_widgets.QApplication.instance() or qt_widgets.QApplication([])
    yield app
    # Clipboard data still owned at interpreter exit crashes Qt's offscreen platform.
    app.clipboard().clear()
    app.processEvents()


@pytest.fixture
def window(qapp, tmp_path):
    """A designer window with a fresh project loaded."""
    from PySide6.QtCore import QSettings

    from tkstudio.qt.main_window import MainWindow
    from tkstudio.qt.session import ProjectSession

    settings = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    win = MainWindow(settings)
    win.resize(1400, 900)
    win.show()
    win.load_project(ProjectSession.create(tmp_path / "proj", "Demo"))
    qapp.processEvents()
    yield win
    win.project._settings_dirty = False
    for fs in win.project.forms.values():
        fs.stack.set_clean()
    win.close()
    win.deleteLater()
    qapp.processEvents()


# ----------------------------------------------------------------- codegen


def make_rich_project(root, package: str = "richdemo"):
    """A saved project whose main form uses most codegen features.

    Variables (tk and plain), a notebook with two pages, scrolled Listbox and
    Treeview, a disabled button, command/bind/changed events, form events and
    a menubar with a handler and a check entry.
    """
    from tkstudio.model import MenuItem, ProjectFolder
    from tkstudio.model.form import EventBinding

    folder = ProjectFolder.create(root, "Rich Demo", package)
    f = folder.forms["main"]
    f.root.grid_def = GridDef(
        rows=[TrackDef(), TrackDef(weight=1), TrackDef()], cols=[TrackDef(), TrackDef(weight=1, uniform="a")]
    )
    f.variables = [
        Variable("name", "str", "world"),
        Variable("freq", "float", 2400.0),
        Variable("agree", "bool", False),
        Variable("items", "list", [1, 2], tk=False),
    ]
    pages = [
        WidgetNode(
            type="ttk.Frame",
            name=f"page_{i}",
            grid=GridCell(0, i),
            grid_def=GridDef(rows=[TrackDef(weight=1)], cols=[TrackDef(weight=1)]),
            props={"page": {"text": title}},
        )
        for i, title in enumerate(["General", "Advanced"])
    ]
    pages[0].children = [
        WidgetNode(
            type="tk.Listbox",
            name="lst_items",
            props={"scroll": "both", "height": 5},
            grid=GridCell(0, 0, sticky="nsew"),
            events={"<<ListboxSelect>>": EventBinding("on_lst_items_listboxselect")},
        )
    ]
    pages[1].children = [
        WidgetNode(
            type="ttk.Treeview",
            name="tree",
            props={"columns": ["a", "b"], "show": "headings", "scroll": "y"},
            grid=GridCell(0, 0, sticky="nsew"),
        )
    ]
    f.root.children = [
        WidgetNode(
            type="ttk.Label", name="lbl_name", props={"text": "Name"}, grid=GridCell(0, 0, sticky="w", padx=(4, 0))
        ),
        WidgetNode(
            type="ttk.Entry",
            name="ent_name",
            props={"textvariable": "name"},
            grid=GridCell(0, 1, sticky="ew", padx=4, pady=4),
            events={"<Return>": EventBinding("on_ent_name_return"), "changed": EventBinding("on_ent_name_changed")},
        ),
        WidgetNode(
            type="ttk.Notebook",
            name="nb",
            grid=GridCell(1, 0, columnspan=2, sticky="nsew"),
            grid_def=GridDef(rows=[TrackDef()], cols=[TrackDef(), TrackDef()]),
            children=pages,
        ),
        WidgetNode(
            type="ttk.Frame",
            name="frm_buttons",
            grid=GridCell(2, 0, columnspan=2, sticky="e"),
            grid_def=GridDef(rows=[TrackDef()], cols=[TrackDef(), TrackDef(), TrackDef()]),
            children=[
                WidgetNode(
                    type="ttk.Button",
                    name="btn_ok",
                    props={"text": "OK", "state": "disabled"},
                    grid=GridCell(0, 0),
                    events={"command": EventBinding("on_btn_ok_command")},
                ),
                WidgetNode(
                    type="ttk.Checkbutton",
                    name="chk_agree",
                    props={"text": "Agree", "variable": "agree"},
                    grid=GridCell(0, 1),
                    events={"command": EventBinding("on_chk_agree_command")},
                ),
                WidgetNode(
                    type="ttk.Scale",
                    name="scl",
                    props={"variable": "freq", "to": 5000.0},
                    grid=GridCell(0, 2),
                    events={"command": EventBinding("on_scl_command")},
                ),
            ],
        ),
    ]
    f.root.events = {"opened": EventBinding("on_form_opened"), "closing": EventBinding("on_form_closing")}
    f.menubar = [
        MenuItem(
            "cascade",
            "File",
            children=[
                MenuItem("command", "Open", accelerator="Ctrl+O", handler="on_open"),
                MenuItem("separator"),
                MenuItem("checkbutton", "Agree", variable="agree"),
            ],
        )
    ]
    folder.save()
    return folder


@pytest.fixture
def rich(tmp_path):
    return make_rich_project(tmp_path / "rich")


@pytest.fixture
def make_rich():
    """The :func:`make_rich_project` factory, for tests that need their own package name."""
    return make_rich_project
