"""Export settings (icon, splash, version info, data files per target) and the size report."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..export.report import BuildRecord, explain, fmt_size
from ..model.project import ExportProfile, Project, VersionInfo
from .export_dialog import TARGET_LABELS

__all__ = ["ExportSettingsDialog", "SizeReportDialog", "relative_to_project"]


def relative_to_project(root: Path, path: str) -> str | None:
    """``path`` as a project-relative POSIX path, or ``None`` when it is outside the project."""
    try:
        return Path(path).resolve().relative_to(Path(root).resolve()).as_posix()
    except ValueError:
        return None


class _PathEdit(QWidget):
    """A line edit with a Browse… button limited to files inside the project."""

    def __init__(self, root: Path, caption: str, filters: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.root = root
        self.edit = QLineEdit()
        self.edit.setPlaceholderText("none")
        browse = QPushButton("Browse…")
        browse.clicked.connect(lambda: self._browse(caption, filters))
        clear = QPushButton("Clear")
        clear.clicked.connect(self.edit.clear)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.edit, 1)
        row.addWidget(browse)
        row.addWidget(clear)

    def _browse(self, caption: str, filters: str) -> None:
        path, _ = QFileDialog.getOpenFileName(self, caption, str(self.root / "assets"), filters)
        if path:
            rel = relative_to_project(self.root, path)
            self.edit.setText(rel or "")
            if rel is None:
                self.edit.setPlaceholderText("choose a file inside the project folder")

    def value(self) -> str | None:
        return self.edit.text().strip() or None


class ExportSettingsDialog(QDialog):
    """Edit the export profile of each target. Paths are relative to the project folder."""

    def __init__(self, project: Project, root: Path, target: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.project = project
        self.root = Path(root)
        self.setWindowTitle(f"Export settings: {project.name}")
        self.target = QComboBox()
        for key, label in TARGET_LABELS.items():
            self.target.addItem(label, key)
        self.icon = _PathEdit(self.root, "Icon", "Icons (*.ico *.png)")
        self.splash = _PathEdit(self.root, "Splash image", "Images (*.png *.jpg *.jpeg *.gif)")
        self.company = QLineEdit()
        self.product = QLineEdit()
        self.description = QLineEdit()
        self.file_version = QLineEdit()
        self.file_version.setPlaceholderText("1.0.0")
        self.copyright = QLineEdit()
        self.data = QTableWidget(0, 2)
        self.data.setHorizontalHeaderLabels(["Source (in the project)", "Folder in the app"])
        self.data.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.data.verticalHeader().hide()
        self.data.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.note = QLabel()
        self.note.setWordWrap(True)
        self.note.setStyleSheet("color: #666")
        #: Tests replace these: () -> absolute path or "".
        self.pick_file: Callable[[], str] = lambda: QFileDialog.getOpenFileName(self, "Data file", str(self.root))[0]
        self.pick_folder: Callable[[], str] = lambda: QFileDialog.getExistingDirectory(
            self, "Data folder", str(self.root)
        )

        general = QFormLayout()
        general.addRow("Target", self.target)
        general.addRow("Icon", self.icon)
        general.addRow("Splash image", self.splash)
        self.version_box = QGroupBox("Version info (Windows: shown in the exe's Properties → Details)")
        vform = QFormLayout(self.version_box)
        vform.addRow("Company", self.company)
        vform.addRow("Product", self.product)
        vform.addRow("Description", self.description)
        vform.addRow("File version", self.file_version)
        vform.addRow("Copyright", self.copyright)
        data_box = QGroupBox("Data files (read them with resource_path('folder/name'))")
        dl = QVBoxLayout(data_box)
        dl.addWidget(self.data)
        bar = QHBoxLayout()
        for text, slot in (("Add file…", self.add_file), ("Add folder…", self.add_folder), ("Remove", self.remove)):
            b = QPushButton(text)
            b.clicked.connect(slot)
            bar.addWidget(b)
        bar.addStretch(1)
        dl.addLayout(bar)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(general)
        layout.addWidget(self.version_box)
        layout.addWidget(data_box)
        layout.addWidget(self.note)
        layout.addWidget(buttons)
        self.profiles = {key: self.project.export[key] for key in TARGET_LABELS}
        self._shown = ""
        self.target.currentIndexChanged.connect(self._switch)
        self.target.setCurrentIndex(max(0, self.target.findData(target)))
        self._switch()
        self.resize(620, 640)

    # ------------------------------------------------------------ profiles

    def _load(self, target: str) -> None:
        profile = self.profiles[target]
        self.icon.edit.setText(profile.icon or "")
        self.splash.edit.setText(profile.splash or "")
        info = profile.version_info
        self.company.setText(info.company)
        self.product.setText(info.product)
        self.description.setText(info.description)
        self.file_version.setText(info.file_version)
        self.copyright.setText(info.copyright)
        self.data.setRowCount(0)
        for src, dst in profile.data_files:
            self._add_row(src, dst)
        windows = target == "windows"
        self.version_box.setEnabled(windows)
        self.note.setText(
            "The Windows icon must be an .ico file. The splash shows while the app starts and closes when "
            "the first form is up."
            if windows
            else "Linux builds ignore the icon and version info (desktop files set the icon). The splash works "
            "on Linux too."
        )

    def _store(self, target: str) -> None:
        profile = self.profiles[target]
        profile.icon = self.icon.value()
        profile.splash = self.splash.value()
        profile.version_info = VersionInfo(
            company=self.company.text().strip(),
            product=self.product.text().strip(),
            description=self.description.text().strip(),
            file_version=self.file_version.text().strip() or "1.0.0",
            copyright=self.copyright.text().strip(),
        )
        profile.data_files = [pair for pair in self.data_rows() if pair[0]]

    def _switch(self) -> None:
        if self._shown:
            self._store(self._shown)
        self._shown = str(self.target.currentData())
        self._load(self._shown)

    def result_profiles(self) -> dict[str, ExportProfile]:
        """The edited profiles (call after the dialog is accepted)."""
        self._store(self._shown)
        return self.profiles

    # ------------------------------------------------------------ data files

    def _add_row(self, src: str, dst: str) -> None:
        r = self.data.rowCount()
        self.data.insertRow(r)
        self.data.setItem(r, 0, QTableWidgetItem(src))
        self.data.setItem(r, 1, QTableWidgetItem(dst))

    def data_rows(self) -> list[tuple[str, str]]:
        out = []
        for r in range(self.data.rowCount()):
            src = self.data.item(r, 0).text().strip() if self.data.item(r, 0) else ""
            dst = self.data.item(r, 1).text().strip() if self.data.item(r, 1) else ""
            out.append((src, dst or "."))
        return out

    def _add(self, path: str, is_dir: bool) -> bool:
        if not path:
            return False
        rel = relative_to_project(self.root, path)
        if rel is None:
            self.note.setText("Data files must be inside the project folder; copy them there first.")
            return False
        dst = rel if is_dir else (rel.rsplit("/", 1)[0] if "/" in rel else ".")
        self._add_row(rel, dst)
        return True

    def add_file(self) -> bool:
        return self._add(self.pick_file(), False)

    def add_folder(self) -> bool:
        return self._add(self.pick_folder(), True)

    def remove(self) -> None:
        rows = sorted({i.row() for i in self.data.selectedIndexes()}, reverse=True)
        for r in rows:
            self.data.removeRow(r)


class SizeReportDialog(QDialog):
    """The latest build of a target by package, compared with the build before it."""

    COLUMNS = ("Package", "This build", "Previous", "Change")

    def __init__(self, history: list[BuildRecord], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Size report")
        layout = QVBoxLayout(self)
        self.summary = QPlainTextEdit()
        self.summary.setReadOnly(True)
        self.summary.setMaximumHeight(170)
        self.table = QTableWidget(0, len(self.COLUMNS))
        self.table.setHorizontalHeaderLabels(self.COLUMNS)
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        note = QLabel(
            "Sizes per package are estimated from the bundled files (Python code is counted before "
            "compression); the total is the real size of the output. The history is in "
            ".tkstudio/build/<target>/build-history.json."
        )
        note.setWordWrap(True)
        note.setStyleSheet("color: #666")
        layout.addWidget(self.summary)
        layout.addWidget(self.table)
        layout.addWidget(note)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.close)
        layout.addWidget(buttons)
        self.set_history(history)
        self.resize(640, 560)

    def set_history(self, history: list[BuildRecord]) -> None:
        if not history:
            self.summary.setPlainText("No builds recorded yet for this target. Export once (not a build kit).")
            self.table.setRowCount(0)
            return
        cur = history[-1]
        prev = history[-2] if len(history) > 1 else None
        head = f"{cur.time}: {cur.target} {cur.mode}, {fmt_size(cur.size)}" + (" (safe mode)" if cur.safe_mode else "")
        self.summary.setPlainText("\n".join([head, *explain(prev, cur)]))
        names = list(cur.groups) + [n for n in (prev.groups if prev else {}) if n not in cur.groups]
        self.table.setRowCount(len(names))
        for r, name in enumerate(names):
            a = prev.groups.get(name, 0) if prev else 0
            b = cur.groups.get(name, 0)
            delta = b - a
            cells = (
                name,
                fmt_size(b) if b else "—",
                fmt_size(a) if prev and a else "—",
                ("+" if delta > 0 else "") + fmt_size(delta) if prev and delta else "",
            )
            for c, text in enumerate(cells):
                item = QTableWidgetItem(text)
                if c:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                if c == 3 and delta:
                    item.setForeground(QColor("#b3261e" if delta > 0 else "#1b7f3b"))
                self.table.setItem(r, c, item)
