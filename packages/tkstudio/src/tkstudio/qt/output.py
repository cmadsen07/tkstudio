"""Output panel: the dev run's stdout and stderr, with clickable ``file:line`` links."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFontDatabase, QMouseEvent, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import QPlainTextEdit, QWidget

from ..runner import find_location

__all__ = ["OutputPanel"]

MAX_BLOCKS = 5000


class OutputPanel(QPlainTextEdit):
    #: (absolute path, line) of a location the user clicked.
    location_activated = Signal(str, int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setReadOnly(True)
        self.setMaximumBlockCount(MAX_BLOCKS)
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.viewport().setMouseTracking(True)
        self.root: Path | None = None
        self._formats = {
            "stdout": QTextCharFormat(),
            "stderr": self._format("#c62828"),
            "info": self._format("#607d8b"),
        }
        self._link = self._format("#1565c0")
        self._link.setFontUnderline(True)

    @staticmethod
    def _format(color: str) -> QTextCharFormat:
        fmt = QTextCharFormat()
        fmt.setForeground(QColor(color))
        return fmt

    def append_text(self, text: str, stream: str = "stdout") -> None:
        """Append output; lines that name an existing file:line are shown as links."""
        bar = self.verticalScrollBar()
        at_end = bar.value() >= bar.maximum() - 2
        cursor = QTextCursor(self.document())
        cursor.movePosition(QTextCursor.MoveOperation.End)
        base = self._formats.get(stream, self._formats["stdout"])
        for part in text.splitlines(keepends=True):
            fmt = self._link if find_location(part, self.root) else base
            cursor.insertText(part, fmt)
        if at_end:
            bar.setValue(bar.maximum())

    def location_at(self, pos) -> tuple[Path, int] | None:
        block = self.cursorForPosition(pos).block()
        return find_location(block.text(), self.root)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        shape = (
            Qt.CursorShape.PointingHandCursor
            if self.location_at(event.position().toPoint())
            else Qt.CursorShape.IBeamCursor
        )
        self.viewport().setCursor(shape)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        super().mouseReleaseEvent(event)
        if event.button() != Qt.MouseButton.LeftButton or self.textCursor().hasSelection():
            return
        loc = self.location_at(event.position().toPoint())
        if loc is not None:
            self.location_activated.emit(str(loc[0]), loc[1])
