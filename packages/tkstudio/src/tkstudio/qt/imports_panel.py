"""Imports panel: the project's tracked imports, one row per module.

Shows what each module is (stdlib, third-party, unresolved), which source
found it (design, static scan, runtime trace), its distribution, version and
installed size, and its status, which the user can change (auto, hidden,
pinned, excluded). Hovering a row says why the module is there. Modules that
are imported but not installed get a banner with an Install button.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..imports import STATUSES, TrackResult, summary

__all__ = ["COLUMNS", "ImportsPanel", "format_size"]

COLUMNS = ("Module", "Kind", "Source", "Distribution", "Version", "Size", "Status")
_KIND_MARK = {"stdlib": "", "third-party": "", "local": "", "unresolved": "⛔ "}


def format_size(size: int | None) -> str:
    if not size:
        return ""
    if size >= 1_000_000:
        return f"{size / 1e6:.1f} MB"
    return f"{max(1, round(size / 1e3))} kB"


class ImportsPanel(QWidget):
    refresh_requested = Signal()
    venv_requested = Signal()
    #: Top-level module names to pip install into the dev venv.
    install_requested = Signal(list)
    #: (module, new status)
    status_changed = Signal(str, str)
    add_hidden_requested = Signal()
    excludes_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.result: TrackResult | None = None
        self.missing: list[str] = []

        self.env_label = QLabel("No project open.")
        self.env_label.setWordWrap(True)
        self.venv_button = QPushButton("Create dev venv")
        self.venv_button.setToolTip("Create the project's dev venv (or update it) and install the pinned packages")
        self.venv_button.clicked.connect(self.venv_requested)
        top = QHBoxLayout()
        top.addWidget(self.env_label, 1)
        top.addWidget(self.venv_button)

        self.banner = QWidget()
        self.banner.setObjectName("importsBanner")
        self.banner.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.banner.setStyleSheet("#importsBanner { background: #fff4ce; border-radius: 3px; }")
        self.banner_label = QLabel()
        self.banner_label.setWordWrap(True)
        self.install_button = QPushButton("Install into dev venv")
        self.install_button.clicked.connect(lambda: self.install_requested.emit(list(self.missing)))
        banner_row = QHBoxLayout(self.banner)
        banner_row.setContentsMargins(6, 3, 6, 3)
        banner_row.addWidget(self.banner_label, 1)
        banner_row.addWidget(self.install_button)
        self.banner.hide()

        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(list(COLUMNS))
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(26)
        self.table.setMinimumHeight(140)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col in range(1, len(COLUMNS)):
            self.table.horizontalHeader().setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)

        self.refresh_button = QPushButton("Refresh")
        self.refresh_button.setToolTip("Scan the code again and update imports.lock.json")
        self.refresh_button.clicked.connect(self.refresh_requested)
        self.hidden_button = QPushButton("Add hidden import…")
        self.hidden_button.clicked.connect(self.add_hidden_requested)
        self.excludes_button = QPushButton("Excludes…")
        self.excludes_button.setToolTip("Modules left out of every build (Qt bindings, IPython, … by default)")
        self.excludes_button.clicked.connect(self.excludes_requested)
        self.summary = QLabel()
        bottom = QHBoxLayout()
        for w in (self.refresh_button, self.hidden_button, self.excludes_button):
            bottom.addWidget(w)
        bottom.addWidget(self.summary, 1)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.addLayout(top)
        layout.addWidget(self.banner)
        layout.addWidget(self.table, 1)
        layout.addLayout(bottom)
        self.set_enabled(False)

    def set_enabled(self, on: bool) -> None:
        for w in (self.venv_button, self.refresh_button, self.hidden_button, self.excludes_button, self.install_button):
            w.setEnabled(on)

    def set_environment(self, text: str, has_venv: bool) -> None:
        self.env_label.setText(text)
        self.venv_button.setText("Update dev venv" if has_venv else "Create dev venv")

    def status_combo(self, row: int) -> QComboBox | None:
        widget = self.table.cellWidget(row, len(COLUMNS) - 1)
        return widget if isinstance(widget, QComboBox) else None

    def row_of(self, module: str) -> int:
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            if item is not None and item.data(Qt.ItemDataRole.UserRole) == module:
                return row
        return -1

    def set_result(self, result: TrackResult | None) -> None:
        self.result = result
        self.table.setRowCount(0)
        if result is None:
            self.summary.setText("")
            self.banner.hide()
            self.missing = []
            return
        rows = sorted(
            result.rows, key=lambda r: (r.entry.kind != "unresolved", r.entry.kind != "third-party", r.entry.name)
        )
        self.table.setRowCount(len(rows))
        for i, row in enumerate(rows):
            e = row.entry
            texts = [
                _KIND_MARK.get(e.kind, "") + e.name,
                e.kind,
                ", ".join(e.source),
                e.dist or "",
                row.version or "",
                format_size(row.size),
            ]
            tip = "Why: " + "; ".join(row.why) if row.why else ""
            for col, text in enumerate(texts):
                item = QTableWidgetItem(text)
                item.setToolTip(tip)
                if col == 0:
                    item.setData(Qt.ItemDataRole.UserRole, e.name)
                self.table.setItem(i, col, item)
            combo = QComboBox()
            combo.addItems(list(STATUSES))
            combo.setCurrentText(e.status)
            combo.setToolTip(
                "auto: bundled because it is used\nhidden: also forced in as a PyInstaller hidden import\n"
                "pinned: kept even when nothing uses it\nexcluded: left out of the build"
            )
            combo.currentTextChanged.connect(lambda status, name=e.name: self.status_changed.emit(name, status))
            self.table.setCellWidget(i, len(COLUMNS) - 1, combo)
        self.summary.setText(summary(result))
        self.missing = list(result.missing)
        if self.missing:
            names = ", ".join(self.missing)
            self.banner_label.setText(f"Imported but not installed in the dev Python: <b>{names}</b>")
            self.banner.show()
        else:
            self.banner.hide()
