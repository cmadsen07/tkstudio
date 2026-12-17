"""Import tracer: which modules a dev run loads beyond a bare tkinter app.

The baseline is ``sys.modules`` when the tracer is created, after the
runtime has imported tkinter and its own modules. :meth:`ImportTracer.new`
returns the names that appeared since the last call, so the runtime sends
``imports.trace`` only with what is new. The designer merges them into
``.tkstudio/trace/runtime.json`` and proposes dynamically loaded packages as
hidden imports.
"""

from __future__ import annotations

import sys

__all__ = ["ImportTracer"]


class ImportTracer:
    def __init__(self, ignore: tuple[str, ...] = ()) -> None:
        self._seen = set(sys.modules)
        self._count = len(sys.modules)
        self._ignore = tuple(ignore)

    def _ignored(self, name: str) -> bool:
        return any(name == p or name.startswith(p + ".") for p in self._ignore)

    def new(self) -> list[str]:
        """Modules loaded since the last call (cheap when nothing changed)."""
        if len(sys.modules) == self._count:
            return []
        current = set(sys.modules)
        self._count = len(current)
        fresh = current - self._seen
        self._seen |= fresh
        return sorted(n for n in fresh if not self._ignored(n))
