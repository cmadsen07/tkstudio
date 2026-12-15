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
