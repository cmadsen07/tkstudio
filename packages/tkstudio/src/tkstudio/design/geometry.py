"""Compare the mock layout with the geometry the real tk preview reports.

The preview sends ``geometry``: uid -> [x, y, width, height] relative to the
window, for every widget on screen, plus the window size. :func:`compare_geometry`
lays the form out with the mock engine at that same size (without the
design-mode extras such as visible empty tracks) and lists, widget by widget,
where the two disagree. The preview is the reference; a difference means the
canvas is showing something tk will not do.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from ..model.form import Form
from .layout import Layout, Rect

__all__ = ["DEFAULT_TOLERANCE", "GeometryDiff", "compare_geometry", "parse_geometry", "summarize"]

#: Pixels of difference per edge that still count as a match (font metrics differ slightly between Qt and Tk).
DEFAULT_TOLERANCE = 3


@dataclass(frozen=True)
class GeometryDiff:
    uid: str
    name: str
    type: str
    mock: Rect | None
    real: Rect | None
    #: "ok", "moved", "resized", "moved+resized", "preview-only" (the canvas hides it) or "canvas-only".
    status: str

    @property
    def ok(self) -> bool:
        return self.status == "ok"

    @property
    def delta(self) -> tuple[float, float, float, float] | None:
        """(dx, dy, dw, dh) from the canvas to the preview."""
        if self.mock is None or self.real is None:
            return None
        m, r = self.mock, self.real
        return (r.x - m.x, r.y - m.y, r.w - m.w, r.h - m.h)


def parse_geometry(widgets: object) -> dict[str, Rect]:
    """The ``widgets`` field of a ``geometry`` message as rectangles; malformed entries are skipped."""
    out: dict[str, Rect] = {}
    if not isinstance(widgets, Mapping):
        return out
    for uid, value in widgets.items():
        if not isinstance(uid, str) or not isinstance(value, Sequence) or len(value) != 4:
            continue
        if not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in value):
            continue
        x, y, w, h = value
        out[uid] = Rect(float(x), float(y), float(w), float(h))
    return out


def compare_geometry(
    form: Form, mock: Layout, real: Mapping[str, Rect], tolerance: float = DEFAULT_TOLERANCE
) -> list[GeometryDiff]:
    """One entry per widget of ``form`` that either side shows, in tree order, mismatches first."""
    diffs: list[GeometryDiff] = []
    for node in form.widgets():
        m = mock.rects.get(node.uid)
        r = real.get(node.uid)
        if m is None and r is None:
            continue
        if m is None:
            status = "preview-only"
        elif r is None:
            status = "canvas-only"
        else:
            moved = abs(r.x - m.x) > tolerance or abs(r.y - m.y) > tolerance
            resized = abs(r.w - m.w) > tolerance or abs(r.h - m.h) > tolerance
            status = "moved+resized" if moved and resized else "moved" if moved else "resized" if resized else "ok"
        diffs.append(GeometryDiff(node.uid, node.name, node.type, m, r, status))
    diffs.sort(key=lambda d: d.ok)  # stable: mismatches first, tree order within each group
    return diffs


def summarize(diffs: Sequence[GeometryDiff]) -> str:
    bad = [d for d in diffs if not d.ok]
    if not diffs:
        return "No widgets to compare."
    if not bad:
        return f"All {len(diffs)} widgets match the preview."
    return f"{len(bad)} of {len(diffs)} widgets differ from the preview."
