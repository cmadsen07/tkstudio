"""Generate ``ui/_tks_app.py``: the ``AppState`` class holding the project's app variables."""

from __future__ import annotations

from ..model.project import Project
from .uigen import TK_VAR_CLASSES, py_literal, with_header

__all__ = ["app_state_path", "app_state_source"]


def app_state_path(package: str) -> str:
    return f"src/{package}/ui/_tks_app.py"


def app_state_source(project: Project, source: str = "the project file") -> str:
    """The text of ``_tks_app.py``. Written even with no app variables, since every form imports it."""
    lines = [
        '"""App variables shared by every form (``self.app``)."""',
        "",
        "import tkinter as tk  # noqa: F401",
        "",
        f"from {project.package}.ui._tks_support import AppStateBase",
        "",
        "",
        "class AppState(AppStateBase):",
        '    """One per app. tk-backed variables live on the root Tk, so every window shares them."""',
        "",
        "    def _build(self, master):",
    ]
    if not project.app_variables:
        lines.append("        pass")
    for var in project.app_variables:
        if var.tk and var.type in TK_VAR_CLASSES:
            lines.append(
                f"        self.var_{var.name} = {TK_VAR_CLASSES[var.type]}(master=master, value={py_literal(var.default)})"
            )
        else:
            lines.append(f"        self.var_{var.name} = {py_literal(var.default)}")
    return with_header("\n".join(lines) + "\n", source)
