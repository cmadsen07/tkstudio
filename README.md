# TkStudio

A visual GUI builder for tkinter, inspired by Clickteam Fusion. You design forms in a PySide6 designer, wire behaviour by Ctrl+clicking widgets in the running app or with an event sheet, and export a minimal PyInstaller exe for Windows or Linux.

The full specification lives in the TkStudio spec doc. This repository follows its milestones.

## Status: M3 (runner and live preview)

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
| Wire mode (M4); export (M5) | next |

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
- The runtime also runs without the designer: `python -m tkstudio_runtime.run --project demo --form main --mode run` (or `--mode preview`).

### Designer basics

- Drag a widget from the palette onto a grid cell. Drop on a cell edge (the blue bar) to insert a row or column there. Double-click a palette entry to add it to the selected container's first free cell.
- Drag a widget to move it. Dropping on an occupied cell is refused; hold **Alt** to swap. Hold **Shift** to target the parent grid instead of the container under the cursor.
- Drag the blue handles on the right, bottom or corner of a selected widget to change its row/column span. Arrow keys move the selection by one cell.
- Click the row/column header strips around the selected grid to set weights or insert and delete tracks. Right-click for the same options plus fill, add page and delete.
- Drag the square at the form's bottom-right corner to resize it and see how the weights behave.
- Double-click a widget to bind its default event (``on_<name>_<event>``), add the handler stub and open it in the code editor. The → buttons in the Events tab do the same for any event; their menu offers the built-in editor or VS Code.
- F12 opens the current form's logic file, Shift+F12 opens it in VS Code. The default editor is a project setting (Form properties, or `editor.mode` in the `.tkproj`).
- F2 renames in the object tree; drag items there to re-parent or reorder.

## Conventions

- Python 3.11+. The model, widgets and design layers have no Qt or tkinter imports.
- Every model mutation from the UI goes through a `Command` on the `UndoStack`.
- Widget `uid`s (ULIDs) never change; `name`s are renamable Python identifiers.
- Files are written atomically, as UTF-8 with LF line endings, so a save after open is byte-identical.
- A document with a newer `schema` than this build supports is refused, never guessed at.
