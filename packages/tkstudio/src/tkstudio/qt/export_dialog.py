"""Export dialog: choose the target and this build's options, then export."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from ..export import ExportOptions, app_name, host_target
from ..model.project import Project

__all__ = ["TARGET_LABELS", "ExportDialog"]

TARGET_LABELS = {"windows": "Windows", "linux": "Linux"}


class ExportDialog(QDialog):
    """Options for one export. The mode and console choices are saved to the target's export profile."""

    def __init__(self, project: Project, target: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.project = project
        self.setWindowTitle(f"Export {project.name}")
        self.target = QComboBox()
        for key, label in TARGET_LABELS.items():
            self.target.addItem(label + (" (this machine)" if key == host_target() else " (build kit)"), key)
        self.target.setCurrentIndex(max(0, self.target.findData(target)))
        self.mode = QComboBox()
        self.mode.addItem("One file (single executable)", "onefile")
        self.mode.addItem("One folder (faster start, no unpacking)", "onedir")
        self.console = QCheckBox("Show a console window (for print output and debugging)")
        self.smoke = QCheckBox("Run the smoke test after building")
        self.smoke.setChecked(True)
        self.archive = QCheckBox("Also pack the result as .zip / .tar.gz")
        self.safe_mode = QCheckBox(
            "Safe mode: skip the default excludes (try this if the exe fails to import a library)"
        )
        self.note = QLabel()
        self.note.setWordWrap(True)

        form = QFormLayout()
        form.addRow("Target", self.target)
        form.addRow("Mode", self.mode)
        form.addRow("", self.console)
        form.addRow("", self.smoke)
        form.addRow("", self.archive)
        form.addRow("", self.safe_mode)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Export")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self.note)
        layout.addWidget(buttons)
        self.target.currentIndexChanged.connect(self._load_profile)
        self._load_profile()

    def selected_target(self) -> str:
        return str(self.target.currentData())

    def _load_profile(self) -> None:
        target = self.selected_target()
        profile = self.project.export[target]
        self.mode.setCurrentIndex(max(0, self.mode.findData(profile.mode)))
        self.console.setChecked(profile.console)
        kit = target != host_target()
        self.smoke.setEnabled(not kit)
        name = app_name(self.project.name, self.project.package)
        if kit:
            script = "build.bat" if target == "windows" else "build.sh"
            self.note.setText(
                f"PyInstaller can't build for {TARGET_LABELS[target]} on this machine. TkStudio writes a build kit "
                f"to dist/{target}-buildkit/: copy it to a {TARGET_LABELS[target]} machine and run {script}."
            )
        else:
            exe = name + (".exe" if target == "windows" else "")
            self.note.setText(f"The result goes to dist/{target}/ ({exe}). The full log is in .tkstudio/build/.")

    def options(self) -> ExportOptions:
        target = self.selected_target()
        return ExportOptions(
            target=target,
            mode=str(self.mode.currentData()),
            console=self.console.isChecked(),
            smoke=self.smoke.isChecked(),
            archive=self.archive.isChecked(),
            generate=False,
            safe_mode=self.safe_mode.isChecked(),
        )
