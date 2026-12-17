"""Generate a whole project's code, and report code problems for the Problems panel.

:func:`generate_project` runs on every save. It writes the generated UI
modules and ``_tks_support.py`` (atomically, and only when the text changed),
creates the user-owned files that are missing (``app.py``, ``__main__.py``,
one logic module per form) and appends stubs for handlers that are mapped in
a form but not yet defined.

User-owned files are read and written through a :class:`FileIO`, so the
designer can route them through open editor buffers instead of the disk.
"""

from __future__ import annotations

import datetime as _dt
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from ..model.form import Form, WidgetNode
from ..model.io import ProjectFolder, atomic_write_text
from ..model.sheet import sheet_path
from ..model.validation import ERROR, WARNING, Problem, has_errors, validate_form, validate_project
from ..widgets.descriptor import WidgetRegistry
from .appstate import app_state_path, app_state_source
from .events import compile_form_sheet, events_source, sheet_problems
from .naming import (
    default_handler_name,
    event_def,
    events_path,
    handler_params,
    logic_path,
    support_path,
    ui_class,
    ui_module,
    ui_path,
)
from .stubs import LogicInfo, Stub, add_stubs, find_class_methods, logic_template, rename_symbols, unified_diff
from .support import VENDORED, support_source, vendored_source
from .uigen import check_generated, generate_ui

__all__ = [
    "BACKUP_DIR",
    "FileIO",
    "GenerationReport",
    "RenamePlan",
    "analyze_project",
    "app_template",
    "ensure_handler",
    "ensure_support",
    "form_classes",
    "form_stubs",
    "generate_project",
    "locate_handler",
    "main_template",
    "plan_rename",
    "sync_app_state",
    "sync_events",
    "sync_vendored",
    "vendored_modules",
    "write_form_code",
]

BACKUP_DIR = ".tkstudio/backups"
PROJECT_SOURCE = "the project file (app variables)"


def _read_disk(path: Path) -> str | None:
    """File text with its line endings untouched, so CRLF files stay CRLF."""
    try:
        with open(path, encoding="utf-8", newline="") as fh:
            return fh.read()
    except FileNotFoundError:
        return None


@dataclass
class FileIO:
    """How user-owned files are read and written (disk by default)."""

    read: Callable[[Path], str | None] = _read_disk
    write: Callable[[Path, str], None] = atomic_write_text


@dataclass
class GenerationReport:
    #: Project-relative paths of files written.
    written: list[str] = field(default_factory=list)
    #: Project-relative paths of backups of hand-edited generated files.
    backups: list[str] = field(default_factory=list)
    #: Logic file -> handlers whose stubs were added.
    stubs_added: dict[str, list[str]] = field(default_factory=dict)
    problems: list[Problem] = field(default_factory=list)

    def summary(self) -> str:
        parts = []
        if self.written:
            parts.append(f"wrote {len(self.written)} file(s)")
        stubs = sum(len(v) for v in self.stubs_added.values())
        if stubs:
            parts.append(f"added {stubs} handler stub(s)")
        if self.backups:
            parts.append(f"backed up {len(self.backups)} hand-edited file(s)")
        return ", ".join(parts) if parts else "code is up to date"


# ------------------------------------------------------------------ templates


def app_template(name: str, package: str, entry_module: str, entry_class: str) -> str:
    return (
        f'"""Entry point of {name}.\n\n'
        "TkStudio created this file once; it is yours to edit and is never regenerated.\n"
        f'Run the app from the src folder with: python -m {package}\n"""\n\n'
        "import tkinter as tk\n\n"
        f"from {package}.logic.{entry_module} import {entry_class}\n\n\n"
        "def main() -> None:\n"
        "    root = tk.Tk()\n"
        f"    {entry_class}(root)\n"
        "    root.mainloop()\n\n\n"
        'if __name__ == "__main__":\n'
        "    main()\n"
    )


def main_template(package: str) -> str:
    return f'"""``python -m {package}`` starts the app."""\n\nfrom {package}.app import main\n\nmain()\n'


# ------------------------------------------------------------------ stubs per form


def _describe(form: Form, uid: str, event: str) -> str:
    if uid.startswith("$"):
        return f"changes to variable {uid[1:]}"
    if form.contains(uid):
        node = form.find(uid)
        if node is form.root:
            return f"the form's {event} event"
        return f"{event} on {node.name}"
    for item in form.menu_items():
        if item.uid == uid:
            return f"menu entry {item.label!r}"
    return event


def form_stubs(form: Form, registry: WidgetRegistry) -> list[Stub]:
    """One stub per handler name mapped anywhere in the form, in form order."""
    stubs: list[Stub] = []
    for handler, uses in form.handlers().items():
        uid, event = uses[0]
        params: tuple[str, ...] = ()
        if form.contains(uid):
            params = handler_params(event_def(form, registry, form.find(uid), event))
        what = ", ".join(_describe(form, u, e) for u, e in uses)
        doc = f"Handle {what}."
        if form.contains(uid) and form.find(uid) is form.root and event == "closing":
            doc += " Return False to keep the window open."
        stubs.append(Stub(handler, params, doc))
    return stubs


# ------------------------------------------------------------------ helpers


def _rel(folder: ProjectFolder, path: Path) -> str:
    return path.relative_to(folder.root).as_posix()


def _backup(folder: ProjectFolder, path: Path, text: str, stamp: str) -> str:
    rel = _rel(folder, path).replace("/", "__")
    dest = folder.root / BACKUP_DIR / f"{rel}.{stamp}.bak"
    atomic_write_text(dest, text)
    return _rel(folder, dest)


def _write_generated(
    folder: ProjectFolder, path: Path, text: str, report: GenerationReport, stamp: str, form_id: str | None
) -> None:
    existing = _read_disk(path)
    if existing == text:
        return
    if existing is not None:
        status = check_generated(existing)
        if status != "ok":
            backup = _backup(folder, path, existing, stamp)
            report.backups.append(backup)
            what = "was edited by hand" if status == "edited" else "is not a TkStudio file"
            report.problems.append(
                Problem(
                    WARNING,
                    "generated-edited",
                    f"{_rel(folder, path)} {what}; it was regenerated and the old copy kept as {backup}",
                    form_id,
                    file=_rel(folder, path),
                )
            )
    atomic_write_text(path, text)
    report.written.append(_rel(folder, path))


def _ensure_file(folder: ProjectFolder, path: Path, text: str, io: FileIO, report: GenerationReport) -> str:
    current = io.read(path)
    if current is None:
        io.write(path, text)
        report.written.append(_rel(folder, path))
        return text
    return current


def _form_errors(form: Form) -> bool:
    return has_errors(validate_form(form))


# ------------------------------------------------------------------ generation


def _package_inits(folder: ProjectFolder) -> list[tuple[Path, str]]:
    project = folder.project
    pkg = folder.root / "src" / project.package
    return [
        (pkg / "__init__.py", f'"""{project.name}."""\n'),
        (pkg / "ui" / "__init__.py", '"""Generated UI modules. TkStudio rewrites everything here; do not edit."""\n'),
        (pkg / "logic" / "__init__.py", ""),
    ]


def ensure_support(folder: ProjectFolder) -> list[str]:
    """Write the package ``__init__`` files and ``_tks_support.py`` if they are missing.

    The live preview imports generated UI code that it receives over IPC, so
    it needs these on disk even before the first save. Returns the files written.
    """
    report = GenerationReport()
    for init, text in _package_inits(folder):
        _ensure_file(folder, init, text, FileIO(), report)
    support = folder.root / support_path(folder.project.package)
    if not support.exists():
        atomic_write_text(support, support_source())
        report.written.append(_rel(folder, support))
    app_state = folder.root / app_state_path(folder.project.package)
    if not app_state.exists():
        atomic_write_text(app_state, app_state_source(folder.project, PROJECT_SOURCE))
        report.written.append(_rel(folder, app_state))
    return report.written


def vendored_modules(folder: ProjectFolder, registry: WidgetRegistry) -> set[str]:
    """The :data:`VENDORED` modules the project's widgets need (``_tks_plot`` for the Plot widget)."""
    used: set[str] = set()
    for form in folder.forms.values():
        for node in form.widgets():
            module = registry.get(node.type).module
            if module in VENDORED:
                used.add(module)
    return used


def sync_vendored(folder: ProjectFolder, registry: WidgetRegistry, report: GenerationReport | None = None) -> list[str]:
    """Write ``ui/_tks_plot.py`` (and the like) when a widget needs it; remove an unmodified one when
    none does, so an app without plots never imports matplotlib. Returns the files written or removed."""
    changed: list[str] = []
    ui_dir = folder.root / "src" / folder.project.package / "ui"
    used = vendored_modules(folder, registry)
    for module in VENDORED:
        path = ui_dir / f"{module}.py"
        existing = _read_disk(path)
        if module in used:
            text = vendored_source(module)
            if existing != text:
                atomic_write_text(path, text)
                changed.append(_rel(folder, path))
        elif existing is not None and check_generated(existing) == "ok":
            path.unlink()
            changed.append(_rel(folder, path))
    if report is not None:
        report.written.extend(changed)
    return changed


def sync_app_state(folder: ProjectFolder) -> bool:
    """Rewrite ``ui/_tks_app.py`` if the app variables changed. The preview calls it before each
    build, so unsaved app variables work there too. Returns whether the file was written."""
    path = folder.root / app_state_path(folder.project.package)
    text = app_state_source(folder.project, PROJECT_SOURCE)
    if _read_disk(path) == text:
        return False
    atomic_write_text(path, text)
    return True


def form_classes(folder: ProjectFolder) -> dict[str, str]:
    """Form id -> logic class name, for ``form.open`` in event sheets."""
    return {fid: form.meta.class_name for fid, form in folder.forms.items()}


def write_form_code(
    folder: ProjectFolder,
    registry: WidgetRegistry,
    fid: str,
    *,
    export: bool = False,
    root: Path | None = None,
) -> tuple[str, str, list[Problem]]:
    """The UI module and compiled events module of form ``fid``: (ui text, events text, problems).

    With ``export`` the UI wires events straight to methods of the events mixin.
    """
    project = folder.project
    form = folder.forms[fid]
    classes = form_classes(folder)
    compiled = compile_form_sheet(project, form, classes)
    source = folder.form_paths[fid]
    generated = generate_ui(project, form, registry, source=source, sheet_keys=set(compiled.triggers), export=export)
    events = events_source(
        project,
        form,
        compiled,
        source=sheet_path(source),
        export=export,
        keys=generated.keys,
        handlers=generated.handlers,
    )
    return generated.text, events, [*generated.problems, *sheet_problems(form, compiled)]


def sync_events(folder: ProjectFolder, fid: str) -> bool:
    """Rewrite ``ui/events_<form>.py`` if it would change. The preview imports it before the first save."""
    form = folder.forms[fid]
    project = folder.project
    compiled = compile_form_sheet(project, form, form_classes(folder))
    text = events_source(project, form, compiled, source=sheet_path(folder.form_paths[fid]))
    path = folder.root / events_path(project.package, fid)
    if _read_disk(path) == text:
        return False
    atomic_write_text(path, text)
    return True


def generate_project(
    folder: ProjectFolder,
    registry: WidgetRegistry,
    io: FileIO | None = None,
    *,
    now: _dt.datetime | None = None,
) -> GenerationReport:
    """Regenerate every form's UI module and add missing stubs. Never alters user code."""
    io = io or FileIO()
    report = GenerationReport()
    stamp = (now or _dt.datetime.now()).strftime("%Y%m%d-%H%M%S")
    project = folder.project
    package = project.package
    if has_errors(validate_project(project)):
        report.problems.append(
            Problem(ERROR, "codegen-skipped", "code was not generated because the project settings have errors")
        )
        return report
    root = folder.root
    pkg = root / "src" / package

    for init, text in _package_inits(folder):
        _ensure_file(folder, init, text, FileIO(), report)
    _write_generated(folder, root / support_path(package), support_source(), report, stamp, None)
    _write_generated(
        folder, root / app_state_path(package), app_state_source(project, PROJECT_SOURCE), report, stamp, None
    )
    sync_vendored(folder, registry, report)

    for fid, form in folder.forms.items():
        if _form_errors(form):
            report.problems.append(
                Problem(
                    ERROR,
                    "codegen-skipped",
                    f"code for form {fid!r} was not regenerated because the form has errors",
                    fid,
                )
            )
            continue
        ui_text, events_text, problems = write_form_code(folder, registry, fid)
        report.problems.extend(problems)
        _write_generated(folder, root / events_path(package, fid), events_text, report, stamp, fid)
        _write_generated(folder, root / ui_path(package, fid), ui_text, report, stamp, fid)

        lpath = root / logic_path(package, fid)
        template = logic_template(package, ui_module(fid), ui_class(form), form.meta.class_name, form.meta.title or fid)
        source = _ensure_file(folder, lpath, template, io, report)
        result = add_stubs(source, form.meta.class_name, form_stubs(form, registry))
        if result.error:
            report.problems.append(
                Problem(
                    ERROR,
                    "stubs-deferred",
                    f"handler stubs were not added: {result.error}",
                    fid,
                    file=_rel(folder, lpath),
                    line=result.error_line,
                )
            )
        elif result.changed:
            io.write(lpath, result.source)
            report.stubs_added[_rel(folder, lpath)] = result.added
            if _rel(folder, lpath) not in report.written:
                report.written.append(_rel(folder, lpath))

    entry = folder.forms.get(project.entry_form)
    if entry is not None:
        _ensure_file(
            folder,
            pkg / "app.py",
            app_template(project.name, package, project.entry_form, entry.meta.class_name),
            io,
            report,
        )
        _ensure_file(folder, pkg / "__main__.py", main_template(package), io, report)
    return report


# ------------------------------------------------------------------ analysis


def _logic_info(folder: ProjectFolder, form_id: str, io: FileIO) -> tuple[Path, str | None, LogicInfo | None]:
    form = folder.forms[form_id]
    path = folder.root / logic_path(folder.project.package, form_id)
    text = io.read(path)
    if text is None:
        return path, None, None
    return path, text, find_class_methods(text, form.meta.class_name)


def analyze_project(folder: ProjectFolder, registry: WidgetRegistry, io: FileIO | None = None) -> list[Problem]:
    """Code problems: generator warnings, hand-edited UI files, logic files that
    are broken, missing handlers and orphaned ones. Reads files but writes nothing.
    """
    io = io or FileIO()
    out: list[Problem] = []
    project = folder.project
    for file, message in registry.problems:
        out.append(Problem(WARNING, "custom-widget", f"custom widget {file}: {message}", file=file))
    if has_errors(validate_project(project)):
        return out
    for fid, form in folder.forms.items():
        if _form_errors(form):
            continue
        upath = folder.root / ui_path(project.package, fid)
        out.extend(write_form_code(folder, registry, fid)[2])
        existing = _read_disk(upath)
        if existing is not None and check_generated(existing) != "ok":
            out.append(
                Problem(
                    WARNING,
                    "generated-edited",
                    f"{_rel(folder, upath)} was edited by hand; the next save regenerates it and keeps a backup",
                    fid,
                    file=_rel(folder, upath),
                )
            )
        lpath, _text, info = _logic_info(folder, fid, io)
        rel = _rel(folder, lpath)
        handlers = form.handlers()
        if info is None:
            if handlers:
                out.append(
                    Problem(
                        WARNING, "logic-missing", f"{rel} does not exist yet; the next save creates it", fid, file=rel
                    )
                )
            continue
        if info.syntax_error:
            out.append(
                Problem(
                    ERROR,
                    "logic-syntax",
                    f"{rel} has a syntax error, so stubs cannot be added: {info.syntax_error}",
                    fid,
                    file=rel,
                    line=info.syntax_line,
                )
            )
            continue
        if info.class_line is None:
            out.append(
                Problem(
                    ERROR,
                    "logic-class",
                    f"{rel} does not define class {form.meta.class_name}",
                    fid,
                    file=rel,
                )
            )
            continue
        for handler, uses in handlers.items():
            if handler not in info.methods:
                uid, event = uses[0]
                out.append(
                    Problem(
                        WARNING,
                        "handler-missing",
                        f"handler {handler} ({_describe(form, uid, event)}) is not defined yet; the next save adds its stub",
                        fid,
                        uid,
                        file=rel,
                        line=info.class_end,
                    )
                )
        for method, line in info.methods.items():
            if method.startswith("on_") and method not in handlers:
                out.append(
                    Problem(
                        WARNING,
                        "handler-orphaned",
                        f"{method} is not bound to any event; TkStudio never deletes it",
                        fid,
                        file=rel,
                        line=line,
                    )
                )
    return out


# ------------------------------------------------------------------ single handler


def locate_handler(folder: ProjectFolder, form_id: str, handler: str, io: FileIO | None = None) -> tuple[Path, int]:
    """The logic file and line of ``handler``; the class (or line 1) if it is not defined."""
    path, _text, info = _logic_info(folder, form_id, io or FileIO())
    if info is None:
        return path, 1
    line = info.methods.get(handler) or info.class_line or info.syntax_line or 1
    return path, line


def ensure_handler(
    folder: ProjectFolder, registry: WidgetRegistry, form_id: str, handler: str, io: FileIO | None = None
) -> tuple[Path, int, str | None]:
    """Make sure ``handler`` exists in the form's logic class (adding its stub now).

    Returns ``(path, line, error)``. ``error`` is set when the stub could not
    be added (syntax error, class missing); the path and line still point at
    the best place to look.
    """
    io = io or FileIO()
    form = folder.forms[form_id]
    package = folder.project.package
    path = folder.root / logic_path(package, form_id)
    source = io.read(path)
    if source is None:
        source = logic_template(package, ui_module(form_id), ui_class(form), form.meta.class_name, form.meta.title)
        io.write(path, source)
    stubs = [s for s in form_stubs(form, registry) if s.name == handler] or [Stub(handler)]
    result = add_stubs(source, form.meta.class_name, stubs)
    if result.error:
        return path, result.error_line or 1, result.error
    if result.changed:
        io.write(path, result.source)
    info = find_class_methods(result.source, form.meta.class_name)
    return path, info.methods.get(handler, info.class_line or 1), None


# ------------------------------------------------------------------ renames


@dataclass
class RenamePlan:
    """What renaming a widget would change outside the form model."""

    old_name: str
    new_name: str
    #: (event, old handler, new handler) for handlers that follow the widget's name.
    handlers: list[tuple[str, str, str]] = field(default_factory=list)
    path: Path | None = None
    old_text: str | None = None
    new_text: str | None = None
    diff: str = ""
    error: str | None = None

    @property
    def touches_code(self) -> bool:
        return bool(self.diff)


def _renamed_handler(handler: str, old: str, new: str, event: str) -> str | None:
    if handler == default_handler_name(old, event):
        return default_handler_name(new, event)
    prefix = f"on_{old}_"
    if handler.startswith(prefix):
        return f"on_{new}_{handler[len(prefix) :]}"
    return None


def plan_rename(
    folder: ProjectFolder, form_id: str, node: WidgetNode, new_name: str, io: FileIO | None = None
) -> RenamePlan:
    """Handlers to rename with the widget, and the logic-file diff for them and ``self.<name>``."""
    io = io or FileIO()
    form = folder.forms[form_id]
    plan = RenamePlan(node.name, new_name)
    methods: dict[str, str] = {}
    shared = form.handlers()
    for event, binding in node.events.items():
        if not binding.handler:
            continue
        renamed = _renamed_handler(binding.handler, node.name, new_name, event)
        # A handler shared with other widgets keeps its name.
        if renamed and len(shared.get(binding.handler, [])) == 1:
            plan.handlers.append((event, binding.handler, renamed))
            methods[binding.handler] = renamed
    path = folder.root / logic_path(folder.project.package, form_id)
    text = io.read(path)
    plan.path = path
    if text is None:
        return plan
    result = rename_symbols(text, form.meta.class_name, methods, {node.name: new_name})
    if result.error:
        plan.error = result.error
        return plan
    plan.old_text = text
    plan.new_text = result.source
    if result.source != text:
        plan.diff = unified_diff(text, result.source, _rel(folder, path))
    return plan
