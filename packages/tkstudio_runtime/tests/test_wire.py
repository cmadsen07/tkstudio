"""Wire mode and preview selection against a real Tk."""

from __future__ import annotations

import gc
import importlib
import os
import subprocess
import sys

import pytest

pytest.importorskip("tkinter")

import tkinter as tk
from tkinter import ttk

from tkstudio_runtime.dev import DevRun
from tkstudio_runtime.project import load_project
from tkstudio_runtime.protocol import ENV_PORT, ENV_TOKEN, encode
from tkstudio_runtime.support.forms import FormBase
from tkstudio_runtime.wire import PREVIEW_TAG, WIRE_TAG, Overlay, WidgetIndex, WireMode, shown, tag_tree

CTRL = 0x0004
SHIFT = 0x0001


@pytest.fixture(autouse=True)
def _reset_hooks():
    yield
    FormBase._tks_dispatch_hook = None
    FormBase._tks_build_hook = None
    # Collect Tk objects here, in the main thread: a collection in another thread
    # (an IPC reader) that frees a Tk interpreter aborts the process.
    gc.collect()


class Recorder:
    def __init__(self):
        self.sent = []

    def send(self, kind, **fields):
        self.sent.append((kind, fields))
        return True

    def of(self, kind):
        return [f for k, f in self.sent if k == kind]


class ScrolledForm(FormBase):
    """A form shaped like codegen's output, with a scroll wrapper and a nested frame."""

    _tks_root = "frm_root"
    _tks_uids = {"frm_root": "U_ROOT", "btn": "U_BTN", "txt": "U_TXT", "frm_inner": "U_INNER", "lbl": "U_LBL"}  # noqa: RUF012

    def __init__(self, master):
        self.master = master
        self.clicks = 0
        self.frm_root = ttk.Frame(master)
        self.frm_root.grid(row=0, column=0, sticky="nsew")
        self.btn = ttk.Button(self.frm_root, text="Go", command=self.on_click)
        self.btn.grid(row=0, column=0)
        self.tkbtn = tk.Button(self.frm_root, text="tk", command=self.on_click)  # not in _tks_uids
        self.tkbtn.grid(row=0, column=1)
        self._tks_frame_txt = ttk.Frame(self.frm_root)
        self._tks_frame_txt.grid(row=1, column=0)
        self.txt = tk.Text(self._tks_frame_txt, width=10, height=3)
        self.txt.grid(row=0, column=0)
        self._tks_vscroll_txt = ttk.Scrollbar(self._tks_frame_txt, command=self.txt.yview)
        self._tks_vscroll_txt.grid(row=0, column=1, sticky="ns")
        self.frm_inner = ttk.Frame(self.frm_root, padding=4)
        self.frm_inner.grid(row=2, column=0)
        self.lbl = ttk.Label(self.frm_inner, text="label")
        self.lbl.grid(row=0, column=0)
        self._tks_built()

    def on_click(self):
        self.clicks += 1


@pytest.fixture
def tkroot(make_tk):
    root = make_tk()
    root.geometry("300x240+40+40")
    yield root
    root.destroy()


def click(widget, state=0):
    widget.event_generate("<Enter>", x=3, y=3)
    widget.event_generate("<ButtonPress-1>", x=3, y=3, state=state)
    widget.event_generate("<ButtonRelease-1>", x=3, y=3, state=state | 0x100)
    widget.update()


def test_index_resolves_widgets_helpers_and_inner_parts(tkroot):
    index = WidgetIndex()
    FormBase._tks_build_hook = index.add_form
    form = ScrolledForm(tkroot)
    assert index.resolve(form.btn) == ("U_BTN", "btn")
    # Scrollbar and wrapper frame belong to the scrolled widget; the outer widget is the wrapper.
    assert index.resolve(form._tks_vscroll_txt) == ("U_TXT", "txt")
    assert index.resolve(form._tks_frame_txt) == ("U_TXT", "txt")
    assert index.outer("U_TXT") is form._tks_frame_txt
    assert index.outer("U_BTN") is form.btn
    # An unregistered widget walks up to its nearest registered parent; a Tk path string works too.
    assert index.resolve(form.tkbtn) == ("U_ROOT", "frm_root")
    assert index.resolve(str(form.lbl) + ".popdown.f") == ("U_LBL", "lbl")
    assert index.resolve(tkroot) is None
    assert index.resolve(None) is None
    assert [str(t) for t in index.toplevels()] == ["."]
    form.btn.destroy()
    assert index.widget("U_BTN") is None


def test_shown_skips_hidden_notebook_pages_and_unmanaged_widgets(tkroot):
    nb = ttk.Notebook(tkroot)
    nb.grid()
    pages = [ttk.Frame(nb), ttk.Frame(nb)]
    for page in pages:
        nb.add(page, text="p")
    inner = ttk.Label(pages[1], text="x")
    inner.grid()
    loose = ttk.Label(tkroot, text="not gridded")
    # Before the window is ever mapped, the answer already reflects the layout.
    assert shown(nb) and shown(pages[0])
    assert not shown(pages[1]) and not shown(inner)
    assert not shown(loose)
    nb.select(1)
    assert shown(inner) and not shown(pages[0])
    assert shown(tkroot)


def test_tag_tree_puts_the_tag_first_once(tkroot):
    form = ScrolledForm(tkroot)
    count = tag_tree(tkroot, WIRE_TAG)
    assert count > 5
    assert form.btn.bindtags()[0] == WIRE_TAG
    assert tag_tree(tkroot, WIRE_TAG) == 0  # idempotent
    assert form.btn.bindtags().count(WIRE_TAG) == 1


def _wire(tkroot, modifier="Control"):
    rec = Recorder()
    index = WidgetIndex()
    wire = WireMode(index, rec.send, modifier)

    def built(form):
        index.add_form(form)
        wire.install(form.master)

    FormBase._tks_build_hook = built
    form = ScrolledForm(tkroot)
    tkroot.update()
    return form, wire, rec


def test_ctrl_click_reports_the_widget_and_does_not_click_it(tkroot):
    form, _wire_mode, rec = _wire(tkroot)
    click(form.btn)  # a plain click still works in wire mode
    assert form.clicks == 1
    assert rec.of("wire.pick") == []
    click(form.btn, CTRL)
    assert form.clicks == 1, "Ctrl+click must not trigger the command"
    pick = rec.of("wire.pick")[0]
    assert pick == {"uid": "U_BTN", "widget_type": "TButton", "shift": False, "name": "btn"}
    click(form.tkbtn, CTRL)  # a classic tk.Button too; it is not registered so the frame is picked
    assert form.clicks == 1
    assert rec.of("wire.pick")[1]["uid"] == "U_ROOT"
    click(form._tks_vscroll_txt, CTRL | SHIFT)
    pick = rec.of("wire.pick")[2]
    assert pick["uid"] == "U_TXT" and pick["shift"] is True


def test_widgets_created_later_get_tagged_on_modifier_press(tkroot):
    form, wire, rec = _wire(tkroot)
    late = ttk.Button(form.frm_inner, text="late", command=form.on_click)
    late.grid(row=1, column=0)
    tkroot.update()
    assert late.bindtags()[0] != WIRE_TAG
    assert wire.retag() >= 1
    click(late, CTRL)
    assert form.clicks == 0
    assert rec.of("wire.pick")[0]["uid"] == "U_INNER"


def test_alt_modifier(tkroot):
    form, _wire_mode, rec = _wire(tkroot, "Alt")
    alt = 0x20000 if sys.platform in ("win32", "darwin") else 0x0008
    click(form.btn, CTRL)  # Ctrl is an ordinary click now
    assert form.clicks == 1
    click(form.btn, alt)
    assert form.clicks == 1
    assert rec.of("wire.pick")[0]["uid"] == "U_BTN"
    with pytest.raises(ValueError):
        WireMode(WidgetIndex(), rec.send, "Hyper")


def test_hover_outline_follows_the_pointer_with_the_modifier(tkroot):
    form, wire, _rec = _wire(tkroot)
    form.btn.event_generate("<Motion>", x=2, y=2, state=CTRL)
    assert wire.hover.target is form.btn
    form._tks_vscroll_txt.event_generate("<Motion>", x=2, y=2, state=CTRL)
    assert wire.hover.target is form._tks_frame_txt
    form.btn.event_generate("<Motion>", x=2, y=2, state=0)
    assert wire.hover.target is None


def test_overlay_outlines_and_survives_a_rebuild(tkroot):
    form = ScrolledForm(tkroot)
    tkroot.update()
    ov = Overlay("t", "red")
    assert ov.show(form.btn)
    frames = [f for f in tkroot.winfo_children() if str(f).startswith("._tks_t_")]
    assert len(frames) == 4
    north = tkroot.nametowidget("._tks_t_n")
    assert north.winfo_ismapped() or tkroot.update() is None
    assert int(north.place_info()["width"]) == form.btn.winfo_width()
    for child in tkroot.winfo_children():
        child.destroy()
    form = ScrolledForm(tkroot)
    tkroot.update()
    assert ov.show(form.lbl)
    assert len([f for f in tkroot.winfo_children() if str(f).startswith("._tks_t_")]) == 4
    ov.hide()
    assert ov.target is None
    assert not ov.show(None)


# ------------------------------------------------------------------ DevRun integration


@pytest.fixture
def preview(project, monkeypatch, make_tk):
    monkeypatch.syspath_prepend(str(project / "src"))
    dev = DevRun(load_project(project), "preview", "main")
    rec = Recorder()
    dev.client = None
    dev.send = rec.send
    dev.reporter.send = rec.send
    dev.preview_select.send = rec.send
    root = make_tk()
    dev.attach(root)
    yield dev, rec
    if dev.root is not None:
        dev.quit()
    for name in [n for n in sys.modules if n.startswith("minidemo")]:
        del sys.modules[name]


def test_preview_click_selects_and_highlight_outlines(preview, ui_text):
    dev, rec = preview
    assert dev.build_preview("main", ui_text)
    dev.root.update()
    btn = dev.form_obj.btn_go
    assert btn.bindtags()[0] == PREVIEW_TAG
    click(btn)
    assert rec.of("select")[-1] == {"uid": "UID_GO", "name": "btn_go"}
    dev.handle({"type": "highlight", "uid": "UID_GO"})
    assert dev.highlight.target is btn
    # The highlight comes back after a rebuild.
    assert dev.build_preview("main", ui_text)
    assert dev.highlight.target is dev.form_obj.btn_go
    dev.handle({"type": "highlight", "uid": None})
    assert dev.highlight.target is None
    dev.handle({"type": "highlight", "uid": "NOPE"})
    assert dev.highlight.target is None


def test_preview_geometry_request_reports_window_size(preview, ui_text):
    dev, rec = preview
    assert dev.build_preview("main", ui_text)
    dev.handle({"type": "geometry.request"})
    geo = rec.of("geometry")[-1]
    assert geo["form"] == "main"
    assert geo["size"][0] > 1 and geo["size"][1] > 1
    assert set(geo["widgets"]) == {"UID_ROOT", "UID_GO"}


def test_preview_indexes_old_ui_modules_without_the_build_call(preview, ui_text):
    dev, _rec = preview
    old = ui_text.replace("        self._tks_built()\n", "")
    assert "_tks_built" not in old
    assert dev.build_preview("main", old)
    assert dev.index.resolve(dev.form_obj.btn_go) == ("UID_GO", "btn_go")


def test_run_mode_hooks_the_projects_formbase(project, monkeypatch, needs_tk):
    monkeypatch.syspath_prepend(str(project / "src"))
    dev = DevRun(load_project(project), "wire", "main")
    dev._hook_support()
    support = importlib.import_module("minidemo.ui._tks_support")
    assert support.FormBase._tks_build_hook == dev.on_form_built
    while dev._restore:
        dev._restore.pop()()
    assert support.FormBase._tks_build_hook is None
    for name in [n for n in sys.modules if n.startswith("minidemo")]:
        del sys.modules[name]


# ------------------------------------------------------------------ subprocess


def test_wire_process_ctrl_click_round_trip(project_factory, tmp_path, needs_tk, fake_designer):
    """The real launch path: the app's opened handler Ctrl+clicks its own button."""
    opened = (
        "self.master.update(); "
        "[self.btn_go.event_generate(s, x=3, y=3, state=4) for s in ('<ButtonPress-1>', '<ButtonRelease-1>')]; "
        "print('clicked', flush=True)"
    )
    project = project_factory(tmp_path / "p", opened=opened)
    logic = project / "src" / "minidemo" / "logic" / "main.py"
    logic.write_text(
        logic.read_text(encoding="utf-8").replace(
            "def on_go(self):\n        pass", "def on_go(self):\n        print('GO')"
        ),
        encoding="utf-8",
    )
    designer = fake_designer()
    env = dict(os.environ, **{ENV_PORT: str(designer.port), ENV_TOKEN: "tok"})
    proc = subprocess.Popen(
        [sys.executable, "-m", "tkstudio_runtime.run", "--project", str(project), "--form", "main", "--mode", "wire"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
        cwd=str(project),
    )
    try:
        msgs = designer.read(1)
        assert msgs[0]["type"] == "hello" and msgs[0]["mode"] == "wire"
        while not any(m["type"] == "wire.pick" for m in msgs):
            msgs = designer.read(len(msgs) + 1)
        pick = next(m for m in msgs if m["type"] == "wire.pick")
        assert pick["uid"] == "UID_GO" and pick["shift"] is False and pick["name"] == "btn_go"
        designer.conn.sendall(encode("shutdown", 1))
        out, err = proc.communicate(timeout=30)
        assert proc.returncode == 0, err.decode()
        assert b"clicked" in out
        assert b"GO" not in out, "the button's command ran"
    finally:
        if proc.poll() is None:
            proc.kill()
        designer.close()
