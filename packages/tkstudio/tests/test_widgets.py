import pytest

from tkstudio.widgets import BUILTIN_DESCRIPTORS, PropertyDef, WidgetDescriptor, WidgetRegistry, builtin_registry
from tkstudio.widgets.descriptor import EventDef
from tkstudio.widgets.sizes import FixedMetrics, natural_size, parse_padding

TK_DESCRIPTORS = [d for d in BUILTIN_DESCRIPTORS if d.category in ("tk", "ttk")]

V1_TYPES = {
    "ttk.Frame",
    "ttk.Labelframe",
    "ttk.Label",
    "ttk.Button",
    "ttk.Entry",
    "ttk.Checkbutton",
    "ttk.Radiobutton",
    "ttk.Combobox",
    "ttk.Spinbox",
    "ttk.Scale",
    "ttk.Progressbar",
    "ttk.Treeview",
    "ttk.Notebook",
    "ttk.Panedwindow",
    "ttk.Separator",
    "ttk.Sizegrip",
    "tk.Frame",
    "tk.LabelFrame",
    "tk.Label",
    "tk.Button",
    "tk.Entry",
    "tk.Text",
    "tk.Checkbutton",
    "tk.Radiobutton",
    "tk.Spinbox",
    "tk.Scale",
    "tk.Listbox",
    "tk.Canvas",
}


def test_builtin_set_covers_spec():
    reg = builtin_registry()
    assert {d.type_id for d in reg} == V1_TYPES | {"plot.Plot"}


@pytest.mark.parametrize("desc", TK_DESCRIPTORS, ids=lambda d: d.type_id)
def test_descriptor_consistency(desc):
    assert desc.category in ("tk", "ttk")
    assert desc.name_prefix.isidentifier()
    assert desc.cls.startswith(("tkinter:", "tkinter.ttk:"))
    for key in desc.initial:
        assert desc.prop(key) is not None, f"initial {key} is not a property"
    for pd in desc.properties:
        if pd.type == "enum" and pd.default is not None:
            assert pd.default in pd.choices
        if pd.type == "variable":
            assert pd.var_types
    if desc.has_pages:
        assert desc.page_properties and desc.initial_pages >= 1
    if desc.scrollable:
        assert desc.prop("scroll") is not None


DEFAULT_EVENTS = {
    "ttk.Button": "command",
    "tk.Button": "command",
    "ttk.Checkbutton": "command",
    "ttk.Radiobutton": "command",
    "ttk.Entry": "<Return>",
    "ttk.Combobox": "<<ComboboxSelected>>",
    "ttk.Scale": "command",
    "ttk.Spinbox": "command",
    "tk.Listbox": "<<ListboxSelect>>",
    "ttk.Treeview": "<<TreeviewSelect>>",
    "ttk.Notebook": "<<NotebookTabChanged>>",
}


@pytest.mark.parametrize(("type_id", "event"), DEFAULT_EVENTS.items())
def test_default_events_match_spec(type_id, event):
    assert builtin_registry().get(type_id).default_event.name == event


def test_registry_unknown_type_falls_back():
    reg = builtin_registry()
    desc = reg.get("mywidgets.Gauge")
    assert desc.category == "Custom" and desc.display == "Gauge"
    assert not reg.known("mywidgets.Gauge")
    with pytest.raises(ValueError):
        reg.register(reg.get("ttk.Button"))


def test_registry_search_and_categories():
    reg = builtin_registry()
    assert {d.type_id for d in reg.search("combo")} == {"ttk.Combobox"}
    cats = reg.by_category()
    assert len(cats["ttk"]) == 16 and len(cats["tk"]) == 12
    assert [d.type_id for d in cats["Plot"]] == ["plot.Plot"] and cats["Custom"] == []


def test_descriptor_validation():
    with pytest.raises(ValueError):
        PropertyDef("x", "nonsense")
    with pytest.raises(ValueError):
        PropertyDef("x", "enum")
    with pytest.raises(ValueError):
        WidgetDescriptor(
            "a.B", "B", "tk", "a:B", "b", events=(EventDef("x", default=True), EventDef("y", default=True))
        )
    with pytest.raises(ValueError):
        WidgetRegistry([WidgetDescriptor("a.B", "B", "tk", "a:B", "b", container="weird")])


def test_tk_option_names():
    assert builtin_registry().get("ttk.Spinbox").prop("from_").tk_option == "from"


def test_parse_padding():
    assert parse_padding(None) == (0, 0, 0, 0)
    assert parse_padding(5) == (5, 5, 5, 5)
    assert parse_padding("5 10") == (5, 10, 5, 10)
    assert parse_padding("1 2 3") == (1, 2, 3, 2)
    assert parse_padding([1, 2, 3, 4]) == (1, 2, 3, 4)
    assert parse_padding("x") == (0, 0, 0, 0)


def test_natural_sizes():
    reg = builtin_registry()
    m = FixedMetrics(avg_char=7, line_height=15)
    entry = natural_size(reg.get("ttk.Entry"), {}, m)
    wide = natural_size(reg.get("ttk.Entry"), {"width": 40}, m)
    assert wide[0] - entry[0] == 20 * 7
    short = natural_size(reg.get("ttk.Label"), {"text": "ab"}, m)
    longer = natural_size(reg.get("ttk.Label"), {"text": "abcd"}, m)
    assert longer[0] - short[0] == 14
    assert natural_size(reg.get("ttk.Label"), {"text": "a\nb"}, m)[1] > short[1]
    h = natural_size(reg.get("ttk.Progressbar"), {}, m)
    v = natural_size(reg.get("ttk.Progressbar"), {"orient": "vertical"}, m)
    assert h == (v[1], v[0])
    plain = natural_size(reg.get("tk.Listbox"), {}, m)
    scrolled = natural_size(reg.get("tk.Listbox"), {"scroll": "both"}, m)
    assert (scrolled[0] - plain[0], scrolled[1] - plain[1]) == (16, 16)
    assert natural_size(reg.get("custom.X"), {}, m) == (80, 24)
