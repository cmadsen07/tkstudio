"""``python -m tkstudio_runtime.run``: launched by the designer's runner.

Milestone M0 only defines and validates the command line. Preview, run and
wire modes are implemented in M3/M4.
"""

from __future__ import annotations

import argparse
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
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if not args.project.exists():
        print(f"error: {args.project} does not exist")
        return 2
    print(f"tkstudio_runtime: mode {args.mode!r} is not implemented yet (milestone M3)")
    return 3


if __name__ == "__main__":
    raise SystemExit(main())
