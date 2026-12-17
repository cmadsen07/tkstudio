import sys
from pathlib import Path

import pytest

from tkstudio_runtime.support import resource_path, safe_get
from tkstudio_runtime.support.paths import ENV_PROJECT_ROOT


def test_resource_path_dev(monkeypatch, tmp_path):
    monkeypatch.delattr(sys, "frozen", raising=False)
    monkeypatch.setenv(ENV_PROJECT_ROOT, str(tmp_path))
    assert Path(resource_path("assets/logo.png")) == tmp_path / "assets" / "logo.png"
    assert Path(resource_path("assets\\logo.png")) == tmp_path / "assets" / "logo.png"


def test_resource_path_frozen(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    assert Path(resource_path("a.txt")) == tmp_path / "a.txt"


@pytest.mark.parametrize("bad", ["/etc/passwd", "\\etc\\passwd", "../x", "assets/../../x", "..\\x"])
def test_resource_path_refuses_escape(bad):
    with pytest.raises(ValueError):
        resource_path(bad)


class TclError(Exception):
    pass


class FakeVar:
    def __init__(self, exc=None, value=None):
        self.exc, self.value = exc, value

    def get(self):
        if self.exc:
            raise self.exc
        return self.value


def test_safe_get():
    assert safe_get(FakeVar(value=3), 0) == 3
    assert safe_get(FakeVar(exc=TclError("expected floating-point number")), 1.5) == 1.5
    assert safe_get(FakeVar(exc=ValueError()), "d") == "d"
    with pytest.raises(KeyError):
        safe_get(FakeVar(exc=KeyError()), 0)


# ----------------------------------------------------------------- FormBase


class FakeMaster:
    def __init__(self):
        self.destroyed = False
        self.after_calls = []
        self.idle_calls = []

    def destroy(self):
        self.destroyed = True

    def after(self, ms, fn):
        self.after_calls.append((ms, fn))

    def after_idle(self, fn):
        self.idle_calls.append(fn)

    def quit(self):
        pass


def make_form(handlers, **methods):
    from tkstudio_runtime.support import FormBase

    cls = type("Form", (FormBase,), {"_tks_root": "frm_root", "_tks_handlers": handlers, **methods})
    form = cls()
    form.master = FakeMaster()
    return form


def test_dispatch_calls_handler_with_args():
    seen = []
    form = make_form({("btn", "command"): "on_btn"}, on_btn=lambda self, *a: seen.append(a) or "r")
    assert form._tks_dispatch("btn", "command")(1, 2) == "r"
    assert seen == [(1, 2)]
    assert form._tks_dispatch("other", "command")() is None


def test_dispatch_missing_handler_message():
    form = make_form({("btn", "command"): "on_btn"})
    with pytest.raises(AttributeError, match=r"Form\.on_btn is not defined; it handles 'command' on 'btn'"):
        form._tks_dispatch("btn", "command")()


def test_dispatch_hook(monkeypatch):
    from tkstudio_runtime.support import FormBase

    seen = []
    monkeypatch.setattr(FormBase, "_tks_dispatch_hook", lambda *a: seen.append(a[1:]) or "hooked")
    form = make_form({("btn", "command"): "on_btn"})
    assert form._tks_dispatch("btn", "command")("x") == "hooked"
    assert seen == [("btn", "command", "on_btn", ("x",))]


def test_close_can_be_cancelled():
    keep = make_form({("frm_root", "closing"): "on_close"}, on_close=lambda self: False)
    keep._tks_close()
    assert not keep.master.destroyed
    close = make_form({("frm_root", "closing"): "on_close"}, on_close=lambda self: None)
    close._tks_close()
    assert close.master.destroyed


def test_smoke_schedules_quit(monkeypatch):
    form = make_form({})
    monkeypatch.delenv("TKSTUDIO_SMOKE", raising=False)
    form._tks_smoke()
    assert form.master.after_calls == []
    # The splash screen is closed once the form is up; a no-op without PyInstaller.
    assert len(form.master.idle_calls) == 1
    form.master.idle_calls[0]()
    monkeypatch.setenv("TKSTUDIO_SMOKE", "1")
    form._tks_smoke()
    assert [ms for ms, _ in form.master.after_calls] == [2000]


def test_resource_path_finds_tkproj_above(monkeypatch, tmp_path):
    from tkstudio_runtime.support import paths

    (tmp_path / "app.tkproj").write_text("{}")
    deep = tmp_path / "src" / "pkg" / "ui"
    deep.mkdir(parents=True)
    assert paths._project_root_above(deep) == tmp_path
    assert paths._project_root_above(tmp_path / "src" / "pkg" / "ui", levels=1) is None
