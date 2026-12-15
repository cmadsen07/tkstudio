# TkStudio

A visual GUI builder for tkinter, inspired by Clickteam Fusion. You design forms in a PySide6 designer, wire behaviour by Ctrl+clicking widgets in the running app or with an event sheet, and export a minimal PyInstaller exe for Windows or Linux.

The full specification lives in the TkStudio spec doc. This repository follows its milestones.

## Status: M0 (foundations)

| Area | State |
| --- | --- |
| Document model (forms, widgets, grid, events, variables, project) | done |
| JSON schemas, unknown-key preservation, schema migration framework | done |
| Semantic validation (Problems) | done |
| Undo stack with merging, macros, clean state, size limit | done |
| Project create/open/save with atomic writes | done |
| `tkstudio new / validate / info` CLI | done |
| `tkstudio_runtime`: IPC protocol, `resource_path`, `safe_get`, runner CLI | done (runner modes arrive in M3) |
| Qt undo bridge (`tkstudio.qt.undo_bridge`) | done, used from M1 |
| CI: Windows + Linux, Python 3.11–3.13, ruff + pytest | done |

## Layout

```
packages/
  tkstudio/              designer (PySide6 from M1); the model is Qt-free
    src/tkstudio/model/  ids, form, project, schema, validation, io, commands
    src/tkstudio/qt/     Qt adapters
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
python -m pytest packages/tkstudio_runtime packages/tkstudio
```

## Try it

```bash
tkstudio new demo --name "RF Tool"
tkstudio validate demo
tkstudio info demo
```

## Conventions

- Python 3.11+. The model layer has no Qt or tkinter imports.
- Every model mutation from the UI goes through a `Command` on the `UndoStack`.
- Widget `uid`s (ULIDs) never change; `name`s are renamable Python identifiers.
- Files are written atomically, as UTF-8 with LF line endings, so a save after open is byte-identical.
- A document with a newer `schema` than this build supports is refused, never guessed at.
