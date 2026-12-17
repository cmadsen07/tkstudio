"""Check every built-in descriptor against real tkinter.

Each widget class is instantiated, every property must be a real option of
it, and every non-None default must equal what tk reports. Skipped when
tkinter or a display is unavailable.
"""

import importlib

import pytest

from tkstudio.widgets import BUILTIN_DESCRIPTORS

TK_DESCRIPTORS = [d for d in BUILTIN_DESCRIPTORS if d.category in ("tk", "ttk")]

tkinter = pytest.importorskip("tkinter")


@pytest.fixture(scope="module")
def root():
    try:
        r = tkinter.Tk()
    except tkinter.TclError as exc:
        pytest.skip(f"no display for Tk: {exc}")
    r.withdraw()
    yield r
    r.destroy()


def _cls(desc):
    module, _, name = desc.cls.partition(":")
    return getattr(importlib.import_module(module), name)


def _same(tk_value, default):
    if isinstance(default, bool):
        return (
            str(tk_value).strip().lower() in ("1", "true", "yes", "on")
            if default
            else str(tk_value).strip().lower() in ("0", "false", "no", "off")
        )
    if isinstance(default, float):
        return float(str(tk_value)) == default
    if isinstance(default, int):
        return int(float(str(tk_value))) == default
    if isinstance(tk_value, tuple):
        tk_value = " ".join(str(v) for v in tk_value)
    return str(tk_value) == str(default)


@pytest.mark.parametrize("desc", TK_DESCRIPTORS, ids=lambda d: d.type_id)
def test_descriptor_matches_tk(root, desc):
    widget = _cls(desc)(root)
    try:
        options = set(widget.keys())
        for pd in desc.properties:
            if pd.apply == "designer":
                continue
            assert pd.tk_option in options, f"{desc.type_id}: {pd.tk_option} is not an option"
            if pd.default is not None:
                assert _same(widget.cget(pd.tk_option), pd.default), (
                    f"{desc.type_id}.{pd.name}: tk default {widget.cget(pd.tk_option)!r} != {pd.default!r}"
                )
        if desc.has_pages:
            page = tkinter.ttk.Frame(widget)
            widget.add(page)
            for pd in desc.page_properties:
                assert pd.tk_option in set(_page_options(widget, page)), f"{desc.type_id} page option {pd.name}"
        kwargs = {
            pd.name: v for pd in desc.properties if pd.name in desc.initial and (v := desc.initial[pd.name]) is not None
        }
        kwargs.pop("scroll", None)
        _cls(desc)(root, **kwargs).destroy()
    finally:
        widget.destroy()


def _page_options(widget, page):
    if hasattr(widget, "tab"):
        return widget.tab(page).keys()
    return widget.pane(page).keys()
