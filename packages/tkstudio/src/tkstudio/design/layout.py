"""Mock grid layout engine for the designer canvas.

A Python version of tk's grid algorithm: natural sizes first, then spanning
widgets, then uniform groups, then extra space by weight, then sticky. It also
answers the canvas's geometry questions: which widget is under a point, and
which cell or insert bar a drop at that point would target.

The engine is Qt-free so it can be tested headless. In ``design`` mode empty
tracks get a visible size and empty containers a placeholder size, so there is
always somewhere to drop; the live tk preview stays the reference for the real
geometry.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field

from ..model.form import Form, GridCell, TrackDef, WidgetNode
from ..widgets.descriptor import WidgetDescriptor, WidgetRegistry
from ..widgets.sizes import DEFAULT_METRICS, Metrics, chrome, natural_size, parse_padding

__all__ = ["DropTarget", "GridGeometry", "Layout", "LayoutEngine", "Rect", "solve_tracks"]

SASH = 5
TAB_PAD = 16


@dataclass(frozen=True)
class Rect:
    x: float
    y: float
    w: float
    h: float

    @property
    def right(self) -> float:
        return self.x + self.w

    @property
    def bottom(self) -> float:
        return self.y + self.h

    def contains(self, px: float, py: float) -> bool:
        return self.x <= px < self.x + self.w and self.y <= py < self.y + self.h

    def shrink(self, left: float, top: float, right: float, bottom: float) -> Rect:
        return Rect(self.x + left, self.y + top, max(self.w - left - right, 0), max(self.h - top - bottom, 0))

    def intersects(self, other: Rect) -> bool:
        return self.x < other.right and other.x < self.right and self.y < other.bottom and other.y < self.bottom


@dataclass(frozen=True)
class DropTarget:
    """Where a drop lands in a container's grid.

    ``cell``: the widget goes to (``row``, ``col``); indices at or past the
    end of the grid add tracks. ``insert_row``/``insert_col``: a new row or
    column is inserted at ``row``/``col`` (later widgets shift) and the widget
    goes into the new track.
    """

    kind: str
    row: int
    col: int

    @property
    def is_insert(self) -> bool:
        return self.kind != "cell"


@dataclass
class GridGeometry:
    """Track positions of one grid container, in canvas coordinates."""

    uid: str
    content: Rect
    col_edges: list[float]
    row_edges: list[float]
    ghost: float = 24.0

    @property
    def ncols(self) -> int:
        return len(self.col_edges) - 1

    @property
    def nrows(self) -> int:
        return len(self.row_edges) - 1

    def _edge(self, edges: list[float], index: int) -> float:
        n = len(edges) - 1
        if index <= n:
            return edges[index]
        return edges[n] + (index - n) * self.ghost

    def cell_rect(self, row: int, col: int, rowspan: int = 1, colspan: int = 1) -> Rect:
        x0, x1 = self._edge(self.col_edges, col), self._edge(self.col_edges, col + colspan)
        y0, y1 = self._edge(self.row_edges, row), self._edge(self.row_edges, row + rowspan)
        return Rect(x0, y0, x1 - x0, y1 - y0)

    def _index(self, edges: list[float], pos: float) -> int:
        n = len(edges) - 1
        if n <= 0 or pos < edges[0]:
            return 0
        for i in range(n):
            if pos < edges[i + 1]:
                return i
        return n  # past the end: one new track

    def track_at(self, axis: str, pos: float) -> int:
        return self._index(self.row_edges if axis == "row" else self.col_edges, pos)

    def _near_edge(self, edges: list[float], pos: float, tol: float) -> int | None:
        n = len(edges) - 1
        best: tuple[float, int] | None = None
        for k in range(n + 1):  # edge n is the far end: an insert there appends a track
            before = edges[k] - edges[k - 1] if k > 0 else tol * 4
            after = edges[k + 1] - edges[k] if k < n else tol * 4
            limit = min(tol, before / 4, after / 4)
            dist = abs(pos - edges[k])
            if dist <= limit and (best is None or dist < best[0]):
                best = (dist, k)
        return None if best is None else best[1]

    def hit(self, px: float, py: float, tol: float = 8.0) -> DropTarget:
        row = self._index(self.row_edges, py)
        col = self._index(self.col_edges, px)
        col_edge = self._near_edge(self.col_edges, px, tol) if self.nrows else None
        row_edge = self._near_edge(self.row_edges, py, tol) if self.ncols else None
        if col_edge is not None and row_edge is not None:
            if abs(px - self.col_edges[col_edge]) <= abs(py - self.row_edges[row_edge]):
                row_edge = None
            else:
                col_edge = None
        if col_edge is not None:
            return DropTarget("insert_col", row, col_edge)
        if row_edge is not None:
            return DropTarget("insert_row", row_edge, col)
        return DropTarget("cell", row, col)


@dataclass
class Layout:
    """Result of laying out a form: rectangles and grids by uid."""

    rects: dict[str, Rect] = field(default_factory=dict)
    content: dict[str, Rect] = field(default_factory=dict)
    grids: dict[str, GridGeometry] = field(default_factory=dict)
    tabs: dict[str, list[tuple[str, Rect]]] = field(default_factory=dict)
    sashes: dict[str, list[Rect]] = field(default_factory=dict)
    active_pages: dict[str, str] = field(default_factory=dict)
    depth: dict[str, int] = field(default_factory=dict)
    parent: dict[str, str | None] = field(default_factory=dict)
    order: list[str] = field(default_factory=list)

    def visible(self, uid: str) -> bool:
        return uid in self.rects

    def widget_at(self, px: float, py: float, exclude: Iterable[str] = ()) -> str | None:
        """The deepest visible widget under the point (later siblings win)."""
        skip = set(exclude)
        best: str | None = None
        best_depth = -1
        for uid in self.order:
            if uid in skip or self._under(uid, skip):
                continue
            if self.rects[uid].contains(px, py) and self.depth[uid] >= best_depth:
                best, best_depth = uid, self.depth[uid]
        return best

    def _under(self, uid: str, roots: set[str]) -> bool:
        parent = self.parent.get(uid)
        while parent is not None:
            if parent in roots:
                return True
            parent = self.parent.get(parent)
        return False

    def is_descendant(self, uid: str, ancestor: str) -> bool:
        return self._under(uid, {ancestor})

    def grid_at(self, px: float, py: float, exclude: Iterable[str] = ()) -> GridGeometry | None:
        """The deepest grid container whose rectangle holds the point."""
        skip = set(exclude)
        best: GridGeometry | None = None
        best_depth = -1
        for uid, geo in self.grids.items():
            if uid in skip or self._under(uid, skip):
                continue
            if self.rects[uid].contains(px, py) and self.depth[uid] > best_depth:
                best, best_depth = geo, self.depth[uid]
        return best

    def tab_at(self, px: float, py: float) -> tuple[str, str] | None:
        """(notebook uid, page uid) of the tab under the point."""
        for nb, tabs in self.tabs.items():
            for page, rect in tabs:
                if rect.contains(px, py):
                    return nb, page
        return None


def _pad_pair(value: int | tuple[int, int]) -> tuple[int, int]:
    return value if isinstance(value, tuple) else (value, value)


def solve_tracks(
    defs: list[TrackDef],
    count: int,
    singles: list[float],
    spans: list[tuple[int, int, float]],
    available: float | None,
    *,
    ghost: float = 0.0,
    used: set[int] | None = None,
) -> list[float]:
    """Sizes of ``count`` tracks, following tk's grid rules.

    ``singles[i]`` is the largest request of a widget that sits only in track
    ``i``; ``spans`` lists (start, span, size) for widgets spanning several
    tracks. ``available`` is the space to fill (``None`` for natural size).
    Empty tracks get ``ghost`` (design mode) unless they have a minsize.
    """
    tracks = [defs[i] if i < len(defs) else TrackDef() for i in range(count)]
    weights = [max(t.weight, 0) for t in tracks]
    used = used if used is not None else set()
    sizes: list[float] = []
    for i, t in enumerate(tracks):
        req = singles[i] + t.pad if singles[i] > 0 else 0.0
        size = float(max(t.minsize, req))
        if size == 0 and ghost and i not in used:
            size = ghost
        sizes.append(size)
    for start, span, need in sorted(spans, key=lambda s: s[1]):
        idx = list(range(start, min(start + span, count)))
        if not idx:
            continue
        deficit = need - sum(sizes[i] for i in idx)
        if deficit <= 0:
            continue
        total_w = sum(weights[i] for i in idx)
        for i in idx:
            share = weights[i] / total_w if total_w else 1 / len(idx)
            sizes[i] += deficit * share
    groups: dict[str, list[int]] = {}
    for i, t in enumerate(tracks):
        if t.uniform:
            groups.setdefault(t.uniform, []).append(i)
    for members in groups.values():
        unit = max(sizes[i] / max(weights[i], 1) for i in members)
        for i in members:
            sizes[i] = unit * max(weights[i], 1)
    if available is not None:
        extra = available - sum(sizes)
        total_w = sum(weights)
        if extra > 0 and total_w:
            for i in range(count):
                sizes[i] += extra * weights[i] / total_w
        elif extra < 0 and total_w:
            remaining = -extra
            for _ in range(count + 1):
                active = [i for i in range(count) if weights[i] and sizes[i] > tracks[i].minsize]
                if remaining <= 1e-6 or not active:
                    break
                aw = sum(weights[i] for i in active)
                taken = 0.0
                for i in active:
                    cut = min(remaining * weights[i] / aw, sizes[i] - tracks[i].minsize)
                    sizes[i] -= cut
                    taken += cut
                remaining -= taken
    return sizes


def _edges(origin: float, sizes: list[float]) -> list[float]:
    out = [origin]
    for s in sizes:
        out.append(out[-1] + s)
    return out


class LayoutEngine:
    def __init__(
        self,
        registry: WidgetRegistry,
        metrics: Metrics = DEFAULT_METRICS,
        *,
        design: bool = True,
        empty_track: float = 24.0,
        empty_container: tuple[float, float] = (64.0, 40.0),
        min_widget: float = 6.0,
    ) -> None:
        self.registry = registry
        self.metrics = metrics
        self.design = design
        self.empty_track = empty_track if design else 0.0
        self.empty_container = empty_container if design else (0.0, 0.0)
        self.min_widget = min_widget if design else 0.0
        self._nat: dict[str, tuple[float, float]] = {}

    # ------------------------------------------------------------- natural

    def desc(self, node: WidgetNode) -> WidgetDescriptor:
        return self.registry.get(node.type)

    def natural(self, node: WidgetNode) -> tuple[float, float]:
        cached = self._nat.get(node.uid)
        if cached is not None:
            return cached
        desc = self.desc(node)
        if desc.has_pages:
            size = self._pages_natural(node, desc)
        elif node.grid_def is not None:
            size = self._grid_natural(node, desc)
        else:
            w, h = natural_size(desc, node.props, self.metrics)
            size = (max(w, self.min_widget), max(h, self.min_widget))
        self._nat[node.uid] = size
        return size

    def _child_request(self, child: WidgetNode) -> tuple[float, float]:
        w, h = self.natural(child)
        g = child.grid or GridCell()
        px, py = _pad_pair(g.padx), _pad_pair(g.pady)
        return (w + 2 * g.ipadx + px[0] + px[1], h + 2 * g.ipady + py[0] + py[1])

    def _track_counts(self, node: WidgetNode) -> tuple[int, int]:
        gd = node.grid_def
        assert gd is not None
        rows, cols = len(gd.rows), len(gd.cols)
        for child in node.children:
            if child.grid is not None:
                rows = max(rows, child.grid.row + max(child.grid.rowspan, 1))
                cols = max(cols, child.grid.column + max(child.grid.columnspan, 1))
        return rows, cols

    def _requests(self, node: WidgetNode, nrows: int, ncols: int):
        rs: list[float] = [0.0] * nrows
        cs: list[float] = [0.0] * ncols
        r_spans: list[tuple[int, int, float]] = []
        c_spans: list[tuple[int, int, float]] = []
        used_r: set[int] = set()
        used_c: set[int] = set()
        for child in node.children:
            g = child.grid
            if g is None:
                continue
            w, h = self._child_request(child)
            rspan, cspan = max(g.rowspan, 1), max(g.columnspan, 1)
            used_r.update(range(g.row, g.row + rspan))
            used_c.update(range(g.column, g.column + cspan))
            if cspan == 1:
                cs[g.column] = max(cs[g.column], w)
            else:
                c_spans.append((g.column, cspan, w))
            if rspan == 1:
                rs[g.row] = max(rs[g.row], h)
            else:
                r_spans.append((g.row, rspan, h))
        return rs, cs, r_spans, c_spans, used_r, used_c

    def _grid_natural(self, node: WidgetNode, desc: WidgetDescriptor) -> tuple[float, float]:
        left, top, right, bottom = chrome(desc, node.props, self.metrics)
        if not node.children:
            w = _int_prop(node, "width") or self.empty_container[0]
            h = _int_prop(node, "height") or self.empty_container[1]
            return (w + left + right, h + top + bottom)
        assert node.grid_def is not None
        nrows, ncols = self._track_counts(node)
        rs, cs, r_spans, c_spans, used_r, used_c = self._requests(node, nrows, ncols)
        ghost = self.empty_track
        cols = solve_tracks(node.grid_def.cols, ncols, cs, c_spans, None, ghost=ghost, used=used_c)
        rows = solve_tracks(node.grid_def.rows, nrows, rs, r_spans, None, ghost=ghost, used=used_r)
        w, h = sum(cols) + left + right, sum(rows) + top + bottom
        if desc.mock == "labelframe":
            w = max(w, self.metrics.text_width(str(node.props.get("text", ""))) + 16 + left + right)
        return (w, h)

    def _tab_width(self, page: WidgetNode) -> float:
        text = str((page.props.get("page") or {}).get("text", "") or page.name)
        return self.metrics.text_width(text) + TAB_PAD

    def _pages_natural(self, node: WidgetNode, desc: WidgetDescriptor) -> tuple[float, float]:
        left, top, right, bottom = chrome(desc, node.props, self.metrics)
        sizes = [self.natural(p) for p in node.children]
        if desc.mock == "notebook":
            w = max([s[0] for s in sizes] + [self.empty_container[0]])
            h = max([s[1] for s in sizes] + [self.empty_container[1]])
            w = max(w, sum(self._tab_width(p) for p in node.children))
        elif node.props.get("orient", "vertical") == "horizontal":
            w = sum(s[0] for s in sizes) + SASH * max(len(sizes) - 1, 0)
            h = max([s[1] for s in sizes] + [self.empty_container[1]])
        else:
            w = max([s[0] for s in sizes] + [self.empty_container[0]])
            h = sum(s[1] for s in sizes) + SASH * max(len(sizes) - 1, 0)
        w = _int_prop(node, "width") or w
        h = _int_prop(node, "height") or h
        return (max(w, self.min_widget) + left + right, max(h, self.min_widget) + top + bottom)

    # ------------------------------------------------------------- layout

    def layout(
        self,
        form: Form,
        width: float | None = None,
        height: float | None = None,
        active_pages: dict[str, str] | None = None,
    ) -> Layout:
        """Lay out ``form`` in a ``width`` x ``height`` client area (the form size by default)."""
        self._nat = {}
        out = Layout()
        w = form.meta.size[0] if width is None else width
        h = form.meta.size[1] if height is None else height
        requested = dict(active_pages or {})
        self._place(form.root, Rect(0, 0, w, h), None, 0, out, requested)
        return out

    def _place(
        self, node: WidgetNode, rect: Rect, parent: str | None, depth: int, out: Layout, active: dict[str, str]
    ) -> None:
        out.rects[node.uid] = rect
        out.depth[node.uid] = depth
        out.parent[node.uid] = parent
        out.order.append(node.uid)
        desc = self.desc(node)
        left, top, right, bottom = chrome(desc, node.props, self.metrics)
        content = rect.shrink(left, top, right, bottom)
        out.content[node.uid] = content
        if desc.has_pages:
            self._place_pages(node, desc, rect, content, depth, out, active)
        elif node.grid_def is not None:
            self._place_grid(node, content, depth, out, active)

    def _place_grid(self, node: WidgetNode, content: Rect, depth: int, out: Layout, active: dict[str, str]) -> None:
        assert node.grid_def is not None
        nrows, ncols = self._track_counts(node)
        rs, cs, r_spans, c_spans, used_r, used_c = self._requests(node, nrows, ncols)
        ghost = self.empty_track
        cols = solve_tracks(node.grid_def.cols, ncols, cs, c_spans, content.w, ghost=ghost, used=used_c)
        rows = solve_tracks(node.grid_def.rows, nrows, rs, r_spans, content.h, ghost=ghost, used=used_r)
        geo = GridGeometry(node.uid, content, _edges(content.x, cols), _edges(content.y, rows), ghost or 24.0)
        out.grids[node.uid] = geo
        for child in node.children:
            g = child.grid
            if g is None:
                continue
            cell = geo.cell_rect(g.row, g.column, max(g.rowspan, 1), max(g.columnspan, 1))
            self._place(child, self._sticky(child, g, cell), node.uid, depth + 1, out, active)

    def _sticky(self, child: WidgetNode, g: GridCell, cell: Rect) -> Rect:
        px, py = _pad_pair(g.padx), _pad_pair(g.pady)
        inner = cell.shrink(px[0], py[0], px[1], py[1])
        nw, nh = self.natural(child)
        w = min(nw + 2 * g.ipadx, inner.w)
        h = min(nh + 2 * g.ipady, inner.h)
        sticky = g.sticky
        if "e" in sticky and "w" in sticky:
            x, w = inner.x, inner.w
        elif "w" in sticky:
            x = inner.x
        elif "e" in sticky:
            x = inner.right - w
        else:
            x = inner.x + (inner.w - w) / 2
        if "n" in sticky and "s" in sticky:
            y, h = inner.y, inner.h
        elif "n" in sticky:
            y = inner.y
        elif "s" in sticky:
            y = inner.bottom - h
        else:
            y = inner.y + (inner.h - h) / 2
        return Rect(x, y, w, h)

    def _place_pages(
        self,
        node: WidgetNode,
        desc: WidgetDescriptor,
        rect: Rect,
        content: Rect,
        depth: int,
        out: Layout,
        active: dict[str, str],
    ) -> None:
        pages = node.children
        if not pages:
            return
        if desc.mock == "notebook":
            current = active.get(node.uid)
            if current not in {p.uid for p in pages}:
                current = pages[0].uid
            out.active_pages[node.uid] = current
            tab_h = self.metrics.line_height + 7
            x = rect.x + 2
            tabs: list[tuple[str, Rect]] = []
            for page in pages:
                tw = self._tab_width(page)
                tabs.append((page.uid, Rect(x, rect.y, tw, tab_h)))
                x += tw
            out.tabs[node.uid] = tabs
            page = next(p for p in pages if p.uid == current)
            pad = parse_padding((page.props.get("page") or {}).get("padding"))
            self._place(page, content.shrink(*pad), node.uid, depth + 1, out, active)
            return
        horizontal = node.props.get("orient", "vertical") == "horizontal"
        weights = [max(int((p.props.get("page") or {}).get("weight", 0) or 0), 0) for p in pages]
        naturals = [self.natural(p) for p in pages]
        total = (content.w if horizontal else content.h) - SASH * (len(pages) - 1)
        base = [n[0] if horizontal else n[1] for n in naturals]
        extra = total - sum(base)
        tw = sum(weights)
        sizes = [
            b + (extra * w / tw if tw else (extra if i == len(pages) - 1 else 0))
            for i, (b, w) in enumerate(zip(base, weights, strict=True))
        ]
        pos = content.x if horizontal else content.y
        sashes: list[Rect] = []
        for i, (page, size) in enumerate(zip(pages, sizes, strict=True)):
            size = max(size, 0)
            r = Rect(pos, content.y, size, content.h) if horizontal else Rect(content.x, pos, content.w, size)
            self._place(page, r, node.uid, depth + 1, out, active)
            pos += size
            if i < len(pages) - 1:
                sashes.append(
                    Rect(pos, content.y, SASH, content.h) if horizontal else Rect(content.x, pos, content.w, SASH)
                )
                pos += SASH
        out.sashes[node.uid] = sashes


def _int_prop(node: WidgetNode, key: str) -> float:
    value = node.props.get(key)
    if isinstance(value, bool) or value is None:
        return 0.0
    try:
        return max(float(value), 0.0)
    except (TypeError, ValueError):
        return 0.0
