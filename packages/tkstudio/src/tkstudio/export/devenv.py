"""The project's dev venv: create it, install the lock's distributions, add packages.

Dev runs (preview, run, wire) use this venv's Python, so the app runs in the
same kind of environment it ships with. ``tkstudio_runtime`` is not
installed into it: the runner puts the installed runtime's sources first on
``PYTHONPATH`` (see :mod:`tkstudio.runner.launch`).
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from ..imports.lock import load_lock
from ..imports.tracker import TrackResult, refresh
from ..model.io import ProjectFolder
from ..widgets.descriptor import WidgetRegistry
from .venv import Cancel, CommandError, Log, create_venv, dev_python, dev_venv_dir, probe
from .venv import install as pip_install

__all__ = ["ensure_dev_venv", "install_packages"]


def ensure_dev_venv(
    folder: ProjectFolder,
    registry: WidgetRegistry,
    *,
    install: Sequence[str] = (),
    log: Log = print,
    cancel: Cancel | None = None,
) -> Path:
    """Create the dev venv if it is missing, install the lock's pinned distributions and ``install``.

    Afterwards the imports are refreshed, which pins the versions of newly
    installed packages in the lock. Returns the venv's Python.
    """
    python = dev_python(folder.root, fallback=False)
    if python is None:
        venv = dev_venv_dir(folder.root)
        log(f"Creating the dev venv in {venv.relative_to(folder.root).as_posix()}")
        python = create_venv(venv, log, cancel=cancel)
    answer = probe(python)
    if not answer.get("tkinter"):
        raise CommandError(
            f"the dev venv's Python ({python}) has no tkinter. On Debian or Ubuntu: sudo apt install python3-tk"
        )
    lock = load_lock(folder.root)
    pinned = [f"{d}=={v}" for d, v in sorted(lock.distributions.items())] if lock else []
    wanted = [*pinned, *install]
    if wanted:
        pip_install(python, wanted, log, cancel=cancel)
    else:
        log("No third-party distributions to install.")
    refresh(folder, registry)
    return python


def install_packages(
    folder: ProjectFolder,
    registry: WidgetRegistry,
    packages: Sequence[str],
    *,
    log: Log = print,
    cancel: Cancel | None = None,
) -> TrackResult:
    """Install ``packages`` into the dev venv (creating it first if needed) and refresh the lock."""
    ensure_dev_venv(folder, registry, install=packages, log=log, cancel=cancel)
    return refresh(folder, registry)
