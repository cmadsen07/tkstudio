import sys

import pytest

from tkstudio_runtime.errors import ErrorReporter, error_fields, project_location


def _raise_from(path, root):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("def boom():\n    x = 1\n    raise ValueError('bad value')\n", encoding="utf-8")
    namespace = {}
    exec(compile(path.read_text(encoding="utf-8"), str(path), "exec"), namespace)
    try:
        namespace["boom"]()
    except ValueError:
        return sys.exc_info()
    raise AssertionError("no exception")


def test_innermost_project_frame(tmp_path):
    exc_type, exc, tb = _raise_from(tmp_path / "src" / "app" / "logic" / "main.py", tmp_path)
    assert project_location(exc, tb, tmp_path) == ("src/app/logic/main.py", 3)
    fields = error_fields(exc_type, exc, tb, tmp_path)
    assert fields["file"] == "src/app/logic/main.py"
    assert fields["line"] == 3
    assert fields["message"] == "ValueError: bad value"
    assert "Traceback" in fields["traceback"]


def test_frames_outside_the_project_are_skipped(tmp_path):
    _t, exc, tb = _raise_from(tmp_path / "elsewhere" / "lib.py", tmp_path)
    assert project_location(exc, tb, tmp_path / "project") == (None, None)
    _t, exc, tb = _raise_from(tmp_path / ".tkstudio" / "venv" / "lib.py", tmp_path)
    assert project_location(exc, tb, tmp_path) == (None, None)


def test_syntax_error_points_at_the_bad_line(tmp_path):
    bad = tmp_path / "src" / "logic.py"
    bad.parent.mkdir(parents=True)
    bad.write_text("x = 1\ndef f(:\n", encoding="utf-8")
    try:
        compile(bad.read_text(encoding="utf-8"), str(bad), "exec")
    except SyntaxError as exc:
        assert project_location(exc, exc.__traceback__, tmp_path) == ("src/logic.py", 2)
    else:
        pytest.fail("no SyntaxError")


def test_reporter_prints_and_sends(tmp_path, capsys):
    sent = []
    reporter = ErrorReporter(tmp_path, lambda kind, **fields: sent.append((kind, fields)))
    exc_type, exc, tb = _raise_from(tmp_path / "m.py", tmp_path)
    reporter.report(exc_type, exc, tb)
    assert "ValueError: bad value" in capsys.readouterr().err
    assert sent[0][0] == "error"
    assert sent[0][1]["file"] == "m.py"
    assert reporter.count == 1


def test_install_and_uninstall_restore_hooks(tmp_path):
    import threading

    tkinter = pytest.importorskip("tkinter")

    before = (sys.excepthook, threading.excepthook, tkinter.Tk.report_callback_exception)
    reporter = ErrorReporter(tmp_path, None)
    reporter.install()
    assert sys.excepthook is not before[0]
    assert tkinter.Tk.report_callback_exception is not before[2]
    reporter.uninstall()
    assert (sys.excepthook, threading.excepthook, tkinter.Tk.report_callback_exception) == before
