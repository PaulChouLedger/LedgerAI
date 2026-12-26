"""
ingest.parse.pdf -- A PDF: the text blocks and the tables of each page (PyMuPDF).

A block in larger or bolder type than the body is a heading. Lines repeated
in the margins of the pages (a running title, "Page 3 of 9") are left out. A
block that is a list is read item by item. A word that goes on over the end
of a line is one word, with its hyphen when it is the word's own
(parse/hyphens.py). A page that is a picture is read with LightOnOCR when
its files are there, and with Tesseract when they are not (parse/scan.py).
A passage of such a page is marked as read from a picture.

A table is one whose cells have lines around them: each row is a block that
names its columns, and a table at the top of a page goes on from the one at
the foot of the page before. Columns set apart by space alone are read as
the text they are, in the order of the page; so is a table on a page that is
a picture.

Pages are counted as a PDF viewer numbers them: the first of the file is 1,
whatever is printed on it.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, replace
from pathlib import Path

from ingest import config
from ingest.parse import hyphens, scan, tables
from ingest.parse.text import is_heading
from ingest.records import ROW, Block, Parsed, Unreadable

# What an item of a list begins with. PyMuPDF gives a whole list as one block of text, and so do
# some programs that write PDFs.
_LIST_MARK = "●•○◦▪■"


@dataclass(frozen=True)
class _Text:
    """A block of text on a page."""
    text: str
    page: int
    margin: bool        # in the top or bottom margin of its page
    size: float         # of its largest type
    bold: bool
    picture: bool       # read from a picture of the page: the size of the type is a guess there, and nothing is bold
    short: bool         # one line that ends well before the right-hand edge of the page's text


@dataclass
class _Rows:
    """A table: the page it is on (its last, once it has gone on over a page) and its rows."""
    page: int
    rows: list


def read(path: Path, page_read=None) -> Parsed:
    """`page_read(read, pages, scan)` is called after each page: how many pages are read, of how
    many, and whether this one was a picture, which takes seconds where another page takes a
    fraction of one. What it raises is not the file's fault."""
    import pymupdf
    pymupdf.no_recommend_layout()       # or it prints an advertisement for another package

    found: list = []                    # in the order of the document: a _Text for each block, a _Rows for each table
    type_of = {"sizes": Counter(), "bold": Counter()}   # how many characters are set in each size, and how many in bold
    with pymupdf.open(path) as document:
        if document.needs_pass:
            raise Unreadable("it is protected by a password")
        pages, pictures = len(document), 0
        for page in document:
            is_scan = _a_page(page, found, type_of)
            pictures += is_scan
            if page_read is not None:
                try:
                    page_read(page.number + 1, pages, is_scan)
                except Exception:       # how far it is could not be said: the page is read all the same
                    pass
    texts = iter(hyphens.told([one.text for one in found if isinstance(one, _Text)]))
    found = [replace(one, text=next(texts)) if isinstance(one, _Text) else one for one in found]
    return Parsed(_blocks(found, pages, type_of), pictures=pictures)


def _a_page(page, found: list, type_of: dict) -> bool:
    """Add what is on `page` to `found`, and say whether the page was a picture."""
    import pymupdf

    flags = pymupdf.TEXT_MEDIABOX_CLIP          # no pictures, and joined letters ("ﬁ") as the letters they are
    content = page.get_text("dict", flags=flags)["blocks"]
    is_scan = (bool(page.get_image_info())
               and sum(len(span["text"]) for block in content for line in block["lines"]
                       for span in line["spans"]) < config.SCAN_TEXT_CHARS)
    if is_scan:
        content = scan.recognised(page, flags)
    # A table is cells with lines around them, in more than one row.
    on_page = [] if is_scan else [(pymupdf.Rect(table.bbox), table.extract()) for table in page.find_tables().tables
                                  if table.row_count > 1]
    placed: set = set()
    left = min((block["bbox"][0] for block in content), default=0)
    right = max((block["bbox"][2] for block in content), default=0)
    height = page.rect.height
    for block in content:
        spans = [span for line in block["lines"] for span in line["spans"] if span["text"].strip()]
        if not spans:
            continue
        if not is_scan:
            for span in spans:
                type_of["sizes"][round(span["size"], 1)] += len(span["text"])
                type_of["bold"][bool(span["flags"] & pymupdf.TEXT_FONT_BOLD)] += len(span["text"])
        box = pymupdf.Rect(block["bbox"])
        inside = [number for number, (area, _rows) in enumerate(on_page) if area.contains((box.tl + box.br) / 2)]
        if inside:                      # the table's own reading of its cells takes the place of the blocks in it
            if inside[0] not in placed:
                placed.add(inside[0])
                found.append(_Rows(page.number + 1, on_page[inside[0]][1]))
            continue
        margin = box.y1 < height * config.PDF_MARGIN or box.y0 > height * (1 - config.PDF_MARGIN)
        short = len(block["lines"]) == 1 and box.x1 < left + (right - left) * config.HEADING_WIDTH
        found += [_Text(text, page.number + 1, margin, max(span["size"] for span in spans),
                        all(span["flags"] & pymupdf.TEXT_FONT_BOLD for span in spans), is_scan, short)
                  for text in _texts(block)]
    return is_scan


def _texts(block: dict) -> list[str]:
    """The text of a block as PyMuPDF gives it, each item of a list on its own. A word that goes
    on over the end of a line ("deduct-", "ible"; "long-", "term") is one word again; whether its
    hyphen is its own is told when the whole document is read."""
    texts = [""]
    for line in block["lines"]:
        line = " ".join("".join(span["text"] for span in line["spans"]).split())
        if hyphens.ends_in_one(texts[-1], line):
            texts[-1] = texts[-1][:-1] + hyphens.LINE_END + line
        elif line[:1] in _LIST_MARK and line[:1] and texts[-1].strip(_LIST_MARK + " "):
            texts.append(line)
        else:
            texts[-1] = f"{texts[-1]} {line}".strip()
    return texts


def _furniture(text: str) -> str:
    """What a line in a margin is but for its numbers: "Page 3 of 9" is "Page # of #" on every page."""
    return re.sub(r"\d+", "#", text)


def _blocks(found: list, pages: int, type_of: dict) -> list[Block]:
    """What was found on the pages as the document's blocks: each under its heading, the margins'
    repeated lines left out, a table that goes on over a page as one."""
    sizes, bold = type_of["sizes"], type_of["bold"]
    # The type most of the text is set in is the body; larger or bolder is a heading.
    body_size, body_bold = (sizes.most_common(1)[0][0], bold.most_common(1)[0][0]) if sizes else (0, False)
    repeated = Counter(_furniture(one.text) for one in found if isinstance(one, _Text) and one.margin)
    pieces: list = []           # (heading, a text or a _Rows, page)
    heading = ""
    open_table = None           # the table just read, while only the margins' lines have followed it
    for one in found:
        if isinstance(one, _Rows):
            # A table at the top of a page goes on from the one at the foot of the page before.
            if open_table and one.page == open_table.page + 1 and len(one.rows[0]) == len(open_table.rows[0]):
                open_table.rows.extend(one.rows[1:] if one.rows[0] == open_table.rows[0] else one.rows)
                open_table.page = one.page
            else:
                open_table = _Rows(one.page, list(one.rows))
                pieces.append((heading, open_table, one.page))
            continue
        if one.margin and pages > 1 and repeated[_furniture(one.text)] > pages / 2:
            continue                    # what stands in the margin of most pages is not the document's text
        open_table = None
        if _is_heading(one, body_size, body_bold):
            heading = one.text
        else:
            under = heading
            if one.picture:
                under = config.READ_FROM_A_PICTURE
            pieces.append((under, one.text.replace("|", " ") if one.picture else one.text, one.page))
    blocks: list[Block] = []
    for under, piece, page in pieces:
        if isinstance(piece, _Rows):
            blocks += [Block(row, under, page, ROW) for row in tables.lines(piece.rows, pairs=True)]
        else:
            blocks.append(Block(piece, under, page))
    return blocks


def _is_heading(one: _Text, body_size: float, body_bold: bool) -> bool:
    if one.picture:
        # A note in a hand is often a list of short lines. Taken as headings, they would
        # leave the page with nothing to ask about. The mark of the picture is the heading.
        return False
    return len(one.text) <= 2 * config.HEADING_CHARS and (one.size > body_size * 1.1 or (one.bold and not body_bold))
