"""Exceptions raised by the model layer."""

from __future__ import annotations


class ModelError(Exception):
    """Base class for model errors."""


class SchemaError(ModelError):
    """A document does not match the expected structure.

    ``path`` points at the offending location, e.g. ``root.children[2].grid.row``.
    """

    def __init__(self, message: str, path: str = "") -> None:
        self.path = path
        super().__init__(f"{path}: {message}" if path else message)


class SchemaVersionError(SchemaError):
    """A document was written by a newer TkStudio than this one."""


class NotFoundError(ModelError):
    """A uid, name or form id does not exist."""
