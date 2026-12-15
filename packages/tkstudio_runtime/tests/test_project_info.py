import json

import pytest

from tkstudio_runtime.project import ProjectLoadError, load_project


def test_load_folder_and_file(project):
    info = load_project(project)
    assert info.package == "minidemo"
    assert info.entry_form == "main"
    assert info.ttk_theme == "clam"
    assert info.forms == {"main": "MainForm"}
    assert info.ui_module("main") == "minidemo.ui.ui_main"
    assert info.logic_module("main") == "minidemo.logic.main"
    assert load_project(project / "demo.tkproj").root == info.root


def test_load_errors(tmp_path):
    with pytest.raises(ProjectLoadError, match="does not exist"):
        load_project(tmp_path / "nope")
    with pytest.raises(ProjectLoadError, match="exactly one"):
        load_project(tmp_path)
    (tmp_path / "a.tkproj").write_text("{not json", encoding="utf-8")
    with pytest.raises(ProjectLoadError, match="cannot read"):
        load_project(tmp_path)
    (tmp_path / "a.tkproj").write_text(json.dumps({"package": "not valid"}), encoding="utf-8")
    with pytest.raises(ProjectLoadError, match="package"):
        load_project(tmp_path)
