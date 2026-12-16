"""Dialogs for wire mode and the preview geometry check."""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QRadioButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..design.geometry import GeometryDiff, summarize
from ..design.layout import Rect
from ..runner.wire import EventChoice

__all__ = ["EventChooserDialog", "GeometryReportDialog"]


class EventChooserDialog(QDialog):
    """Ctrl+Shift+click: pick which of a widget's events to open, bound or not."""

    def __init__(self, widget_name: str, choices: Sequence[EventChoice], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Wire {widget_name}")
        self.choices = list(choices)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(f"Choose the event of <b>{widget_name}</b> to open:"))
        self.list = QListWidget()
        default_row = 0
        for i, choice in enumerate(self.choices):
            star = "★ " if choice.default else ""
            target = f"→ {choice.handler}" if choice.handler else "(unbound: creates a handler)"
            item = QListWidgetItem(f"{star}{choice.event}    {target}")
            if choice.doc:
                item.setToolTip(choice.doc)
            if not choice.bound:
                item.setForeground(QColor("#6b6b6b"))
            self.list.addItem(item)
            if choice.default:
                default_row = i
        if self.choices:
            self.list.setCurrentRow(default_row)
        self.list.itemDoubleClicked.connect(lambda _item: self.accept())
        layout.addWidget(self.list)
        kinds = QHBoxLayout()
        self.python = QRadioButton("Python handler")
        self.python.setChecked(True)
        self.sheet = QRadioButton("Event-sheet row")
        self.sheet.setEnabled(False)
        self.sheet.setToolTip("The event sheet arrives in milestone M7")
        kinds.addWidget(self.python)
        kinds.addWidget(self.sheet)
        kinds.addStretch(1)
        layout.addLayout(kinds)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Open | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.resize(460, 320)

    def chosen_event(self) -> str | None:
        row = self.list.currentRow()
        return self.choices[row].event if 0 <= row < len(self.choices) else None


def _rect_text(r: Rect | None) -> str:
    return "—" if r is None else f"{r.x:.0f}, {r.y:.0f}  {r.w:.0f}x{r.h:.0f}"


class GeometryReportDialog(QDialog):
    """The result of comparing the canvas's mock layout with the real preview."""

    #: A row was double-clicked: select this widget uid.
    widget_activated = Signal(str)
    #: The "outline on canvas" box was toggled.
    outline_toggled = Signal(bool)

    COLUMNS = ("Widget", "Type", "Result", "Canvas (x, y  wxh)", "Preview (x, y  wxh)", "Δ (x, y, w, h)")

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Compare with preview")
        self.setModal(False)
        layout = QVBoxLayout(self)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        self.table = QTableWidget(0, len(self.COLUMNS))
        self.table.setHorizontalHeaderLabels(self.COLUMNS)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.cellDoubleClicked.connect(self._activated)
        layout.addWidget(self.table)
        self.outline = QCheckBox("Outline the preview's positions of differing widgets on the canvas (red, dashed)")
        self.outline.setChecked(True)
        self.outline.toggled.connect(self.outline_toggled)
        layout.addWidget(self.outline)
        note = QLabel(
            "The canvas is laid out at the preview window's size, without the designer's placeholder sizes "
            "for empty rows, columns and containers. The preview is the reference."
        )
        note.setWordWrap(True)
        note.setStyleSheet("color: #666")
        layout.addWidget(note)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.close)
        layout.addWidget(buttons)
        self.diffs: list[GeometryDiff] = []
        self.resize(820, 420)

    def set_report(self, form_label: str, size: tuple[int, int], diffs: Sequence[GeometryDiff]) -> None:
        self.diffs = list(diffs)
        self.summary.setText(f"<b>{form_label}</b> at {size[0]}x{size[1]}: {summarize(self.diffs)}")
        self.table.setRowCount(len(self.diffs))
        for row, d in enumerate(self.diffs):
            delta = d.delta
            delta_text = "—" if delta is None else ", ".join(f"{v:+.0f}" for v in delta)
            cells = (d.name, d.type, d.status, _rect_text(d.mock), _rect_text(d.real), delta_text)
            for col, text in enumerate(cells):
                item = QTableWidgetItem(text)
                if not d.ok:
                    item.setForeground(QColor("#b3261e"))
                if col == 0:
                    item.setData(Qt.ItemDataRole.UserRole, d.uid)
                self.table.setItem(row, col, item)

    def _activated(self, row: int, _col: int) -> None:
        if 0 <= row < len(self.diffs):
            self.widget_activated.emit(self.diffs[row].uid)
