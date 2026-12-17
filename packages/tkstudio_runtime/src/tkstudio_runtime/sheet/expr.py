"""The event sheet's expression language: restricted Python with ``$var`` and ``@widget.prop``.

An expression is Python syntax with two kinds of references:

* ``$name``: a form or app variable (read through ``sheet_var``)
* ``@widget.prop``: a widget property (read through ``sheet_get``)

:func:`parse` replaces the references with placeholder names, parses the
result with :mod:`ast` and checks every node against a whitelist: literals,
arithmetic, comparisons, boolean operators, conditional expressions,
f-strings, subscripts, and calls to a few built-ins and ``math``.
:func:`translate` turns the parsed tree into Python source for a form method.
The dev interpreter and the export compiler both use it, so they agree.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Callable
from dataclasses import dataclass, field

__all__ = [
    "ALLOWED_FUNCTIONS",
    "ALLOWED_METHODS",
    "ExprError",
    "Parsed",
    "Ref",
    "parse",
    "references",
    "rename_refs",
    "translate",
]

ALLOWED_FUNCTIONS = ("int", "float", "str", "round", "len", "min", "max", "abs", "format")
#: Methods of values (strings, lists, dicts) an expression may call, as in ``$name.strip()``.
ALLOWED_METHODS = frozenset(
    {
        "strip", "lstrip", "rstrip", "lower", "upper", "title", "capitalize", "startswith", "endswith",
        "replace", "split", "join", "isdigit", "isnumeric", "isalpha", "count", "index", "find",
        "zfill", "get", "keys", "values", "items",
    }
)  # fmt: skip
_PLACEHOLDER = "__tks_ref_"
_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_STRING_PREFIXES = {"", "r", "u", "b", "br", "rb", "f", "fr", "rf"}

_ALLOWED_NODES: tuple[type, ...] = (
    ast.Expression,
    ast.BoolOp,
    ast.And,
    ast.Or,
    ast.BinOp,
    ast.Add,
    ast.Sub,
    ast.Mult,
    ast.Div,
    ast.FloorDiv,
    ast.Mod,
    ast.Pow,
    ast.UnaryOp,
    ast.Not,
    ast.USub,
    ast.UAdd,
    ast.Compare,
    ast.Eq,
    ast.NotEq,
    ast.Lt,
    ast.LtE,
    ast.Gt,
    ast.GtE,
    ast.In,
    ast.NotIn,
    ast.Is,
    ast.IsNot,
    ast.IfExp,
    ast.Constant,
    ast.JoinedStr,
    ast.FormattedValue,
    ast.Name,
    ast.Load,
    ast.Call,
    ast.Attribute,
    ast.List,
    ast.Tuple,
    ast.Dict,
    ast.Subscript,
    ast.Slice,
)


class ExprError(ValueError):
    """An expression is not valid sheet syntax."""


@dataclass(frozen=True)
class Ref:
    """``$name`` (kind ``var``) or ``@name.prop`` (kind ``prop``)."""

    kind: str
    name: str
    prop: str = ""

    def text(self) -> str:
        return f"${self.name}" if self.kind == "var" else f"@{self.name}.{self.prop}"


@dataclass
class Parsed:
    text: str
    tree: ast.Expression
    refs: dict[str, Ref] = field(default_factory=dict)

    @property
    def variables(self) -> set[str]:
        return {r.name for r in self.refs.values() if r.kind == "var"}

    @property
    def widgets(self) -> set[str]:
        return {r.name for r in self.refs.values() if r.kind == "prop"}

    @property
    def uses_math(self) -> bool:
        return any(isinstance(n, ast.Name) and n.id == "math" for n in ast.walk(self.tree))


# ------------------------------------------------------------------ scanning


def _string_end(text: str, i: int, quote: str) -> int:
    """Index just past the closing ``quote`` of a string whose body starts at ``i``."""
    n = len(text)
    while i < n:
        if text[i] == "\\":
            i += 2
            continue
        if text.startswith(quote, i):
            return i + len(quote)
        i += 1
    raise ExprError("a string is not closed")


def _scan(text: str, on_ref: Callable[[Ref, str], str]) -> str:
    """Copy ``text`` with every reference outside plain string literals replaced by ``on_ref(ref, original)``."""
    out: list[str] = []
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        m = _IDENT.match(text, i) if (c.isalpha() or c == "_") else None
        if m is not None:
            word = m.group(0)
            j = m.end()
            if word.lower() in _STRING_PREFIXES and j < n and text[j] in "\"'":
                prefix = word.lower()
                quote = text[j : j + 3] if text[j : j + 3] in ('"""', "'''") else text[j]
                end = _string_end(text, j + len(quote), quote)
                body = text[j + len(quote) : end - len(quote)]
                if "f" in prefix:
                    body = _scan_fstring(body, on_ref)
                out.append(text[i:j] + quote + body + quote)
                i = end
                continue
            out.append(word)
            i = j
            continue
        if c in "\"'":
            quote = text[i : i + 3] if text[i : i + 3] in ('"""', "'''") else c
            end = _string_end(text, i + len(quote), quote)
            out.append(text[i:end])
            i = end
            continue
        if c == "$":
            m = _IDENT.match(text, i + 1)
            if m is None:
                raise ExprError("$ must be followed by a variable name")
            out.append(on_ref(Ref("var", m.group(0)), text[i : m.end()]))
            i = m.end()
            continue
        if c == "@":
            m = re.compile(r"([A-Za-z_]\w*)\s*\.\s*([A-Za-z_]\w*)").match(text, i + 1)
            if m is None:
                raise ExprError("@ must be followed by widget.property, for example @ent_name.text")
            out.append(on_ref(Ref("prop", m.group(1), m.group(2)), text[i : m.end()]))
            i = m.end()
            continue
        out.append(c)
        i += 1
    return "".join(out)


def _scan_fstring(body: str, on_ref: Callable[[Ref, str], str]) -> str:
    """Substitute references inside the ``{...}`` fields of an f-string body."""
    out: list[str] = []
    i, n = 0, len(body)
    while i < n:
        if body.startswith("{{", i) or body.startswith("}}", i):
            out.append(body[i : i + 2])
            i += 2
            continue
        if body[i] == "{":
            depth, j = 1, i + 1
            while j < n and depth:
                if body[j] == "{":
                    depth += 1
                elif body[j] == "}":
                    depth -= 1
                j += 1
            out.append("{" + _scan(body[i + 1 : j - 1], on_ref) + "}")
            i = j
            continue
        out.append(body[i])
        i += 1
    return "".join(out)


# ------------------------------------------------------------------ parsing


def _check(tree: ast.AST, refs: dict[str, Ref]) -> None:
    for node in ast.walk(tree):
        if not isinstance(node, _ALLOWED_NODES):
            raise ExprError(f"{type(node).__name__} is not allowed in a sheet expression; use a Python handler")
        if isinstance(node, ast.Name):
            if node.id in refs or node.id in ALLOWED_FUNCTIONS or node.id == "math":
                continue
            if node.id.startswith("__"):
                raise ExprError(f"{node.id} is not allowed")
            raise ExprError(f"unknown name {node.id!r}: write $name for a variable or @widget.prop for a widget")
        is_math = isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "math"
        if isinstance(node, ast.Attribute) and (
            node.attr.startswith("_") or not (is_math or node.attr in ALLOWED_METHODS)
        ):
            raise ExprError(
                f".{node.attr} is not allowed; use @widget.prop for widgets, math.<function>, "
                "or a value method such as .strip()"
            )
        if isinstance(node, ast.Call):
            func = node.func
            ok = (isinstance(func, ast.Name) and func.id in ALLOWED_FUNCTIONS) or isinstance(func, ast.Attribute)
            if not ok:
                raise ExprError(f"only {', '.join(ALLOWED_FUNCTIONS)}, math.* and value methods can be called")
            if node.keywords:
                raise ExprError("keyword arguments are not allowed in sheet expressions")


def parse(text: str) -> Parsed:
    """Parse and check a sheet expression. Raises :class:`ExprError`."""
    if not isinstance(text, str) or not text.strip():
        raise ExprError("the expression is empty")
    refs: dict[str, Ref] = {}
    seen: dict[Ref, str] = {}

    def on_ref(ref: Ref, _original: str) -> str:
        if ref not in seen:
            seen[ref] = f"{_PLACEHOLDER}{len(seen)}"
            refs[seen[ref]] = ref
        return seen[ref]

    source = _scan(text.strip(), on_ref)
    try:
        tree = ast.parse(source, mode="eval")
    except SyntaxError as exc:
        raise ExprError(f"syntax error: {exc.msg}") from None
    _check(tree, refs)
    return Parsed(text, tree, refs)


def references(text: str) -> list[Ref]:
    """Every reference in ``text``, in order (no syntax check)."""
    found: list[Ref] = []

    def on_ref(ref: Ref, original: str) -> str:
        found.append(ref)
        return original

    _scan(text, on_ref)
    return found


def rename_refs(text: str, kind: str, old: str, new: str) -> str:
    """``text`` with references to ``old`` (a variable or widget, by ``kind``) renamed to ``new``."""

    def on_ref(ref: Ref, original: str) -> str:
        if ref.kind == kind and ref.name == old:
            return Ref(kind, new, ref.prop).text()
        return original

    return _scan(text, on_ref)


class _Resolve(ast.NodeTransformer):
    def __init__(self, refs: dict[str, Ref], resolve: Callable[[Ref], str]) -> None:
        self.refs = refs
        self.resolve = resolve

    def visit_Name(self, node: ast.Name) -> ast.AST:
        ref = self.refs.get(node.id)
        if ref is None:
            return node
        return ast.parse(self.resolve(ref), mode="eval").body


def translate(parsed: Parsed, resolve: Callable[[Ref], str]) -> str:
    """Python source for ``parsed`` with each reference replaced by ``resolve(ref)`` (itself Python source)."""
    tree = _Resolve(parsed.refs, resolve).visit(_copy(parsed.tree))
    ast.fix_missing_locations(tree)
    return ast.unparse(tree)


def _copy(tree: ast.Expression) -> ast.Expression:
    return ast.parse(ast.unparse(tree), mode="eval")
