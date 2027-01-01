"""
ingest.parse.word -- A Word file (.docx): its paragraphs and tables in the order of the document.

The "Heading" and "Title" styles are headings. A table's rows name their
columns; one of two columns is read as names and what belongs to them.

A contract seldom has those styles: its sections are items of a numbered list, each beginning with
its title underlined or in bold, "Term. The term of this Agreement ...", or with nothing after it,
"Intellectual Property Rights.". Such a title is the heading of what follows it (title_of). Read as
any paragraph, that section's title stood at the end of the passage before it, and what it is the
title of could not be found by it.
"""

from __future__ import annotations

import re
from pathlib import Path

from ingest.parse import tables
from ingest.records import ROW, Block, Parsed


# The most words of a section's title.
TITLE_WORDS = 8


def title_of(paragraph) -> str:
    """The title the paragraph, an item of a list, begins with: its first words, underlined or in bold,
    up to a full stop or a colon that is not. "" when it begins with none."""
    if not (paragraph.style.name.startswith("List") or paragraph._p.pPr is not None and paragraph._p.pPr.numPr is not None):
        return ""
    title, rest = "", ""
    for run in paragraph.runs:
        if not rest and (run.underline or run.bold or not run.text.strip()):
            title += run.text
        else:
            rest += run.text
    marked = title.strip()
    title = marked.rstrip(".: ")
    ends = marked != title or not rest.strip() or re.match(r"\s*[.:]", rest)
    return title if ends and title[:1].isupper() and len(title.split()) <= TITLE_WORDS else ""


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
        elif title_of(item):
            heading = title_of(item)
            if item.text.strip().rstrip(".: ") != heading:
                blocks.append(Block(item.text, heading))
        else:
            blocks.append(Block(item.text, heading))
    return Parsed(blocks)
