"""Natural (requested) widget sizes for the mock canvas.

These are estimates of what tk would request with the clam theme. They only
need to be close: the live tk preview is authoritative, and the geometry check
(M3) lists differences. Text is measured through a :class:`Metrics` object so
the Qt canvas can use real font metrics while tests use fixed ones.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

from .descriptor import WidgetDescriptor

__all__ = ["DEFAULT_METRICS", "FixedMetrics", "Metrics", "chrome", "natural_size", "parse_padding"]

SCROLLBAR = 16


class Metrics(Protocol):
    avg_char: int
    line_height: int

    def text_width(self, text: str, font: str | None = None) -> int: ...


@dataclass(frozen=True)
class FixedMetrics:
    """Every character is ``avg_char`` pixels wide."""

    avg_char: int = 7
    line_height: int = 15

    def text_width(self, text: str, font: str | None = None) -> int:
        lines = str(text).split("\n") or [""]
        return max(len(line) for line in lines) * self.avg_char


DEFAULT_METRICS = FixedMetrics()


def parse_padding(value: Any) -> tuple[int, int, int, int]:
    """tk padding (``"5"``, ``"5 10"``, ``[l, t, r, b]`` ...) as (left, top, right, bottom)."""
    if value is None or value == "":
        return (0, 0, 0, 0)
    if isinstance(value, bool):
        return (0, 0, 0, 0)
    if isinstance(value, (int, float)):
        parts = [int(value)]
    else:
        items = value if isinstance(value, (list, tuple)) else str(value).replace(",", " ").split()
        parts = []
        for item in items[:4]:
            try:
                parts.append(int(float(item)))
            except (TypeError, ValueError):
                parts.append(0)
    if not parts:
        return (0, 0, 0, 0)
    left = parts[0]
    top = parts[1] if len(parts) > 1 else left
    right = parts[2] if len(parts) > 2 else left
    bottom = parts[3] if len(parts) > 3 else top
    return (max(left, 0), max(top, 0), max(right, 0), max(bottom, 0))


def _int(props: dict[str, Any], key: str, default: int) -> int:
    value = props.get(key, default)
    if isinstance(value, bool):
        return default
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default


def _text_lines(text: str) -> int:
    return max(1, str(text).count("\n") + 1)


def _scroll(props: dict[str, Any]) -> tuple[int, int]:
    mode = props.get("scroll", "none")
    return (SCROLLBAR if mode in ("y", "both") else 0, SCROLLBAR if mode in ("x", "both") else 0)


def chrome(
    desc: WidgetDescriptor, props: dict[str, Any], metrics: Metrics = DEFAULT_METRICS
) -> tuple[int, int, int, int]:
    """Space a container takes around its grid: (left, top, right, bottom)."""
    pad = parse_padding(props.get("padding"))
    bw = _int(props, "borderwidth", 0)
    if desc.type_id.startswith("tk."):
        bw += _int(props, "highlightthickness", 0)
        px, py = _int(props, "padx", 0), _int(props, "pady", 0)
        pad = (pad[0] + px, pad[1] + py, pad[2] + px, pad[3] + py)
    left, top, right, bottom = (pad[0] + bw, pad[1] + bw, pad[2] + bw, pad[3] + bw)
    if desc.mock == "labelframe":
        # Label sits on the top border; the frame draws a 2px groove.
        top += metrics.line_height + 2
        left, right, bottom = left + 2, right + 2, bottom + 2
    elif desc.mock == "notebook":
        top += metrics.line_height + 9
        left, right, bottom = left + 2, right + 2, bottom + 2
    return (left, top, right, bottom)


def natural_size(desc: WidgetDescriptor, props: dict[str, Any], metrics: Metrics = DEFAULT_METRICS) -> tuple[int, int]:
    """Requested size of a non-container widget, in pixels."""
    m = metrics
    kind = desc.mock
    font = props.get("font")
    text = str(props.get("text", "") or "")
    text_w = m.text_width(text, font) if text else 0
    lines = _text_lines(text)
    text_h = m.line_height * lines
    pad = parse_padding(props.get("padding"))
    pad_w, pad_h = pad[0] + pad[2], pad[1] + pad[3]
    width_chars = props.get("width")

    def chars(n: int) -> int:
        return n * m.avg_char

    if kind == "label":
        w = chars(_int(props, "width", 0)) if width_chars not in (None, 0) else text_w
        if props.get("image") and not text:
            w, text_h = max(w, 32), 32
        extra = 2 * (_int(props, "padx", 0) + _int(props, "borderwidth", 0))
        return (
            w + pad_w + extra + (2 if desc.type_id.startswith("tk.") else 0),
            text_h + pad_h + 2 + (4 if desc.type_id.startswith("tk.") else 0),
        )
    if kind == "button":
        w = max(text_w, chars(_int(props, "width", 11) if width_chars is not None else 11))
        return (w + 16 + pad_w, text_h + 12 + pad_h)
    if kind == "tkbutton":
        w = chars(_int(props, "width", 0)) if width_chars not in (None, 0) else text_w
        return (w + 18, text_h + 13)
    if kind in ("entry",):
        return (chars(_int(props, "width", 20)) + 8, m.line_height + (10 if desc.type_id.startswith("ttk.") else 6))
    if kind in ("combobox", "spinbox"):
        return (chars(_int(props, "width", 20)) + 8 + 18, m.line_height + 10)
    if kind in ("checkbutton", "radiobutton"):
        w = chars(_int(props, "width", 0)) if width_chars not in (None, 0) else text_w
        return (w + 22 + pad_w, max(text_h + 4, 19) + pad_h)
    if kind == "scale":
        length = _int(props, "length", 100)
        return (length, 21) if props.get("orient", "horizontal") == "horizontal" else (21, length)
    if kind == "tkscale":
        length = _int(props, "length", 100)
        thick = (
            16
            + (m.line_height + 4 if props.get("showvalue", True) else 0)
            + (m.line_height if props.get("label") else 0)
        )
        return (length + 4, thick + 6) if props.get("orient", "vertical") == "horizontal" else (thick + 24, length + 4)
    if kind == "progressbar":
        length = _int(props, "length", 100)
        return (length, 20) if props.get("orient", "horizontal") == "horizontal" else (20, length)
    if kind == "separator":
        return (2, 2)
    if kind == "sizegrip":
        return (16, 16)
    sx, sy = _scroll(props)
    if kind == "text":
        w = chars(_int(props, "width", 80)) + 2 * (_int(props, "padx", 1) + 2)
        h = _int(props, "height", 24) * m.line_height + 2 * (_int(props, "pady", 1) + 2)
        return (w + sx, h + sy)
    if kind == "listbox":
        w = chars(_int(props, "width", 20)) + 6
        h = _int(props, "height", 10) * (m.line_height + 1) + 6
        return (w + sx, h + sy)
    if kind == "canvas":
        return (_int(props, "width", 378) + 4 + sx, _int(props, "height", 265) + 4 + sy)
    if kind == "treeview":
        cols = props.get("columns") or []
        show = str(props.get("show", "tree headings"))
        ncols = len(cols) + (1 if "tree" in show else 0)
        w = max(ncols, 1) * 200
        h = _int(props, "height", 10) * 20 + (m.line_height + 8 if "headings" in show else 0)
        return (w + pad_w + sx, h + pad_h + sy)
    if kind == "plot":
        return (_int(props, "width", 480), _int(props, "height", 320) + (36 if props.get("toolbar") else 0))
    hint_w, hint_h = desc.size_hint
    if text and hint_w == 0:
        return (text_w + 16, max(hint_h, text_h + 8))
    return (hint_w or 80, hint_h or 24)
