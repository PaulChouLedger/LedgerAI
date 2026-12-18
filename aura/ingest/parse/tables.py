"""
ingest.parse.tables -- The rows of a table as lines that can each be read alone.
"""

from __future__ import annotations


def lines(rows: list[list], pairs: bool = False) -> list[str]:
    """Each row of a table as "Column: value; Column: value", the first row naming the columns
    and not a line itself.

    With `pairs`, a table of two columns is read as names and what belongs to them, "Heat
    output: 24 kilowatts", its first row like the others. In a Word file or a PDF such a table
    is as often a form ("Policy number", "NG-4471") as a list under two column names, and
    nothing in the cells says which; read as pairs, either can be understood. A Markdown table
    and a sheet begin with the names of their columns."""
    rows = [[" ".join((cell or "").split()) for cell in row] for row in rows]
    rows = [row for row in rows if any(row)]
    if pairs and rows and max(len(row) for row in rows) == 2:
        return [": ".join(cell for cell in row if cell) for row in rows]
    if not rows:
        return []
    names = rows[0]
    return ["; ".join(f"{name}: {cell}" if name else cell
                      for name, cell in zip(names + [""] * len(cells), cells) if cell)
            for cells in rows[1:]]
