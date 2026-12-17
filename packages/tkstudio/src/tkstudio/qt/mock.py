"""Qt painters that draw tk/ttk look-alikes on the mock canvas.

Each painter draws one widget into its layout rectangle. The look follows the
ttk ``clam`` theme (the default for new projects); other themes get a lighter
background but the same shapes. Painters only read the widget's properties,
never the user's code, and unknown types fall back to a labelled box.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QFontMetrics, QLinearGradient, QPainter, QPainterPath, QPen, QPolygonF

from ..design.layout import Layout, Rect
from ..model.form import WidgetNode
from ..widgets.descriptor import WidgetDescriptor

__all__ = ["QtMetrics", "Theme", "paint_widget", "parse_tk_font", "theme_for", "to_qrect"]


@dataclass
class Theme:
    name: str = "clam"
    bg: str = "#dcdad5"
    light: str = "#eeebe7"
    dark: str = "#9e9a91"
    darker: str = "#4a4a4a"
    fieldbg: str = "#ffffff"
    select: str = "#4a6984"
    fg: str = "#000000"
    disabled: str = "#999999"
    trough: str = "#bab5ab"
    font: QFont = field(default_factory=lambda: default_font())


def theme_for(name: str, font: QFont | None = None) -> Theme:
    font = font or default_font()
    if name in ("clam", ""):
        return Theme("clam", font=font)
    if name in ("vista", "winnative", "xpnative"):
        return Theme(
            name,
            bg="#f0f0f0",
            light="#ffffff",
            dark="#adadad",
            darker="#707070",
            trough="#e6e6e6",
            select="#0078d7",
            font=font,
        )
    if name == "alt":
        return Theme(name, bg="#d9d9d9", light="#ffffff", dark="#a3a3a3", darker="#6b6b6b", trough="#c3c3c3", font=font)
    return Theme(name, bg="#d9d9d9", light="#ffffff", dark="#a3a3a3", darker="#6b6b6b", trough="#c3c3c3", font=font)


def default_font() -> QFont:
    font = QFont()
    font.setPointSize(9)
    return font


class QtMetrics:
    """:class:`tkstudio.widgets.sizes.Metrics` backed by real Qt font metrics."""

    def __init__(self, font: QFont) -> None:
        self.font = font
        fm = QFontMetrics(font)
        self.avg_char = max(fm.horizontalAdvance("0"), 1)
        self.line_height = fm.height()
        self._cache: dict[str | None, QFontMetrics] = {None: fm}

    def text_width(self, text: str, font: str | None = None) -> int:
        fm = self._cache.get(font)
        if fm is None:
            fm = QFontMetrics(parse_tk_font(font, self.font))
            self._cache[font] = fm
        lines = str(text).split("\n")
        return max(fm.horizontalAdvance(line) for line in lines) if lines else 0


def parse_tk_font(spec: Any, base: QFont) -> QFont:
    """A Qt font for a tk font description such as ``"{Segoe UI} 10 bold"`` or ``("Arial", 12)``."""
    font = QFont(base)
    if not spec:
        return font
    if isinstance(spec, (list, tuple)):
        parts = [str(p) for p in spec]
    else:
        text = str(spec).strip()
        parts = []
        if text.startswith("{"):
            end = text.find("}")
            parts.append(text[1:end])
            text = text[end + 1 :]
        parts.extend(text.split())
    named = {"TkDefaultFont", "TkTextFont", "TkFixedFont", "TkHeadingFont", "TkMenuFont", "TkCaptionFont"}
    if parts and parts[0] not in named:
        font.setFamily(parts[0])
    elif parts and parts[0] == "TkFixedFont":
        font.setFamily("Courier New")
        font.setStyleHint(QFont.StyleHint.Monospace)
    for part in parts[1:]:
        if part.lstrip("-").isdigit():
            size = int(part)
            if size > 0:
                font.setPointSize(size)
            elif size < 0:
                font.setPixelSize(-size)
        elif part == "bold":
            font.setBold(True)
        elif part == "italic":
            font.setItalic(True)
        elif part == "underline":
            font.setUnderline(True)
        elif part == "overstrike":
            font.setStrikeOut(True)
    return font


def to_qrect(r: Rect) -> QRectF:
    return QRectF(r.x, r.y, r.w, r.h)


@dataclass
class PaintContext:
    theme: Theme
    layout: Layout
    node: WidgetNode
    desc: WidgetDescriptor

    @property
    def props(self) -> dict[str, Any]:
        return self.node.props

    def color(self, key: str, default: str) -> QColor:
        value = self.props.get(key)
        if value:
            c = QColor(str(value))
            if c.isValid():
                return c
        return QColor(default)

    @property
    def disabled(self) -> bool:
        return self.props.get("state") == "disabled"

    @property
    def font(self) -> QFont:
        return parse_tk_font(self.props.get("font"), self.theme.font)

    def text_color(self) -> QColor:
        if self.disabled:
            return QColor(self.theme.disabled)
        return self.color("foreground", self.theme.fg)


Painter = Callable[[QPainter, QRectF, PaintContext], None]
PAINTERS: dict[str, Painter] = {}


def painter(*names: str) -> Callable[[Painter], Painter]:
    def register(fn: Painter) -> Painter:
        for name in names:
            PAINTERS[name] = fn
        return fn

    return register


def paint_widget(
    p: QPainter, rect: QRectF, node: WidgetNode, desc: WidgetDescriptor, theme: Theme, layout: Layout
) -> None:
    ctx = PaintContext(theme, layout, node, desc)
    fn = PAINTERS.get(desc.mock, _generic)
    p.save()
    try:
        fn(p, rect, ctx)
    finally:
        p.restore()


# ---------------------------------------------------------------- helpers


def _bevel(p: QPainter, r: QRectF, light: QColor, dark: QColor, width: int = 1) -> None:
    for i in range(width):
        rr = r.adjusted(i, i, -i - 1, -i - 1)
        p.setPen(light)
        p.drawLine(rr.topLeft(), rr.topRight())
        p.drawLine(rr.topLeft(), rr.bottomLeft())
        p.setPen(dark)
        p.drawLine(rr.bottomLeft(), rr.bottomRight())
        p.drawLine(rr.topRight(), rr.bottomRight())


def _relief(p: QPainter, r: QRectF, relief: str | None, bw: int, theme: Theme) -> None:
    if not relief or relief == "flat" or bw <= 0:
        return
    light, dark = QColor(theme.light), QColor(theme.dark)
    if relief == "raised":
        _bevel(p, r, light, QColor(theme.darker), bw)
    elif relief == "sunken":
        _bevel(p, r, QColor(theme.darker), light, bw)
    elif relief in ("groove", "ridge"):
        a, b = (dark, light) if relief == "groove" else (light, dark)
        _bevel(p, r, a, b, 1)
        _bevel(p, r.adjusted(1, 1, -1, -1), b, a, 1)
    elif relief == "solid":
        p.setPen(QPen(QColor("#000000"), bw))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(r.adjusted(bw / 2, bw / 2, -bw / 2, -bw / 2))


def _int(ctx: PaintContext, key: str, default: int) -> int:
    try:
        return int(float(ctx.props.get(key, default)))
    except (TypeError, ValueError):
        return default


def _text(
    p: QPainter, r: QRectF, text: str, ctx: PaintContext, align: Qt.AlignmentFlag = Qt.AlignmentFlag.AlignCenter
) -> None:
    p.setFont(ctx.font)
    p.setPen(ctx.text_color())
    p.drawText(r, int(align | Qt.AlignmentFlag.AlignVCenter) | int(Qt.TextFlag.TextDontClip), text)


def _anchor_align(anchor: str | None, default: Qt.AlignmentFlag) -> Qt.AlignmentFlag:
    if not anchor:
        return default
    h = (
        Qt.AlignmentFlag.AlignLeft
        if "w" in anchor
        else Qt.AlignmentFlag.AlignRight
        if "e" in anchor
        else Qt.AlignmentFlag.AlignHCenter
    )
    return h


def _button_face(p: QPainter, r: QRectF, theme: Theme, *, pressed: bool = False) -> None:
    grad = QLinearGradient(r.topLeft(), r.bottomLeft())
    grad.setColorAt(0, QColor(theme.light))
    grad.setColorAt(1, QColor(theme.bg))
    p.setBrush(QBrush(grad))
    p.setPen(QPen(QColor(theme.dark)))
    p.drawRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), 2, 2)


def _field(p: QPainter, r: QRectF, ctx: PaintContext) -> None:
    bg = (
        QColor(ctx.theme.bg)
        if ctx.disabled or ctx.props.get("state") == "readonly"
        else ctx.color("background" if ctx.desc.type_id.startswith("tk.") else "fieldbackground", ctx.theme.fieldbg)
    )
    p.setBrush(bg)
    p.setPen(QPen(QColor(ctx.theme.dark)))
    p.drawRect(r.adjusted(0.5, 0.5, -0.5, -0.5))


def _arrow(p: QPainter, c: QPointF, size: float, down: bool, color: QColor) -> None:
    s = size
    pts = [QPointF(c.x() - s, c.y() - s / 2), QPointF(c.x() + s, c.y() - s / 2), QPointF(c.x(), c.y() + s / 2)]
    if not down:
        pts = [QPointF(c.x() - s, c.y() + s / 2), QPointF(c.x() + s, c.y() + s / 2), QPointF(c.x(), c.y() - s / 2)]
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(color)
    p.drawPolygon(QPolygonF(pts))


def _scrollbars(p: QPainter, r: QRectF, ctx: PaintContext) -> QRectF:
    """Draw scrollbars for the ``scroll`` property; return the remaining area."""
    mode = ctx.props.get("scroll", "none")
    sb = 16
    inner = QRectF(r)
    theme = ctx.theme
    if mode in ("y", "both"):
        bar = QRectF(r.right() - sb, r.top(), sb, r.height() - (sb if mode == "both" else 0))
        p.fillRect(bar, QColor(theme.trough))
        thumb = QRectF(bar.left() + 2, bar.top() + sb, sb - 4, max(bar.height() / 3, 10))
        _button_face(p, thumb, theme)
        _arrow(p, QPointF(bar.center().x(), bar.top() + sb / 2), 3, False, QColor(theme.darker))
        _arrow(p, QPointF(bar.center().x(), bar.bottom() - sb / 2), 3, True, QColor(theme.darker))
        inner.setRight(bar.left())
    if mode in ("x", "both"):
        bar = QRectF(r.left(), r.bottom() - sb, r.width() - (sb if mode == "both" else 0), sb)
        p.fillRect(bar, QColor(theme.trough))
        thumb = QRectF(bar.left() + sb, bar.top() + 2, max(bar.width() / 3, 10), sb - 4)
        _button_face(p, thumb, theme)
        inner.setBottom(bar.top())
    if mode == "both":
        p.fillRect(QRectF(r.right() - sb, r.bottom() - sb, sb, sb), QColor(theme.bg))
    return inner


# ---------------------------------------------------------------- painters


def _generic(p: QPainter, r: QRectF, ctx: PaintContext) -> None:
    p.setBrush(QColor("#f4f1ea"))
    p.setPen(QPen(QColor("#8a7f6a"), 1, Qt.PenStyle.DashLine))
    p.drawRect(r.adjusted(0.5, 0.5, -0.5, -0.5))
    p.setPen(QColor("#5a5040"))
    p.setFont(ctx.theme.font)
    p.drawText(r, int(Qt.AlignmentFlag.AlignCenter), ctx.desc.display)


@painter("plot")
def _plot(p: QPainter, r: QRectF, ctx: PaintContext) -> None:
    """A figure placeholder: axes boxes with a sample curve, labels and an optional toolbar strip."""
    p.fillRect(r, QColor("#ffffff"))
    p.setPen(QPen(QColor("#b0b0b0"), 1))
    p.drawRect(r.adjusted(0.5, 0.5, -0.5, -0.5))
    area = QRectF(r)
    if ctx.props.get("toolbar"):
        bar = QRectF(r.left(), r.bottom() - 36, r.width(), 36)
        p.fillRect(bar.adjusted(1, 0, -1, -1), QColor(ctx.theme.bg))
        p.setPen(QColor("#707070"))
        p.setFont(ctx.theme.font)
        p.drawText(
            bar.adjusted(8, 0, 0, 0), int(Qt.AlignmentFlag.AlignVCenter), "Home   Back   Forward   Pan   Zoom   Save"
        )
        area.setBottom(bar.top())
    rows, cols = max(_int(ctx, "rows", 1), 1), max(_int(ctx, "cols", 1), 1)
    title = str(ctx.props.get("title") or "")
    top = 22 if title else 8
    if title:
        p.setPen(QColor("#202020"))
        p.setFont(ctx.theme.font)
        p.drawText(QRectF(area.left(), area.top() + 4, area.width(), 16), int(Qt.AlignmentFlag.AlignCenter), title)
    grid_area = area.adjusted(44, top, -12, -34)
    cw, ch = grid_area.width() / cols, grid_area.height() / rows
    for i in range(rows):
        for j in range(cols):
            box = QRectF(grid_area.left() + j * cw, grid_area.top() + i * ch, cw, ch).adjusted(4, 4, -4, -4)
            if box.width() < 8 or box.height() < 8:
                continue
            if ctx.props.get("grid"):
                p.setPen(QPen(QColor("#e2e2e2"), 1))
                for k in range(1, 4):
                    x = box.left() + box.width() * k / 4
                    y = box.top() + box.height() * k / 4
                    p.drawLine(QPointF(x, box.top()), QPointF(x, box.bottom()))
                    p.drawLine(QPointF(box.left(), y), QPointF(box.right(), y))
            p.setPen(QPen(QColor("#303030"), 1))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(box)
            path = QPainterPath()
            steps = 40
            for k in range(steps + 1):
                t = k / steps
                x = box.left() + t * box.width()
                y = box.center().y() - math.sin(t * 2 * math.pi) * box.height() * 0.32
                if k == 0:
                    path.moveTo(x, y)
                else:
                    path.lineTo(x, y)
            p.setPen(QPen(QColor("#1f77b4"), 1.5))
            p.drawPath(path)
    p.setPen(QColor("#404040"))
    p.setFont(ctx.theme.font)
    if ctx.props.get("xlabel"):
        p.drawText(
            QRectF(area.left(), area.bottom() - 22, area.width(), 18),
            int(Qt.AlignmentFlag.AlignCenter),
            str(ctx.props["xlabel"]),
        )
    if ctx.props.get("ylabel"):
        p.save()
        p.translate(area.left() + 14, area.center().y())
        p.rotate(-90)
        p.drawText(
            QRectF(-area.height() / 2, -9, area.height(), 18),
            int(Qt.AlignmentFlag.AlignCenter),
            str(ctx.props["ylabel"]),
        )
        p.restore()


@painter("frame")
def _frame(p: QPainter, r: QRectF, ctx: PaintContext) -> None:
    if ctx.props.get("background"):
        p.fillRect(r, ctx.color("background", ctx.theme.bg))
    _relief(p, r, ctx.props.get("relief"), _int(ctx, "borderwidth", 2 if ctx.props.get("relief") else 0), ctx.theme)


@painter("labelframe")
def _labelframe(p: QPainter, r: QRectF, ctx: PaintContext) -> None:
    if ctx.props.get("background"):
        p.fillRect(r, ctx.color("background", ctx.theme.bg))
    fm = QFontMetrics(ctx.font)
    text = str(ctx.props.get("text", "") or "")
    half = fm.height() / 2
    box = r.adjusted(0.5, half, -0.5, -0.5)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QColor(ctx.theme.dark))
    p.drawRect(box)
    p.setPen(QColor(ctx.theme.light))
    p.drawRect(box.adjusted(1, 1, -1, -1))
    if text:
        anchor = ctx.props.get("labelanchor") or "nw"
        tw = fm.horizontalAdvance(text) + 6
        x = (
            r.left() + 8
            if "w" in anchor[1:] or anchor in ("nw", "sw")
            else r.right() - 8 - tw
            if "e" in anchor
            else r.center().x() - tw / 2
        )
        label = QRectF(x, r.top(), tw, fm.height())
        p.fillRect(label, ctx.color("background", ctx.theme.bg))
        _text(p, label, text, ctx)


@painter("label")
def _label(p: QPainter, r: QRectF, ctx: PaintContext) -> None:
    if ctx.props.get("background"):
        p.fillRect(r, ctx.color("background", ctx.theme.bg))
    _relief(p, r, ctx.props.get("relief"), _int(ctx, "borderwidth", 1), ctx.theme)
    text = str(ctx.props.get("text", "") or "")
    if not text and ctx.props.get("textvariable"):
        text = "{" + str(ctx.props["textvariable"]) + "}"
    if ctx.props.get("image") and not text:
        _image_placeholder(p, r)
        return
    align = _anchor_align(ctx.props.get("anchor"), Qt.AlignmentFlag.AlignHCenter)
    _text(p, r, text, ctx, align)


def _image_placeholder(p: QPainter, r: QRectF) -> None:
    box = QRectF(r.center().x() - 12, r.center().y() - 10, 24, 20)
    p.setPen(QColor("#777777"))
    p.setBrush(QColor("#ffffff"))
    p.drawRect(box)
    p.drawLine(box.bottomLeft(), QPointF(box.center().x(), box.top() + 6))
    p.drawLine(QPointF(box.center().x(), box.top() + 6), box.bottomRight())


@painter("button")
def _button(p: QPainter, r: QRectF, ctx: PaintContext) -> None:
    _button_face(p, r.adjusted(0, 0, 0, 0), ctx.theme)
    if ctx.props.get("default") == "active":
        p.setPen(QPen(QColor(ctx.theme.darker), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(r.adjusted(1.5, 1.5, -1.5, -1.5), 2, 2)
    text = str(ctx.props.get("text", "") or "")
    _text(p, r, text, ctx)


@painter("tkbutton")
def _tkbutton(p: QPainter, r: QRectF, ctx: PaintContext) -> None:
    p.fillRect(r, ctx.color("background", "#d9d9d9"))
    _relief(p, r, ctx.props.get("relief") or "raised", _int(ctx, "borderwidth", 2), ctx.theme)
    align = _anchor_align(ctx.props.get("anchor"), Qt.AlignmentFlag.AlignHCenter)
    _text(p, r.adjusted(3, 0, -3, 0), str(ctx.props.get("text", "") or ""), ctx, align)


@painter("entry")
def _entry(p: QPainter, r: QRectF, ctx: PaintContext) -> None:
    _field(p, r, ctx)
    var = ctx.props.get("textvariable")
    if var:
        p.setFont(ctx.font)
        p.setPen(QColor("#9a9a9a"))
        p.drawText(
            r.adjusted(4, 0, -4, 0),
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            "{" + str(var) + "}",
        )


@painter("combobox", "spinbox")
def _combobox(p: QPainter, r: QRectF, ctx: PaintContext) -> None:
    _field(p, r, ctx)
    btn = QRectF(r.right() - 18, r.top() + 1, 17, r.height() - 2)
    if ctx.desc.mock == "combobox":
        _button_face(p, btn, ctx.theme)
        _arrow(p, btn.center(), 3.5, True, QColor(ctx.theme.darker))
        values = ctx.props.get("values") or []
        text = str(values[0]) if values and ctx.props.get("state") == "readonly" else ""
    else:
        up = QRectF(btn.left(), btn.top(), btn.width(), btn.height() / 2)
        down = QRectF(btn.left(), btn.center().y(), btn.width(), btn.height() / 2)
        for half, is_down in ((up, False), (down, True)):
            _button_face(p, half, ctx.theme)
            _arrow(p, half.center(), 3, is_down, QColor(ctx.theme.darker))
        text = _num(ctx.props.get("from_", 0))
        values = ctx.props.get("values") or []
        if values:
            text = str(values[0])
    if text:
        _text(p, r.adjusted(4, 0, -22, 0), text, ctx, Qt.AlignmentFlag.AlignLeft)


def _num(value: Any) -> str:
    try:
        f = float(value)
    except (TypeError, ValueError):
        return str(value)
    return str(int(f)) if f.is_integer() else str(f)


@painter("checkbutton", "radiobutton")
def _check(p: QPainter, r: QRectF, ctx: PaintContext) -> None:
    if ctx.props.get("background"):
        p.fillRect(r, ctx.color("background", ctx.theme.bg))
    size = 13.0
    box = QRectF(r.left() + 3, r.center().y() - size / 2, size, size)
    p.setPen(QPen(QColor(ctx.theme.dark)))
    p.setBrush(QColor(ctx.theme.fieldbg))
    if ctx.desc.mock == "radiobutton":
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.drawEllipse(box)
    else:
        p.drawRect(box)
    _text(
        p,
        QRectF(box.right() + 5, r.top(), r.right() - box.right() - 5, r.height()),
        str(ctx.props.get("text", "") or ""),
        ctx,
        Qt.AlignmentFlag.AlignLeft,
    )


def _fraction(ctx: PaintContext, lo_key: str, hi_key: str, val_key: str, lo: float, hi: float) -> float:
    try:
        a = float(ctx.props.get(lo_key, lo))
        b = float(ctx.props.get(hi_key, hi))
        v = float(ctx.props.get(val_key, a))
    except (TypeError, ValueError):
        return 0.0
    return 0.0 if b == a else max(0.0, min(1.0, (v - a) / (b - a)))


@painter("scale")
def _scale(p: QPainter, r: QRectF, ctx: PaintContext) -> None:
    horizontal = ctx.props.get("orient", "horizontal") == "horizontal"
    frac = _fraction(ctx, "from_", "to", "value", 0.0, 1.0)
    p.setPen(QColor(ctx.theme.dark))
    p.setBrush(QColor(ctx.theme.trough))
    if horizontal:
        trough = QRectF(r.left(), r.center().y() - 3, r.width(), 6)
        p.drawRect(trough)
        x = r.left() + frac * max(r.width() - 30, 0)
        _button_face(p, QRectF(x, r.top() + 2, 30, r.height() - 4), ctx.theme)
    else:
        trough = QRectF(r.center().x() - 3, r.top(), 6, r.height())
        p.drawRect(trough)
        y = r.top() + frac * max(r.height() - 30, 0)
        _button_face(p, QRectF(r.left() + 2, y, r.width() - 4, 30), ctx.theme)


@painter("tkscale")
def _tkscale(p: QPainter, r: QRectF, ctx: PaintContext) -> None:
    if ctx.props.get("background"):
        p.fillRect(r, ctx.color("background", ctx.theme.bg))
    horizontal = ctx.props.get("orient", "vertical") == "horizontal"
    frac = _fraction(ctx, "from_", "to", "from_", 0.0, 100.0)
    fm = QFontMetrics(ctx.font)
    if horizontal:
        trough = QRectF(r.left() + 2, r.bottom() - 18, r.width() - 4, 15)
        p.setPen(QColor(ctx.theme.dark))
        p.setBrush(QColor(ctx.theme.trough))
        p.drawRect(trough)
        x = trough.left() + frac * (trough.width() - 30)
        p.fillRect(QRectF(x, trough.top() + 1, 30, trough.height() - 2), QColor("#d9d9d9"))
        _relief(p, QRectF(x, trough.top() + 1, 30, trough.height() - 2), "raised", 1, ctx.theme)
        if ctx.props.get("showvalue", True):
            _text(
                p, QRectF(x - 10, trough.top() - fm.height() - 2, 50, fm.height()), _num(ctx.props.get("from_", 0)), ctx
            )
    else:
        trough = QRectF(r.right() - 18, r.top() + 2, 15, r.height() - 4)
        p.setPen(QColor(ctx.theme.dark))
        p.setBrush(QColor(ctx.theme.trough))
        p.drawRect(trough)
        y = trough.top() + frac * (trough.height() - 30)
        slider = QRectF(trough.left() + 1, y, trough.width() - 2, 30)
        p.fillRect(slider, QColor("#d9d9d9"))
        _relief(p, slider, "raised", 1, ctx.theme)
        if ctx.props.get("showvalue", True):
            _text(
                p,
                QRectF(r.left(), y + 7, trough.left() - r.left() - 2, 16),
                _num(ctx.props.get("from_", 0)),
                ctx,
                Qt.AlignmentFlag.AlignRight,
            )


@painter("progressbar")
def _progressbar(p: QPainter, r: QRectF, ctx: PaintContext) -> None:
    horizontal = ctx.props.get("orient", "horizontal") == "horizontal"
    p.setPen(QColor(ctx.theme.dark))
    p.setBrush(QColor(ctx.theme.trough))
    p.drawRect(r.adjusted(0.5, 0.5, -0.5, -0.5))
    frac = _fraction(ctx, "_min", "maximum", "value", 0.0, 100.0)
    if ctx.props.get("mode") == "indeterminate":
        frac = 0.3
    inner = r.adjusted(2, 2, -2, -2)
    bar = (
        QRectF(inner.left(), inner.top(), inner.width() * frac, inner.height())
        if horizontal
        else QRectF(inner.left(), inner.bottom() - inner.height() * frac, inner.width(), inner.height() * frac)
    )
    _button_face(p, bar, ctx.theme)


@painter("separator")
def _separator(p: QPainter, r: QRectF, ctx: PaintContext) -> None:
    horizontal = ctx.props.get("orient", "horizontal") == "horizontal"
    p.setPen(QColor(ctx.theme.dark))
    if horizontal:
        y = r.center().y()
        p.drawLine(QPointF(r.left(), y), QPointF(r.right(), y))
        p.setPen(QColor(ctx.theme.light))
        p.drawLine(QPointF(r.left(), y + 1), QPointF(r.right(), y + 1))
    else:
        x = r.center().x()
        p.drawLine(QPointF(x, r.top()), QPointF(x, r.bottom()))
        p.setPen(QColor(ctx.theme.light))
        p.drawLine(QPointF(x + 1, r.top()), QPointF(x + 1, r.bottom()))


@painter("sizegrip")
def _sizegrip(p: QPainter, r: QRectF, ctx: PaintContext) -> None:
    p.setPen(QColor(ctx.theme.dark))
    for i in range(3):
        off = 4 + i * 4
        p.drawLine(QPointF(r.right() - off, r.bottom() - 1), QPointF(r.right() - 1, r.bottom() - off))


def _list_lines(p: QPainter, inner: QRectF, ctx: PaintContext, count: int = 3) -> None:
    fm = QFontMetrics(ctx.font)
    p.setPen(QColor("#c8c8c8"))
    for i in range(count):
        y = inner.top() + 4 + i * (fm.height() + 1)
        if y + fm.height() > inner.bottom():
            break
        p.fillRect(
            QRectF(inner.left() + 4, y + 4, min(inner.width() * 0.6, 120) - i * 12, fm.height() - 8), QColor("#e2e2e2")
        )


@painter("text", "listbox")
def _textbox(p: QPainter, r: QRectF, ctx: PaintContext) -> None:
    p.fillRect(r, ctx.color("background", "#ffffff"))
    inner = _scrollbars(p, r, ctx)
    _relief(p, r, ctx.props.get("relief") or "sunken", _int(ctx, "borderwidth", 1), ctx.theme)
    if ctx.desc.mock == "listbox":
        _list_lines(p, inner, ctx)
    elif ctx.props.get("state") == "disabled":
        p.fillRect(inner.adjusted(1, 1, -1, -1), QColor("#f0f0f0"))


@painter("canvas")
def _canvas(p: QPainter, r: QRectF, ctx: PaintContext) -> None:
    p.fillRect(r, ctx.color("background", "#d9d9d9"))
    _scrollbars(p, r, ctx)
    _relief(p, r, ctx.props.get("relief"), _int(ctx, "borderwidth", 0), ctx.theme)
    p.setPen(QPen(QColor(0, 0, 0, 40), 1, Qt.PenStyle.DotLine))
    p.drawLine(r.topLeft(), r.bottomRight())
    p.drawLine(r.bottomLeft(), r.topRight())


@painter("treeview")
def _treeview(p: QPainter, r: QRectF, ctx: PaintContext) -> None:
    p.fillRect(r, QColor(ctx.theme.fieldbg))
    inner = _scrollbars(p, r, ctx)
    show = str(ctx.props.get("show", "tree headings"))
    cols = [str(c) for c in (ctx.props.get("columns") or [])]
    if "tree" in show:
        cols = ["", *cols]
    fm = QFontMetrics(ctx.font)
    top = inner.top()
    if "headings" in show and cols:
        head = QRectF(inner.left(), inner.top(), inner.width(), fm.height() + 6)
        n = len(cols)
        w = head.width() / n
        for i, name in enumerate(cols):
            cell = QRectF(head.left() + i * w, head.top(), w, head.height())
            _button_face(p, cell, ctx.theme)
            _text(p, cell.adjusted(4, 0, -4, 0), name, ctx, Qt.AlignmentFlag.AlignLeft)
        top = head.bottom()
    _list_lines(p, QRectF(inner.left(), top, inner.width(), inner.bottom() - top), ctx)
    p.setPen(QColor(ctx.theme.dark))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRect(r.adjusted(0.5, 0.5, -0.5, -0.5))


@painter("notebook")
def _notebook(p: QPainter, r: QRectF, ctx: PaintContext) -> None:
    tabs = ctx.layout.tabs.get(ctx.node.uid, [])
    active = ctx.layout.active_pages.get(ctx.node.uid)
    tab_h = tabs[0][1].h if tabs else QFontMetrics(ctx.font).height() + 7
    body = QRectF(r.left(), r.top() + tab_h, r.width(), r.height() - tab_h)
    p.setPen(QColor(ctx.theme.dark))
    p.setBrush(QColor(ctx.theme.bg))
    p.drawRect(body.adjusted(0.5, 0.5, -0.5, -0.5))
    pages = {c.uid: c for c in ctx.node.children}
    for uid, rect in tabs:
        tr = to_qrect(rect)
        is_active = uid == active
        if not is_active:
            tr = tr.adjusted(0, 2, 0, 0)
        path = QPainterPath()
        path.addRoundedRect(tr.adjusted(0.5, 0.5, -0.5, 2), 3, 3)
        p.setBrush(QColor(ctx.theme.bg if is_active else ctx.theme.trough))
        p.setPen(QColor(ctx.theme.dark))
        p.drawPath(path)
        if is_active:
            p.fillRect(QRectF(tr.left() + 1, body.top() - 1, tr.width() - 2, 3), QColor(ctx.theme.bg))
        page = pages.get(uid)
        text = str(((page.props.get("page") or {}).get("text", "")) if page else "") or (page.name if page else "")
        _text(p, tr, text, ctx)


@painter("panedwindow")
def _panedwindow(p: QPainter, r: QRectF, ctx: PaintContext) -> None:
    for sash in ctx.layout.sashes.get(ctx.node.uid, []):
        sr = to_qrect(sash)
        p.fillRect(sr, QColor(ctx.theme.bg))
        p.setPen(QColor(ctx.theme.dark))
        c = sr.center()
        if sr.width() < sr.height():
            for dy in (-6, 0, 6):
                p.drawPoint(QPointF(c.x(), c.y() + dy))
        else:
            for dx in (-6, 0, 6):
                p.drawPoint(QPointF(c.x() + dx, c.y()))
    p.setPen(QColor(ctx.theme.dark))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRect(r.adjusted(0.5, 0.5, -0.5, -0.5))
