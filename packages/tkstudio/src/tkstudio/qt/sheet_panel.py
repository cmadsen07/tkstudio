"""Event sheet dock: rows of Trigger | Conditions | Actions, edited without code.

Every edit replaces the form's rows through one ``SetSheet`` command, so it
undoes like any other form change. Rows are checked with the same compiler
the app uses; a row that does not compile is marked and listed in Problems.
"""

from __future__ import annotations

import contextlib
import copy
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QAction, QColor, QFont
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from tkstudio_runtime.sheet.compiler import ACTIONS, compile_sheet

from ..codegen.events import form_scope
from ..codegen.project import form_classes
from ..model.commands import SetSheet
from ..model.sheet import new_row
from .session import FormSession

__all__ = [
    "ACTION_LABELS",
    "COLUMNS",
    "ActionDialog",
    "RowDialog",
    "SheetPanel",
    "describe_action",
    "describe_trigger",
]

COLUMNS = ("On", "Trigger", "Conditions", "Actions", "Comment")
ACTION_LABELS = {
    "var.set": "Set variable",
    "widget.set": "Set widget property",
    "widget.show": "Show widget",
    "widget.hide": "Hide widget",
    "widget.focus": "Focus widget",
    "list.append": "Append to list",
    "list.clear": "Clear list",
    "msg.show": "Show message",
    "msg.ask": "Ask yes/no",
    "call": "Call Python method",
    "form.open": "Open form",
    "form.close": "Close this form",
    "stop": "Stop (skip later rows and the handler)",
}
WIDGET_PROPS = ("text", "value", "checked", "enabled", "visible", "items", "state", "foreground", "background")
#: Condition shortcuts: label -> template ({w} widget name, {v} variable name).
SHORTCUTS = {
    "Checkbox checked": "@{w}.checked",
    "Entry empty": "@{w}.text.strip() == ''",
    "Compare variable": "${v} == ''",
    "Widget enabled": "@{w}.enabled",
}


def _widget_name(fs: FormSession, uid: Any) -> str:
    if isinstance(uid, str) and fs.form.contains(uid):
        return fs.form.find(uid).name
    return "(missing widget)"


def describe_trigger(fs: FormSession, trigger: Any) -> str:
    if not isinstance(trigger, dict):
        return "(no trigger)"
    kind = trigger.get("kind")
    if kind == "var.changed":
        return f"${trigger.get('var')} changed"
    if kind == "form":
        return f"Form {trigger.get('event')}"
    return f"{_widget_name(fs, trigger.get('uid'))} > {trigger.get('event')}"


def describe_action(fs: FormSession, action: dict[str, Any]) -> str:
    do = action.get("do", "?")
    w = _widget_name(fs, action.get("uid")) if "uid" in action else ""
    if do == "var.set":
        return f"${action.get('var')} = {action.get('value')}"
    if do == "widget.set":
        return f"@{w}.{action.get('prop')} = {action.get('value')}"
    if do in ("widget.show", "widget.hide", "widget.focus", "list.clear"):
        return f"{do.split('.')[1]} {w}"
    if do == "list.append":
        return f"append {action.get('value')} to {w}"
    if do == "msg.show":
        return f"{action.get('level', 'info')} message {action.get('message')}"
    if do == "msg.ask":
        return f"${action.get('var')} = ask {action.get('message')}"
    if do == "call":
        return f"self.{action.get('method')}()"
    if do == "form.open":
        into = action.get("into")
        return f"${into} = open form {action.get('form')}" if into else f"open form {action.get('form')}"
    if do == "form.close":
        result = action.get("result")
        return f"close this form with result {result}" if result else "close this form"
    return do


# ------------------------------------------------------------------ action dialog


class ActionDialog(QDialog):
    """Edit one action. The fields shown depend on its kind."""

    def __init__(self, fs: FormSession, action: dict[str, Any], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.fs = fs
        self.action = copy.deepcopy(action)
        do = self.action.get("do", "")
        self.setWindowTitle(ACTION_LABELS.get(do, do))
        exprs, names = ACTIONS.get(do, ((), ()))
        form = QFormLayout()
        self.fields: dict[str, Any] = {}
        variables = [v.name for v in fs.form.variables] + [
            v.name for v in fs.project.folder.project.app_variables if v.name not in {x.name for x in fs.form.variables}
        ]
        for key in names:
            if key == "uid":
                combo = QComboBox()
                for node in fs.form.widgets():
                    if node is not fs.form.root:
                        combo.addItem(f"{node.name} ({node.type})", node.uid)
                index = combo.findData(self.action.get("uid"))
                combo.setCurrentIndex(max(index, 0))
                self.fields[key] = combo
                form.addRow("Widget", combo)
            elif key == "prop":
                combo = QComboBox()
                combo.setEditable(True)
                combo.addItems(list(WIDGET_PROPS))
                combo.setCurrentText(str(self.action.get("prop") or "text"))
                self.fields[key] = combo
                form.addRow("Property", combo)
            elif key == "var":
                combo = QComboBox()
                combo.addItems(variables)
                combo.setCurrentText(str(self.action.get("var") or (variables[0] if variables else "")))
                self.fields[key] = combo
                form.addRow("Variable", combo)
            elif key == "level":
                combo = QComboBox()
                combo.addItems(["info", "warning", "error"])
                combo.setCurrentText(str(self.action.get("level") or "info"))
                self.fields[key] = combo
                form.addRow("Kind", combo)
            elif key == "method":
                edit = QLineEdit(str(self.action.get("method") or ""))
                edit.setPlaceholderText("a method of the logic class, for example refresh")
                self.fields[key] = edit
                form.addRow("Method", edit)
            elif key == "into":
                combo = QComboBox()
                combo.addItems(["", *variables])
                combo.setCurrentText(str(self.action.get("into") or ""))
                combo.setToolTip("A dialog's result goes into this variable (empty: ignore the result)")
                self.fields[key] = combo
                form.addRow("Result into", combo)
            elif key == "form":
                combo = QComboBox()
                combo.addItems([fid for fid in fs.project.forms if fid != fs.form_id])
                combo.setCurrentText(str(self.action.get("form") or ""))
                self.fields[key] = combo
                form.addRow("Form", combo)
        for key in exprs:
            edit = QLineEdit(str(self.action.get(key) if self.action.get(key) is not None else ""))
            edit.setPlaceholderText("expression, for example $count + 1, 'text' or @ent_name.text")
            self.fields[key] = edit
            form.addRow(key.capitalize(), edit)
        if not names and not exprs:
            form.addRow(QLabel("This action has no settings."))
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(buttons)

    def value(self) -> dict[str, Any]:
        out = {"do": self.action.get("do")}
        for key, editor in self.fields.items():
            if isinstance(editor, QComboBox):
                out[key] = editor.currentData() if key == "uid" else editor.currentText()
            else:
                out[key] = editor.text()
            if key in ("into", "result") and not out[key]:
                del out[key]  # optional
        return out


class ActionList(QWidget):
    """The actions (or else-actions) of a row: a list with Add, Edit, Remove, Up and Down."""

    def __init__(self, fs: FormSession, actions: list[dict[str, Any]], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.fs = fs
        self.actions = copy.deepcopy(actions)
        #: Tests replace this: (action) -> edited action or None.
        self.edit_action = self._edit_dialog
        self.list = QListWidget()
        self.list.itemDoubleClicked.connect(lambda _i: self.edit_current())
        add = QPushButton("Add ▾")
        menu = QMenu(add)
        for do, label in ACTION_LABELS.items():
            act = QAction(label, menu)
            act.triggered.connect(lambda _c=False, do=do: self.add(do))
            menu.addAction(act)
        add.setMenu(menu)
        bar = QHBoxLayout()
        bar.addWidget(add)
        for text, slot in (("Edit…", self.edit_current), ("Remove", self.remove), ("▲", self.up), ("▼", self.down)):
            b = QPushButton(text)
            b.clicked.connect(slot)
            bar.addWidget(b)
        bar.addStretch(1)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.list)
        layout.addLayout(bar)
        self.refresh()

    def refresh(self) -> None:
        row = self.list.currentRow()
        self.list.clear()
        for action in self.actions:
            self.list.addItem(QListWidgetItem(describe_action(self.fs, action)))
        if self.actions:
            self.list.setCurrentRow(min(max(row, 0), len(self.actions) - 1))

    def _edit_dialog(self, action: dict[str, Any]) -> dict[str, Any] | None:
        dialog = ActionDialog(self.fs, action, self)
        return dialog.value() if dialog.exec() else None

    def add(self, do: str) -> None:
        action: dict[str, Any] = {"do": do}
        exprs, names = ACTIONS.get(do, ((), ()))
        if exprs or names:
            edited = self.edit_action(action)
            if edited is None:
                return
            action = edited
        self.actions.append(action)
        self.refresh()
        self.list.setCurrentRow(len(self.actions) - 1)

    def edit_current(self) -> None:
        i = self.list.currentRow()
        if 0 <= i < len(self.actions):
            edited = self.edit_action(self.actions[i])
            if edited is not None:
                self.actions[i] = edited
                self.refresh()

    def remove(self) -> None:
        i = self.list.currentRow()
        if 0 <= i < len(self.actions):
            del self.actions[i]
            self.refresh()

    def _move(self, d: int) -> None:
        i = self.list.currentRow()
        j = i + d
        if 0 <= i < len(self.actions) and 0 <= j < len(self.actions):
            self.actions[i], self.actions[j] = self.actions[j], self.actions[i]
            self.refresh()
            self.list.setCurrentRow(j)

    def up(self) -> None:
        self._move(-1)

    def down(self) -> None:
        self._move(1)


# ------------------------------------------------------------------ row dialog


class RowDialog(QDialog):
    """Trigger, conditions (one expression per line), actions, else-actions and comment of a row."""

    def __init__(self, fs: FormSession, row: dict[str, Any], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.fs = fs
        self.row = copy.deepcopy(row)
        self.setWindowTitle(f"Event-sheet row {row.get('id')}")
        trigger = self.row.get("trigger") or {"kind": "form", "event": "opened"}

        self.kind = QComboBox()
        for label, kind in (("Widget event", "event"), ("Variable changed", "var.changed"), ("Form event", "form")):
            self.kind.addItem(label, kind)
        self.kind.setCurrentIndex(max(self.kind.findData(trigger.get("kind")), 0))
        self.widget = QComboBox()
        for node in fs.form.widgets():
            if node is not fs.form.root:
                self.widget.addItem(node.name, node.uid)
        self.widget.setCurrentIndex(max(self.widget.findData(trigger.get("uid")), 0))
        self.event = QComboBox()
        self.event.setEditable(True)
        self.var = QComboBox()
        self.var.addItems(
            [v.name for v in fs.form.variables if v.tk]
            + [v.name for v in fs.project.folder.project.app_variables if v.tk]
        )
        if trigger.get("kind") == "var.changed":
            self.var.setCurrentText(str(trigger.get("var") or ""))
        self.form_event = QComboBox()
        self.form_event.addItems(["opened", "closing"])
        if trigger.get("kind") == "form":
            self.form_event.setCurrentText(str(trigger.get("event") or "opened"))
        self.kind.currentIndexChanged.connect(self._sync_trigger)
        self.widget.currentIndexChanged.connect(self._fill_events)
        self._fill_events()
        if trigger.get("kind") == "event":
            self.event.setCurrentText(str(trigger.get("event") or ""))

        self.conditions = QPlainTextEdit(
            "\n".join(str(c.get("expr") if isinstance(c, dict) else c) for c in self.row.get("conditions") or [])
        )
        self.conditions.setPlaceholderText("One expression per line; all must be true. Empty: always run.")
        self.conditions.setMaximumHeight(80)
        self.shortcut = QComboBox()
        self.shortcut.addItem("Insert a condition…")
        self.shortcut.addItems(list(SHORTCUTS))
        self.shortcut.activated.connect(self._insert_shortcut)
        self.actions = ActionList(fs, self.row.get("actions") or [])
        self.otherwise = ActionList(fs, self.row.get("else") or [])
        self.comment = QLineEdit(str(self.row.get("comment") or ""))
        self.status = QLabel()
        self.status.setWordWrap(True)

        form = QFormLayout()
        trig = QHBoxLayout()
        for w in (self.kind, self.widget, self.event, self.var, self.form_event):
            trig.addWidget(w)
        form.addRow("Trigger", trig)
        cond = QVBoxLayout()
        cond.addWidget(self.conditions)
        cond.addWidget(self.shortcut)
        form.addRow("Conditions", cond)
        form.addRow("Actions", self.actions)
        form.addRow("Else (conditions false)", self.otherwise)
        form.addRow("Comment", self.comment)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self.status)
        layout.addWidget(buttons)
        self._sync_trigger()
        self.resize(720, 620)

    def _fill_events(self) -> None:
        uid = self.widget.currentData()
        current = self.event.currentText()
        self.event.clear()
        if isinstance(uid, str) and self.fs.form.contains(uid):
            self.event.addItems([ev.name for ev in self.fs.desc(uid).events])
        if current:
            self.event.setCurrentText(current)

    def _sync_trigger(self) -> None:
        kind = self.kind.currentData()
        self.widget.setVisible(kind == "event")
        self.event.setVisible(kind == "event")
        self.var.setVisible(kind == "var.changed")
        self.form_event.setVisible(kind == "form")

    def _insert_shortcut(self, index: int) -> None:
        if index <= 0:
            return
        label = self.shortcut.itemText(index)
        node = self.fs.form.find(self.widget.currentData()) if self.widget.currentData() else None
        text = SHORTCUTS[label].format(w=node.name if node else "widget", v=self.var.currentText() or "name")
        current = self.conditions.toPlainText().rstrip("\n")
        self.conditions.setPlainText(f"{current}\n{text}" if current else text)
        self.shortcut.setCurrentIndex(0)

    def value(self) -> dict[str, Any]:
        row = copy.deepcopy(self.row)
        kind = self.kind.currentData()
        if kind == "event":
            row["trigger"] = {"kind": "event", "uid": self.widget.currentData(), "event": self.event.currentText()}
        elif kind == "var.changed":
            row["trigger"] = {"kind": "var.changed", "var": self.var.currentText()}
        else:
            row["trigger"] = {"kind": "form", "event": self.form_event.currentText()}
        row["conditions"] = [
            {"expr": line.strip()} for line in self.conditions.toPlainText().splitlines() if line.strip()
        ]
        row["actions"] = copy.deepcopy(self.actions.actions)
        if self.otherwise.actions:
            row["else"] = copy.deepcopy(self.otherwise.actions)
        else:
            row.pop("else", None)
        row["comment"] = self.comment.text()
        return row

    def problems(self) -> list[str]:
        row = dict(self.value(), enabled=True)
        compiled = compile_sheet(
            [row], form_scope(self.fs.project.folder.project, self.fs.form, form_classes(self.fs.project.folder))
        )
        return [p.message for p in compiled.problems]

    def _accept(self) -> None:
        problems = self.problems()
        if problems and self.status.property("warned") != problems:
            self.status.setText("This row has a problem (OK again to keep it anyway): " + "; ".join(problems))
            self.status.setStyleSheet("color: #b00020")
            self.status.setProperty("warned", problems)
            return
        self.accept()


# ------------------------------------------------------------------ panel


class SheetPanel(QWidget):
    #: (form id, row id) to convert into a Python handler.
    convert_requested = Signal(str, str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.session: FormSession | None = None
        #: Tests replace this: (row) -> edited row or None.
        self.edit_row = self._edit_dialog
        self.bad_rows: dict[str, str] = {}

        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(list(COLUMNS))
        self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setWordWrap(True)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        for c in (1, 2, 3):
            header.setSectionResizeMode(c, QHeaderView.ResizeMode.Interactive)
        header.setStretchLastSection(True)
        self.table.setColumnWidth(1, 200)
        self.table.setColumnWidth(2, 220)
        self.table.setColumnWidth(3, 360)
        self.table.itemDoubleClicked.connect(lambda _i: self.edit_selected())
        self.table.itemSelectionChanged.connect(self._sync_buttons)

        self.b_add = QPushButton("Add row…")
        self.b_group = QPushButton("Add group")
        self.b_edit = QPushButton("Edit…")
        self.b_delete = QPushButton("Delete")
        self.b_up = QPushButton("▲")
        self.b_down = QPushButton("▼")
        self.b_toggle = QPushButton("Enable/disable")
        self.b_python = QPushButton("To Python")
        self.b_python.setToolTip("Turn the row into a Python handler with the same code; the row is disabled")
        self.b_add.clicked.connect(lambda: self.add_row())
        self.b_group.clicked.connect(self.add_group)
        self.b_edit.clicked.connect(self.edit_selected)
        self.b_delete.clicked.connect(self.delete_selected)
        self.b_up.clicked.connect(lambda: self.move_selected(-1))
        self.b_down.clicked.connect(lambda: self.move_selected(1))
        self.b_toggle.clicked.connect(self.toggle_selected)
        self.b_python.clicked.connect(self._convert)
        self.hint = QLabel()
        bar = QHBoxLayout()
        for b in (
            self.b_add,
            self.b_group,
            self.b_edit,
            self.b_delete,
            self.b_up,
            self.b_down,
            self.b_toggle,
            self.b_python,
        ):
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

    @property
    def rows(self) -> list[dict[str, Any]]:
        return self.session.form.sheet if self.session is not None else []

    def refresh(self) -> None:
        s = self.session
        selected = self.selected_id()
        rows = self.rows
        self.bad_rows = {}
        if s is not None:
            compiled = compile_sheet(rows, form_scope(s.project.folder.project, s.form, form_classes(s.project.folder)))
            self.bad_rows = {p.row: p.message for p in compiled.problems}
        self.table.clearSpans()
        self.table.setRowCount(len(rows))
        bold = QFont()
        bold.setBold(True)
        for r, row in enumerate(rows):
            rid = row.get("id")
            if row.get("kind") == "group":
                item = QTableWidgetItem("▸ " + str(row.get("comment") or "Group"))
                item.setFont(bold)
                item.setData(Qt.ItemDataRole.UserRole, rid)
                item.setBackground(QColor("#e8eef7"))
                self.table.setItem(r, 0, item)
                for c in range(1, len(COLUMNS)):
                    self.table.setItem(r, c, QTableWidgetItem(""))
                self.table.setSpan(r, 0, 1, len(COLUMNS))
                continue
            assert s is not None
            actions = [describe_action(s, a) for a in row.get("actions") or []]
            if row.get("else"):
                actions.append("else: " + "; ".join(describe_action(s, a) for a in row["else"]))
            cells = (
                "✔" if row.get("enabled", True) else "—",
                describe_trigger(s, row.get("trigger")),
                "\n".join(str(c.get("expr") if isinstance(c, dict) else c) for c in row.get("conditions") or [])
                or "(always)",
                "\n".join(actions) or "(no actions)",
                str(row.get("comment") or ""),
            )
            for c, text in enumerate(cells):
                item = QTableWidgetItem(text)
                item.setData(Qt.ItemDataRole.UserRole, rid)
                if not row.get("enabled", True):
                    item.setForeground(QColor("#8a8a8a"))
                if rid in self.bad_rows:
                    item.setForeground(QColor("#b00020"))
                    item.setToolTip(self.bad_rows[rid])
                self.table.setItem(r, c, item)
        self.table.resizeRowsToContents()
        if s is None:
            self.hint.setText("No form open.")
        elif not rows:
            self.hint.setText("No rows yet. A row runs actions when its trigger fires and its conditions hold.")
        elif self.bad_rows:
            self.hint.setText(f"{len(self.bad_rows)} row(s) have problems (red); they are skipped when the app runs.")
        else:
            self.hint.setText("")
        if selected is not None:
            self.select(selected)
        self._sync_buttons()

    def _sync_buttons(self) -> None:
        has = self.session is not None
        rid = self.selected_id()
        row = self._row(rid) if rid else None
        self.b_add.setEnabled(has)
        self.b_group.setEnabled(has)
        for b in (self.b_edit, self.b_delete, self.b_up, self.b_down, self.b_toggle):
            b.setEnabled(row is not None)
        self.b_python.setEnabled(row is not None and row.get("kind") != "group")

    def selected_id(self) -> str | None:
        items = self.table.selectedItems()
        return items[0].data(Qt.ItemDataRole.UserRole) if items else None

    def select(self, row_id: str) -> bool:
        for r in range(self.table.rowCount()):
            item = self.table.item(r, 0)
            if item is not None and item.data(Qt.ItemDataRole.UserRole) == row_id:
                self.table.selectRow(r)
                return True
        return False

    def _row(self, row_id: str | None) -> dict[str, Any] | None:
        return next((r for r in self.rows if r.get("id") == row_id), None)

    # ------------------------------------------------------------ edits

    def _push(self, rows: list[dict[str, Any]], text: str) -> bool:
        s = self.session
        return s is not None and s.push(SetSheet(s.form, rows, text))

    def _edit_dialog(self, row: dict[str, Any]) -> dict[str, Any] | None:
        assert self.session is not None
        dialog = RowDialog(self.session, row, self)
        return dialog.value() if dialog.exec() else None

    def add_row(self, trigger: dict[str, Any] | None = None) -> str | None:
        """Add a row (after the selected one), editing it first. Returns its id."""
        if self.session is None:
            return None
        row = self.edit_row(new_row(trigger))
        if row is None:
            return None
        rows = copy.deepcopy(self.rows)
        sel = self.selected_id()
        index = next((i + 1 for i, r in enumerate(rows) if r.get("id") == sel), len(rows))
        rows.insert(index, row)
        if not self._push(rows, "Add event-sheet row"):
            return None
        self.select(row["id"])
        return row["id"]

    def add_group(self) -> str | None:
        if self.session is None:
            return None
        row = new_row(kind="group", comment="Group")
        rows = copy.deepcopy(self.rows)
        rows.append(row)
        self._push(rows, "Add event-sheet group")
        self.select(row["id"])
        return row["id"]

    def edit_selected(self) -> bool:
        rid = self.selected_id()
        row = self._row(rid)
        if row is None:
            return False
        if row.get("kind") == "group":
            return False
        edited = self.edit_row(row)
        if edited is None or edited == row:
            return False
        rows = [edited if r.get("id") == rid else copy.deepcopy(r) for r in self.rows]
        ok = self._push(rows, "Edit event-sheet row")
        self.select(str(rid))
        return ok

    def rename_group(self, row_id: str, text: str) -> bool:
        rows = copy.deepcopy(self.rows)
        for r in rows:
            if r.get("id") == row_id and r.get("kind") == "group":
                r["comment"] = text
                return self._push(rows, "Rename event-sheet group")
        return False

    def delete_selected(self) -> bool:
        rid = self.selected_id()
        if rid is None:
            return False
        return self._push([copy.deepcopy(r) for r in self.rows if r.get("id") != rid], "Delete event-sheet row")

    def move_selected(self, delta: int) -> bool:
        rid = self.selected_id()
        rows = copy.deepcopy(self.rows)
        i = next((k for k, r in enumerate(rows) if r.get("id") == rid), -1)
        j = i + delta
        if i < 0 or not 0 <= j < len(rows):
            return False
        rows[i], rows[j] = rows[j], rows[i]
        ok = self._push(rows, "Move event-sheet row")
        self.select(str(rid))
        return ok

    def toggle_selected(self) -> bool:
        rid = self.selected_id()
        rows = copy.deepcopy(self.rows)
        for r in rows:
            if r.get("id") == rid:
                r["enabled"] = not r.get("enabled", True)
                ok = self._push(rows, "Enable event-sheet row" if r["enabled"] else "Disable event-sheet row")
                self.select(str(rid))
                return ok
        return False

    def rows_for(self, name: str, event: str) -> list[str]:
        """Ids of enabled rows whose trigger is ``(widget name or $var, event)``."""
        s = self.session
        if s is None:
            return []
        out = []
        for row in self.rows:
            trigger = row.get("trigger") or {}
            if row.get("kind") == "group" or not row.get("enabled", True):
                continue
            kind = trigger.get("kind")
            key = None
            if kind == "event":
                key = (_widget_name(s, trigger.get("uid")), trigger.get("event"))
            elif kind == "form":
                key = (s.form.root.name, trigger.get("event"))
            elif kind == "var.changed":
                key = (f"${trigger.get('var')}", "changed")
            if key == (name, event):
                out.append(str(row.get("id")))
        return out

    def _convert(self) -> None:
        rid = self.selected_id()
        if self.session is not None and rid:
            self.convert_requested.emit(self.session.form_id, rid)
