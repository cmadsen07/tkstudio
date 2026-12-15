import json
import os

import pytest

from tkstudio.model import Form, NotFoundError, ProjectFolder, SchemaError, SchemaVersionError
from tkstudio.model.io import atomic_write_text


def test_create_layout(tmp_path):
    folder = ProjectFolder.create(tmp_path / "proj", "My App")
    root = folder.root
    assert folder.project.package == "my_app"
    assert (root / "my_app.tkproj").is_file()
    assert (root / "forms" / "main.form.json").is_file()
    for rel in ("src/my_app/__init__.py", "src/my_app/ui/__init__.py", "src/my_app/logic/__init__.py"):
        assert (root / rel).is_file()
    assert (root / "assets").is_dir()
    assert "!.tkstudio/imports.lock.json" in (root / ".gitignore").read_text()
    assert folder.validate() == []


def test_create_refuses_existing_project(tmp_path):
    ProjectFolder.create(tmp_path, "A", "a")
    with pytest.raises(FileExistsError):
        ProjectFolder.create(tmp_path, "B", "b")


def test_create_rejects_bad_package(tmp_path):
    with pytest.raises(ValueError):
        ProjectFolder.create(tmp_path, "A", "1bad")


def test_save_open_roundtrip(tmp_path, form):
    folder = ProjectFolder.create(tmp_path, "Demo", "demo")
    folder.forms["main"] = form
    folder.add_form(Form.new("settings", kind="dialog"))
    folder.save()
    first = {p: p.read_bytes() for p in tmp_path.rglob("*.json")} | {
        folder.project_file: folder.project_file.read_bytes()
    }

    again = ProjectFolder.open(tmp_path)
    assert again.forms["main"] == form
    assert again.forms["settings"].meta.class_name == "SettingsForm"
    assert again.form_paths["settings"] == "forms/settings.form.json"
    assert again.migrated == set()
    again.save()
    second = {p: p.read_bytes() for p in first}
    assert first == second, "save after open must be byte-identical"


def test_files_use_lf_and_trailing_newline(tmp_path):
    folder = ProjectFolder.create(tmp_path, "Demo", "demo")
    raw = folder.project_file.read_bytes()
    assert b"\r\n" not in raw and raw.endswith(b"}\n")


def test_open_by_file_and_errors(tmp_path):
    folder = ProjectFolder.create(tmp_path, "Demo", "demo")
    assert ProjectFolder.open(folder.project_file).project.name == "Demo"
    with pytest.raises(NotFoundError):
        ProjectFolder.open(tmp_path / "forms")
    (tmp_path / "other.tkproj").write_text("{}")
    with pytest.raises(NotFoundError, match="several"):
        ProjectFolder.open(tmp_path)


def test_open_reports_bad_form(tmp_path):
    folder = ProjectFolder.create(tmp_path, "Demo", "demo")
    path = folder.form_file("main")
    path.write_text("{ not json")
    with pytest.raises(SchemaError) as info:
        ProjectFolder.open(tmp_path)
    assert "forms/main.form.json" in str(info.value)


def test_open_refuses_newer_schema(tmp_path):
    folder = ProjectFolder.create(tmp_path, "Demo", "demo")
    data = json.loads(folder.project_file.read_text())
    data["schema"] = 42
    folder.project_file.write_text(json.dumps(data))
    with pytest.raises(SchemaVersionError):
        ProjectFolder.open(tmp_path)


def test_form_paths_cannot_escape(tmp_path):
    folder = ProjectFolder.create(tmp_path, "Demo", "demo")
    data = json.loads(folder.project_file.read_text())
    data["forms"] = ["../evil.form.json"]
    folder.project_file.write_text(json.dumps(data))
    with pytest.raises(SchemaError):
        ProjectFolder.open(tmp_path)


def test_duplicate_form_id_rejected(tmp_path):
    folder = ProjectFolder.create(tmp_path, "Demo", "demo")
    (tmp_path / "forms" / "copy.form.json").write_bytes(folder.form_file("main").read_bytes())
    data = json.loads(folder.project_file.read_text())
    data["forms"].append("forms/copy.form.json")
    folder.project_file.write_text(json.dumps(data))
    with pytest.raises(SchemaError, match="used by both"):
        ProjectFolder.open(tmp_path)


def test_remove_form(tmp_path):
    folder = ProjectFolder.create(tmp_path, "Demo", "demo")
    folder.add_form(Form.new("about", kind="dialog"))
    folder.save()
    with pytest.raises(ValueError):
        folder.remove_form("main")
    path = folder.form_file("about")
    folder.remove_form("about", delete_file=True)
    folder.save()
    assert not path.exists()
    assert ProjectFolder.open(tmp_path).project.forms == ["forms/main.form.json"]


def test_atomic_write_leaves_no_temp_on_failure(tmp_path, monkeypatch):
    target = tmp_path / "x.json"
    target.write_text("old")

    def boom(src, dst):
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(OSError):
        atomic_write_text(target, "new")
    assert target.read_text() == "old"
    assert [p.name for p in tmp_path.iterdir()] == ["x.json"]
