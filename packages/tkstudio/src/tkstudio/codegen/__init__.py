"""Code generation: UI modules, the support module and the libcst stub manager (Qt-free)."""

from .naming import FORM_EVENTS, default_handler_name, event_slug, logic_path, ui_path
from .project import (
    FileIO,
    GenerationReport,
    RenamePlan,
    analyze_project,
    ensure_handler,
    ensure_support,
    form_stubs,
    generate_project,
    locate_handler,
    plan_rename,
)
from .stubs import Stub, StubResult, add_stubs, find_class_methods, rename_symbols
from .support import support_source
from .uigen import check_generated, generate_ui

__all__ = [
    "FORM_EVENTS",
    "FileIO",
    "GenerationReport",
    "RenamePlan",
    "Stub",
    "StubResult",
    "add_stubs",
    "analyze_project",
    "check_generated",
    "default_handler_name",
    "ensure_handler",
    "ensure_support",
    "event_slug",
    "find_class_methods",
    "form_stubs",
    "generate_project",
    "generate_ui",
    "locate_handler",
    "logic_path",
    "plan_rename",
    "rename_symbols",
    "support_source",
    "ui_path",
]
