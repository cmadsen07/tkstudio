# TkStudio manual test checklist

Written for Windows 10/11 with PowerShell and the `.venv` in your clone. On Linux, swap the activation line for `source .venv/bin/activate` and use `/tmp` instead of `$env:TEMP`.

Each step is **action → expected result**. Step ids (M4-7 and so on) are for reporting.

---

## 0. Setup (every time)

| # | Action | Expected |
| --- | --- | --- |
| S-1 | `cd` to your clone, then `git fetch origin` and `git checkout <branch>` (the PR's branch), then `git pull` | Branch checked out, up to date |
| S-2 | `.\.venv\Scripts\Activate.ps1` | Prompt starts with `(.venv)` |
| S-3 | `python -m pip install -e packages/tkstudio_runtime -e "packages/tkstudio[dev,gui]"` | Ends with `Successfully installed …` (or "already satisfied") and no errors |
| S-4 | Optional: `python -m pytest packages/tkstudio_runtime packages/tkstudio -q` | All tests pass (a few may be skipped) |
| S-5 | `Remove-Item -Recurse -Force $env:TEMP\tks-manual -ErrorAction SilentlyContinue` then `tkstudio new $env:TEMP\tks-manual --name "Manual Test"` | Prints `Created Manual Test at …` with package `manual_test` |
| S-6 | `tkstudio design $env:TEMP\tks-manual` | The designer opens with the tab **MainForm (main)**, an empty 480x320 form on the canvas, palette on the left, object tree and properties on the right |

Leave the designer open; the milestone sections continue from here in order.

---

## M1. Designer core (regression)

| # | Action | Expected |
| --- | --- | --- |
| M1-1 **(quick)** | Drag **ttk › Label** from the palette onto the form | A label appears in the top-left cell, named `lbl_1` in the object tree; the title bar gets a `*` |
| M1-2 **(quick)** | Drag **ttk › Entry** to the right of the label (column 1, same row). Watch the blue drop highlight before releasing | Entry `ent_1` lands in row 0, column 1 |
| M1-3 **(quick)** | Drag **ttk › Button** below the label (row 1, column 0) | Button `btn_1` in row 1, column 0 |
| M1-4 | Drag **ttk › Checkbutton** to row 1, column 1 | `chk_1` in row 1, column 1 |
| M1-5 | Drag **tk › Text** to row 2, column 0. In Properties set **scroll** to `y` | `txt_1` shows a vertical scrollbar on the canvas |
| M1-6 | Drag **ttk › Notebook** to row 3, column 0. Right-click it → **Add page** until it has two pages. Click the second tab on the canvas, then drag a **ttk › Button** into that page | The canvas shows page 2 with `btn_2` inside; the tree shows the notebook, its pages and `btn_2` |
| M1-7 | Select `lbl_1`, in Properties set **text** to `Name` | Canvas updates at once |
| M1-8 | Select `ent_1`, press the right arrow key, then the left arrow key | It moves one column right (to a new column), then back |
| M1-9 | Drag the button `btn_1` onto the occupied cell of `chk_1`; then do it again holding **Alt** | First drop is refused (status bar says why); with Alt the two swap. Press **Ctrl+Z** to undo the swap |
| M1-10 | Select `btn_1` and drag the blue handle on its right edge one column to the right, then **Ctrl+Z** | Column span becomes 2, then undo restores 1 |
| M1-11 | Click the row header strip left of row 2 and set it to stretch (or right-click a widget in row 2 → **Row: stretch**) | The row header shows a weight (for example `2·1`). Drag the square at the form's bottom-right corner to make the form taller: row 2 takes the extra height (the dashed grid lines move) |
| M1-12 | In the object tree press **F2** on `chk_1`, rename to `chk_loud`, Enter | Tree and properties show `chk_loud` (no dialog, it has no handlers yet) |
| M1-13 | Select `lbl_1`, **Ctrl+C**, click the form, **Ctrl+V** | A copy named `lbl_2` appears in the form. **Ctrl+Z** removes it |
| M1-14 | **Form › Edit menubar…**, add a menu `File` with a command `Quit`, OK | The canvas shows a menu bar with File |
| M1-15 **(quick)** | **Ctrl+S** | Title `*` disappears; status bar reports the save and the files written |

## M2. Code generation (regression)

| # | Action | Expected |
| --- | --- | --- |
| M2-1 **(quick)** | Double-click `btn_1` on the canvas | A `main.py` code tab opens with the cursor on `def on_btn_1_command(self):`; the Events tab shows `command → on_btn_1_command` |
| M2-2 **(quick)** | In the stub, replace the docstring line with `print("clicked")`. Press **Ctrl+S** while the cursor is in the editor | The tab's `*` disappears and the file is saved (this was broken before M4; see M4-21) |
| M2-3 | **F12** | The logic file tab is shown (opens it if closed) |
| M2-4 | In the Events tab of `ent_1`, click **→** next to `<Return>` | Stub `on_ent_1_return(self, event)` is added and shown |
| M2-5 | Rename `btn_1` to `btn_hello` (F2 in the tree) | A dialog shows a diff renaming `on_btn_1_command` to `on_btn_hello_command`; choose to click **Rename widget and code**. The code tab now shows the new name |
| M2-6 | Delete `ent_1` (select, **Delete**), **Ctrl+S** | Problems shows a warning that `on_ent_1_return` is orphaned; the method is still in `main.py` |
| M2-7 | **Ctrl+Z** to bring `ent_1` back, **Ctrl+S** | The orphan warning goes away |
| M2-8 | In PowerShell (a second window, venv active): `cd $env:TEMP\tks-manual\src; python -m manual_test` | The app opens on its own (no TkStudio) and clicking the button prints `clicked` in that PowerShell window. Close it |

## M3. Run and live preview (regression)

| # | Action | Expected |
| --- | --- | --- |
| M3-1 **(quick)** | **F7** | A window titled `[Preview] …` opens with the real tkinter form; Output shows `preview of form 'main' built` |
| M3-2 **(quick)** | Change `lbl_1`'s text in Properties, wait half a second | The preview updates without saving |
| M3-3 | Click the preview's button | Nothing is printed (no user code runs in the preview) |
| M3-4 **(quick)** | **F5** | The app starts; Output shows `▶ run main: …`; clicking the button prints `clicked` in Output |
| M3-5 | Move the app window somewhere else, then **Ctrl+S** in the designer | The app restarts once and reopens where you left it |
| M3-6 | In `on_btn_hello_command` add a line `1/0`, **Ctrl+S**, click the button in the restarted app | Output shows a traceback; the `main.py", line N` part is a link; Problems shows `ZeroDivisionError` pointing at that line. Click the link: the editor jumps to the line |
| M3-7 | Remove `1/0`, then open `main.py` in another editor (Notepad or VS Code), add a blank line and save there | The app restarts within a second; the runtime error leaves Problems |
| M3-8 **(quick)** | **Shift+F5** | The app closes; Output shows `■ app ended (exit code 0)`; Stop is greyed out |
| M3-9 | Close the preview window with its own close button | The **Live preview** toolbar button un-presses |

## M4. Wire mode, two-way selection, Compare with preview (new)

### Two-way selection with the preview

| # | Action | Expected |
| --- | --- | --- |
| M4-1 | **F7** to open the preview again. Arrange the designer and the preview side by side | Preview shows the form |
| M4-2 | Click `btn_hello` in the **preview** | The designer selects `btn_hello` (tree row highlighted, Properties header says `btn_hello`, blue handles on the canvas). The preview draws a blue outline around the button |
| M4-3 | Click the Text's scrollbar in the preview | `txt_1` is selected in the designer; the blue outline in the preview surrounds the Text **and** its scrollbar |
| M4-4 | Click an empty area of the preview form | The form's root frame `frm_root` is selected; the outline goes around the whole form |
| M4-5 | Click `ent_1` on the **canvas** (designer) | The blue outline in the preview moves to the entry |
| M4-6 | Click the grey area of the canvas outside the form (this clears the selection) | The outline in the preview disappears |
| M4-7 | With `ent_1` selected, change its width property | The preview rebuilds and the blue outline is back on the entry |

### Compare with preview

| # | Action | Expected |
| --- | --- | --- |
| M4-8 | **Run › Compare with preview** (Ctrl+Shift+P) | A **Compare with preview** window lists every visible widget with its canvas and preview rectangles, the difference, and a result (`ok`, `moved`, `resized`, `moved+resized`, `canvas-only`, `preview-only`). Differences are red and listed first |
| M4-9 | Look at the canvas | Each differing widget has a red dashed rectangle labelled `tk: <name>` where tk really put it |
| M4-10 | Untick **Outline the preview's positions…** | The red rectangles disappear; tick it again and they come back |
| M4-11 | Double-click a row | That widget is selected on the canvas (and outlined in the preview) |
| M4-12 | Resize the preview window, then Ctrl+Shift+P again | The report header shows the new window size and numbers update |
| M4-13 | Close the preview (F7), then Ctrl+Shift+P | The preview opens by itself and the report appears once it is built |
| M4-14 | Change any property | The red rectangles disappear (the comparison is stale). Write down roughly how far apart canvas and preview are on Windows; a few pixels is expected, tens of pixels means the mock needs work |

### Wire mode

| # | Action | Expected |
| --- | --- | --- |
| M4-15 | Close the preview. **F6** | Designer saves, then the app starts. Output shows `▶ wire main: … --mode wire`. The **Wire mode** toolbar button stays pressed and **Run** reads **Restart**. The status bar says `Wire mode: Ctrl+click a widget …` |
| M4-16 | Click the app's button normally | It works as usual: `clicked` is printed |
| M4-17 | Hold **Ctrl** and move the mouse over the widgets | An orange outline follows the widget under the pointer. Release Ctrl: it disappears |
| M4-18 | **Ctrl+click** the checkbutton | The checkbutton does **not** toggle. The designer comes to the front with `main.py` open at a new `def on_chk_loud_command(self):`; the Events tab shows the binding; the status bar says `Created on_chk_loud_command …`. The title bar has no `*` (the form was saved) |
| M4-19 | **Ctrl+click** the button | The button does **not** press and nothing is printed. The designer jumps to the existing `on_btn_hello_command`; no new stub, status bar says `Opened …` |
| M4-20 | If, on Windows, the designer only flashed in the taskbar instead of coming to the front in M4-18 or M4-19 | Report it (we ask Windows to allow it, but some setups still refuse) |
| M4-21 | In `on_chk_loud_command` replace the docstring with `print("loud")` and press **Ctrl+S** in the editor | Output shows the app restarting in wire mode (`▶ wire main …`). Click the checkbutton normally: `loud` is printed |
| M4-22 | **Ctrl+Shift+click** the entry `ent_1` | A **Wire ent_1** dialog lists `★ <Return>` (bound, `→ on_ent_1_return`), `<FocusOut>` and `changed` (unbound). **Event-sheet row** is greyed out (arrives in M7). Pick `<FocusOut>` and **Open** → stub `on_ent_1_focusout(self, event)` is created and opened |
| M4-23 | Ctrl+Shift+click again and press **Cancel** | Nothing changes |
| M4-24 | **Ctrl+click** the Text's scrollbar | Treated as the Text: `on_txt_1_modified` is created |
| M4-25 | **Ctrl+click** an empty area of the form | `on_frm_root_opened` is created (the form's own default event) |
| M4-26 | In the app, click the notebook's second tab normally, then **Ctrl+click** `btn_2` on that page | `on_btn_2_command` is created; `btn_2` does not press |
| M4-27 | **Ctrl+click** an empty area inside a notebook page | The event chooser opens (a page frame has no default event) |
| M4-28 | **Ctrl+click** the `File` menu in the app's menu bar | Known limitation: menus can't be wired by clicking yet; the menu just opens. Wire menu items from **Form › Edit menubar…** |
| M4-29 | **Run › Wire with Alt+click** | The app restarts. Ctrl+click on the checkbutton now toggles it; **Alt+click** wires it. Switch back to **Wire with Ctrl+click** (the app restarts again) |
| M4-30 | **F6** again | Wire mode switches off: the app restarts in run mode (`▶ run main`), the Wire mode button un-presses, and Ctrl+click on the button now prints `clicked` |
| M4-31 | **F6**, then **F5** | F5 restarts in plain run mode and the Wire mode button un-presses |
| M4-32 | **Shift+F5** | App stops; Wire mode button stays un-pressed |
| M4-33 | Close the designer and reopen with `tkstudio design $env:TEMP\tks-manual`. Check **Run** menu | `Wire with Ctrl+click` / `Alt+click` choice is remembered |
| M4-34 | Standalone check, in PowerShell: `python -m tkstudio_runtime.run --project $env:TEMP\tks-manual --form main --mode wire` | The app opens; Ctrl+click on the button does nothing (no designer to tell) and does not press the button. Close it |

## M5. Import tracking and export (new)

Export downloads PyInstaller the first time, so this section needs an internet connection. The app name in these steps is `ManualTest` (from the project name `Manual Test`).

### Imports panel and dev venv

| # | Action | Expected |
| --- | --- | --- |
| M5-1 **(quick)** | Click the **Imports** tab at the bottom (beside Problems and Output) | A table lists `tkinter` and `tkinter.ttk` (source `design`) and the standard-library modules the generated code uses (source `static`). The top line says **No dev venv yet: dev runs use TkStudio's own Python…**. `$env:TEMP\tks-manual\.tkstudio\imports.lock.json` exists |
| M5-2 | Hover the `tkinter.ttk` row | Tooltip starts with `Why:` and names the widgets that need it, for example `btn_hello (ttk.Button) in form main` |
| M5-3 **(quick)** | In `main.py` add `import requests` as the first line, **Ctrl+S** | Within a second or two the Imports table shows ⛔ `requests` as `unresolved` and a yellow banner says it is not installed. Problems has an error `module 'requests' is not installed…` at `main.py:1`; double-clicking it jumps to the line. (If `requests` happens to be installed in your `.venv`, use a package you don't have, such as `humanize`) |
| M5-4 **(quick)** | Click **Install into dev venv** in the banner. The dialog suggests `requests`; click OK | Output shows `▶ Install requests`, then `Creating the dev venv in .tkstudio/venv-dev-windows`, pip output, and `■ Install requests: done`. The Imports row becomes `third-party`, distribution `requests`, a version and a size. The banner and the Problems error are gone. The top line says `Dev venv: .tkstudio/venv-dev-windows (Python 3.x)` |
| M5-5 | **F5** | The Output line `▶ run main:` starts with `…\.tkstudio\venv-dev-windows\Scripts\python.exe`. The app works as before (the button prints `clicked`). Stop it with **Shift+F5** |
| M5-6 | In `on_btn_hello_command` add `import importlib; importlib.import_module("calendar")`, **Ctrl+S**, F5, click the button, wait two seconds | Imports gets a row `calendar` (stdlib, source `runtime`, status `hidden`): it was only loaded dynamically, so it becomes a PyInstaller hidden import. `.tkstudio\trace\runtime.json` lists it. Stop the app |
| M5-7 | Change the status of `tkinter.ttk` to `pinned`, then click **Refresh** | It stays `pinned`. Set it back to `auto` |
| M5-8 | Click **Add hidden import…** and enter `xml.dom.minidom` | A row `xml.dom.minidom` appears with source `manual` and status `hidden`. Set its status to `auto`: the row disappears |
| M5-9 | Click **Excludes…** | A dialog lists `PySide6`, `PyQt5`, `IPython`, matplotlib backends and so on, one per line. Press Cancel |
| M5-10 | Open `.tkstudio\imports.lock.json` in an editor | It lists the modules sorted by name, `"distributions": {"requests": "<version>"}`, `"python": "3.x"`, and no line numbers or timestamps |

### Export

| # | Action | Expected |
| --- | --- | --- |
| M5-11 **(quick)** | The toolbar's target selector shows **Windows**. **Build › Export…** (Ctrl+E) | A dialog: Target `Windows (this machine)`, Mode `One file`, console unticked, smoke test ticked, and a note that the result goes to `dist/windows/` |
| M5-12 **(quick)** | Click **Export** | Output shows the steps `== Validate`, `== Flatten and verify`, `== Build venv` (the first time this downloads PyInstaller and `requests`; allow a minute or two), `== PyInstaller` with PyInstaller's log, then `== Smoke test`: the app window appears for about two seconds and closes by itself. It ends with `smoke test passed…` and `■ Export for Windows: done, dist/windows/ManualTest.exe (smoke test passed)` |
| M5-13 **(quick)** | **Build › Open export folder**, open `windows`, double-click `ManualTest.exe` | The app opens on its own with no console window, looking like the F5 run. Close it. Note the exe size in Explorer (expect roughly 10–15 MB) |
| M5-14 | **Build › Export again** (Ctrl+Shift+E) | Faster: Output says `build venv is up to date (lock unchanged)` |
| M5-15 | **Export…**, choose **One folder**, tick **Show a console window** and **Also pack…**, Export | Result `dist\windows\ManualTest\ManualTest.exe` plus `dist\ManualTest-windows.zip`. Running that exe opens a console window as well, and clicking the button prints `clicked` in it. Reopen Export…: the dialog remembers One folder and console for Windows |
| M5-16 | Set the toolbar target to **Linux**, then **Export…** | The dialog says `Linux (build kit)`, the smoke test box is greyed out, and the note explains the build kit. Export: `dist\linux-buildkit\` holds `build.sh`, `README.txt`, `ManualTest.spec`, `requirements.lock.txt`, `_tks_entry.py` and `src\`. Optional, if you have WSL with `python3-venv` and `python3-tk`: copy the folder there and run `sh build.sh`; it ends with `Build OK`. Set the target back to Windows |
| M5-17 | In `main.py` add `import surely_not_a_real_module`, then **Ctrl+E** › Export | Output stops after `== Validate` with `Export stopped.`; Problems shows the unresolved-import error. Remove the line and save |
| M5-18 | At the very end of `main.py` (outside the class) add `1/0`, Export | The build runs, then the smoke test fails: Output shows the `ZeroDivisionError` traceback and Problems shows `smoke test failed: ZeroDivisionError: division by zero`. Remove the line and save |
| M5-19 | Delete the folder `.tkstudio\build\windows\venv`, Export, and while `== Build venv` is running choose **Build › Cancel build** | Output ends with `■ Export for Windows: cancelled` and Export is enabled again. (A pip process may finish in the background for a few seconds) |
| M5-20 | In PowerShell: `tkstudio imports $env:TEMP\tks-manual`, then `tkstudio export $env:TEMP\tks-manual --mode onedir --no-smoke` | The first prints the module table and a summary line; the second prints the same steps as the designer and ends with `export ok` |
| M5-21 | If Windows Defender or another antivirus warned about any exe in M5-12 to M5-15 | Report it with the mode (one file or one folder) |

## M6. Variables (new)

Continue in the same project (`$env:TEMP\tks-manual`). If you start fresh, do S-5 and S-6 first and add an **Entry** and a **Label** to the form.

| # | Action | Expected |
| --- | --- | --- |
| M6-1 **(quick)** | Click the **Variables** tab at the bottom (beside Problems, Output and Imports) | An empty table with columns Name, Type, Scope, tk, Default, On change, Value, and the hint `No variables yet…` |
| M6-2 **(quick)** | Click **Add…**. Name `name`, Type `str`, Scope `form`, tk ticked, Default `hello`, OK | A row `name · str · form · yes · hello` appears |
| M6-3 **(quick)** | Select the Entry `ent_1`; in Properties set **textvariable** to `name`. Select the Label `lbl_1` and set its **textvariable** to `name` too | Both dropdowns list `name`. The canvas keeps showing the label's text (a label with no text would show `{name}`); in the running app the variable wins |
| M6-4 **(quick)** | **F5**, type in the entry | The label repeats every key you type, with no code written (the M6 "done when"). The Variables tab's **Value** column follows along, for example `'hello world'` |
| M6-5 | Stop the app. **Add…** a variable `count`, Type `int`, Scope **app**, Default `0`, OK | A row with Scope `app` appears. The `.tkproj` file lists it under `app_variables` after **Ctrl+S** |
| M6-6 | Add a second Label and bind its **textvariable** to `count` (it is listed below the form variables). Double-click the button `btn_hello` to open its handler and add `self.app.var_count.set(self.app.var_count.get() + 1)`. **Ctrl+S**, **F5**, click the button three times | The new label counts 1, 2, 3. The Variables tab shows `count` = `3` |
| M6-7 | Stop the app. Select the `name` row and click **On change →** | `main.py` opens at a new `def on_name_changed(self):` stub whose docstring says `Handle changes to variable name.`; the row's **On change** column shows `on_name_changed` |
| M6-8 | Replace the stub's docstring with `print("name is now", self.var_name.get())`, **Ctrl+S**, **F5**, type a letter in the entry | Output prints `name is now …` once per key press |
| M6-9 | Stop the app. Select the `name` row, **Edit…**, rename it to `user_name`, OK | The entry's and labels' **textvariable** now say `user_name`; the row's On change still shows `on_name_changed` (the handler keeps its name). **Ctrl+Z** undoes the rename everywhere; redo with **Ctrl+Y** |
| M6-10 | **Edit…** a variable and give it Type `int` with Default `abc` | The dialog shows a red message (`invalid literal…`) and stays open. Cancel |
| M6-11 | Add a variable `items`, Type `list`, Default `["a", "b"]` | The tk box is unticked and greyed out (lists are plain attributes). The **On change →** button is greyed out for that row, and the variable is not offered in the textvariable dropdowns |
| M6-12 | Select the `user_name` row and **Delete** | The row and its On change binding go. Problems shows an error for every widget still bound to `user_name`. **Ctrl+Z** brings it back |
| M6-13 | **F7** (live preview) and add another app variable without saving, bind a label to it | The preview rebuilds and shows the label (unsaved app variables work in the preview). Close the preview |
| M6-14 | In PowerShell: `cd $env:TEMP\tks-manual\src; python -m manual_test` | The app runs without TkStudio: the entry/label echo and the counter work. `src\manual_test\ui\_tks_app.py` holds `class AppState` with `var_count` |

## M7. Event sheet (new)

Continue in the same project. The form needs an **Entry** `ent_1`, a **Label** `lbl_1` and a **Button** `btn_1`, plus the form variable `name` from M6 (str, tk) and an app variable `count` (int).

| # | Action | Expected |
| --- | --- | --- |
| M7-1 **(quick)** | Click the **Event sheet** tab at the bottom (beside Variables) | An empty table with columns On, Trigger, Conditions, Actions, Comment and the hint `No rows yet…` |
| M7-2 **(quick)** | **Add row…**. Trigger: Widget event, `btn_1`, `command`. Actions: **Add ▾ → Set variable**, Variable `count`, Value `$count + 1`. Comment `count clicks`. OK | One row: `btn_1 > command`, `(always)`, `$count = $count + 1`, `count clicks` |
| M7-3 **(quick)** | Add a row: Trigger `btn_1 > command`, Actions **Set widget property**, Widget `lbl_1`, Property `text`, Value `f'Clicked {$count} times'` | A second row. Neither row is red |
| M7-4 **(quick)** | **Ctrl+S**, **F5**, click the button three times | The label reads `Clicked 3 times`, with no Python written (the M7 "done when") |
| M7-5 | Add a row: Trigger `ent_1 > <Return>`, Conditions `@ent_1.text.strip() == ''`, Actions **Show message** (kind `warning`, Title `'Empty'`, Message `'Type something first'`), Else **Set widget property** `lbl_1` `text` `'Hello ' + @ent_1.text` | Saved without warnings |
| M7-6 | Save; in the app press Enter in the empty entry, then type `Ada` and press Enter | First a warning box, then the label reads `Hello Ada` |
| M7-7 | Edit a row and type the condition `import os` (or `open('x')`), OK | The dialog refuses once with a red explanation; OK again keeps it and the row turns red with a tooltip; Problems lists it as an error. Fix or delete it |
| M7-8 | Select a row, **▲ / ▼**, **Enable/disable**, **Add group**, then **Ctrl+Z** several times | Rows move, grey out (`—` in On), a blue group header appears; each step undoes |
| M7-9 | **F6** (wire mode), Ctrl+click the button in the running app | The Event sheet tab comes to the front with the first `btn_1 > command` row selected (no Python handler is created, because the sheet handles it) |
| M7-10 | Ctrl+Shift+click the label in the running app, choose `<Button-1>`, pick **Event-sheet row**, Open | A row dialog opens with the trigger filled in; OK adds the row and saves |
| M7-11 | Select the `count clicks` row and click **To Python** | `logic\main.py` opens at a new `on_btn_1_command` method whose body is the row's code (`sheet_set_var(self, 'count', …)`); the row is greyed out with `(converted to on_btn_1_command)`. The app behaves the same after a restart |
| M7-12 | Rename `btn_1` to `btn_go` in Properties | The sheet's triggers and any `@btn_1.` expressions follow the new name |
| M7-13 | Open `forms\main.events.json` in a text editor | The rows are plain JSON (trigger, conditions, actions, comment), one object per row |
| M7-14 | Export (one folder) and run the exe | Same behaviour as M7-4 and M7-6. In the build folder, `ui\events_main.py` holds compiled methods `_tks_ev_btn_go_command`; the sheet JSON is not interpreted in the exe |

## M8. Plot widget and custom widgets (new)

Install matplotlib into TkStudio's Python first: `python -m pip install matplotlib` (in the same `.venv`). Continue in the same project or start a new one.

| # | Action | Expected |
| --- | --- | --- |
| M8-1 **(quick)** | In the Palette, open the **Plot** group and drag **Plot (matplotlib)** onto the form | A white figure placeholder (axes box, a sample curve) about 480x320 appears, named `plot_1` |
| M8-2 **(quick)** | In Properties set **title** `Signal`, **xlabel** `t (s)`, **ylabel** `V`, tick **grid**, **toolbar** on, **rows** 2 | The canvas shows the title, labels, grid lines, two stacked axes and a toolbar strip; the widget gets 36 px taller |
| M8-3 **(quick)** | Add a Button `btn_draw`, Ctrl+click it in a run (or bind `command`), and in its handler write `import math` then `xs = [i / 10 for i in range(100)]`, `self.plot_1.ax.plot(xs, [math.sin(x) for x in xs])`, `self.plot_1.redraw()` | F5, click the button: a sine wave appears in the top axes. The toolbar's pan/zoom/save buttons work |
| M8-4 | Add a second button whose handler calls `self.plot_1.clear()` then `self.plot_1.redraw()` | The curve disappears; title, labels and grid stay |
| M8-5 | **F7** (live preview) | The preview shows a real (empty) matplotlib figure of the same size |
| M8-6 | Look in `src\<package>\ui\` | `_tks_plot.py` exists (copied because a form uses the plot); `_tks_support.py` does not mention matplotlib |
| M8-7 | Imports tab | `matplotlib`, `matplotlib.backends.backend_tkagg` and `matplotlib.figure` are listed with source `design`; the excludes include `matplotlib.backends.backend_qtagg` and `PySide6` |
| M8-8 | Export (one folder) and run the exe; click the draw button | The plot works in the exe. In `.tkstudio\build\windows\work\<App>\PYZ-00.toc` search for `backend_qtagg`: no `('matplotlib.backends.backend_qtagg',` entry (the M8 "done when") |
| M8-9 | Delete the plot widget, save | `ui\_tks_plot.py` is removed (the app no longer needs matplotlib) |
| M8-10 **(quick)** | Make a folder `mywidgets` in the project with `led.py` and `led.widget.json` from the example guide (docs/example-app.md, "Custom widget"). **Form → Add custom widget folder…**, pick `mywidgets` | The status bar says `1 custom widget type(s) loaded`; the Palette's **Custom** group lists **LED** |
| M8-11 | Drag **LED** onto the form | A dashed labelled box `LED` at 24x24; Properties show color, on and size |
| M8-12 | F5 | A real red (or green) dot shows in the running app; F7 shows it in the preview too |
| M8-13 | Break the descriptor (e.g. delete the `"class"` line), **Form → Reload custom widgets** | Problems lists `custom widget mywidgets/led.widget.json: "class" must be "module:Class"…`; the LED on the form stays as an unknown-type box. Undo the break and reload |
| M8-14 | Export and run the exe | The LED shows in the exe (the folder is copied into the build) |

## M9. Several forms, windows and dialogs (new)

Continue in the same project. The main form needs a Button `btn_settings` (text `Settings…`) and a Label `lbl_name`.

| # | Action | Expected |
| --- | --- | --- |
| M9-1 **(quick)** | **Form → New form…** (Ctrl+Shift+N). Form id `settings`, Kind **Dialog** | The class name fills in as `SettingsDialog`. OK adds a tab `SettingsDialog (settings)` next to the main form tab (before any code tabs); the form is 360x200 and not resizable |
| M9-2 | Try **New form…** again with id `main`, then with id `Bad Id` | A red message refuses each (already exists / must be lowercase) |
| M9-3 **(quick)** | On the settings form add an Entry `ent_name`, Buttons `btn_ok` (OK) and `btn_cancel` (Cancel). Bind `btn_ok` → `command`, `btn_cancel` → `command`, and the form's `opened` event. **Ctrl+S** | `logic\settings.py` appears with class `SettingsDialog` and three stubs |
| M9-4 **(quick)** | In `settings.py`: `on_frm_root_opened`: `self.ent_name.insert(0, getattr(self, "start", ""))`; `on_btn_ok_command`: `self.close_form(self.ent_name.get())`; `on_btn_cancel_command`: `self.close_form()` | Saved without problems |
| M9-5 **(quick)** | In `logic\main.py`, `on_btn_settings_command`: `from <package>.logic.settings import SettingsDialog`, then `name = self.open_form(SettingsDialog, start="Ada")` and `self.lbl_name.configure(text=f"Name: {name}")` | Saved without problems |
| M9-6 **(quick)** | **F5**, click **Settings…** | A modal dialog titled `settings` opens over the main window with `Ada` in the entry; the main window ignores clicks while it is open |
| M9-7 **(quick)** | Type `Grace`, click OK | The dialog closes and the label reads `Name: Grace` (the M9 "done when") |
| M9-8 | Open it again and click Cancel (or the window's X) | The label reads `Name: None` |
| M9-9 | Select the settings form's root, Properties → **kind** | A dropdown with `toplevel` and `dialog`; on the main form the kind is read-only `root` |
| M9-10 | **New form…** id `log`, Kind **Window**. In main add a button whose handler does `from <package>.logic.log import LogWindow` and `self.log = self.open_form(LogWindow)` | F5: clicking it opens a second, non-modal window; both windows work; closing the log window leaves the app running |
| M9-11 | Event sheet route: main form variable `answer` (str), a Label bound to it, a Button `btn_ask` with a sheet row **Open form** `settings`, **Result into** `answer` | Clicking the button opens the dialog; OK puts the typed text in the label |
| M9-12 | Event sheet on the settings form: a row on `btn_ok > command` with **Close this form**, Result `@ent_name.text.upper()` (disable the Python handler or remove its binding first) | The main form receives the upper-cased text |
| M9-13 | F7 with the settings tab active | The preview shows the dialog's layout; switching tabs switches the preview |
| M9-14 | **Form → Remove form…** on `log`, confirm | The tab closes; after Ctrl+S `forms\log.form.json` and `logic\log.py` are still on disk but the project no longer lists the form |
| M9-15 | Export (one folder) and run the exe | The dialog opens, returns its result, and the window opens, exactly as in F5 |

## M10. Export polish (new)

Continue in the same project. You need a small PNG (any picture, ideally about 400x250) copied to `assets\splash.png`, and an `.ico` file copied to `assets\app.ico` (any icon converter will make one from a PNG).

| # | Action | Expected |
| --- | --- | --- |
| M10-1 **(quick)** | **Build → Export settings…** | A dialog with Target, Icon, Splash image, Version info and Data files. Target is the toolbar's target |
| M10-2 **(quick)** | Target Windows. Icon: Browse… → `assets\app.ico`. Splash image: `assets\splash.png`. Company `ACME`, Product `TkStudio test`, Description `Manual test`, File version `1.2.3`, Copyright `(c) me`. OK, then **Ctrl+S** | The title bar shows unsaved changes until Ctrl+S; the `.tkproj` file's `export.windows` holds these values |
| M10-3 | Export settings → Data files → **Add file…** and pick a file outside the project | It is refused with "Data files must be inside the project folder" |
| M10-4 **(quick)** | Make `data\notes.txt` in the project. **Add file…** → it. The row reads `data/notes.txt → data`. OK, save | In logic, `from <package>.ui._tks_support import resource_path` and `open(resource_path("data/notes.txt")).read()` works both in F5 and in the exe |
| M10-5 **(quick)** | Export (one file, Windows). Watch Output | The log shows `version info: 1.2.3`, `splash screen: assets/splash.png`, then a `== Size report` step listing the largest parts (Python runtime, Tcl/Tk, standard library, your app…) and `First recorded build: … MB` |
| M10-6 **(quick)** | Run the exe | The splash picture shows while it unpacks and disappears when the main window appears |
| M10-7 | Right-click the exe → Properties → Details | File version 1.2.3, Product name `TkStudio test`, Company `ACME`, Copyright `(c) me`; the exe has your icon in Explorer |
| M10-8 **(quick)** | Add a ~5 MB file (e.g. a big image) as another data file. Export again | The size report says `Size X MB -> Y MB (+5.0 MB)`, `Data files added: …` and `+5.0 MB data (new in this build)` (the M10 "done when") |
| M10-9 | **Build → Size report…** | A table of packages with This build, Previous and Change (red for growth, green for shrinking) under the explanation from M10-8 |
| M10-10 | Export once more with Mode **One folder** | The report explains that the mode changed and that one-file and one-folder sizes are not comparable |
| M10-11 | Export with **Safe mode** ticked | The log says `safe mode: building without the default excludes`; the report says Safe mode is on and the build is usually larger (more packages) |
| M10-12 | Open `.tkstudio\build\windows\build-history.json` | One entry per build with time, mode, size, safe_mode, excludes, data files and per-package sizes; at most 30 entries |
| M10-13 | Export settings → Target **Linux** | Version info is greyed out (Windows only); icon and splash fields are separate from Windows' |
| M10-14 | Set File version to `1.x` (Windows), export | Export stops with `file version '1.x' must be 1 to 4 numbers below 65536`. Set it back |
| M10-15 | Export a build kit for Linux | `dist\linux-buildkit\` holds the spec with a `Splash(` block when a Linux splash is set, and no `version_info.txt` |
