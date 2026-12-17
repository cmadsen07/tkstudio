"""The stub manager: add handler stubs to the user's logic file, never anything else.

Edits go through libcst, so the user's formatting and comments are kept
byte for byte. The rules (from the spec):

* Only methods are added, appended to the end of the logic class.
* Nothing is ever deleted. Handlers that no event uses are reported as orphans.
* A logic file with a syntax error is left alone and the problem is reported.
* Renaming a widget can rename its handlers and ``self.<name>`` references,
  through :func:`rename_symbols`, after the user has seen the diff.

Read-only analysis (:func:`find_class_methods`) uses :mod:`ast`, which is much
faster than libcst and is enough to find names and line numbers.
"""

from __future__ import annotations

import ast
import difflib
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

import libcst as cst

__all__ = [
    "LogicInfo",
    "Stub",
    "StubResult",
    "add_stubs",
    "find_class_methods",
    "logic_template",
    "rename_symbols",
    "unified_diff",
]


@dataclass(frozen=True)
class Stub:
    """A handler method to add: ``def name(self, *params): \"\"\"doc\"\"\"``."""

    name: str
    params: tuple[str, ...] = ()
    doc: str = ""
    #: Statements after the docstring (unindented; nested blocks indented by four spaces).
    body: tuple[str, ...] = ()

    def source(self, indent: str = "    ", newline: str = "\n") -> str:
        params = ", ".join(("self", *self.params))
        doc = (self.doc or f"Handle {self.name}.").replace('"""', "'''").replace("\\", "\\\\")
        lines = "".join(f"{indent}{line.replace('    ', indent)}{newline}" for line in self.body)
        return f'def {self.name}({params}):{newline}{indent}"""{doc}"""{newline}{lines}'


@dataclass
class StubResult:
    """Outcome of :func:`add_stubs`. ``error`` is set when nothing could be added."""

    source: str
    added: list[str] = field(default_factory=list)
    error: str | None = None
    error_line: int | None = None

    @property
    def changed(self) -> bool:
        return bool(self.added)


@dataclass
class LogicInfo:
    """What :func:`find_class_methods` learnt about a logic file."""

    #: Method name -> line of its ``def`` in the logic class.
    methods: dict[str, int] = field(default_factory=dict)
    #: Line of the ``class`` statement; ``None`` if the class is missing.
    class_line: int | None = None
    #: Last line of the class (where new stubs go).
    class_end: int | None = None
    syntax_error: str | None = None
    syntax_line: int | None = None


def logic_template(package: str, ui_module: str, ui_class: str, class_name: str, title: str) -> str:
    """A new logic module: the class subclasses the generated UI class."""
    return (
        f'"""Logic for the {title} form.\n\n'
        "This file is yours. TkStudio only ever appends handler stubs to the class\n"
        'below; it never changes or deletes anything you write here.\n"""\n\n'
        f"from {package}.ui.{ui_module} import {ui_class}\n\n\n"
        f"class {class_name}({ui_class}):\n"
        f'    """Event handlers for {class_name}. Widgets are attributes, e.g. ``self.btn_ok``."""\n'
    )


# ------------------------------------------------------------------ analysis


def find_class_methods(source: str, class_name: str) -> LogicInfo:
    """Methods of the top-level class ``class_name`` with their line numbers."""
    info = LogicInfo()
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        info.syntax_error = f"{exc.msg} (line {exc.lineno})"
        info.syntax_line = exc.lineno
        return info
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == class_name:
            info.class_line = node.lineno
            info.class_end = node.end_lineno
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    info.methods.setdefault(item.name, item.lineno)
                elif isinstance(item, ast.Assign):
                    # ``on_x = on_y`` aliases count as defined handlers.
                    for target in item.targets:
                        if isinstance(target, ast.Name):
                            info.methods.setdefault(target.id, item.lineno)
            break
    return info


# ------------------------------------------------------------------ adding stubs


def _parse(source: str) -> cst.Module | tuple[str, int | None]:
    try:
        return cst.parse_module(source)
    except cst.ParserSyntaxError as exc:
        return (f"{exc.message} (line {exc.raw_line})", exc.raw_line)


def _find_class(module: cst.Module, class_name: str) -> int | None:
    for i, stmt in enumerate(module.body):
        if isinstance(stmt, cst.ClassDef) and stmt.name.value == class_name:
            return i
    return None


def add_stubs(source: str, class_name: str, stubs: Sequence[Stub]) -> StubResult:
    """Append the stubs that ``class_name`` does not define yet.

    Returns the new source; it equals ``source`` when nothing was added.
    """
    parsed = _parse(source)
    if isinstance(parsed, tuple):
        return StubResult(source, error=f"syntax error: {parsed[0]}", error_line=parsed[1])
    module = parsed
    index = _find_class(module, class_name)
    if index is None:
        return StubResult(source, error=f"class {class_name} is not defined at the top level")
    existing = set(find_class_methods(source, class_name).methods)
    todo: list[Stub] = []
    for stub in stubs:
        if stub.name not in existing and stub.name not in {s.name for s in todo}:
            todo.append(stub)
    if not todo:
        return StubResult(source)

    cls = module.body[index]
    assert isinstance(cls, cst.ClassDef)
    indent = module.default_indent
    newline = module.default_newline
    config = module.config_for_parsing
    new_defs: list[cst.BaseStatement] = []
    for stub in todo:
        stmt = cst.parse_statement(stub.source(indent, newline), config=config)
        new_defs.append(stmt.with_changes(leading_lines=[cst.EmptyLine(indent=False)]))

    body = cls.body
    if isinstance(body, cst.SimpleStatementSuite):
        # ``class A: pass`` on one line: move the statements into a block.
        body = cst.IndentedBlock(body=[cst.SimpleStatementLine(body=body.body)])
    assert isinstance(body, cst.IndentedBlock)
    new_body = body.with_changes(body=[*body.body, *new_defs])
    new_module = module.with_deep_changes(cls, body=new_body)
    return StubResult(new_module.code, added=[s.name for s in todo])


# ------------------------------------------------------------------ renaming


class _Renamer(cst.CSTTransformer):
    def __init__(self, class_name: str, methods: dict[str, str], attrs: dict[str, str]) -> None:
        self.class_name = class_name
        self.methods = methods
        self.attrs = {**attrs, **methods}
        self.depth = 0  # > 0 while inside the target class

    def visit_ClassDef(self, node: cst.ClassDef) -> bool:
        if self.depth or node.name.value == self.class_name:
            self.depth += 1
        return True

    def leave_ClassDef(self, original: cst.ClassDef, updated: cst.ClassDef) -> cst.ClassDef:
        if self.depth:
            self.depth -= 1
        return updated

    def leave_FunctionDef(self, original: cst.FunctionDef, updated: cst.FunctionDef) -> cst.FunctionDef:
        # Only methods directly in the class body (depth 1) are handlers.
        if self.depth == 1 and original.name.value in self.methods:
            return updated.with_changes(name=cst.Name(self.methods[original.name.value]))
        return updated

    def leave_Attribute(self, original: cst.Attribute, updated: cst.Attribute) -> cst.Attribute:
        if (
            self.depth
            and isinstance(updated.value, cst.Name)
            and updated.value.value == "self"
            and updated.attr.value in self.attrs
        ):
            return updated.with_changes(attr=cst.Name(self.attrs[updated.attr.value]))
        return updated


def rename_symbols(source: str, class_name: str, methods: dict[str, str], attrs: dict[str, str]) -> StubResult:
    """Rename handler methods and ``self.<attr>`` references inside ``class_name``.

    ``methods`` maps old -> new method names (their ``self.<old>`` uses are
    renamed too); ``attrs`` maps old -> new attribute names such as widget
    names. Nothing outside the class is touched.
    """
    parsed = _parse(source)
    if isinstance(parsed, tuple):
        return StubResult(source, error=f"syntax error: {parsed[0]}", error_line=parsed[1])
    if _find_class(parsed, class_name) is None:
        return StubResult(source, error=f"class {class_name} is not defined at the top level")
    new = parsed.visit(_Renamer(class_name, methods, attrs)).code
    changed = [old for old in (*methods, *attrs) if old] if new != source else []
    return StubResult(new, added=changed)


def unified_diff(old: str, new: str, path: str) -> str:
    return "".join(
        difflib.unified_diff(old.splitlines(keepends=True), new.splitlines(keepends=True), f"a/{path}", f"b/{path}")
    )


def missing(names: Iterable[str], info: LogicInfo) -> list[str]:
    return [n for n in names if n not in info.methods]
