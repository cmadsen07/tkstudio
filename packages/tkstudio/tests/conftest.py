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
