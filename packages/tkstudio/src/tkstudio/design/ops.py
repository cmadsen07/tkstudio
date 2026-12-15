"""Designer editing operations built from undoable model commands.

Each operation runs as one undo step (a macro on the :class:`UndoStack`). If
any step fails, the macro is aborted and the form is left exactly as it was,
then :class:`CommandError` is raised for the UI to report. Everything here is
Qt-free and covered by tests.
"""

from __future__ import annotations

import copy
import re
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from typing import Any

from ..model.commands import (
    AddWidget,
    CommandError,
    InsertTrack,
    MoveWidget,
    RemoveTrack,
    RemoveWidget,
    SetGrid,
    SetProperty,
    SetTrack,
    UndoStack,
)
from ..model.form import Form, GridCell, GridDef, TrackDef, WidgetNode
from ..widgets.descriptor import WidgetDescriptor, WidgetRegistry
from .layout import DropTarget

__all__ = [
    "add_page",
    "align",
    "can_place",
    "container_for_paste",
    "create_widget",
    "delete_widgets",
    "distribute",
    "drop_new",
    "first_free_cell",
    "move_widget",
    "nudge",
    "occupancy",
    "paste_nodes",
    "prune_tracks",
    "reorder",
    "reparent",
    "set_props",
    "set_span",
    "set_sticky",
    "set_track_weight",
    "unique_names",
]

#: alignment -> (axis letters it controls, letters it sets on that axis)
ALIGN_STICKY = {
    "left": ("ew", "w"),
    "right": ("ew", "e"),
    "hcenter": ("ew", ""),
    "fill_x": ("ew", "ew"),
    "top": ("ns", "n"),
    "bottom": ("ns", "s"),
    "vcenter": ("ns", ""),
    "fill_y": ("ns", "ns"),
}


@contextmanager
def _macro(stack: UndoStack, text: str) -> Iterator[None]:
    stack.begin_macro(text)
    try:
        yield
    except BaseException:
        stack.abort_macro()
        raise
    stack.end_macro()


# ------------------------------------------------------------------ queries


def occupancy(container: WidgetNode, ignore: Iterable[str] = ()) -> dict[tuple[int, int], str]:
    """(row, column) -> uid of the child occupying it."""
    skip = set(ignore)
    out: dict[tuple[int, int], str] = {}
    for child in container.children:
        if child.grid is None or child.uid in skip:
            continue
        for cell in child.grid.cells():
            out[cell] = child.uid
    return out


def can_place(
    container: WidgetNode, row: int, col: int, rowspan: int = 1, colspan: int = 1, ignore: Iterable[str] = ()
) -> bool:
    if row < 0 or col < 0:
        return False
    occ = occupancy(container, ignore)
    return all((r, c) not in occ for r in range(row, row + rowspan) for c in range(col, col + colspan))


def first_free_cell(container: WidgetNode) -> tuple[int, int]:
    """The first empty cell in row-major order inside the declared grid, else a new row."""
    gd = container.grid_def or GridDef()
    occ = occupancy(container)
    rows = max([len(gd.rows)] + [r + 1 for r, _ in occ])
    for r in range(len(gd.rows)):
        for c in range(max(len(gd.cols), 1)):
            if (r, c) not in occ:
                return (r, c)
    return (rows, 0)


def _next_name(name: str, used: set[str]) -> str:
    """``name`` if free; ``btn_1`` -> ``btn_2``; ``lbl_name`` -> ``lbl_name_2``."""
    if name not in used:
        return name
    m = re.fullmatch(r"(.+)_(\d+)", name)
    base, n = (m.group(1), 1) if m else (name, 2)
    while f"{base}_{n}" in used:
        n += 1
    return f"{base}_{n}"


def unique_names(form: Form, nodes: Iterable[WidgetNode]) -> None:
    """Rename every node in the given subtrees so no name clashes with the form or each other."""
    used = form.names_in_use()
    for top in nodes:
        for node, _, _ in top.walk():
            node.name = _next_name(node.name, used)
            used.add(node.name)


def container_for_paste(form: Form, selected: str | None, registry: WidgetRegistry) -> WidgetNode:
    """Where pasted or tree-dropped widgets go: the selected grid container, else its parent's."""
    if selected is None or not form.contains(selected):
        return form.root
    node = form.find(selected)
    if node.grid_def is not None and not registry.get(node.type).has_pages:
        return node
    parent = form.parent_of(selected)
    while parent is not None and registry.get(parent.type).has_pages:
        parent = form.parent_of(parent.uid)
    return parent or form.root


# ------------------------------------------------------------------ creation


def create_widget(form: Form, registry: WidgetRegistry, type_id: str, *, taken: set[str] | None = None) -> WidgetNode:
    """A new widget of ``type_id`` with its initial properties and a unique name.

    Page containers (Notebook, PanedWindow) come with their initial pages.
    The returned node has no grid position yet.
    """
    desc = registry.get(type_id)
    used = form.names_in_use() | (taken or set())
    n = 1
    while f"{desc.name_prefix}_{n}" in used:
        n += 1
    node = WidgetNode(type=type_id, name=f"{desc.name_prefix}_{n}", props=copy.deepcopy(desc.initial))
    used.add(node.name)
    if desc.is_container:
        node.grid_def = GridDef(rows=[TrackDef()], cols=[TrackDef()])
    if desc.has_pages:
        # Pages sit at (0, index); the grid definition mirrors that so the
        # form validates, but it has no effect on layout.
        node.grid_def = GridDef(rows=[TrackDef()], cols=[TrackDef() for _ in range(desc.initial_pages)])
        for i in range(desc.initial_pages):
            node.children.append(_new_page(desc, i, used))
    return node


def _page_label(desc: WidgetDescriptor, index: int) -> dict[str, Any]:
    return {"text": f"Tab {index + 1}"} if desc.page_prop("text") else {"weight": 1}


def _new_page(desc: WidgetDescriptor, index: int, used: set[str]) -> WidgetNode:
    n = 1
    while f"page_{n}" in used:
        n += 1
    name = f"page_{n}"
    used.add(name)
    return WidgetNode(
        type="ttk.Frame",
        name=name,
        props={"page": _page_label(desc, index)},
        grid=GridCell(0, index),
        grid_def=GridDef(rows=[TrackDef(weight=1)], cols=[TrackDef(weight=1)]),
    )


def add_page(stack: UndoStack, form: Form, registry: WidgetRegistry, container_uid: str) -> WidgetNode:
    container = form.find(container_uid)
    desc = registry.get(container.type)
    if not desc.has_pages:
        raise CommandError(f"{container.name!r} has no pages")
    index = max([c.grid.column + 1 for c in container.children if c.grid is not None] + [0])
    page = _new_page(desc, len(container.children), form.names_in_use())
    assert page.grid is not None
    page.grid.column = index
    with _macro(stack, f"Add page to {container.name}"):
        _ensure_tracks(stack, form, container, 1, index + 1)
        stack.push(AddWidget(form, container_uid, page))
    return page


# ------------------------------------------------------------------ tracks


def _ensure_tracks(stack: UndoStack, form: Form, container: WidgetNode, rows: int, cols: int) -> None:
    gd = container.grid_def
    assert gd is not None
    while len(gd.rows) < rows:
        stack.push(InsertTrack(form, container.uid, "row", len(gd.rows)))
    while len(gd.cols) < cols:
        stack.push(InsertTrack(form, container.uid, "col", len(gd.cols)))


def _grid_container(form: Form, registry: WidgetRegistry, uid: str) -> WidgetNode:
    node = form.find(uid)
    if node.grid_def is None:
        raise CommandError(f"{node.name!r} is not a container")
    if registry.get(node.type).has_pages:
        raise CommandError(f"drop onto one of {node.name!r}'s pages, not the {registry.get(node.type).display} itself")
    return node


def _resolve_target(stack: UndoStack, form: Form, container: WidgetNode, target: DropTarget) -> tuple[int, int]:
    """Apply an insert target (adds the track) and return the destination cell."""
    if target.kind == "insert_row":
        stack.push(InsertTrack(form, container.uid, "row", target.row))
    elif target.kind == "insert_col":
        stack.push(InsertTrack(form, container.uid, "col", target.col))
    return target.row, target.col


# ------------------------------------------------------------------ placing


def drop_new(
    stack: UndoStack, form: Form, registry: WidgetRegistry, type_id: str, container_uid: str, target: DropTarget
) -> WidgetNode:
    """Create a widget from the palette at ``target`` in the container's grid."""
    node = create_widget(form, registry, type_id)
    with _macro(stack, f"Add {node.name}"):
        container = _grid_container(form, registry, container_uid)
        row, col = _resolve_target(stack, form, container, target)
        if not can_place(container, row, col):
            raise CommandError("that cell is already occupied")
        _ensure_tracks(stack, form, container, row + 1, col + 1)
        node.grid = GridCell(row, col)
        stack.push(AddWidget(form, container_uid, node))
    return node


def move_widget(
    stack: UndoStack,
    form: Form,
    registry: WidgetRegistry,
    uid: str,
    container_uid: str,
    target: DropTarget,
    *,
    swap: bool = False,
) -> None:
    """Move a widget to ``target`` (possibly in another container).

    Dropping on an occupied cell is refused unless ``swap`` is set, in which
    case the occupant takes the moved widget's old place.
    """
    node = form.find(uid)
    old_parent = form.parent_of(uid)
    if old_parent is None:
        raise CommandError("the root container cannot be moved")
    if any(n.uid == container_uid for n, _, _ in node.walk()):
        raise CommandError("a widget cannot be moved into itself")
    assert node.grid is not None
    with _macro(stack, f"Move {node.name}"):
        container = _grid_container(form, registry, container_uid)
        row, col = _resolve_target(stack, form, container, target)
        # The insert may have shifted the moved widget itself.
        current = copy.deepcopy(form.find(uid).grid)
        assert current is not None
        rs, cs = node.grid.rowspan, node.grid.columnspan
        occ = occupancy(container, ignore=[uid])
        blockers = {occ[(r, c)] for r in range(row, row + rs) for c in range(col, col + cs) if (r, c) in occ}
        if blockers and not swap:
            raise CommandError("that cell is already occupied")
        if blockers and len(blockers) > 1:
            raise CommandError("can only swap with a single widget")
        new_grid = copy.deepcopy(current)
        new_grid.row, new_grid.column = row, col
        if container.uid == old_parent.uid and new_grid == current and not blockers:
            raise CommandError("the widget is already there")
        _ensure_tracks(stack, form, container, row + rs, col + cs)
        if blockers:
            other = form.find(next(iter(blockers)))
            assert other.grid is not None
            other_grid = copy.deepcopy(other.grid)
            other_grid.row, other_grid.column = current.row, current.column
            if container.uid == old_parent.uid:
                stack.push(SetGrid(form, uid, new_grid))
                stack.push(SetGrid(form, other.uid, other_grid))
            else:
                stack.push(MoveWidget(form, other.uid, old_parent.uid, other_grid))
                stack.push(MoveWidget(form, uid, container.uid, new_grid))
            _check_no_overlap(container)
            _check_no_overlap(form.find(old_parent.uid))
        elif container.uid == old_parent.uid:
            stack.push(SetGrid(form, uid, new_grid))
        else:
            stack.push(MoveWidget(form, uid, container.uid, new_grid))


def _check_no_overlap(container: WidgetNode) -> None:
    seen: set[tuple[int, int]] = set()
    for child in container.children:
        if child.grid is None:
            continue
        for cell in child.grid.cells():
            if cell in seen:
                raise CommandError("the swap would make widgets overlap")
            seen.add(cell)


def reparent(
    stack: UndoStack, form: Form, registry: WidgetRegistry, uid: str, container_uid: str, index: int | None = None
) -> None:
    """Move a widget into a container at its first free cell (object tree drop)."""
    node = form.find(uid)
    container = _grid_container(form, registry, container_uid)
    if any(n.uid == container_uid for n, _, _ in node.walk()):
        raise CommandError("a widget cannot be moved into itself")
    assert node.grid is not None
    grid = copy.deepcopy(node.grid)
    grid.rowspan = grid.columnspan = 1
    with _macro(stack, f"Move {node.name}"):
        row, col = first_free_cell(container)
        grid.row, grid.column = row, col
        _ensure_tracks(stack, form, container, row + 1, col + 1)
        stack.push(MoveWidget(form, uid, container_uid, grid, index))


def reorder(stack: UndoStack, form: Form, uid: str, index: int) -> None:
    """Change a widget's position among its siblings (creation and focus order)."""
    parent = form.parent_of(uid)
    if parent is None:
        raise CommandError("the root container cannot be moved")
    node = form.find(uid)
    current = parent.children.index(node)
    index = max(0, min(index, len(parent.children) - 1))
    if index == current:
        return
    assert node.grid is not None
    stack.push(MoveWidget(form, uid, parent.uid, node.grid, index))


def set_span(stack: UndoStack, form: Form, uid: str, rowspan: int, colspan: int) -> None:
    node = form.find(uid)
    parent = form.parent_of(uid)
    if parent is None or node.grid is None:
        raise CommandError("the root container has no grid position")
    rowspan, colspan = max(rowspan, 1), max(colspan, 1)
    if (rowspan, colspan) == (node.grid.rowspan, node.grid.columnspan):
        return
    if not can_place(parent, node.grid.row, node.grid.column, rowspan, colspan, ignore=[uid]):
        raise CommandError("the span would cover another widget")
    grid = copy.deepcopy(node.grid)
    grid.rowspan, grid.columnspan = rowspan, colspan
    with _macro(stack, f"Span {node.name}"):
        _ensure_tracks(stack, form, parent, grid.row + rowspan, grid.column + colspan)
        stack.push(SetGrid(form, uid, grid))


def nudge(stack: UndoStack, form: Form, uid: str, drow: int, dcol: int) -> None:
    """Move a widget by whole cells (arrow keys); refuses occupied or negative cells."""
    node = form.find(uid)
    parent = form.parent_of(uid)
    if parent is None or node.grid is None:
        raise CommandError("the root container cannot be moved")
    g = node.grid
    row, col = g.row + drow, g.column + dcol
    if not can_place(parent, row, col, g.rowspan, g.columnspan, ignore=[uid]):
        raise CommandError("no room there")
    grid = copy.deepcopy(g)
    grid.row, grid.column = row, col
    with _macro(stack, f"Move {node.name}"):
        _ensure_tracks(stack, form, parent, row + g.rowspan, col + g.columnspan)
        stack.push(SetGrid(form, uid, grid))


def delete_widgets(stack: UndoStack, form: Form, uids: Iterable[str]) -> int:
    """Delete widgets (descendants of other deleted widgets are skipped). Returns the count."""
    targets = [u for u in uids if form.contains(u) and form.parent_of(u) is not None]
    roots = []
    for uid in targets:
        node = form.find(uid)
        if not any(other != uid and any(n.uid == uid for n, _, _ in form.find(other).walk()) for other in targets):
            roots.append(node.uid)
    if not roots:
        return 0
    with _macro(stack, "Delete" if len(roots) > 1 else f"Delete {form.find(roots[0]).name}"):
        for uid in roots:
            stack.push(RemoveWidget(form, uid))
    return len(roots)


def paste_nodes(
    stack: UndoStack, form: Form, registry: WidgetRegistry, nodes: list[WidgetNode], container_uid: str
) -> list[WidgetNode]:
    """Insert copies of ``nodes`` (fresh uids and names, no event bindings) into a container.

    Widgets keep their relative layout when it fits at the same cells;
    otherwise each goes to the first free cell.
    """
    copies = [n.clone(new_uids=True) for n in nodes]
    for top in copies:
        for node, _, _ in top.walk():
            node.events = {}
    unique_names(form, copies)
    with _macro(stack, "Paste"):
        container = _grid_container(form, registry, container_uid)
        keep = all(c.grid is not None for c in copies) and _fits(container, copies)
        for node in copies:
            if node.grid is None:
                node.grid = GridCell()
            if not keep:
                row, col = first_free_cell(container)
                node.grid.row, node.grid.column = row, col
                node.grid.rowspan = node.grid.columnspan = 1
            _ensure_tracks(
                stack, form, container, node.grid.row + node.grid.rowspan, node.grid.column + node.grid.columnspan
            )
            stack.push(AddWidget(form, container_uid, node))
    return copies


def _fits(container: WidgetNode, nodes: list[WidgetNode]) -> bool:
    occ = set(occupancy(container))
    for node in nodes:
        assert node.grid is not None
        cells = set(node.grid.cells())
        if cells & occ:
            return False
        occ |= cells
    return True


# --------------------------------------------------------------- appearance


def set_sticky(stack: UndoStack, form: Form, uids: Iterable[str], sticky: str) -> None:
    uids = [u for u in uids if form.contains(u) and form.find(u).grid is not None]
    if not uids:
        return
    sticky = "".join(ch for ch in "nsew" if ch in sticky)
    with _macro(stack, "Set sticky"):
        for uid in uids:
            grid = copy.deepcopy(form.find(uid).grid)
            assert grid is not None
            if grid.sticky != sticky:
                grid.sticky = sticky
                stack.push(SetGrid(form, uid, grid))


def align(stack: UndoStack, form: Form, uids: Iterable[str], how: str) -> None:
    """Align widgets inside their cells by changing sticky.

    ``left``/``right``/``hcenter`` set the horizontal anchor, ``top``/
    ``bottom``/``vcenter`` the vertical one; ``fill_x``/``fill_y`` stretch.
    The other axis is kept.
    """
    if how not in ALIGN_STICKY:
        raise CommandError(f"unknown alignment {how!r}")
    axis, add = ALIGN_STICKY[how]
    uids = [u for u in uids if form.contains(u) and form.find(u).grid is not None]
    with _macro(stack, f"Align {how}"):
        for uid in uids:
            grid = copy.deepcopy(form.find(uid).grid)
            assert grid is not None
            keep = "".join(ch for ch in grid.sticky if ch not in axis)
            sticky = "".join(ch for ch in "nsew" if ch in keep + add)
            if sticky != grid.sticky:
                grid.sticky = sticky
                stack.push(SetGrid(form, uid, grid))


def distribute(stack: UndoStack, form: Form, uids: Iterable[str], axis: str) -> None:
    """Give the columns (``axis="col"``) or rows the widgets sit in equal size.

    Grid's version of "distribute evenly": the tracks join one uniform group
    with weight 1, so they share space equally as the window resizes.
    """
    if axis not in ("row", "col"):
        raise CommandError("axis must be 'row' or 'col'")
    by_parent: dict[str, set[int]] = {}
    for uid in uids:
        parent = form.parent_of(uid)
        node = form.find(uid)
        if parent is None or node.grid is None:
            continue
        start = node.grid.row if axis == "row" else node.grid.column
        span = node.grid.rowspan if axis == "row" else node.grid.columnspan
        by_parent.setdefault(parent.uid, set()).update(range(start, start + span))
    if not by_parent:
        return
    with _macro(stack, "Distribute " + ("rows" if axis == "row" else "columns")):
        for parent_uid, indices in by_parent.items():
            parent = form.find(parent_uid)
            _ensure_tracks(
                stack, form, parent, max(indices) + 1 if axis == "row" else 0, max(indices) + 1 if axis == "col" else 0
            )
            assert parent.grid_def is not None
            tracks = parent.grid_def.rows if axis == "row" else parent.grid_def.cols
            group = _free_uniform_name(parent)
            for i in sorted(indices):
                t = copy.deepcopy(tracks[i])
                t.uniform, t.weight = group, max(t.weight, 1)
                stack.push(SetTrack(form, parent_uid, axis, i, t))


def _free_uniform_name(container: WidgetNode) -> str:
    assert container.grid_def is not None
    used = {t.uniform for t in container.grid_def.rows + container.grid_def.cols if t.uniform}
    n = 1
    while f"u{n}" in used:
        n += 1
    return f"u{n}"


def set_track_weight(stack: UndoStack, form: Form, container_uid: str, axis: str, index: int, weight: int) -> None:
    container = form.find(container_uid)
    with _macro(stack, "Set weight"):
        _ensure_tracks(stack, form, container, index + 1 if axis == "row" else 0, index + 1 if axis == "col" else 0)
        assert container.grid_def is not None
        tracks = container.grid_def.rows if axis == "row" else container.grid_def.cols
        t = copy.deepcopy(tracks[index])
        if t.weight != weight:
            t.weight = max(weight, 0)
            stack.push(SetTrack(form, container_uid, axis, index, t))


def prune_tracks(stack: UndoStack, form: Form, registry: WidgetRegistry) -> int:
    """Remove empty trailing rows and columns (default settings only) from every grid container.

    Returns the number of tracks removed. A track the user configured (weight,
    minsize, uniform or pad) is kept, and every container keeps at least one
    row and one column.
    """
    removed = 0
    plan: list[tuple[str, str, int]] = []
    for node in form.widgets():
        if node.grid_def is None or registry.get(node.type).has_pages:
            continue
        used_r = max([c.grid.row + c.grid.rowspan for c in node.children if c.grid] + [1])
        used_c = max([c.grid.column + c.grid.columnspan for c in node.children if c.grid] + [1])
        for axis, tracks, used in (("row", node.grid_def.rows, used_r), ("col", node.grid_def.cols, used_c)):
            i = len(tracks) - 1
            while i >= used and tracks[i] == TrackDef():
                plan.append((node.uid, axis, i))
                i -= 1
    if not plan:
        return 0
    with _macro(stack, "Prune empty rows and columns"):
        for uid, axis, index in plan:
            stack.push(RemoveTrack(form, uid, axis, index))
            removed += 1
    return removed


def set_props(stack: UndoStack, form: Form, uid: str, values: dict[str, Any], desc: WidgetDescriptor) -> None:
    """Set several properties at once; values equal to the default are removed."""
    with _macro(stack, "Set properties"):
        for key, value in values.items():
            pd = desc.prop(key)
            remove = value is None or (pd is not None and pd.default is not None and value == pd.default)
            stack.push(SetProperty(form, uid, key, value, remove=remove))
