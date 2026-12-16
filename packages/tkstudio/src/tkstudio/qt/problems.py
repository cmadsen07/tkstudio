"""Problems panel: live validation results for the project."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHeaderView, QTreeWidget, QTreeWidgetItem, QWidget

from ..model.validation import Problem

__all__ = ["ProblemsPanel"]


class ProblemsPanel(QTreeWidget):
    #: (form id, uid) of the problem the user activated.
    activated_problem = Signal(str, str)
    #: (project-relative file, line) of a code problem the user activated.
    activated_code = Signal(str, int)
    #: (code, path) of a problem with no form widget or file, such as an import problem.
    activated_other = Signal(str, str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setHeaderLabels(["", "Problem", "Form", "Where"])
        self.setRootIsDecorated(False)
        self.header().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.itemActivated.connect(self._on_activated)
        self.problems: list[Problem] = []

    def set_problems(self, problems: list[Problem]) -> None:
        self.problems = problems
        self.clear()
        for pr in problems:
            icon = "⛔" if pr.severity == "error" else "⚠"
            where = pr.path or ""
            if pr.file:
                where = f"{pr.file}:{pr.line}" if pr.line else pr.file
            item = QTreeWidgetItem(self, [icon, f"{pr.message}  [{pr.code}]", pr.form or "", where])
            item.setData(
                0,
                Qt.ItemDataRole.UserRole,
                (pr.form or "", pr.uid or "", pr.file or "", pr.line or 0, pr.code, pr.path or ""),
            )
            item.setToolTip(1, str(pr))
        self.resizeColumnToContents(0)

    def _on_activated(self, item: QTreeWidgetItem, _column: int) -> None:
        form, uid, file, line, code, path = item.data(0, Qt.ItemDataRole.UserRole)
        if file:
            self.activated_code.emit(file, int(line or 1))
        elif form and uid:
            self.activated_problem.emit(form, uid)
        else:
            self.activated_other.emit(code, path)
