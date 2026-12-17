"""The designer's import tracking and export: Imports panel, dev venv, Export dialog.

:class:`BuildMixin` is mixed into :class:`~tkstudio.qt.main_window.MainWindow`.
The work itself is Qt-free (:mod:`tkstudio.imports`, :mod:`tkstudio.export`)
and runs as ``tkstudio`` CLI subprocesses (see :mod:`.jobs`); this module wires it to the window: the
Imports dock, the target selector, Build menu actions, the Output panel and
Problems.
"""

from __future__ import annotations

import dataclasses
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QComboBox, QDialog, QDockWidget, QInputDialog, QMessageBox

from ..export import ExportOptions, ExportResult, host_target
from ..export.pipeline import build_dir
from ..export.report import load_history
from ..export.venv import dev_python, dev_venv_dir
from ..imports import ImportsLock, TrackResult, load_lock, pip_name, record_trace, save_lock
from ..model.errors import ModelError
from ..model.validation import Problem
from .export_dialog import TARGET_LABELS, ExportDialog
from .export_settings import ExportSettingsDialog, SizeReportDialog
from .imports_panel import ImportsPanel
from .jobs import Job, JobOutcome, JobRunner, cli_args

if TYPE_CHECKING:
    from .session import ProjectSession

__all__ = ["IMPORT_PROBLEM_CODES", "REFRESH_DELAY_MS", "BuildMixin"]

REFRESH_DELAY_MS = 400
#: Problems whose fix lives in the Imports panel.
IMPORT_PROBLEM_CODES = {"unresolved-import", "pyi-missing", "imports-lock", "imports-probe", "tk-missing"}


class BuildMixin:
    """Import tracking and export for the main window. Expects the MainWindow attributes it uses."""

    project: ProjectSession | None

    # ------------------------------------------------------------ setup

    def _init_build(self) -> None:
        self.imports_panel = ImportsPanel()
        self.import_problems: list[Problem] = []
        self.export_problems: list[Problem] = []
        self.import_result: TrackResult | None = None
        self.last_export: ExportResult | None = None
        self.last_export_options: ExportOptions | None = None
        self.jobs = JobRunner(self)  # type: ignore[arg-type]
        self.jobs.line.connect(lambda line: self.output.append_text(line + "\n", "stdout"))  # type: ignore[attr-defined]
        self.jobs.started.connect(self._on_job_started)
        self.jobs.finished.connect(self._on_job_finished)
        self._refresh_job: Job | None = None
        self._refresh_again = False
        self._refresh_timer = QTimer(self)  # type: ignore[arg-type]
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.setInterval(REFRESH_DELAY_MS)
        self._refresh_timer.timeout.connect(self.refresh_imports)
        p = self.imports_panel
        p.refresh_requested.connect(self.refresh_imports)
        p.venv_requested.connect(lambda: self.update_dev_venv())
        p.install_requested.connect(lambda modules: self.install_packages(self.ask_packages(modules)))
        p.status_changed.connect(self.set_import_status)
        p.add_hidden_requested.connect(lambda: self.add_hidden_import(self.ask_hidden_import()))
        p.excludes_requested.connect(self.edit_excludes)
        #: Replaced in tests: (title, label, text) -> text or None.
        self.ask_text = self._ask_text
        self.ask_multiline = self._ask_multiline

    def _build_target_selector(self) -> QComboBox:
        combo = QComboBox()
        for key, label in TARGET_LABELS.items():
            combo.addItem(label, key)
        saved = str(self.settings.value("export_target", host_target()))  # type: ignore[attr-defined]
        combo.setCurrentIndex(max(0, combo.findData(saved)))
        combo.setToolTip(
            "Export target. This machine's OS gives a full build; the other OS gives a build kit to run there."
        )
        combo.currentIndexChanged.connect(
            lambda _i: self.settings.setValue("export_target", self.export_target())  # type: ignore[attr-defined]
        )
        return combo

    def export_target(self) -> str:
        return str(self.target.currentData())  # type: ignore[attr-defined]

    def set_export_target(self, target: str) -> None:
        index = self.target.findData(target)  # type: ignore[attr-defined]
        if index >= 0:
            self.target.setCurrentIndex(index)  # type: ignore[attr-defined]

    @property
    def imports_dock(self) -> QDockWidget:
        return self.imports_panel.parentWidget()  # type: ignore[return-value]

    def show_imports(self) -> None:
        dock = self.imports_dock
        if isinstance(dock, QDockWidget):
            dock.show()
            dock.raise_()
            if dock.height() < 260:
                self.resizeDocks([dock], [300], Qt.Orientation.Vertical)  # type: ignore[attr-defined]

    # ------------------------------------------------------------ project lifecycle

    def _build_project_loaded(self) -> None:
        self.import_problems = []
        self.export_problems = []
        self.import_result = None
        self.imports_panel.set_result(None)
        self.imports_panel.set_enabled(True)
        self._update_environment()
        self.refresh_imports()

    def _build_teardown(self) -> None:
        self._refresh_timer.stop()
        self.jobs.cancel()
        self.jobs.wait()
        if self._refresh_job is not None:
            self._refresh_job.cancel()
            self._refresh_job.wait(5000)
            self._refresh_job = None
        self._refresh_again = False
        self.import_problems = []
        self.export_problems = []
        self.import_result = None
        self.imports_panel.set_result(None)
        self.imports_panel.set_enabled(False)
        self.imports_panel.set_environment("No project open.", False)

    def _update_environment(self) -> None:
        if self.project is None:
            return
        root = self.project.folder.root
        python = dev_python(root, fallback=False)
        if python is None:
            text = (
                "No dev venv yet: dev runs use TkStudio's own Python. Create one so the app runs with only "
                "the packages it ships with."
            )
        else:
            rel = dev_venv_dir(root).relative_to(root).as_posix() if python.is_relative_to(root) else str(python)
            minor = self.import_result.lock.python if self.import_result else None
            text = f"Dev venv: {rel}" + (f" (Python {minor})" if minor else "")
        self.imports_panel.set_environment(text, python is not None)

    # ------------------------------------------------------------ imports

    def schedule_imports_refresh(self) -> None:
        if self.project is not None:
            self._refresh_timer.start()

    def refresh_imports(self) -> Job | None:
        """Re-scan the saved project in the background and update the panel, Problems and the lock."""
        if self.project is None:
            return None
        if self._refresh_job is not None:
            self._refresh_again = True
            return self._refresh_job
        job = Job("Refresh imports", cli_args("imports", str(self.project.folder.root)), self)  # type: ignore[arg-type]
        job.done.connect(lambda outcome, job=job: self._on_imports(job, outcome))
        self._refresh_job = job
        job.start()
        return job

    def _on_imports(self, job: Job, outcome: JobOutcome) -> None:
        if self._refresh_job is job:
            self._refresh_job = None
        job.deleteLater()
        if self.project is None:
            return
        result = None
        if isinstance(outcome.result, dict):
            try:
                result = TrackResult.from_dict(outcome.result)
            except (KeyError, TypeError, ValueError):
                result = None
        if result is None:
            detail = outcome.tail.strip().splitlines()[-1:] or [f"exit code {outcome.code}"]
            self.import_problems = [Problem("warning", "imports-probe", f"imports were not refreshed: {detail[0]}")]
        else:
            self.import_result = result
            self.import_problems = list(result.problems)
            self.imports_panel.set_result(result)
            self._update_environment()
        self.update_problems()  # type: ignore[attr-defined]
        if self._refresh_again:
            self._refresh_again = False
            self.refresh_imports()

    def wait_for_imports(self, ms: int = 60000) -> None:
        """Block until pending refreshes have finished and been applied (tests)."""
        from PySide6.QtCore import QCoreApplication, QDeadlineTimer

        deadline = QDeadlineTimer(ms)
        while (self._refresh_job is not None or self._refresh_timer.isActive()) and not deadline.hasExpired():
            if self._refresh_timer.isActive() and self._refresh_job is None:
                self._refresh_timer.stop()
                self.refresh_imports()
            job = self._refresh_job
            if job is not None:
                job.wait(100)
            QCoreApplication.processEvents()

    def on_imports_trace(self, modules: list[str]) -> None:
        if self.project is None:
            return
        if record_trace(self.project.folder.root, [m for m in modules if isinstance(m, str)]):
            self.schedule_imports_refresh()

    def _edit_lock(self, change) -> bool:
        if self.project is None:
            return False
        root = self.project.folder.root
        try:
            lock = load_lock(root) or (self.import_result.lock if self.import_result else ImportsLock())
        except ModelError as exc:
            QMessageBox.warning(self, "Imports", f"imports.lock.json is invalid: {exc}")  # type: ignore[arg-type]
            return False
        change(lock)
        if save_lock(root, lock):
            self.refresh_imports()
        return True

    def set_import_status(self, module: str, status: str) -> bool:
        def change(lock: ImportsLock) -> None:
            entry = lock.entry(module)
            if entry is not None:
                entry.status = status
            if status != "hidden" and module in lock.manual_include:
                lock.manual_include.remove(module)  # no longer forced in by hand

        return self._edit_lock(change)

    def add_hidden_import(self, module: str | None) -> bool:
        module = (module or "").strip()
        if not module:
            return False
        return self._edit_lock(lambda lock: lock.manual_include.append(module))

    def ask_hidden_import(self) -> str | None:
        return self.ask_text("Add hidden import", "Module that PyInstaller should always bundle:", "")

    def edit_excludes(self) -> bool:
        lock = self.import_result.lock if self.import_result else ImportsLock()
        text = self.ask_multiline(
            "Excludes",
            "Modules left out of every build, one per line. Remove a line if a library needs that module.",
            "\n".join(sorted(set(lock.excludes))),
        )
        if text is None:
            return False
        names = sorted({line.strip() for line in text.splitlines() if line.strip()})

        def change(lock: ImportsLock) -> None:
            lock.excludes = names

        return self._edit_lock(change)

    def _ask_text(self, title: str, label: str, text: str) -> str | None:
        value, ok = QInputDialog.getText(self, title, label, text=text)  # type: ignore[arg-type]
        return value if ok else None

    def _ask_multiline(self, title: str, label: str, text: str) -> str | None:
        value, ok = QInputDialog.getMultiLineText(self, title, label, text)  # type: ignore[arg-type]
        return value if ok else None

    def ask_packages(self, modules: list[str]) -> list[str] | None:
        names = " ".join(dict.fromkeys(pip_name(m) for m in modules))
        text = self.ask_text(
            "Install packages",
            "Install into the project's dev venv (pip names, space-separated; add ==version to pin one):",
            names,
        )
        return text.split() if text else None

    # ------------------------------------------------------------ dev venv and installs

    def update_dev_venv(self, packages: list[str] | None = None) -> Job | None:
        if self.project is None:
            return None
        if self.is_dirty() and not self.save(restart=False):  # type: ignore[attr-defined]
            return None
        install = list(packages or [])
        args = cli_args("venv", str(self.project.folder.root), *(["--install", *install] if install else []))
        title = f"Install {' '.join(install)}" if install else "Dev venv"
        return self._start_job(title, args)

    def install_packages(self, packages: list[str] | None) -> Job | None:
        if not packages:
            return None
        return self.update_dev_venv(packages)

    # ------------------------------------------------------------ export

    def export_dialog(self) -> Job | None:
        if self.project is None:
            return None
        dialog = ExportDialog(self.project.folder.project, self.export_target(), self)  # type: ignore[arg-type]
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return None
        return self.export(dialog.options())

    def export(self, options: ExportOptions) -> Job | None:
        """Save the profile choices and the project, then run the export pipeline in the background."""
        if self.project is None:
            return None
        self.set_export_target(options.target)
        profile = self.project.folder.project.export[options.target]
        mode = options.mode or profile.mode
        console = profile.console if options.console is None else options.console
        if (profile.mode, profile.console) != (mode, console):
            profile.mode, profile.console = mode, console
            self.project.mark_settings_dirty()
        if self.is_dirty() and not self.save(restart=False):  # type: ignore[attr-defined]
            return None
        self.last_export_options = dataclasses.replace(options)
        args = [str(self.project.folder.root), "--target", options.target, "--no-generate"]
        if options.mode:
            args += ["--mode", options.mode]
        if options.console is not None:
            args.append("--console" if options.console else "--no-console")
        if not options.smoke:
            args.append("--no-smoke")
        if options.archive:
            args.append("--archive")
        if options.kit:
            args.append("--kit")
        if options.safe_mode:
            args.append("--safe-mode")
        self.export_problems = []
        self.update_problems()  # type: ignore[attr-defined]
        return self._start_job(
            f"Export for {TARGET_LABELS.get(options.target, options.target)}", cli_args("export", *args)
        )

    def export_settings(self, accept: bool | None = None) -> ExportSettingsDialog | None:
        """Edit icon, splash, version info and data files of each target (``accept`` skips the dialog in tests)."""
        if self.project is None:
            return None
        folder = self.project.folder
        dialog = ExportSettingsDialog(folder.project, folder.root, self.export_target(), self)  # type: ignore[arg-type]
        if accept is None:
            accepted = dialog.exec() == QDialog.DialogCode.Accepted
        else:
            accepted = accept
        if not accepted:
            return dialog
        for target, profile in dialog.result_profiles().items():
            folder.project.export[target] = profile
        self.project.mark_settings_dirty()
        self._update_title()  # type: ignore[attr-defined]
        self.show_status("Export settings changed; they are saved with the project")  # type: ignore[attr-defined]
        return dialog

    def size_report(self, show: bool = True) -> SizeReportDialog | None:
        """The latest build of the selected target by package, compared with the build before it."""
        if self.project is None:
            return None
        history = load_history(build_dir(self.project.folder.root, self.export_target()))
        dialog = SizeReportDialog(history, self)  # type: ignore[arg-type]
        if show:
            dialog.show()
        self._size_dialog = dialog
        return dialog

    def export_again(self) -> Job | None:
        """Repeat the last export (or export for the selected target with the profile's settings)."""
        options = self.last_export_options or ExportOptions(target=self.export_target())
        return self.export(dataclasses.replace(options))

    def open_export_folder(self) -> bool:
        if self.project is None:
            return False
        dist = self.project.folder.root / "dist"
        dist.mkdir(exist_ok=True)
        return QDesktopServices.openUrl(QUrl.fromLocalFile(str(dist)))

    def cancel_job(self) -> None:
        self.jobs.cancel()

    # ------------------------------------------------------------ jobs

    def _start_job(self, title: str, args: list[str]) -> Job | None:
        if self.jobs.busy:
            self.show_status(f"Wait for “{self.jobs.job.title}” to finish first")  # type: ignore[attr-defined, union-attr]
            return None
        return self.jobs.start(title, args)

    def _on_job_started(self, title: str) -> None:
        self.output.append_text(f"▶ {title}\n", "info")  # type: ignore[attr-defined]
        self.output_dock.show()  # type: ignore[attr-defined]
        self.output_dock.raise_()  # type: ignore[attr-defined]
        self._sync_actions()  # type: ignore[attr-defined]

    def _on_job_finished(self, outcome: JobOutcome) -> None:
        title, ok = outcome.title, outcome.ok
        payload = outcome.result
        if isinstance(payload, dict) and "target" in payload and "kit" in payload:
            result = ExportResult.from_dict(payload)
            self.last_export = result
            self.export_problems = [p for p in result.problems if p.code != "export-cancelled"]
            ok = result.ok
            if result.ok:
                where = result.output
                root = self.project.folder.root if self.project else None
                rel = where.relative_to(root).as_posix() if root and where and where.is_relative_to(root) else where
                message = f"{title}: done, {rel}"
                if result.smoke:
                    message += " (smoke test passed)"
            else:
                message = f"{title}: failed; see Problems and Output"
        elif outcome.cancelled:
            message = f"{title}: cancelled"
        elif ok:
            message = f"{title}: done"
        else:
            last = outcome.tail.strip().splitlines()[-1:] or [f"exit code {outcome.code}"]
            message = f"{title}: failed: {last[0]}"
        self.output.append_text(f"■ {message}\n", "info" if ok else "stderr")  # type: ignore[attr-defined]
        self.show_status(message)  # type: ignore[attr-defined]
        self._update_environment()
        self.update_problems()  # type: ignore[attr-defined]
        self._sync_actions()  # type: ignore[attr-defined]
        self.refresh_imports()

    def activate_import_problem(self, code: str, path: str) -> None:
        """Problems double-click on an import problem: show the panel, and offer the fix for pyi-missing."""
        self.show_imports()
        if code == "pyi-missing" and path:
            answer = QMessageBox.question(
                self,  # type: ignore[arg-type]
                "Add hidden import",
                f"Add {path} as a hidden import, so PyInstaller always bundles it?",
            )
            if answer == QMessageBox.StandardButton.Yes:
                self.add_hidden_import(path)
