"""Value editors for the property panel.

Every editor shows a value with ``set_value`` and emits ``committed`` with the
new value when the user finishes editing. ``None`` means "not set": the
property is removed and tk's default applies.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtGui import QColor, QDoubleValidator, QIntValidator
from PySide6.QtWidgets import (
    QColorDialog,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFontDialog,
    QGridLayout,
    QHBoxLayout,
    QLineEdit,
    QPlainTextEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..widgets.descriptor import PropertyDef
from .mock import default_font, parse_tk_font

__all__ = [
    "BoolEditor",
    "ChoiceEditor",
    "Editor",
    "LineEditor",
    "StickyPicker",
    "VariableEditor",
    "editor_for",
    "format_pad",
    "parse_pad",
]


class Editor(QWidget):
    committed = Signal(object)

    def set_value(self, value: Any) -> None:  # pragma: no cover - abstract
        raise NotImplementedError

    def value(self) -> Any:  # pragma: no cover - abstract
        raise NotImplementedError


class LineEditor(Editor):
    """A line edit for str, int, float, padding, color, font, image and strlist values."""

    def __init__(
        self, kind: str = "str", placeholder: str = "", parent: QWidget | None = None, *, root: str | None = None
    ) -> None:
        super().__init__(parent)
        self.kind = kind
        self.root = root
        self.edit = QLineEdit(self)
        self.edit.setPlaceholderText(placeholder)
        if kind == "int":
            self.edit.setValidator(QIntValidator(-(10**9), 10**9, self.edit))
        elif kind == "float":
            v = QDoubleValidator(self.edit)
            v.setNotation(QDoubleValidator.Notation.StandardNotation)
            self.edit.setValidator(v)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        if kind == "color":
            self.swatch = QToolButton(self)
            self.swatch.setFixedWidth(22)
            self.swatch.clicked.connect(self._pick_color)
            layout.addWidget(self.swatch)
        layout.addWidget(self.edit, 1)
        if kind in ("font", "image", "strlist"):
            more = QToolButton(self)
            more.setText("…")
            more.clicked.connect(self._more)
            layout.addWidget(more)
        self._last: Any = None
        self.edit.editingFinished.connect(self._finish)

    def set_value(self, value: Any) -> None:
        self._last = value
        with QSignalBlocker(self.edit):
            self.edit.setText(self._format(value))
        if self.kind == "color":
            self._paint_swatch(value)

    def value(self) -> Any:
        return self._parse(self.edit.text())

    def _format(self, value: Any) -> str:
        if value is None:
            return ""
        if self.kind == "strlist":
            return ", ".join(str(v) for v in value) if isinstance(value, list) else str(value)
        if self.kind == "float" and isinstance(value, float) and value.is_integer():
            return str(int(value))
        if isinstance(value, (list, tuple)):
            return " ".join(str(v) for v in value)
        return str(value)

    def _parse(self, text: str) -> Any:
        text = text.strip()
        if text == "":
            return None
        if self.kind == "int":
            try:
                return int(text)
            except ValueError:
                return self._last
        if self.kind == "float":
            try:
                return float(text)
            except ValueError:
                return self._last
        if self.kind == "strlist":
            return [part.strip() for part in text.split(",") if part.strip()]
        if self.kind == "padding":
            parts = text.replace(",", " ").split()
            try:
                nums = [int(p) for p in parts]
            except ValueError:
                return self._last
            return nums[0] if len(nums) == 1 else " ".join(str(n) for n in nums)
        return text

    def _finish(self) -> None:
        value = self.value()
        if value != self._last:
            self._last = value
            if self.kind == "color":
                self._paint_swatch(value)
            self.committed.emit(value)

    def commit(self, value: Any) -> None:
        self.set_value(value)
        self.committed.emit(value)

    def _paint_swatch(self, value: Any) -> None:
        color = QColor(str(value)) if value else QColor()
        style = f"background:{color.name()};" if color.isValid() else ""
        self.swatch.setStyleSheet(style)

    def _pick_color(self) -> None:
        initial = QColor(str(self._last)) if self._last else QColor("#ffffff")
        color = QColorDialog.getColor(initial, self, "Choose colour")
        if color.isValid():
            self.commit(color.name())

    def _more(self) -> None:
        if self.kind == "font":
            ok, font = QFontDialog.getFont(parse_tk_font(self._last, default_font()), self, "Choose font")
            if ok:
                self.commit(tk_font_string(font))
        elif self.kind == "image":
            path, _ = QFileDialog.getOpenFileName(
                self, "Choose image", self.root or "", "Images (*.png *.gif *.ppm *.pgm)"
            )
            if path:
                self.commit(_relative(path, self.root))
        elif self.kind == "strlist":
            dialog = ListDialog(self._last or [], self)
            if dialog.exec():
                self.commit(dialog.values() or None)


def _relative(path: str, root: str | None) -> str:
    from pathlib import Path

    p = Path(path)
    if root:
        try:
            return p.resolve().relative_to(Path(root).resolve()).as_posix()
        except ValueError:
            pass
    return p.as_posix()


def tk_font_string(font) -> str:
    family = font.family()
    parts = [f"{{{family}}}" if " " in family else family, str(font.pointSize())]
    if font.bold():
        parts.append("bold")
    if font.italic():
        parts.append("italic")
    if font.underline():
        parts.append("underline")
    return " ".join(parts)


class ListDialog(QDialog):
    def __init__(self, values: list[str], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Edit values (one per line)")
        self.text = QPlainTextEdit(self)
        self.text.setPlainText("\n".join(str(v) for v in values))
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(self.text)
        layout.addWidget(buttons)

    def values(self) -> list[str]:
        return [line.strip() for line in self.text.toPlainText().splitlines() if line.strip()]


class ChoiceEditor(Editor):
    """A combo box for enum values; the first entry means "not set"."""

    def __init__(self, choices: tuple[str, ...], default: Any = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.combo = QComboBox(self)
        self.combo.addItem(f"(default: {default})" if default not in (None, "") else "(default)", None)
        for choice in choices:
            if choice == "":
                continue
            self.combo.addItem(choice, choice)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.combo)
        self.combo.activated.connect(lambda _i: self.committed.emit(self.value()))

    def set_value(self, value: Any) -> None:
        with QSignalBlocker(self.combo):
            index = self.combo.findData(value) if value not in (None, "") else 0
            if index < 0:
                self.combo.addItem(str(value), value)
                index = self.combo.count() - 1
            self.combo.setCurrentIndex(index)

    def value(self) -> Any:
        return self.combo.currentData()

    def choose(self, value: Any) -> None:
        self.set_value(value)
        self.committed.emit(self.value())


class BoolEditor(ChoiceEditor):
    def __init__(self, default: Any = None, parent: QWidget | None = None) -> None:
        super().__init__((), default, parent)
        self.combo.addItem("True", True)
        self.combo.addItem("False", False)


class VariableEditor(Editor):
    """Pick a form variable of a compatible type, or create one."""

    new_requested = Signal()
    NEW = "\x00new"

    def __init__(self, names: list[str], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.combo = QComboBox(self)
        self.combo.addItem("(none)", None)
        for name in names:
            self.combo.addItem(name, name)
        self.combo.addItem("New variable…", self.NEW)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.combo)
        self._last: Any = None
        self.combo.activated.connect(self._on_activated)

    def _on_activated(self, _index: int) -> None:
        data = self.combo.currentData()
        if data == self.NEW:
            self.set_value(self._last)
            self.new_requested.emit()
            return
        self._last = data
        self.committed.emit(data)

    def set_value(self, value: Any) -> None:
        self._last = value
        with QSignalBlocker(self.combo):
            index = self.combo.findData(value) if value else 0
            if index < 0:
                self.combo.insertItem(1, f"{value} (missing)", value)
                index = 1
            self.combo.setCurrentIndex(index)

    def value(self) -> Any:
        return self._last


def editor_for(pd: PropertyDef, *, variables: list[str] | None = None, root: str | None = None) -> Editor:
    if pd.type == "enum":
        return ChoiceEditor(pd.choices, pd.default)
    if pd.type == "bool":
        return BoolEditor(pd.default)
    if pd.type == "variable":
        return VariableEditor(variables or [])
    placeholder = "" if pd.default in (None, "") else f"default: {pd.default}"
    kind = pd.type if pd.type in ("int", "float", "color", "font", "image", "strlist", "padding") else "str"
    return LineEditor(kind, placeholder, root=root)


# ------------------------------------------------------------------ sticky


_CELLS = {
    (0, 0): "nw",
    (0, 1): "n",
    (0, 2): "ne",
    (1, 0): "w",
    (1, 1): "",
    (1, 2): "e",
    (2, 0): "sw",
    (2, 1): "s",
    (2, 2): "se",
}


class StickyPicker(Editor):
    """A 9-point sticky picker plus fill-horizontal, fill-vertical and fill-both toggles."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._value = ""
        grid = QGridLayout()
        grid.setSpacing(1)
        self.cells: dict[tuple[int, int], QToolButton] = {}
        for pos, letters in _CELLS.items():
            btn = QToolButton(self)
            btn.setFixedSize(18, 18)
            btn.setCheckable(True)
            btn.setToolTip(letters or "centre (clear)")
            btn.clicked.connect(lambda _c=False, letters=letters: self._toggle(letters))
            grid.addWidget(btn, *pos)
            self.cells[pos] = btn
        side = QVBoxLayout()
        side.setSpacing(1)
        self.fills: dict[str, QToolButton] = {}
        for letters, text, tip in (
            ("ew", "↔", "Fill horizontally (ew)"),
            ("ns", "↕", "Fill vertically (ns)"),
            ("nsew", "✥", "Fill both (nsew)"),
        ):
            btn = QToolButton(self)
            btn.setText(text)
            btn.setToolTip(tip)
            btn.setCheckable(True)
            btn.setFixedSize(26, 18)
            btn.clicked.connect(lambda _c=False, letters=letters: self._fill(letters))
            side.addWidget(btn)
            self.fills[letters] = btn
        self.label = QLineEdit(self)
        self.label.setReadOnly(True)
        self.label.setFixedWidth(48)
        self.label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setStyleSheet("QToolButton:checked { background: #1e6fd9; color: white; border: 1px solid #154f9c; }")
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.addLayout(grid)
        row.addLayout(side)
        row.addWidget(self.label)
        row.addStretch(1)

    @staticmethod
    def normalize(sticky: str) -> str:
        return "".join(ch for ch in "nsew" if ch in sticky)

    def set_value(self, value: Any) -> None:
        self._value = self.normalize(str(value or ""))
        v = self._value
        for pos, letters in _CELLS.items():
            btn = self.cells[pos]
            with QSignalBlocker(btn):
                btn.setChecked(bool(letters) and all(ch in v for ch in letters))
        for letters, btn in self.fills.items():
            with QSignalBlocker(btn):
                btn.setChecked(all(ch in v for ch in letters))
        self.label.setText(v or "(none)")

    def value(self) -> str:
        return self._value

    def _emit(self, value: str) -> None:
        self.set_value(value)
        self.committed.emit(self._value)

    def _toggle(self, letters: str) -> None:
        if not letters:
            self._emit("")
            return
        v = set(self._value)
        if all(ch in v for ch in letters):
            v -= set(letters)
        else:
            v |= set(letters)
        self._emit("".join(v))

    def _fill(self, letters: str) -> None:
        v = set(self._value)
        if all(ch in v for ch in letters):
            v -= set(letters)
        else:
            v |= set(letters)
        self._emit("".join(v))


def parse_pad(text: str) -> int | tuple[int, int] | None:
    parts = text.replace(",", " ").split()
    try:
        nums = [max(int(p), 0) for p in parts]
    except ValueError:
        return None
    if not nums:
        return 0
    if len(nums) == 1:
        return nums[0]
    return (nums[0], nums[1])


def format_pad(value: int | tuple[int, int]) -> str:
    return f"{value[0]} {value[1]}" if isinstance(value, tuple) else str(value)
