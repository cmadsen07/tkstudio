"""Static import scan: an ``ast`` walk over a project's Python sources.

Every ``import`` and ``from ... import`` statement is found at any depth
(inside functions, classes and ``if`` blocks too). Relative imports are
resolved against the module's own package. Imports under
``if TYPE_CHECKING:`` are skipped, and imports inside a ``try`` whose
handlers catch ``ImportError`` are marked optional, so a missing optional
dependency is a warning rather than an error.
"""

from __future__ import annotations

import ast
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

__all__ = ["ImportRef", "module_name_for", "scan_file", "scan_source", "scan_tree", "top_level"]

_IMPORT_ERRORS = {"ImportError", "ModuleNotFoundError", "Exception", "BaseException"}
_SKIP_DIRS = {"__pycache__", ".git", ".tkstudio", ".venv", "venv", "build", "dist"}


@dataclass(frozen=True, order=True)
class ImportRef:
    """One imported module, and where.

    ``module`` is absolute. For ``from pkg import name`` it is ``pkg``, and
    ``names`` holds the imported names, because ``name`` may be a submodule.
    """

    module: str
    file: str
    line: int
    names: tuple[str, ...] = ()
    optional: bool = False


def top_level(module: str) -> str:
    return module.partition(".")[0]


def module_name_for(path: Path, root: Path) -> tuple[str, bool]:
    """(dotted module name of ``path`` under the import root ``root``, whether it is a package ``__init__``)."""
    rel = path.relative_to(root).with_suffix("")
    parts = list(rel.parts)
    is_pkg = parts[-1] == "__init__"
    if is_pkg:
        parts = parts[:-1]
    return ".".join(parts), is_pkg


def _resolve(module: str | None, level: int, current: str, is_pkg: bool) -> str | None:
    if level == 0:
        return module
    pkg_parts = current.split(".") if current else []
    if not is_pkg:
        pkg_parts = pkg_parts[:-1]
    drop = level - 1
    if drop > len(pkg_parts):
        return None
    base = pkg_parts[: len(pkg_parts) - drop]
    if module:
        base = [*base, module]
    return ".".join(base) or None


def _catches_import_error(handler: ast.ExceptHandler) -> bool:
    t = handler.type
    if t is None:
        return True
    elts = t.elts if isinstance(t, ast.Tuple) else [t]
    for e in elts:
        name = e.id if isinstance(e, ast.Name) else e.attr if isinstance(e, ast.Attribute) else ""
        if name in _IMPORT_ERRORS:
            return True
    return False


def _is_type_checking(test: ast.expr) -> bool:
    if isinstance(test, ast.Name):
        return test.id == "TYPE_CHECKING"
    return isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING"


class _Visitor(ast.NodeVisitor):
    def __init__(self, file: str, current: str, is_pkg: bool) -> None:
        self.file = file
        self.current = current
        self.is_pkg = is_pkg
        self.optional = 0
        self.refs: list[ImportRef] = []

    def visit_Try(self, node: ast.Try) -> None:
        guarded = any(_catches_import_error(h) for h in node.handlers)
        self.optional += guarded
        for stmt in node.body:
            self.visit(stmt)
        self.optional -= guarded
        for part in (node.handlers, node.orelse, node.finalbody):
            for stmt in part:
                self.visit(stmt)

    visit_TryStar = visit_Try  # type: ignore[assignment]

    def visit_If(self, node: ast.If) -> None:
        if _is_type_checking(node.test):
            for stmt in node.orelse:
                self.visit(stmt)
            return
        self.generic_visit(node)

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            self.refs.append(ImportRef(alias.name, self.file, node.lineno, (), self.optional > 0))

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        module = _resolve(node.module, node.level, self.current, self.is_pkg)
        if module is None or module == "__future__":
            return
        names = tuple(a.name for a in node.names if a.name != "*")
        self.refs.append(ImportRef(module, self.file, node.lineno, names, self.optional > 0))


def scan_source(source: str, file: str = "<string>", module: str = "", is_pkg: bool = False) -> list[ImportRef]:
    """Imports in ``source``. Raises ``SyntaxError`` if it does not parse."""
    tree = ast.parse(source, filename=file)
    visitor = _Visitor(file, module, is_pkg)
    visitor.visit(tree)
    return visitor.refs


def scan_file(path: Path, root: Path, rel_to: Path | None = None) -> list[ImportRef]:
    """Imports in one file. ``root`` is its import root; ``rel_to`` sets the reported path (POSIX, relative)."""
    module, is_pkg = module_name_for(path, root)
    shown = path.relative_to(rel_to).as_posix() if rel_to is not None else path.as_posix()
    with open(path, encoding="utf-8-sig") as fh:
        source = fh.read()
    return scan_source(source, shown, module, is_pkg)


def _py_files(root: Path) -> Iterator[Path]:
    if not root.is_dir():
        return
    for path in sorted(root.rglob("*.py")):
        if any(part in _SKIP_DIRS for part in path.relative_to(root).parts[:-1]):
            continue
        yield path


def scan_tree(roots: Iterable[Path], rel_to: Path) -> tuple[list[ImportRef], set[str], list[tuple[str, str]]]:
    """Scan every ``.py`` file under each import root.

    Returns (imports, local module names, [(file, error)] for files that did not parse).
    Local names include every module and package found, plus their top-level names.
    """
    refs: list[ImportRef] = []
    local: set[str] = set()
    errors: list[tuple[str, str]] = []
    for root in roots:
        for path in _py_files(root):
            module, _ = module_name_for(path, root)
            if module:
                local.add(module)
                local.add(top_level(module))
            try:
                refs.extend(scan_file(path, root, rel_to))
            except (SyntaxError, UnicodeDecodeError, ValueError) as exc:
                errors.append((path.relative_to(rel_to).as_posix(), str(exc)))
    return refs, local, errors
