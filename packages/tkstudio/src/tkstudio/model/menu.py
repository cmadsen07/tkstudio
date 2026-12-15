"""Menubar model: a tree of menu entries attached to a form.

Top-level entries are cascades (the menus shown in the bar). A cascade holds
commands, check and radio buttons, separators and nested cascades. Every entry
has an immutable uid like widgets do, so a handler link survives renames.
"""

from __future__ import annotations

import copy
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

from . import _parse as p
from .errors import SchemaError
from .ids import new_uid

__all__ = ["MENU_KINDS", "MenuItem"]

MENU_KINDS = ("cascade", "command", "checkbutton", "radiobutton", "separator")

_MENU_KEYS = {"uid", "kind", "label", "accelerator", "underline", "handler", "variable", "value", "children"}


@dataclass
class MenuItem:
    kind: str
    label: str = ""
    uid: str = field(default_factory=new_uid)
    accelerator: str = ""
    underline: int = -1
    #: Handler method for ``command`` (and check/radio) entries.
    handler: str | None = None
    #: Variable name for check and radio entries.
    variable: str | None = None
    #: The value a radio entry writes to its variable.
    value: Any = None
    children: list[MenuItem] = field(default_factory=list)
    extra: dict[str, Any] = field(default_factory=dict)

    def walk(self, depth: int = 0) -> Iterator[tuple[MenuItem, int]]:
        yield self, depth
        for child in self.children:
            yield from child.walk(depth + 1)

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"uid": self.uid, "kind": self.kind}
        if self.kind != "separator":
            out["label"] = self.label
        if self.accelerator:
            out["accelerator"] = self.accelerator
        if self.underline >= 0:
            out["underline"] = self.underline
        if self.handler is not None:
            out["handler"] = self.handler
        if self.variable is not None:
            out["variable"] = self.variable
        if self.value is not None:
            out["value"] = copy.deepcopy(self.value)
        if self.kind == "cascade":
            out["children"] = [c.to_dict() for c in self.children]
        out.update(copy.deepcopy(self.extra))
        return out

    @classmethod
    def from_dict(cls, data: Any, path: str) -> MenuItem:
        d = p.require_mapping(data, path)
        for key in ("handler", "variable"):
            if d.get(key) is not None and not isinstance(d[key], str):
                raise SchemaError("expected a string or null", p.join(path, key))
        ch_path = p.join(path, "children")
        return cls(
            uid=p.get_str(d, "uid", path),
            kind=p.get_str(d, "kind", path),
            label=p.get_str(d, "label", path, ""),
            accelerator=p.get_str(d, "accelerator", path, ""),
            underline=p.get_int(d, "underline", path, -1),
            handler=d.get("handler"),
            variable=d.get("variable"),
            value=copy.deepcopy(d.get("value")),
            children=[cls.from_dict(c, p.join(ch_path, i)) for i, c in enumerate(p.get_list(d, "children", path, []))],
            extra=copy.deepcopy(p.extras(d, _MENU_KEYS)),
        )
