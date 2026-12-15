"""Built-in code editor: QPlainTextEdit with Pygments highlighting, line numbers and go-to-handler.

One :class:`CodePane` per open file, shown as a tab next to the form tabs. A
file watcher reloads external edits; when the buffer also has unsaved edits a
banner asks whether to reload or keep the buffer, instead of a modal dialog.
"""

from __future__ import annotations

import ast
from pathlib import Path

from pygments import lex
from pygments.lexers import PythonLexer
from pygments.token import Comment, Keyword, Name, Number, Operator, String, Token
from PySide6.QtCore import QEvent, QFileSystemWatcher, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontDatabase,
    QKeySequence,
    QPainter,
    QPaintEvent,
    QResizeEvent,
    QSyntaxHighlighter,
    QTextCharFormat,
    QTextCursor,
    QTextDocument,
)
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..model.io import atomic_write_text

__all__ = ["CodeEditor", "CodePane", "PythonHighlighter"]


def _fmt(color: str, *, bold: bool = False, italic: bool = False) -> QTextCharFormat:
    f = QTextCharFormat()
    f.setForeground(QColor(color))
    if bold:
        f.setFontWeight(QFont.Weight.Bold)
    if italic:
        f.setFontItalic(True)
    return f


#: Token type -> format, most specific first.
_STYLES = [
    (String.Doc, _fmt("#5a8a3a", italic=True)),
    (String, _fmt("#a31515")),
    (Comment, _fmt("#6a737d", italic=True)),
    (Keyword.Constant, _fmt("#0000c0", bold=True)),
    (Keyword, _fmt("#0000c0", bold=True)),
    (Name.Builtin.Pseudo, _fmt("#7b3fa0")),
    (Name.Builtin, _fmt("#7b3fa0")),
    (Name.Function, _fmt("#795e26", bold=True)),
    (Name.Class, _fmt("#267f99", bold=True)),
    (Name.Decorator, _fmt("#af5f00")),
    (Number, _fmt("#098658")),
    (Operator.Word, _fmt("#0000c0", bold=True)),
]


def _format_for(token) -> QTextCharFormat | None:
    for ttype, fmt in _STYLES:
        if token in ttype:
            return fmt
    return None


class PythonHighlighter(QSyntaxHighlighter):
    """Highlights with Pygments' Python lexer.

    The whole document is lexed (debounced), so multi-line strings are right;
    ``highlightBlock`` only applies the stored ranges for its block.
    """

    def __init__(self, document: QTextDocument) -> None:
        super().__init__(document)
        self._ranges: dict[int, list[tuple[int, int, QTextCharFormat]]] = {}
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(120)
        self._timer.timeout.connect(self.relex)
        self._busy = False
        document.contentsChanged.connect(self._schedule)
        self.relex()

    def _schedule(self) -> None:
        if not self._busy:
            self._timer.start()

    def relex(self) -> None:
        doc = self.document()
        if doc is None:
            return
        text = doc.toPlainText()
        ranges: dict[int, list[tuple[int, int, QTextCharFormat]]] = {}
        line = col = 0
        for ttype, value in lex(text, PythonLexer(stripnl=False, ensurenl=False)):
            fmt = _format_for(ttype) if ttype is not Token.Text else None
            parts = value.split("\n")
            for i, part in enumerate(parts):
                if i:
                    line += 1
                    col = 0
                if fmt is not None and part:
                    ranges.setdefault(line, []).append((col, len(part), fmt))
                col += len(part)
        self._ranges = ranges
        self._busy = True
        try:
            self.rehighlight()
        finally:
            self._busy = False

    def highlightBlock(self, _text: str) -> None:
        for start, length, fmt in self._ranges.get(self.currentBlock().blockNumber(), ()):
            self.setFormat(start, length, fmt)


class _LineNumbers(QWidget):
    def __init__(self, editor: CodeEditor) -> None:
        super().__init__(editor)
        self.editor = editor

    def sizeHint(self) -> QSize:
        return QSize(self.editor.line_number_width(), 0)

    def paintEvent(self, event: QPaintEvent) -> None:
        self.editor.paint_line_numbers(event)


class CodeEditor(QPlainTextEdit):
    """A plain-text Python editor with line numbers and 4-space indentation."""

    #: Ctrl+S while the editor has focus. The editor claims the key before the
    #: window's Save action sees it; two active Ctrl+S shortcuts would be ambiguous
    #: and Qt would then run neither.
    save_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        font = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        self.setFont(font)
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.setTabStopDistance(self.fontMetrics().horizontalAdvance(" ") * 4)
        self.numbers = _LineNumbers(self)
        self.highlighter = PythonHighlighter(self.document())
        self.blockCountChanged.connect(self._update_margin)
        self.updateRequest.connect(self._update_numbers)
        self._update_margin()

    def line_number_width(self) -> int:
        digits = max(3, len(str(self.blockCount())))
        return 10 + self.fontMetrics().horizontalAdvance("9") * digits

    def _update_margin(self, _count: int = 0) -> None:
        self.setViewportMargins(self.line_number_width(), 0, 0, 0)

    def _update_numbers(self, rect: QRect, dy: int) -> None:
        if dy:
            self.numbers.scroll(0, dy)
        else:
            self.numbers.update(0, rect.y(), self.numbers.width(), rect.height())

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        cr = self.contentsRect()
        self.numbers.setGeometry(QRect(cr.left(), cr.top(), self.line_number_width(), cr.height()))

    def paint_line_numbers(self, event: QPaintEvent) -> None:
        painter = QPainter(self.numbers)
        painter.fillRect(event.rect(), QColor("#f3f3f3"))
        block = self.firstVisibleBlock()
        number = block.blockNumber()
        top = round(self.blockBoundingGeometry(block).translated(self.contentOffset()).top())
        bottom = top + round(self.blockBoundingRect(block).height())
        current = self.textCursor().blockNumber()
        while block.isValid() and top <= event.rect().bottom():
            if block.isVisible() and bottom >= event.rect().top():
                painter.setPen(QColor("#202020") if number == current else QColor("#9a9a9a"))
                painter.drawText(
                    0,
                    top,
                    self.numbers.width() - 5,
                    self.fontMetrics().height(),
                    Qt.AlignmentFlag.AlignRight,
                    str(number + 1),
                )
            block = block.next()
            top = bottom
            bottom = top + round(self.blockBoundingRect(block).height())
            number += 1
        painter.end()

    def event(self, event) -> bool:
        if event.type() == QEvent.Type.ShortcutOverride and event.matches(QKeySequence.StandardKey.Save):
            event.accept()
            return True
        return super().event(event)

    def keyPressEvent(self, event) -> None:
        if event.matches(QKeySequence.StandardKey.Save):
            self.save_requested.emit()
            return
        if event.key() == Qt.Key.Key_Tab and not event.modifiers():
            self.insertPlainText("    ")
            return
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not event.modifiers():
            # Keep the current indentation, one level deeper after a colon.
            line = self.textCursor().block().text()[: self.textCursor().positionInBlock()]
            indent = line[: len(line) - len(line.lstrip(" "))]
            if line.rstrip().endswith(":"):
                indent += "    "
            super().keyPressEvent(event)
            self.insertPlainText(indent)
            return
        super().keyPressEvent(event)

    def goto_line(self, line: int, column: int = 0) -> None:
        block = self.document().findBlockByNumber(max(line, 1) - 1)
        if not block.isValid():
            block = self.document().lastBlock()
        cursor = QTextCursor(block)
        cursor.movePosition(QTextCursor.MoveOperation.Right, QTextCursor.MoveMode.MoveAnchor, column)
        self.setTextCursor(cursor)
        self.centerCursor()
        self.setFocus()

    def current_line(self) -> int:
        return self.textCursor().blockNumber() + 1


class CodePane(QWidget):
    """One open file: banner, toolbar (handler list, save, VS Code) and the editor."""

    #: The pane's modified state or text changed.
    changed = Signal()
    #: Ask the window to open this file in VS Code at the given line.
    vscode_requested = Signal(str, int)
    #: A status message for the window.
    status = Signal(str)
    #: The file was written to disk.
    saved = Signal()

    def __init__(self, path: Path, class_name: str | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.path = Path(path)
        self.class_name = class_name
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.banner = QFrame()
        self.banner.setStyleSheet("background:#fff4ce;")
        banner_layout = QHBoxLayout(self.banner)
        banner_layout.setContentsMargins(8, 4, 8, 4)
        self.banner_text = QLabel("This file changed on disk, and the editor has unsaved changes.")
        self.reload_button = QPushButton("Reload from disk")
        self.keep_button = QPushButton("Keep my version")
        banner_layout.addWidget(self.banner_text, 1)
        banner_layout.addWidget(self.reload_button)
        banner_layout.addWidget(self.keep_button)
        self.banner.hide()
        self.reload_button.clicked.connect(self.reload)
        self.keep_button.clicked.connect(self.banner.hide)

        bar = QHBoxLayout()
        bar.setContentsMargins(6, 3, 6, 3)
        self.path_label = QLabel(str(self.path))
        self.path_label.setStyleSheet("color: gray;")
        self.handlers = QComboBox()
        self.handlers.setMinimumContentsLength(24)
        self.handlers.setToolTip("Go to handler")
        self.handlers.activated.connect(self._goto_selected_handler)
        self.save_button = QPushButton("Save")
        self.save_button.clicked.connect(self.save)
        self.vscode_button = QPushButton("Open in VS Code")
        self.vscode_button.clicked.connect(
            lambda: self.vscode_requested.emit(str(self.path), self.editor.current_line())
        )
        bar.addWidget(self.path_label, 1)
        bar.addWidget(QLabel("Go to:"))
        bar.addWidget(self.handlers)
        bar.addWidget(self.save_button)
        bar.addWidget(self.vscode_button)

        self.editor = CodeEditor()
        layout.addWidget(self.banner)
        layout.addLayout(bar)
        layout.addWidget(self.editor, 1)

        self.editor.save_requested.connect(self.save)

        self.watcher = QFileSystemWatcher(self)
        self.watcher.fileChanged.connect(self._on_file_changed)
        self._disk_text = ""
        self._newline = "\n"
        self.load()
        self.editor.document().modificationChanged.connect(lambda _m: self.changed.emit())
        self.editor.textChanged.connect(self.changed.emit)
        self._handler_timer = QTimer(self)
        self._handler_timer.setSingleShot(True)
        self._handler_timer.setInterval(400)
        self._handler_timer.timeout.connect(self.refresh_handlers)
        self.editor.textChanged.connect(self._handler_timer.start)

    # ------------------------------------------------------------ file

    @property
    def modified(self) -> bool:
        return self.editor.document().isModified()

    def text(self) -> str:
        return self.editor.toPlainText()

    def _watch(self) -> None:
        if self.path.exists() and str(self.path) not in self.watcher.files():
            self.watcher.addPath(str(self.path))

    def _read(self) -> str:
        """The file's text with ``\n`` line endings; remembers whether it used CRLF."""
        with open(self.path, encoding="utf-8", newline="") as fh:
            raw = fh.read()
        self._newline = "\r\n" if "\r\n" in raw else "\n"
        return raw.replace("\r\n", "\n")

    def load(self) -> None:
        try:
            text = self._read()
        except FileNotFoundError:
            text = ""
        self._disk_text = text
        self.editor.setPlainText(text)
        self.editor.document().setModified(False)
        self.banner.hide()
        self._watch()
        self.refresh_handlers()

    def reload(self) -> None:
        line = self.editor.current_line()
        self.load()
        self.editor.goto_line(line)
        self.status.emit(f"Reloaded {self.path.name}")

    def save(self) -> bool:
        try:
            atomic_write_text(self.path, self.text().replace("\n", self._newline))
        except OSError as exc:
            self.status.emit(f"Cannot save {self.path.name}: {exc}")
            return False
        self._disk_text = self.text()
        self.editor.document().setModified(False)
        self.banner.hide()
        self._watch()
        self.changed.emit()
        self.saved.emit()
        return True

    def replace_text(self, text: str, *, save_if_clean: bool = True) -> None:
        """Replace the buffer as one undoable edit (used when TkStudio adds a stub).

        If the buffer had no unsaved changes it is saved too, so disk and
        buffer stay in step.
        """
        if text == self.text():
            return
        was_clean = not self.modified
        line = self.editor.current_line()
        cursor = QTextCursor(self.editor.document())
        cursor.beginEditBlock()
        cursor.select(QTextCursor.SelectionType.Document)
        cursor.insertText(text)
        cursor.endEditBlock()
        self.editor.goto_line(line)
        if was_clean and save_if_clean:
            self.save()

    def _on_file_changed(self, _path: str) -> None:
        # Atomic replaces drop the path from the watcher; watch it again.
        QTimer.singleShot(50, self._watch)
        try:
            disk = self._read()
        except (FileNotFoundError, PermissionError):
            return
        if disk == self.text() or disk == self._disk_text:
            self._disk_text = disk
            return
        if self.modified:
            self._disk_text = disk
            self.banner.show()
        else:
            self.reload()

    # ------------------------------------------------------------ handlers

    def methods(self) -> dict[str, int]:
        try:
            tree = ast.parse(self.text())
        except SyntaxError:
            return {}
        out: dict[str, int] = {}
        for node in tree.body:
            if isinstance(node, ast.ClassDef) and (self.class_name is None or node.name == self.class_name):
                for item in node.body:
                    if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        out[item.name] = item.lineno
        return out

    def refresh_handlers(self) -> None:
        methods = self.methods()
        if not methods and self.handlers.count():
            return  # keep the old list while the file does not parse
        current = self.handlers.currentText()
        self.handlers.blockSignals(True)
        self.handlers.clear()
        for name, line in methods.items():
            self.handlers.addItem(name, line)
        if current in methods:
            self.handlers.setCurrentText(current)
        self.handlers.blockSignals(False)

    def _goto_selected_handler(self, index: int) -> None:
        line = self.handlers.itemData(index)
        if line:
            self.editor.goto_line(int(line), 4)

    def goto_handler(self, name: str) -> bool:
        line = self.methods().get(name)
        if line is None:
            return False
        self.editor.goto_line(line, 4)
        self.sync_handler_list()
        return True

    def sync_handler_list(self) -> None:
        """Select the method that contains the cursor in the Go to list."""
        line = self.editor.current_line()
        best = -1
        for i in range(self.handlers.count()):
            if int(self.handlers.itemData(i) or 0) <= line:
                best = i
        self.handlers.blockSignals(True)
        self.handlers.setCurrentIndex(best)
        self.handlers.blockSignals(False)
