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
