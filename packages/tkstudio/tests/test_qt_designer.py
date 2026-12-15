"""Designer window tests, run on Qt's offscreen platform."""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6.QtWidgets")

from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QAbstractItemView

from tkstudio.design import ops
from tkstudio.design.layout import DropTarget
from tkstudio.model import ProjectFolder, validate_form
from tkstudio.widgets import BUILTIN_DESCRIPTORS


def names(form):
    return [n.name for n in form.widgets()]


def center(view, uid):
    r = view.layout_.rects[uid]
    return QPointF(r.x + r.w / 2, r.y + r.h / 2)


def cell_center(view, container_uid, row, col):
    r = view.layout_.grids[container_uid].cell_rect(row, col)
    return QPointF(r.x + r.w / 2, r.y + r.h / 2)


def vp(view, scene_point):
    return view.mapFromScene(scene_point)


def click(view, scene_point, modifier=Qt.KeyboardModifier.NoModifier):
    QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, modifier, vp(view, scene_point))


def drag(view, start, end, modifier=Qt.KeyboardModifier.NoModifier):
    a, b = vp(view, start), vp(view, end)
    QTest.mousePress(view.viewport(), Qt.MouseButton.LeftButton, modifier, a)
    mid = QPoint((a.x() + b.x()) // 2, (a.y() + b.y()) // 2)
    for p in (QPoint(a.x() + 6, a.y()), mid, b):
        QTest.mouseMove(view.viewport(), p)
    QTest.mouseRelease(view.viewport(), Qt.MouseButton.LeftButton, modifier, b)


# --------------------------------------------------------------------- done-when


def test_multirow_form_without_touching_json(window, tmp_path):
    """M1's acceptance check: lay out a multi-row form with the UI only, save and reload."""
    view = window.current_view
    fs = window.current
    form = fs.form
    root = form.root.uid
    # Root starts as one stretching cell. Labels and entries go into a 2-column, 3-row grid.
    assert window.drop_at("ttk.Label", 50, 50)
    geo = view.layout_.grids[root]
    assert window.drop_at("ttk.Entry", geo.col_edges[-1] - 2, 50)  # insert bar at the right edge: new column
    geo = view.layout_.grids[root]
    assert window.drop_at("ttk.Label", 50, geo.row_edges[-1] - 2)  # bottom edge: new row
    assert view.drop_new("ttk.Entry", cell_center(view, root, 1, 1))
    geo = view.layout_.grids[root]
    assert window.drop_at("ttk.Button", 50, geo.row_edges[-1] - 2)
    assert len(form.root.grid_def.rows) == 3 and len(form.root.grid_def.cols) == 2
    widgets = {n.name: n for n in form.widgets()}
    assert {"lbl_1", "lbl_2", "ent_1", "ent_2", "btn_1"} <= set(widgets)

    # Property panel: label text, entry width, button text; sticky; column weight.
    fs.select(widgets["lbl_1"].uid)
    window.props.editors["prop:text"].commit("Name")
    fs.select(widgets["ent_1"].uid)
    window.props.editors["prop:width"].commit(30)
    window.props.editors["grid:sticky"]._fill("ew")
    fs.select(widgets["btn_1"].uid)
    window.props.editors["prop:text"].commit("Save")
    fs.select([])
    table = window.props.editors["tracks:col"]
    assert table.set_cell(1, "weight", "1")
    # Object tree: rename via F2-style editing.
    item = window.tree.item_for(widgets["btn_1"].uid)
    item.setText(0, "btn_save")

    assert widgets["lbl_1"].props == {"text": "Name"}
    assert widgets["ent_1"].props == {"width": 30} and widgets["ent_1"].grid.sticky == "ew"
    assert widgets["btn_1"].name == "btn_save"
    assert form.root.grid_def.cols[1].weight == 1
    assert validate_form(form) == []

    assert window.save()
    reopened = ProjectFolder.open(window.project.folder.root)
    again = reopened.forms["main"]
    assert again.to_dict() == form.to_dict()
    assert reopened.validate() == []
    assert not window.project.is_dirty()


# --------------------------------------------------------------------- canvas


def test_drag_move_swap_and_refusal(window):
    view, fs = window.current_view, window.current
    root = fs.form.root.uid
    window.drop_at("ttk.Label", 50, 50)
    geo = view.layout_.grids[root]
    window.drop_at("ttk.Entry", geo.col_edges[-1] - 2, 50)
    lbl, ent = fs.form.root.children
    # Plain drag onto an occupied cell is refused.
    drag(view, center(view, lbl.uid), center(view, ent.uid))
    assert (lbl.grid.column, ent.grid.column) == (0, 1)
    # Alt swaps.
    drag(view, center(view, lbl.uid), center(view, ent.uid), Qt.KeyboardModifier.AltModifier)
    assert (lbl.grid.column, ent.grid.column) == (1, 0)
    # Drag to the bottom edge inserts a new row.
    geo = view.layout_.grids[root]
    drag(view, center(view, lbl.uid), QPointF(geo.col_edges[1] + 20, geo.row_edges[-1] - 2))
    assert lbl.grid.row == 1
    assert validate_form(fs.form) == []


def test_drag_into_frame_and_parent_grid_with_shift(window):
    view, fs = window.current_view, window.current
    root = fs.form.root.uid
    window.drop_at("ttk.Frame", 50, 50)
    frame = fs.form.root.children[0]
    geo = view.layout_.grids[root]
    window.drop_at("ttk.Button", geo.col_edges[-1] - 2, 50)
    btn = fs.form.root.children[1]
    drag(view, center(view, btn.uid), center(view, frame.uid))
    assert fs.form.parent_of(btn.uid) is frame
    # Shift targets the parent grid: dropping on the frame's cell is then "occupied".
    ind = view.compute_indicator(center(view, btn.uid), btn.uid, parent_grid=True)
    assert ind.container == root and ind.state == "occupied"


def test_click_select_toggle_and_escape(window):
    view, fs = window.current_view, window.current
    window.drop_at("ttk.Label", 50, 50)
    geo = view.layout_.grids[fs.form.root.uid]
    window.drop_at("ttk.Entry", geo.col_edges[-1] - 2, 50)
    a, b = fs.form.root.children
    click(view, center(view, a.uid))
    assert fs.selection == [a.uid]
    click(view, center(view, b.uid), Qt.KeyboardModifier.ControlModifier)
    assert fs.selection == [a.uid, b.uid]
    click(view, center(view, a.uid), Qt.KeyboardModifier.ShiftModifier)
    assert fs.selection == [b.uid]
    QTest.keyClick(view, Qt.Key.Key_Escape)
    assert fs.selection == [fs.form.root.uid]
    assert window.tree.item_for(fs.form.root.uid).isSelected()


def test_span_handle_and_nudge(window):
    view, fs = window.current_view, window.current
    root = fs.form.root.uid
    window.drop_at("ttk.Entry", 50, 50)
    geo = view.layout_.grids[root]
    window.drop_at("ttk.Label", geo.col_edges[-1] - 2, 50)
    geo = view.layout_.grids[root]
    window.drop_at("ttk.Label", 50, geo.row_edges[-1] - 2)
    ent, _lbl, lbl2 = fs.form.root.children
    fs.select(lbl2.uid)
    view.setFocus()
    QTest.keyClick(view, Qt.Key.Key_Right)
    assert lbl2.grid.column == 1
    QTest.keyClick(view, Qt.Key.Key_Up)  # occupied by lbl: refused
    assert lbl2.grid.row == 1
    QTest.keyClick(view, Qt.Key.Key_Left)
    fs.select(ent.uid)
    handle = view._span_handles()["bottom"].center()
    target = cell_center(view, root, 1, 0)
    drag(view, handle, target)
    assert ent.grid.rowspan == 1  # lbl2 is back in (1, 0): refused
    fs.select(lbl2.uid)
    QTest.keyClick(view, Qt.Key.Key_Right)
    fs.select(ent.uid)
    handle = view._span_handles()["bottom"].center()
    drag(view, handle, cell_center(view, root, 1, 0))
    assert ent.grid.rowspan == 2


def test_form_resize_handle_and_double_click(window):
    view, fs = window.current_view, window.current
    handle = view.resize_handle_rect().center()
    drag(view, handle, QPointF(handle.x() + 40, handle.y() + 20))
    width, height = fs.form.meta.size
    assert 515 <= width <= 525 and 335 <= height <= 345
    fs.stack.undo()
    assert fs.form.meta.size == (480, 320)
    window.drop_at("ttk.Button", 50, 50)
    btn = fs.form.root.children[0]
    QTest.mouseDClick(
        view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, vp(view, center(view, btn.uid))
    )
    assert btn.events["command"].handler == "on_btn_1_command"
    assert window.props.tabs.currentIndex() == 1
    assert view.bind_default_event(fs.form.root.uid) == "on_frm_root_opened"


def test_context_and_track_menus(window):
    view, fs = window.current_view, window.current
    root = fs.form.root.uid
    window.drop_at("ttk.Notebook", 50, 50)
    nb = fs.form.root.children[0]
    fs.select(nb.uid)
    menu = view.build_context_menu(center(view, nb.uid))
    texts = [a.text() for a in menu.actions()]
    assert "Insert row above" in texts and "Add page" in texts
    next(a for a in menu.actions() if a.text() == "Insert column right").trigger()
    assert len(nb.children[0].grid_def.cols) == 2  # the grid under the cursor is the page's
    next(a for a in menu.actions() if a.text() == "Add page").trigger()
    assert len(nb.children) == 3 and fs.active_pages[nb.uid] == nb.children[2].uid
    tm = view.build_track_menu(root, "col", 0)
    next(a for a in tm.actions() if a.text() == "Insert column right").trigger()
    assert len(fs.form.root.grid_def.cols) == 2
    tm = view.build_track_menu(root, "col", 1)
    next(a for a in tm.actions() if a.text() == "Weight 2").trigger()
    assert fs.form.root.grid_def.cols[1].weight == 2
    tm = view.build_track_menu(root, "col", 1)
    next(a for a in tm.actions() if a.text() == "Delete column").trigger()
    assert len(fs.form.root.grid_def.cols) == 1


def test_notebook_tab_click_switches_page(window):
    view, fs = window.current_view, window.current
    window.drop_at("ttk.Notebook", 50, 50)
    nb = fs.form.root.children[0]
    page2 = nb.children[1]
    tab = dict(view.layout_.tabs[nb.uid])[page2.uid]
    click(view, QPointF(tab.x + 3, tab.y + 3))
    assert fs.active_pages[nb.uid] == page2.uid and fs.selection == [page2.uid]
    assert page2.uid in view.layout_.grids
    content = view.layout_.content[page2.uid]
    assert view.drop_new("ttk.Button", QPointF(content.x + 10, content.y + 10))
    assert fs.form.parent_of(fs.primary) is page2


def test_every_widget_type_paints(window):
    view, fs = window.current_view, window.current
    for i, desc in enumerate(BUILTIN_DESCRIPTORS):
        ops.drop_new(fs.stack, fs.form, fs.registry, desc.type_id, fs.form.root.uid, DropTarget("cell", i // 4, i % 4))
    for node in list(fs.form.widgets()):
        if node.type == "ttk.Label":
            node.props.update({"image": "a.png", "text": "", "relief": "sunken", "font": "{Courier New} 12 bold"})
        if node.type in ("tk.Text", "tk.Listbox"):
            node.props["scroll"] = "both"
        if node.type == "ttk.Combobox":
            node.props.update({"values": ["a", "b"], "state": "readonly"})
        if node.type == "ttk.Progressbar":
            node.props["mode"] = "indeterminate"
    fs.form.meta.size = (1200, 1600)
    view.relayout()
    image = QImage(1400, 1800, QImage.Format.Format_ARGB32)
    painter = QPainter(image)
    painter.translate(60, 80)
    view.paint_form(painter)
    painter.end()
    assert all(uid in view.layout_.rects for uid in (n.uid for n in fs.form.root.children))


# --------------------------------------------------------------------- palette, tree, edit actions


def test_palette_search_and_activate(window):
    pal = window.palette
    assert "ttk.Button" in pal.type_ids() and "@menubar" in pal.type_ids()
    pal.search.setText("prog")
    assert pal.type_ids() == ["ttk.Progressbar"]
    pal.search.setText("")
    fs = window.current
    node = window.add_from_palette("ttk.Button")
    assert node is not None and fs.selection == [node.uid]
    second = window.add_from_palette("ttk.Label")
    assert (second.grid.row, second.grid.column) == (1, 0)


def test_tree_rename_reorder_reparent(window):
    fs = window.current
    window.add_from_palette("ttk.Frame")
    fs.select([])
    window.add_from_palette("ttk.Label")
    fs.select([])
    window.add_from_palette("ttk.Entry")
    frm, lbl, ent = fs.form.root.children
    tree = window.tree
    tree.item_for(lbl.uid).setText(0, "1bad")
    assert lbl.name == "lbl_1" and tree.item_for(lbl.uid).text(0) == "lbl_1"
    P = QAbstractItemView.DropIndicatorPosition
    tree.drop_onto(ent.uid, frm.uid, P.AboveItem)
    assert fs.form.root.children[0] is ent
    tree.drop_onto(lbl.uid, frm.uid, P.OnItem)
    assert fs.form.parent_of(lbl.uid) is frm
    tree.drop_onto(ent.uid, lbl.uid, P.BelowItem)
    assert fs.form.parent_of(ent.uid) is frm and frm.children[1] is ent
    fs.select([lbl.uid, ent.uid])
    assert {i.data(0, Qt.ItemDataRole.UserRole) for i in tree.selectedItems()} == {lbl.uid, ent.uid}
    assert validate_form(fs.form) == []


def test_copy_paste_duplicate_cut_undo(window):
    fs = window.current
    btn = window.add_from_palette("ttk.Button")
    window.copy()
    pasted = window.paste()
    assert len(pasted) == 1 and pasted[0].name == "btn_2"
    dup = window.duplicate()
    assert dup[0].name == "btn_3"
    fs.select(btn.uid)
    window.cut()
    assert not fs.form.contains(btn.uid)
    window.a_undo.trigger()
    assert fs.form.contains(btn.uid)
    assert window.a_redo.isEnabled()
    window.a_redo.trigger()
    assert not fs.form.contains(btn.uid)
    assert window.project.is_dirty() and window.isWindowModified()


def test_duplicate_page_duplicates_notebook(window):
    fs = window.current
    nb = window.add_from_palette("ttk.Notebook")
    fs.select(nb.children[0].uid)
    dup = window.duplicate()
    assert dup[0].type == "ttk.Notebook" and len(dup[0].children) == 2


def test_problems_panel_and_goto(window, qapp):
    fs = window.current
    btn = window.add_from_palette("ttk.Button")
    btn.name = "class"  # an invalid identifier, set behind the UI's back
    window.update_problems()
    assert any(p.code == "name-invalid" for p in window.problems.problems)
    fs.select([])
    window._goto_problem("main", btn.uid)
    assert fs.selection == [btn.uid]


def test_prune_on_save_and_toggle(window):
    fs = window.current
    window.add_from_palette("ttk.Button")
    from tkstudio.model.commands import InsertTrack

    fs.push(InsertTrack(fs.form, fs.form.root.uid, "row", 1))
    window.a_prune_on_save.setChecked(False)
    window.save()
    assert len(fs.form.root.grid_def.rows) == 2
    window.a_prune_on_save.setChecked(True)
    window.save()
    assert len(fs.form.root.grid_def.rows) == 1
    assert not window.project.is_dirty()


def test_open_recent_and_close(window, tmp_path):
    path = window.project.folder.project_file
    assert window.recent()[0] == str(path)
    window.close_project()
    assert window.project is None and window.current is None
    assert window.open_project(path)
    assert window.project.folder.project_file == path


def test_theme_change_marks_dirty(window):
    window.props.editors["project:theme"].setCurrentText("alt")
    assert window.project.folder.project.ttk_theme == "alt" and window.project.is_dirty()
