from tkstudio.model import EventBinding, GridCell, Project, Variable, WidgetNode, validate_form, validate_project
from tkstudio.model.validation import has_errors


def codes(problems):
    return sorted(p.code for p in problems)


def test_valid_form_has_no_problems(form):
    assert validate_form(form) == []


def test_duplicate_and_invalid_names(form):
    form.find_by_name("btn_cancel").name = "btn_ok"
    form.find_by_name("lbl_name").name = "class"
    form.find_by_name("ent_name").name = "var_x"
    assert codes(validate_form(form)) == ["name-duplicate", "name-invalid", "name-reserved"]


def test_duplicate_uid(form):
    form.find_by_name("btn_cancel").uid = form.find_by_name("btn_ok").uid
    form.find_by_name("btn_cancel").grid = GridCell(0, 1)
    assert "uid-duplicate" in codes(validate_form(form))


def test_grid_overlap_and_bad_values(form):
    form.find_by_name("btn_cancel").grid = GridCell(0, 0)
    assert "grid-overlap" in codes(validate_form(form))
    form.find_by_name("btn_cancel").grid = GridCell(0, 1, sticky="nn", rowspan=0)
    c = codes(validate_form(form))
    assert "grid-sticky" in c and "grid-span" in c


def test_span_overlap_detected(form):
    frame = form.find_by_name("frm_buttons")
    frame.children[0].grid = GridCell(0, 0, columnspan=2)
    assert "grid-overlap" in codes(validate_form(form))


def test_children_beyond_grid_def_warns(form):
    form.find_by_name("btn_cancel").grid = GridCell(0, 5)
    problems = validate_form(form)
    assert codes(problems) == ["grid-undeclared-track"]
    assert not has_errors(problems)


def test_non_container_with_children(form):
    lbl = form.find_by_name("lbl_name")
    lbl.children.append(WidgetNode(type="ttk.Label", name="inner", grid=GridCell()))
    assert "not-container" in codes(validate_form(form))


def test_variables(form):
    form.variables.append(Variable("freq_mhz", "float", 1.0))
    form.variables.append(Variable("items", "list", [], tk=True))
    form.variables.append(Variable("count", "int", 1.5))
    form.variables.append(Variable("flag", "bool", 1))
    c = codes(validate_form(form))
    assert c == ["var-default", "var-default", "var-duplicate", "var-tk-type"]


def test_float_variable_accepts_int_default(form):
    form.variables.append(Variable("gain", "float", 3))
    assert validate_form(form) == []


def test_handlers(form):
    ok = form.find_by_name("btn_ok")
    ok.events["command"] = EventBinding("on ok")
    assert "handler-name" in codes(validate_form(form))
    ok.events["command"] = EventBinding("ent_name")
    assert "handler-clash" in codes(validate_form(form))


def test_project_validation(form):
    pr = Project(name=" ", package="My-App", python=">=3.9", forms=["a", "a"])
    pr.export["windows"].mode = "zip"
    pr.export["linux"].data_files.append(("../secret.txt", "x"))
    c = codes(validate_project(pr))
    assert c == ["data-file", "export-mode", "form-duplicate", "package-name", "project-name", "python-spec"]


def test_project_with_forms(form):
    pr = Project(name="Demo", package="demo", entry_form="main", forms=["forms/main.form.json"])
    assert validate_project(pr, {"main": form}) == []
    assert "entry-form" in codes(validate_project(pr, {}))
    form.meta.kind = "dialog"
    assert "entry-kind" in codes(validate_project(pr, {"main": form}))
