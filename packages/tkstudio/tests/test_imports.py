"""Import tracking: static scan, lock file, merging the sources."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from tkstudio.export.venv import probe
from tkstudio.imports import (
    ImportsLock,
    ModuleEntry,
    load_lock,
    load_trace,
    record_trace,
    save_lock,
    scan_source,
    track,
)
from tkstudio.imports.lock import DEFAULT_EXCLUDES, LOCK_FILE
from tkstudio.imports.scan import scan_tree
from tkstudio.imports.tracker import candidate_modules, design_requires, summary
from tkstudio.model import WidgetNode
from tkstudio.model.errors import SchemaError
from tkstudio.model.io import ProjectFolder
from tkstudio.widgets.builtin import builtin_registry
from tkstudio.widgets.descriptor import WidgetDescriptor, WidgetRegistry

# --------------------------------------------------------------------- scan


def test_scan_finds_imports_at_any_depth():
    src = (
        "import os, json as j\n"
        "from collections import abc\n"
        "def f():\n"
        "    import csv\n"
        "    class C:\n"
        "        from xml.dom import minidom\n"
        "if True:\n"
        "    import numpy.linalg\n"
    )
    refs = scan_source(src, "a.py")
    assert [(r.module, r.line) for r in refs] == [
        ("os", 1),
        ("json", 1),
        ("collections", 2),
        ("csv", 4),
        ("xml.dom", 6),
        ("numpy.linalg", 8),
    ]
    assert refs[2].names == ("abc",)
    assert not any(r.optional for r in refs)


def test_scan_resolves_relative_imports():
    refs = scan_source("from . import x\nfrom ..ui import ui_main\nfrom .helpers import h\n", "m.py", "app.logic.main")
    assert [r.module for r in refs] == ["app.logic", "app.ui", "app.logic.helpers"]
    pkg = scan_source("from . import x\nfrom .sub import y\n", "__init__.py", "app.logic", is_pkg=True)
    assert [r.module for r in pkg] == ["app.logic", "app.logic.sub"]
    # Too many dots: dropped rather than guessed.
    assert scan_source("from .... import x\n", "m.py", "a.b") == []


def test_scan_marks_optional_and_skips_type_checking():
    src = (
        "from __future__ import annotations\n"
        "from typing import TYPE_CHECKING\n"
        "if TYPE_CHECKING:\n"
        "    import pandas\n"
        "else:\n"
        "    import csv\n"
        "try:\n"
        "    import yaml\n"
        "except ImportError:\n"
        "    yaml = None\n"
        "try:\n"
        "    import requests\n"
        "except KeyError:\n"
        "    pass\n"
        "try:\n"
        "    import lxml\n"
        "except (ValueError, ModuleNotFoundError):\n"
        "    import xml as lxml\n"
    )
    refs = {r.module: r for r in scan_source(src)}
    assert "pandas" not in refs and "__future__" not in refs
    assert not refs["csv"].optional
    assert refs["yaml"].optional
    assert not refs["requests"].optional
    assert refs["lxml"].optional
    assert not refs["xml"].optional  # the except body is not guarded


def test_scan_tree_reports_unparsable_files(tmp_path):
    src = tmp_path / "src"
    (src / "pkg").mkdir(parents=True)
    (src / "pkg" / "__init__.py").write_text("import json\n")
    (src / "pkg" / "bad.py").write_text("def (:\n")
    (src / "pkg" / "__pycache__").mkdir()
    (src / "pkg" / "__pycache__" / "x.py").write_text("import nope\n")
    refs, local, errors = scan_tree([src], tmp_path)
    assert [r.module for r in refs] == ["json"]
    assert refs[0].file == "src/pkg/__init__.py"
    assert {"pkg", "pkg.bad"} <= local
    assert errors and errors[0][0] == "src/pkg/bad.py"


# --------------------------------------------------------------------- lock


def test_lock_round_trip_and_build_lists(tmp_path):
    lock = ImportsLock(
        python="3.12",
        distributions={"numpy": "2.1.3", "requests": "2.32.0"},
        modules=[
            ModuleEntry("numpy", "third-party", ["static"], "auto", "numpy"),
            ModuleEntry("requests", "third-party", ["static"], "excluded", "requests"),
            ModuleEntry("scipy.special._cdflib", "third-party", ["runtime"], "hidden", "scipy"),
            ModuleEntry("json", "stdlib", ["static"]),
        ],
        manual_include=["extra_mod"],
        manual_exclude=["unittest"],
    )
    assert lock.hiddenimports() == ["extra_mod", "scipy.special._cdflib"]
    assert "requests" in lock.all_excludes() and "unittest" in lock.all_excludes() and "PySide6" in lock.all_excludes()
    assert lock.build_distributions() == {"numpy": "2.1.3"}
    assert lock.requirements() == ["numpy==2.1.3"]

    assert save_lock(tmp_path, lock) is True
    assert save_lock(tmp_path, lock) is False  # unchanged content is not rewritten
    again = load_lock(tmp_path)
    assert again is not None
    assert again.to_dict() == lock.to_dict()
    assert again.env_hash("x") == lock.env_hash("x") != lock.env_hash("y")
    data = json.loads((tmp_path / LOCK_FILE).read_text())
    assert data["schema"] == 1 and data["manual"] == {"include": ["extra_mod"], "exclude": ["unittest"]}
    assert [m["name"] for m in data["modules"]] == sorted(m["name"] for m in data["modules"])


def test_lock_defaults_and_errors(tmp_path):
    assert load_lock(tmp_path) is None
    assert ImportsLock().excludes == list(DEFAULT_EXCLUDES)
    assert ImportsLock.from_dict({"schema": 1}).excludes == list(DEFAULT_EXCLUDES)
    with pytest.raises(SchemaError):
        ImportsLock.from_dict({"schema": 2})
    with pytest.raises(SchemaError):
        ImportsLock.from_dict({"schema": 1, "modules": [{"name": "x", "kind": "weird"}]})
    with pytest.raises(SchemaError):
        ImportsLock.from_dict({"schema": 1, "modules": [{"name": "x", "kind": "stdlib", "status": "maybe"}]})
    (tmp_path / ".tkstudio").mkdir()
    (tmp_path / LOCK_FILE).write_text("{not json")
    with pytest.raises(SchemaError):
        load_lock(tmp_path)
    # Unknown keys survive a round trip.
    assert ImportsLock.from_dict({"schema": 1, "future": 1}).to_dict()["future"] == 1


# --------------------------------------------------------------------- tracker


@pytest.fixture
def project(tmp_path) -> ProjectFolder:
    folder = ProjectFolder.create(tmp_path / "proj", "Demo")
    folder.forms["main"].root.children.append(WidgetNode(type="ttk.Button", name="btn_go"))
    logic = folder.root / "src" / "demo" / "logic" / "main.py"
    logic.write_text(
        "import json\nimport requests\nimport numpy.linalg\nfrom demo.ui import ui_main\nfrom . import helpers\n"
        "try:\n    import yaml\nexcept ImportError:\n    yaml = None\n"
    )
    return folder


def _env(found: dict[str, list[str]], *, tkinter: bool = True) -> dict:
    return {
        "python": "3.12.1",
        "minor": "3.12",
        "tkinter": tkinter,
        "stdlib": sorted(sys.stdlib_module_names),
        "modules": {name: {"found": True, "dists": dists} for name, dists in found.items()},
        "dists": {d: {"version": "1.0", "size": 1000} for dists in found.values() for d in dists},
    }


def test_track_classifies_and_reports_unresolved(project):
    result = track(project, builtin_registry(), _env({"numpy": ["numpy"]}), trace=set())
    entries = {e.name: e for e in result.lock.modules}
    assert entries["json"].kind == "stdlib" and entries["json"].source == ["static"]
    assert entries["tkinter"].source == ["design"] or "design" in entries["tkinter"].source
    assert entries["tkinter.ttk"].source == ["design"]
    assert entries["numpy.linalg"].kind == "third-party" and entries["numpy.linalg"].dist == "numpy"
    assert entries["requests"].kind == "unresolved"
    assert not any(name.startswith("demo") for name in entries)  # local modules stay out of the lock
    assert result.lock.distributions == {"numpy": "1.0"}
    assert result.lock.python == "3.12"
    assert result.missing == ["requests", "yaml"]
    by_code = {(p.code, p.severity, p.message.split("'")[1]) for p in result.problems}
    assert ("unresolved-import", "error", "requests") in by_code
    assert ("unresolved-import", "warning", "yaml") in by_code  # optional import
    problem = next(p for p in result.problems if "requests" in p.message)
    assert problem.file == "src/demo/logic/main.py" and problem.line == 2
    rows = {r.entry.name: r for r in result.rows}
    assert rows["numpy.linalg"].version == "1.0" and rows["numpy.linalg"].size == 1000
    assert any("btn_go" in why for why in rows["tkinter.ttk"].why)
    assert "src/demo/logic/main.py:2" in rows["requests"].why
    assert "third-party" in summary(result)


def test_track_runtime_trace_and_user_statuses(project):
    previous = ImportsLock(
        modules=[
            ModuleEntry("numpy.linalg", "third-party", ["static"], "excluded", "numpy"),
            ModuleEntry("pinned_thing", "third-party", ["manual"], "pinned", "pinned-dist"),
            ModuleEntry("gone", "stdlib", ["static"], "auto"),
            ModuleEntry("plugin_old", "third-party", ["runtime"], "hidden", "po"),
        ],
        distributions={"pinned-dist": "0.5", "po": "1.0"},
        excludes=["only_this"],
    )
    trace = {"csv", "_csv", "numpy.core", "demo.logic.main", "tkstudio_runtime.dev", "plugin_pkg.sub", "plugin_pkg"}
    env = _env(
        {"numpy": ["numpy"], "plugin_pkg": ["plugin-pkg"], "pinned_thing": ["pinned-dist"], "plugin_old": ["po"]}
    )
    result = track(project, builtin_registry(), env, previous=previous, trace=trace)
    entries = {e.name: e for e in result.lock.modules}
    assert entries["numpy.linalg"].status == "excluded"  # the user's choice survives
    assert entries["pinned_thing"].status == "pinned" and entries["pinned_thing"].source == ["manual"]
    assert "gone" not in entries  # auto entries nothing uses are dropped
    assert entries["plugin_pkg"].status == "hidden" and entries["plugin_pkg"].source == ["runtime"]
    assert entries["csv"].status == "hidden" and entries["csv"].kind == "stdlib"
    assert "plugin_pkg.sub" not in entries and "_csv" not in entries and "numpy.core" not in entries
    assert entries["plugin_old"].source == ["runtime"]  # runtime entries are sticky
    assert result.lock.excludes == ["only_this"]
    assert "plugin_pkg" in result.lock.hiddenimports() and "numpy.linalg" in result.lock.all_excludes()
    assert "numpy" not in result.lock.build_distributions()  # its only module is excluded
    assert result.lock.build_distributions()["pinned-dist"] == "1.0"


def test_track_without_env_keeps_previous_pins(project):
    previous = ImportsLock(
        python="3.11",
        distributions={"requests": "2.0"},
        modules=[ModuleEntry("requests", "third-party", ["static"], "auto", "requests")],
    )
    result = track(project, builtin_registry(), None, previous=previous, trace=set())
    entries = {e.name: e for e in result.lock.modules}
    assert entries["requests"].kind == "third-party" and entries["requests"].dist == "requests"
    assert result.lock.distributions == {"requests": "2.0"}
    assert result.lock.python == "3.11"
    assert not [p for p in result.problems if p.code == "unresolved-import"]


def test_track_reports_missing_tkinter(project):
    result = track(project, builtin_registry(), _env({}, tkinter=False), trace=set())
    assert any(p.code == "tk-missing" for p in result.problems)


def test_design_requires_uses_descriptor_hints(project):
    registry = WidgetRegistry(builtin_registry())
    registry.register(
        WidgetDescriptor(
            type_id="x.Plot",
            display="Plot",
            category="x",
            cls="mywidgets.plot:Plot",
            name_prefix="plt",
            requires=("tkinter", "matplotlib"),
            pyi_hints={"hiddenimports": ("matplotlib.backends.backend_tkagg",)},
        )
    )
    project.forms["main"].root.children.append(WidgetNode(type="x.Plot", name="plt_1"))
    design = design_requires(project, registry)
    assert "mywidgets.plot" in design and "matplotlib" in design
    assert design["matplotlib.backends.backend_tkagg"][1] is True
    result = track(project, registry, _env({"matplotlib": ["matplotlib"], "mywidgets": ["mw"]}), trace=set())
    entries = {e.name: e for e in result.lock.modules}
    assert entries["matplotlib.backends.backend_tkagg"].status == "hidden"
    assert entries["matplotlib"].status == "auto"


def test_record_trace_accumulates(tmp_path):
    assert load_trace(tmp_path) == set()
    assert record_trace(tmp_path, ["a", "b"]) is True
    assert record_trace(tmp_path, ["b"]) is False
    assert record_trace(tmp_path, ["c"]) is True
    assert load_trace(tmp_path) == {"a", "b", "c"}


def test_candidate_modules(project):
    names = candidate_modules(project, builtin_registry())
    assert {"json", "requests", "numpy", "yaml", "tkinter"} <= names
    assert "demo" not in names


# --------------------------------------------------------------------- probe


def test_probe_runs_in_a_python(tmp_path):
    answer = probe(Path(sys.executable), ["json", "pytest", "surely_not_a_module_xyz"])
    assert answer["minor"] == "{}.{}".format(*sys.version_info[:2])
    assert "json" in answer["stdlib"]
    mods = answer["modules"]
    assert mods["json"]["found"] and mods["pytest"]["found"]
    assert not mods["surely_not_a_module_xyz"]["found"]
    assert "pytest" in mods["pytest"]["dists"]
    assert answer["dists"]["pytest"]["size"] > 0


def test_manual_includes_show_as_hidden_rows(project):
    previous = ImportsLock(manual_include=["xml.dom.minidom"])
    result = track(project, builtin_registry(), _env({}), previous=previous, trace=set())
    entry = result.lock.entry("xml.dom.minidom")
    assert entry is not None and entry.status == "hidden" and entry.source == ["manual"]
    assert "xml.dom.minidom" in result.lock.hiddenimports()
