"""``python -m tkstudio_runtime.run``: launched by the designer's runner.

    python -m tkstudio_runtime.run --project <folder or .tkproj> --form <id> --mode preview|run|wire
                                   [--position X,Y] [--wire-modifier Control|Alt]

The designer passes ``TKSTUDIO_PORT`` and ``TKSTUDIO_TOKEN`` so the process
connects back over IPC. Without them it runs standalone: the preview builds
the form from the generated code on disk and errors only go to stderr.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from . import __version__
from .protocol import PROTOCOL_VERSION

MODES = ("preview", "run", "wire")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="tkstudio_runtime.run")
    parser.add_argument(
        "--version", action="version", version=f"tkstudio_runtime {__version__} (protocol {PROTOCOL_VERSION})"
    )
    parser.add_argument("--project", required=True, type=Path, help="project folder or .tkproj file")
    parser.add_argument("--form", required=True, help="form id to open")
    parser.add_argument("--mode", required=True, choices=MODES)
    parser.add_argument("--position", help="X,Y of the window, restored from the last run")
    parser.add_argument(
        "--wire-modifier",
        default="Control",
        choices=("Control", "Alt"),
        help="key held while clicking a widget in wire mode (default Control)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if not args.project.exists():
        print(f"error: {args.project} does not exist", file=sys.stderr)
        return 2
    from .project import ProjectLoadError, load_project

    try:
        info = load_project(args.project)
    except ProjectLoadError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.form not in info.forms:
        print(
            f"error: the project has no form {args.form!r} (forms: {', '.join(info.forms) or 'none'})", file=sys.stderr
        )
        return 2

    try:
        import tkinter  # noqa: F401
    except ImportError:
        print(
            "error: this Python has no tkinter. On Debian or Ubuntu install it with: sudo apt install python3-tk",
            file=sys.stderr,
        )
        return 4

    from .client import IpcClient
    from .dev import DevRun, parse_position
    from .support.paths import ENV_PROJECT_ROOT

    for i, path in enumerate(info.import_paths):
        if str(path) not in sys.path:
            sys.path.insert(i, str(path))
    os.environ[ENV_PROJECT_ROOT] = str(info.root)

    client = IpcClient.from_env(args.mode, args.form)
    dev = DevRun(info, args.mode, args.form, client, parse_position(args.position), wire_modifier=args.wire_modifier)
    try:
        return dev.run_preview() if args.mode == "preview" else dev.run_app()
    finally:
        if client is not None:
            client.close()


if __name__ == "__main__":
    raise SystemExit(main())
