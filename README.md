# TkStudio

A visual GUI builder for tkinter, inspired by Clickteam Fusion. You design forms in a PySide6 designer, wire behaviour by Ctrl+clicking widgets in the running app or with an event sheet, and export a minimal PyInstaller exe for Windows or Linux.

The full specification lives in the TkStudio spec doc. This repository follows its milestones.

## Status: M10 (export polish). All v1 milestones are in.

| Area | State |
| --- | --- |
| M0: model, schemas, undo, project IO, runtime skeleton, CI | done |
| Widget descriptors and registry: 28 built-in tk/ttk widgets, checked against real Tk in CI | done |
| Mock grid layout engine (natural sizes, spans, uniform groups, weights, sticky) | done |
| Designer window: palette, form canvas, object tree, property panel, Problems panel | done |
| Grid editing: drop on cells or insert bars, Alt to swap, span handles, arrow-key nudge, row/column headers | done |
| Notebook and PanedWindow pages, menubar model and tree editor | done |
| Copy/paste/duplicate, new-project dialog, recent projects, prune empty tracks on save | done |
| Code generation: one readable tkinter UI module per form, regenerated on save | done |
| Stub manager (libcst): appends handler stubs, never edits or deletes user code, defers on syntax errors | done |
| Built-in code editor (highlighting, line numbers, go to handler) and VS Code jump | done |
| Widget rename offers to rename handlers and `self.<name>` uses, with a diff | done |
| Live preview (F7): the current form in a real tkinter window, rebuilt on save and 0.5 s after each edit | done |
| Run (F5) in a separate process, Output panel with clickable `file:line` links, runtime errors in Problems | done |
| Auto-restart of a running app when files are saved (in TkStudio or another editor); Stop (Shift+F5) | done |
| Wire mode (F6): Ctrl+click a widget in the running app to create or open its handler without clicking it; Ctrl+Shift+click picks the event | done |
| Two-way selection: click in the preview selects in the designer, the designer's selection is outlined in the preview | done |
| Compare with preview (Ctrl+Shift+P): canvas layout against the real tk geometry, widget by widget | done |
| Import tracking: design requires, static `ast` scan, runtime trace, `imports.lock.json`, Imports panel | done |
| Dev venv per project (`.tkstudio/venv-dev-<os>`), install missing packages from the Imports panel | done |
| Export: flatten, verify, build venv (uv or venv + pip), PyInstaller spec, one-file or one-folder, smoke test | done |
| Build kit (source, spec, pinned requirements, build script) for the other OS | done |
| Form and app variables (tk-backed or plain), `AppState` shared by every form as `self.app` | done |
| `changed` handlers on variables (`on_<name>_changed`), Variables panel with live values during a run | done |
| Event sheet: trigger, conditions, actions rows; interpreted in dev, compiled to Python on export | done |
| Event sheet in wire mode, convert a row to a Python handler | done |
| Plot widget (matplotlib TkAgg) with subplots, labels, grid, log axes and toolbar; vendored only when used | done |
| Custom widgets from `*.widget.json` descriptors in project folders (palette group Custom) | done |
| Several forms: Toplevel windows and modal dialogs, `open_form()` / `close_form(result)`, sheet actions Open form and Close this form | done |
| Export settings dialog: icon, splash image, Windows version info, data files per target | done |
| Size report per package, build history with the reasons a build grew or shrank, safe mode | done |

## Layout

```
packages/
  tkstudio/                designer; everything outside qt/ is Qt-free and tested headless
    src/tkstudio/model/    ids, form, menu, project, schema, validation, io, commands
    src/tkstudio/widgets/  widget descriptors, the built-in registry, natural sizes
    src/tkstudio/design/   mock grid layout engine and editing operations
    src/tkstudio/codegen/  UI generator, support-module builder, libcst stub manager
    src/tkstudio/editor/   VS Code bridge (code --goto)
    src/tkstudio/runner/   how dev runs are launched (interpreter, command line, environment, output links)
    src/tkstudio/imports/  import scan, runtime trace merge, imports.lock.json, environment probe
    src/tkstudio/export/   dev and build venvs, flattening, spec generation, the export pipeline
    src/tkstudio/qt/       designer window: canvas, palette, tree, properties, menubar editor
  tkstudio_runtime/      stdlib-only runtime installed into each project's dev venv
    src/tkstudio_runtime/protocol.py   designer <-> runtime IPC
    src/tkstudio_runtime/run.py        python -m tkstudio_runtime.run (preview and run modes)
    src/tkstudio_runtime/support/      helpers vendored into exported apps
```

## Development setup

Install the runtime first, because the designer depends on it and it is not on PyPI.

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate    Linux: source .venv/bin/activate
python -m pip install -e packages/tkstudio_runtime -e "packages/tkstudio[dev,gui]"
python -m ruff check .
python -m ruff format --check .
python -m pytest packages/tkstudio_runtime packages/tkstudio
```

The Qt tests run headless with `QT_QPA_PLATFORM=offscreen`. The descriptor check against real Tk needs a display; on a Linux box without one, run it under `xvfb-run -a`.

## Try it

```bash
tkstudio                      # start the designer (needs the gui extra)
tkstudio design demo          # start it with a project open
tkstudio new demo --name "RF Tool"
tkstudio validate demo
tkstudio info demo
tkstudio generate demo        # regenerate code and add missing stubs (the designer does this on save)
tkstudio imports demo         # scan imports and update .tkstudio/imports.lock.json
tkstudio venv demo --install requests   # create the dev venv and add a package
tkstudio export demo          # build for this OS (PyInstaller + smoke test); --target for a build kit
cd demo/src && python -m rf_tool
```

### Generated code

Saving a project writes these files under `src/<package>/`:

| File | Owner |
| --- | --- |
| `ui/ui_<form>.py` | TkStudio. Rewritten on every save; a hand-edited copy is backed up to `.tkstudio/backups/` first. |
| `ui/_tks_support.py` | TkStudio. Helpers copied from `tkstudio_runtime.support` (`FormBase`, `resource_path`, `safe_get`), so the app runs without TkStudio installed. |
| `logic/<form>.py` | You. Created once; afterwards TkStudio only appends stubs for new handlers. |
| `app.py`, `__main__.py` | You. Created once if missing. |

Handlers get `on_<widget>_<event>` names. Command and variable-trace handlers take no arguments, bind sequences receive the tk `event`, and a Scale's command receives its value. A `closing` handler that returns `False` keeps the window open.

### Running and previewing

- **F7** toggles the live preview: the current form in a real tkinter window, titled `[Preview] …`. No handlers run in it. It rebuilds when you save, when you switch form tabs, and (with Run > Refresh preview while editing, on by default) half a second after each change. The preview is the reference when it differs from the canvas.
- **F5** saves and runs the app from its entry form in a separate process, using `.tkstudio/venv` if the project has one and TkStudio's own Python otherwise. Press F5 again to restart, **Shift+F5** to stop.
- Saving restarts a running app, including saves made in VS Code. The window reopens where you left it.
- stdout and stderr appear in the Output panel. Click a traceback line to open that file and line. Uncaught exceptions also appear in Problems, pointing at the innermost line in your project.
- Clicking a widget in the preview selects it in the designer, and the designer's selection is outlined in blue in the preview.
- **Run › Compare with preview** (Ctrl+Shift+P) lays the form out with the mock engine at the preview window's size and lists every widget whose position or size differs from what tk really did; red dashed boxes on the canvas show where tk put them.
- The runtime also runs without the designer: `python -m tkstudio_runtime.run --project demo --form main --mode run` (or `--mode preview`).

### Wire mode

- **F6** saves and runs the app in wire mode. It behaves normally until you hold **Ctrl**: the widget under the pointer gets an orange outline, and **Ctrl+click** opens its default-event handler in the designer instead of clicking it (a Button's command does not run). With no handler yet, TkStudio binds `on_<name>_<event>`, saves the form, adds the stub and opens it.
- **Ctrl+Shift+click** opens an event chooser listing the widget's events, bound or not. Widgets without a default event (frames, notebook pages) open the chooser on a plain Ctrl+click.
- A click on a scrollbar or other inner part counts as its widget; a click on empty form space wires the form's `opened` event.
- Save (in the designer, the code editor or VS Code) and the app restarts, still in wire mode. **F6** again goes back to run mode; **F5** always runs without wiring.
- **Run › Wire with Alt+click** switches the modifier if your app needs Ctrl+click itself.
- Menu entries can't be wired by clicking yet; use **Form › Edit menubar…**.

### Designer basics

- Drag a widget from the palette onto a grid cell. Drop on a cell edge (the blue bar) to insert a row or column there. Double-click a palette entry to add it to the selected container's first free cell.
- Drag a widget to move it. Dropping on an occupied cell is refused; hold **Alt** to swap. Hold **Shift** to target the parent grid instead of the container under the cursor.
- Drag the blue handles on the right, bottom or corner of a selected widget to change its row/column span. Arrow keys move the selection by one cell.
- Click the row/column header strips around the selected grid to set weights or insert and delete tracks. Right-click for the same options plus fill, add page and delete.
- Drag the square at the form's bottom-right corner to resize it and see how the weights behave.
- Double-click a widget to bind its default event (``on_<name>_<event>``), add the handler stub and open it in the code editor. The → buttons in the Events tab do the same for any event; their menu offers the built-in editor or VS Code.
- F12 opens the current form's logic file, Shift+F12 opens it in VS Code. The default editor is a project setting (Form properties, or `editor.mode` in the `.tkproj`).
- F2 renames in the object tree; drag items there to re-parent or reorder.

## Manual tests

[docs/manual-tests/checklist.md](docs/manual-tests/checklist.md) is the hands-on script run on Windows before each milestone merges: setup, then actions with expected results for every milestone so far.

## Conventions

- Python 3.11+. The model, widgets and design layers have no Qt or tkinter imports.
- Every model mutation from the UI goes through a `Command` on the `UndoStack`.
- Widget `uid`s (ULIDs) never change; `name`s are renamable Python identifiers.
- Files are written atomically, as UTF-8 with LF line endings, so a save after open is byte-identical.
- A document with a newer `schema` than this build supports is refused, never guessed at.
