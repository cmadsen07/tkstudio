# Build a small app with TkStudio: a temperature converter

This walk-through builds a complete little app from an empty project to a Windows `.exe`. It uses every way TkStudio has to add behaviour: a variable bound to widgets, event-sheet rows (no code), a Python handler created with wire mode, and a dialog that returns a result.

The finished app:

- converts Celsius to Fahrenheit **as you type** (event sheet, no Python),
- says "Type a number" when the text is not a number (event sheet "else"),
- keeps a history list when you click **Add to history** (a Python handler),
- has a **Settings…** dialog that sets the number of decimals (a second form, a modal dialog with a result, an app variable).

It takes about 20 minutes. The same app is built by the test `packages/tkstudio/tests/test_example_app.py`, so this guide is checked on every CI run.

Commands are for PowerShell on Windows with the `.venv` of your clone active (`.\.venv\Scripts\Activate.ps1`). On Linux use `source .venv/bin/activate` and `~/` paths.

## 1. Create the project

```powershell
tkstudio new $HOME\TempConverter --name "Temp Converter"
tkstudio design $HOME\TempConverter
```

(Or start `tkstudio design` and use **File → New project…**: Name `Temp Converter`, Package `temp_converter`, First form class `MainForm`.)

The designer opens with the tab **MainForm (main)** and an empty form.

Click the empty form, then in **Properties** set **title** to `Temperature converter`, **width** `360` and **height** `300`.

## 2. Design the main window

Drag these from the **Palette** onto the form. The canvas shows a blue drop indicator for the grid cell; the form's grid grows as you drop into new rows and columns.

| Widget (palette) | Drop at | Then in Properties |
| --- | --- | --- |
| ttk › Label | row 0, column 0 | **name** `lbl_celsius`, **text** `Celsius:`, Grid **sticky** `w` |
| ttk › Entry | row 0, column 1 | **name** `ent_celsius`, Grid **sticky** `ew` |
| ttk › Label | row 1, column 0 | **name** `lbl_result`, **text** `68.0 °F`, Grid **columnspan** `2` |
| ttk › Button | row 2, column 0 | **name** `btn_add`, **text** `Add to history` |
| ttk › Button | row 2, column 1 | **name** `btn_settings`, **text** `Settings…`, Grid **sticky** `e` |
| tk › Listbox | row 3, column 0 | **name** `lst_history`, **height** `6`, Grid **columnspan** `2`, **sticky** `nsew` |

Now make the window stretch nicely: click an empty part of the form (this selects the root frame `frm_root`). In Properties, in the **Columns** table set column 1's **weight** to `1`; in the **Rows** table set row 3's **weight** to `1`.

Press **F7** (Live preview). A real tkinter window shows the form; it follows your edits. Resize it: the entry and the list stretch.

## 3. Variables

Open the **Variables** tab at the bottom (next to Problems, Output and Imports).

1. **Add…** → Name `celsius`, Type `str`, Scope `form`, tk ticked, Default `20` → OK.
2. **Add…** → Name `decimals`, Type `int`, Scope `app`, tk ticked, Default `1` → OK. (App variables are shared by every form of the app, as `self.app.var_decimals`.)

Select `ent_celsius` and in Properties set **textvariable** to `celsius`. The entry now shows `20` in the preview.

## 4. Convert as you type: the event sheet

Open the **Event sheet** tab and click **Add row…**.

- **Trigger**: `Variable changed`, variable `celsius`.
- **Conditions** (one per line, all must hold):

  ```
  $celsius.strip().lstrip('-').replace('.', '', 1).isdigit()
  ```

  `$name` reads a variable; the condition is true when the text is a number.
- **Actions**: **Add ▾ → Set widget property**. Widget `lbl_result`, Property `text`, Value:

  ```
  format(float($celsius) * 9 / 5 + 32, '.' + str($decimals) + 'f') + ' °F'
  ```

- **Else (conditions false)**: **Add ▾ → Set widget property**, Widget `lbl_result`, Property `text`, Value `'Type a number'` (with the quotes: it is an expression).
- **Comment**: `convert as you type`. OK.

Add a second row the same way with **Trigger** `Variable changed`, variable `decimals` and the same condition, actions and else (comment `new precision`), so the label updates when the decimals change.

Neither row should turn red. If one does, hover it to see why (for example a missing quote).

Press **Ctrl+S**, then **F5** (Run). Type in the entry: the label follows every key, `100` gives `212.0 °F`, `abc` gives `Type a number`. No Python written so far. Leave the app running.

## 5. A Python handler with wire mode

Press **F6** (Wire mode) and **Ctrl+click** the **Add to history** button *in the running app*. TkStudio binds the button's `command` event, adds a stub `on_btn_add_command` to `src\temp_converter\logic\main.py` and opens it in the code tab. Write the body:

```python
    def on_btn_add_command(self):
        self.lst_history.insert("end", f"{self.var_celsius.get()} °C = {self.lbl_result.cget('text')}")
```

Press **Ctrl+S**: the app restarts. Type `-40` and click **Add to history**: the list shows `-40 °C = -40.0 °F`. (Ctrl+click picks the default event; Ctrl+Shift+click lets you choose another one, or an event-sheet row instead of Python.)

Press **F6** again to leave wire mode.

## 6. A settings dialog that returns a result

**Form → New form…** (Ctrl+Shift+N): Form id `settings`, Kind **Dialog (modal, returns a result)**; the class name fills in as `SettingsDialog`. OK. A new tab opens with a 360x200 dialog form.

Set the dialog's **width** `260` and **height** `110`, then add:

| Widget | Drop at | Properties |
| --- | --- | --- |
| ttk › Label | row 0, column 0 | **name** `lbl_decimals`, **text** `Decimals:` |
| ttk › Spinbox | row 0, column 1 | **name** `spn_decimals`, **from** `0`, **to** `4`, **width** `5` |
| ttk › Button | row 1, column 0 | **name** `btn_ok`, **text** `OK` |
| ttk › Button | row 1, column 1 | **name** `btn_cancel`, **text** `Cancel` |

Bind three events in Properties → **Events** (click **→** next to each to create and open the handler): the form root's `opened`, `btn_ok`'s `command`, `btn_cancel`'s `command`. Fill them in `logic\settings.py`:

```python
    def on_frm_root_opened(self):
        self.spn_decimals.set(getattr(self, "decimals", 1))

    def on_btn_ok_command(self):
        self.close_form(int(self.spn_decimals.get()))

    def on_btn_cancel_command(self):
        self.close_form()
```

`close_form(value)` closes the dialog and hands `value` back to whoever opened it; closing without a value (Cancel or the window's X) gives `None`.

Back on the main form, bind `btn_settings`'s `command` (→ button, or Ctrl+click it in wire mode) and write in `logic\main.py`:

```python
    def on_btn_settings_command(self):
        from temp_converter.logic.settings import SettingsDialog

        decimals = self.open_form(SettingsDialog, decimals=self.app.var_decimals.get())
        if decimals is not None:
            self.app.var_decimals.set(decimals)
```

`open_form` opens the dialog modally and waits; keyword arguments (`decimals=…`) become attributes of the dialog before its `opened` event.

**Ctrl+S**, then in the app click **Settings…**, set 3, OK. The label switches to three decimals (the second event-sheet row reacted to the app variable).

## 7. Export a Windows executable

1. **Build → Export settings…** (optional): pick an `.ico` icon and a splash PNG from your project's `assets` folder, and fill in the version info (Company, Product, File version `1.0.0`). OK, **Ctrl+S**.
2. **Build → Export…**: Target **Windows (this machine)**, Mode **One file**, keep "Run the smoke test" ticked → **Export**.

The first export creates a clean build venv and downloads PyInstaller, so it takes a few minutes; later exports reuse it. Output shows each step, then a **Size report** with the largest parts and `First recorded build: … MB`. The result is `dist\windows\TempConverter.exe`. **Build → Open export folder** and double-click it: the app runs without Python installed.

Export again after a change (for example after adding a data file in Export settings): the report explains the size difference, and **Build → Size report…** shows it package by package.

To build for Linux, choose Target **Linux**: TkStudio writes a build kit to `dist\linux-buildkit\`. Copy it to a Linux machine and run `./build.sh` there.

## What you used

| Feature | Where in this app |
| --- | --- |
| Grid layout, sticky, spans, weights | Step 2 |
| Live preview (F7) | Step 2 |
| Form and app variables, textvariable binding | Step 3 |
| Event sheet: variable trigger, condition, else, expressions | Step 4 |
| Run (F5), auto-restart on save | Steps 4 to 6 |
| Wire mode: Ctrl+click in the running app | Step 5 |
| Second form, modal dialog with a result, `open_form` / `close_form` | Step 6 |
| Export settings, one-file export, smoke test, size report | Step 7 |

## Extra: a plot

Install matplotlib in your `.venv` (`python -m pip install matplotlib`). Drag **Plot › Plot (matplotlib)** onto the main form (row 4, columnspan 2), set **title** `History`, **xlabel** `entry`, **ylabel** `°F`. In `on_btn_add_command` add:

```python
        self.history_f = getattr(self, "history_f", []) + [float(self.var_celsius.get()) * 9 / 5 + 32]
        self.plot_1.clear()
        self.plot_1.ax.plot(self.history_f, marker="o")
        self.plot_1.redraw()
```

Exports of an app with a plot bundle matplotlib with only its Tk backend.

## Extra: a custom widget (an LED)

Custom widgets are your own tkinter classes, described by a small JSON file so the designer can place them. Make a folder `mywidgets` in the project with these two files.

`mywidgets\led.py`:

```python
"""A round on/off light."""

import tkinter as tk


class Led(tk.Canvas):
    def __init__(self, master=None, *, color="#20c020", on=True, size=24, **kw):
        super().__init__(master, width=size, height=size, highlightthickness=0, **kw)
        self.color = color
        self.dot = self.create_oval(2, 2, size - 2, size - 2)
        self.set(on)

    def set(self, on):
        self.on = bool(on)
        self.itemconfigure(self.dot, fill=self.color if self.on else "#404040")
```

`mywidgets\led.widget.json`:

```json
{
  "schema": 1,
  "class": "led:Led",
  "display": "LED",
  "prefix": "led",
  "size": [24, 24],
  "doc": "A round on/off light",
  "properties": [
    {"name": "color", "type": "color", "default": "#20c020"},
    {"name": "on", "type": "bool", "default": true, "group": "Behaviour"},
    {"name": "size", "type": "int", "default": 24, "min": 8}
  ],
  "events": [{"name": "<Button-1>", "default": true}],
  "initial": {"color": "#ff0000"}
}
```

Then **Form → Add custom widget folder…** and pick `mywidgets`. **LED** appears in the Palette's **Custom** group; the canvas shows it as a labelled box (the designer never imports your class), while F5, the preview and exports show the real widget. In logic, `self.led_1.set(False)` turns it off. After editing a descriptor, use **Form → Reload custom widgets**; mistakes in a descriptor are listed in Problems.
