"""A hand-written miniature project, so runtime tests do not need the designer package."""

from __future__ import annotations

import json
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from tkstudio_runtime.protocol import LineBuffer, decode

UI_MAIN = """\
import tkinter as tk
from tkinter import ttk

from {pkg}.ui._tks_support import FormBase


class MainFormUI(FormBase):
    _tks_root = "frm_root"
    _tks_uids = {{"frm_root": "UID_ROOT", "btn_go": "UID_GO"}}
    _tks_handlers = {{("btn_go", "command"): "on_go", ("frm_root", "opened"): "on_opened"}}

    def __init__(self, master):
        self.master = master
        self._build_ui(master)
        self._tks_built()

    def _build_ui(self, master):
        master.title("Demo")
        master.geometry("300x200")
        self.frm_root = ttk.Frame(master)
        self.frm_root.grid(row=0, column=0, sticky="nsew")
        self.btn_go = ttk.Button(self.frm_root, text="Go", command=self._tks_dispatch("btn_go", "command"))
        self.btn_go.grid(row=0, column=0)
        master.after_idle(self._tks_dispatch("frm_root", "opened"))
"""

LOGIC_MAIN = """\
from {pkg}.ui.ui_main import MainFormUI


class MainForm(MainFormUI):
    def on_go(self):
        pass

    def on_opened(self):
        {opened}
"""

APP = """\
import tkinter as tk

from {pkg}.logic.main import MainForm


def main():
    root = tk.Tk()
    MainForm(root)
    root.mainloop()
"""


def make_project(root: Path, pkg: str = "minidemo", opened: str = "self.master.after(50, self.master.destroy)") -> Path:
    """Write a project with one form, ``main``; ``opened`` is the body of its opened handler."""
    (root / "forms").mkdir(parents=True)
    (root / "demo.tkproj").write_text(
        json.dumps(
            {
                "schema": 1,
                "name": "Demo",
                "package": pkg,
                "entry_form": "main",
                "forms": ["forms/main.form.json"],
                "ttk_theme": "clam",
            }
        ),
        encoding="utf-8",
    )
    (root / "forms" / "main.form.json").write_text(
        json.dumps({"schema": 1, "form": {"id": "main", "class": "MainForm"}}), encoding="utf-8"
    )
    src = root / "src" / pkg
    for sub in ("ui", "logic"):
        (src / sub).mkdir(parents=True)
        (src / sub / "__init__.py").write_text("", encoding="utf-8")
    (src / "__init__.py").write_text("", encoding="utf-8")
    (src / "ui" / "_tks_support.py").write_text(
        "from tkstudio_runtime.support import FormBase, resource_path, safe_get  # noqa: F401\n", encoding="utf-8"
    )
    (src / "ui" / "ui_main.py").write_text(UI_MAIN.format(pkg=pkg), encoding="utf-8")
    (src / "logic" / "main.py").write_text(LOGIC_MAIN.format(pkg=pkg, opened=opened), encoding="utf-8")
    (src / "app.py").write_text(APP.format(pkg=pkg), encoding="utf-8")
    (src / "__main__.py").write_text(f"from {pkg}.app import main\n\nmain()\n", encoding="utf-8")
    return root


def ui_source(pkg: str = "minidemo") -> str:
    return UI_MAIN.format(pkg=pkg)


_TK_OK: bool | None = None


def new_tk():
    """``tkinter.Tk()``, retried: on Windows CI a second in-process Tk sometimes fails to read its init scripts.

    The failure ("Can't find a usable init.tcl ... No error") is in Tcl's
    startup, not in TkStudio; a fresh attempt succeeds.
    """
    import gc
    import tkinter

    for attempt in range(4):
        gc.collect()
        try:
            return tkinter.Tk()
        except tkinter.TclError:
            if attempt == 3:
                raise
            time.sleep(0.2)
    raise AssertionError("unreachable")


def tk_available() -> bool:
    """Whether a Tk window can be opened (tkinter installed and a display present)."""
    global _TK_OK
    if _TK_OK is None:
        code = "import tkinter; tkinter.Tk().destroy()"
        try:
            _TK_OK = subprocess.run([sys.executable, "-c", code], capture_output=True, timeout=30).returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            _TK_OK = False
    return _TK_OK


@pytest.fixture
def make_tk(needs_tk):
    """:func:`new_tk`, for tests that need an in-process Tk root."""
    return new_tk


@pytest.fixture
def needs_tk():
    if not tk_available():
        pytest.skip("Tk cannot open a window here (no tkinter or no display)")


@pytest.fixture
def project(tmp_path):
    return make_project(tmp_path / "proj")


@pytest.fixture
def project_factory():
    """``make_project`` itself, for tests that need another handler body."""
    return make_project


@pytest.fixture
def ui_text():
    return ui_source()


class FakeDesigner:
    """A one-connection TCP server standing in for the designer."""

    def __init__(self):
        self.server = socket.create_server(("127.0.0.1", 0))
        self.port = self.server.getsockname()[1]
        self.conn = None
        self.received = []
        self._accepted = threading.Event()
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        self.conn, _ = self.server.accept()
        self._accepted.set()

    def read(self, count=1, timeout=5.0):
        assert self._accepted.wait(timeout)
        self.conn.settimeout(timeout)
        buf = LineBuffer()
        while len(self.received) < count:
            for line in buf.feed(self.conn.recv(65536)):
                self.received.append(decode(line))
        return self.received

    def close(self):
        if self.conn:
            self.conn.close()
        self.server.close()


@pytest.fixture
def fake_designer():
    """Makes :class:`FakeDesigner` servers and closes them after the test."""
    made = []

    def make():
        made.append(FakeDesigner())
        return made[-1]

    yield make
    for d in made:
        d.close()
