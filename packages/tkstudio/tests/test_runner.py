"""Launch helpers for dev runs (Qt-free)."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from tkstudio.codegen import ensure_support
from tkstudio.codegen.naming import support_path
from tkstudio.model import ProjectFolder
from tkstudio.runner import RunConfig, build_command, build_env, dev_python, find_location, runtime_problem
from tkstudio.runner.launch import DEV_VENV, runtime_src_dir


def test_dev_python_prefers_the_project_venv(tmp_path):
    assert dev_python(tmp_path) == Path(sys.executable)
    exe = tmp_path / DEV_VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    exe.parent.mkdir(parents=True)
    exe.write_text("", encoding="utf-8")
    assert dev_python(tmp_path) == exe


def test_command_and_env(tmp_path):
    config = RunConfig(tmp_path, "main", "preview", python=Path("py"), position=(10, -5))
    assert build_command(config) == [
        "py",
        "-m",
        "tkstudio_runtime.run",
        "--project",
        str(tmp_path),
        "--form",
        "main",
        "--mode",
        "preview",
        "--position",
        "10,-5",
    ]
    env = build_env({"PYTHONPATH": "extra", "PYTHONHOME": "x", "KEEP": "1"}, config, 4242, "tok")
    assert env["TKSTUDIO_PORT"] == "4242" and env["TKSTUDIO_TOKEN"] == "tok"
    assert env["PYTHONUNBUFFERED"] == "1" and env["PYTHONIOENCODING"] == "utf-8"
    assert env["PYTHONPATH"].split(os.pathsep) == [str(runtime_src_dir()), str(tmp_path / "src"), "extra"]
    assert "PYTHONHOME" not in env and env["KEEP"] == "1"
    assert (runtime_src_dir() / "tkstudio_runtime" / "run.py").is_file()


def test_find_location(tmp_path):
    f = tmp_path / "src" / "app" / "logic" / "main.py"
    f.parent.mkdir(parents=True)
    f.write_text("x\n", encoding="utf-8")
    assert find_location(f'  File "{f}", line 12, in on_go') == (f, 12)
    assert find_location(f"{f}:7: DeprecationWarning: old") == (f, 7)
    assert find_location("src/app/logic/main.py:3: warn", tmp_path) == (f, 3)
    assert find_location("src/app/logic/main.py:3: warn") is None  # relative without a root
    assert find_location('  File "/no/such/file.py", line 1') is None
    assert find_location('  File "<string>", line 1') is None
    assert find_location("ValueError: boom") is None


def test_runtime_problem():
    pr = runtime_problem({"message": "ValueError: boom", "file": "src/a.py", "line": 4, "traceback": "..."})
    assert (pr.severity, pr.code, pr.message, pr.file, pr.line) == (
        "error",
        "runtime-error",
        "ValueError: boom",
        "src/a.py",
        4,
    )
    pr = runtime_problem({"traceback": "Traceback\nKeyError: 'x'\n", "file": None, "line": None})
    assert pr.message == "KeyError: 'x'" and pr.file is None and pr.line is None


def test_ensure_support_writes_missing_files_only(tmp_path):
    folder = ProjectFolder.create(tmp_path / "p", "Demo")
    written = ensure_support(folder)
    assert support_path("demo") in written
    support = folder.root / support_path("demo")
    assert "class FormBase" in support.read_text(encoding="utf-8")
    support.write_text("# mine\n", encoding="utf-8")
    assert ensure_support(folder) == []
    assert support.read_text(encoding="utf-8") == "# mine\n"
