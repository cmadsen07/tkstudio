"""Start the designer GUI."""

from __future__ import annotations

import sys
from pathlib import Path

__all__ = ["run"]


def run(project: Path | None = None, argv: list[str] | None = None) -> int:
    from PySide6.QtWidgets import QApplication

    from .main_window import MainWindow

    app = QApplication.instance() or QApplication(argv if argv is not None else sys.argv[:1])
    app.setApplicationName("TkStudio")
    app.setOrganizationName("TkStudio")
    window = MainWindow()
    window.show()
    if project is not None:
        window.open_project(project)
    return app.exec()
