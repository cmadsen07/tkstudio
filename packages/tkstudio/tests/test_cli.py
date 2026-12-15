import json

import pytest

from tkstudio.cli import main


def test_new_validate_info(tmp_path, capsys):
    proj = tmp_path / "app"
    assert main(["new", str(proj), "--name", "RF Tool"]) == 0
    assert main(["validate", str(proj)]) == 0
    assert "0 error(s)" in capsys.readouterr().out
    assert main(["info", str(proj)]) == 0
    out = capsys.readouterr().out
    assert "main: MainForm, root, 1 widget(s) [entry]" in out
    assert "export windows: onefile" in out


def test_validate_reports_errors(tmp_path, capsys):
    proj = tmp_path / "app"
    main(["new", str(proj), "--name", "X", "--package", "x"])
    form_file = proj / "forms" / "main.form.json"
    data = json.loads(form_file.read_text())
    data["root"]["name"] = "not valid"
    form_file.write_text(json.dumps(data))
    capsys.readouterr()
    assert main(["validate", str(proj), "--json"]) == 1
    problems = json.loads(capsys.readouterr().out)
    assert problems[0]["code"] == "name-invalid"


def test_load_error_exit_code(tmp_path, capsys):
    assert main(["validate", str(tmp_path)]) == 2
    assert "error:" in capsys.readouterr().err


def test_no_command_starts_designer(monkeypatch, tmp_path):
    pytest.importorskip("PySide6")
    import tkstudio.qt.app as app

    calls = []
    monkeypatch.setattr(app, "run", lambda project=None: calls.append(project) or 0)
    assert main([]) == 0
    assert main(["design", str(tmp_path)]) == 0
    assert calls == [None, tmp_path]


def test_generate(tmp_path, capsys):
    proj = tmp_path / "app"
    main(["new", str(proj), "--name", "Gen App", "--package", "genapp"])
    capsys.readouterr()
    assert main(["generate", str(proj)]) == 0
    out = capsys.readouterr().out
    assert "wrote src/genapp/ui/ui_main.py" in out
    assert "wrote src/genapp/logic/main.py" in out
    assert (proj / "src" / "genapp" / "__main__.py").is_file()
    assert main(["generate", str(proj)]) == 0
    assert "code is up to date" in capsys.readouterr().out
