"""M10: version info, splash, data files, safe mode, size report and build history."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

from tkstudio.codegen import generate_project
from tkstudio.export import ExportOptions, export_project, host_target
from tkstudio.export.pipeline import build_dir
from tkstudio.export.report import (
    HISTORY_LIMIT,
    BuildRecord,
    append_history,
    explain,
    fmt_size,
    load_history,
    size_report,
)
from tkstudio.export.spec import SpecOptions, generate_spec, version_file_text
from tkstudio.imports import load_lock, save_lock
from tkstudio.model import GridCell, ProjectFolder, WidgetNode
from tkstudio.model.project import VersionInfo
from tkstudio.widgets import builtin_registry

REG = builtin_registry()

# A 1x1 transparent PNG.
PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
    "0000000d49444154789c6360000002000154a24f5d0000000049454e44ae426082"
)


@pytest.fixture
def project(tmp_path) -> ProjectFolder:
    folder = ProjectFolder.create(tmp_path / "proj", "Size Demo")
    folder.forms["main"].root.children.append(
        WidgetNode(type="ttk.Button", name="btn_go", props={"text": "Go"}, grid=GridCell(0, 0))
    )
    folder.save()
    generate_project(folder, REG)
    return folder


def _kit(project, target="windows", **kw):
    result = export_project(project, REG, ExportOptions(target=target, kit=True, **kw), lambda _l: None)
    assert result.ok, result.problems
    kit = project.root / "dist" / f"{target}-buildkit"
    return result, kit, next(kit.glob("*.spec")).read_text(encoding="utf-8")


# ------------------------------------------------------------------ spec


def test_version_file_text_is_a_valid_python_expression():
    text = version_file_text(
        "RFTool", VersionInfo(company="ACME", product="RF Tool", file_version="2.3", copyright="(c) me")
    )
    assert "filevers=(2, 3, 0, 0)" in text
    assert "StringStruct('CompanyName', 'ACME')" in text
    assert "StringStruct('OriginalFilename', 'RFTool.exe')" in text
    # PyInstaller evaluates the file; it must at least parse.
    compile(text, "version_info.txt", "eval")


@pytest.mark.parametrize("mode", ["onefile", "onedir"])
def test_spec_with_splash_and_version(mode):
    spec = generate_spec(
        SpecOptions(
            name="App", target="windows", mode=mode, version_file="version_info.txt", splash="data/splash/s.png"
        )
    )
    compile(spec, "App.spec", "exec")
    assert "version=os.path.join(SPECPATH, 'version_info.txt')" in spec
    assert "splash = Splash(" in spec and "os.path.join(SPECPATH, 'data', 'splash', 's.png')" in spec
    exe = spec[spec.index("exe = EXE(") :]
    assert "    splash,\n" in exe and "    splash.binaries,\n" in exe
    linux = generate_spec(SpecOptions(name="App", target="linux", mode=mode, version_file="version_info.txt"))
    assert "version=None" in linux and "Splash(" not in linux


def test_kit_has_version_splash_and_data_files(project):
    (project.root / "assets" / "splash.png").write_bytes(PNG)
    (project.root / "data").mkdir()
    (project.root / "data" / "table.csv").write_text("a,b\n1,2\n")
    profile = project.project.export["windows"]
    profile.splash = "assets/splash.png"
    profile.version_info = VersionInfo(company="ACME", product="Size Demo", file_version="1.4.2")
    profile.data_files = [("data/table.csv", "data")]
    project.save()
    _result, kit, spec = _kit(project)
    assert (kit / "version_info.txt").is_file()
    assert "filevers=(1, 4, 2, 0)" in (kit / "version_info.txt").read_text()
    assert (kit / "data" / "splash" / "splash.png").is_file()
    assert (kit / "data" / "data" / "table.csv").is_file()
    assert "(os.path.join(SPECPATH, 'data', 'data', 'table.csv'), 'data')" in spec
    assert "Splash(" in spec and "version=os.path.join(SPECPATH, 'version_info.txt')" in spec
    # The assets folder rides along by default (it holds the splash image).
    assert "'assets')" in spec


def test_bad_splash_and_version_stop_the_export(project):
    profile = project.project.export["windows"]
    profile.splash = "assets/missing.png"
    profile.version_info = VersionInfo(file_version="1.x")
    project.save()
    result = export_project(project, REG, ExportOptions(target="windows", kit=True), lambda _l: None)
    assert not result.ok
    codes = {p.code for p in result.problems}
    assert {"export-splash", "export-version"} <= codes


def test_safe_mode_drops_the_default_excludes(project):
    export_project(project, REG, ExportOptions(target="linux", kit=True), lambda _l: None)
    lock = load_lock(project.root)
    lock.manual_exclude = ["my_debug_tools"]
    save_lock(project.root, lock)
    _r, _kit_dir, spec = _kit(project, "linux")
    assert "'PySide6'" in spec and "'my_debug_tools'" in spec
    _r, _kit_dir, safe = _kit(project, "linux", safe_mode=True)
    assert "'PySide6'" not in safe and "'my_debug_tools'" in safe


def test_cli_safe_mode_flag(project, capsys):
    from tkstudio.cli import main

    assert main(["export", str(project.root), "--target", "linux", "--kit", "--safe-mode"]) == 0
    spec = next((project.root / "dist" / "linux-buildkit").glob("*.spec")).read_text()
    assert "'PySide6'" not in spec


# ------------------------------------------------------------------ size report


def _toc(path: Path, entries) -> None:
    path.write_text(repr(("x", list(entries))), encoding="utf-8")


def test_size_report_groups_files(tmp_path):
    site = tmp_path / "venv" / "lib" / "site-packages"
    files = {
        "numpy/core.py": 100_000,
        "numpy.libs/libopenblas.so": 5000,
        "PIL/Image.py": 300,
        "pillow.libs/libjpeg.so": 700,
        "app/logic/main.py": 50,
    }
    for rel, size in files.items():
        p = site / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"x" * size)
    libpy = tmp_path / "libpython3.12.so"
    libpy.write_bytes(b"x" * 4000)
    tcl = tmp_path / "init.tcl"
    tcl.write_bytes(b"x" * 600)
    os_py = Path(os.__file__)
    work = tmp_path / "work"
    work.mkdir()
    _toc(
        work / "PYZ-00.toc",
        [
            ("numpy.core", str(site / "numpy/core.py"), "PYMODULE"),
            ("PIL.Image", str(site / "PIL/Image.py"), "PYMODULE"),
            ("app.logic.main", str(site / "app/logic/main.py"), "PYMODULE"),
            ("os", str(os_py), "PYMODULE"),
        ],
    )
    _toc(
        work / "COLLECT-00.toc",
        [
            ("numpy.libs/libopenblas.so", str(site / "numpy.libs/libopenblas.so"), "BINARY"),
            ("pillow.libs/libjpeg.so", str(site / "pillow.libs/libjpeg.so"), "BINARY"),
            ("libpython3.12.so", str(libpy), "BINARY"),
            ("_tcl_data/init.tcl", str(tcl), "DATA"),
            ("numpy.core", str(site / "numpy/core.py"), "PYMODULE"),  # listed twice: counted once
        ],
    )
    groups = size_report(work, "app")
    assert groups["numpy"] == 105_000
    assert groups["PIL"] == 1000
    assert groups["your app"] == 50
    assert groups["Python runtime"] == 4000
    assert groups["Tcl/Tk"] == 600
    assert groups["Python standard library"] == os_py.stat().st_size
    assert next(iter(groups)) == "numpy"  # largest first
    (work / "broken.toc").write_text("not python (")
    assert size_report(work, "app") == groups


def test_history_and_explanation(tmp_path):
    first = BuildRecord.now(
        target="windows", mode="onedir", size=20_000_000, excludes=["PySide6"], groups={"numpy": 9_000_000}
    )
    assert "First recorded build" in explain(None, first)[0]
    append_history(tmp_path, first)
    second = BuildRecord.now(
        target="windows",
        mode="onefile",
        size=31_000_000,
        safe_mode=True,
        excludes=[],
        datas=["data/big.bin -> data"],
        splash=True,
        groups={"numpy": 9_500_000, "matplotlib": 11_000_000, "data": 3_000_000},
    )
    history = append_history(tmp_path, second)
    assert [r.size for r in history] == [20_000_000, 31_000_000]
    assert load_history(tmp_path)[-1].groups["matplotlib"] == 11_000_000
    text = "\n".join(explain(first, second))
    assert "+11.0 MB" in text and "Size 20.0 MB -> 31.0 MB" in text
    assert "onedir to onefile" in text
    assert "Safe mode is on" in text
    assert "No longer excluded: PySide6" in text
    assert "Data files added: data/big.bin -> data" in text
    assert "splash screen was added" in text
    assert "+11.0 MB matplotlib (new in this build)" in text
    assert "+500 kB numpy (9.0 MB -> 9.5 MB)" in text
    same = BuildRecord.now(target="windows", mode="onefile", size=31_000_100, groups=second.groups)
    assert explain(second, same)[-1] == "No noticeable change." or "Safe mode is off" in "\n".join(
        explain(second, same)
    )
    # The history keeps the last HISTORY_LIMIT builds.
    for i in range(HISTORY_LIMIT + 3):
        append_history(tmp_path, BuildRecord.now(target="linux", mode="onedir", size=i))
    data = json.loads((tmp_path / "build-history.json").read_text())
    assert len(data["builds"]) == HISTORY_LIMIT and data["builds"][-1]["size"] == HISTORY_LIMIT + 2
    assert fmt_size(-1500) == "-2 kB"


# ------------------------------------------------------------------ designer


def test_export_settings_and_size_report_dialogs(window, qapp, tmp_path):
    pytest.importorskip("PySide6.QtWidgets")
    from tkstudio.qt.export_dialog import ExportDialog
    from tkstudio.qt.export_settings import ExportSettingsDialog, SizeReportDialog

    folder = window.project.folder
    (folder.root / "assets" / "logo.png").write_bytes(PNG)
    (folder.root / "docs").mkdir()
    dialog = ExportSettingsDialog(folder.project, folder.root, "windows")
    dialog.splash.edit.setText("assets/logo.png")
    dialog.company.setText("ACME")
    dialog.file_version.setText("3.1.0")
    dialog.pick_file = lambda: str(folder.root / "assets" / "logo.png")
    dialog.pick_folder = lambda: str(folder.root / "docs")
    assert dialog.add_file() and dialog.add_folder()
    assert not dialog._add(str(tmp_path / "elsewhere.txt"), False)
    assert dialog.data_rows() == [("assets/logo.png", "assets"), ("docs", "docs")]
    dialog.target.setCurrentIndex(dialog.target.findData("linux"))  # switching keeps the windows edits
    assert not dialog.version_box.isEnabled()
    dialog.target.setCurrentIndex(dialog.target.findData("windows"))
    assert dialog.company.text() == "ACME"
    profiles = dialog.result_profiles()
    assert profiles["windows"].splash == "assets/logo.png"
    assert profiles["windows"].version_info.file_version == "3.1.0"
    assert profiles["windows"].data_files == [("assets/logo.png", "assets"), ("docs", "docs")]
    dialog.deleteLater()

    window.set_export_target("windows")
    assert window.export_settings(accept=True) is not None
    assert window.project.is_dirty()

    report = window.size_report(show=False)
    assert "No builds recorded" in report.summary.toPlainText()
    build = build_dir(folder.root, "windows")
    append_history(build, BuildRecord.now(target="windows", mode="onedir", size=10_000_000, groups={"a": 5_000_000}))
    append_history(
        build,
        BuildRecord.now(
            target="windows", mode="onedir", size=14_000_000, groups={"a": 5_000_000, "matplotlib": 4_000_000}
        ),
    )
    report = window.size_report(show=False)
    assert "+4.0 MB matplotlib (new in this build)" in report.summary.toPlainText()
    rows = {report.table.item(r, 0).text(): report.table.item(r, 3).text() for r in range(report.table.rowCount())}
    assert rows["matplotlib"] == "+4.0 MB" and rows["a"] == ""
    assert isinstance(report, SizeReportDialog)

    export = ExportDialog(folder.project, "windows")
    export.safe_mode.setChecked(True)
    assert export.options().safe_mode
    export.deleteLater()


# ------------------------------------------------------------------ real builds (slow)


@pytest.mark.skipif(not os.environ.get("TKSTUDIO_EXPORT_TEST"), reason="set TKSTUDIO_EXPORT_TEST=1 for a real build")
def test_real_exports_record_and_explain_the_size_difference(project):
    """M10 done-when: the size difference between two builds is visible and explained."""
    target = host_target()
    log: list[str] = []
    first = export_project(project, REG, ExportOptions(target=target, mode="onedir"), log.append)
    assert first.ok, first.problems
    assert first.groups and "Python runtime" in first.groups
    assert any(line.startswith("First recorded build") for line in first.explanation)

    big = project.root / "data" / "big.bin"
    big.parent.mkdir()
    big.write_bytes(os.urandom(3_000_000))
    project.project.export[target].data_files = [("data/big.bin", "data")]
    project.project.export[target].splash = None
    project.save()
    second = export_project(project, REG, ExportOptions(target=target, mode="onedir"), log.append)
    assert second.ok, second.problems
    text = "\n".join(second.explanation)
    assert "Data files added: data/big.bin -> data" in text
    assert "data (new in this build)" in text
    assert second.size - first.size > 2_900_000
    history = load_history(build_dir(project.root, target))
    assert len(history) == 2
    assert any("Size report" in line for line in log)
    print("\n".join(second.explanation), file=sys.stderr)
