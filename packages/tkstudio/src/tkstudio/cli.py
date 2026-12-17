"""Command-line entry point.

    tkstudio                       start the designer
    tkstudio design [project]      start the designer, optionally opening a project
    tkstudio new <folder> --name "My App" [--package myapp] [--theme clam]
    tkstudio validate <project folder or .tkproj> [--json]
    tkstudio info <project folder or .tkproj>
    tkstudio generate <project folder or .tkproj>   regenerate code and add missing handler stubs
    tkstudio imports <project> [--json]             refresh and show the tracked imports (writes the lock)
    tkstudio venv <project> [--install PKG ...]     create or update the dev venv, optionally adding packages
    tkstudio export <project> [--target windows|linux] [--mode onefile|onedir] [--console | --no-console]
                    [--no-smoke] [--archive] [--kit] [--safe-mode]

Exit codes: 0 ok, 1 validation errors, 2 usage or load error.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .export.venv import CommandError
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
    from .widgets.custom import folder_registry

    folder = ProjectFolder.open(Path(args.project))
    report = generate_project(folder, folder_registry(folder))
    for rel in report.written:
        print(f"  wrote {rel}")
    for rel, names in report.stubs_added.items():
        print(f"  {rel}: added {', '.join(names)}")
    for pr in report.problems:
        print(pr)
    print(f"{folder.project.name}: {report.summary()}")
    return 1 if has_errors(report.problems) else 0


#: The designer runs imports, venv and export as subprocesses; with --emit-result
#: the last stdout line is this marker followed by the result as JSON.
RESULT_MARK = "@@tkstudio-result "


def _emit(args: argparse.Namespace, payload: object) -> None:
    if getattr(args, "emit_result", False):
        print(RESULT_MARK + json.dumps(payload), flush=True)


def _cmd_imports(args: argparse.Namespace) -> int:
    from .imports import refresh, summary
    from .widgets.custom import folder_registry

    folder = ProjectFolder.open(Path(args.project))
    result = refresh(folder, folder_registry(folder))
    if args.json:
        rows = [
            {**row.entry.to_dict(), "version": row.version, "size": row.size, "why": row.why} for row in result.rows
        ]
        print(json.dumps({"modules": rows, "problems": problems_as_dicts(result.problems)}, indent=2))
    else:
        for row in result.rows:
            e = row.entry
            version = f" {e.dist}=={row.version}" if e.dist and row.version else ""
            print(f"  {e.name:<32} {e.kind:<12} {e.status:<9} {','.join(e.source):<16}{version}")
        for pr in result.problems:
            print(pr)
        print(f"{folder.project.name}: {summary(result)}")
    _emit(args, result.to_dict())
    return 1 if has_errors(result.problems) else 0


def _cmd_venv(args: argparse.Namespace) -> int:
    from .export.devenv import ensure_dev_venv
    from .widgets.custom import folder_registry

    folder = ProjectFolder.open(Path(args.project))
    python = ensure_dev_venv(folder, folder_registry(folder), install=args.install, log=_print_flush)
    print(f"{folder.project.name}: dev venv ready at {python}")
    _emit(args, {"python": str(python)})
    return 0


def _print_flush(line: str) -> None:
    print(line, flush=True)


def _cmd_export(args: argparse.Namespace) -> int:
    from .export import ExportOptions, export_project, host_target
    from .widgets.custom import folder_registry

    folder = ProjectFolder.open(Path(args.project))
    options = ExportOptions(
        target=args.target or host_target(),
        mode=args.mode,
        console=args.console,
        smoke=not args.no_smoke,
        archive=args.archive,
        kit=True if args.kit else None,
        generate=not args.no_generate,
        safe_mode=args.safe_mode,
    )
    result = export_project(folder, folder_registry(folder), options, log=_print_flush)
    status = "ok" if result.ok else "FAILED"
    print(f"{folder.project.name}: export {status} in {result.seconds:.0f} s; log: {result.log_file}")
    _emit(args, result.to_dict())
    return 0 if result.ok else 1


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

    imp = sub.add_parser("imports", help="refresh the tracked imports and write the lock file")
    imp.add_argument("project")
    imp.add_argument("--json", action="store_true", help="machine-readable output")
    imp.add_argument("--emit-result", action="store_true", help=argparse.SUPPRESS)
    imp.set_defaults(func=_cmd_imports)

    venv = sub.add_parser("venv", help="create or update the project's dev venv")
    venv.add_argument("project")
    venv.add_argument("--install", nargs="+", default=[], metavar="PKG", help="also install these packages")
    venv.add_argument("--emit-result", action="store_true", help=argparse.SUPPRESS)
    venv.set_defaults(func=_cmd_venv)

    exp = sub.add_parser("export", help="build an executable (or a build kit for the other OS)")
    exp.add_argument("project")
    exp.add_argument("--target", choices=("windows", "linux"), help="default: this machine's OS")
    exp.add_argument("--mode", choices=("onefile", "onedir"), help="default: the target's export profile")
    console = exp.add_mutually_exclusive_group()
    console.add_argument("--console", dest="console", action="store_true", default=None)
    console.add_argument("--no-console", dest="console", action="store_false")
    exp.add_argument("--no-smoke", action="store_true", help="skip the smoke test")
    exp.add_argument("--archive", action="store_true", help="also pack the result as .zip or .tar.gz")
    exp.add_argument("--kit", action="store_true", help="write a build kit even for this machine's OS")
    exp.add_argument(
        "--safe-mode", action="store_true", help="build without the default excludes (when an exclude breaks a library)"
    )
    exp.add_argument("--no-generate", action="store_true", help="do not regenerate code first")
    exp.add_argument("--emit-result", action="store_true", help=argparse.SUPPRESS)
    exp.set_defaults(func=_cmd_export)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        args = parser.parse_args(["design"])
    try:
        return int(args.func(args))
    except (ModelError, ValueError, FileExistsError, CommandError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
