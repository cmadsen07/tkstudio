"""The export pipeline: validate, flatten, verify, build venv, spec, PyInstaller, smoke test.

PyInstaller cannot cross-compile, so a full build runs only when the target
is the host OS. For the other OS the pipeline stops after writing the spec
and produces a build kit (flattened source, spec, ``requirements.lock.txt``
and ``build.sh`` or ``build.bat``) to run on that machine.

Everything is Qt-free. Progress goes to a ``log`` callback one line at a
time, and a :class:`~tkstudio.export.venv.Cancel` stops the current step.
"""

from __future__ import annotations

import dataclasses
import os
import re
import shutil
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

from ..codegen.naming import ui_module
from ..codegen.project import analyze_project, generate_project
from ..imports.lock import ImportsLock
from ..imports.tracker import TrackResult, refresh
from ..model.io import ProjectFolder, atomic_write_text
from ..model.project import EXPORT_MODES, EXPORT_TARGETS, ExportProfile
from ..model.validation import ERROR, WARNING, Problem
from ..widgets.descriptor import WidgetRegistry
from .flatten import ENTRY_SCRIPT, ENV_SMOKE_LOG, flatten, verify
from .report import HISTORY_FILE, BuildRecord, append_history, explain, fmt_size, load_history, size_report
from .spec import SpecOptions, app_name, generate_spec, version_file_text
from .venv import Cancel, Cancelled, CommandError, Log, create_venv, host_target, install, run_logged, venv_python

__all__ = [
    "BUILD_DIR",
    "DIST_DIR",
    "PYINSTALLER_REQUIREMENT",
    "ExportOptions",
    "ExportResult",
    "build_dir",
    "executable_path",
    "export_project",
    "kit_scripts",
    "parse_warnings",
    "plan_datas",
]

BUILD_DIR = ".tkstudio/build"
DIST_DIR = "dist"
#: Windows version resource in the build folder.
VERSION_FILE = "version_info.txt"
#: PyInstaller pinned for build venvs and build kits. TKSTUDIO_PYINSTALLER overrides it.
PYINSTALLER_REQUIREMENT = os.environ.get("TKSTUDIO_PYINSTALLER", "pyinstaller==6.22.3")
ENV_SMOKE = "TKSTUDIO_SMOKE"


@dataclass
class ExportOptions:
    target: str
    #: Override the profile's mode ("onefile" or "onedir") or console flag for this export.
    mode: str | None = None
    console: bool | None = None
    smoke: bool = True
    smoke_timeout: float = 120.0
    #: Also pack the result as .zip (Windows) or .tar.gz (Linux).
    archive: bool = False
    #: Produce a build kit instead of building. ``None``: only when the target is not the host OS.
    kit: bool | None = None
    #: Regenerate code first (the CLI does; the designer has just saved).
    generate: bool = True
    #: Build without the default excludes (only the Imports panel's manual excludes), as a fallback
    #: when an exclude breaks a library.
    safe_mode: bool = False


@dataclass
class ExportResult:
    ok: bool
    target: str
    kit: bool
    problems: list[Problem] = field(default_factory=list)
    #: The executable (full build) or the kit folder.
    output: Path | None = None
    archive: Path | None = None
    smoke: bool | None = None
    size: int | None = None
    log_file: Path | None = None
    seconds: float = 0.0
    #: Estimated bytes per bundled package (full builds), largest first.
    groups: dict[str, int] = field(default_factory=dict)
    #: Why the size differs from the previous build of the target, in sentences.
    explanation: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        out = dataclasses.asdict(self)
        for key in ("output", "archive", "log_file"):
            out[key] = None if out[key] is None else str(out[key])
        return out

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ExportResult:
        fields = dict(data)
        fields["problems"] = [Problem(**p) for p in data.get("problems", [])]
        for key in ("output", "archive", "log_file"):
            fields[key] = None if data.get(key) is None else Path(data[key])
        return cls(**fields)


def build_dir(root: Path, target: str) -> Path:
    return Path(root) / BUILD_DIR / target


def executable_path(dist: Path, name: str, target: str, mode: str) -> Path:
    exe = name + (".exe" if target == "windows" else "")
    return dist / exe if mode == "onefile" else dist / name / exe


def _posix(rel: str) -> PurePosixPath | None:
    path = PurePosixPath(rel.replace("\\", "/"))
    if path.is_absolute() or ".." in path.parts or not path.parts or ":" in path.parts[0]:
        return None
    return path


def plan_datas(folder: ProjectFolder, profile: ExportProfile) -> tuple[list[tuple[str, str]], list[Problem]]:
    """Data files to bundle as (project-relative source, bundle folder), and problems with them.

    The profile's ``data_files`` come first. ``assets/`` is bundled as ``assets``
    when it holds any file and the profile does not mention it, so
    ``resource_path("assets/...")`` works in every build.
    """
    out: list[tuple[str, str]] = []
    problems: list[Problem] = []
    for src, dst in profile.data_files:
        path = _posix(src)
        dest = _posix(dst) if dst not in ("", ".") else PurePosixPath(".")
        if path is None or dest is None:
            problems.append(Problem(ERROR, "export-data", f"data file {src!r} -> {dst!r} must use relative paths"))
            continue
        if not (folder.root / path).exists():
            problems.append(Problem(ERROR, "export-data", f"data file {src} does not exist", file=src))
            continue
        out.append((path.as_posix(), dest.as_posix()))
    assets = folder.root / "assets"
    covered = any(src == "assets" or src.startswith("assets/") for src, _ in out)
    if not covered and assets.is_dir() and any(p.is_file() for p in assets.rglob("*")):
        out.append(("assets", "assets"))
    return out, problems


_WARN_LINE = re.compile(r"^missing module named (?P<mod>\S+) - imported by (?P<by>.+)$")


def parse_warnings(text: str, package: str) -> list[str]:
    """Modules PyInstaller could not find that the project's own code imports at top level."""
    out: list[str] = []
    for line in text.splitlines():
        m = _WARN_LINE.match(line.strip())
        if not m:
            continue
        for importer in m.group("by").split(", "):
            mod, _, tag = importer.partition(" (")
            mod = mod.strip()
            if (mod == package or mod.startswith(package + ".")) and "top-level" in tag:
                name = m.group("mod")
                if name not in out:
                    out.append(name)
                break
    return out


def kit_scripts(name: str, target: str, mode: str, python_minor: str | None) -> dict[str, str]:
    """``build.sh`` (Linux) or ``build.bat`` (Windows) plus a README for a build kit."""
    exe_rel = executable_path(PurePosixPath("dist"), name, target, mode).as_posix()  # type: ignore[arg-type]
    minor = python_minor or "3"
    readme = (
        f"Build kit for {name} ({target}, {mode}). Made by TkStudio.\n\n"
        f"Needs Python {minor} with tkinter on a {target.capitalize()} machine.\n"
        + (
            "Run build.bat from this folder (cmd or PowerShell: .\\build.bat).\n"
            if target == "windows"
            else "On Debian/Ubuntu: sudo apt install python3-venv python3-tk\nRun: sh build.sh\n"
        )
        + f"The result is {exe_rel}. The script ends with a 2-second smoke test of it.\n"
    )
    if target == "windows":
        exe_win = exe_rel.replace("/", "\\")
        script = (
            "@echo off\r\n"
            "setlocal\r\n"
            'cd /d "%~dp0"\r\n'
            f"set PY=py -{minor}\r\n"
            '%PY% -c "" 2>nul || set PY=python\r\n'
            "if not exist .venv\\Scripts\\python.exe %PY% -m venv .venv || goto :fail\r\n"
            ".venv\\Scripts\\python -m pip install --disable-pip-version-check -r requirements.lock.txt"
            " || goto :fail\r\n"
            f".venv\\Scripts\\python -m PyInstaller --noconfirm --clean --distpath dist --workpath work {name}.spec"
            " || goto :fail\r\n"
            "echo Smoke test...\r\n"
            f"set {ENV_SMOKE}=1\r\n"
            f'start "" /wait "{exe_win}"\r\n'
            "if errorlevel 1 goto :fail\r\n"
            f"echo Build OK: {exe_win}\r\n"
            "exit /b 0\r\n"
            ":fail\r\n"
            "echo Build failed.\r\n"
            "exit /b 1\r\n"
        )
        return {"build.bat": script, "README.txt": readme.replace("\n", "\r\n")}
    script = (
        "#!/bin/sh\n"
        "set -e\n"
        'cd "$(dirname "$0")"\n'
        f'PY="${{PYTHON:-python{minor}}}"\n'
        'command -v "$PY" >/dev/null 2>&1 || PY=python3\n'
        '[ -x .venv/bin/python ] || "$PY" -m venv .venv\n'
        ".venv/bin/python -m pip install --disable-pip-version-check -r requirements.lock.txt\n"
        f".venv/bin/python -m PyInstaller --noconfirm --clean --distpath dist --workpath work {name}.spec\n"
        "echo 'Smoke test...'\n"
        'RUN=""\n'
        'if [ -z "$DISPLAY" ] && command -v xvfb-run >/dev/null 2>&1; then RUN="xvfb-run -a"; fi\n'
        f"{ENV_SMOKE}=1 $RUN ./{exe_rel}\n"
        f"echo 'Build OK: {exe_rel}'\n"
    )
    return {"build.sh": script, "README.txt": readme}


def _dir_size(path: Path) -> int:
    if path.is_file():
        return path.stat().st_size
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file())


class _Export:
    def __init__(
        self,
        folder: ProjectFolder,
        registry: WidgetRegistry,
        options: ExportOptions,
        log: Log,
        cancel: Cancel | None,
    ) -> None:
        self.folder = folder
        self.registry = registry
        self.opts = options
        self.cancel = cancel or Cancel()
        self.target = options.target
        self.profile = folder.project.export.get(self.target) or ExportProfile()
        self.mode = options.mode or self.profile.mode
        self.console = self.profile.console if options.console is None else options.console
        self.kit = options.kit if options.kit is not None else self.target != host_target()
        self.name = app_name(folder.project.name, folder.project.package)
        self.build = build_dir(folder.root, self.target)
        self.dist = folder.root / DIST_DIR / self.target
        self.result = ExportResult(ok=False, target=self.target, kit=self.kit)
        self._lines: list[str] = []
        self._log = log

    def log(self, line: str) -> None:
        self._lines.append(line)
        self._log(line)

    def step(self, title: str) -> None:
        self.cancel.check()
        self.log(f"== {title}")

    def fail(self, problems: list[Problem]) -> ExportResult:
        self.result.problems.extend(problems)
        for pr in problems:
            self.log(str(pr))
        self.log("Export stopped.")
        return self.result

    # ------------------------------------------------------------------ steps

    def validate(self) -> tuple[list[Problem], TrackResult]:
        problems: list[Problem] = []
        if self.opts.generate:
            report = generate_project(self.folder, self.registry)
            for rel in report.written:
                self.log(f"wrote {rel}")
            problems.extend(report.problems)
        problems.extend(self.folder.validate())
        problems.extend(analyze_project(self.folder, self.registry))
        tracked = refresh(self.folder, self.registry)
        problems.extend(tracked.problems)
        if self.target not in EXPORT_TARGETS:
            problems.append(Problem(ERROR, "export-target", f"unknown target {self.target!r}"))
        if self.mode not in EXPORT_MODES:
            problems.append(Problem(ERROR, "export-mode", f"unknown mode {self.mode!r}"))
        icon = self.profile.icon
        if icon:
            path = _posix(icon)
            if path is None or not (self.folder.root / path).is_file():
                problems.append(Problem(ERROR, "export-icon", f"icon {icon} does not exist", file=icon))
            elif self.target == "windows" and path.suffix.lower() != ".ico":
                problems.append(Problem(ERROR, "export-icon", f"the Windows icon must be an .ico file, not {icon}"))
        splash = self.profile.splash
        if splash:
            path = _posix(splash)
            if path is None or not (self.folder.root / path).is_file():
                problems.append(Problem(ERROR, "export-splash", f"splash image {splash} does not exist", file=splash))
            elif path.suffix.lower() not in (".png", ".jpg", ".jpeg", ".gif"):
                problems.append(
                    Problem(ERROR, "export-splash", f"the splash image must be a PNG, JPEG or GIF: {splash}")
                )
        info = self.profile.version_info
        if self.target == "windows" and info.file_version:
            parts = info.file_version.split(".")
            if not 1 <= len(parts) <= 4 or not all(p.isdigit() and int(p) < 65536 for p in parts):
                problems.append(
                    Problem(
                        ERROR,
                        "export-version",
                        f"file version {info.file_version!r} must be 1 to 4 numbers below 65536, like 1.2.0",
                    )
                )
        _, data_problems = plan_datas(self.folder, self.profile)
        problems.extend(data_problems)
        lock = tracked.lock
        excluded = set(lock.all_excludes())
        for entry in lock.modules:
            if entry.kind == "third-party" and entry.status != "excluded":
                top = entry.name.partition(".")[0]
                if entry.name in excluded or top in excluded:
                    problems.append(
                        Problem(
                            WARNING,
                            "export-excluded",
                            f"{entry.name} is imported but excluded from builds; remove it from the excludes "
                            "in the Imports panel if the app needs it",
                        )
                    )
        if lock.python and lock.python != "{}.{}".format(*sys.version_info[:2]) and not self.kit:
            problems.append(
                Problem(
                    WARNING,
                    "export-python",
                    f"the lock was made with Python {lock.python} but the build venv uses {{}}.{{}}".format(
                        *sys.version_info[:2]
                    ),
                )
            )
        return problems, tracked

    def write_build_folder(self, lock: ImportsLock) -> Path:
        flat = flatten(self.folder, self.build, self.registry)
        if flat.compiled:
            self.log(f"compiled the event wiring of {len(flat.compiled)} form(s) to direct method calls")
        for rel in flat.stripped:
            self.log(f"removed dev hooks from {rel}")
        self.log(f"{len(flat.files)} module(s) in {flat.src.relative_to(self.folder.root).as_posix()}")
        issues = verify(flat.src)
        if issues:
            raise _Stop([Problem(ERROR, "export-verify", issue) for issue in issues])
        self.log("verified: no tkstudio_runtime imports, no dev hooks, no _tks_dispatch calls")

        data = self.build / "data"
        if data.exists():
            shutil.rmtree(data)
        datas, _ = plan_datas(self.folder, self.profile)
        spec_datas: list[tuple[str, str]] = []
        for src, dst in datas:
            source = self.folder.root / src
            copy = data / src
            copy.parent.mkdir(parents=True, exist_ok=True)
            if source.is_dir():
                shutil.copytree(source, copy, ignore=shutil.ignore_patterns("__pycache__", ".DS_Store"))
            else:
                shutil.copy2(source, copy)
            spec_datas.append((f"data/{src}", dst))
        icon = None
        if self.profile.icon and self.target == "windows":
            icon_src = self.folder.root / self.profile.icon
            icon_copy = data / "icon" / icon_src.name
            icon_copy.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(icon_src, icon_copy)
            icon = f"data/icon/{icon_src.name}"
        splash = None
        if self.profile.splash:
            splash_src = self.folder.root / self.profile.splash
            splash_copy = data / "splash" / splash_src.name
            splash_copy.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(splash_src, splash_copy)
            splash = f"data/splash/{splash_src.name}"
            self.log(f"splash screen: {self.profile.splash} (closes when the first form is built)")
        version_file = None
        version_path = self.build / VERSION_FILE
        if self.target == "windows":
            atomic_write_text(version_path, version_file_text(self.name, self.profile.version_info))
            version_file = VERSION_FILE
            self.log(f"version info: {self.profile.version_info.file_version or '1.0.0'}")
        elif version_path.exists():
            version_path.unlink()
        excludes = lock.all_excludes()
        if self.opts.safe_mode:
            excludes = sorted(set(lock.manual_exclude))
            self.log("safe mode: building without the default excludes (only the manual ones)")
        self.excludes = excludes
        self.datas = [f"{src} -> {dst}" for src, dst in datas]

        package = self.folder.project.package
        # Every form's logic and UI module: forms opened with open_form() are imported inside methods.
        forms = [m for fid in self.folder.forms for m in (f"{package}.logic.{fid}", f"{package}.ui.{ui_module(fid)}")]
        hidden = [*lock.hiddenimports(), package, f"{package}.__main__", f"{package}.app", *forms]
        spec = generate_spec(
            SpecOptions(
                name=self.name,
                target=self.target,
                mode=self.mode,
                console=self.console,
                icon=icon,
                datas=spec_datas,
                hiddenimports=hidden,
                excludes=excludes,
                entry=ENTRY_SCRIPT,
                title=self.folder.project.name,
                version_file=version_file,
                splash=splash,
            )
        )
        spec_path = self.build / f"{self.name}.spec"
        atomic_write_text(spec_path, spec)
        requirements = [*lock.requirements(), PYINSTALLER_REQUIREMENT]
        atomic_write_text(self.build / "requirements.lock.txt", "\n".join(requirements) + "\n")
        self.log(f"wrote {spec_path.relative_to(self.folder.root).as_posix()} ({self.mode}, console {self.console})")
        return spec_path

    def build_venv(self, lock: ImportsLock) -> Path:
        venv = self.build / "venv"
        stamp = venv / "tkstudio-lock.hash"
        wanted = lock.env_hash(PYINSTALLER_REQUIREMENT)
        python = venv_python(venv)
        if python.is_file() and stamp.is_file() and stamp.read_text(encoding="utf-8").strip() == wanted:
            self.log("build venv is up to date (lock unchanged)")
            return python
        if venv.exists():
            self.log("lock changed: recreating the build venv")
            shutil.rmtree(venv)
        python = create_venv(venv, self.log, cancel=self.cancel)
        install(python, [*lock.requirements(), PYINSTALLER_REQUIREMENT], self.log, cancel=self.cancel)
        atomic_write_text(stamp, wanted + "\n")
        return python

    def pyinstaller(self, python: Path, spec: Path) -> Path:
        self.dist.mkdir(parents=True, exist_ok=True)
        work = self.build / "work"
        run_logged(
            [python, "-m", "PyInstaller", "--noconfirm", "--clean", "--distpath", self.dist, "--workpath", work, spec],
            self.log,
            cwd=self.build,
            cancel=self.cancel,
        )
        warn = work / self.name / f"warn-{self.name}.txt"
        if warn.is_file():
            missing = parse_warnings(warn.read_text(encoding="utf-8", errors="replace"), self.folder.project.package)
            for name in missing:
                self.result.problems.append(
                    Problem(
                        WARNING,
                        "pyi-missing",
                        f"PyInstaller could not find module {name!r}; add it as a hidden import in the Imports panel",
                        path=name,
                    )
                )
        exe = executable_path(self.dist, self.name, self.target, self.mode)
        if not exe.is_file():
            raise _Stop([Problem(ERROR, "export-build", f"PyInstaller finished but {exe} is missing")])
        return exe

    def size_report(self) -> None:
        """Group the bundle by package, record the build in the history and explain the change."""
        work = self.build / "work" / self.name
        groups = size_report(work, self.folder.project.package)
        self.result.groups = groups
        history = load_history(self.build)
        prev = history[-1] if history else None
        record = BuildRecord.now(
            target=self.target,
            mode=self.mode,
            size=self.result.size or 0,
            console=self.console,
            safe_mode=self.opts.safe_mode,
            splash=bool(self.profile.splash),
            version=self.profile.version_info.file_version if self.target == "windows" else "",
            excludes=list(getattr(self, "excludes", [])),
            datas=list(getattr(self, "datas", [])),
            groups=groups,
        )
        try:
            append_history(self.build, record)
        except OSError as exc:
            self.log(f"could not write {HISTORY_FILE}: {exc}")
        self.result.explanation = explain(prev, record)
        for name, size in list(groups.items())[:10]:
            self.log(f"  {fmt_size(size):>9}  {name}")
        for line in self.result.explanation:
            self.log(line)

    def smoke(self, exe: Path) -> bool:
        fd, log_path = tempfile.mkstemp(prefix="tks-smoke-", suffix=".txt")
        os.close(fd)
        env = dict(os.environ)
        env[ENV_SMOKE] = "1"
        env[ENV_SMOKE_LOG] = log_path
        try:
            try:
                code = run_logged(
                    [exe], self.log, env=env, cancel=self.cancel, timeout=self.opts.smoke_timeout, check=False
                )
            except CommandError as exc:
                self.result.problems.append(Problem(ERROR, "smoke-test", f"smoke test failed: {exc}"))
                return False
            trace = Path(log_path).read_text(encoding="utf-8", errors="replace").strip()
        finally:
            Path(log_path).unlink(missing_ok=True)
        if trace:
            for line in trace.splitlines():
                self.log(line)
        if code != 0:
            last = trace.splitlines()[-1] if trace else f"exit code {code}"
            self.result.problems.append(Problem(ERROR, "smoke-test", f"smoke test failed: {last}"))
            return False
        self.log("smoke test passed: the app started, built its entry form and quit with exit code 0")
        return True

    def archive(self, path: Path) -> Path:
        suffix = "-buildkit" if self.kit else ""
        base = self.folder.root / DIST_DIR / f"{self.name}-{self.target}{suffix}"
        fmt = "zip" if self.target == "windows" or self.kit else "gztar"
        root_dir, base_dir = path.parent, path.name
        out = shutil.make_archive(str(base), fmt, root_dir=root_dir, base_dir=base_dir)
        self.log(f"packed {Path(out).relative_to(self.folder.root).as_posix()}")
        return Path(out)

    def make_kit(self, lock: ImportsLock) -> Path:
        kit = self.folder.root / DIST_DIR / f"{self.target}-buildkit"
        if kit.exists():
            shutil.rmtree(kit)
        kit.mkdir(parents=True)
        for item in ("src", "data", ENTRY_SCRIPT, f"{self.name}.spec", "requirements.lock.txt", VERSION_FILE):
            source = self.build / item
            if source.is_dir():
                shutil.copytree(source, kit / item)
            elif source.is_file():
                shutil.copy2(source, kit / item)
        minor = lock.python or "{}.{}".format(*sys.version_info[:2])
        for fname, text in kit_scripts(self.name, self.target, self.mode, minor).items():
            with open(kit / fname, "w", encoding="utf-8", newline="") as fh:
                fh.write(text)
            if fname.endswith(".sh"):
                os.chmod(kit / fname, 0o755)
        self.log(f"build kit written to {kit.relative_to(self.folder.root).as_posix()}")
        return kit

    # ------------------------------------------------------------------ run

    def run(self) -> ExportResult:
        start = time.monotonic()
        try:
            return self._run()
        except _Stop as stop:
            return self.fail(stop.problems)
        except Cancelled:
            self.log("Export cancelled.")
            self.result.problems.append(Problem(WARNING, "export-cancelled", "export cancelled"))
            return self.result
        except CommandError as exc:
            return self.fail([Problem(ERROR, "export-command", str(exc))])
        finally:
            self.result.seconds = time.monotonic() - start
            try:
                self.build.mkdir(parents=True, exist_ok=True)
                log_file = self.build / "export.log"
                atomic_write_text(log_file, "\n".join(self._lines) + "\n")
                self.result.log_file = log_file
            except OSError:
                pass

    def _run(self) -> ExportResult:
        kind = "build kit" if self.kit else f"{self.mode} build"
        self.log(f"Exporting {self.folder.project.name} for {self.target} ({kind})")
        self.step("Validate")
        problems, tracked = self.validate()
        errors = [p for p in problems if p.severity == ERROR]
        for pr in problems:
            if pr.severity != ERROR:
                self.result.problems.append(pr)
                self.log(str(pr))
        if errors:
            return self.fail(errors)
        self.step("Flatten and verify")
        self.build.mkdir(parents=True, exist_ok=True)
        spec = self.write_build_folder(tracked.lock)
        if self.kit:
            self.step("Build kit")
            kit = self.make_kit(tracked.lock)
            self.result.output = kit
            if self.opts.archive:
                self.result.archive = self.archive(kit)
            self.result.ok = True
            script = "build.bat" if self.target == "windows" else "build.sh"
            self.log(f"Done. Copy {kit.name} to a {self.target.capitalize()} machine and run {script}.")
            return self.result
        self.step("Build venv")
        python = self.build_venv(tracked.lock)
        self.step("PyInstaller")
        exe = self.pyinstaller(python, spec)
        self.result.output = exe
        output = exe if self.mode == "onefile" else exe.parent
        self.result.size = _dir_size(output)
        self.log(f"built {exe.relative_to(self.folder.root).as_posix()} ({self.result.size / 1e6:.1f} MB)")
        self.step("Size report")
        self.size_report()
        if self.opts.smoke:
            self.step("Smoke test")
            self.result.smoke = self.smoke(exe)
            if not self.result.smoke:
                return self.fail([])
        if self.opts.archive:
            self.result.archive = self.archive(output)
        self.result.ok = True
        self.log("Done.")
        return self.result


class _Stop(Exception):
    def __init__(self, problems: list[Problem]) -> None:
        super().__init__("export stopped")
        self.problems = problems


def export_project(
    folder: ProjectFolder,
    registry: WidgetRegistry,
    options: ExportOptions,
    log: Log = print,
    cancel: Cancel | None = None,
) -> ExportResult:
    """Run the export pipeline for one target. Never raises for build failures: see ``result.problems``."""
    return _Export(folder, registry, options, log, cancel).run()
