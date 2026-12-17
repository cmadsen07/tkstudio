# Testing TkStudio on Windows

This guide covers the whole test pass for M1 to M10 on Windows 10 or 11 with PowerShell: the automated tests with pytest first, then the semi-manual pass with the Excel workbook.

The work is on branch `claude/project-thread-n09dyp` (pull request 6), which sits on top of M5's branch `claude/project-thread-s0iweo` (pull request 5). Testing PR 6 also tests M5.

## 1. One-time setup

You need Python 3.11, 3.12 or 3.13 from python.org (its installer includes tkinter; tick "Add python.exe to PATH") and Git.

```powershell
cd C:\path\to\tkstudio            # your clone
git fetch origin
git checkout claude/project-thread-n09dyp
git pull
py -3.12 -m venv .venv            # only if you have no .venv yet
.\.venv\Scripts\Activate.ps1      # the prompt now starts with (.venv)
python -m pip install --upgrade pip
python -m pip install -e packages/tkstudio_runtime -e "packages/tkstudio[dev,gui]"
python -m pip install matplotlib openpyxl
```

matplotlib is needed for the Plot widget tests (they are skipped without it) and the M8 manual steps. openpyxl is only needed to rebuild the workbook (section 4).

If PowerShell refuses to run `Activate.ps1`, run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once.

## 2. Automated tests (pytest)

### The full suite (about a minute)

```powershell
python -m pytest packages/tkstudio_runtime packages/tkstudio -q
```

Expected: about 510 passed and a handful skipped (the skipped ones are the real PyInstaller builds, which need an opt-in, see below). Every test is offscreen; real Tk windows flash briefly for some of them, which is normal.

### One area at a time

| Area | Command |
| --- | --- |
| Model, undo, validation (M0, M1) | `python -m pytest packages/tkstudio/tests/test_model.py packages/tkstudio/tests/test_commands.py packages/tkstudio/tests/test_validation.py -q` |
| Code generation (M2) | `python -m pytest packages/tkstudio/tests/test_codegen.py packages/tkstudio/tests/test_codegen_tk.py -q` |
| Runner, preview, wire mode (M3, M4) | `python -m pytest packages/tkstudio/tests/test_runner.py packages/tkstudio/tests/test_qt_runner.py packages/tkstudio/tests/test_qt_wire.py packages/tkstudio_runtime -q` |
| Imports and export pipeline (M5) | `python -m pytest packages/tkstudio/tests/test_imports.py packages/tkstudio/tests/test_export.py -q` |
| Variables (M6) | `python -m pytest packages/tkstudio/tests/test_variables.py packages/tkstudio/tests/test_qt_variables.py -q` |
| Event sheet (M7) | `python -m pytest packages/tkstudio/tests/test_sheet.py packages/tkstudio/tests/test_qt_sheet.py -q` |
| Plot and custom widgets (M8) | `python -m pytest packages/tkstudio/tests/test_plot_custom.py -q` |
| Several forms and dialogs (M9) | `python -m pytest packages/tkstudio/tests/test_multiform.py -q` |
| Export polish and size report (M10) | `python -m pytest packages/tkstudio/tests/test_export_m10.py -q` |
| The example app from docs/example-app.md | `python -m pytest packages/tkstudio/tests/test_example_app.py -q` |

Useful flags: `-x` stops at the first failure, `-k name` runs tests whose name contains `name`, `-v` lists every test, `--lf` re-runs only the tests that failed last time.

### The real PyInstaller builds (slow, 5 to 15 minutes)

These build real executables and run their smoke test. They need internet access the first time (each test project gets its own build venv).

```powershell
$env:TKSTUDIO_EXPORT_TEST = "1"
python -m pytest packages/tkstudio/tests/test_export.py packages/tkstudio/tests/test_plot_custom.py packages/tkstudio/tests/test_export_m10.py packages/tkstudio/tests/test_example_app.py -k real -v
Remove-Item Env:TKSTUDIO_EXPORT_TEST
```

Expected: 5 passed. They cover a one-file and a one-folder build (M5), a matplotlib app with no Qt backends in the bundle (M8), two builds whose size difference is explained (M10) and the example app (one file).

### Lint (what CI also checks)

```powershell
python -m ruff check .
python -m ruff format --check .
```

### What to send back if something fails

The failing test's name and the last 30 lines of its output, for example `python -m pytest packages/tkstudio/tests/test_multiform.py -x -q 2>&1 | Select-Object -Last 30`.

## 3. Semi-manual pass (the workbook)

Open `manual-test-checklist.xlsx` (attached to the hand-off, or rebuild it as in section 4). It has one sheet per milestone:

| Sheet | What it covers | Steps |
| --- | --- | --- |
| Read me | How to fill it in, and a results table that counts as you go | |
| Setup | Branch, venv, install, a fresh test project in `%TEMP%\tks-manual`, start the designer | 6 |
| M5 | Imports panel, dev venv, export (one file, one folder, build kit) | 21 |
| M6 | Form and app variables, live values | 14 |
| M7 | Event sheet: rows, conditions, else, wire mode, To Python | 14 |
| M8 | Plot widget, custom widgets (LED) | 14 |
| M9 | New form, modal dialog with a result, second window, remove form | 15 |
| M10 | Export settings, splash, version info, data files, size report, safe mode | 15 |
| M1-M4 | Regression pass over the designer, codegen, run and preview, wire mode | 66 |

How to work through it:

1. Do the Setup sheet, then M5 to M10 in order. They build on one project, so keep the designer open between sheets. Each sheet says what it needs if you start fresh.
2. For every row: do the Steps, compare with Expected result, pick Pass, Fail, Blocked or Skipped in the yellow column, and write what you saw in Notes when it is not a Pass.
3. Short on time? Do only the rows marked **Yes** under Quick: about a third of the steps, covering each milestone's main path and its "done when".
4. Finish with the M1-M4 sheet as a regression check.
5. Send the workbook back. The Read me sheet's table shows the totals.

You need for the manual pass: a small PNG for the splash (any picture), an `.ico` file for the icon (any PNG-to-ICO converter will do), and internet access for the first export.

## 4. Rebuilding the workbook

The workbook is generated from `docs/manual-tests/checklist.md`, so the two never disagree:

```powershell
python docs/manual-tests/make_workbook.py $env:USERPROFILE\Desktop\manual-test-checklist.xlsx
```
