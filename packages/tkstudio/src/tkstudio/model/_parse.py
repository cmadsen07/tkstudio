"""Small typed readers for JSON documents.

Every reader takes the containing mapping, a key and the path of the mapping,
and raises :class:`SchemaError` with a precise path on mismatch. Booleans are
never accepted where numbers are expected (``True`` is an ``int`` in Python).
"""

from __future__ import annotations

from typing import Any

from .errors import SchemaError

_MISSING = object()


def join(path: str, key: str | int) -> str:
    if isinstance(key, int):
        return f"{path}[{key}]"
    return f"{path}.{key}" if path else key


def require_mapping(value: Any, path: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise SchemaError(f"expected an object, got {type(value).__name__}", path)
    return value


def require_list(value: Any, path: str) -> list[Any]:
    if not isinstance(value, list):
        raise SchemaError(f"expected a list, got {type(value).__name__}", path)
    return value


def _get(data: dict[str, Any], key: str, default: Any, path: str) -> Any:
    if key in data:
        return data[key]
    if default is _MISSING:
        raise SchemaError("required field is missing", join(path, key))
    return default


def get_str(data: dict[str, Any], key: str, path: str, default: Any = _MISSING) -> Any:
    value = _get(data, key, default, path)
    if value is default and default is not _MISSING:
        return value
    if not isinstance(value, str):
        raise SchemaError(f"expected a string, got {type(value).__name__}", join(path, key))
    return value


def get_int(data: dict[str, Any], key: str, path: str, default: Any = _MISSING) -> Any:
    value = _get(data, key, default, path)
    if value is default and default is not _MISSING:
        return value
    if isinstance(value, bool) or not isinstance(value, int):
        raise SchemaError(f"expected an integer, got {type(value).__name__}", join(path, key))
    return value


def get_bool(data: dict[str, Any], key: str, path: str, default: Any = _MISSING) -> Any:
    value = _get(data, key, default, path)
    if value is default and default is not _MISSING:
        return value
    if not isinstance(value, bool):
        raise SchemaError(f"expected true/false, got {type(value).__name__}", join(path, key))
    return value


def get_mapping(data: dict[str, Any], key: str, path: str, default: Any = _MISSING) -> Any:
    value = _get(data, key, default, path)
    if value is default and default is not _MISSING:
        return value
    return require_mapping(value, join(path, key))


def get_list(data: dict[str, Any], key: str, path: str, default: Any = _MISSING) -> Any:
    value = _get(data, key, default, path)
    if value is default and default is not _MISSING:
        return value
    return require_list(value, join(path, key))


def extras(data: dict[str, Any], known: set[str]) -> dict[str, Any]:
    """Unknown keys, kept so documents from newer minor versions round-trip."""
    return {k: v for k, v in data.items() if k not in known}
