"""Schema versioning and migration for TkStudio documents.

Each document kind has a current schema number. Loading runs registered
migrations one step at a time (n -> n+1) on the raw dict before parsing, so the
model classes only ever parse the current schema. Documents newer than this
build are refused with :class:`SchemaVersionError` instead of being guessed at.

Register a migration when a schema changes::

    @migration("form", 1)
    def _form_1_to_2(doc: dict) -> dict:
        ...
        return doc
"""

from __future__ import annotations

import copy
from collections.abc import Callable
from typing import Any

from .errors import SchemaError, SchemaVersionError
from .form import FORM_SCHEMA, Form
from .project import PROJECT_SCHEMA, Project

__all__ = [
    "CURRENT",
    "load_form_dict",
    "load_project_dict",
    "migrate",
    "migration",
]

Migration = Callable[[dict[str, Any]], dict[str, Any]]

CURRENT: dict[str, int] = {"form": FORM_SCHEMA, "project": PROJECT_SCHEMA}
_MIGRATIONS: dict[str, dict[int, Migration]] = {kind: {} for kind in CURRENT}


def migration(kind: str, from_version: int) -> Callable[[Migration], Migration]:
    """Register ``fn`` to upgrade ``kind`` documents from ``from_version`` to ``from_version + 1``."""

    def register(fn: Migration) -> Migration:
        if kind not in _MIGRATIONS:
            raise ValueError(f"unknown document kind {kind!r}")
        if from_version in _MIGRATIONS[kind]:
            raise ValueError(f"duplicate {kind} migration from schema {from_version}")
        _MIGRATIONS[kind][from_version] = fn
        return fn

    return register


def migrate(kind: str, doc: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    """Return ``(doc at current schema, changed)``. The input is not modified."""
    if kind not in CURRENT:
        raise ValueError(f"unknown document kind {kind!r}")
    if not isinstance(doc, dict):
        raise SchemaError("expected an object at the document root")
    version = doc.get("schema")
    if isinstance(version, bool) or not isinstance(version, int) or version < 0:
        raise SchemaError("missing or invalid schema version", "schema")
    target = CURRENT[kind]
    if version > target:
        raise SchemaVersionError(
            f"this {kind} uses schema {version}, but this TkStudio supports up to {target}; update TkStudio to open it",
            "schema",
        )
    if version == target:
        return doc, False
    out = copy.deepcopy(doc)
    while version < target:
        step = _MIGRATIONS[kind].get(version)
        if step is None:
            raise SchemaError(f"no migration for {kind} schema {version} -> {version + 1}", "schema")
        out = step(out)
        version += 1
        out["schema"] = version
    return out, True


def load_form_dict(doc: dict[str, Any]) -> tuple[Form, bool]:
    """Migrate and parse a form document. Returns ``(form, migrated)``."""
    current, changed = migrate("form", doc)
    return Form.from_dict(current), changed


def load_project_dict(doc: dict[str, Any]) -> tuple[Project, bool]:
    """Migrate and parse a project document. Returns ``(project, migrated)``."""
    current, changed = migrate("project", doc)
    return Project.from_dict(current), changed
