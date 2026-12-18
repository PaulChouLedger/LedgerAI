"""
ingest.parse.word -- A Word file (.docx): its paragraphs and tables in the order of the document.

The "Heading" and "Title" styles are headings. A table's rows name their
columns; one of two columns is read as names and what belongs to them.
"""

from __future__ import annotations

from pathlib import Path

from ingest.parse import tables
from ingest.records import ROW, Block, Parsed


def read(path: Path) -> Parsed:
    import docx
    from docx.table import Table

    blocks: list[Block] = []
    heading = ""
    for item in docx.Document(str(path)).iter_inner_content():
        if isinstance(item, Table):
            rows = [[cell.text for cell in row.cells] for row in item.rows]
            blocks += [Block(row, heading, kind=ROW) for row in tables.lines(rows, pairs=True)]
        elif item.style.name.startswith(("Heading", "Title")):
            heading = item.text.strip() or heading
        else:
            blocks.append(Block(item.text, heading))
    return Parsed(blocks)
