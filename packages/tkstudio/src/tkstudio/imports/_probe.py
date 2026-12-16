"""Environment probe, run by path inside a project's dev (or build) Python.

    python -I _probe.py < request.json > answer.json

Standard library only, and it must not import anything from tkstudio,
because the interpreter it runs in has no TkStudio installed. The request is
``{"modules": ["numpy", "requests", ...]}`` (top-level names). The answer
says which of them can be found, which distributions provide them, and
each distribution's version and installed size (summed from its RECORD).
Nothing is imported except ``tkinter`` (to check Tk is usable).
"""

import importlib.metadata as md
import importlib.util
import json
import sys


def _dist_info(name):
    try:
        dist = md.distribution(name)
    except md.PackageNotFoundError:
        return None
    size = 0
    for f in dist.files or ():
        size += int(getattr(f, "size", None) or 0)
    return {"version": dist.version, "size": size}


def main():
    raw = sys.stdin.read()
    request = json.loads(raw) if raw.strip() else {}
    names = sorted(set(request.get("modules", [])))
    try:
        pkg_dists = md.packages_distributions()
    except Exception:  # very old or broken metadata
        pkg_dists = {}
    try:
        import tkinter

        tk_ok = bool(tkinter.TkVersion)
    except Exception:
        tk_ok = False
    modules = {}
    dists = {}
    for name in names:
        try:
            found = importlib.util.find_spec(name) is not None
        except (ImportError, ValueError):
            found = False
        owners = sorted(set(pkg_dists.get(name, [])))
        modules[name] = {"found": found, "dists": owners}
        for dist in owners:
            if dist not in dists:
                info = _dist_info(dist)
                if info is not None:
                    dists[dist] = info
    answer = {
        "python": "{}.{}.{}".format(*sys.version_info[:3]),
        "minor": "{}.{}".format(*sys.version_info[:2]),
        "executable": sys.executable,
        "platform": sys.platform,
        "tkinter": tk_ok,
        "stdlib": sorted(sys.stdlib_module_names),
        "modules": modules,
        "dists": dists,
    }
    sys.stdout.write(json.dumps(answer))


if __name__ == "__main__":
    main()
