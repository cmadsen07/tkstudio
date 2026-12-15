import pytest

from tkstudio_runtime.run import main


def test_requires_arguments():
    with pytest.raises(SystemExit):
        main([])


def test_missing_project(tmp_path):
    assert main(["--project", str(tmp_path / "nope"), "--form", "main", "--mode", "run"]) == 2


def test_not_implemented_yet(tmp_path):
    assert main(["--project", str(tmp_path), "--form", "main", "--mode", "preview"]) == 3
