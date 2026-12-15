"""The widget palette: a searchable list grouped as tk, ttk, Plot and Custom."""

from __future__ import annotations

from PySide6.QtCore import QMimeData, Qt, Signal
from PySide6.QtGui import QDrag
from PySide6.QtWidgets import QLineEdit, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget

from ..widgets.descriptor import CATEGORIES, WidgetRegistry
from .canvas import WIDGET_MIME

__all__ = ["MENUBAR_TYPE", "Palette"]

#: Palette pseudo-type that opens the menubar editor instead of adding a widget.
MENUBAR_TYPE = "@menubar"
TYPE_ROLE = Qt.ItemDataRole.UserRole


class _Tree(QTreeWidget):
    def startDrag(self, actions) -> None:
        item = self.currentItem()
        type_id = item.data(0, TYPE_ROLE) if item else None
        if not type_id or type_id == MENUBAR_TYPE:
            return
        mime = QMimeData()
        mime.setData(WIDGET_MIME, type_id.encode())
        mime.setText(type_id)
        drag = QDrag(self)
        drag.setMimeData(mime)
        drag.exec(Qt.DropAction.CopyAction)


class Palette(QWidget):
    #: A palette entry was activated (double-click or Enter): add it to the selection's container.
    activated = Signal(str)

    def __init__(self, registry: WidgetRegistry, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.registry = registry
        self.search = QLineEdit(self)
        self.search.setPlaceholderText("Search widgets")
        self.search.setClearButtonEnabled(True)
        self.tree = _Tree(self)
        self.tree.setHeaderHidden(True)
        self.tree.setDragEnabled(True)
        self.tree.setRootIsDecorated(True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(2, 2, 2, 2)
        layout.addWidget(self.search)
        layout.addWidget(self.tree)
        self.search.textChanged.connect(self.populate)
        self.tree.itemActivated.connect(self._on_activated)
        self.populate()

    def populate(self, text: str = "") -> None:
        self.tree.clear()
        matches = {d.type_id for d in self.registry.search(text)}
        needle = text.strip().lower()
        for category in CATEGORIES:
            descs = [d for d in self.registry.by_category().get(category, []) if d.type_id in matches]
            extra = category == "tk" and (not needle or needle in "menubar menu")
            if not descs and not extra and needle:
                continue
            group = QTreeWidgetItem(self.tree, [category])
            group.setFlags(Qt.ItemFlag.ItemIsEnabled)
            font = group.font(0)
            font.setBold(True)
            group.setFont(0, font)
            for desc in sorted(descs, key=lambda d: d.display):
                item = QTreeWidgetItem(group, [desc.display])
                item.setData(0, TYPE_ROLE, desc.type_id)
                item.setToolTip(0, f"{desc.type_id}\n{desc.cls}" + (f"\n{desc.doc}" if desc.doc else ""))
            if extra:
                item = QTreeWidgetItem(group, ["Menubar"])
                item.setData(0, TYPE_ROLE, MENUBAR_TYPE)
                item.setToolTip(0, "The form's menu bar, edited in its own tree editor")
            if not group.childCount():
                empty = QTreeWidgetItem(group, ["(none yet)"])
                empty.setFlags(Qt.ItemFlag.NoItemFlags)
            group.setExpanded(category in ("ttk", "tk") or bool(needle))

    def type_ids(self) -> list[str]:
        out = []
        for i in range(self.tree.topLevelItemCount()):
            group = self.tree.topLevelItem(i)
            for j in range(group.childCount()):
                type_id = group.child(j).data(0, TYPE_ROLE)
                if type_id:
                    out.append(type_id)
        return out

    def _on_activated(self, item: QTreeWidgetItem, _column: int) -> None:
        type_id = item.data(0, TYPE_ROLE)
        if type_id:
            self.activated.emit(type_id)
