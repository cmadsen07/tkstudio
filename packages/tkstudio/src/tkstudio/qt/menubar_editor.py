"""Menubar editor: a tree of menus and entries, committed to the form as one undo step."""

from __future__ import annotations

import copy

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLineEdit,
    QMenu,
    QPushButton,
    QSpinBox,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..model.form import Form
from ..model.menu import MenuItem

__all__ = ["MenubarEditor"]

ITEM_ROLE = Qt.ItemDataRole.UserRole
KIND_LABEL = {
    "cascade": "Menu",
    "command": "Command",
    "checkbutton": "Check",
    "radiobutton": "Radio",
    "separator": "Separator",
}


class MenubarEditor(QDialog):
    """Edits a copy of the form's menubar; :meth:`result_menubar` returns it when accepted."""

    def __init__(self, form: Form, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Menubar of {form.meta.class_name}")
        self.resize(640, 420)
        self.form = form
        self.menus: list[MenuItem] = copy.deepcopy(form.menubar)
        self._items: dict[int, MenuItem] = {}

        self.tree = QTreeWidget(self)
        self.tree.setHeaderLabels(["Label", "Kind", "Accelerator", "Handler"])
        self.tree.setColumnWidth(0, 180)
        self.tree.currentItemChanged.connect(lambda *_: self._load_fields())

        add_menu = QPushButton("Add menu")
        add_menu.clicked.connect(lambda: self.add("cascade", top=True))
        add_entry = QPushButton("Add entry ▾")
        entry_menu = QMenu(add_entry)
        for kind in ("command", "checkbutton", "radiobutton", "separator", "cascade"):
            act = entry_menu.addAction("Submenu" if kind == "cascade" else KIND_LABEL[kind])
            act.triggered.connect(lambda _c=False, kind=kind: self.add(kind))
        add_entry.setMenu(entry_menu)
        self.buttons: dict[str, QPushButton] = {"menu": add_menu, "entry": add_entry}
        controls = QHBoxLayout()
        controls.addWidget(add_menu)
        controls.addWidget(add_entry)
        for name, text, fn in (
            ("up", "Up", lambda: self.move(-1)),
            ("down", "Down", lambda: self.move(1)),
            ("delete", "Delete", self.delete),
        ):
            btn = QPushButton(text)
            btn.clicked.connect(fn)
            self.buttons[name] = btn
            controls.addWidget(btn)
        controls.addStretch(1)

        self.fields = QWidget(self)
        f = QFormLayout(self.fields)
        self.label = QLineEdit()
        self.accelerator = QLineEdit()
        self.accelerator.setPlaceholderText("Ctrl+O (display only; bind the key in Events)")
        self.underline = QSpinBox()
        self.underline.setRange(-1, 99)
        self.handler = QLineEdit()
        self.handler.setPlaceholderText("on_file_open")
        self.variable = QComboBox()
        self.variable.setEditable(True)
        self.variable.addItem("")
        self.variable.addItems([v.name for v in form.variables])
        self.value = QLineEdit()
        f.addRow("label", self.label)
        f.addRow("accelerator", self.accelerator)
        f.addRow("underline", self.underline)
        f.addRow("handler", self.handler)
        f.addRow("variable", self.variable)
        f.addRow("value", self.value)
        for w in (self.label, self.accelerator, self.handler, self.value):
            w.editingFinished.connect(self._store_fields)
        self.underline.valueChanged.connect(lambda _v: self._store_fields())
        self.variable.currentTextChanged.connect(lambda _t: self._store_fields())

        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self)
        box.accepted.connect(self._accept)
        box.rejected.connect(self.reject)
        top = QHBoxLayout()
        top.addWidget(self.tree, 3)
        top.addWidget(self.fields, 2)
        layout = QVBoxLayout(self)
        layout.addLayout(controls)
        layout.addLayout(top)
        layout.addWidget(box)
        self.rebuild()

    # ------------------------------------------------------------ model helpers

    def current(self) -> MenuItem | None:
        item = self.tree.currentItem()
        return self._items.get(id(item)) if item is not None else None

    def _container_of(self, target: MenuItem) -> list[MenuItem]:
        if any(m is target for m in self.menus):
            return self.menus
        for top in self.menus:
            for item, _ in top.walk():
                if any(c is target for c in item.children):
                    return item.children
        raise ValueError("item not found")

    def add(self, kind: str, *, top: bool = False) -> MenuItem:
        new = MenuItem(kind, "" if kind == "separator" else ("Menu" if kind == "cascade" else "Item"))
        cur = self.current()
        if top or cur is None:
            if kind != "cascade":
                if not self.menus:
                    self.menus.append(MenuItem("cascade", "File"))
                self.menus[-1].children.append(new)
            else:
                self.menus.append(new)
        elif cur.kind == "cascade":
            cur.children.append(new)
        else:
            siblings = self._container_of(cur)
            siblings.insert(siblings.index(cur) + 1, new)
        self.rebuild(select=new)
        return new

    def move(self, delta: int) -> None:
        cur = self.current()
        if cur is None:
            return
        siblings = self._container_of(cur)
        i = siblings.index(cur)
        j = i + delta
        if 0 <= j < len(siblings):
            siblings[i], siblings[j] = siblings[j], siblings[i]
            self.rebuild(select=cur)

    def delete(self) -> None:
        cur = self.current()
        if cur is None:
            return
        siblings = self._container_of(cur)
        i = siblings.index(cur)
        siblings.pop(i)
        nxt = siblings[min(i, len(siblings) - 1)] if siblings else None
        self.rebuild(select=nxt)

    # ------------------------------------------------------------ view

    def rebuild(self, select: MenuItem | None = None) -> None:
        with QSignalBlocker(self.tree):
            self.tree.clear()
            self._items = {}
            chosen = None

            def add(parent, item: MenuItem) -> None:
                nonlocal chosen
                label = "──────" if item.kind == "separator" else item.label
                row = QTreeWidgetItem(
                    parent, [label, KIND_LABEL.get(item.kind, item.kind), item.accelerator, item.handler or ""]
                )
                self._items[id(row)] = item
                if item is select:
                    chosen = row
                for child in item.children:
                    add(row, child)

            for top in self.menus:
                add(self.tree.invisibleRootItem(), top)
            self.tree.expandAll()
            if chosen is not None:
                self.tree.setCurrentItem(chosen)
        self._load_fields()

    def _load_fields(self) -> None:
        cur = self.current()
        self.fields.setEnabled(cur is not None)
        widgets = (self.label, self.accelerator, self.underline, self.handler, self.variable, self.value)
        for w in widgets:
            w.blockSignals(True)
        try:
            self.label.setText(cur.label if cur else "")
            self.accelerator.setText(cur.accelerator if cur else "")
            self.underline.setValue(cur.underline if cur else -1)
            self.handler.setText((cur.handler or "") if cur else "")
            self.variable.setCurrentText((cur.variable or "") if cur else "")
            self.value.setText("" if cur is None or cur.value is None else str(cur.value))
            kind = cur.kind if cur else ""
            self.label.setEnabled(kind != "separator")
            self.accelerator.setEnabled(kind in ("command", "checkbutton", "radiobutton"))
            self.handler.setEnabled(kind in ("command", "checkbutton", "radiobutton"))
            self.variable.setEnabled(kind in ("checkbutton", "radiobutton"))
            self.value.setEnabled(kind == "radiobutton")
        finally:
            for w in widgets:
                w.blockSignals(False)

    def _store_fields(self) -> None:
        cur = self.current()
        if cur is None:
            return
        if cur.kind != "separator":
            cur.label = self.label.text()
        cur.accelerator = self.accelerator.text().strip()
        cur.underline = self.underline.value()
        cur.handler = self.handler.text().strip() or None
        cur.variable = (
            self.variable.currentText().strip() or None if cur.kind in ("checkbutton", "radiobutton") else None
        )
        cur.value = (self.value.text() or None) if cur.kind == "radiobutton" else None
        item = self.tree.currentItem()
        with QSignalBlocker(self.tree):
            item.setText(0, "──────" if cur.kind == "separator" else cur.label)
            item.setText(2, cur.accelerator)
            item.setText(3, cur.handler or "")

    def _accept(self) -> None:
        self._store_fields()
        self.accept()

    def result_menubar(self) -> list[MenuItem]:
        return copy.deepcopy(self.menus)
