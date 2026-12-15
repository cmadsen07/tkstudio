"""Preview and run modes, in process and as the designer launches them."""

from __future__ import annotations

import gc
import os
import subprocess
import sys
import types

import pytest

pytest.importorskip("tkinter")

from tkstudio_runtime.dev import DevRun, find_form_class, parse_position, window_position
from tkstudio_runtime.project import load_project
from tkstudio_runtime.protocol import ENV_PORT, ENV_TOKEN, encode
from tkstudio_runtime.support.forms import FormBase


@pytest.fixture(autouse=True)
def _reset_hook():
    yield
    FormBase._tks_dispatch_hook = None
    FormBase._tks_build_hook = None
    # Collect Tk objects here, in the main thread: a collection in another thread
    # (an IPC reader) that frees a Tk interpreter aborts the process.
    gc.collect()


def test_position_helpers():
    assert parse_position("10,-20") == (10, -20)
    assert parse_position("x") is None
    assert parse_position(None) is None
    assert window_position("480x320+100+-20") == (100, -20)
    assert window_position("480x320-10+5") is None
    assert window_position("junk") is None


def test_find_form_class():
    mod = types.ModuleType("m")
    exec("class Base:\n    def _build_ui(self, master): pass\nclass Sub(Base): pass\n", mod.__dict__)
    assert find_form_class(mod).__name__ == "Base"
    assert find_form_class(mod, mod.Base) is mod.Sub
    with pytest.raises(LookupError):
        find_form_class(types.ModuleType("empty"))


class Recorder:
    def __init__(self):
        self.sent = []

    def send(self, kind, **fields):
        self.sent.append((kind, fields))
        return True

    def of(self, kind):
        return [f for k, f in self.sent if k == kind]


@pytest.fixture
def preview(project, monkeypatch, needs_tk):
    import tkinter as tk

    monkeypatch.syspath_prepend(str(project / "src"))
    dev = DevRun(load_project(project), "preview", "main")
    rec = Recorder()
    dev.client = None
    dev.send = rec.send
    dev.reporter.send = rec.send
    root = tk.Tk()
    dev.attach(root)
    yield dev, rec
    if dev.root is not None:
        dev.quit()
    for name in [n for n in sys.modules if n.startswith("minidemo")]:
        del sys.modules[name]


def test_preview_builds_from_disk_without_logic(preview):
    dev, rec = preview
    assert dev.build_preview("main")
    assert dev.root.title() == "[Preview] Demo"
    geometry = rec.of("geometry")[0]
    assert set(geometry["widgets"]) == {"UID_ROOT", "UID_GO"}
    _x, _y, w, h = geometry["widgets"]["UID_GO"]
    assert w > 0 and h > 0
    # The opened handler (which would close the window) must not run.
    dev.root.update()
    assert dev.root.winfo_exists()
    dev.form_obj.btn_go.invoke()  # command routed to the no-op hook


def test_preview_rebuilds_from_source(preview, ui_text):
    dev, _rec = preview
    assert dev.build_preview("main")
    changed = ui_text.replace('text="Go"', 'text="Changed"')
    assert dev.build_preview("main", changed)
    assert dev.form_obj.btn_go.cget("text") == "Changed"
    assert len(dev.root.winfo_children()) == 1  # the old widgets are gone
    assert dev.builds == 2


def test_preview_reports_errors_and_shows_them(preview, ui_text):
    dev, rec = preview
    broken = ui_text.replace('text="Go"', 'text="Go", nosuchoption=1')
    assert not dev.build_preview("main", broken)
    error = rec.of("error")[0]
    assert "nosuchoption" in error["message"]
    assert "error" in dev.root.title()
    # A good build afterwards replaces the error message.
    assert dev.build_preview("main", ui_text)


def test_preview_handles_messages(preview, ui_text):
    dev, _rec = preview
    dev.handle({"type": "preview.reload", "form": "main", "source": ui_text})
    assert dev.builds == 1
    dev.handle({"type": "shutdown"})
    assert dev.root is None


# ------------------------------------------------------------------ subprocesses


def _run(project, mode, env=None, timeout=30):
    full = dict(os.environ)
    full.update(env or {})
    return subprocess.Popen(
        [sys.executable, "-m", "tkstudio_runtime.run", "--project", str(project), "--form", "main", "--mode", mode],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=full,
        cwd=str(project),
    )


def test_run_mode_runs_the_app(project, needs_tk):
    proc = _run(project, "run")
    _out, err = proc.communicate(timeout=30)
    assert proc.returncode == 0, err.decode()


def test_run_mode_reports_callback_errors(project_factory, tmp_path, needs_tk, fake_designer):
    project = project_factory(tmp_path / "p", opened="raise ValueError('boom')")
    designer = fake_designer()
    proc = _run(project, "run", {ENV_PORT: str(designer.port), ENV_TOKEN: "tok"})
    try:
        msgs = designer.read(1)
        assert msgs[0]["type"] == "hello" and msgs[0]["mode"] == "run"
        while not any(m["type"] == "error" for m in msgs):
            msgs = designer.read(len(msgs) + 1)
        error = next(m for m in msgs if m["type"] == "error")
        assert error["file"] == "src/minidemo/logic/main.py"
        assert error["line"] == 9
        assert error["message"] == "ValueError: boom"
        designer.conn.sendall(encode("shutdown", 1))
        proc.wait(timeout=30)
        assert proc.returncode == 0
        assert b"ValueError: boom" in proc.stderr.read()
    finally:
        if proc.poll() is None:
            proc.kill()
        designer.close()


def test_run_mode_reports_startup_errors(project_factory, tmp_path, needs_tk, fake_designer):
    project = project_factory(tmp_path / "p")
    logic = project / "src" / "minidemo" / "logic" / "main.py"
    logic.write_text(logic.read_text(encoding="utf-8") + "\ndef broken(:\n", encoding="utf-8")
    designer = fake_designer()
    proc = _run(project, "run", {ENV_PORT: str(designer.port), ENV_TOKEN: "tok"})
    try:
        msgs = designer.read(2)
        assert msgs[1]["type"] == "error"
        assert msgs[1]["file"] == "src/minidemo/logic/main.py"
        assert msgs[1]["line"] == 11
        proc.wait(timeout=30)
        assert proc.returncode == 1
    finally:
        if proc.poll() is None:
            proc.kill()
        designer.close()


def test_preview_process_round_trip(project, ui_text, needs_tk, fake_designer):
    designer = fake_designer()
    proc = _run(project, "preview", {ENV_PORT: str(designer.port), ENV_TOKEN: "tok"})
    try:
        assert designer.read(1)[0]["type"] == "hello"
        designer.conn.sendall(encode("hello.ack", 1, protocol=1))
        designer.conn.sendall(encode("preview.reload", 2, form="main", source=ui_text))
        msgs = designer.read(2)
        while not any(m["type"] == "geometry" for m in msgs):
            msgs = designer.read(len(msgs) + 1)
        geometry = next(m for m in msgs if m["type"] == "geometry")
        assert "UID_GO" in geometry["widgets"]
        designer.conn.sendall(encode("shutdown", 3))
        proc.wait(timeout=30)
        assert proc.returncode == 0
    finally:
        if proc.poll() is None:
            proc.kill()
        designer.close()


def test_designer_going_away_closes_the_app(project, needs_tk, fake_designer):
    designer = fake_designer()
    proc = _run(project, "preview", {ENV_PORT: str(designer.port), ENV_TOKEN: "tok"})
    try:
        designer.read(1)
        designer.conn.close()
        proc.wait(timeout=30)
        assert proc.returncode == 0
    finally:
        if proc.poll() is None:
            proc.kill()
        designer.close()
