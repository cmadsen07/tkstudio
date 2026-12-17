"""Designer side of M5: Imports panel, lock edits, runtime trace, Export dialog and export jobs."""

from __future__ import annotations

import json
import time

import pytest

pytest.importorskip("PySide6.QtWidgets")
pytest.importorskip("pygments")

from tkstudio.export import ExportOptions, host_target
from tkstudio.imports import load_lock
from tkstudio.imports.lock import LOCK_FILE
from tkstudio.qt.export_dialog import ExportDialog
from tkstudio.qt.imports_panel import COLUMNS, format_size


def wait_for(qapp, cond, timeout=60.0) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        qapp.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    return False


def logic_file(window):
    path = window.project.folder.root / "src" / "demo" / "logic" / "main.py"
    if not path.exists():
        window.project.mark_settings_dirty()
        window.save()
    return path


def test_imports_panel_fills_on_load(window, qapp):
    window.wait_for_imports()
    panel = window.imports_panel
    assert window.import_result is not None
    names = [panel.table.item(r, 0).data(0x0100) for r in range(panel.table.rowCount())]
    assert "tkinter" in names and "tkinter.ttk" in names
    assert panel.table.columnCount() == len(COLUMNS)
    assert panel.status_combo(names.index("tkinter")).currentText() == "auto"
    assert not panel.banner.isVisibleTo(panel)
    assert (window.project.folder.root / LOCK_FILE).is_file()
    assert "dev venv" in panel.env_label.text().lower()


def test_unresolved_import_shows_banner_and_problem(window, qapp):
    window.wait_for_imports()
    path = logic_file(window)
    path.write_text(path.read_text(encoding="utf-8") + "\nimport surely_not_installed_pkg_xyz\n", encoding="utf-8")
    window.save()
    window.wait_for_imports()
    panel = window.imports_panel
    assert panel.missing == ["surely_not_installed_pkg_xyz"]
    assert panel.banner.isVisibleTo(panel)
    codes = [p.code for p in window.problems.problems]
    assert "unresolved-import" in codes
    problem = next(p for p in window.problems.problems if p.code == "unresolved-import")
    assert problem.file == "src/demo/logic/main.py"
    # The install prompt suggests pip names.
    asked = []
    window.ask_text = lambda title, label, text: asked.append(text) or None
    assert window.ask_packages(["yaml", "surely_not_installed_pkg_xyz"]) is None
    assert asked == ["PyYAML surely_not_installed_pkg_xyz"]


def test_lock_edits_from_the_panel(window, qapp):
    window.wait_for_imports()
    root = window.project.folder.root
    assert window.set_import_status("tkinter.ttk", "hidden")
    window.wait_for_imports()
    assert load_lock(root).entry("tkinter.ttk").status == "hidden"
    row = window.imports_panel.row_of("tkinter.ttk")
    assert window.imports_panel.status_combo(row).currentText() == "hidden"

    window.ask_text = lambda *_a: "some.dynamic.module"
    assert window.add_hidden_import(window.ask_hidden_import())
    assert load_lock(root).manual_include == ["some.dynamic.module"]
    assert not window.add_hidden_import("  ")
    window.wait_for_imports()
    assert window.imports_panel.row_of("some.dynamic.module") >= 0
    # Setting it back to auto drops the hand-added include.
    window.set_import_status("some.dynamic.module", "auto")
    window.wait_for_imports()
    assert load_lock(root).manual_include == []
    assert load_lock(root).entry("some.dynamic.module") is None

    window.ask_multiline = lambda title, label, text: "PySide6\n\nIPython\n"
    assert window.edit_excludes()
    window.wait_for_imports()
    assert load_lock(root).excludes == ["IPython", "PySide6"]
    window.ask_multiline = lambda *_a: None
    assert not window.edit_excludes()


def test_runtime_trace_adds_hidden_import(window, qapp):
    window.wait_for_imports()
    root = window.project.folder.root
    window.on_imports_trace(["csv", "_csv", "demo.logic.main"])
    assert json.loads((root / ".tkstudio" / "trace" / "runtime.json").read_text())["modules"] == [
        "_csv",
        "csv",
        "demo.logic.main",
    ]
    window.wait_for_imports()
    entry = load_lock(root).entry("csv")
    assert entry is not None and entry.status == "hidden" and entry.source == ["runtime"]
    # Nothing new: no refresh is scheduled.
    window.on_imports_trace(["csv"])
    assert not window._refresh_timer.isActive()


def test_export_dialog_options(window, qapp):
    other = "linux" if host_target() == "windows" else "windows"
    dialog = ExportDialog(window.project.folder.project, other)
    assert dialog.selected_target() == other
    assert not dialog.smoke.isEnabled()
    assert "build kit" in dialog.note.text()
    dialog.target.setCurrentIndex(dialog.target.findData(host_target()))
    assert dialog.smoke.isEnabled()
    dialog.mode.setCurrentIndex(dialog.mode.findData("onedir"))
    dialog.console.setChecked(True)
    opts = dialog.options()
    assert (opts.target, opts.mode, opts.console, opts.smoke, opts.generate) == (
        host_target(),
        "onedir",
        True,
        True,
        False,
    )
    dialog.deleteLater()


def test_export_build_kit_job(window, qapp):
    other = "linux" if host_target() == "windows" else "windows"
    window.output.clear()
    job = window.export(ExportOptions(target=other, mode="onedir", console=True))
    assert job is not None and window.jobs.busy
    assert not window.a_export.isEnabled() and window.a_cancel_job.isEnabled()
    assert window.export(ExportOptions(target=other)) is None  # one job at a time
    assert wait_for(qapp, lambda: not window.jobs.busy, 120)
    result = window.last_export
    assert result is not None and result.ok, result and result.problems
    assert result.kit and result.output == window.project.folder.root / "dist" / f"{other}-buildkit"
    assert window.export_target() == other
    profile = window.project.folder.project.export[other]
    assert (profile.mode, profile.console) == ("onedir", True)  # saved to the profile
    assert "Build kit" in window.output.toPlainText()
    assert window.a_export.isEnabled()
    # Export again repeats the options.
    assert window.export_again() is not None
    assert wait_for(qapp, lambda: not window.jobs.busy, 120)
    assert window.last_export.ok


def test_export_failure_lands_in_problems(window, qapp):
    path = logic_file(window)
    path.write_text(path.read_text(encoding="utf-8") + "\nimport surely_not_installed_pkg_xyz\n", encoding="utf-8")
    other = "linux" if host_target() == "windows" else "windows"
    window.export(ExportOptions(target=other))
    assert wait_for(qapp, lambda: not window.jobs.busy, 120)
    assert not window.last_export.ok
    assert any(p.code == "unresolved-import" for p in window.export_problems)


def test_problem_activation_shows_imports(window, qapp, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    window.wait_for_imports()
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    window.problems.activated_other.emit("pyi-missing", "hidden_one")
    assert load_lock(window.project.folder.root).manual_include == ["hidden_one"]


def test_format_size():
    assert format_size(None) == ""
    assert format_size(1500) == "2 kB"
    assert format_size(2_500_000) == "2.5 MB"
