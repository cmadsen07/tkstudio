import copy

import pytest

from tkstudio.design import ops
from tkstudio.design.layout import DropTarget
from tkstudio.model import Form, GridCell, MenuItem, TrackDef, validate_form
from tkstudio.model.commands import CommandError, SetMenubar, UndoStack
from tkstudio.widgets import builtin_registry

REG = builtin_registry()


def cell(r, c):
    return DropTarget("cell", r, c)


@pytest.fixture
def stack():
    return UndoStack()


@pytest.fixture
def empty():
    return Form.new("main")


def snap(form):
    return copy.deepcopy(form.to_dict())


def test_create_widget_names_and_initial_props(empty):
    a = ops.create_widget(empty, REG, "ttk.Button")
    assert a.name == "btn_1" and a.props == {"text": "Button"} and a.grid is None
    frame = ops.create_widget(empty, REG, "ttk.Frame")
    assert frame.grid_def is not None and len(frame.grid_def.rows) == 1
    nb = ops.create_widget(empty, REG, "ttk.Notebook")
    assert [p.props["page"]["text"] for p in nb.children] == ["Tab 1", "Tab 2"]
    assert [p.grid.column for p in nb.children] == [0, 1]
    pw = ops.create_widget(empty, REG, "ttk.Panedwindow")
    assert pw.children[0].props["page"] == {"weight": 1}


def test_drop_new_grows_grid_and_is_one_undo_step(stack, empty):
    before = snap(empty)
    btn = ops.drop_new(stack, empty, REG, "ttk.Button", empty.root.uid, cell(2, 3))
    assert btn.grid.row == 2 and btn.grid.column == 3
    assert len(empty.root.grid_def.rows) == 3 and len(empty.root.grid_def.cols) == 4
    assert len(stack) == 1 and stack.undo_text() == "Add btn_1"
    stack.undo()
    assert snap(empty) == before
    stack.redo()
    assert empty.find(btn.uid) is btn
    assert validate_form(empty) == []


def test_drop_on_occupied_cell_is_refused_and_leaves_form_untouched(stack, empty):
    ops.drop_new(stack, empty, REG, "ttk.Label", empty.root.uid, cell(0, 0))
    before = snap(empty)
    with pytest.raises(CommandError):
        ops.drop_new(stack, empty, REG, "ttk.Entry", empty.root.uid, cell(0, 0))
    assert snap(empty) == before and len(stack) == 1


def test_drop_on_insert_bar_shifts_widgets(stack, empty):
    a = ops.drop_new(stack, empty, REG, "ttk.Label", empty.root.uid, cell(0, 0))
    b = ops.drop_new(stack, empty, REG, "ttk.Label", empty.root.uid, cell(0, 1))
    c = ops.drop_new(stack, empty, REG, "ttk.Entry", empty.root.uid, DropTarget("insert_col", 0, 1))
    assert (a.grid.column, c.grid.column, b.grid.column) == (0, 1, 2)
    d = ops.drop_new(stack, empty, REG, "ttk.Entry", empty.root.uid, DropTarget("insert_row", 0, 0))
    assert d.grid.row == 0 and a.grid.row == 1
    stack.undo()
    assert a.grid.row == 0


def test_drop_onto_page_container_itself_is_refused(stack, empty):
    nb = ops.drop_new(stack, empty, REG, "ttk.Notebook", empty.root.uid, cell(0, 0))
    with pytest.raises(CommandError):
        ops.drop_new(stack, empty, REG, "ttk.Label", nb.uid, cell(0, 0))
    btn = ops.drop_new(stack, empty, REG, "ttk.Button", nb.children[1].uid, cell(0, 0))
    assert empty.parent_of(btn.uid) is nb.children[1]
    assert validate_form(empty) == []


def test_move_within_container_and_reparent(stack, empty):
    lbl = ops.drop_new(stack, empty, REG, "ttk.Label", empty.root.uid, cell(0, 0))
    frm = ops.drop_new(stack, empty, REG, "ttk.Frame", empty.root.uid, cell(1, 0))
    ops.move_widget(stack, empty, REG, lbl.uid, empty.root.uid, cell(0, 2))
    assert (lbl.grid.row, lbl.grid.column) == (0, 2)
    ops.move_widget(stack, empty, REG, lbl.uid, frm.uid, cell(0, 0))
    assert empty.parent_of(lbl.uid) is frm
    with pytest.raises(CommandError):
        ops.move_widget(stack, empty, REG, frm.uid, frm.uid, cell(0, 1))
    with pytest.raises(CommandError):
        ops.move_widget(stack, empty, REG, lbl.uid, frm.uid, cell(0, 0))  # already there
    stack.undo()
    assert empty.parent_of(lbl.uid) is empty.root


def test_move_onto_occupied_refused_unless_swap(stack, empty):
    a = ops.drop_new(stack, empty, REG, "ttk.Label", empty.root.uid, cell(0, 0))
    b = ops.drop_new(stack, empty, REG, "ttk.Entry", empty.root.uid, cell(0, 1))
    with pytest.raises(CommandError):
        ops.move_widget(stack, empty, REG, a.uid, empty.root.uid, cell(0, 1))
    ops.move_widget(stack, empty, REG, a.uid, empty.root.uid, cell(0, 1), swap=True)
    assert (a.grid.column, b.grid.column) == (1, 0)
    stack.undo()
    assert (a.grid.column, b.grid.column) == (0, 1)


def test_swap_across_containers(stack, empty):
    a = ops.drop_new(stack, empty, REG, "ttk.Label", empty.root.uid, cell(0, 0))
    frm = ops.drop_new(stack, empty, REG, "ttk.Frame", empty.root.uid, cell(1, 0))
    b = ops.drop_new(stack, empty, REG, "ttk.Button", frm.uid, cell(0, 0))
    ops.move_widget(stack, empty, REG, a.uid, frm.uid, cell(0, 0), swap=True)
    assert empty.parent_of(a.uid) is frm and empty.parent_of(b.uid) is empty.root
    assert (b.grid.row, b.grid.column) == (0, 0)
    assert validate_form(empty) == []


def test_move_with_insert_shifting_the_moved_widget(stack, empty):
    a = ops.drop_new(stack, empty, REG, "ttk.Label", empty.root.uid, cell(0, 0))
    b = ops.drop_new(stack, empty, REG, "ttk.Label", empty.root.uid, cell(0, 1))
    ops.move_widget(stack, empty, REG, b.uid, empty.root.uid, DropTarget("insert_col", 0, 0))
    assert (b.grid.column, a.grid.column) == (0, 1)
    assert validate_form(empty) == []


def test_set_span_and_nudge(stack, empty):
    a = ops.drop_new(stack, empty, REG, "ttk.Entry", empty.root.uid, cell(0, 0))
    b = ops.drop_new(stack, empty, REG, "ttk.Label", empty.root.uid, cell(1, 1))
    ops.set_span(stack, empty, a.uid, 1, 3)
    assert a.grid.columnspan == 3 and len(empty.root.grid_def.cols) == 3
    with pytest.raises(CommandError):
        ops.set_span(stack, empty, a.uid, 2, 2)
    ops.nudge(stack, empty, b.uid, 1, 0)
    assert b.grid.row == 2
    with pytest.raises(CommandError):
        ops.nudge(stack, empty, b.uid, 0, -2)
    with pytest.raises(CommandError):
        ops.nudge(stack, empty, b.uid, -2, 0)  # row 0 is covered by a's span
    assert validate_form(empty) == []


def test_delete_skips_descendants(stack, empty):
    frm = ops.drop_new(stack, empty, REG, "ttk.Frame", empty.root.uid, cell(0, 0))
    btn = ops.drop_new(stack, empty, REG, "ttk.Button", frm.uid, cell(0, 0))
    assert ops.delete_widgets(stack, empty, [btn.uid, frm.uid, empty.root.uid]) == 1
    assert not empty.contains(btn.uid)
    stack.undo()
    assert empty.contains(btn.uid)
    assert ops.delete_widgets(stack, empty, [empty.root.uid]) == 0


def test_paste_gets_new_uids_names_and_no_events(stack, empty):
    btn = ops.drop_new(stack, empty, REG, "ttk.Button", empty.root.uid, cell(0, 0))
    from tkstudio.model.commands import SetEventHandler

    stack.push(SetEventHandler(empty, btn.uid, "command", "on_btn_1_command"))
    copies = ops.paste_nodes(stack, empty, REG, [btn], empty.root.uid)
    (dup,) = copies
    assert dup.uid != btn.uid and dup.name == "btn_2" and dup.events == {}
    assert dup.grid.row != btn.grid.row or dup.grid.column != btn.grid.column
    assert validate_form(empty) == []


def test_paste_keeps_relative_layout_when_it_fits(stack, empty):
    frm = ops.drop_new(stack, empty, REG, "ttk.Frame", empty.root.uid, cell(0, 0))
    a = ops.create_widget(empty, REG, "ttk.Label")
    a.grid = GridCell(0, 1)
    b = ops.create_widget(empty, REG, "ttk.Entry", taken={a.name})
    b.grid = GridCell(1, 1)
    pasted = ops.paste_nodes(stack, empty, REG, [a, b], frm.uid)
    assert [(n.grid.row, n.grid.column) for n in pasted] == [(0, 1), (1, 1)]


def test_container_for_paste(stack, empty):
    frm = ops.drop_new(stack, empty, REG, "ttk.Frame", empty.root.uid, cell(0, 0))
    btn = ops.drop_new(stack, empty, REG, "ttk.Button", frm.uid, cell(0, 0))
    nb = ops.drop_new(stack, empty, REG, "ttk.Notebook", empty.root.uid, cell(1, 0))
    assert ops.container_for_paste(empty, None, REG) is empty.root
    assert ops.container_for_paste(empty, frm.uid, REG) is frm
    assert ops.container_for_paste(empty, btn.uid, REG) is frm
    assert ops.container_for_paste(empty, nb.uid, REG) is empty.root
    assert ops.container_for_paste(empty, nb.children[0].uid, REG) is nb.children[0]


def test_reparent_and_reorder(stack, empty):
    a = ops.drop_new(stack, empty, REG, "ttk.Label", empty.root.uid, cell(0, 0))
    b = ops.drop_new(stack, empty, REG, "ttk.Label", empty.root.uid, cell(0, 1))
    frm = ops.drop_new(stack, empty, REG, "ttk.Frame", empty.root.uid, cell(1, 0))
    ops.reorder(stack, empty, b.uid, 0)
    assert empty.root.children[0] is b
    ops.reparent(stack, empty, REG, a.uid, frm.uid)
    assert empty.parent_of(a.uid) is frm and (a.grid.row, a.grid.column) == (0, 0)
    ops.reparent(stack, empty, REG, b.uid, frm.uid)
    assert (b.grid.row, b.grid.column) == (1, 0)
    assert validate_form(empty) == []


def test_sticky_align_distribute(stack, empty):
    a = ops.drop_new(stack, empty, REG, "ttk.Label", empty.root.uid, cell(0, 0))
    b = ops.drop_new(stack, empty, REG, "ttk.Label", empty.root.uid, cell(0, 1))
    ops.set_sticky(stack, empty, [a.uid, b.uid], "wens")
    assert a.grid.sticky == "nsew"
    ops.align(stack, empty, [a.uid], "left")
    assert a.grid.sticky == "nsw"
    ops.align(stack, empty, [a.uid], "vcenter")
    assert a.grid.sticky == "w"
    ops.align(stack, empty, [b.uid], "fill_x")
    assert b.grid.sticky == "nsew"
    with pytest.raises(CommandError):
        ops.align(stack, empty, [a.uid], "diagonal")
    ops.distribute(stack, empty, [a.uid, b.uid], "col")
    cols = empty.root.grid_def.cols
    assert cols[0].uniform == cols[1].uniform == "u1" and cols[0].weight == cols[1].weight >= 1


def test_track_weight_and_prune(stack, empty):
    a = ops.drop_new(stack, empty, REG, "ttk.Label", empty.root.uid, cell(0, 0))
    ops.drop_new(stack, empty, REG, "ttk.Label", empty.root.uid, cell(3, 3))
    stack.undo()
    assert len(empty.root.grid_def.rows) == 1  # undo removed the added tracks too
    ops.nudge(stack, empty, a.uid, 0, 2)
    ops.nudge(stack, empty, a.uid, 0, -2)
    assert len(empty.root.grid_def.cols) == 3
    ops.set_track_weight(stack, empty, empty.root.uid, "col", 1, 2)
    assert ops.prune_tracks(stack, empty, REG) == 1  # col 2 is plain; col 1 has a weight
    assert len(empty.root.grid_def.cols) == 2
    assert ops.prune_tracks(stack, empty, REG) == 0


def test_add_page(stack, empty):
    nb = ops.drop_new(stack, empty, REG, "ttk.Notebook", empty.root.uid, cell(0, 0))
    page = ops.add_page(stack, empty, REG, nb.uid)
    assert page.props["page"]["text"] == "Tab 3" and page.grid.column == 2
    with pytest.raises(CommandError):
        ops.add_page(stack, empty, REG, empty.root.uid)
    assert validate_form(empty) == []


def test_set_props_drops_defaults(stack, empty):
    ent = ops.drop_new(stack, empty, REG, "ttk.Entry", empty.root.uid, cell(0, 0))
    desc = REG.get("ttk.Entry")
    ops.set_props(stack, empty, ent.uid, {"width": 30, "show": "*"}, desc)
    assert ent.props == {"width": 30, "show": "*"}
    ops.set_props(stack, empty, ent.uid, {"width": 20, "show": None}, desc)
    assert ent.props == {}


def test_menubar_roundtrip_and_validation(stack, empty):
    file_menu = MenuItem(
        "cascade",
        "File",
        children=[
            MenuItem("command", "Open", accelerator="Ctrl+O", handler="on_open"),
            MenuItem("separator"),
            MenuItem("checkbutton", "Wrap", variable="wrap"),
            MenuItem("cascade", "Recent", children=[MenuItem("command", "a.txt")]),
        ],
    )
    stack.push(SetMenubar(empty, [file_menu]))
    assert empty.menubar[0].children[0].handler == "on_open"
    assert empty.handlers()["on_open"][0][1] == "command"
    data = empty.to_dict()
    assert "label" not in data["menubar"][0]["children"][1]
    again = Form.from_dict(data)
    assert again.to_dict() == data
    assert validate_form(again) == []
    stack.undo()
    assert empty.menubar == [] and "menubar" not in empty.to_dict()
    bad = Form.new("x")
    bad.menubar = [MenuItem("command", "", handler="1bad"), MenuItem("bogus", "B")]
    codes = {p.code for p in validate_form(bad)}
    assert {"menu-top", "menu-label", "handler-name", "menu-kind"} <= codes


def test_first_free_cell():
    f = Form.new("main")
    assert ops.first_free_cell(f.root) == (0, 0)
    f.root.grid_def.cols.append(TrackDef())
    f.root.children.append(ops.create_widget(f, REG, "ttk.Label"))
    f.root.children[0].grid = GridCell(0, 0)
    assert ops.first_free_cell(f.root) == (0, 1)
    f.root.children[0].grid.columnspan = 2
    assert ops.first_free_cell(f.root) == (1, 0)
