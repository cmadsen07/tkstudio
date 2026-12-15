"""TkStudio document model: Qt-free, tkinter-free, fully testable."""

from .errors import ModelError, NotFoundError, SchemaError, SchemaVersionError
from .form import (
    FORM_SCHEMA,
    EventBinding,
    Form,
    FormMeta,
    GridCell,
    GridDef,
    TrackDef,
    Variable,
    WidgetNode,
)
from .ids import is_uid, new_uid
from .io import ProjectFolder, atomic_write_text
from .menu import MENU_KINDS, MenuItem
from .project import PROJECT_SCHEMA, EditorSettings, ExportProfile, Project, VersionInfo
from .schema import load_form_dict, load_project_dict, migrate, migration
from .validation import Problem, has_errors, validate_form, validate_project

__all__ = [
    "FORM_SCHEMA",
    "MENU_KINDS",
    "PROJECT_SCHEMA",
    "EditorSettings",
    "EventBinding",
    "ExportProfile",
    "Form",
    "FormMeta",
    "GridCell",
    "GridDef",
    "MenuItem",
    "ModelError",
    "NotFoundError",
    "Problem",
    "Project",
    "ProjectFolder",
    "SchemaError",
    "SchemaVersionError",
    "TrackDef",
    "Variable",
    "VersionInfo",
    "WidgetNode",
    "atomic_write_text",
    "has_errors",
    "is_uid",
    "load_form_dict",
    "load_project_dict",
    "migrate",
    "migration",
    "new_uid",
    "validate_form",
    "validate_project",
]
