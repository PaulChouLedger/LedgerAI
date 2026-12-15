"""
rag.sums -- Adds up what the model would otherwise add up itself, and get wrong.

    sums.line(found)    # "[Worked out for you: the totals of March (1154.91), April (852.15) and
                        #   May-June (2731) add up to 4738.06.]", or ""

A workbook of what somebody bought has a sheet a period, and each sheet ends
in its own total. Asked to summarize it, the 4B gives the three totals as
they are written and then one for all of it, which no cell has: "$3,338.41"
and "$3,938.41" for 1154.91, 852.15 and 2731, and on the Orin NX on 14
December 9,744 dollars where the sheets said 13,814.72. Told not to add up,
it adds up.

So the sum is worked out here and given to the model with the passages. Only
what the passages themselves show to be totals is added: under a heading (a
sheet, a table) whose rows are written "Column: value; Column: value", the
last row's number in a column is that column's total when it is the sum of
the numbers above it. Nothing is taken for a total by its name ("GRAND
TOTAL", or a last row with no name at all). A heading's total is that of the
last such column, which is where a table has what a row comes to. With two
headings or more that have one, their totals are added; with fewer there is
nothing to add that is not written.

What the totals are of is not known here: two sheets that are not to be
added (what came in, what went out) are added all the same, and it is the
model that is told what was added, by the headings' names, and uses it or
does not.

No model, and nothing but the standard library.
"""

from __future__ import annotations

import re

# A number as a cell has it: 1154.91, 1,154.91, $2,731, 300.00 USD. Not an order number or a date.
_NUMBER = re.compile(r"^[^\d\-]{0,3}(-?\d{1,3}(?:,\d{3})+(?:\.\d+)?|-?\d+(?:\.\d+)?)(?:\s?[A-Za-z%€£$]{1,3})?$")
# How far a total may be from the sum of what is above it, for each number added: what is lost when
# each was rounded to a cent.
ROUNDED_BY = 0.006
# A heading's rows are a table when it has this many with numbers above the total.
ROWS_FROM = 2

WORKED_OUT = "[Worked out for you: the totals of {parts} add up to {whole}.]"


def _number(cell: str):
    found = _NUMBER.match(cell.strip())
    return float(found.group(1).replace(",", "")) if found else None


def _rows(text: str) -> list[dict]:
    """The rows of a passage's text, each as {column: number} for the cells that are numbers. A cell
    with no column's name before it has "" for one."""
    rows = []
    for line in text.split("\n"):
        if not line.strip() or line.endswith("..."):
            continue
        row: dict = {}
        for cell in line.split("; "):
            column, colon, value = cell.rpartition(": ")
            number = _number(value)
            if number is not None:
                row[column if colon else ""] = (number, value.strip())
        rows.append(row)
    return rows


def totals(found: list) -> list[tuple]:
    """(heading, the total as it is written, the total) for each heading of `found` whose last row
    is the sum of the rows above it, in the document's order. `found` are passages of one
    document, with a `heading`, a `text` and where they stand (`parts`)."""
    by_heading: dict = {}
    if all(getattr(passage, "parts", ()) for passage in found):
        # in the document's order, whatever order they were found in: (page, paragraph) of where each begins
        found = sorted(found, key=lambda passage: (passage.parts[0][1] or 0, passage.parts[0][2]))
    for passage in found:
        by_heading.setdefault(passage.heading, []).extend(_rows(passage.text))
    result = []
    for heading, rows in by_heading.items():
        rows = [row for row in rows if row]
        if len(rows) <= ROWS_FROM:
            continue
        last = rows[-1]
        for column in reversed(list(last)):
            above = [row[column][0] for row in rows[:-1] if column in row]
            if len(above) >= ROWS_FROM and abs(sum(above) - last[column][0]) <= ROUNDED_BY * len(above):
                result.append((heading, last[column][1], last[column][0]))
                break
    return result


def line(found: list) -> str:
    """What the model is told of the sum of the totals in `found`, or "" when there are not two."""
    parts = totals(found)
    if len(parts) < 2:
        return ""
    whole = sum(total for _heading, _written, total in parts)
    cents = any("." in written for _heading, written, _total in parts)
    named = [f"{heading or 'one table'} ({written})" for heading, written, _total in parts]
    return WORKED_OUT.format(parts=", ".join(named[:-1]) + " and " + named[-1],
                             whole=f"{whole:.2f}" if cents else f"{whole:.0f}")
