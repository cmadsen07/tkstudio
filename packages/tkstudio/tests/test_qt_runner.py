"""Designer side of M3: live preview, run with traceback capture, auto-restart.

These start real ``tkstudio_runtime`` processes, so they need Tk and a display.
"""

from __future__ import annotations

import subprocess
import sys
import time

import pytest

pytest.importorskip("PySide6.QtWidgets")
pytest.importorskip("pygments")

from tkstudio.codegen.naming import logic_path
from tkstudio.design import ops
from tkstudio.design.layout import DropTarget
from tkstudio.model.commands import SetEventHandler, SetProperty


def _tk_ok() -> bool:
    code = "import tkinter; tkinter.Tk().destroy()"
    try:
        return subprocess.run([sys.executable, "-c", code], capture_output=True, timeout=30).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


pytestmark = pytest.mark.skipif(not _tk_ok(), reason="Tk cannot open a window here")


def wait_for(qapp, cond, timeout=20.0) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        qapp.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    return False


def add(window, type_id, row, col=0):
    fs = window.current
    return ops.drop_new(fs.stack, fs.form, fs.registry, type_id, fs.form.root.uid, DropTarget("cell", row, col))


@pytest.fixture
def messages(window):
    got: list[dict] = []
    window.preview_runner.message.connect(got.append)
    window.app_runner.message.connect(got.append)
    yield got
    window.stop_runners(wait=True)


def geometries(messages):
    return [m for m in messages if m["type"] == "geometry"]


def test_preview_opens_and_refreshes_while_editing(window, qapp, messages):
    btn = add(window, "ttk.Button", 0)
    window.a_preview.setChecked(True)  # F7, before the project was ever saved
    assert wait_for(qapp, lambda: geometries(messages))
    assert btn.uid in geometries(messages)[-1]["widgets"]
    assert window.preview_form == "main"

    # An unsaved edit refreshes the preview after the debounce.
    messages.clear()
    label = add(window, "ttk.Label", 1)
    assert wait_for(qapp, lambda: any(label.uid in g["widgets"] for g in geometries(messages)))

    # With auto-refresh off only a save refreshes it.
    window.a_auto_refresh.setChecked(False)
    messages.clear()
    fs = window.current
    fs.push(SetProperty(fs.form, label.uid, "text", "Saved"))
    assert not wait_for(qapp, lambda: geometries(messages), timeout=1.2)
    assert window.save()
    assert wait_for(qapp, lambda: geometries(messages))

    # Closing the preview unchecks F7.
    window.a_preview.setChecked(False)
    assert wait_for(qapp, lambda: not window.preview_runner.is_active)
    assert not window.a_preview.isChecked()


def test_run_shows_tracebacks_as_clickable_problems(window, qapp, messages):
    fs = window.current
    fs.push(SetEventHandler(fs.form, fs.form.root.uid, "opened", "on_opened"))
    assert window.save()
    folder = window.project.folder
    logic = folder.root / logic_path(folder.project.package, "main")
    text = logic.read_text(encoding="utf-8").replace(
        '"""Handle the form\'s opened event."""', "raise ValueError('boom')"
    )
    assert "raise ValueError('boom')" in text
    logic.write_text(text, encoding="utf-8")
    line = text.splitlines().index("        raise ValueError('boom')") + 1

    assert window.run_app()  # F5
    assert wait_for(qapp, lambda: window.runtime_problems)
    problem = window.runtime_problems[0]
    assert (problem.message, problem.file, problem.line) == ("ValueError: boom", logic_path("demo", "main"), line)
    assert problem in window.problems.problems
    assert wait_for(qapp, lambda: "ValueError: boom" in window.output.toPlainText())

    # The traceback line in Output is a link to the logic file.
    doc = window.output.document()
    block = next(
        doc.findBlockByNumber(i) for i in range(doc.blockCount()) if 'main.py", line' in doc.findBlockByNumber(i).text()
    )
    from tkstudio.runner import find_location

    assert find_location(block.text(), folder.root) == (logic, line)

    # Saving the fix from outside the designer restarts the app with the problem cleared.
    time.sleep(1.6)  # past the grace period for the designer's own writes
    logic.write_text(text.replace("raise ValueError('boom')", "print('fixed run')"), encoding="utf-8")
    assert wait_for(qapp, lambda: "fixed run" in window.output.toPlainText())
    assert window.runtime_problems == []
    assert window.a_stop.isEnabled()

    window.stop_app()  # Shift+F5
    assert wait_for(qapp, lambda: not window.app_runner.is_active)
    assert not window.a_stop.isEnabled()


def test_save_restarts_a_running_app(window, qapp, messages):
    starts: list[bool] = []
    window.app_runner.connected.connect(lambda: starts.append(True))
    assert window.run_app()  # a fresh project: F5 writes app.py and __main__.py first
    assert wait_for(qapp, lambda: len(starts) == 1)
    assert window.a_run.text() == "&Restart"
    add(window, "ttk.Button", 0)
    assert window.save()
    assert wait_for(qapp, lambda: len(starts) == 2)
    assert "restarting" in window.output.toPlainText()
    assert window.runtime_problems == []


def test_preview_errors_go_to_problems_until_the_next_build(window, qapp, messages):
    add(window, "ttk.Button", 0)
    window.a_preview.setChecked(True)
    assert wait_for(qapp, lambda: geometries(messages))
    window.preview_source = lambda fid: "raise RuntimeError('bad ui')\n"  # type: ignore[method-assign]
    assert window.reload_preview()
    assert wait_for(qapp, lambda: window.preview_problems)
    assert window.preview_problems[0].code == "preview-error"
    assert "bad ui" in window.preview_problems[0].message
    del window.preview_source
    messages.clear()
    assert window.reload_preview()
    assert window.preview_problems == []
    assert wait_for(qapp, lambda: geometries(messages))
