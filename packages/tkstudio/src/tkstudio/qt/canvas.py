"""The form canvas: a QGraphicsView showing a mock of the form being designed.

The whole form is painted by one item from the :class:`Layout` the mock
layout engine computes; hit testing uses the same layout. The view handles
the editing gestures: select, multi-select, drag to move (Alt swaps, Shift
targets the parent grid), drop from the palette, span handles, arrow-key
nudging, the form's resize handle, row/column header handles and the
context menu. Every change goes through :mod:`tkstudio.design.ops`.
"""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (
    QAction,
    QColor,
    QContextMenuEvent,
    QDragEnterEvent,
    QDragMoveEvent,
    QDropEvent,
    QFont,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPen,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QApplication,
    QGraphicsItem,
    QGraphicsObject,
    QGraphicsScene,
    QGraphicsView,
    QMenu,
    QStyleOptionGraphicsItem,
    QWidget,
)

from ..codegen.naming import default_handler_name
from ..design import ops
from ..design.layout import DropTarget, GridGeometry, Layout, LayoutEngine, Rect
from ..model.commands import CommandError, InsertTrack, RemoveTrack, SetEventHandler, SetFormMeta
from ..model.errors import ModelError
from .mock import QtMetrics, default_font, paint_widget, theme_for, to_qrect
from .session import FormSession

__all__ = ["WIDGET_MIME", "FormView", "Indicator"]

WIDGET_MIME = "application/x-tkstudio-widget-type"
TITLE_H = 28.0
MENU_H = 22.0
BORDER = 4.0
HANDLE = 7.0
HEADER = 12.0
SELECT_COLOR = QColor("#1e6fd9")
OK_COLOR = QColor(40, 160, 70)
BAD_COLOR = QColor(210, 50, 50)
SWAP_COLOR = QColor(230, 140, 20)


@dataclass
class Indicator:
    """What a drag would do if released now."""

    container: str
    target: DropTarget
    rect: Rect
    state: str  # "ok", "occupied", "swap", "invalid"


class FormItem(QGraphicsObject):
    def __init__(self, view: FormView) -> None:
        super().__init__()
        self.view = view
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemUsesExtendedStyleOption, False)

    def boundingRect(self) -> QRectF:
        w, h = self.view.client_size()
        top = TITLE_H + (MENU_H if self.view.session.form.menubar else 0) + BORDER
        return QRectF(
            -BORDER - HEADER - 4, -top - HEADER - 4, w + 2 * BORDER + HEADER + 40, h + top + BORDER + HEADER + 40
        )

    def paint(self, p: QPainter, option: QStyleOptionGraphicsItem, widget: QWidget | None = None) -> None:
        self.view.paint_form(p)


class FormView(QGraphicsView):
    #: Emitted with a short status message (refusals, hints).
    status = Signal(str)

    def __init__(self, session: FormSession, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.session = session
        self.font_ = default_font()
        self.metrics = QtMetrics(self.font_)
        self.engine = LayoutEngine(session.registry, self.metrics)
        self.layout_: Layout = Layout()
        self.indicator: Indicator | None = None
        self.preview_size: tuple[float, float] | None = None
        self._mode = ""
        self._press: QPointF | None = None
        self._press_uid: str | None = None
        self._span_preview: Rect | None = None
        #: Where the real tk preview put widgets that differ from the mock (Compare with preview).
        self.geometry_overlay: dict[str, Rect] = {}
        self.setScene(QGraphicsScene(self))
        self.item = FormItem(self)
        self.scene().addItem(self.item)
        self.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
        self.setAcceptDrops(True)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setBackgroundBrush(QColor("#7d8590"))
        self.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        session.changed.connect(self.relayout)
        session.selection_changed.connect(self.item.update)
        self.relayout()

    # ------------------------------------------------------------ geometry

    @property
    def form(self):
        return self.session.form

    def client_size(self) -> tuple[float, float]:
        if self.preview_size is not None:
            return self.preview_size
        return (float(self.form.meta.size[0]), float(self.form.meta.size[1]))

    def set_geometry_overlay(self, rects: dict[str, Rect]) -> None:
        self.geometry_overlay = dict(rects)
        self.item.update()

    def relayout(self) -> None:
        self.geometry_overlay = {}  # the comparison is stale once the form changes
        w, h = self.client_size()
        self.engine.registry = self.session.registry
        self.layout_ = self.engine.layout(self.form, w, h, self.session.active_pages)
        self.item.prepareGeometryChange()
        rect = self.item.boundingRect()
        self.scene().setSceneRect(rect.adjusted(-30, -30, 30, 30))
        self.item.update()

    def theme(self):
        return theme_for(self.session.project.folder.project.ttk_theme, self.font_)

    def resize_handle_rect(self) -> QRectF:
        w, h = self.client_size()
        return QRectF(w - 2, h - 2, 10, 10)

    def _span_handles(self) -> dict[str, QRectF]:
        if len(self.session.selection) != 1:
            return {}
        uid = self.session.selection[0]
        if uid == self.form.root.uid or uid not in self.layout_.rects:
            return {}
        r = to_qrect(self.layout_.rects[uid])
        s = HANDLE
        return {
            "right": QRectF(r.right() - s / 2, r.center().y() - s / 2, s, s),
            "bottom": QRectF(r.center().x() - s / 2, r.bottom() - s / 2, s, s),
            "corner": QRectF(r.right() - s / 2, r.bottom() - s / 2, s, s),
        }

    def focus_grid(self) -> GridGeometry | None:
        """The grid whose header handles are shown: the selected container's, else its parent's."""
        uid = self.session.primary or self.form.root.uid
        if uid in self.layout_.grids:
            return self.layout_.grids[uid]
        parent = self.layout_.parent.get(uid)
        while parent is not None and parent not in self.layout_.grids:
            parent = self.layout_.parent.get(parent)
        return self.layout_.grids.get(parent) if parent else None

    def _header_rects(self, geo: GridGeometry) -> list[tuple[str, int, QRectF]]:
        out: list[tuple[str, int, QRectF]] = []
        c = geo.content
        top, left = c.y - HEADER, c.x - HEADER
        if geo.uid == self.form.root.uid:
            # The root's headers sit outside the window frame.
            top = -TITLE_H - (MENU_H if self.form.menubar else 0) - BORDER - HEADER - 2
            left = -BORDER - HEADER - 2
        for i in range(geo.ncols):
            width = geo.col_edges[i + 1] - geo.col_edges[i]
            out.append(("col", i, QRectF(geo.col_edges[i], top, width, HEADER)))
        for i in range(geo.nrows):
            height = geo.row_edges[i + 1] - geo.row_edges[i]
            out.append(("row", i, QRectF(left, geo.row_edges[i], HEADER, height)))
        return out

    # ------------------------------------------------------------ painting

    def paint_form(self, p: QPainter) -> None:
        theme = self.theme()
        w, h = self.client_size()
        menu_h = MENU_H if self.form.menubar else 0.0
        frame = QRectF(-BORDER, -TITLE_H - menu_h - BORDER, w + 2 * BORDER, h + TITLE_H + menu_h + 2 * BORDER)
        p.setPen(QPen(QColor("#3c3f44")))
        p.setBrush(QColor("#2f3237"))
        p.drawRoundedRect(frame, 5, 5)
        title_rect = QRectF(frame.left() + 10, frame.top() + BORDER, frame.width() - 90, TITLE_H)
        p.setPen(QColor("#e8e8e8"))
        title_font = QFont(self.font_)
        title_font.setBold(True)
        p.setFont(title_font)
        p.drawText(
            title_rect,
            int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft),
            self.form.meta.title or self.form.meta.id,
        )
        for i, color in enumerate(("#e0443e", "#dea123", "#1aab29")):
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(color))
            p.drawEllipse(QRectF(frame.right() - 22 - i * 18, frame.top() + BORDER + 9, 11, 11))
        if menu_h:
            bar = QRectF(0, -menu_h, w, menu_h)
            p.fillRect(bar, QColor(theme.light))
            p.setPen(QColor(theme.fg))
            p.setFont(self.font_)
            x = 8.0
            for top in self.form.menubar:
                tw = self.metrics.text_width(top.label) + 14
                p.drawText(QRectF(x, bar.top(), tw, menu_h), int(Qt.AlignmentFlag.AlignCenter), top.label)
                x += tw
        p.fillRect(QRectF(0, 0, w, h), QColor(theme.bg))
        p.save()
        p.setClipRect(QRectF(0, 0, w, h))
        self._paint_widgets(p, theme)
        self._paint_grids(p)
        p.restore()
        self._paint_headers(p)
        self._paint_selection(p)
        self._paint_geometry_overlay(p)
        self._paint_indicator(p)
        p.setPen(QPen(QColor("#d0d0d0")))
        p.setBrush(QColor("#5a6270"))
        p.drawRect(self.resize_handle_rect())

    def _paint_widgets(self, p: QPainter, theme) -> None:
        for uid in self.layout_.order:
            node = self.form.find(uid)
            if node is self.form.root:
                continue
            rect = to_qrect(self.layout_.rects[uid])
            if rect.width() <= 0 or rect.height() <= 0:
                continue
            desc = self.session.registry.get(node.type)
            paint_widget(p, rect, node, desc, theme, self.layout_)
            if node.grid_def is not None and not node.children and not desc.has_pages:
                # Empty containers have no size in tk; the designer shows where they are.
                p.setPen(QPen(QColor(0, 0, 0, 90), 1, Qt.PenStyle.DashLine))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRect(rect.adjusted(0.5, 0.5, -0.5, -0.5))
                p.setPen(QColor(0, 0, 0, 110))
                p.setFont(self.font_)
                p.drawText(rect, int(Qt.AlignmentFlag.AlignCenter), node.name)

    def _paint_grids(self, p: QPainter) -> None:
        focus = self.focus_grid()
        target = self.indicator.container if self.indicator else None
        p.setBrush(Qt.BrushStyle.NoBrush)
        for uid, geo in self.layout_.grids.items():
            strong = uid == target or (focus is not None and focus.uid == uid)
            color = QColor(30, 111, 217, 120) if strong else QColor(0, 0, 0, 38)
            p.setPen(QPen(color, 1, Qt.PenStyle.DashLine))
            c = geo.content
            top, bottom = geo.row_edges[0], geo.row_edges[-1]
            left, right = geo.col_edges[0], geo.col_edges[-1]
            for x in geo.col_edges[1:-1]:
                p.drawLine(QPointF(x, top), QPointF(x, bottom))
            for y in geo.row_edges[1:-1]:
                p.drawLine(QPointF(left, y), QPointF(right, y))
            if strong:
                p.drawRect(QRectF(left, top, right - left, bottom - top))
                ghost = QPen(color, 1, Qt.PenStyle.DotLine)
                p.setPen(ghost)
                if right + geo.ghost <= c.right + 0.5:
                    p.drawRect(QRectF(right, top, geo.ghost, bottom - top))
                if bottom + geo.ghost <= c.bottom + 0.5:
                    p.drawRect(QRectF(left, bottom, right - left, geo.ghost))

    def _paint_headers(self, p: QPainter) -> None:
        geo = self.focus_grid()
        if geo is None or self._mode in ("move", "palette"):
            return
        node = self.form.find(geo.uid)
        assert node.grid_def is not None
        small = QFont(self.font_)
        small.setPointSizeF(max(self.font_.pointSizeF() - 2, 6))
        p.setFont(small)
        for axis, i, rect in self._header_rects(geo):
            tracks = node.grid_def.rows if axis == "row" else node.grid_def.cols
            weight = tracks[i].weight if i < len(tracks) else 0
            p.setPen(QPen(QColor(30, 111, 217, 160)))
            p.setBrush(QColor(30, 111, 217, 70 if weight else 30))
            p.drawRect(rect.adjusted(0.5, 0.5, -0.5, -0.5))
            p.setPen(QColor("#ffffff") if weight else QColor("#1a3f73"))
            label = f"{i}" + (f"·{weight}" if weight else "")
            p.drawText(rect, int(Qt.AlignmentFlag.AlignCenter), label)

    def _paint_geometry_overlay(self, p: QPainter) -> None:
        if not self.geometry_overlay:
            return
        small = QFont(self.font_)
        small.setPointSizeF(max(self.font_.pointSizeF() - 2, 6))
        p.setFont(small)
        p.setBrush(Qt.BrushStyle.NoBrush)
        for uid, rect in self.geometry_overlay.items():
            r = to_qrect(rect)
            p.setPen(QPen(QColor("#d93025"), 1.5, Qt.PenStyle.DashLine))
            p.drawRect(r.adjusted(0.5, 0.5, -0.5, -0.5))
            name = self.form.find(uid).name if self.form.contains(uid) else uid
            p.setPen(QColor("#d93025"))
            p.drawText(QPointF(r.left() + 2, r.bottom() - 2), f"tk: {name}")

    def _paint_selection(self, p: QPainter) -> None:
        sel = self.session.selection
        for uid in sel:
            if uid not in self.layout_.rects:
                continue
            r = to_qrect(self.layout_.rects[uid])
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(SELECT_COLOR, 2 if uid == self.session.primary else 1))
            p.drawRect(r.adjusted(-1, -1, 1, 1))
        for rect in self._span_handles().values():
            p.setPen(QPen(QColor("#ffffff")))
            p.setBrush(SELECT_COLOR)
            p.drawRect(rect)
        if self._span_preview is not None:
            p.setPen(QPen(SELECT_COLOR, 2, Qt.PenStyle.DashLine))
            p.setBrush(QColor(30, 111, 217, 40))
            p.drawRect(to_qrect(self._span_preview))

    def _paint_indicator(self, p: QPainter) -> None:
        ind = self.indicator
        if ind is None:
            return
        color = {"ok": OK_COLOR, "swap": SWAP_COLOR}.get(ind.state, BAD_COLOR)
        r = to_qrect(ind.rect)
        if ind.target.is_insert:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(color)
            p.drawRect(r)
        else:
            fill = QColor(color)
            fill.setAlpha(60)
            p.setPen(QPen(color, 2))
            p.setBrush(fill)
            p.drawRect(r.adjusted(1, 1, -1, -1))

    # ------------------------------------------------------------ targets

    def compute_indicator(
        self, pos: QPointF, moving: str | None = None, *, parent_grid: bool = False, swap: bool = False
    ) -> Indicator | None:
        exclude = [moving] if moving else []
        geo = self.layout_.grid_at(pos.x(), pos.y(), exclude)
        if geo is None:
            return None
        if parent_grid:
            parent = self.layout_.parent.get(geo.uid)
            while parent is not None and parent not in self.layout_.grids:
                parent = self.layout_.parent.get(parent)
            if parent is not None and parent not in exclude:
                geo = self.layout_.grids[parent]
        target = geo.hit(pos.x(), pos.y())
        container = self.form.find(geo.uid)
        rs = cs = 1
        if moving:
            g = self.form.find(moving).grid
            if g is not None:
                rs, cs = g.rowspan, g.columnspan
        if target.kind == "insert_col":
            x = geo.col_edges[target.col] if target.col <= geo.ncols else geo.col_edges[-1]
            rect = Rect(x - 2, geo.content.y, 4, max(geo.row_edges[-1], geo.content.bottom) - geo.content.y)
            return Indicator(geo.uid, target, rect, "ok")
        if target.kind == "insert_row":
            y = geo.row_edges[target.row] if target.row <= geo.nrows else geo.row_edges[-1]
            rect = Rect(geo.content.x, y - 2, max(geo.col_edges[-1], geo.content.right) - geo.content.x, 4)
            return Indicator(geo.uid, target, rect, "ok")
        rect = geo.cell_rect(target.row, target.col, rs, cs)
        occ = ops.occupancy(container, ignore=exclude)
        blockers = {
            occ[(r, c)]
            for r in range(target.row, target.row + rs)
            for c in range(target.col, target.col + cs)
            if (r, c) in occ
        }
        if not blockers:
            state = "ok"
        elif swap and moving and len(blockers) == 1:
            state = "swap"
        else:
            state = "occupied"
        return Indicator(geo.uid, target, rect, state)

    # ------------------------------------------------------------ palette DnD

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasFormat(WIDGET_MIME):
            self._mode = "palette"
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event: QDragMoveEvent) -> None:
        if not event.mimeData().hasFormat(WIDGET_MIME):
            return super().dragMoveEvent(event)
        pos = self.mapToScene(event.position().toPoint())
        mods = event.modifiers()
        self.indicator = self.compute_indicator(pos, parent_grid=bool(mods & Qt.KeyboardModifier.ShiftModifier))
        self.item.update()
        if self.indicator is not None and self.indicator.state == "ok":
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragLeaveEvent(self, event) -> None:
        self.indicator = None
        self._mode = ""
        self.item.update()

    def dropEvent(self, event: QDropEvent) -> None:
        if not event.mimeData().hasFormat(WIDGET_MIME):
            return super().dropEvent(event)
        type_id = bytes(event.mimeData().data(WIDGET_MIME).data()).decode()
        pos = self.mapToScene(event.position().toPoint())
        parent_grid = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        self.indicator = None
        self._mode = ""
        if self.drop_new(type_id, pos, parent_grid=parent_grid):
            event.acceptProposedAction()
        self.item.update()

    def drop_new(self, type_id: str, pos: QPointF, *, parent_grid: bool = False) -> bool:
        """Create a widget of ``type_id`` at scene position ``pos`` (also used by tests)."""
        ind = self.compute_indicator(pos, parent_grid=parent_grid)
        if ind is None:
            return False
        node = self.session.run(
            ops.drop_new, self.session.stack, self.form, self.session.registry, type_id, ind.container, ind.target
        )
        if node is None:
            return False
        self.session.select(node.uid)
        self.setFocus()
        return True

    # ------------------------------------------------------------ mouse

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return super().mousePressEvent(event)
        pos = self.mapToScene(event.position().toPoint())
        self._press = pos
        mods = event.modifiers()
        if self.resize_handle_rect().contains(pos):
            self._mode = "resize_form"
            return
        for name, rect in self._span_handles().items():
            if rect.adjusted(-2, -2, 2, 2).contains(pos):
                self._mode = f"span:{name}"
                return
        geo = self.focus_grid()
        if geo is not None:
            for axis, index, rect in self._header_rects(geo):
                if rect.contains(pos):
                    self._mode = ""
                    self.track_menu(geo.uid, axis, index, event.globalPosition().toPoint())
                    return
        tab = self.layout_.tab_at(pos.x(), pos.y())
        if tab is not None:
            self.session.set_active_page(*tab)
            self.session.select(tab[1])
            self._mode = ""
            return
        uid = self.layout_.widget_at(pos.x(), pos.y())
        if uid is None:
            self.session.select([])
            self._mode = ""
            return
        if mods & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier):
            self.session.toggle(uid)
            self._mode = ""
            return
        if uid not in self.session.selection:
            self.session.select(uid)
        else:
            self.session.select([*[u for u in self.session.selection if u != uid], uid])
        self._press_uid = uid
        self._mode = "press"

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        pos = self.mapToScene(event.position().toPoint())
        mods = event.modifiers()
        if self._mode == "resize_form":
            self.preview_size = (max(pos.x(), 40.0), max(pos.y(), 30.0))
            self.relayout()
            return
        if self._mode.startswith("span:"):
            self._span_preview = self._span_rect(pos, self._mode[5:])
            self.item.update()
            return
        if (
            self._mode == "press"
            and self._press is not None
            and self._press_uid not in (None, self.form.root.uid)
            and (pos - self._press).manhattanLength() >= QApplication.startDragDistance()
        ):
            self._mode = "move"
        if self._mode == "move":
            self.indicator = self.compute_indicator(
                pos,
                self._press_uid,
                parent_grid=bool(mods & Qt.KeyboardModifier.ShiftModifier),
                swap=bool(mods & Qt.KeyboardModifier.AltModifier),
            )
            self.item.update()
            return
        self._update_cursor(pos)

    def _update_cursor(self, pos: QPointF) -> None:
        if self.resize_handle_rect().contains(pos) or self._span_handles().get("corner", QRectF()).contains(pos):
            self.viewport().setCursor(Qt.CursorShape.SizeFDiagCursor)
        elif self._span_handles().get("right", QRectF()).contains(pos):
            self.viewport().setCursor(Qt.CursorShape.SizeHorCursor)
        elif self._span_handles().get("bottom", QRectF()).contains(pos):
            self.viewport().setCursor(Qt.CursorShape.SizeVerCursor)
        else:
            self.viewport().unsetCursor()

    def _span_cells(self, pos: QPointF, which: str) -> tuple[int, int] | None:
        uid = self.session.primary
        if uid is None:
            return None
        node = self.form.find(uid)
        parent = self.layout_.parent.get(uid)
        if node.grid is None or parent not in self.layout_.grids:
            return None
        geo = self.layout_.grids[parent]
        g = node.grid
        rowspan, colspan = g.rowspan, g.columnspan
        if which in ("right", "corner"):
            colspan = max(geo.track_at("col", pos.x()) - g.column + 1, 1)
        if which in ("bottom", "corner"):
            rowspan = max(geo.track_at("row", pos.y()) - g.row + 1, 1)
        return rowspan, colspan

    def _span_rect(self, pos: QPointF, which: str) -> Rect | None:
        spans = self._span_cells(pos, which)
        uid = self.session.primary
        if spans is None or uid is None:
            return None
        g = self.form.find(uid).grid
        assert g is not None
        geo = self.layout_.grids[self.layout_.parent[uid]]  # type: ignore[index]
        return geo.cell_rect(g.row, g.column, spans[0], spans[1])

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return super().mouseReleaseEvent(event)
        pos = self.mapToScene(event.position().toPoint())
        mode, self._mode = self._mode, ""
        if mode == "resize_form" and self.preview_size is not None:
            size = (round(self.preview_size[0]), round(self.preview_size[1]))
            self.preview_size = None
            if size != tuple(self.form.meta.size):
                self.session.push(SetFormMeta(self.form, "size", size))
            self.relayout()
        elif mode.startswith("span:"):
            spans = self._span_cells(pos, mode[5:])
            self._span_preview = None
            uid = self.session.primary
            if spans is not None and uid is not None:
                self.session.run(ops.set_span, self.session.stack, self.form, uid, spans[0], spans[1])
            self.item.update()
        elif mode == "move":
            mods = event.modifiers()
            ind = self.compute_indicator(
                pos,
                self._press_uid,
                parent_grid=bool(mods & Qt.KeyboardModifier.ShiftModifier),
                swap=bool(mods & Qt.KeyboardModifier.AltModifier),
            )
            self.indicator = None
            if ind is not None and self._press_uid is not None:
                self.move_to(self._press_uid, ind, swap=ind.state == "swap")
            self.item.update()
        self._press = None
        self._press_uid = None

    def move_to(self, uid: str, ind: Indicator, *, swap: bool = False) -> bool:
        if ind.state == "occupied":
            self.status.emit("That cell is occupied. Hold Alt to swap.")
            return False
        result = self.session.run(
            ops.move_widget,
            self.session.stack,
            self.form,
            self.session.registry,
            uid,
            ind.container,
            ind.target,
            swap=swap,
        )
        return result is not None or not self.session.stack.can_redo()

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        pos = self.mapToScene(event.position().toPoint())
        uid = self.layout_.widget_at(pos.x(), pos.y())
        if uid is not None:
            self.bind_default_event(uid)

    def bind_default_event(self, uid: str) -> str | None:
        """Bind the widget's default event to ``on_<name>_<event>`` unless already bound.

        Shows the Events tab and asks the window to open the handler, which
        adds its stub to the logic file if needed. Returns the handler name.
        """
        node = self.form.find(uid)
        desc = self.session.registry.get(node.type)
        if node is self.form.root:
            event_name = "opened"
        else:
            ev = desc.default_event
            if ev is None:
                self.status.emit(f"{desc.display} has no default event.")
                return None
            event_name = ev.name
        binding = node.events.get(event_name)
        handler = binding.handler if binding and binding.handler else None
        if handler is None:
            handler = default_handler_name(node.name, event_name)
            self.session.push(SetEventHandler(self.form, uid, event_name, handler))
        self.session.select(uid)
        self.session.events_requested.emit(uid)
        self.session.handler_requested.emit(handler, "")
        return handler

    # ------------------------------------------------------------ keys, wheel, menu

    def keyPressEvent(self, event: QKeyEvent) -> None:
        key = event.key()
        moves = {Qt.Key.Key_Left: (0, -1), Qt.Key.Key_Right: (0, 1), Qt.Key.Key_Up: (-1, 0), Qt.Key.Key_Down: (1, 0)}
        if key in moves and self.session.primary:
            dr, dc = moves[key]
            self.nudge_selection(dr, dc)
            return
        if key == Qt.Key.Key_Escape:
            uid = self.session.primary
            parent = self.form.parent_of(uid) if uid else None
            self.session.select(parent.uid if parent else [])
            return
        super().keyPressEvent(event)

    def nudge_selection(self, drow: int, dcol: int) -> None:
        """Move the selected widgets by one cell; widgets are moved in the order that avoids collisions."""
        uids = [u for u in self.session.selection if u != self.form.root.uid]

        def key(uid: str) -> tuple[int, int]:
            g = self.form.find(uid).grid
            assert g is not None
            return (-(g.row * drow), -(g.column * dcol))

        stack = self.session.stack
        stack.begin_macro("Nudge")
        try:
            for uid in sorted(uids, key=key):
                ops.nudge(stack, self.form, uid, drow, dcol)
        except (CommandError, ModelError) as exc:
            stack.abort_macro()
            self.status.emit(str(exc))
            return
        stack.end_macro()

    def wheelEvent(self, event: QWheelEvent) -> None:
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            factor = 1.15 if event.angleDelta().y() > 0 else 1 / 1.15
            scale = self.transform().m11() * factor
            if 0.25 <= scale <= 4:
                self.scale(factor, factor)
            return
        super().wheelEvent(event)

    def reset_zoom(self) -> None:
        self.resetTransform()

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        pos = self.mapToScene(event.pos())
        uid = self.layout_.widget_at(pos.x(), pos.y())
        if uid is not None and uid not in self.session.selection:
            self.session.select(uid)
        menu = self.build_context_menu(pos)
        menu.exec(event.globalPos())

    def build_context_menu(self, pos: QPointF) -> QMenu:
        menu = QMenu(self)
        geo = self.layout_.grid_at(pos.x(), pos.y())
        uid = self.session.primary
        if geo is not None:
            row = min(geo.track_at("row", pos.y()), geo.nrows)
            col = min(geo.track_at("col", pos.x()), geo.ncols)
            node = self.form.find(geo.uid)
            stack = self.session.stack
            menu.addSection(f"Grid of {node.name} (row {row}, column {col})")
            self._add(menu, "Insert row above", lambda: self.session.push(InsertTrack(self.form, geo.uid, "row", row)))
            self._add(
                menu,
                "Insert row below",
                lambda: self.session.push(
                    InsertTrack(self.form, geo.uid, "row", min(row + 1, len(node.grid_def.rows)))
                ),
            )
            self._add(
                menu, "Insert column left", lambda: self.session.push(InsertTrack(self.form, geo.uid, "col", col))
            )
            self._add(
                menu,
                "Insert column right",
                lambda: self.session.push(
                    InsertTrack(self.form, geo.uid, "col", min(col + 1, len(node.grid_def.cols)))
                ),
            )
            menu.addSeparator()
            if row < len(node.grid_def.rows):
                self._add(menu, "Delete row", lambda: self.session.push(RemoveTrack(self.form, geo.uid, "row", row)))
                w = node.grid_def.rows[row].weight
                self._add(
                    menu,
                    "Row: fixed size" if w else "Row: stretch",
                    lambda: self.session.run(
                        ops.set_track_weight, stack, self.form, geo.uid, "row", row, 0 if w else 1
                    ),
                )
            if col < len(node.grid_def.cols):
                self._add(menu, "Delete column", lambda: self.session.push(RemoveTrack(self.form, geo.uid, "col", col)))
                w2 = node.grid_def.cols[col].weight
                self._add(
                    menu,
                    "Column: fixed size" if w2 else "Column: stretch",
                    lambda: self.session.run(
                        ops.set_track_weight, stack, self.form, geo.uid, "col", col, 0 if w2 else 1
                    ),
                )
        if uid is not None and uid != self.form.root.uid:
            node = self.form.find(uid)
            desc = self.session.registry.get(node.type)
            menu.addSection(node.name)
            if desc.has_pages:
                self._add(menu, "Add page", lambda: self._add_page(uid))
            parent = self.form.parent_of(uid)
            if parent is not None and self.session.registry.get(parent.type).has_pages:
                self._add(menu, "Add page", lambda: self._add_page(parent.uid))
            for how, label in (("fill_x", "Fill horizontally"), ("fill_y", "Fill vertically")):
                self._add(
                    menu,
                    label,
                    lambda how=how: self.session.run(
                        ops.align, self.session.stack, self.form, list(self.session.selection), how
                    ),
                )
            if desc.default_event is not None:
                self._add(menu, f"Bind {desc.default_event.name}", lambda: self.bind_default_event(uid))
            self._add(menu, "Select parent", lambda: self.session.select(self.form.parent_of(uid).uid))
            self._add(menu, "Delete", self.session.delete_selection)
        return menu

    def _add(self, menu: QMenu, text: str, fn) -> QAction:
        act = menu.addAction(text)
        act.triggered.connect(lambda _checked=False: fn())
        return act

    def _add_page(self, container_uid: str) -> None:
        page = self.session.run(ops.add_page, self.session.stack, self.form, self.session.registry, container_uid)
        if page is not None:
            self.session.set_active_page(container_uid, page.uid)
            self.session.select(page.uid)

    def track_menu(self, container_uid: str, axis: str, index: int, global_pos) -> None:
        menu = self.build_track_menu(container_uid, axis, index)
        menu.exec(global_pos)

    def build_track_menu(self, container_uid: str, axis: str, index: int) -> QMenu:
        node = self.form.find(container_uid)
        assert node.grid_def is not None
        tracks = node.grid_def.rows if axis == "row" else node.grid_def.cols
        word = "Row" if axis == "row" else "Column"
        menu = QMenu(self)
        menu.addSection(f"{word} {index}")
        current = tracks[index].weight if index < len(tracks) else 0
        for w in (0, 1, 2, 3):
            act = self._add(
                menu,
                f"Weight {w}" + (" (fixed)" if w == 0 else ""),
                lambda w=w: self.session.run(
                    ops.set_track_weight, self.session.stack, self.form, container_uid, axis, index, w
                ),
            )
            act.setCheckable(True)
            act.setChecked(w == current)
        menu.addSeparator()
        before, after = ("above", "below") if axis == "row" else ("left", "right")
        self._add(
            menu,
            f"Insert {word.lower()} {before}",
            lambda: self.session.push(InsertTrack(self.form, container_uid, axis, index)),
        )
        self._add(
            menu,
            f"Insert {word.lower()} {after}",
            lambda: self.session.push(InsertTrack(self.form, container_uid, axis, min(index + 1, len(tracks)))),
        )
        if index < len(tracks):
            self._add(
                menu,
                f"Delete {word.lower()}",
                lambda: self.session.push(RemoveTrack(self.form, container_uid, axis, index)),
            )
        return menu
