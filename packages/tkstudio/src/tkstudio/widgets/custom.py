"""Custom widgets: ``*.widget.json`` descriptors in the project's custom widget folders.

A custom widget is a Python module with a tkinter class plus a descriptor next
to it. The designer reads only the descriptor and never imports the class;
the class is built for real in the preview and the running app, where the
folder is on ``sys.path``. On export the folder is copied into the build like
user code. Qt-free.

Descriptor format (only ``class`` is required)::

    {
      "schema": 1,
      "type": "custom.Led",            // default: "custom.<Class>"
      "class": "led:Led",              // module:Class, module relative to the folder
      "display": "LED",
      "prefix": "led",
      "container": "",                 // "" or "grid"
      "size": [24, 24],                // mock size in pixels
      "mock": "",                      // a built-in painter name, or "" for a labelled box
      "doc": "A round on/off light",
      "requires": ["tkinter"],
      "hiddenimports": [],
      "properties": [
        {"name": "color", "type": "color", "default": "#20c020", "group": "Appearance",
         "apply": "constructor", "choices": [], "min": null, "max": null, "doc": ""}
      ],
      "events": [{"name": "<Button-1>", "kind": "bind", "default": true, "doc": ""}],
      "initial": {"color": "#20c020"}
    }
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .builtin import builtin_registry
from .descriptor import CONTAINER_KINDS, EventDef, PropertyDef, WidgetDescriptor, WidgetRegistry

__all__ = [
    "DESCRIPTOR_SUFFIX",
    "CustomWidgets",
    "folder_registry",
    "load_custom_widgets",
    "parse_descriptor",
    "project_registry",
]

DESCRIPTOR_SUFFIX = ".widget.json"


@dataclass
class CustomWidgets:
    descriptors: list[WidgetDescriptor] = field(default_factory=list)
    #: (descriptor file, message) for each descriptor that could not be used.
    problems: list[tuple[str, str]] = field(default_factory=list)
    #: type id -> descriptor file (project-relative, posix)
    files: dict[str, str] = field(default_factory=dict)


def _str_tuple(value: Any, what: str) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise ValueError(f"{what} must be a list of strings")
    return tuple(value)


def _property(data: Any) -> PropertyDef:
    if not isinstance(data, dict) or not isinstance(data.get("name"), str):
        raise ValueError("each property needs a name")
    name = data["name"]
    if not name.isidentifier():
        raise ValueError(f"property {name!r} is not a Python identifier")
    return PropertyDef(
        name=name,
        type=str(data.get("type", "str")),
        default=data.get("default"),
        group=str(data.get("group", "Appearance")),
        apply=str(data.get("apply", "constructor")),
        choices=_str_tuple(data.get("choices"), f"{name}.choices"),
        var_types=_str_tuple(data.get("var_types"), f"{name}.var_types"),
        minimum=data.get("min"),
        maximum=data.get("max"),
        label=str(data.get("label", "")),
        doc=str(data.get("doc", "")),
    )


def _event(data: Any) -> EventDef:
    if isinstance(data, str):
        return EventDef(data)
    if not isinstance(data, dict) or not isinstance(data.get("name"), str):
        raise ValueError("each event needs a name")
    params = data.get("params")
    return EventDef(
        name=data["name"],
        kind=str(data.get("kind", "bind")),
        default=bool(data.get("default", False)),
        doc=str(data.get("doc", "")),
        params=_str_tuple(params, "params") if params is not None else None,
    )


def parse_descriptor(data: Any) -> WidgetDescriptor:
    """A :class:`WidgetDescriptor` from descriptor JSON; ``ValueError`` explains what is wrong."""
    if not isinstance(data, dict):
        raise ValueError("the descriptor must be a JSON object")
    if data.get("schema", 1) != 1:
        raise ValueError(f"unsupported descriptor schema {data.get('schema')!r}")
    cls = data.get("class")
    if not isinstance(cls, str) or ":" not in cls:
        raise ValueError('"class" must be "module:Class", for example "led:Led"')
    module, _, name = cls.partition(":")
    if not all(part.isidentifier() for part in module.split(".")) or not name.isidentifier():
        raise ValueError(f'"class" {cls!r} is not "module:Class"')
    if module.startswith(("tkinter", "_tks_")):
        raise ValueError(f"{module!r} is reserved for built-in widgets")
    type_id = str(data.get("type") or f"custom.{name}")
    if "." not in type_id or type_id.split(".", 1)[0] in ("tk", "ttk", "plot"):
        raise ValueError(f'"type" {type_id!r} must look like "custom.Name" and not use the tk, ttk or plot prefix')
    container = str(data.get("container", ""))
    if container not in CONTAINER_KINDS or container == "pages":
        raise ValueError('"container" must be "" or "grid"')
    size = data.get("size", [80, 24])
    if not (isinstance(size, list) and len(size) == 2 and all(isinstance(v, int) and v >= 0 for v in size)):
        raise ValueError('"size" must be [width, height] in pixels')
    props = data.get("properties") or []
    events = data.get("events") or []
    if not isinstance(props, list) or not isinstance(events, list):
        raise ValueError('"properties" and "events" must be lists')
    initial = data.get("initial") or {}
    if not isinstance(initial, dict):
        raise ValueError('"initial" must be an object')
    prefix = str(data.get("prefix") or name.lower()[:6])
    if not prefix.isidentifier():
        raise ValueError(f'"prefix" {prefix!r} is not an identifier')
    hidden = _str_tuple(data.get("hiddenimports"), "hiddenimports")
    return WidgetDescriptor(
        type_id=type_id,
        display=str(data.get("display") or name),
        category="Custom",
        cls=cls,
        name_prefix=prefix,
        icon=str(data.get("icon", "")),
        properties=tuple(_property(p) for p in props),
        events=tuple(_event(e) for e in events),
        container=container,
        initial=dict(initial),
        requires=_str_tuple(data.get("requires"), "requires") or ("tkinter",),
        pyi_hints={"hiddenimports": hidden} if hidden else {},
        size_hint=(size[0], size[1]),
        mock=str(data.get("mock", "")),
        doc=str(data.get("doc", "")),
    )


def load_custom_widgets(root: Path, folders: list[str]) -> CustomWidgets:
    """Every ``*.widget.json`` under the project's custom widget folders (not recursive into ``__pycache__``)."""
    out = CustomWidgets()
    seen: set[str] = set()
    for rel in folders:
        folder = Path(root) / rel
        if not folder.is_dir():
            out.problems.append((rel, "custom widget folder does not exist"))
            continue
        for path in sorted(folder.rglob(f"*{DESCRIPTOR_SUFFIX}")):
            if "__pycache__" in path.parts:
                continue
            shown = path.relative_to(root).as_posix() if path.is_relative_to(root) else str(path)
            try:
                desc = parse_descriptor(json.loads(path.read_text(encoding="utf-8")))
            except (OSError, ValueError) as exc:
                out.problems.append((shown, str(exc)))
                continue
            module_file = folder / (desc.module.replace(".", "/") + ".py")
            package_init = folder / desc.module.replace(".", "/") / "__init__.py"
            if not module_file.is_file() and not package_init.is_file():
                out.problems.append((shown, f"module {desc.module!r} is not in {rel}"))
            if desc.type_id in seen:
                out.problems.append((shown, f"type {desc.type_id!r} is defined twice; this one is ignored"))
                continue
            seen.add(desc.type_id)
            out.descriptors.append(desc)
            out.files[desc.type_id] = shown
    return out


def project_registry(root: Path, folders: list[str]) -> tuple[WidgetRegistry, CustomWidgets]:
    """Built-in widgets plus the project's custom widgets."""
    registry = builtin_registry()
    custom = load_custom_widgets(root, folders)
    for desc in custom.descriptors:
        registry.register(desc)
    registry.problems = list(custom.problems)
    return registry, custom


def folder_registry(folder: Any) -> WidgetRegistry:
    """The registry of an open :class:`~tkstudio.model.io.ProjectFolder`."""
    return project_registry(folder.root, list(folder.project.custom_widgets))[0]
