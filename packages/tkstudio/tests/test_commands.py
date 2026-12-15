import copy

import pytest

from tkstudio.model import GridCell, TrackDef, Variable, WidgetNode, validate_form
from tkstudio.model.commands import (
    AddVariable,
    AddWidget,
    CommandError,
    InsertTrack,
    MoveWidget,
    RemoveTrack,
    RemoveVariable,
    RemoveWidget,
    RenameWidget,
    SetEventHandler,
    SetFormMeta,
    SetGrid,
    SetProperty,
    SetTrack,
    UndoStack,
)


def snapshot(form):
    return copy.deepcopy(form.to_dict())


def roundtrip(stack, form, cmd):
    """Push cmd, then check undo restores and redo re-applies exactly."""
    before = snapshot(form)
    stack.push(cmd)
    after = snapshot(form)
    assert after != before
    stack.undo()
    assert snapshot(form) == before
    stack.redo()
    assert snapshot(form) == after
    return after


@pytest.fixture
def stack():
    return UndoStack()


def test_add_remove_widget(stack, form):
    btn = WidgetNode(type="ttk.Button", name="btn_help", grid=GridCell(0, 0))
    root_uid = form.root.uid
    frame = form.find_by_name("frm_buttons")
    frame.grid_def.cols.append(TrackDef())
    btn.grid = GridCell(0, 2)
    roundtrip(stack, form, AddWidget(form, frame.uid, btn))
    assert form.find_by_name("btn_help") is btn
    roundtrip(stack, form, RemoveWidget(form, frame.uid))
    assert not form.contains(btn.uid)
    with pytest.raises(CommandError):
        stack.push(RemoveWidget(form, root_uid))
    assert validate_form(form) == []


def test_add_rejects_duplicates_and_non_containers(stack, form):
    dup_name = WidgetNode(type="ttk.Label", name="lbl_name", grid=GridCell(2, 0))
    with pytest.raises(CommandError):
        stack.push(AddWidget(form, form.root.uid, dup_name))
    lbl = form.find_by_name("lbl_name")
    with pytest.raises(CommandError):
        stack.push(AddWidget(form, lbl.uid, WidgetNode(type="x", name="y", grid=GridCell())))
    existing = form.find_by_name("btn_ok").clone()
    existing.name = "other"
    with pytest.raises(CommandError):
        stack.push(AddWidget(form, form.root.uid, existing))
    assert len(stack) == 0


def test_move_widget(stack, form):
    ok = form.find_by_name("btn_ok")
    roundtrip(stack, form, MoveWidget(form, ok.uid, form.root.uid, GridCell(2, 0)))
    assert form.parent_of(ok.uid) is form.root
    assert ok.grid.row == 2


def test_move_into_itself_refused(stack, form):
    frame = form.find_by_name("frm_buttons")
    with pytest.raises(CommandError):
        stack.push(MoveWidget(form, frame.uid, frame.uid, GridCell()))


def test_set_property_and_merge(stack, form):
    ok = form.find_by_name("btn_ok")
    for text in ("O", "OK", "OK!"):
        stack.push(SetProperty(form, ok.uid, "text", text, mergeable=True))
    assert len(stack) == 1
    assert ok.props["text"] == "OK!"
    stack.undo()
    assert ok.props["text"] == "OK"
    stack.redo()
    stack.push(SetProperty(form, ok.uid, "width", 10))
    stack.undo()
    assert "width" not in ok.props
    roundtrip(stack, form, SetProperty(form, ok.uid, "text", None, remove=True))
    assert "text" not in ok.props


def test_no_merge_across_save_point(stack, form):
    ok = form.find_by_name("btn_ok")
    stack.push(SetProperty(form, ok.uid, "text", "A", mergeable=True))
    stack.set_clean()
    stack.push(SetProperty(form, ok.uid, "text", "B", mergeable=True))
    assert len(stack) == 2
    stack.undo()
    assert stack.is_clean()


def test_grid_rename_events(stack, form):
    ok = form.find_by_name("btn_ok")
    roundtrip(stack, form, SetGrid(form, ok.uid, GridCell(0, 0, sticky="ew")))
    roundtrip(stack, form, RenameWidget(form, ok.uid, "btn_accept"))
    with pytest.raises(CommandError):
        stack.push(RenameWidget(form, ok.uid, "btn_cancel"))
    with pytest.raises(CommandError):
        stack.push(RenameWidget(form, ok.uid, "not valid"))
    roundtrip(stack, form, SetEventHandler(form, ok.uid, "command", "on_accept"))
    roundtrip(stack, form, SetEventHandler(form, ok.uid, "command", None))
    with pytest.raises(CommandError):
        stack.push(SetGrid(form, form.root.uid, GridCell()))


def test_variables(stack, form):
    roundtrip(stack, form, AddVariable(form, Variable("gain_db", "float", 0.0)))
    with pytest.raises(CommandError):
        stack.push(AddVariable(form, Variable("gain_db", "float", 0.0)))
    roundtrip(stack, form, RemoveVariable(form, "name"))
    assert [v.name for v in form.variables] == ["freq_mhz", "gain_db"]


def test_insert_track_shifts_and_stretches(stack, form):
    lbl = form.find_by_name("lbl_name")
    frame = form.find_by_name("frm_buttons")
    roundtrip(stack, form, InsertTrack(form, form.root.uid, "row", 1))
    assert lbl.grid.row == 0 and frame.grid.row == 2
    assert len(form.root.grid_def.rows) == 3
    roundtrip(stack, form, InsertTrack(form, form.root.uid, "col", 1))
    assert frame.grid.columnspan == 3  # spanned col 0-1, now 0-2
    assert form.find_by_name("ent_name").grid.column == 2
    assert validate_form(form) == []


def test_remove_track(stack, form):
    stack.push(InsertTrack(form, form.root.uid, "row", 1))
    roundtrip(stack, form, RemoveTrack(form, form.root.uid, "row", 1))
    assert form.find_by_name("frm_buttons").grid.row == 1
    with pytest.raises(CommandError):
        stack.push(RemoveTrack(form, form.root.uid, "row", 0))  # occupied


def test_set_track_and_meta(stack, form):
    roundtrip(stack, form, SetTrack(form, form.root.uid, "col", 0, TrackDef(weight=3, minsize=40)))
    roundtrip(stack, form, SetFormMeta(form, "title", "Hello"))
    with pytest.raises(CommandError):
        SetFormMeta(form, "id", "x")
    with pytest.raises(CommandError):
        stack.push(SetFormMeta(form, "class_name", "bad name"))


def test_macro_is_one_step(stack, form):
    before = snapshot(form)
    stack.begin_macro("Add two")
    stack.push(AddVariable(form, Variable("a", "int", 0)))
    stack.push(AddVariable(form, Variable("b", "int", 0)))
    assert not stack.can_undo()
    stack.end_macro()
    assert len(stack) == 1 and stack.undo_text() == "Add two"
    stack.undo()
    assert snapshot(form) == before


def test_abort_macro(stack, form):
    before = snapshot(form)
    stack.begin_macro("x")
    stack.push(AddVariable(form, Variable("a", "int", 0)))
    stack.abort_macro()
    assert snapshot(form) == before and len(stack) == 0


def test_redo_branch_truncated_and_clean_tracking(stack, form):
    ok = form.find_by_name("btn_ok")
    stack.push(SetProperty(form, ok.uid, "text", "1"))
    stack.push(SetProperty(form, ok.uid, "text", "2"))
    stack.set_clean()
    stack.undo()
    assert not stack.is_clean()
    stack.push(SetProperty(form, ok.uid, "text", "3"))
    assert not stack.can_redo()
    assert not stack.is_clean()  # the saved state is no longer reachable
    stack.undo()
    stack.undo()
    assert not stack.is_clean()


def test_limit_drops_oldest(form):
    stack = UndoStack(limit=3)
    ok = form.find_by_name("btn_ok")
    for i in range(5):
        stack.push(SetProperty(form, ok.uid, "text", str(i)))
    assert len(stack) == 3
    while stack.can_undo():
        stack.undo()
    assert ok.props["text"] == "1"


def test_listeners(stack, form):
    events = []
    unsubscribe = stack.subscribe(lambda s: events.append(s.index))
    stack.push(AddVariable(form, Variable("a", "int", 0)))
    stack.undo()
    unsubscribe()
    stack.redo()
    assert events == [1, 0]
