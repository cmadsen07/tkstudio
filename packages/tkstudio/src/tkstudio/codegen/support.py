"""Build ``ui/_tks_support.py``: the runtime helpers a generated app needs.

The helpers live in :mod:`tkstudio_runtime.support`. They are copied into the
project, merged into one standard-library-only module, so a generated app runs
with ``python -m <package>`` whether or not ``tkstudio_runtime`` is installed,
and the exporter has nothing to flatten for them.
"""

from __future__ import annotations

import ast
from importlib import resources

from .uigen import with_header

__all__ = ["SUPPORT_MODULES", "VENDORED", "support_source", "vendored_source"]

#: Runtime support modules copied into every project, in this order.
SUPPORT_MODULES = ("paths", "tkvars", "sheet", "forms")


def _split_module(source: str) -> tuple[list[ast.stmt], str]:
    """(top-level import nodes, the rest) with the docstring and future import dropped."""
    tree = ast.parse(source)
    lines = source.splitlines()
    drop: set[int] = set()
    imports: list[ast.stmt] = []
    for i, node in enumerate(tree.body):
        is_doc = (
            i == 0
            and isinstance(node, ast.Expr)
            and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, str)
        )
        if isinstance(node, (ast.Import, ast.ImportFrom)) or is_doc:
            drop.update(range(node.lineno - 1, node.end_lineno or node.lineno))
            if not is_doc and not (isinstance(node, ast.ImportFrom) and node.module == "__future__"):
                imports.append(node)
    rest = "\n".join(line for j, line in enumerate(lines) if j not in drop).strip("\n")
    return imports, rest


def _merge_imports(nodes: list[ast.stmt]) -> list[str]:
    """``import x`` lines, then ``from x import a, b`` lines with names merged per module."""
    plain: set[str] = set()
    froms: dict[str, set[str]] = {}
    for node in nodes:
        if isinstance(node, ast.Import):
            plain.update(ast.unparse(ast.Import(names=[alias])) for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                continue  # another support module: merged into the same file
            names = froms.setdefault("." * node.level + (node.module or ""), set())
            names.update(alias.name + (f" as {alias.asname}" if alias.asname else "") for alias in node.names)
    return sorted(plain) + [f"from {mod} import {', '.join(sorted(names))}" for mod, names in sorted(froms.items())]


#: Modules copied whole into ``ui/`` only when a widget needs them: file stem -> support module.
VENDORED = {"_tks_plot": "plot"}


def vendored_source(module: str, source: str = "tkstudio_runtime.support") -> str:
    """The text of ``ui/<module>.py`` for a :data:`VENDORED` module, with the generated-file header."""
    name = VENDORED[module]
    text = resources.files("tkstudio_runtime.support").joinpath(f"{name}.py").read_text(encoding="utf-8")
    return with_header(text, f"{source}.{name}")


def support_source(source: str = "tkstudio_runtime.support") -> str:
    """The text of ``_tks_support.py``, with the generated-file header."""
    pkg = resources.files("tkstudio_runtime.support")
    imports: list[ast.stmt] = []
    parts: list[str] = []
    for name in SUPPORT_MODULES:
        text = pkg.joinpath(f"{name}.py").read_text(encoding="utf-8")
        mod_imports, rest = _split_module(text)
        imports.extend(mod_imports)
        parts.append(f"# ---- tkstudio_runtime.support.{name}\n\n{rest}\n")
    body = (
        '"""Helpers for this app, copied from tkstudio_runtime.support. Standard library only."""\n\n'
        "from __future__ import annotations\n\n" + "\n".join(_merge_imports(imports)) + "\n\n\n" + "\n\n".join(parts)
    )
    return with_header(body, source)
