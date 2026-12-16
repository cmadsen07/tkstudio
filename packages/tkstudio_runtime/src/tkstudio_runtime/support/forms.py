"""Base class of every generated form UI class.

Generated ``ui_<form>.py`` modules subclass :class:`FormBase`. It routes
widget events to handler methods of the user's logic class, so the generated
code never names a handler directly and a missing handler fails with a clear
message instead of an ``AttributeError`` at build time.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from typing import Any, ClassVar

ENV_SMOKE = "TKSTUDIO_SMOKE"


class FormBase:
    """Event routing shared by generated forms.

    ``_tks_handlers`` maps ``(widget name or menu uid, event)`` to the handler
    method name; the generated subclass fills it in. The dev runtime may set
    ``FormBase._tks_dispatch_hook`` to run event-sheet rows before the handler,
    and ``FormBase._tks_build_hook`` to see each form once its widgets exist
    (wire mode and the preview use it to map widgets back to their uids).
    """

    #: Name of the form's root container; form events are keyed by it.
    _tks_root: ClassVar[str] = ""
    _tks_uids: ClassVar[dict[str, str]] = {}
    _tks_handlers: ClassVar[dict[tuple[str, str], str]] = {}
    _tks_dispatch_hook: ClassVar[Callable[..., Any] | None] = None
    _tks_build_hook: ClassVar[Callable[[Any], None] | None] = None

    def _tks_dispatch(self, name: str, event: str) -> Callable[..., Any]:
        """A callable for a tk ``command=``, ``bind`` or trace that calls the handler."""
        handler = self._tks_handlers.get((name, event))

        def call(*args: Any) -> Any:
            hook = FormBase._tks_dispatch_hook
            if hook is not None:
                return hook(self, name, event, handler, args)
            if handler is None:
                return None
            method = getattr(self, handler, None)
            if method is None:
                raise AttributeError(
                    f"{type(self).__name__}.{handler} is not defined; it handles {event!r} on {name!r}. "
                    "Save the project in TkStudio to add its stub."
                )
            return method(*args)

        return call

    def _tks_built(self) -> None:
        """Called by the generated ``__init__`` after ``_build_ui``; a no-op outside TkStudio's dev runs."""
        hook = FormBase._tks_build_hook
        if hook is not None:
            hook(self)

    def _tks_close(self) -> None:
        """WM_DELETE_WINDOW: a ``closing`` handler that returns ``False`` keeps the window open."""
        if self._tks_dispatch(self._tks_root, "closing")() is False:
            return
        self.master.destroy()

    def _tks_smoke(self) -> None:
        """With ``TKSTUDIO_SMOKE`` set, quit 2 s after start (export smoke test)."""
        if os.environ.get(ENV_SMOKE):
            self.master.after(2000, self.master.quit)
