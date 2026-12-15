import pytest

from tkstudio.model import SchemaError, SchemaVersionError, load_form_dict, migrate
from tkstudio.model import schema as schema_mod


def test_current_schema_passes_through(form):
    data = form.to_dict()
    out, changed = migrate("form", data)
    assert out is data and not changed


def test_newer_schema_refused(form):
    data = form.to_dict()
    data["schema"] = 99
    with pytest.raises(SchemaVersionError):
        load_form_dict(data)


@pytest.mark.parametrize("bad", [None, "1", True, -1])
def test_invalid_schema_value(form, bad):
    data = form.to_dict()
    data["schema"] = bad
    with pytest.raises(SchemaError):
        migrate("form", data)


def test_migration_chain_runs_in_order(monkeypatch, form):
    """Simulate a schema bump: v0 docs named the class key 'class_name'."""
    monkeypatch.setattr(schema_mod, "_MIGRATIONS", {"form": {}, "project": {}})

    @schema_mod.migration("form", 0)
    def _0_to_1(doc):
        doc["form"]["class"] = doc["form"].pop("class_name")
        return doc

    data = form.to_dict()
    data["schema"] = 0
    data["form"]["class_name"] = data["form"].pop("class")
    original = repr(data)
    loaded, changed = load_form_dict(data)
    assert changed
    assert loaded == form
    assert repr(data) == original  # input untouched


def test_missing_migration_step(monkeypatch, form):
    monkeypatch.setattr(schema_mod, "_MIGRATIONS", {"form": {}, "project": {}})
    data = form.to_dict()
    data["schema"] = 0
    with pytest.raises(SchemaError, match="no migration"):
        migrate("form", data)


def test_duplicate_registration_rejected(monkeypatch):
    monkeypatch.setattr(schema_mod, "_MIGRATIONS", {"form": {}, "project": {}})
    schema_mod.migration("form", 0)(lambda d: d)
    with pytest.raises(ValueError):
        schema_mod.migration("form", 0)(lambda d: d)
