"""Qt-free designer core: mock layout engine, editing operations and the preview geometry check."""

from .geometry import GeometryDiff, compare_geometry, parse_geometry
from .layout import DropTarget, GridGeometry, Layout, LayoutEngine, Rect, solve_tracks

__all__ = [
    "DropTarget",
    "GeometryDiff",
    "GridGeometry",
    "Layout",
    "LayoutEngine",
    "Rect",
    "compare_geometry",
    "parse_geometry",
    "solve_tracks",
]
