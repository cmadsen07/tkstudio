"""Descriptors for the v1 built-in tk and ttk widgets.

Property names are the keyword arguments the widget class accepts (``from_``
for Tcl's ``-from``). Defaults mirror tk's own, so a property left at its
default is not written to the form file or the generated code.
"""

from __future__ import annotations

from .descriptor import EventDef, PropertyDef, WidgetDescriptor, WidgetRegistry

__all__ = ["BUILTIN_DESCRIPTORS", "PLOT_CLASS", "builtin_registry"]

#: Vendored into ``ui/_tks_plot.py`` when a form uses the Plot widget.
PLOT_CLASS = "_tks_plot:PlotWidget"

P = PropertyDef
A, B, D, PG = "Appearance", "Behaviour", "Data", "Page"

STATE = ("normal", "disabled")
ENTRY_STATE = ("normal", "disabled", "readonly")
RELIEF = ("flat", "raised", "sunken", "groove", "ridge", "solid")
COMPOUND = ("none", "text", "image", "top", "bottom", "left", "right", "center")
ANCHOR = ("nw", "n", "ne", "w", "center", "e", "sw", "s", "se")
JUSTIFY = ("left", "center", "right")
ORIENT = ("horizontal", "vertical")
SCROLL = ("none", "x", "y", "both")
LABELANCHOR = ("nw", "n", "ne", "en", "e", "es", "se", "s", "sw", "ws", "w", "wn")
STICKY_CHOICES = ("", "n", "s", "e", "w", "ns", "ew", "nsew", "ne", "nw", "se", "sw", "nse", "nsw", "new", "sew")


def _style() -> PropertyDef:
    return P("style", "str", None, A, doc="ttk style name, e.g. Accent.TButton")


def _cursor() -> PropertyDef:
    return P("cursor", "str", None, B, doc="Mouse cursor name, e.g. hand2")


def _takefocus() -> PropertyDef:
    return P("takefocus", "bool", None, B, doc="Whether Tab moves focus to the widget")


def _scroll() -> PropertyDef:
    return P(
        "scroll",
        "enum",
        "none",
        A,
        apply="designer",
        choices=SCROLL,
        doc="Adds scrollbars; codegen wraps the widget in a frame and connects them",
    )


def _text(default: str | None = None) -> PropertyDef:
    return P("text", "str", default, A)


def _textvariable() -> PropertyDef:
    return P("textvariable", "variable", None, D, var_types=("str", "int", "float", "bool"))


def _image() -> PropertyDef:
    return P("image", "image", None, A, doc="Image file inside the project, loaded with resource_path")


def _tk_colors() -> tuple[PropertyDef, ...]:
    return (
        P("background", "color", None, A, label="bg"),
        P("foreground", "color", None, A, label="fg"),
    )


def _tk_border() -> tuple[PropertyDef, ...]:
    return (
        P("relief", "enum", None, A, choices=RELIEF),
        P("borderwidth", "int", None, A, minimum=0),
    )


def _common_tk(*, fg: bool = True) -> tuple[PropertyDef, ...]:
    colors = _tk_colors() if fg else (P("background", "color", None, A, label="bg"),)
    return (*colors, *_tk_border(), _cursor(), _takefocus())


# ----------------------------------------------------------------------- events

CMD = EventDef("command", "command", default=True, doc="The widget's command callback")
ENTER = EventDef("<Enter>")
LEAVE = EventDef("<Leave>")
RETURN_DEF = EventDef("<Return>", default=True)
RETURN = EventDef("<Return>")
FOCUS_OUT = EventDef("<FocusOut>")
SCALE_CMD = EventDef("command", "command", default=True, params=("value",), doc="Called with the new value as text")
CHANGED = EventDef("changed", "changed", doc="The bound variable was written")
CHANGED_DEF = EventDef("changed", "changed", default=True, doc="The bound variable was written")
CONFIGURE = EventDef("<Configure>")
CLICK = EventDef("<Button-1>")
CLICK_DEF = EventDef("<Button-1>", default=True)
DOUBLE = EventDef("<Double-Button-1>")

BUTTON_EVENTS = (CMD, ENTER, LEAVE)
ENTRY_EVENTS = (RETURN_DEF, FOCUS_OUT, CHANGED)

# ------------------------------------------------------------------ descriptors

_TTK = "tkinter.ttk"
_TK = "tkinter"


def _ttk(type_name: str, cls: str | None = None) -> tuple[str, str]:
    return f"ttk.{type_name}", f"{_TTK}:{cls or type_name}"


def _tk(type_name: str) -> tuple[str, str]:
    return f"tk.{type_name}", f"{_TK}:{type_name}"


def _build() -> list[WidgetDescriptor]:
    out: list[WidgetDescriptor] = []

    def add(
        ids: tuple[str, str], display: str, category: str, prefix: str, props: tuple[PropertyDef, ...], **kw
    ) -> None:
        out.append(
            WidgetDescriptor(
                type_id=ids[0],
                display=display,
                category=category,
                cls=ids[1],
                name_prefix=prefix,
                properties=props,
                mock=kw.pop("mock", ids[0].split(".")[1].lower()),
                **kw,
            )
        )

    # ------------------------------------------------------------------ ttk

    frame_props = (
        P("padding", "padding", None, A),
        P("relief", "enum", None, A, choices=RELIEF),
        P("borderwidth", "int", None, A, minimum=0),
        P("width", "int", None, A, minimum=0, doc="Requested width when empty"),
        P("height", "int", None, A, minimum=0, doc="Requested height when empty"),
        _style(),
        _cursor(),
        _takefocus(),
    )
    add(_ttk("Frame"), "Frame", "ttk", "frm", frame_props, container="grid", events=(CONFIGURE,), size_hint=(0, 0))
    add(
        _ttk("Labelframe"),
        "LabelFrame",
        "ttk",
        "lfr",
        (
            _text(None),
            P("labelanchor", "enum", None, A, choices=LABELANCHOR),
            P("underline", "int", None, A, minimum=-1),
            *frame_props,
        ),
        container="grid",
        events=(CONFIGURE,),
        initial={"text": "Group"},
        size_hint=(0, 0),
        mock="labelframe",
    )
    add(
        _ttk("Label"),
        "Label",
        "ttk",
        "lbl",
        (
            _text(),
            _textvariable(),
            _image(),
            P("compound", "enum", None, A, choices=COMPOUND),
            P("anchor", "enum", None, A, choices=ANCHOR),
            P("justify", "enum", None, A, choices=JUSTIFY),
            P("width", "int", None, A, doc="Width in average characters"),
            P("wraplength", "int", None, A, minimum=0),
            P("font", "font", None, A),
            P("foreground", "color", None, A),
            P("background", "color", None, A),
            P("padding", "padding", None, A),
            P("relief", "enum", None, A, choices=RELIEF),
            P("underline", "int", None, A, minimum=-1),
            _style(),
            _cursor(),
        ),
        events=(CLICK_DEF, ENTER, LEAVE),
        initial={"text": "Label"},
        size_hint=(0, 17),
    )
    add(
        _ttk("Button"),
        "Button",
        "ttk",
        "btn",
        (
            _text(),
            _textvariable(),
            _image(),
            P("compound", "enum", None, A, choices=COMPOUND),
            P("width", "int", None, A, doc="Width in average characters"),
            P("padding", "padding", None, A),
            P("underline", "int", None, A, minimum=-1),
            P("state", "enum", "normal", B, apply="configure", choices=STATE),
            P("default", "enum", None, B, choices=("normal", "active", "disabled")),
            _style(),
            _cursor(),
            _takefocus(),
        ),
        events=BUTTON_EVENTS,
        initial={"text": "Button"},
        size_hint=(0, 26),
    )
    add(
        _ttk("Entry"),
        "Entry",
        "ttk",
        "ent",
        (
            _textvariable(),
            P("width", "int", 20, A, doc="Width in average characters"),
            P("show", "str", None, A, doc="Character shown instead of the text, e.g. *"),
            P("justify", "enum", None, A, choices=JUSTIFY),
            P("font", "font", None, A),
            P("foreground", "color", None, A),
            P("state", "enum", "normal", B, choices=ENTRY_STATE),
            P("exportselection", "bool", True, B),
            _style(),
            _cursor(),
            _takefocus(),
        ),
        events=ENTRY_EVENTS,
        size_hint=(0, 25),
    )
    check_common = (
        _text(),
        _image(),
        P("compound", "enum", None, A, choices=COMPOUND),
        P("width", "int", None, A),
        P("padding", "padding", None, A),
        P("underline", "int", None, A, minimum=-1),
        P("state", "enum", "normal", B, apply="configure", choices=STATE),
        _style(),
        _cursor(),
        _takefocus(),
    )
    add(
        _ttk("Checkbutton"),
        "Checkbutton",
        "ttk",
        "chk",
        (
            *check_common,
            P("variable", "variable", None, D, var_types=("bool", "int", "str")),
            P("onvalue", "str", None, D),
            P("offvalue", "str", None, D),
        ),
        events=(*BUTTON_EVENTS, CHANGED),
        initial={"text": "Check"},
        size_hint=(0, 21),
    )
    add(
        _ttk("Radiobutton"),
        "Radiobutton",
        "ttk",
        "rad",
        (
            *check_common,
            P("variable", "variable", None, D, var_types=("str", "int")),
            P("value", "str", None, D, doc="Value written to the variable when selected"),
        ),
        events=(*BUTTON_EVENTS, CHANGED),
        initial={"text": "Option"},
        size_hint=(0, 21),
    )
    add(
        _ttk("Combobox"),
        "Combobox",
        "ttk",
        "cmb",
        (
            _textvariable(),
            P("values", "strlist", None, D),
            P("width", "int", 20, A, doc="Width in average characters"),
            P("height", "int", 10, A, doc="Rows shown in the drop-down list"),
            P("justify", "enum", None, A, choices=JUSTIFY),
            P("font", "font", None, A),
            P("foreground", "color", None, A),
            P("state", "enum", "normal", B, choices=ENTRY_STATE),
            P("exportselection", "bool", True, B),
            _style(),
            _cursor(),
            _takefocus(),
        ),
        events=(EventDef("<<ComboboxSelected>>", default=True), RETURN, CHANGED),
        size_hint=(0, 25),
    )
    add(
        _ttk("Spinbox"),
        "Spinbox",
        "ttk",
        "spn",
        (
            _textvariable(),
            P("from_", "float", 0.0, D, label="from"),
            P("to", "float", 0.0, D),
            P("increment", "float", 1.0, D),
            P("values", "strlist", None, D),
            P("format", "str", None, D, doc="printf-style format, e.g. %.2f"),
            P("wrap", "bool", False, B),
            P("width", "int", 20, A),
            P("justify", "enum", None, A, choices=JUSTIFY),
            P("font", "font", None, A),
            P("foreground", "color", None, A),
            P("state", "enum", "normal", B, choices=ENTRY_STATE),
            _style(),
            _cursor(),
            _takefocus(),
        ),
        events=(EventDef("command", "command", default=True), RETURN, CHANGED),
        initial={"from_": 0.0, "to": 100.0},
        size_hint=(0, 25),
    )
    add(
        _ttk("Scale"),
        "Scale",
        "ttk",
        "scl",
        (
            P("orient", "enum", "horizontal", A, choices=ORIENT),
            P("length", "int", 100, A, minimum=0),
            P("from_", "float", 0.0, D, label="from"),
            P("to", "float", 1.0, D),
            P("value", "float", 0.0, D),
            P("variable", "variable", None, D, var_types=("float", "int")),
            _style(),
            _cursor(),
            _takefocus(),
        ),
        events=(SCALE_CMD, CHANGED),
        initial={"to": 100.0},
        size_hint=(100, 21),
    )
    add(
        _ttk("Progressbar"),
        "Progressbar",
        "ttk",
        "prg",
        (
            P("orient", "enum", "horizontal", A, choices=ORIENT),
            P("length", "int", 100, A, minimum=0),
            P("mode", "enum", "determinate", B, choices=("determinate", "indeterminate")),
            P("maximum", "float", 100.0, D),
            P("value", "float", 0.0, D),
            P("variable", "variable", None, D, var_types=("float", "int")),
            _style(),
            _cursor(),
        ),
        initial={"value": 40.0},
        size_hint=(100, 20),
    )
    add(
        _ttk("Treeview"),
        "Treeview",
        "ttk",
        "tree",
        (
            P("columns", "strlist", None, D, doc="Column ids; each also gets a heading of the same text"),
            P("show", "enum", "tree headings", A, choices=("tree headings", "headings", "tree")),
            P("height", "int", 10, A, minimum=1, doc="Visible rows"),
            P("selectmode", "enum", "extended", B, choices=("extended", "browse", "none")),
            P("padding", "padding", None, A),
            _scroll(),
            _style(),
            _cursor(),
            _takefocus(),
        ),
        events=(EventDef("<<TreeviewSelect>>", default=True), DOUBLE, EventDef("<<TreeviewOpen>>")),
        initial={"columns": ["value"], "show": "headings", "scroll": "y"},
        scrollable=True,
        size_hint=(0, 0),
    )
    add(
        _ttk("Notebook"),
        "Notebook",
        "ttk",
        "nb",
        (
            P("width", "int", None, A, minimum=0),
            P("height", "int", None, A, minimum=0),
            P("padding", "padding", None, A),
            _style(),
            _cursor(),
            _takefocus(),
        ),
        events=(EventDef("<<NotebookTabChanged>>", default=True),),
        container="pages",
        page_properties=(
            P("text", "str", "", PG),
            P("underline", "int", None, PG, minimum=-1),
            P("padding", "padding", None, PG),
            P("sticky", "enum", "nsew", PG, choices=STICKY_CHOICES),
            P("state", "enum", "normal", PG, choices=("normal", "disabled", "hidden")),
        ),
        initial_pages=2,
        size_hint=(0, 0),
    )
    add(
        _ttk("Panedwindow"),
        "PanedWindow",
        "ttk",
        "pw",
        (
            P("orient", "enum", "vertical", A, choices=ORIENT),
            P("width", "int", None, A, minimum=0),
            P("height", "int", None, A, minimum=0),
            _style(),
            _cursor(),
        ),
        events=(CONFIGURE,),
        container="pages",
        page_properties=(P("weight", "int", 0, PG, minimum=0),),
        initial={"orient": "horizontal"},
        initial_pages=2,
        size_hint=(0, 0),
        mock="panedwindow",
    )
    add(
        _ttk("Separator"),
        "Separator",
        "ttk",
        "sep",
        (P("orient", "enum", "horizontal", A, choices=ORIENT), _style(), _cursor()),
        size_hint=(2, 2),
    )
    add(_ttk("Sizegrip"), "Sizegrip", "ttk", "grip", (_style(), _cursor()), size_hint=(16, 16))

    # ------------------------------------------------------------------- tk

    tk_frame = (
        P("background", "color", None, A, label="bg"),
        *_tk_border(),
        P("padx", "int", None, A, minimum=0),
        P("pady", "int", None, A, minimum=0),
        P("width", "int", None, A, minimum=0),
        P("height", "int", None, A, minimum=0),
        P("highlightthickness", "int", None, A, minimum=0),
        _cursor(),
        _takefocus(),
    )
    add(_tk("Frame"), "Frame", "tk", "frm", tk_frame, container="grid", events=(CONFIGURE,), size_hint=(0, 0))
    add(
        _tk("LabelFrame"),
        "LabelFrame",
        "tk",
        "lfr",
        (
            _text(None),
            P("labelanchor", "enum", None, A, choices=LABELANCHOR),
            P("foreground", "color", None, A, label="fg"),
            P("font", "font", None, A),
            *tk_frame,
        ),
        container="grid",
        events=(CONFIGURE,),
        initial={"text": "Group"},
        size_hint=(0, 0),
        mock="labelframe",
    )
    tk_label_common = (
        _text(),
        _textvariable(),
        _image(),
        P("compound", "enum", None, A, choices=COMPOUND),
        P("anchor", "enum", None, A, choices=ANCHOR),
        P("justify", "enum", None, A, choices=JUSTIFY),
        P("width", "int", None, A),
        P("height", "int", None, A),
        P("wraplength", "int", None, A, minimum=0),
        P("font", "font", None, A),
        P("padx", "int", None, A, minimum=0),
        P("pady", "int", None, A, minimum=0),
        P("underline", "int", None, A, minimum=-1),
    )
    add(
        _tk("Label"),
        "Label",
        "tk",
        "lbl",
        (*tk_label_common, *_common_tk()),
        events=(CLICK_DEF, ENTER, LEAVE),
        initial={"text": "Label"},
        size_hint=(0, 21),
        mock="label",
    )
    add(
        _tk("Button"),
        "Button",
        "tk",
        "btn",
        (
            *tk_label_common,
            P("state", "enum", "normal", B, choices=("normal", "active", "disabled")),
            P("activebackground", "color", None, A),
            P("activeforeground", "color", None, A),
            P("overrelief", "enum", None, A, choices=RELIEF),
            *_common_tk(),
        ),
        events=BUTTON_EVENTS,
        initial={"text": "Button"},
        size_hint=(0, 28),
        mock="tkbutton",
    )
    add(
        _tk("Entry"),
        "Entry",
        "tk",
        "ent",
        (
            _textvariable(),
            P("width", "int", 20, A),
            P("show", "str", None, A),
            P("justify", "enum", None, A, choices=JUSTIFY),
            P("font", "font", None, A),
            P("state", "enum", "normal", B, choices=ENTRY_STATE),
            P("insertbackground", "color", None, A),
            P("exportselection", "bool", True, B),
            *_common_tk(),
        ),
        events=ENTRY_EVENTS,
        size_hint=(0, 21),
        mock="entry",
    )
    add(
        _tk("Text"),
        "Text",
        "tk",
        "txt",
        (
            P("width", "int", 80, A, minimum=1, doc="Width in average characters"),
            P("height", "int", 24, A, minimum=1, doc="Height in lines"),
            P("wrap", "enum", "char", A, choices=("none", "char", "word")),
            P("font", "font", None, A),
            P("padx", "int", None, A, minimum=0),
            P("pady", "int", None, A, minimum=0),
            P("state", "enum", "normal", B, choices=STATE),
            P("undo", "bool", False, B),
            P("insertbackground", "color", None, A),
            P("exportselection", "bool", True, B),
            _scroll(),
            *_common_tk(),
        ),
        events=(EventDef("<<Modified>>", default=True), EventDef("<KeyRelease>"), FOCUS_OUT),
        initial={"width": 40, "height": 10, "scroll": "y"},
        scrollable=True,
        size_hint=(0, 0),
    )
    tk_check_common = (
        *tk_label_common,
        P("state", "enum", "normal", B, choices=("normal", "active", "disabled")),
        P("selectcolor", "color", None, A),
        P("indicatoron", "bool", True, A),
        *_common_tk(),
    )
    add(
        _tk("Checkbutton"),
        "Checkbutton",
        "tk",
        "chk",
        (
            *tk_check_common,
            P("variable", "variable", None, D, var_types=("bool", "int", "str")),
            P("onvalue", "str", None, D),
            P("offvalue", "str", None, D),
        ),
        events=(*BUTTON_EVENTS, CHANGED),
        initial={"text": "Check"},
        size_hint=(0, 21),
        mock="checkbutton",
    )
    add(
        _tk("Radiobutton"),
        "Radiobutton",
        "tk",
        "rad",
        (
            *tk_check_common,
            P("variable", "variable", None, D, var_types=("str", "int")),
            P("value", "str", None, D),
        ),
        events=(*BUTTON_EVENTS, CHANGED),
        initial={"text": "Option"},
        size_hint=(0, 21),
        mock="radiobutton",
    )
    add(
        _tk("Spinbox"),
        "Spinbox",
        "tk",
        "spn",
        (
            _textvariable(),
            P("from_", "float", 0.0, D, label="from"),
            P("to", "float", 0.0, D),
            P("increment", "float", 1.0, D),
            P("values", "strlist", None, D),
            P("format", "str", None, D),
            P("wrap", "bool", False, B),
            P("width", "int", 20, A),
            P("justify", "enum", None, A, choices=JUSTIFY),
            P("font", "font", None, A),
            P("state", "enum", "normal", B, choices=ENTRY_STATE),
            *_common_tk(),
        ),
        events=(EventDef("command", "command", default=True), RETURN, CHANGED),
        initial={"from_": 0.0, "to": 100.0},
        size_hint=(0, 21),
        mock="spinbox",
    )
    add(
        _tk("Scale"),
        "Scale",
        "tk",
        "scl",
        (
            P("orient", "enum", "vertical", A, choices=ORIENT),
            P("length", "int", 100, A, minimum=0),
            P("from_", "float", 0.0, D, label="from"),
            P("to", "float", 100.0, D),
            P("resolution", "float", 1.0, D),
            P("tickinterval", "float", 0.0, A),
            P("label", "str", None, A),
            P("showvalue", "bool", True, A),
            P("variable", "variable", None, D, var_types=("float", "int")),
            P("state", "enum", "normal", B, choices=("normal", "active", "disabled")),
            *_common_tk(),
        ),
        events=(SCALE_CMD, CHANGED),
        initial={"orient": "horizontal"},
        size_hint=(100, 42),
        mock="tkscale",
    )
    add(
        _tk("Listbox"),
        "Listbox",
        "tk",
        "lst",
        (
            P("listvariable", "variable", None, D, var_types=("str",)),
            P("height", "int", 10, A, minimum=0, doc="Visible lines"),
            P("width", "int", 20, A, minimum=0, doc="Width in average characters"),
            P("selectmode", "enum", "browse", B, choices=("browse", "single", "multiple", "extended")),
            P("activestyle", "enum", None, A, choices=("dotbox", "none", "underline")),
            P("font", "font", None, A),
            P("selectbackground", "color", None, A),
            P("exportselection", "bool", True, B),
            P("state", "enum", "normal", B, choices=STATE),
            _scroll(),
            *_common_tk(),
        ),
        events=(EventDef("<<ListboxSelect>>", default=True), DOUBLE),
        initial={"scroll": "y"},
        scrollable=True,
        size_hint=(0, 0),
    )
    add(
        _tk("Canvas"),
        "Canvas",
        "tk",
        "cnv",
        (
            P("width", "int", None, A, minimum=0, doc="Pixels (tk's default is 10c, which depends on DPI)"),
            P("height", "int", None, A, minimum=0, doc="Pixels (tk's default is 7c)"),
            P("scrollregion", "str", None, B, doc="x1 y1 x2 y2"),
            P("highlightthickness", "int", None, A, minimum=0),
            _scroll(),
            *_common_tk(fg=False),
        ),
        events=(CLICK_DEF, EventDef("<B1-Motion>"), EventDef("<ButtonRelease-1>"), CONFIGURE),
        initial={"width": 200, "height": 150, "background": "#ffffff"},
        scrollable=True,
        size_hint=(0, 0),
    )
    add(
        ("plot.Plot", PLOT_CLASS),
        "Plot (matplotlib)",
        "Plot",
        "plot",
        (
            P("width", "int", 480, A, minimum=50, doc="Figure width in pixels"),
            P("height", "int", 320, A, minimum=50, doc="Figure height in pixels"),
            P("dpi", "int", 100, A, minimum=10, doc="Figure resolution (dots per inch)"),
            P("toolbar", "bool", False, B, doc="Show matplotlib's pan/zoom/save toolbar under the plot"),
            P("rows", "int", 1, D, minimum=1, maximum=6, doc="Subplot rows: self.<name>.axes holds rows x cols axes"),
            P("cols", "int", 1, D, minimum=1, maximum=6, doc="Subplot columns"),
            P("title", "str", "", D, doc="Axes title (figure title with several subplots)"),
            P("xlabel", "str", "", D),
            P("ylabel", "str", "", D),
            P("grid", "bool", False, A, doc="Grid lines on every axes"),
            P("logx", "bool", False, D, doc="Logarithmic x axis"),
            P("logy", "bool", False, D, doc="Logarithmic y axis"),
        ),
        events=(CONFIGURE,),
        requires=("tkinter", "matplotlib", "matplotlib.backends.backend_tkagg", "matplotlib.figure"),
        pyi_hints={"hiddenimports": ("matplotlib.backends.backend_tkagg",)},
        size_hint=(480, 320),
        mock="plot",
        doc="A matplotlib figure. In logic: self.<name>.ax.plot(x, y) then self.<name>.redraw().",
    )
    return out


BUILTIN_DESCRIPTORS: tuple[WidgetDescriptor, ...] = tuple(_build())


def builtin_registry() -> WidgetRegistry:
    """A new registry holding every built-in widget type."""
    return WidgetRegistry(BUILTIN_DESCRIPTORS)
