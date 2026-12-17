"""Export: flattening, spec generation, build kits and the venv helpers.

A real PyInstaller build is slow and needs network access, so it runs only
when TKSTUDIO_EXPORT_TEST=1 (the CI export job sets it).
"""

from __future__ import annotations

import ast
import os
import sys
from pathlib import Path

import pytest

from tkstudio.cli import main
from tkstudio.codegen import generate_project
from tkstudio.export import ExportOptions, app_name, executable_path, export_project, generate_spec, host_target
from tkstudio.export.flatten import flatten, strip_dev_hooks, verify
from tkstudio.export.pipeline import kit_scripts, parse_warnings, plan_datas
from tkstudio.export.spec import SpecOptions
from tkstudio.export.venv import Cancel, Cancelled, CommandError, run_logged
from tkstudio.model import GridCell, WidgetNode
from tkstudio.model.io import ProjectFolder
from tkstudio.widgets.builtin import builtin_registry


@pytest.fixture
def project(tmp_path) -> ProjectFolder:
    folder = ProjectFolder.create(tmp_path / "proj", "Demo App")
    folder.forms["main"].root.children.append(
        WidgetNode(type="ttk.Button", name="btn_go", props={"text": "Go"}, grid=GridCell(0, 0))
    )
    folder.save()
    generate_project(folder, builtin_registry())
    return folder


# --------------------------------------------------------------------- flatten


def test_strip_dev_hooks():
    src = (
        "class AUI(FormBase):\n"
        '    _tks_root = "frm_root"\n'
        "    _tks_uids = {  # dev hook\n"
        '        "a": "1",\n'
        "    }\n"
        "    def __init__(self, master):\n"
        "        self._build_ui(master)\n"
        "        self._tks_built()\n"
    )
    out, changed = strip_dev_hooks(src)
    assert changed
    assert "_tks_uids" not in out and "_tks_built" not in out
    assert "_tks_root" in out and "self._build_ui(master)" in out
    ast.parse(out)
    assert strip_dev_hooks("x = 1\n") == ("x = 1\n", False)


def test_flatten_and_verify(project, tmp_path):
    build = tmp_path / "build"
    (project.root / "src" / "demo_app" / "__pycache__").mkdir(exist_ok=True)
    (project.root / "src" / "demo_app" / "__pycache__" / "junk.pyc").write_bytes(b"x")
    result = flatten(project, build)
    assert "demo_app/ui/ui_main.py" in result.files
    assert result.stripped == ["demo_app/ui/ui_main.py"]
    ui = (build / "src" / "demo_app" / "ui" / "ui_main.py").read_text()
    assert "_tks_uids" not in ui and "_tks_built" not in ui
    # The project's own file keeps its dev hooks.
    assert "_tks_uids" in (project.root / "src" / "demo_app" / "ui" / "ui_main.py").read_text()
    assert not (build / "src" / "demo_app" / "__pycache__").exists()
    entry = (build / "_tks_entry.py").read_text()
    assert 'runpy.run_module("demo_app"' in entry
    assert verify(build / "src") == []

    (build / "src" / "demo_app" / "logic" / "bad.py").write_text("import tkstudio_runtime.dev\n")
    (build / "src" / "demo_app" / "ui" / "ui_x.py").write_text("class X:\n    _tks_uids = {}\n")
    issues = verify(build / "src")
    assert any("tkstudio_runtime" in i for i in issues)
    assert any("_tks_uids" in i for i in issues)


def test_flattened_app_runs_without_tkstudio(project, tmp_path):
    """The flattened source imports and its form class builds without tkstudio_runtime."""
    build = tmp_path / "build"
    flatten(project, build)
    code = (
        "import sys, builtins\n"
        "real = builtins.__import__\n"
        "def guard(name, *a, **k):\n"
        "    if name.startswith('tkstudio'):\n"
        "        raise ImportError('tkstudio is not shipped: ' + name)\n"
        "    return real(name, *a, **k)\n"
        "builtins.__import__ = guard\n"
        "import demo_app.logic.main as m\n"
        "print(m.MainForm.__mro__[1].__name__)\n"
    )
    import subprocess

    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    out = subprocess.run(
        [sys.executable, "-c", code], cwd=build / "src", capture_output=True, text=True, env=env, timeout=60
    )
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == "MainFormUI"


# --------------------------------------------------------------------- spec


@pytest.mark.parametrize("mode", ["onefile", "onedir"])
@pytest.mark.parametrize("target", ["windows", "linux"])
def test_generate_spec(target, mode):
    text = generate_spec(
        SpecOptions(
            name="DemoApp",
            target=target,
            mode=mode,
            console=True,
            icon="data/icon/app.ico",
            datas=[("data/assets", "assets")],
            hiddenimports=["b", "a", "a"],
            excludes=["PySide6"],
        )
    )
    tree = ast.parse(text)
    assert tree is not None
    assert "os.path.join(SPECPATH, 'data', 'assets'), 'assets'" in text
    assert "hiddenimports=[\n        'a',\n        'b',\n    ]" in text
    assert "console=True" in text
    assert ("COLLECT(" in text) == (mode == "onedir")
    assert ("exclude_binaries=True" in text) == (mode == "onedir")
    if target == "windows":
        assert "icon=os.path.join(SPECPATH, 'data', 'icon', 'app.ico')" in text
    else:
        assert "icon=None" in text
    with pytest.raises(ValueError):
        generate_spec(SpecOptions(name="x", target="mac"))


def test_app_name_and_executable_path(tmp_path):
    assert app_name("RF Tool", "rf_tool") == "RFTool"
    assert app_name("!!!", "pkg") == "pkg"
    assert executable_path(tmp_path, "A", "windows", "onefile") == tmp_path / "A.exe"
    assert executable_path(tmp_path, "A", "linux", "onedir") == tmp_path / "A" / "A"


def test_plan_datas(project):
    profile = project.project.export["linux"]
    assert plan_datas(project, profile) == ([], [])  # empty assets/ is not bundled
    (project.root / "assets" / "logo.png").write_bytes(b"png")
    assert plan_datas(project, profile)[0] == [("assets", "assets")]
    (project.root / "data.csv").write_text("a,b\n")
    profile.data_files = [("data.csv", "."), ("missing.txt", "x"), ("/etc/passwd", "x"), ("assets/logo.png", "img")]
    datas, problems = plan_datas(project, profile)
    assert datas == [("data.csv", "."), ("assets/logo.png", "img")]
    assert len(problems) == 2 and all(p.code == "export-data" for p in problems)


def test_parse_warnings():
    text = (
        "missing module named nt - imported by os (delayed, conditional, optional)\n"
        "missing module named fancy - imported by demo_app.logic.main (top-level)\n"
        "missing module named opt - imported by demo_app.logic.main (optional)\n"
        "missing module named lib_internal - imported by somelib (top-level)\n"
        "missing module named both - imported by somelib (top-level), demo_app.app (top-level)\n"
    )
    assert parse_warnings(text, "demo_app") == ["fancy", "both"]


def test_kit_scripts():
    win = kit_scripts("DemoApp", "windows", "onefile", "3.12")
    assert set(win) == {"build.bat", "README.txt"}
    assert "py -3.12" in win["build.bat"] and "dist\\DemoApp.exe" in win["build.bat"]
    assert "\r\n" in win["build.bat"]
    lin = kit_scripts("DemoApp", "linux", "onedir", "3.12")
    assert "python3.12" in lin["build.sh"] and "./dist/DemoApp/DemoApp" in lin["build.sh"]
    assert "TKSTUDIO_SMOKE=1" in lin["build.sh"]


# --------------------------------------------------------------------- pipeline (no build)


@pytest.mark.parametrize("target", ["windows", "linux"])
def test_export_build_kit(project, target):
    lines: list[str] = []
    result = export_project(
        project, builtin_registry(), ExportOptions(target=target, kit=True, archive=True), lines.append
    )
    assert result.ok, result.problems
    kit = project.root / "dist" / f"{target}-buildkit"
    assert result.output == kit
    script = "build.bat" if target == "windows" else "build.sh"
    for name in ("src", "_tks_entry.py", "DemoApp.spec", "requirements.lock.txt", script, "README.txt"):
        assert (kit / name).exists(), name
    assert "pyinstaller==" in (kit / "requirements.lock.txt").read_text()
    assert result.archive is not None and result.archive.name == f"DemoApp-{target}-buildkit.zip"
    assert result.log_file is not None and "Build kit" in result.log_file.read_text()
    assert (project.root / ".tkstudio" / "imports.lock.json").is_file()
    assert any(line.startswith("== Validate") for line in lines)


def test_export_stops_on_errors(project):
    logic = project.root / "src" / "demo_app" / "logic" / "main.py"
    logic.write_text(logic.read_text() + "\nimport surely_not_installed_pkg\n")
    project.project.export["windows"].icon = "assets/app.png"
    result = export_project(project, builtin_registry(), ExportOptions(target="windows", kit=True), lambda _l: None)
    assert not result.ok
    codes = {p.code for p in result.problems}
    assert "unresolved-import" in codes and "export-icon" in codes
    assert not (project.root / "dist" / "windows-buildkit").exists()


def test_export_cancel(project):
    cancel = Cancel()
    cancel.set()
    result = export_project(
        project, builtin_registry(), ExportOptions(target="linux", kit=True), lambda _l: None, cancel
    )
    assert not result.ok and result.problems[-1].code == "export-cancelled"


def test_cli_export_kit(project, capsys):
    other = "linux" if host_target() == "windows" else "windows"
    assert main(["export", str(project.root), "--target", other]) == 0
    out = capsys.readouterr().out
    assert "export ok" in out and f"{other}-buildkit" in out


# --------------------------------------------------------------------- venv helpers


def test_run_logged(tmp_path):
    lines: list[str] = []
    code = run_logged([sys.executable, "-c", "print('a'); import sys; print('b', file=sys.stderr)"], lines.append)
    assert code == 0 and "a" in lines and "b" in lines and lines[0].startswith("$ ")
    with pytest.raises(CommandError) as err:
        run_logged([sys.executable, "-c", "raise SystemExit(3)"], lines.append)
    assert err.value.code == 3
    assert run_logged([sys.executable, "-c", "raise SystemExit(3)"], lines.append, check=False) == 3
    with pytest.raises(CommandError, match="did not finish"):
        run_logged([sys.executable, "-c", "import time; time.sleep(30)"], lines.append, timeout=0.5)
    with pytest.raises(CommandError, match="cannot start"):
        run_logged([str(tmp_path / "nope")], lines.append)
    cancel = Cancel()
    cancel.set()
    with pytest.raises(Cancelled):
        run_logged([sys.executable, "-c", "import time; time.sleep(30)"], lines.append, cancel=cancel)


# --------------------------------------------------------------------- real build (slow)


@pytest.mark.skipif(not os.environ.get("TKSTUDIO_EXPORT_TEST"), reason="set TKSTUDIO_EXPORT_TEST=1 for a real build")
@pytest.mark.parametrize("mode", ["onefile", "onedir"])
def test_real_export_passes_smoke_test(project, mode):
    result = export_project(project, builtin_registry(), ExportOptions(target=host_target(), mode=mode), print)
    assert result.ok, result.problems
    assert result.smoke is True
    assert isinstance(result.output, Path) and result.output.is_file()


# --------------------------------------------------------------------- CLI: imports and venv


def test_cli_imports(project, capsys):
    from tkstudio.cli import RESULT_MARK
    from tkstudio.imports import TrackResult

    assert main(["imports", str(project.root)]) == 0
    out = capsys.readouterr().out
    assert "tkinter.ttk" in out and "module(s)" in out
    assert main(["imports", str(project.root), "--json"]) == 0
    data = __import__("json").loads(capsys.readouterr().out)
    assert any(m["name"] == "tkinter" for m in data["modules"])
    assert main(["imports", str(project.root), "--emit-result"]) == 0
    last = capsys.readouterr().out.strip().splitlines()[-1]
    assert last.startswith(RESULT_MARK)
    result = TrackResult.from_dict(__import__("json").loads(last[len(RESULT_MARK) :]))
    assert result.lock.entry("tkinter") is not None
    assert result.to_dict()["lock"] == result.lock.to_dict()


def test_cli_venv_creates_the_dev_venv(project, capsys):
    """Creates a real venv (offline: no packages to install) and makes dev runs use it."""
    from tkstudio.export.venv import DEV_VENV, venv_python
    from tkstudio.runner import dev_python

    assert main(["venv", str(project.root)]) == 0
    python = venv_python(project.root / DEV_VENV)
    assert python.is_file()
    assert dev_python(project.root) == python
    assert "dev venv ready" in capsys.readouterr().out
    # Run again: reused, still fine.
    assert main(["venv", str(project.root)]) == 0
