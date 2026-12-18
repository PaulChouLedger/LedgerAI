"""
ingest.parse.text -- A text file and a Markdown file.

    .txt    paragraphs are separated by blank lines; a paragraph that is one short line without
            a full stop is a heading
    .md     "#" headings, paragraphs, each item of a list, each row of a table

A text file that is a conversation as a messenger exports it is read as
one, message by message (parse/chat.py).
"""

from __future__ import annotations

import re
from pathlib import Path

from ingest import config
from ingest.parse import chat, tables
from ingest.records import ROW, Block, Parsed

_MD_HEADING = re.compile(r"#{1,6}\s+(.*?)\s*#*$")
_LIST_ITEM = re.compile(r"\s*(?:[-*+•]|\d+[.)])\s+\S")
_TABLE_RULE = re.compile(r"[\s|:-]+")


def is_heading(line: str) -> bool:
    """Where a heading cannot be told by its type: a line on its own, short, without a full stop."""
    return len(line) <= config.HEADING_CHARS and line[-1] not in ".,;:?!"


def read(path: Path) -> Parsed:
    markdown = path.suffix.lower() == ".md"
    whole = path.read_text(encoding="utf-8-sig", errors="replace")
    conversation = None if markdown else chat.of_a_text(whole)
    if conversation:
        return chat.parsed(*conversation)
    blocks: list[Block] = []
    heading = ""
    for paragraph in re.split(r"\n\s*\n", whole):
        found = [line.rstrip() for line in paragraph.splitlines() if line.strip()]
        if not markdown and len(found) == 1 and is_heading(found[0].strip()) and not _LIST_ITEM.match(found[0]):
            heading = found[0].strip()
            continue
        heading = _a_paragraph(found, heading, markdown, blocks)
    return Parsed(blocks)


def _a_paragraph(found: list[str], heading: str, markdown: bool, blocks: list[Block]) -> str:
    """The lines between two blank ones, added to `blocks`: text, the items of a list each on
    its own, the rows of a table. Returns the heading that holds after them."""
    text: list[str] = []            # the lines of the paragraph or list item being read
    table: list[list[str]] = []     # the rows of the table being read

    def end() -> None:
        if text:
            blocks.append(Block("\n".join(text), heading))
            text.clear()
        blocks.extend(Block(row, heading, kind=ROW) for row in tables.lines(table))
        table.clear()

    for line in found:
        title = _MD_HEADING.fullmatch(line.strip()) if markdown else None
        if title:
            end()
            heading = title.group(1)
        elif line.lstrip().startswith("|"):
            if text:
                end()
            if not _TABLE_RULE.fullmatch(line):
                table.append([cell.strip() for cell in line.strip().strip("|").split("|")])
        else:
            if table or _LIST_ITEM.match(line):
                end()
            text.append(line.strip())
    end()
    return heading
