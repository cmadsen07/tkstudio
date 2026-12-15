# TkStudio

A visual GUI builder for tkinter, inspired by Clickteam Fusion. You design forms in a PySide6 designer, wire behaviour by Ctrl+clicking widgets in the running app or with an event sheet, and export a minimal PyInstaller exe for Windows or Linux.

The full specification lives in the TkStudio spec doc. This repository follows its milestones.

## Status: M1 (designer window)

| Area | State |
| --- | --- |
| M0: model, schemas, undo, project IO, runtime skeleton, CI | done |
| Widget descriptors and registry: 28 built-in tk/ttk widgets, checked against real Tk in CI | done |
| Mock grid layout engine (natural sizes, spans, uniform groups, weights, sticky) | done |
| Designer window: palette, form canvas, object tree, property panel, Problems panel | done |
| Grid editing: drop on cells or insert bars, Alt to swap, span handles, arrow-key nudge, row/column headers | done |
| Notebook and PanedWindow pages, menubar model and tree editor | done |
| Copy/paste/duplicate, new-project dialog, recent projects, prune empty tracks on save | done |
| Codegen, stubs, built-in editor (M2); runner and live preview (M3); wire mode (M4); export (M5) | next |

## Layout

```
packages/
  tkstudio/                designer; everything outside qt/ is Qt-free and tested headless
    src/tkstudio/model/    ids, form, menu, project, schema, validation, io, commands
    src/tkstudio/widgets/  widget descriptors, the built-in registry, natural sizes
    src/tkstudio/design/   mock grid layout engine and editing operations
    src/tkstudio/qt/       designer window: canvas, palette, tree, properties, menubar editor
  tkstudio_runtime/      stdlib-only runtime installed into each project's dev venv
    src/tkstudio_runtime/protocol.py   designer <-> runtime IPC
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
```

### Designer basics

- Drag a widget from the palette onto a grid cell. Drop on a cell edge (the blue bar) to insert a row or column there. Double-click a palette entry to add it to the selected container's first free cell.
- Drag a widget to move it. Dropping on an occupied cell is refused; hold **Alt** to swap. Hold **Shift** to target the parent grid instead of the container under the cursor.
- Drag the blue handles on the right, bottom or corner of a selected widget to change its row/column span. Arrow keys move the selection by one cell.
- Click the row/column header strips around the selected grid to set weights or insert and delete tracks. Right-click for the same options plus fill, add page and delete.
- Drag the square at the form's bottom-right corner to resize it and see how the weights behave.
- Double-click a widget to bind its default event (``on_<name>_<event>``) and open the Events tab.
- F2 renames in the object tree; drag items there to re-parent or reorder.

## Conventions

- Python 3.11+. The model, widgets and design layers have no Qt or tkinter imports.
- Every model mutation from the UI goes through a `Command` on the `UndoStack`.
- Widget `uid`s (ULIDs) never change; `name`s are renamable Python identifiers.
- Files are written atomically, as UTF-8 with LF line endings, so a save after open is byte-identical.
- A document with a newer `schema` than this build supports is refused, never guessed at.
