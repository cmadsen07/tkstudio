"""Problems panel: live validation results for the project."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHeaderView, QTreeWidget, QTreeWidgetItem, QWidget

from ..model.validation import Problem

__all__ = ["ProblemsPanel"]


class ProblemsPanel(QTreeWidget):
    #: (form id, uid) of the problem the user activated.
    activated_problem = Signal(str, str)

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
            item = QTreeWidgetItem(self, [icon, f"{pr.message}  [{pr.code}]", pr.form or "", pr.path or ""])
            item.setData(0, Qt.ItemDataRole.UserRole, (pr.form or "", pr.uid or ""))
            item.setToolTip(1, str(pr))
        self.resizeColumnToContents(0)

    def _on_activated(self, item: QTreeWidgetItem, _column: int) -> None:
        form, uid = item.data(0, Qt.ItemDataRole.UserRole)
        if form and uid:
            self.activated_problem.emit(form, uid)
