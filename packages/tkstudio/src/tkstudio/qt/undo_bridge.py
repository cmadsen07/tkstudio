"""Expose a :class:`tkstudio.model.commands.UndoStack` to Qt actions.

The model's stack stays the single source of truth; this bridge only creates
Undo/Redo ``QAction`` objects and keeps their enabled state, text and the
window's modified flag in sync with it.
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QAction, QKeySequence

from ..model.commands import UndoStack

__all__ = ["UndoBridge"]


class UndoBridge(QObject):
    changed = Signal()
    clean_changed = Signal(bool)

    def __init__(self, stack: UndoStack, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.stack = stack
        self._was_clean = stack.is_clean()
        self.undo_action = QAction("Undo", self)
        self.undo_action.setShortcut(QKeySequence.StandardKey.Undo)
        self.undo_action.triggered.connect(stack.undo)
        self.redo_action = QAction("Redo", self)
        self.redo_action.setShortcut(QKeySequence.StandardKey.Redo)
        self.redo_action.triggered.connect(stack.redo)
        self._unsubscribe: Callable[[], None] = stack.subscribe(lambda _s: self._sync())
        self._sync()

    def _sync(self) -> None:
        s = self.stack
        self.undo_action.setEnabled(s.can_undo())
        self.undo_action.setText(f"Undo {s.undo_text()}".strip())
        self.redo_action.setEnabled(s.can_redo())
        self.redo_action.setText(f"Redo {s.redo_text()}".strip())
        clean = s.is_clean()
        if clean != self._was_clean:
            self._was_clean = clean
            self.clean_changed.emit(clean)
        self.changed.emit()

    def detach(self) -> None:
        self._unsubscribe()
