"""Command-line entry point.

    tkstudio                       start the designer
    tkstudio design [project]      start the designer, optionally opening a project
    tkstudio new <folder> --name "My App" [--package myapp] [--theme clam]
    tkstudio validate <project folder or .tkproj> [--json]
    tkstudio info <project folder or .tkproj>
    tkstudio generate <project folder or .tkproj>   regenerate code and add missing handler stubs

Exit codes: 0 ok, 1 validation errors, 2 usage or load error.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .model.errors import ModelError
from .model.io import ProjectFolder
from .model.validation import has_errors, problems_as_dicts


def _cmd_new(args: argparse.Namespace) -> int:
    folder = ProjectFolder.create(Path(args.folder), args.name, args.package, ttk_theme=args.theme)
    print(f"Created {folder.project.name} at {folder.root}")
    print(f"  project file: {folder.project_file.name}")
    print(f"  package:      src/{folder.project.package}")
    return 0


def _cmd_validate(args: argparse.Namespace) -> int:
    folder = ProjectFolder.open(Path(args.project))
    problems = folder.validate()
    if args.json:
        print(json.dumps(problems_as_dicts(problems), indent=2))
    else:
        for pr in problems:
            print(pr)
        errors = sum(pr.severity == "error" for pr in problems)
        warnings = len(problems) - errors
        print(f"{folder.project.name}: {errors} error(s), {warnings} warning(s)")
    return 1 if has_errors(problems) else 0


def _cmd_info(args: argparse.Namespace) -> int:
    folder = ProjectFolder.open(Path(args.project))
    pr = folder.project
    print(f"{pr.name} (package {pr.package}, python {pr.python}, theme {pr.ttk_theme})")
    for fid, form in folder.forms.items():
        count = sum(1 for _ in form.widgets())
        marker = " [entry]" if fid == pr.entry_form else ""
        print(f"  {fid}: {form.meta.class_name}, {form.meta.kind}, {count} widget(s){marker}")
    for target, profile in pr.export.items():
        print(f"  export {target}: {profile.mode}, console={'on' if profile.console else 'off'}")
    if folder.migrated:
        print(f"  migrated on load (save to keep): {', '.join(sorted(folder.migrated))}")
    return 0


def _cmd_generate(args: argparse.Namespace) -> int:
    from .codegen import generate_project
    from .widgets.builtin import builtin_registry

    folder = ProjectFolder.open(Path(args.project))
    report = generate_project(folder, builtin_registry())
    for rel in report.written:
        print(f"  wrote {rel}")
    for rel, names in report.stubs_added.items():
        print(f"  {rel}: added {', '.join(names)}")
    for pr in report.problems:
        print(pr)
    print(f"{folder.project.name}: {report.summary()}")
    return 1 if has_errors(report.problems) else 0


def _cmd_design(args: argparse.Namespace) -> int:
    try:
        import PySide6  # noqa: F401
    except ImportError:
        print('error: the designer needs PySide6; install it with: pip install "tkstudio[gui]"', file=sys.stderr)
        return 2
    from .qt.app import run

    return run(Path(args.project) if args.project else None)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="tkstudio", description="Visual GUI builder for tkinter.")
    parser.add_argument("--version", action="version", version=f"tkstudio {__version__}")
    sub = parser.add_subparsers(dest="command")

    design = sub.add_parser("design", help="start the designer (the default with no command)")
    design.add_argument("project", nargs="?", default=None)
    design.set_defaults(func=_cmd_design)

    new = sub.add_parser("new", help="create a new project")
    new.add_argument("folder")
    new.add_argument("--name", required=True)
    new.add_argument("--package", default=None)
    new.add_argument("--theme", default="clam")
    new.set_defaults(func=_cmd_new)

    val = sub.add_parser("validate", help="check a project for problems")
    val.add_argument("project")
    val.add_argument("--json", action="store_true", help="machine-readable output")
    val.set_defaults(func=_cmd_validate)

    info = sub.add_parser("info", help="summarize a project")
    info.add_argument("project")
    info.set_defaults(func=_cmd_info)

    gen = sub.add_parser("generate", help="regenerate the UI code and add missing handler stubs")
    gen.add_argument("project")
    gen.set_defaults(func=_cmd_generate)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        args = parser.parse_args(["design"])
    try:
        return int(args.func(args))
    except (ModelError, ValueError, FileExistsError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
