"""Build the manual test workbook (.xlsx) from checklist.md.

    python docs/manual-tests/make_workbook.py [output.xlsx]

Needs openpyxl (``python -m pip install openpyxl``). Sheets: Read me (with a
results table that counts as you fill in), Setup, one sheet per milestone
from M5 on, and M1-M4 together as the regression pass.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.worksheet.datavalidation import DataValidation

HERE = Path(__file__).resolve().parent
HEADER_FILL = PatternFill("solid", fgColor="1F4E78")
INPUT_FILL = PatternFill("solid", fgColor="FFF2CC")
THIN = Side(style="thin", color="A6A6A6")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
WIDTHS = {"A": 9, "B": 26, "C": 7, "D": 60, "E": 70, "F": 11, "G": 40}
COLUMNS = ("ID", "Area", "Quick", "Steps", "Expected result", "Pass/Fail", "Notes")
RESULTS = ("Pass", "Fail", "Blocked", "Skipped")
#: Sheet name -> section number prefixes it holds, in workbook order.
SHEETS = {
    "Setup": ("0",),
    "M5": ("M5",),
    "M6": ("M6",),
    "M7": ("M7",),
    "M8": ("M8",),
    "M9": ("M9",),
    "M10": ("M10",),
    "M1-M4": ("M1", "M2", "M3", "M4"),
}


def clean(text: str) -> str:
    """Markdown cell text as plain text: no bold, no backticks, ``<br>`` as line breaks."""
    text = text.replace("<br>", "\n").replace("\\|", "|")
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    text = text.replace("`", "")
    return text.strip()


def parse(markdown: str) -> list[tuple[str, str, str, bool, str, str]]:
    """Rows of (section key, area, id, quick, steps, expected) in file order."""
    rows = []
    section = sub = key = ""
    for line in markdown.splitlines():
        if line.startswith("## "):
            section = line[3:].strip()
            sub = ""
            key = section.split(".", 1)[0].strip()
            section = re.sub(r"\s*\((new|regression)\)\s*$", "", section)
        elif line.startswith("### "):
            sub = line[4:].strip()
        elif line.startswith("| ") and not line.startswith("| #") and not line.startswith("| ---"):
            cells = [c.strip() for c in re.split(r"(?<!\\)\|", line.strip())[1:-1]]
            if len(cells) < 3 or not key:
                continue
            ident = cells[0]
            quick = "(quick)" in ident
            ident = clean(ident.replace("**(quick)**", "").replace("(quick)", ""))
            area = section + (f" · {sub}" if sub else "")
            rows.append((key, area, ident, quick, clean(cells[1]), clean(cells[2])))
    return rows


def style_sheet(ws, n_rows: int) -> None:
    for col, width in WIDTHS.items():
        ws.column_dimensions[col].width = width
    ws.freeze_panes = "A2"
    for c in range(1, len(COLUMNS) + 1):
        cell = ws.cell(1, c)
        cell.fill = HEADER_FILL
        cell.font = Font(bold=True, color="FFFFFF", size=10)
        cell.alignment = Alignment(vertical="center", wrap_text=True)
        cell.border = BORDER
    for r in range(2, n_rows + 2):
        for c in range(1, len(COLUMNS) + 1):
            cell = ws.cell(r, c)
            cell.alignment = Alignment(vertical="top", wrap_text=True)
            cell.border = BORDER
            cell.font = Font(size=10)
            if c in (6, 7):
                cell.fill = INPUT_FILL
    if n_rows:
        dv = DataValidation(type="list", formula1='"' + ",".join(RESULTS) + '"', allow_blank=True)
        dv.add(f"F2:F{n_rows + 1}")
        ws.add_data_validation(dv)
    ws.auto_filter.ref = f"A1:G{n_rows + 1}"


def build(markdown: str, branch: str, title: str) -> Workbook:
    rows = parse(markdown)
    wb = Workbook()
    readme = wb.active
    readme.title = "Read me"
    counts: list[tuple[str, int]] = []
    for name, keys in SHEETS.items():
        mine = [r for r in rows if r[0] in keys]
        if not mine:
            continue
        ws = wb.create_sheet(name)
        ws.append(list(COLUMNS))
        for _key, area, ident, quick, steps, expected in mine:
            ws.append([ident, area, "Yes" if quick else None, steps, expected, None, None])
        style_sheet(ws, len(mine))
        counts.append((name, len(mine)))

    lines = [
        title,
        "",
        f"Branch: {branch}. Written for Windows 10/11, PowerShell, and the .venv in your clone.",
        "Work through the sheets in order: Setup, then M5 to M10 (new), then M1-M4 as regression checks.",
        "The milestone sheets build on one project (%TEMP%\\tks-manual); each sheet says what it needs if you start fresh.",
        "M5, M8 and M10 export with PyInstaller: the first export needs an internet connection (build venv).",
        "M8 needs matplotlib in the .venv: python -m pip install matplotlib",
        "Each row is one step: do what the Steps column says, compare with Expected result.",
        "Fill in only the yellow cells: Pass/Fail (pick from the list: Pass, Fail, Blocked, Skipped) and Notes.",
        "Rows marked Yes under Quick are the short pass when time is short.",
        'Example of a filled-in row: Pass/Fail = Fail, Notes = "the splash stayed open after the window appeared".',
        "The automated tests: see docs/testing-windows.md (pytest) before you start the manual pass.",
        "The table below counts your results as you go.",
        "",
    ]
    for i, text in enumerate(lines, start=1):
        cell = readme.cell(i, 1, text or None)
        cell.alignment = Alignment(wrap_text=False)
    readme["A1"].font = Font(bold=True, size=14)
    head = len(lines) + 1
    for c, text in enumerate(("Sheet", "Steps", *RESULTS, "Not run"), start=1):
        cell = readme.cell(head, c, text)
        cell.fill = HEADER_FILL
        cell.font = Font(bold=True, color="FFFFFF")
        cell.border = BORDER
    for i, (name, n) in enumerate(counts):
        r = head + 1 + i
        last = n + 1
        readme.cell(r, 1, name)
        readme.cell(r, 2, f"=COUNTA('{name}'!$A$2:$A${last})")
        for j, result in enumerate(RESULTS):
            readme.cell(r, 3 + j, f"=COUNTIF('{name}'!$F$2:$F${last},\"{result}\")")
        readme.cell(r, 7, f"=B{r}-SUM(C{r}:F{r})")
    total = head + 1 + len(counts)
    readme.cell(total, 1, "Total").font = Font(bold=True)
    for c in range(2, 8):
        col = "ABCDEFG"[c - 1]
        readme.cell(total, c, f"=SUM({col}{head + 1}:{col}{total - 1})").font = Font(bold=True)
    for r in range(head + 1, total + 1):
        for c in range(1, 8):
            readme.cell(r, c).border = BORDER
    readme.column_dimensions["A"].width = 26
    for col in "BCDEFG":
        readme.column_dimensions[col].width = 13
    return wb


def main(argv: list[str]) -> int:
    out = Path(argv[1]) if len(argv) > 1 else HERE / "manual-test-checklist.xlsx"
    branch = argv[2] if len(argv) > 2 else "claude/project-thread-n09dyp (pull request 6, on top of PR 5)"
    markdown = (HERE / "checklist.md").read_text(encoding="utf-8")
    wb = build(markdown, branch, "TkStudio manual test checklist (M6-M10 hand-off)")
    out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out)
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
