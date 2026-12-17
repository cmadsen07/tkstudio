"""Import tracer: modules a dev run loads beyond the baseline."""

from __future__ import annotations

import sys
import types

from test_dev import _run

from tkstudio_runtime.protocol import ENV_PORT, ENV_TOKEN, encode
from tkstudio_runtime.trace import ImportTracer


def test_tracer_reports_new_modules_once(monkeypatch):
    tracer = ImportTracer(ignore=("myapp",))
    assert tracer.new() == []
    monkeypatch.setitem(sys.modules, "zz_fake_dynamic", types.ModuleType("zz_fake_dynamic"))
    monkeypatch.setitem(sys.modules, "myapp.logic", types.ModuleType("myapp.logic"))
    assert tracer.new() == ["zz_fake_dynamic"]
    assert tracer.new() == []


def test_run_mode_sends_imports_trace(project_factory, tmp_path, needs_tk, fake_designer):
    project = project_factory(
        tmp_path / "p",
        opened="import importlib; importlib.import_module('csv'); self.master.after(600, self.master.destroy)",
    )
    designer = fake_designer()
    proc = _run(project, "run", {ENV_PORT: str(designer.port), ENV_TOKEN: "tok"})
    try:
        msgs = designer.read(1, timeout=10)
        while not any(m["type"] == "imports.trace" and "csv" in m["modules"] for m in msgs):
            msgs = designer.read(len(msgs) + 1, timeout=10)
        modules = {m for msg in msgs if msg["type"] == "imports.trace" for m in msg["modules"]}
        assert "csv" in modules
        assert not any(m == "minidemo" or m.startswith("minidemo.") for m in modules)
        assert not any(m.startswith("tkstudio_runtime") for m in modules)
        designer.conn.sendall(encode("shutdown", 1))
        proc.wait(timeout=30)
    finally:
        if proc.poll() is None:
            proc.kill()
        designer.close()
