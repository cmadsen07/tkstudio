"""Find ``file:line`` locations in runner output so the Output panel can link them."""

from __future__ import annotations

import re
from pathlib import Path

__all__ = ["find_location"]

# Python tracebacks: File "C:\proj\src\app\logic\main.py", line 12, in on_go
_TRACE = re.compile(r'File "(?P<file>[^"<>]+)", line (?P<line>\d+)')
# Tools and warnings: C:\proj\file.py:12: or src/app/x.py:12:5
_COLON = re.compile(r"(?P<file>(?:[A-Za-z]:)?[^\s:\"'<>]+\.py):(?P<line>\d+)")


def find_location(text: str, root: Path | None = None) -> tuple[Path, int] | None:
    """The first existing ``file:line`` mentioned in ``text``; relative paths resolve against ``root``."""
    for pattern in (_TRACE, _COLON):
        for m in pattern.finditer(text):
            path = Path(m.group("file"))
            if not path.is_absolute():
                if root is None:
                    continue
                path = Path(root) / path
            if path.is_file():
                return path, int(m.group("line"))
    return None
