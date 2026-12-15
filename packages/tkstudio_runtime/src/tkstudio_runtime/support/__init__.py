"""Helpers that exported apps use. The exporter copies the ones a project
needs into ``_tks_support.py``, so they must stay self-contained:
standard library only, no imports from the rest of ``tkstudio_runtime``.
"""

from .paths import resource_path
from .tkvars import safe_get

__all__ = ["resource_path", "safe_get"]
