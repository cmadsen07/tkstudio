"""Widget descriptors and the registry of widget types (Qt-free)."""

from .builtin import BUILTIN_DESCRIPTORS, builtin_registry
from .descriptor import (
    CATEGORIES,
    GROUPS,
    PROP_TYPES,
    EventDef,
    PropertyDef,
    WidgetDescriptor,
    WidgetRegistry,
)
from .sizes import natural_size, parse_padding

__all__ = [
    "BUILTIN_DESCRIPTORS",
    "CATEGORIES",
    "GROUPS",
    "PROP_TYPES",
    "EventDef",
    "PropertyDef",
    "WidgetDescriptor",
    "WidgetRegistry",
    "builtin_registry",
    "natural_size",
    "parse_padding",
]
