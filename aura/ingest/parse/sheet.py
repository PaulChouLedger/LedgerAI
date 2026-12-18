"""
ingest.parse.sheet -- A workbook (.xlsx): each sheet a section named after it, each row a line.

A sheet's first row names its columns, and every row after it is written
"Column: value; Column: value". A formula is read as the result the
spreadsheet program last saved for it.
"""

from __future__ import annotations

import datetime
from pathlib import Path

from ingest.parse import tables
from ingest.records import ROW, Block, Parsed


def read(path: Path) -> Parsed:
    import openpyxl

    blocks: list[Block] = []
    workbook = openpyxl.load_workbook(str(path), read_only=True, data_only=True)
    try:
        for sheet in workbook.worksheets:
            rows = [[_cell(value) for value in row] for row in sheet.iter_rows(values_only=True)]
            blocks += [Block(row, sheet.title, kind=ROW) for row in tables.lines(rows)]
    finally:
        workbook.close()
    return Parsed(blocks)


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
