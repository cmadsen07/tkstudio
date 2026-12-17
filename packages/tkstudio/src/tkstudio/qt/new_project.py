"""New-project dialog: name, folder, package, first form and ttk theme."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..model.validation import is_identifier
from .property_panel import TTK_THEMES

__all__ = ["NewFormDialog", "NewProjectDialog", "package_from_name"]


def package_from_name(name: str) -> str:
    return "".join(ch if ch.isalnum() else "_" for ch in name.lower()).strip("_") or "app"


class NewProjectDialog(QDialog):
    def __init__(self, base_dir: Path, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("New TkStudio project")
        self.name = QLineEdit("My App")
        self.package = QLineEdit()
        self.location = QLineEdit(str(base_dir))
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._browse)
        self.form_class = QLineEdit("MainForm")
        self.theme = QComboBox()
        self.theme.addItems(TTK_THEMES)
        self.error = QLabel()
        self.error.setStyleSheet("color: #c0392b;")
        loc = QHBoxLayout()
        loc.addWidget(self.location, 1)
        loc.addWidget(browse)
        form = QFormLayout(self)
        form.addRow("Name", self.name)
        form.addRow("Package", self.package)
        form.addRow("Create in", loc)
        form.addRow("First form class", self.form_class)
        form.addRow("ttk theme", self.theme)
        form.addRow(self.error)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.accepted.connect(self._accept)
        self.buttons.rejected.connect(self.reject)
        form.addRow(self.buttons)
        self._package_edited = False
        self.package.textEdited.connect(lambda _t: setattr(self, "_package_edited", True))
        self.name.textChanged.connect(self._sync_package)
        self._sync_package(self.name.text())

    def _sync_package(self, text: str) -> None:
        if not self._package_edited:
            self.package.setText(package_from_name(text))

    def _browse(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Create the project in", self.location.text())
        if path:
            self.location.setText(path)

    def folder(self) -> Path:
        return Path(self.location.text()) / self.package.text().strip()

    def check(self) -> str:
        if not self.name.text().strip():
            return "Enter a project name."
        if not is_identifier(self.package.text().strip()):
            return "The package must be a valid Python identifier."
        if not is_identifier(self.form_class.text().strip()):
            return "The form class must be a valid Python identifier."
        if self.folder().exists() and any(self.folder().glob("*.tkproj")):
            return f"{self.folder()} already holds a project."
        return ""

    def _accept(self) -> None:
        message = self.check()
        self.error.setText(message)
        if not message:
            self.accept()


class NewFormDialog(QDialog):
    """Id, class name, kind and title of a new form."""

    def __init__(self, existing: set[str], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("New form")
        self.existing = existing
        self.ident = QLineEdit()
        self.ident.setPlaceholderText("settings")
        self.class_name = QLineEdit()
        self.class_name.setPlaceholderText("SettingsDialog")
        self.kind = QComboBox()
        self.kind.addItem("Dialog (modal, returns a result)", "dialog")
        self.kind.addItem("Window (opens beside the main window)", "toplevel")
        self.title = QLineEdit()
        self.message = QLabel()
        self.message.setStyleSheet("color: #b00020")
        self.ident.textChanged.connect(self._suggest)
        self.kind.currentIndexChanged.connect(self._suggest)
        form = QFormLayout()
        form.addRow("Form id", self.ident)
        form.addRow("Class name", self.class_name)
        form.addRow("Kind", self.kind)
        form.addRow("Window title", self.title)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.accepted.connect(self._accept)
        self.buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self.message)
        layout.addWidget(self.buttons)
        self._suggested = ""

    def _suggest(self) -> None:
        fid = self.ident.text().strip()
        suffix = "Dialog" if self.kind.currentData() == "dialog" else "Window"
        guess = "".join(part.capitalize() for part in fid.split("_")) + suffix if fid else ""
        if self.class_name.text() in ("", self._suggested):
            self.class_name.setText(guess)
        self._suggested = guess

    def problem(self) -> str:
        fid, cls = self.ident.text().strip(), self.class_name.text().strip()
        if not is_identifier(fid) or fid != fid.lower():
            return "The form id must be a lowercase Python identifier, for example settings"
        if fid in self.existing:
            return f"There is already a form {fid!r}"
        if not is_identifier(cls) or not cls[:1].isupper():
            return "The class name must be a Python identifier starting with a capital letter"
        return ""

    def value(self) -> tuple[str, str, str, str]:
        fid = self.ident.text().strip()
        return fid, self.class_name.text().strip(), str(self.kind.currentData()), self.title.text().strip() or fid

    def _accept(self) -> None:
        problem = self.problem()
        self.message.setText(problem)
        if not problem:
            self.accept()
