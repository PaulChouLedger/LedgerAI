"""
ingest.parse.sheet -- A workbook (.xlsx): each sheet a section named after it, each row a line.

Use the sheet's own labels where present. When the first row already
contains values, use Excel coordinates rather than promoting that row to
labels. A formula is read as the result the spreadsheet program last saved.
"""

from __future__ import annotations

import datetime
import re
from pathlib import Path

from ingest import config
from ingest.parse import tables
from ingest.records import ROW, Block, Parsed


def read(path: Path) -> Parsed:
    import openpyxl

    blocks: list[Block] = []
    counted = {}
    workbook = openpyxl.load_workbook(str(path), read_only=True, data_only=True)
    try:
        for sheet in workbook.worksheets:
            lines, changed = _lines(sheet.iter_rows(values_only=True))
            if changed:
                counted["sheet_layout"] = config.SHEET_LAYOUT
            blocks += [Block(row, sheet.title, kind=ROW) for row in lines]
    finally:
        workbook.close()
    return Parsed(blocks, counted)


_NUMBER = re.compile(r"[$£€]?\s*[+-]?\d+(?:,\d{3})*(?:\.\d+)?%?")
_YEAR = re.compile(r"(?:19|20)\d\d")
_DATE_OR_TIME = re.compile(r"\d{1,2} [A-Za-z]+ \d{4}(?: \d\d:\d\d)?|\d\d:\d\d|\d{4}-\d\d-\d\d")


def _has_values(row: list[str], *, years_are_labels: bool = True) -> bool:
    # "Site | 2025 | 2026" names columns; "Valve | 3 | 12.50" does not.
    return any((_NUMBER.fullmatch(cell) and not (years_are_labels and _YEAR.fullmatch(cell)))
               or _DATE_OR_TIME.fullmatch(cell)
               for cell in row)


def _lines(values) -> tuple[list[str], bool]:
    """Return the sheet's lines and whether an old index's map needs replacing.
    Keep blank rows as boundary hints, not proof of a new set of labels."""
    from openpyxl.utils import get_column_letter

    rows = []
    for number, raw in enumerate(values):
        row = [" ".join(_cell(value).split()) for value in raw]
        if any(row):
            rows.append((number, row))
    lines, labels, records = [], [], []
    changed = False
    for i, (number, row) in enumerate(rows):
        following = rows[i + 1][1] if i + 1 < len(rows) else []
        boundary = not i or number > rows[i - 1][0] + 1
        if not labels and sum(map(bool, row)) == 1 and sum(map(bool, following)) > 1 and not _has_values(row):
            lines.append(" ".join(cell for cell in row if cell))
            changed = True
            continue
        if not labels:
            if not _has_values(row, years_are_labels=bool(following)):
                labels = row
                continue
            # Use the column letters even across gaps; don't infer units or a currency.
            labels = [f"Column {get_column_letter(j + 1)}" for j in range(max(len(r) for _, r in rows))]
            changed = True
        elif row == labels:
            changed = True
            continue
        elif (boundary and sum(map(bool, row)) >= 2 and not _has_values(row)
              and records and _has_values(records[-1])
              and _has_values([cell for label, cell in zip(row, following) if label])):
            # The putative header must actually label a value in the next row.
            # A record missing its amount after a gap is still a record.
            lines.extend(tables.lines([labels, *records]))
            labels, records, changed = row, [], True
            continue
        records.append(row)
    if records:
        lines.extend(tables.lines([labels, *records]))
    return lines, changed


def _cell(value) -> str:
    """A cell as it would be read out: a date as 14 March 2026."""
    if value is None:
        return ""
    if isinstance(value, datetime.datetime) and value.time() == datetime.time():
        value = value.date()
    if isinstance(value, datetime.datetime):
        return f"{value.day} {value:%B %Y} {value:%H:%M}"
    if isinstance(value, datetime.date):
        return f"{value.day} {value:%B %Y}"
    if isinstance(value, datetime.time):
        return f"{value:%H:%M}"
    return str(value)
