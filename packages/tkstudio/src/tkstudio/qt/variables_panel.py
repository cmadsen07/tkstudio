"""Variables panel: declare form and app variables, bind their ``changed`` event, watch live values.

Form variables live in the form file and app variables in the ``.tkproj``.
Edits go on the current form's undo stack (app-variable edits too, since a
rename rewrites bindings in the forms). During a run the Value column shows
the values the app reports in ``var.changed`` messages.
"""

from __future__ import annotations

import contextlib
import json
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..codegen.naming import default_handler_name
from ..model.commands import AddVariable, RemoveVariable, SetVarHandler, SetVariable
from ..model.form import TK_VARIABLE_TYPES, VARIABLE_TYPES, Variable
from .session import FormSession

__all__ = ["COLUMNS", "VariableDialog", "VariablesPanel", "format_default", "parse_default"]

COLUMNS = ("Name", "Type", "Scope", "tk", "Default", "On change", "Value")
DEFAULTS: dict[str, Any] = {"str": "", "int": 0, "float": 0.0, "bool": False, "list": [], "dict": {}}


def format_default(var: Variable) -> str:
    if var.type == "str":
        return str(var.default)
    return json.dumps(var.default) if var.type in ("list", "dict") else repr(var.default)


def parse_default(var_type: str, text: str) -> Any:
    """The default typed in the dialog as a value of ``var_type``. Raises ``ValueError``."""
    text_s = text.strip()
    if var_type == "str":
        return text
    if var_type == "int":
        return int(text_s or "0")
    if var_type == "float":
        return float(text_s or "0")
    if var_type == "bool":
        if text_s.lower() in ("", "false", "0", "no", "off"):
            return False
        if text_s.lower() in ("true", "1", "yes", "on"):
            return True
        raise ValueError(f"{text!r} is not True or False")
    value = json.loads(text_s or ("[]" if var_type == "list" else "{}"))
    if not isinstance(value, list if var_type == "list" else dict):
        raise ValueError(f"expected a JSON {'list' if var_type == 'list' else 'object'}")
    return value


class VariableDialog(QDialog):
    """Name, type, scope, tk flag and default of one variable."""

    def __init__(self, var: Variable | None, scope: str, parent: QWidget | None = None, *, scope_fixed: bool = False):
        super().__init__(parent)
        self.setWindowTitle("Edit variable" if var else "New variable")
        var = var or Variable("", "str", "", tk=True)
        self.name = QLineEdit(var.name)
        self.type = QComboBox()
        self.type.addItems(list(VARIABLE_TYPES))
        self.type.setCurrentText(var.type)
        self.scope = QComboBox()
        self.scope.addItems(["form", "app"])
        self.scope.setCurrentText(scope)
        self.scope.setEnabled(not scope_fixed)
        self.scope.setToolTip(
            "form: this form only (self.var_<name>). app: shared by every form (self.app.var_<name>)."
        )
        self.tk = QCheckBox("tk Variable (bindable to widgets, traceable)")
        self.tk.setChecked(var.tk)
        self.default = QLineEdit(format_default(var))
        self.error = QLabel()
        self.error.setStyleSheet("color: #b00020")
        form = QFormLayout()
        form.addRow("Name", self.name)
        form.addRow("Type", self.type)
        form.addRow("Scope", self.scope)
        form.addRow("", self.tk)
        form.addRow("Default", self.default)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self.error)
        layout.addWidget(buttons)
        self.type.currentTextChanged.connect(self._type_changed)
        self._type_changed(var.type)
        self.result_var: Variable | None = None

    def _type_changed(self, var_type: str) -> None:
        can_tk = var_type in TK_VARIABLE_TYPES
        self.tk.setEnabled(can_tk)
        if not can_tk:
            self.tk.setChecked(False)

    def values(self) -> tuple[Variable, str]:
        """The variable and scope entered. Raises ``ValueError`` on bad input."""
        name = self.name.text().strip()
        if not name.isidentifier():
            raise ValueError(f"{name!r} is not a valid Python identifier")
        var_type = self.type.currentText()
        default = parse_default(var_type, self.default.text())
        return Variable(name, var_type, default, tk=self.tk.isChecked()), self.scope.currentText()

    def _accept(self) -> None:
        try:
            self.result_var, _scope = self.values()
        except (ValueError, json.JSONDecodeError) as exc:
            self.error.setText(str(exc))
            return
        self.accept()


class VariablesPanel(QWidget):
    #: (form id, handler) to open in the editor after binding a variable's changed event.
    handler_requested = Signal(str, str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.session: FormSession | None = None
        #: (scope, form id or "", name) -> last value the running app reported.
        self.live: dict[tuple[str, str, str], str] = {}
        #: Tests replace this to answer the dialog: (var or None, scope, fixed) -> (Variable, scope) or None.
        self.ask = self._ask_dialog

        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(list(COLUMNS))
        self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setStretchLastSection(True)
        self.table.itemDoubleClicked.connect(lambda _item: self.edit_selected())
        self.table.itemSelectionChanged.connect(self._sync_buttons)

        self.b_add = QPushButton("Add…")
        self.b_edit = QPushButton("Edit…")
        self.b_delete = QPushButton("Delete")
        self.b_handler = QPushButton("On change →")
        self.b_handler.setToolTip("Bind a Python handler on_<name>_changed to this variable and open it")
        self.b_add.clicked.connect(self.add_variable)
        self.b_edit.clicked.connect(self.edit_selected)
        self.b_delete.clicked.connect(self.delete_selected)
        self.b_handler.clicked.connect(self.handle_changes)
        self.hint = QLabel()
        bar = QHBoxLayout()
        for b in (self.b_add, self.b_edit, self.b_delete, self.b_handler):
            bar.addWidget(b)
        bar.addWidget(self.hint, 1)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.addLayout(bar)
        layout.addWidget(self.table)
        self.refresh()

    # ------------------------------------------------------------ session

    def set_session(self, session: FormSession | None) -> None:
        if self.session is session:
            return
        if self.session is not None:
            with contextlib.suppress(RuntimeError, TypeError):
                self.session.changed.disconnect(self.refresh)
        self.session = session
        if session is not None:
            session.changed.connect(self.refresh)
        self.refresh()

    def rows(self) -> list[tuple[str, Variable]]:
        """(scope, variable) for the current form's variables, then the app variables."""
        s = self.session
        if s is None:
            return []
        return [("form", v) for v in s.form.variables] + [("app", v) for v in s.project.folder.project.app_variables]

    def refresh(self) -> None:
        s = self.session
        selected = self.selected()
        rows = self.rows()
        self.table.setRowCount(len(rows))
        for r, (scope, var) in enumerate(rows):
            binding = s.form.var_events.get(var.name) if s else None
            value = self.live.get((scope, s.form_id if scope == "form" and s else "", var.name), "")
            cells = (
                var.name,
                var.type,
                scope,
                "yes" if var.tk else "no",
                format_default(var),
                binding.handler if binding and binding.handler else "",
                value,
            )
            for c, text in enumerate(cells):
                item = QTableWidgetItem(text)
                item.setData(Qt.ItemDataRole.UserRole, (scope, var.name))
                self.table.setItem(r, c, item)
        if s is None:
            self.hint.setText("No form open.")
        elif not rows:
            self.hint.setText("No variables yet. Variables bind to widgets (textvariable, variable) and can be traced.")
        else:
            self.hint.setText("")
        if selected is not None:
            self.select(*selected)
        self._sync_buttons()

    def _sync_buttons(self) -> None:
        has = self.session is not None
        sel = self.selected()
        self.b_add.setEnabled(has)
        for b in (self.b_edit, self.b_delete):
            b.setEnabled(sel is not None)
        var = self._variable(*sel) if sel else None
        self.b_handler.setEnabled(bool(var and var.tk))

    def selected(self) -> tuple[str, str] | None:
        items = self.table.selectedItems()
        if not items:
            return None
        return items[0].data(Qt.ItemDataRole.UserRole)

    def select(self, scope: str, name: str) -> bool:
        for r in range(self.table.rowCount()):
            item = self.table.item(r, 0)
            if item is not None and item.data(Qt.ItemDataRole.UserRole) == (scope, name):
                self.table.selectRow(r)
                return True
        return False

    def _variable(self, scope: str, name: str) -> Variable | None:
        for sc, var in self.rows():
            if sc == scope and var.name == name:
                return var
        return None

    # ------------------------------------------------------------ edits

    def _ask_dialog(self, var: Variable | None, scope: str, fixed: bool) -> tuple[Variable, str] | None:
        dialog = VariableDialog(var, scope, self, scope_fixed=fixed)
        if not dialog.exec() or dialog.result_var is None:
            return None
        return dialog.result_var, dialog.scope.currentText()

    def add_variable(self) -> bool:
        s = self.session
        if s is None:
            return False
        answer = self.ask(None, "form", False)
        if answer is None:
            return False
        var, scope = answer
        project = s.project.folder.project if scope == "app" else None
        ok = s.push(AddVariable(s.form, var, project=project))
        if ok:
            self.select(scope, var.name)
        return ok

    def edit_selected(self) -> bool:
        s = self.session
        sel = self.selected()
        if s is None or sel is None:
            return False
        scope, name = sel
        var = self._variable(scope, name)
        if var is None:
            return False
        answer = self.ask(var, scope, True)
        if answer is None:
            return False
        new, _scope = answer
        if new == var:
            return True
        project = s.project.folder.project if scope == "app" else None
        forms = [fs.form for fs in s.project.forms.values()]
        ok = s.push(SetVariable(s.form, name, new, project=project, forms=forms))
        if ok:
            self.select(scope, new.name)
        return ok

    def delete_selected(self) -> bool:
        s = self.session
        sel = self.selected()
        if s is None or sel is None:
            return False
        scope, name = sel
        project = s.project.folder.project if scope == "app" else None
        if name in s.form.var_events:
            s.stack.begin_macro(f"Delete variable {name}")
            ok = s.push(SetVarHandler(s.form, name, None)) and s.push(RemoveVariable(s.form, name, project=project))
            if ok:
                s.stack.end_macro()
            else:
                s.stack.abort_macro()
            return ok
        return s.push(RemoveVariable(s.form, name, project=project))

    def handle_changes(self) -> str | None:
        """Bind ``on_<name>_changed`` (or the existing handler) and ask to open it."""
        s = self.session
        sel = self.selected()
        if s is None or sel is None:
            return None
        _scope, name = sel
        binding = s.form.var_events.get(name)
        handler = binding.handler if binding and binding.handler else default_handler_name(name, "changed")
        if (binding is None or not binding.handler) and not s.push(SetVarHandler(s.form, name, handler)):
            return None
        self.handler_requested.emit(s.form_id, handler)
        return handler

    # ------------------------------------------------------------ live values

    def clear_live(self) -> None:
        self.live.clear()
        self.refresh()

    def on_var_changed(self, msg: dict) -> None:
        scope = str(msg.get("scope") or "form")
        form = str(msg.get("form") or "") if scope == "form" else ""
        self.live[(scope, form, str(msg.get("name")))] = str(msg.get("value"))
        s = self.session
        if s is None or (scope == "form" and form != s.form_id):
            return
        for r in range(self.table.rowCount()):
            item = self.table.item(r, 0)
            if item is not None and item.data(Qt.ItemDataRole.UserRole) == (scope, msg.get("name")):
                cell = self.table.item(r, len(COLUMNS) - 1)
                if cell is not None:
                    cell.setText(str(msg.get("value")))
