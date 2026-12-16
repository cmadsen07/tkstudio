"""Wire-pick resolution and the preview geometry comparison (Qt-free)."""

from __future__ import annotations

from pathlib import Path

from tkstudio.codegen import generate_ui
from tkstudio.design.geometry import compare_geometry, parse_geometry, summarize
from tkstudio.design.layout import LayoutEngine, Rect
from tkstudio.model import EventBinding, Project
from tkstudio.runner import RunConfig, build_command, default_wire_event, event_choices, find_widget, wire_target
from tkstudio.widgets.builtin import builtin_registry


def test_find_widget_across_forms(form):
    other = form.__class__.new("settings", "SettingsForm")
    forms = {"main": form, "settings": other}
    btn = form.find_by_name("btn_ok")
    assert find_widget(forms, btn.uid) == ("main", btn)
    assert find_widget(forms, other.root.uid) == ("settings", other.root)
    assert find_widget(forms, "nope") is None


def test_event_choices_and_default(form):
    reg = builtin_registry()
    btn = form.find_by_name("btn_ok")
    btn.events["<Button-3>"] = EventBinding("on_menu")
    choices = event_choices(form, reg, btn)
    names = [c.event for c in choices]
    assert names[0] == "command" and choices[0].default and not choices[0].bound
    assert names[-1] == "<Button-3>" and choices[-1].handler == "on_menu"
    assert default_wire_event(form, reg, btn) == "command"
    # The form itself: its events, with opened as the default.
    assert default_wire_event(form, reg, form.root) == "opened"
    assert "closing" in [c.event for c in event_choices(form, reg, form.root)]
    # A widget without a default event.
    frame = form.find_by_name("frm_buttons")
    assert default_wire_event(form, reg, frame) is None


def test_wire_target_new_and_existing(form):
    btn = form.find_by_name("btn_ok")
    t = wire_target("main", form, btn, "command")
    assert (t.handler, t.new, t.name) == ("on_btn_ok_command", True, "btn_ok")
    btn.events["command"] = EventBinding("save_everything")
    t = wire_target("main", form, btn, "command")
    assert (t.handler, t.new) == ("save_everything", False)
    t = wire_target("main", form, btn, "<<ComboboxSelected>>")
    assert t.handler == "on_btn_ok_comboboxselected"


def test_wire_command_line(tmp_path):
    base = ["--mode", "wire"]
    cmd = build_command(RunConfig(tmp_path, "main", "wire", python=Path("py")))
    assert cmd[-2:] == base and "--wire-modifier" not in cmd
    cmd = build_command(RunConfig(tmp_path, "main", "wire", python=Path("py"), wire_modifier="Alt"))
    assert cmd[-2:] == ["--wire-modifier", "Alt"]
    cmd = build_command(RunConfig(tmp_path, "main", "run", python=Path("py"), wire_modifier="Alt"))
    assert "--wire-modifier" not in cmd


def test_generated_init_calls_the_build_hook(form):
    project = Project(name="Demo", package="demo")
    text = generate_ui(project, form, builtin_registry(), source="forms/main.form.json").text
    assert "        self._build_ui(master)\n        self._tks_built()\n" in text


def test_parse_geometry_skips_bad_entries():
    got = parse_geometry({"a": [1, 2, 3, 4], "b": [1, 2], "c": "x", "d": [1, 2, True, 4], 5: [1, 2, 3, 4]})
    assert got == {"a": Rect(1, 2, 3, 4)}
    assert parse_geometry(None) == {}


def test_compare_geometry(form):
    engine = LayoutEngine(builtin_registry(), design=False)
    mock = engine.layout(form, 400, 300)
    ok, cancel = form.find_by_name("btn_ok"), form.find_by_name("btn_cancel")
    lbl, ent = form.find_by_name("lbl_name"), form.find_by_name("ent_name")
    real = {uid: r for uid, r in mock.rects.items()}
    # Within tolerance: still a match.
    r = real[lbl.uid]
    real[lbl.uid] = Rect(r.x + 2, r.y, r.w - 2, r.h)
    # Moved, resized, both, and missing from the preview.
    r = real[ok.uid]
    real[ok.uid] = Rect(r.x + 10, r.y, r.w, r.h)
    r = real[cancel.uid]
    real[cancel.uid] = Rect(r.x, r.y, r.w + 20, r.h)
    r = real[ent.uid]
    real[ent.uid] = Rect(r.x + 5, r.y + 5, r.w + 5, r.h)
    del real[form.root.uid]
    diffs = compare_geometry(form, mock, real)
    by_name = {d.name: d for d in diffs}
    assert by_name["lbl_name"].status == "ok"
    assert by_name["btn_ok"].status == "moved"
    assert by_name["btn_ok"].delta == (10, 0, 0, 0)
    assert by_name["btn_cancel"].status == "resized"
    assert by_name["ent_name"].status == "moved+resized"
    assert by_name[form.root.name].status == "canvas-only"
    assert by_name[form.root.name].delta is None
    # Mismatches come first.
    assert [d.ok for d in diffs] == sorted(d.ok for d in diffs)
    assert summarize(diffs) == f"4 of {len(diffs)} widgets differ from the preview."
    assert summarize([d for d in diffs if d.ok]).startswith("All ")
    assert summarize([]) == "No widgets to compare."
    # A widget only the preview shows.
    only_real = compare_geometry(form, engine.layout(form, 400, 300), {"x": Rect(0, 0, 1, 1)})
    assert all(d.status == "canvas-only" for d in only_real)
    mock.rects.pop(ok.uid)
    diffs = compare_geometry(form, mock, {ok.uid: Rect(0, 0, 5, 5)})
    assert {d.name: d.status for d in diffs}["btn_ok"] == "preview-only"
