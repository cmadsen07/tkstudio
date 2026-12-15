"""Object tree: the form's widget hierarchy. Drag to re-parent or reorder, F2 to rename."""

from __future__ import annotations

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtGui import QDropEvent, QKeyEvent
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QTreeWidget, QTreeWidgetItem, QWidget

from ..design import ops
from ..model.commands import RenameWidget
from .session import FormSession

__all__ = ["ObjectTree"]

UID_ROLE = Qt.ItemDataRole.UserRole


class ObjectTree(QTreeWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.session: FormSession | None = None
        self._items: dict[str, QTreeWidgetItem] = {}
        self._syncing = False
        self.setColumnCount(2)
        self.setHeaderLabels(["Name", "Type"])
        self.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.setEditTriggers(
            QAbstractItemView.EditTrigger.EditKeyPressed | QAbstractItemView.EditTrigger.SelectedClicked
        )
        self.itemSelectionChanged.connect(self._on_tree_selection)
        self.itemChanged.connect(self._on_item_changed)

    def set_session(self, session: FormSession | None) -> None:
        if self.session is not None:
            self.session.changed.disconnect(self.rebuild)
            self.session.selection_changed.disconnect(self.sync_selection)
        self.session = session
        if session is not None:
            session.changed.connect(self.rebuild)
            session.selection_changed.connect(self.sync_selection)
        self.rebuild()

    def item_for(self, uid: str) -> QTreeWidgetItem | None:
        return self._items.get(uid)

    def rebuild(self) -> None:
        collapsed = {uid for uid, item in self._items.items() if not item.isExpanded()}
        self._syncing = True
        blocker = QSignalBlocker(self)
        self.clear()
        self._items = {}
        if self.session is not None:
            form = self.session.form
            for node, parent, _ in form.walk():
                parent_item = self._items[parent.uid] if parent is not None else self.invisibleRootItem()
                desc = self.session.registry.get(node.type)
                label = node.name
                page = node.props.get("page") if isinstance(node.props.get("page"), dict) else None
                if page and page.get("text"):
                    label = f"{node.name}  [{page['text']}]"
                item = QTreeWidgetItem(
                    parent_item,
                    [label, desc.display if parent is not None else f"{form.meta.class_name} ({desc.display})"],
                )
                item.setData(0, UID_ROLE, node.uid)
                flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
                if parent is not None:
                    flags |= Qt.ItemFlag.ItemIsEditable | Qt.ItemFlag.ItemIsDragEnabled
                if node.grid_def is not None and not desc.has_pages:
                    flags |= Qt.ItemFlag.ItemIsDropEnabled
                item.setFlags(flags)
                item.setToolTip(0, f"{node.type}  uid {node.uid}")
                self._items[node.uid] = item
            for uid, item in self._items.items():
                item.setExpanded(uid not in collapsed)
        del blocker
        self._syncing = False
        self.sync_selection()

    def sync_selection(self) -> None:
        if self.session is None:
            return
        self._syncing = True
        blocker = QSignalBlocker(self)
        self.clearSelection()
        for uid in self.session.selection:
            item = self._items.get(uid)
            if item is not None:
                item.setSelected(True)
                self.scrollToItem(item)
        primary = self._items.get(self.session.primary or "")
        if primary is not None:
            self.setCurrentItem(primary, 0, self.selectionModel().SelectionFlag.NoUpdate)
        del blocker
        self._syncing = False

    def _on_tree_selection(self) -> None:
        if self._syncing or self.session is None:
            return
        uids = [item.data(0, UID_ROLE) for item in self.selectedItems()]
        current = self.currentItem()
        if current is not None and current.isSelected():
            cu = current.data(0, UID_ROLE)
            uids = [u for u in uids if u != cu] + [cu]
        self.session.select(uids)

    def _on_item_changed(self, item: QTreeWidgetItem, column: int) -> None:
        if self._syncing or self.session is None or column != 0:
            return
        uid = item.data(0, UID_ROLE)
        node = self.session.form.find(uid)
        new = item.text(0).split("  [")[0].strip()
        if new != node.name and not self.session.push(RenameWidget(self.session.form, uid, new)):
            self.rebuild()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if (
            event.key() == Qt.Key.Key_Delete
            and self.session is not None
            and self.state() != QAbstractItemView.State.EditingState
        ):
            self.session.delete_selection()
            return
        super().keyPressEvent(event)

    def edit_name(self, uid: str) -> None:
        item = self._items.get(uid)
        if item is not None and item.flags() & Qt.ItemFlag.ItemIsEditable:
            with QSignalBlocker(self):
                item.setText(0, self.session.form.find(uid).name if self.session else item.text(0))
            self.editItem(item, 0)

    # ------------------------------------------------------------ drag and drop

    def dropEvent(self, event: QDropEvent) -> None:
        if self.session is None:
            return
        dragged = [item.data(0, UID_ROLE) for item in self.selectedItems()]
        target = self.itemAt(event.position().toPoint())
        event.setDropAction(Qt.DropAction.IgnoreAction)
        event.accept()
        if target is None or not dragged:
            return
        self.drop_onto(dragged[-1], target.data(0, UID_ROLE), self.dropIndicatorPosition())

    def drop_onto(self, uid: str, target_uid: str, where: QAbstractItemView.DropIndicatorPosition) -> None:
        """Re-parent (onto a container) or reorder (above/below a sibling). Used by tests too."""
        assert self.session is not None
        s = self.session
        form = s.form
        if where == QAbstractItemView.DropIndicatorPosition.OnItem:
            s.run(ops.reparent, s.stack, form, s.registry, uid, target_uid)
            return
        parent = form.parent_of(target_uid)
        if parent is None:
            return
        siblings = parent.children
        index = [c.uid for c in siblings].index(target_uid)
        if where == QAbstractItemView.DropIndicatorPosition.BelowItem:
            index += 1
        current_parent = form.parent_of(uid)
        if current_parent is not None and current_parent.uid == parent.uid:
            current = [c.uid for c in siblings].index(uid)
            if current < index:
                index -= 1
            s.run(ops.reorder, s.stack, form, uid, index)
        else:
            s.run(ops.reparent, s.stack, form, s.registry, uid, parent.uid, index)
