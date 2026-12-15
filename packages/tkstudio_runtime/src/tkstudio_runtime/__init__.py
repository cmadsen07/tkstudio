"""TkStudio runtime: development services for apps built with TkStudio.

This package is installed only in a project's dev venv. Exported apps never
import it; the few helpers they need are vendored from :mod:`.support`.
It depends on nothing but the standard library (tkinter included).
"""

__version__ = "0.1.0.dev0"
