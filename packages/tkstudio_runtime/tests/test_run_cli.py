import json

import pytest

from tkstudio_runtime.run import main


def test_requires_arguments():
    with pytest.raises(SystemExit):
        main([])


def test_missing_project(tmp_path):
    assert main(["--project", str(tmp_path / "nope"), "--form", "main", "--mode", "run"]) == 2


def test_wire_mode_checks_its_modifier(tmp_path):
    with pytest.raises(SystemExit):
        main(["--project", str(tmp_path), "--form", "main", "--mode", "wire", "--wire-modifier", "Hyper"])
    assert main(["--project", str(tmp_path / "nope"), "--form", "main", "--mode", "wire"]) == 2


def test_folder_without_project(tmp_path, capsys):
    assert main(["--project", str(tmp_path), "--form", "main", "--mode", "preview"]) == 2
    assert ".tkproj" in capsys.readouterr().err


def test_unknown_form(project, capsys):
    assert main(["--project", str(project), "--form", "other", "--mode", "run"]) == 2
    assert "no form 'other'" in capsys.readouterr().err


def test_bad_package(tmp_path):
    (tmp_path / "x.tkproj").write_text(json.dumps({"package": "1bad"}), encoding="utf-8")
    assert main(["--project", str(tmp_path), "--form", "main", "--mode", "run"]) == 2
