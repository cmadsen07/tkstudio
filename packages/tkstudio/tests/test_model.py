import copy

import pytest

from tkstudio.model import Form, GridCell, NotFoundError, Project, SchemaError
from tkstudio.model.form import WidgetNode


def test_form_roundtrip_is_lossless(form):
    data = form.to_dict()
    again = Form.from_dict(copy.deepcopy(data))
    assert again == form
    assert again.to_dict() == data


def test_unknown_keys_are_preserved(form):
    data = form.to_dict()
    data["future_top"] = {"x": 1}
    data["root"]["children"][0]["future_widget"] = [1, 2]
    again = Form.from_dict(data)
    out = again.to_dict()
    assert out["future_top"] == {"x": 1}
    assert out["root"]["children"][0]["future_widget"] == [1, 2]


def test_pad_tuple_roundtrip(form):
    data = form.to_dict()
    assert data["root"]["children"][1]["grid"]["padx"] == [4, 0]
    assert Form.from_dict(data).find_by_name("ent_name").grid.padx == (4, 0)


def test_queries(form):
    ok = form.find_by_name("btn_ok")
    assert form.find(ok.uid) is ok
    assert form.parent_of(ok.uid).name == "frm_buttons"
    assert form.parent_of(form.root.uid) is None
    assert form.unique_name("btn_ok") == "btn_ok_2"
    assert form.unique_name("btn_new") == "btn_new"
    assert [n.name for n in form.widgets()] == [
        "frm_root",
        "lbl_name",
        "ent_name",
        "frm_buttons",
        "btn_ok",
        "btn_cancel",
    ]
    with pytest.raises(NotFoundError):
        form.find("nope")


def test_clone_with_new_uids(form):
    frame = form.find_by_name("frm_buttons")
    dup = frame.clone(new_uids=True)
    old = {n.uid for n, _, _ in frame.walk()}
    new = {n.uid for n, _, _ in dup.walk()}
    assert not old & new
    assert [n.name for n, _, _ in dup.walk()] == [n.name for n, _, _ in frame.walk()]


def test_handlers_index(form):
    ok = form.find_by_name("btn_ok")
    from tkstudio.model import EventBinding

    ok.events["command"] = EventBinding("on_ok")
    form.find_by_name("btn_cancel").events["command"] = EventBinding("on_ok")
    assert sorted(e for _, e in form.handlers()["on_ok"]) == ["command", "command"]


@pytest.mark.parametrize(
    "mutate, path",
    [
        (lambda d: d["root"]["children"][0]["grid"].__setitem__("row", "1"), "root.children[0].grid.row"),
        (lambda d: d["root"]["children"][0]["grid"].__setitem__("row", True), "root.children[0].grid.row"),
        (lambda d: d["root"].pop("uid"), "root.uid"),
        (lambda d: d["form"].__setitem__("size", [1]), "form.size"),
        (lambda d: d["root"]["children"][1]["grid"].__setitem__("padx", [1, 2, 3]), "root.children[1].grid.padx"),
        (lambda d: d["variables"][0].pop("default"), "variables[0].default"),
    ],
)
def test_schema_errors_report_path(form, mutate, path):
    data = form.to_dict()
    mutate(data)
    with pytest.raises(SchemaError) as info:
        Form.from_dict(data)
    assert info.value.path == path


def test_project_defaults_and_roundtrip():
    pr = Project(name="Demo", package="demo", forms=["forms/main.form.json"])
    assert set(pr.export) == {"windows", "linux"}
    assert pr.export["windows"].mode == "onefile"
    assert pr.export["linux"].mode == "onedir"
    pr.export["windows"].data_files.append(("assets/logo.png", "assets"))
    data = pr.to_dict()
    again = Project.from_dict(data)
    assert again == pr
    assert again.export["windows"].data_files == [("assets/logo.png", "assets")]


def test_grid_cells():
    assert sorted(GridCell(1, 2, rowspan=2, columnspan=2).cells()) == [(1, 2), (1, 3), (2, 2), (2, 3)]


def test_widget_without_grid_def_has_no_children_key():
    node = WidgetNode(type="ttk.Label", name="lbl")
    assert "children" not in node.to_dict()
