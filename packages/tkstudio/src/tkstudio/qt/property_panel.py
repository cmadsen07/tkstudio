"""Property panel: Identity, Grid, Appearance, Behaviour and Data groups, plus an Events tab.

The panel is rebuilt when the selection (or the shape of what is selected)
changes, and refreshed in place after other model changes so typing is not
interrupted. Every edit is an undoable command.
"""

from __future__ import annotations

import copy
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..codegen.naming import FORM_EVENTS, default_handler_name
from ..design import ops
from ..design.layout import DropTarget
from ..model.commands import (
    AddVariable,
    InsertTrack,
    RemoveTrack,
    SetEventHandler,
    SetFormMeta,
    SetGrid,
    SetProperty,
    SetTrack,
)
from ..model.form import TrackDef, Variable, WidgetNode
from ..widgets.descriptor import PropertyDef
from .editors import Editor, LineEditor, StickyPicker, VariableEditor, editor_for, format_pad, parse_pad
from .session import FormSession

__all__ = ["FORM_EVENTS", "TTK_THEMES", "PropertyPanel"]

TTK_THEMES = ("clam", "alt", "default", "classic", "vista", "winnative", "xpnative")


class PropertyPanel(QWidget):
    #: The user asked to edit the menubar.
    menubar_requested = Signal()
    #: The project's ttk theme was changed.
    theme_changed = Signal(str)
    #: The project's default code editor changed ("builtin" or "vscode").
    editor_mode_changed = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.session: FormSession | None = None
        self.header = QLabel(self)
        self.header.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.header.setWordWrap(True)
        self.tabs = QTabWidget(self)
        self.props_area = QScrollArea(self)
        self.props_area.setWidgetResizable(True)
        self.events_area = QScrollArea(self)
        self.events_area.setWidgetResizable(True)
        self.tabs.addTab(self.props_area, "Properties")
        self.tabs.addTab(self.events_area, "Events")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(2, 2, 2, 2)
        layout.addWidget(self.header)
        layout.addWidget(self.tabs)
        self._refreshers: list[Callable[[], None]] = []
        self._signature: Any = None
        #: Editors by key, e.g. "prop:text", "grid:row", "form:title" (for tests and focus).
        self.editors: dict[str, QWidget] = {}

    # ------------------------------------------------------------ wiring

    def set_session(self, session: FormSession | None) -> None:
        if self.session is not None:
            self.session.changed.disconnect(self._on_changed)
            self.session.selection_changed.disconnect(self.rebuild)
            self.session.events_requested.disconnect(self.show_events)
        self.session = session
        if session is not None:
            session.changed.connect(self._on_changed)
            session.selection_changed.connect(self.rebuild)
            session.events_requested.connect(self.show_events)
        self.rebuild()

    def show_events(self, uid: str) -> None:
        self.rebuild()
        self.tabs.setCurrentIndex(1)
        editor = self.editors.get("event:" + self._default_event_name(uid))
        if isinstance(editor, LineEditor):
            editor.edit.setFocus()
            editor.edit.selectAll()

    def _default_event_name(self, uid: str) -> str:
        assert self.session is not None
        if uid == self.session.form.root.uid:
            return "opened"
        ev = self.session.desc(uid).default_event
        return ev.name if ev else ""

    def _targets(self) -> list[WidgetNode]:
        if self.session is None:
            return []
        form = self.session.form
        sel = [form.find(u) for u in self.session.selection if form.contains(u)]
        return sel or [form.root]

    def _shape(self) -> Any:
        if self.session is None:
            return None
        form = self.session.form
        out: list[Any] = [form.meta.id, len(form.variables), tuple(v.name for v in form.variables)]
        for node in self._targets():
            parent = form.parent_of(node.uid)
            gd = node.grid_def
            out.append(
                (
                    node.uid,
                    node.type,
                    parent.uid if parent else None,
                    (len(gd.rows), len(gd.cols)) if gd else None,
                    tuple(sorted(node.events)),
                )
            )
        return tuple(out)

    def _on_changed(self) -> None:
        if self._shape() != self._signature:
            self.rebuild()
        else:
            self.refresh()

    def refresh(self) -> None:
        for fn in self._refreshers:
            fn()
        self._update_header()

    def _update_header(self) -> None:
        targets = self._targets()
        if self.session is None:
            self.header.setText("")
        elif len(targets) > 1:
            self.header.setText(f"<b>{len(targets)} widgets</b> selected")
        else:
            node = targets[0]
            desc = self.session.desc(node)
            if node is self.session.form.root:
                self.header.setText(f"<b>{self.session.form.meta.class_name}</b> (form {self.session.form.meta.id})")
            else:
                self.header.setText(f"<b>{node.name}</b> &nbsp; {desc.type_id}")

    # ------------------------------------------------------------ build

    def rebuild(self) -> None:
        current_tab = self.tabs.currentIndex()
        scroll = self.props_area.verticalScrollBar().value()
        self._refreshers = []
        self.editors = {}
        self._signature = self._shape()
        props = QWidget()
        props_layout = QVBoxLayout(props)
        props_layout.setContentsMargins(4, 4, 4, 4)
        events = QWidget()
        events_layout = QVBoxLayout(events)
        events_layout.setContentsMargins(4, 4, 4, 4)
        if self.session is not None:
            targets = self._targets()
            if len(targets) > 1:
                self._build_multi(props_layout, targets)
            else:
                node = targets[0]
                if node is self.session.form.root:
                    self._build_form(props_layout)
                else:
                    self._build_identity(props_layout, node)
                    self._build_grid(props_layout, node)
                    self._build_page(props_layout, node)
                if node.grid_def is not None and not self.session.desc(node).has_pages:
                    self._build_tracks(props_layout, node)
                self._build_desc_groups(props_layout, node)
                self._build_events(events_layout, node)
        props_layout.addStretch(1)
        events_layout.addStretch(1)
        self.props_area.setWidget(props)
        self.events_area.setWidget(events)
        self.tabs.setCurrentIndex(current_tab)
        self.props_area.verticalScrollBar().setValue(scroll)
        self.refresh()

    def _group(self, layout: QVBoxLayout, title: str) -> QFormLayout:
        box = QGroupBox(title)
        form = QFormLayout(box)
        form.setContentsMargins(6, 6, 6, 6)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        layout.addWidget(box)
        return form

    def _bind(self, key: str, editor: Editor, getter: Callable[[], Any], setter: Callable[[Any], None]) -> Editor:
        self.editors[key] = editor
        self._refreshers.append(lambda: editor.set_value(getter()))
        editor.committed.connect(setter)
        return editor

    # ------------------------------------------------------------ form

    def _build_form(self, layout: QVBoxLayout) -> None:
        assert self.session is not None
        s = self.session
        form = s.form
        meta = form.meta
        g = self._group(layout, "Form")
        ident = QLineEdit(meta.id)
        ident.setReadOnly(True)
        g.addRow("id", ident)

        def meta_setter(field: str, conv: Callable[[Any], Any] = lambda v: v) -> Callable[[Any], None]:
            def set_(value: Any) -> None:
                if value is None and field in ("title",):
                    value = ""
                if value is None:
                    self.refresh()
                    return
                s.push(SetFormMeta(form, field, conv(value)))

            return set_

        g.addRow(
            "class", self._bind("form:class", LineEditor("str"), lambda: meta.class_name, meta_setter("class_name"))
        )
        g.addRow("title", self._bind("form:title", LineEditor("str"), lambda: meta.title, meta_setter("title")))
        g.addRow(
            "width",
            self._bind(
                "form:width",
                LineEditor("int"),
                lambda: form.meta.size[0],
                lambda v: v and s.push(SetFormMeta(form, "size", (max(int(v), 1), form.meta.size[1]))),
            ),
        )
        g.addRow(
            "height",
            self._bind(
                "form:height",
                LineEditor("int"),
                lambda: form.meta.size[1],
                lambda v: v and s.push(SetFormMeta(form, "size", (form.meta.size[0], max(int(v), 1)))),
            ),
        )
        for i, axis in enumerate(("x", "y")):
            editor = editor_for(PropertyDef(f"resizable_{axis}", "bool", True))

            def set_res(v: Any, i: int = i) -> None:
                value = list(form.meta.resizable)
                value[i] = True if v is None else bool(v)
                s.push(SetFormMeta(form, "resizable", (value[0], value[1])))

            g.addRow(
                f"resizable {axis}",
                self._bind(f"form:resizable_{axis}", editor, lambda i=i: form.meta.resizable[i], set_res),
            )
        if meta.id == s.project.folder.project.entry_form:
            kind = QLineEdit(meta.kind)
            kind.setReadOnly(True)
            kind.setToolTip("The entry form is the app's main window (kind root)")
        else:
            kind = QComboBox()
            kind.addItems(["toplevel", "dialog"])
            kind.setCurrentText(meta.kind if meta.kind != "root" else "toplevel")
            kind.setToolTip("dialog: modal, open_form() waits and returns its result; toplevel: a second window")
            kind.currentTextChanged.connect(lambda v: v != form.meta.kind and s.push(SetFormMeta(form, "kind", v)))
            self.editors["form:kind"] = kind
        g.addRow("kind", kind)
        theme = QComboBox()
        theme.addItems(TTK_THEMES)
        theme.setCurrentText(s.project.folder.project.ttk_theme)
        theme.currentTextChanged.connect(self.theme_changed)
        self.editors["project:theme"] = theme
        g.addRow("ttk theme", theme)
        code_editor = QComboBox()
        code_editor.addItem("Built-in", "builtin")
        code_editor.addItem("VS Code", "vscode")
        code_editor.setCurrentIndex(max(code_editor.findData(s.project.folder.project.editor.mode), 0))
        code_editor.setToolTip("Where handlers open by default (project setting)")
        code_editor.currentIndexChanged.connect(lambda _i: self.editor_mode_changed.emit(code_editor.currentData()))
        self.editors["project:editor"] = code_editor
        g.addRow("code editor", code_editor)
        menu_btn = QPushButton("Edit menubar…")
        menu_btn.clicked.connect(self.menubar_requested)
        count = sum(1 for _ in form.menu_items())
        g.addRow("menubar", menu_btn)
        g.addRow("", QLabel(f"{len(form.menubar)} menus, {count} entries" if form.menubar else "no menubar"))

    # ------------------------------------------------------------ identity and grid

    def _build_identity(self, layout: QVBoxLayout, node: WidgetNode) -> None:
        assert self.session is not None
        s = self.session
        g = self._group(layout, "Identity")
        g.addRow(
            "name",
            self._bind(
                "identity:name",
                LineEditor("str"),
                lambda: node.name,
                lambda v: (s.rename_widget(node.uid, v) if v else None) or self.refresh(),
            ),
        )
        type_label = QLineEdit(node.type)
        type_label.setReadOnly(True)
        g.addRow("type", type_label)
        uid = QLineEdit(node.uid)
        uid.setReadOnly(True)
        g.addRow("uid", uid)

    def _build_grid(self, layout: QVBoxLayout, node: WidgetNode) -> None:
        assert self.session is not None
        s = self.session
        parent = s.form.parent_of(node.uid)
        if parent is not None and s.desc(parent).has_pages:
            return  # page order is edited in the tree, page options in the Page group
        g = self._group(layout, "Grid")

        def grid() -> Any:
            return node.grid

        def spin(key: str, minimum: int, get: Callable[[], int], set_: Callable[[int], None]) -> QSpinBox:
            box = QSpinBox()
            box.setRange(minimum, 999)
            box.setKeyboardTracking(False)
            self.editors[key] = box

            def refresh() -> None:
                with QSignalBlocker(box):
                    box.setValue(get())

            self._refreshers.append(refresh)
            box.valueChanged.connect(lambda v: v != get() and set_(v))
            return box

        def move(row: int, col: int) -> None:
            if s.run(
                ops.move_widget, s.stack, s.form, s.registry, node.uid, parent.uid, DropTarget("cell", row, col)
            ) is None and (node.grid.row, node.grid.column) != (row, col):
                self.refresh()

        def span(rs: int, cs: int) -> None:
            if s.run(ops.set_span, s.stack, s.form, node.uid, rs, cs) is None and (
                node.grid.rowspan,
                node.grid.columnspan,
            ) != (rs, cs):
                self.refresh()

        pos = QHBoxLayout()
        pos.addWidget(QLabel("row"))
        pos.addWidget(spin("grid:row", 0, lambda: grid().row, lambda v: move(v, grid().column)))
        pos.addWidget(QLabel("column"))
        pos.addWidget(spin("grid:column", 0, lambda: grid().column, lambda v: move(grid().row, v)))
        g.addRow(pos)
        spans = QHBoxLayout()
        spans.addWidget(QLabel("rowspan"))
        spans.addWidget(spin("grid:rowspan", 1, lambda: grid().rowspan, lambda v: span(v, grid().columnspan)))
        spans.addWidget(QLabel("colspan"))
        spans.addWidget(spin("grid:columnspan", 1, lambda: grid().columnspan, lambda v: span(grid().rowspan, v)))
        g.addRow(spans)
        sticky = StickyPicker()
        g.addRow(
            "sticky",
            self._bind(
                "grid:sticky",
                sticky,
                lambda: grid().sticky,
                lambda v: s.run(ops.set_sticky, s.stack, s.form, [node.uid], v),
            ),
        )

        def set_field(field: str, value: Any) -> None:
            new = copy.deepcopy(grid())
            setattr(new, field, value)
            if new != grid():
                s.push(SetGrid(s.form, node.uid, new))

        for field in ("padx", "pady"):
            editor = LineEditor("str", "0  or  before after")
            self._bind(
                f"grid:{field}",
                editor,
                lambda field=field: format_pad(getattr(grid(), field)),
                lambda v, field=field: (pad := parse_pad(v or "0")) is not None and set_field(field, pad),
            )
            g.addRow(field, editor)
        for field in ("ipadx", "ipady"):
            g.addRow(
                field,
                spin(
                    f"grid:{field}",
                    0,
                    lambda field=field: getattr(grid(), field),
                    lambda v, field=field: set_field(field, v),
                ),
            )

    def _build_page(self, layout: QVBoxLayout, node: WidgetNode) -> None:
        assert self.session is not None
        s = self.session
        parent = s.form.parent_of(node.uid)
        if parent is None:
            return
        pdesc = s.desc(parent)
        if not pdesc.has_pages:
            return
        g = self._group(layout, "Page" if pdesc.mock != "notebook" else "Tab")

        def page() -> dict[str, Any]:
            value = node.props.get("page")
            return value if isinstance(value, dict) else {}

        for pd in pdesc.page_properties:

            def set_(v: Any, pd: PropertyDef = pd) -> None:
                new = dict(page())
                if v is None or (pd.default is not None and v == pd.default and pd.name != "text"):
                    new.pop(pd.name, None)
                else:
                    new[pd.name] = v
                if new != page():
                    s.push(SetProperty(s.form, node.uid, "page", new, remove=not new))

            g.addRow(pd.display, self._bind(f"page:{pd.name}", editor_for(pd), lambda pd=pd: page().get(pd.name), set_))
        add = QPushButton("Add page")
        add.clicked.connect(lambda: self._add_page(parent.uid))
        g.addRow(add)

    def _add_page(self, container_uid: str) -> None:
        assert self.session is not None
        s = self.session
        page = s.run(ops.add_page, s.stack, s.form, s.registry, container_uid)
        if page is not None:
            s.set_active_page(container_uid, page.uid)
            s.select(page.uid)

    # ------------------------------------------------------------ tracks

    def _build_tracks(self, layout: QVBoxLayout, node: WidgetNode) -> None:
        assert self.session is not None
        s = self.session
        assert node.grid_def is not None
        box = QGroupBox("Rows and columns")
        v = QVBoxLayout(box)
        for axis, title in (("row", "Rows"), ("col", "Columns")):
            v.addWidget(QLabel(title))
            table = TrackTable(s, node, axis)
            self.editors[f"tracks:{axis}"] = table
            self._refreshers.append(table.refresh)
            v.addWidget(table)
            buttons = QHBoxLayout()
            add = QToolButton()
            add.setText("+")
            add.setToolTip(f"Append a {'row' if axis == 'row' else 'column'}")
            add.clicked.connect(
                lambda _c=False, axis=axis: s.push(
                    InsertTrack(
                        s.form, node.uid, axis, len(node.grid_def.rows if axis == "row" else node.grid_def.cols)
                    )
                )
            )
            rem = QToolButton()
            rem.setText("-")
            rem.setToolTip("Delete the selected track (must be empty)")
            rem.clicked.connect(
                lambda _c=False, t=table, axis=axis: (
                    t.current_index() is not None and s.push(RemoveTrack(s.form, node.uid, axis, t.current_index()))
                )
            )
            buttons.addWidget(add)
            buttons.addWidget(rem)
            buttons.addStretch(1)
            v.addLayout(buttons)
        layout.addWidget(box)

    # ------------------------------------------------------------ descriptor groups

    def _build_desc_groups(self, layout: QVBoxLayout, node: WidgetNode) -> None:
        assert self.session is not None
        s = self.session
        desc = s.desc(node)
        root = str(s.project.folder.root)
        for group, props in desc.groups():
            if group == "Page":
                continue
            g = self._group(layout, group)
            for pd in props:
                if pd.name == "page":
                    continue
                variables = None
                if pd.type == "variable":
                    own = {v.name for v in s.form.variables}
                    variables = [
                        v.name for v in s.form.variables if v.tk and (not pd.var_types or v.type in pd.var_types)
                    ] + [
                        v.name
                        for v in s.project.folder.project.app_variables
                        if v.tk and v.name not in own and (not pd.var_types or v.type in pd.var_types)
                    ]
                editor = editor_for(pd, variables=variables, root=root)
                if isinstance(editor, VariableEditor):
                    editor.new_requested.connect(lambda pd=pd: self._new_variable(node, pd))

                def set_(value: Any, pd: PropertyDef = pd) -> None:
                    remove = value is None or (pd.default is not None and value == pd.default)
                    if remove and pd.name not in node.props:
                        return
                    if not remove and node.props.get(pd.name) == value:
                        return
                    s.push(SetProperty(s.form, node.uid, pd.name, value, remove=remove))

                label = QLabel(pd.display)
                if pd.doc:
                    label.setToolTip(pd.doc)
                    editor.setToolTip(pd.doc)
                g.addRow(
                    label,
                    self._bind(f"prop:{pd.name}", editor, lambda pd=pd: node.props.get(pd.name, pd.default), set_),
                )

    def _new_variable(self, node: WidgetNode, pd: PropertyDef) -> None:
        assert self.session is not None
        s = self.session
        var_type = pd.var_types[0] if pd.var_types else "str"
        name, ok = QInputDialog.getText(self, "New variable", f"Name of the new {var_type} variable:")
        if not ok or not name:
            return
        defaults = {"str": "", "int": 0, "float": 0.0, "bool": False}
        s.stack.begin_macro(f"Bind {pd.name} to new variable")
        ok = s.push(AddVariable(s.form, Variable(name, var_type, defaults.get(var_type, ""), tk=True)))
        if ok:
            s.push(SetProperty(s.form, node.uid, pd.name, name))
            s.stack.end_macro()
        else:
            s.stack.abort_macro()

    # ------------------------------------------------------------ events

    def _build_events(self, layout: QVBoxLayout, node: WidgetNode) -> None:
        assert self.session is not None
        s = self.session
        is_root = node is s.form.root
        events = FORM_EVENTS if is_root else s.desc(node).events
        g = self._group(layout, "Form events" if is_root else "Events")
        listed = set()
        for ev in events:
            listed.add(ev.name)
            self._event_row(g, node, ev.name, ev.default, ev.doc)
        for name in node.events:
            if name not in listed:
                self._event_row(g, node, name, False, "Custom bind sequence")
        custom = self._group(layout, "Bind another sequence")
        seq = QLineEdit()
        seq.setPlaceholderText("<Key-F1>, <Control-s>, <<Custom>> …")
        add = QPushButton("Add")
        self.editors["event:new"] = seq

        def add_custom() -> None:
            text = seq.text().strip()
            if not text:
                return
            handler = f"on_{node.name}_" + "".join(
                ch.lower() if ch.isalnum() else "_" for ch in text.strip("<>")
            ).strip("_")
            while "__" in handler:
                handler = handler.replace("__", "_")
            s.push(SetEventHandler(s.form, node.uid, text, handler))

        add.clicked.connect(add_custom)
        seq.returnPressed.connect(add_custom)
        row = QHBoxLayout()
        row.addWidget(seq, 1)
        row.addWidget(add)
        custom.addRow(row)
        note = QLabel(
            "Handlers are methods of the form's logic class. Saving adds a stub for every new handler; "
            "→ opens a handler (and adds its stub now)."
        )
        note.setWordWrap(True)
        note.setStyleSheet("color: gray;")
        layout.addWidget(note)

    def _event_row(self, g: QFormLayout, node: WidgetNode, name: str, default: bool, doc: str) -> None:
        assert self.session is not None
        s = self.session
        editor = LineEditor("str", f"on_{node.name}_…")

        def set_(value: Any) -> None:
            if value is not None and not str(value).isidentifier():
                s.error.emit(f"{value!r} is not a valid handler name")
                self.refresh()
                return
            current = node.events.get(name)
            if (current.handler if current else None) == value:
                return
            s.push(SetEventHandler(s.form, node.uid, name, value))

        label = QLabel(("★ " if default else "") + name)
        if doc:
            label.setToolTip(doc)
        bound = self._bind(
            f"event:{name}", editor, lambda: node.events.get(name).handler if node.events.get(name) else None, set_
        )
        go = QToolButton()
        go.setText("→")
        go.setToolTip("Open the handler (adds the binding and its stub if needed)")
        go.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        menu = QMenu(go)
        menu.addAction("Open in built-in editor", lambda: self._open_handler(node, name, "builtin"))
        menu.addAction("Open in VS Code", lambda: self._open_handler(node, name, "vscode"))
        go.setMenu(menu)
        go.clicked.connect(lambda: self._open_handler(node, name, ""))
        self.editors[f"go:{name}"] = go
        row = QHBoxLayout()
        row.addWidget(bound, 1)
        row.addWidget(go)
        g.addRow(label, row)

    def _open_handler(self, node: WidgetNode, event: str, target: str) -> None:
        """Bind ``on_<name>_<event>`` if the event has no handler yet, then ask to open it."""
        assert self.session is not None
        s = self.session
        binding = node.events.get(event)
        handler = binding.handler if binding and binding.handler else None
        if handler is None:
            handler = default_handler_name(node.name, event)
            if not s.push(SetEventHandler(s.form, node.uid, event, handler)):
                return
        s.handler_requested.emit(handler, target)

    # ------------------------------------------------------------ multi-selection

    def _build_multi(self, layout: QVBoxLayout, targets: list[WidgetNode]) -> None:
        assert self.session is not None
        s = self.session
        uids = [n.uid for n in targets if n.grid is not None]
        g = self._group(layout, "Grid (all selected)")
        sticky = StickyPicker()
        common = {n.grid.sticky for n in targets if n.grid is not None}
        self._bind(
            "grid:sticky",
            sticky,
            lambda: next(iter(common)) if len(common) == 1 else "",
            lambda v: s.run(ops.set_sticky, s.stack, s.form, uids, v),
        )
        g.addRow("sticky", sticky)
        align = QGroupBox("Align in cells")
        grid = QHBoxLayout(align)
        for how, text in (
            ("left", "⇤"),
            ("hcenter", "↮"),
            ("right", "⇥"),
            ("fill_x", "↔"),
            ("top", "⤒"),
            ("vcenter", "↕̸"),
            ("bottom", "⤓"),
            ("fill_y", "↕"),
        ):
            btn = QToolButton()
            btn.setText(text)
            btn.setToolTip(how.replace("_", " "))
            btn.clicked.connect(lambda _c=False, how=how: s.run(ops.align, s.stack, s.form, uids, how))
            self.editors[f"align:{how}"] = btn
            grid.addWidget(btn)
        layout.addWidget(align)
        dist = QGroupBox("Distribute")
        row = QHBoxLayout(dist)
        for axis, text in (("col", "Equal columns"), ("row", "Equal rows")):
            btn = QPushButton(text)
            btn.setToolTip("Put the tracks these widgets use in one uniform group so they share space equally")
            btn.clicked.connect(lambda _c=False, axis=axis: s.run(ops.distribute, s.stack, s.form, uids, axis))
            self.editors[f"distribute:{axis}"] = btn
            row.addWidget(btn)
        layout.addWidget(dist)


class TrackTable(QTableWidget):
    """Weight, minsize, uniform and pad for each row or column of a container."""

    COLUMNS = ("weight", "minsize", "uniform", "pad")

    def __init__(self, session: FormSession, node: WidgetNode, axis: str) -> None:
        super().__init__(0, len(self.COLUMNS))
        self.session = session
        self.node = node
        self.axis = axis
        self.setHorizontalHeaderLabels(list(self.COLUMNS))
        self.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.verticalHeader().setDefaultSectionSize(20)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._loading = False
        self.itemChanged.connect(self._on_changed)

    def tracks(self) -> list[TrackDef]:
        assert self.node.grid_def is not None
        return self.node.grid_def.rows if self.axis == "row" else self.node.grid_def.cols

    def current_index(self) -> int | None:
        row = self.currentRow()
        return row if 0 <= row < len(self.tracks()) else None

    def refresh(self) -> None:
        self._loading = True
        tracks = self.tracks()
        self.setRowCount(len(tracks))
        for i, t in enumerate(tracks):
            for j, value in enumerate((t.weight, t.minsize, t.uniform or "", t.pad)):
                self.setItem(i, j, QTableWidgetItem(str(value)))
        self.setFixedHeight(min(24 + 20 * max(len(tracks), 1), 24 + 20 * 6))
        self._loading = False

    def set_cell(self, index: int, column: str, text: str) -> bool:
        """Edit one value; used by the table and by tests. Returns whether a change was applied."""
        old = self.tracks()[index]
        new = copy.deepcopy(old)
        if column == "uniform":
            new.uniform = text.strip() or None
        else:
            try:
                value = max(int(text), 0)
            except ValueError:
                return False
            setattr(new, column, value)
        if new == old:
            return False
        return self.session.push(SetTrack(self.session.form, self.node.uid, self.axis, index, new))

    def _on_changed(self, item: QTableWidgetItem) -> None:
        if self._loading:
            return
        if not self.set_cell(item.row(), self.COLUMNS[item.column()], item.text()):
            self.refresh()
