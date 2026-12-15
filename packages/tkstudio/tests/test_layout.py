import pytest

from tkstudio.design.layout import DropTarget, GridGeometry, LayoutEngine, Rect, solve_tracks
from tkstudio.model import Form, GridCell, GridDef, TrackDef, WidgetNode
from tkstudio.widgets import builtin_registry
from tkstudio.widgets.sizes import FixedMetrics

M = FixedMetrics(avg_char=10, line_height=10)


def engine(**kw):
    return LayoutEngine(builtin_registry(), M, **kw)


# ------------------------------------------------------------------ solver


def test_solve_natural_sizes_and_minsize():
    defs = [TrackDef(minsize=50), TrackDef(pad=4)]
    assert solve_tracks(defs, 2, [20, 30], [], None) == [50, 34]


def test_solve_extra_space_by_weight():
    defs = [TrackDef(weight=1), TrackDef(weight=3), TrackDef()]
    assert solve_tracks(defs, 3, [10, 10, 10], [], 70) == [20, 40, 10]


def test_solve_no_weight_leaves_space_unused():
    assert solve_tracks([TrackDef(), TrackDef()], 2, [10, 20], [], 100) == [10, 20]


def test_solve_shrinks_weighted_tracks_down_to_minsize():
    defs = [TrackDef(weight=1, minsize=30), TrackDef(weight=1)]
    sizes = solve_tracks(defs, 2, [50, 50], [], 60)
    assert sizes[0] == pytest.approx(30)
    assert sizes[1] == pytest.approx(30)


def test_solve_spans_distribute_to_weighted_or_equally():
    assert solve_tracks([TrackDef(), TrackDef()], 2, [10, 10], [(0, 2, 40)], None) == [20, 20]
    assert solve_tracks([TrackDef(), TrackDef(weight=1)], 2, [10, 10], [(0, 2, 40)], None) == [10, 30]


def test_solve_uniform_groups():
    defs = [TrackDef(uniform="a"), TrackDef(uniform="a", weight=2), TrackDef()]
    assert solve_tracks(defs, 3, [30, 10, 5], [], None) == [30, 60, 5]


def test_solve_ghost_only_for_empty_tracks():
    assert solve_tracks([TrackDef(), TrackDef()], 2, [10, 0], [], None, ghost=24, used={0}) == [10, 24]
    assert solve_tracks([TrackDef(minsize=5)], 1, [0], [], None, ghost=24) == [5]


# ------------------------------------------------------------------ geometry


def test_grid_hit_cells_inserts_and_append():
    geo = GridGeometry("g", Rect(0, 0, 200, 100), [0, 100, 200], [0, 50, 100], ghost=24)
    assert geo.hit(50, 25) == DropTarget("cell", 0, 0)
    assert geo.hit(150, 75) == DropTarget("cell", 1, 1)
    assert geo.hit(101, 25) == DropTarget("insert_col", 0, 1)
    assert geo.hit(50, 49) == DropTarget("insert_row", 1, 0)
    assert geo.hit(50, 30) == DropTarget("cell", 0, 0)
    assert geo.hit(2, 25) == DropTarget("insert_col", 0, 0)
    assert geo.hit(250, 25) == DropTarget("cell", 0, 2)
    assert geo.hit(196, 25) == DropTarget("insert_col", 0, 2)
    assert geo.cell_rect(0, 2) == Rect(200, 0, 24, 50)
    assert geo.cell_rect(0, 0, 2, 2) == Rect(0, 0, 200, 100)


def test_grid_hit_empty_grid():
    geo = GridGeometry("g", Rect(0, 0, 10, 10), [0], [0])
    assert geo.hit(5, 5) == DropTarget("cell", 0, 0)


# ------------------------------------------------------------------ layout


def _form(children, rows=None, cols=None, size=(300, 200)):
    f = Form.new("main")
    f.meta.size = size
    f.root.grid_def = GridDef(rows=rows or [], cols=cols or [])
    f.root.children = children
    return f


def test_layout_sticky_and_weights():
    lbl = WidgetNode("ttk.Label", "lbl", props={"text": "abcd"}, grid=GridCell(0, 0, sticky="w"))
    ent = WidgetNode("ttk.Entry", "ent", props={"width": 10}, grid=GridCell(0, 1, sticky="ew", padx=(5, 0)))
    form = _form([lbl, ent], rows=[TrackDef()], cols=[TrackDef(), TrackDef(weight=1)])
    out = engine(design=False).layout(form)
    lr, er = out.rects[lbl.uid], out.rects[ent.uid]
    assert lr.x == 0 and lr.w == 40
    assert er.x == pytest.approx(lr.w + 5)
    assert er.right == pytest.approx(300)
    geo = out.grids[form.root.uid]
    assert geo.col_edges[-1] == pytest.approx(300)


def test_layout_centered_without_sticky():
    btn = WidgetNode("ttk.Button", "btn", props={"text": "x"}, grid=GridCell(0, 0))
    form = _form([btn], rows=[TrackDef(weight=1)], cols=[TrackDef(weight=1)])
    out = engine().layout(form)
    r = out.rects[btn.uid]
    assert r.x + r.w / 2 == pytest.approx(150)
    assert r.y + r.h / 2 == pytest.approx(100)


def test_layout_nested_frames_and_depth():
    inner = WidgetNode("ttk.Button", "btn", props={"text": "x"}, grid=GridCell(0, 0))
    frame = WidgetNode(
        "ttk.Frame",
        "frm",
        props={"padding": 10},
        grid=GridCell(0, 0, sticky="nsew"),
        grid_def=GridDef([TrackDef()], [TrackDef()]),
        children=[inner],
    )
    form = _form([frame], rows=[TrackDef(weight=1)], cols=[TrackDef(weight=1)])
    out = engine().layout(form)
    assert out.rects[frame.uid] == Rect(0, 0, 300, 200)
    assert out.content[frame.uid] == Rect(10, 10, 280, 180)
    assert out.depth[inner.uid] == 2
    assert out.parent[inner.uid] == frame.uid
    cx, cy = out.rects[inner.uid].x + 1, out.rects[inner.uid].y + 1
    assert out.widget_at(cx, cy) == inner.uid
    assert out.widget_at(cx, cy, exclude=[frame.uid]) == form.root.uid
    assert out.grid_at(cx, cy).uid == frame.uid
    assert out.grid_at(cx, cy, exclude=[frame.uid]).uid == form.root.uid
    assert out.is_descendant(inner.uid, form.root.uid)


def test_layout_design_mode_gives_empty_tracks_and_containers_size():
    frame = WidgetNode("ttk.Frame", "frm", grid=GridCell(0, 0), grid_def=GridDef([TrackDef()], [TrackDef()]))
    form = _form([frame], rows=[TrackDef(), TrackDef()], cols=[TrackDef()])
    design = engine().layout(form)
    real = engine(design=False).layout(form)
    assert design.rects[frame.uid].w == 64 and design.rects[frame.uid].h == 40
    assert real.rects[frame.uid].w == 0
    geo = design.grids[form.root.uid]
    assert geo.row_edges[2] - geo.row_edges[1] == 24


def test_layout_frame_width_height_when_empty():
    frame = WidgetNode(
        "ttk.Frame", "frm", props={"width": 120, "height": 30}, grid=GridCell(0, 0), grid_def=GridDef([], [])
    )
    out = engine().layout(_form([frame]))
    assert (out.rects[frame.uid].w, out.rects[frame.uid].h) == (120, 30)


def test_layout_notebook_pages_and_tabs():
    p1 = WidgetNode("ttk.Frame", "page_1", props={"page": {"text": "One"}}, grid=GridCell(0, 0), grid_def=GridDef())
    btn = WidgetNode("ttk.Button", "btn", props={"text": "x"}, grid=GridCell(0, 0))
    p2 = WidgetNode(
        "ttk.Frame", "page_2", props={"page": {"text": "Two"}}, grid=GridCell(0, 1), grid_def=GridDef(), children=[btn]
    )
    nb = WidgetNode("ttk.Notebook", "nb", grid=GridCell(0, 0, sticky="nsew"), grid_def=GridDef(), children=[p1, p2])
    form = _form([nb], rows=[TrackDef(weight=1)], cols=[TrackDef(weight=1)])
    out = engine().layout(form)
    assert out.active_pages[nb.uid] == p1.uid
    assert p1.uid in out.grids and p2.uid not in out.rects and btn.uid not in out.rects
    assert nb.uid not in out.grids  # the notebook itself is not a drop target
    tabs = out.tabs[nb.uid]
    assert [t[0] for t in tabs] == [p1.uid, p2.uid]
    tab2 = tabs[1][1]
    assert out.tab_at(tab2.x + 1, tab2.y + 1) == (nb.uid, p2.uid)
    out2 = engine().layout(form, active_pages={nb.uid: p2.uid})
    assert btn.uid in out2.rects and p1.uid not in out2.rects


def test_layout_panedwindow_splits_by_weight():
    p1 = WidgetNode("ttk.Frame", "a", props={"page": {"weight": 1}}, grid=GridCell(0, 0), grid_def=GridDef())
    p2 = WidgetNode("ttk.Frame", "b", props={"page": {"weight": 1}}, grid=GridCell(0, 1), grid_def=GridDef())
    pw = WidgetNode(
        "ttk.Panedwindow",
        "pw",
        props={"orient": "horizontal"},
        grid=GridCell(0, 0, sticky="nsew"),
        grid_def=GridDef(),
        children=[p1, p2],
    )
    form = _form([pw], rows=[TrackDef(weight=1)], cols=[TrackDef(weight=1)])
    out = engine().layout(form)
    a, b = out.rects[p1.uid], out.rects[p2.uid]
    assert a.w == pytest.approx(b.w)
    assert a.w + b.w + 5 == pytest.approx(300)
    assert len(out.sashes[pw.uid]) == 1


def test_layout_spanning_widget():
    wide = WidgetNode("ttk.Entry", "wide", props={"width": 30}, grid=GridCell(1, 0, columnspan=2, sticky="ew"))
    a = WidgetNode("ttk.Label", "a", props={"text": "a"}, grid=GridCell(0, 0))
    b = WidgetNode("ttk.Label", "b", props={"text": "b"}, grid=GridCell(0, 1))
    out = engine(design=False).layout(_form([a, b, wide]))
    geo = out.grids[next(iter(out.grids))]
    assert geo.col_edges[2] - geo.col_edges[0] == pytest.approx(30 * 10 + 8)
    assert out.rects[wide.uid].w == pytest.approx(308)


def test_layout_unknown_widget_type_is_a_box():
    w = WidgetNode("custom.Gauge", "g", grid=GridCell(0, 0))
    out = engine().layout(_form([w]))
    assert (out.rects[w.uid].w, out.rects[w.uid].h) == (80, 24)


def test_core_layers_are_qt_and_tk_free():
    import subprocess
    import sys

    code = (
        "import sys, tkstudio.model, tkstudio.widgets, tkstudio.design, tkstudio.design.ops;"
        "bad = [m for m in sys.modules if m.split('.')[0] in ('PySide6', 'tkinter', '_tkinter')];"
        "print(bad); sys.exit(1 if bad else 0)"
    )
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
