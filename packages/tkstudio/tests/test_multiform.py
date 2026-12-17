"""M9: several forms, Toplevel windows and modal dialogs with a result."""

from __future__ import annotations

import importlib
import sys

import pytest

from tkstudio.codegen import generate_project
from tkstudio.export import ExportOptions, export_project
from tkstudio.model import Form, GridCell, ProjectFolder, Variable, WidgetNode
from tkstudio.model.validation import validate_project
from tkstudio.widgets import builtin_registry

REG = builtin_registry()

MAIN_LOGIC_EXTRA = """
    def on_btn_settings_command(self):
        from {pkg}.logic.settings import SettingsDialog

        self.answer = self.open_form(SettingsDialog, start="Ada")
        self.lbl_name.configure(text=f"Name: {{self.answer}}")

    def on_btn_log_command(self):
        from {pkg}.logic.log import LogWindow

        self.log_window = self.open_form(LogWindow)
"""

SETTINGS_LOGIC_EXTRA = """
    def on_frm_root_opened(self):
        self.ent_name.insert(0, getattr(self, "start", ""))

    def on_btn_ok_command(self):
        self.close_form(self.ent_name.get())

    def on_btn_cancel_command(self):
        self.close_form()
"""


def multi_project(root, package: str) -> ProjectFolder:
    """main (root) opens settings (dialog, returns the typed name) and log (a toplevel window)."""
    folder = ProjectFolder.create(root, "Multi", package)
    main = folder.forms["main"]
    main.root.grid_def.ensure_size(3, 1)
    main.root.children = [
        WidgetNode("ttk.Button", "btn_settings", props={"text": "Settings…"}, grid=GridCell(0, 0)),
        WidgetNode("ttk.Button", "btn_log", props={"text": "Log"}, grid=GridCell(1, 0)),
        WidgetNode("ttk.Label", "lbl_name", props={"text": "Name: ?"}, grid=GridCell(2, 0)),
    ]
    main.find_by_name("btn_settings").events["command"] = _bind("on_btn_settings_command")
    main.find_by_name("btn_log").events["command"] = _bind("on_btn_log_command")

    settings = Form.new("settings", "SettingsDialog", kind="dialog", title="Settings")
    settings.root.grid_def.ensure_size(2, 2)
    settings.root.children = [
        WidgetNode("ttk.Entry", "ent_name", grid=GridCell(0, 0, columnspan=2)),
        WidgetNode("ttk.Button", "btn_ok", props={"text": "OK"}, grid=GridCell(1, 0)),
        WidgetNode("ttk.Button", "btn_cancel", props={"text": "Cancel"}, grid=GridCell(1, 1)),
    ]
    settings.root.events["opened"] = _bind("on_frm_root_opened")
    settings.find_by_name("btn_ok").events["command"] = _bind("on_btn_ok_command")
    settings.find_by_name("btn_cancel").events["command"] = _bind("on_btn_cancel_command")
    folder.add_form(settings)
    log = Form.new("log", "LogWindow", kind="toplevel", title="Log")
    folder.add_form(log)
    folder.save()
    generate_project(folder, REG)
    pkg = folder.root / "src" / package / "logic"
    for fid, extra in (("main", MAIN_LOGIC_EXTRA), ("settings", SETTINGS_LOGIC_EXTRA)):
        path = pkg / f"{fid}.py"
        text = path.read_text(encoding="utf-8")
        # Replace the generated stubs with real bodies.
        for name in ("on_btn_settings_command", "on_btn_log_command", "on_frm_root_opened"):
            text = _drop_method(text, name)
        for name in ("on_btn_ok_command", "on_btn_cancel_command"):
            text = _drop_method(text, name)
        path.write_text(text.rstrip("\n") + "\n" + extra.format(pkg=package), encoding="utf-8")
    return folder


def _bind(handler: str):
    from tkstudio.model.form import EventBinding

    return EventBinding(handler)


def _drop_method(text: str, name: str) -> str:
    lines = text.splitlines()
    out, skip = [], False
    for line in lines:
        if line.startswith(f"    def {name}("):
            skip = True
            continue
        if skip and (line.startswith("    def ") or (line and not line.startswith(" "))):
            skip = False
        if not skip:
            out.append(line)
    return "\n".join(out) + "\n"


def _import(folder: ProjectFolder, module: str):
    src = str(folder.root / "src")
    sys.path.insert(0, src)
    try:
        return importlib.import_module(f"{folder.project.package}.{module}")
    finally:
        sys.path.remove(src)


def _forget(package: str) -> None:
    for name in [n for n in sys.modules if n == package or n.startswith(package + ".")]:
        del sys.modules[name]


@pytest.fixture
def tk_root():
    tkinter = pytest.importorskip("tkinter")
    try:
        root = tkinter.Tk()
    except tkinter.TclError as exc:
        pytest.skip(f"no display for Tk: {exc}")
    yield root
    root.destroy()


# ------------------------------------------------------------------ model and codegen


def test_kinds_codegen_and_validation(tmp_path):
    folder = multi_project(tmp_path / "p", "multigen")
    assert not [p for p in validate_project(folder.project, folder.forms) if p.severity == "error"]
    ui_dir = folder.root / "src" / "multigen" / "ui"
    assert '_tks_kind = "dialog"' in (ui_dir / "ui_settings.py").read_text(encoding="utf-8")
    assert '_tks_kind = "toplevel"' in (ui_dir / "ui_log.py").read_text(encoding="utf-8")
    assert "_tks_kind" not in (ui_dir / "ui_main.py").read_text(encoding="utf-8")
    # The entry form must stay a root window.
    folder.forms["main"].meta.kind = "dialog"
    assert any(p.code == "entry-kind" for p in validate_project(folder.project, folder.forms))


def test_main_window_opens_settings_dialog_and_reads_its_result(tmp_path, tk_root):
    """M9 done-when."""
    folder = multi_project(tmp_path / "p", "multirun")
    try:
        logic = _import(folder, "logic.main")
        main = logic.MainForm(tk_root)
        tk_root.update()
        seen = {}

        def fill_and_ok():
            dialog = next(w for w in tk_root.winfo_children() if w.winfo_class() == "Toplevel")
            entry = _find(dialog, "TEntry")
            seen["start"] = entry.get()
            seen["grab"] = str(dialog.grab_current()) == str(dialog)
            entry.delete(0, "end")
            entry.insert(0, "Grace")
            _find_button(dialog, "OK").invoke()

        tk_root.after(300, fill_and_ok)
        main.btn_settings.invoke()  # blocks until the dialog closes
        assert seen["start"] == "Ada"  # keyword arguments reach the dialog before "opened"
        assert seen["grab"]
        assert main.answer == "Grace"
        assert main.lbl_name.cget("text") == "Name: Grace"

        # Cancel: the result is None.
        tk_root.after(300, lambda: _find_button(_toplevels(tk_root)[0], "Cancel").invoke())
        main.btn_settings.invoke()
        assert main.answer is None

        # A toplevel window is not modal: open_form returns the form at once.
        main.btn_log.invoke()
        log = main.log_window
        assert type(log).__name__ == "LogWindow" and log.opener is main and log.app is main.app
        assert log.master.winfo_exists()
        log.close_form()
        tk_root.update()
        assert not _toplevels(tk_root)
    finally:
        _forget("multirun")


def _toplevels(root):
    return [w for w in root.winfo_children() if w.winfo_class() == "Toplevel"]


def _walk(widget):
    yield widget
    for child in widget.winfo_children():
        yield from _walk(child)


def _find(top, cls):
    return next(w for w in _walk(top) if w.winfo_class() == cls)


def _find_button(top, text):
    return next(w for w in _walk(top) if w.winfo_class() == "TButton" and w.cget("text") == text)


def test_sheet_open_form_into_variable_and_close_with_result(tmp_path, tk_root):
    """The event-sheet route: form.open stores the dialog's result; form.close hands it back."""
    folder = ProjectFolder.create(tmp_path / "p", "SheetMulti", "sheetmulti")
    main = folder.forms["main"]
    main.variables = [Variable("answer", "str", "")]
    main.root.grid_def.ensure_size(2, 1)
    btn = WidgetNode("ttk.Button", "btn_ask", props={"text": "Ask"}, grid=GridCell(0, 0))
    lbl = WidgetNode("ttk.Label", "lbl_answer", props={"textvariable": "answer"}, grid=GridCell(1, 0))
    main.root.children = [btn, lbl]
    main.sheet = [
        {
            "id": "r1",
            "trigger": {"kind": "event", "uid": btn.uid, "event": "command"},
            "actions": [{"do": "form.open", "form": "ask", "into": "answer"}],
        }
    ]
    ask = Form.new("ask", "AskDialog", kind="dialog")
    ask.root.grid_def.ensure_size(1, 1)
    ok = WidgetNode("ttk.Button", "btn_ok", props={"text": "OK"}, grid=GridCell(0, 0))
    ask.root.children = [ok]
    ask.sheet = [
        {
            "id": "r1",
            "trigger": {"kind": "event", "uid": ok.uid, "event": "command"},
            "actions": [{"do": "form.close", "result": "'yes' + '!'"}],
        }
    ]
    folder.add_form(ask)
    folder.save()
    report = generate_project(folder, REG)
    assert not [p for p in report.problems if p.severity == "error"], report.problems
    events = (folder.root / "src" / "sheetmulti" / "ui" / "events_main.py").read_text(encoding="utf-8")
    assert "from sheetmulti.logic.ask import AskDialog" in events
    assert "sheet_set_var(self, 'answer', self.open_form(AskDialog))" in events
    try:
        logic = _import(folder, "logic.main")
        form = logic.MainForm(tk_root)
        tk_root.update()
        tk_root.after(300, lambda: _find_button(_toplevels(tk_root)[0], "OK").invoke())
        form.btn_ask.invoke()
        assert form.var_answer.get() == "yes!"
    finally:
        _forget("sheetmulti")


# ------------------------------------------------------------------ export


def test_export_lists_every_form_as_hidden_import(tmp_path):
    folder = multi_project(tmp_path / "p", "multiexp")
    result = export_project(folder, REG, ExportOptions(target="linux", kit=True), lambda _l: None)
    assert result.ok, result.problems
    spec = next((folder.root / "dist" / "linux-buildkit").glob("*.spec")).read_text(encoding="utf-8")
    for module in ("multiexp.logic.settings", "multiexp.logic.log", "multiexp.ui.ui_settings"):
        assert f"'{module}'" in spec


# ------------------------------------------------------------------ designer


def test_designer_new_and_remove_form(window, qapp):
    pytest.importorskip("PySide6.QtWidgets")
    from tkstudio.qt.new_project import NewFormDialog

    dialog = NewFormDialog({"main"})
    dialog.ident.setText("settings")
    assert dialog.class_name.text() == "SettingsDialog"
    dialog.kind.setCurrentIndex(1)
    assert dialog.class_name.text() == "SettingsWindow"
    dialog.ident.setText("main")
    assert "already" in dialog.problem()
    dialog.ident.setText("Bad Id")
    assert "lowercase" in dialog.problem()
    dialog.deleteLater()

    assert window.new_form(("settings", "SettingsDialog", "dialog", "Settings")) == "settings"
    assert window.current.form_id == "settings"
    assert window.current.form.meta.kind == "dialog"
    assert window.tabs.indexOf(window.views["settings"]) == 1
    assert window.project.is_dirty()
    assert window.new_form(("other", "SettingsDialog", "dialog", "")) is None  # class name taken
    combo = window.props.editors["form:kind"]
    combo.setCurrentText("toplevel")
    assert window.current.form.meta.kind == "toplevel"
    assert window.save()
    root = window.project.folder.root
    package = window.project.folder.project.package
    assert (root / "forms" / "settings.form.json").is_file()
    assert (root / "src" / package / "logic" / "settings.py").is_file()
    assert "settings" in window.sheet.session.project.forms

    assert not window.remove_form("main", confirm=False)  # the entry form stays
    assert window.remove_form("settings", confirm=False)
    assert "settings" not in window.project.forms and "settings" not in window.views
    assert window.save()
    assert (root / "forms" / "settings.form.json").is_file()  # files stay on disk
    assert "forms/settings.form.json" not in window.project.folder.project.forms
