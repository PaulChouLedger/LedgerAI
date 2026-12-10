"""
rag.documents -- Reads a user's file and cuts it into passages.

A passage is the piece of a document that the search finds and the LLM is
given: a few sentences that belong together, with the heading they stand
under. `passages(path)` is all of a file's, in the order of the file.

How each kind of file is read:

    .txt    paragraphs are separated by blank lines; a paragraph that is one
            short line without a full stop is a heading
    .md     "#" headings, paragraphs, list items, tables
    .pdf    the text blocks of each page (PyMuPDF); a block in larger or
            bolder type than the body is a heading; lines repeated on the
            pages (a running title, "Page 3 of 9") are left out. A scanned
            PDF has no text and is refused.
    .docx   paragraphs and tables in the order of the document; the
            "Heading" and "Title" styles are headings
    .xlsx   each sheet is a section named after the sheet; its first row
            names the columns

A row of a table is written "Column: value; Column: value", so it can be
read without the row that names the columns. In a PDF a table is not
recognised: its cells are read as the text they are, in the order of the
page.

Nothing here knows the app; the ingest (rag/ingest.py) runs it.
"""

from __future__ import annotations

import datetime
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

# The longest a passage gets, in characters. Paragraphs under one heading are
# kept together up to this; a longer section is cut between paragraphs.
# Measured on the household scenario (tools/simulate/household); see CLAUDE.md.
PASSAGE_CHARS = 700

# In a text file, a paragraph of one line no longer than this, without a full
# stop at its end, is a heading.
HEADING_CHARS = 60

# The top and the bottom of a PDF page, as a part of its height, where a
# running title or a page number stands.
PDF_MARGIN = 0.12


class Unreadable(Exception):
    """The file cannot be used. The message says why in words for the user:
    the upload page shows it. What a library said of a damaged file is the
    exception's cause, for the log."""


@dataclass(frozen=True)
class Passage:
    heading: str        # the heading it stands under; "" when the document has none there
    text: str


def passages(path: Path) -> list[Passage]:
    """The passages of the file at `path`. Raises Unreadable if nothing can
    be made of it."""
    read = _READERS.get(path.suffix.lower())
    if read is None:
        raise Unreadable(f"{path.suffix or 'a file without an extension'} is not a kind of file that is read")
    try:
        blocks = read(path)
    except Unreadable:
        raise
    except Exception as error:      # a damaged file: each library has its own errors
        raise Unreadable(f"it is damaged, or is not a {path.suffix.lower()} file") from error
    blocks = [(_clean(heading), _clean(text)) for heading, text in blocks]
    cut = _cut([(heading, text) for heading, text in blocks if any(character.isalnum() for character in text)])
    if not cut:
        raise Unreadable("there is no text in it")
    return cut


def _clean(text: str) -> str:
    """`text` with one space wherever it has several or a no-break one, and
    none at the ends of a line."""
    return "\n".join(" ".join(line.split()) for line in text.strip().splitlines())


def _cut(blocks: list[tuple[str, str]]) -> list[Passage]:
    """Blocks of (heading, text) as passages: neighbours under one heading
    together, up to PASSAGE_CHARS."""
    cut: list[Passage] = []
    heading, texts, size = "", [], 0

    def end() -> None:
        if texts:
            cut.append(Passage(heading, "\n".join(texts)))

    for block_heading, text in blocks:
        for piece in _pieces(text):
            if texts and (block_heading != heading or size + len(piece) + 1 > PASSAGE_CHARS):
                end()
                texts, size = [], 0
            heading = block_heading
            texts.append(piece)
            size += len(piece) + 1
    end()
    return cut


def _pieces(text: str) -> list[str]:
    """`text` whole if it fits a passage; otherwise cut after sentences, and
    where a sentence alone is too long, between words."""
    if len(text) <= PASSAGE_CHARS:
        return [text]
    pieces, piece = [], ""
    for sentence in re.split(r"(?<=[.!?;])\s+|\n", text):
        while len(sentence) > PASSAGE_CHARS:
            at = sentence.rfind(" ", 0, PASSAGE_CHARS)
            at = at if at > 0 else PASSAGE_CHARS
            pieces, piece = pieces + ([piece] if piece else []) + [sentence[:at]], ""
            sentence = sentence[at:].strip()
        if piece and len(piece) + len(sentence) + 1 > PASSAGE_CHARS:
            pieces, piece = pieces + [piece], ""
        piece = f"{piece} {sentence}".strip()
    return pieces + ([piece] if piece else [])


def _row(columns: list[str], cells: list[str]) -> str:
    """One row of a table, each cell with the name of its column."""
    cells = [" ".join(cell.split()) for cell in cells]
    return "; ".join(f"{column}: {cell}" if column else cell
                     for column, cell in zip(columns + [""] * len(cells), cells) if cell)


# ── Text and Markdown ────────────────────────────────────────────────────────

_MD_HEADING = re.compile(r"#{1,6}\s+(.*?)\s*#*$")
_LIST_ITEM = re.compile(r"\s*(?:[-*+•]|\d+[.)])\s+\S")
_TABLE_RULE = re.compile(r"[\s|:-]+")


def _read_text(path: Path) -> list[tuple[str, str]]:
    markdown = path.suffix.lower() == ".md"
    blocks: list[tuple[str, str]] = []
    heading, columns = "", None
    for paragraph in re.split(r"\n\s*\n", path.read_text(encoding="utf-8-sig", errors="replace")):
        lines = [line.rstrip() for line in paragraph.splitlines() if line.strip()]
        if (not markdown and len(lines) == 1 and len(lines[0].strip()) <= HEADING_CHARS
                and lines[0].strip()[-1] not in ".,;:?!" and not _LIST_ITEM.match(lines[0])):
            heading = lines[0].strip()
            continue
        text: list[str] = []            # the lines of the paragraph or list item being read

        def end() -> None:
            if text:
                blocks.append((heading, "\n".join(text)))
                text.clear()

        for line in lines:
            title = _MD_HEADING.fullmatch(line.strip()) if markdown else None
            if title:
                end()
                heading, columns = title.group(1), None
            elif line.lstrip().startswith("|"):
                end()
                cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
                if columns is None:
                    columns = cells
                elif not _TABLE_RULE.fullmatch(line):
                    blocks.append((heading, _row(columns, cells)))
            else:
                if _LIST_ITEM.match(line):
                    end()
                text.append(line.strip())
        end()
        columns = None
    return blocks


# ── PDF ──────────────────────────────────────────────────────────────────────

def _read_pdf(path: Path) -> list[tuple[str, str]]:
    import pymupdf

    # (where on the page if in its top or bottom margin, size of the type, bold, text) of each block of text
    found = []
    with pymupdf.open(path) as document:
        pages = len(document)
        for page in document:
            height = page.rect.height
            # these flags: no pictures, and joined letters ("ﬁ") as the letters they are
            for block in page.get_text("dict", flags=pymupdf.TEXT_MEDIABOX_CLIP)["blocks"]:
                spans = [span for line in block.get("lines", []) for span in line["spans"] if span["text"].strip()]
                if not spans:
                    continue
                text = ""
                for line in block["lines"]:
                    line = " ".join("".join(span["text"] for span in line["spans"]).split())
                    # a word broken at the end of a line ("deduct-", "ible") is whole again
                    if re.search(r"[a-z]-$", text) and line[:1].islower():
                        text = text[:-1] + line
                    else:
                        text = f"{text} {line}".strip()
                top, bottom = block["bbox"][1], block["bbox"][3]
                margin = round(top) if bottom < height * PDF_MARGIN or top > height * (1 - PDF_MARGIN) else None
                found.append((margin, max(span["size"] for span in spans),
                              all(span["flags"] & pymupdf.TEXT_FONT_BOLD for span in spans), text))
    if not found:
        raise Unreadable("there is no text in it (a scan?)")

    # The type most of the text is set in is the body; larger or bolder is a heading.
    sizes, bold = Counter(), Counter()
    for _, size, is_bold, text in found:
        sizes[round(size, 1)] += len(text)
        bold[is_bold] += len(text)
    body_size, body_bold = sizes.most_common(1)[0][0], bold.most_common(1)[0][0]

    # What stands at the same place in the margin of most pages, page numbers
    # aside, is not the document's text.
    def furniture(margin: int, text: str) -> tuple:
        return margin, re.sub(r"\d+", "#", text)

    repeated = Counter(furniture(margin, text) for margin, _, _, text in found if margin is not None)
    blocks: list[tuple[str, str]] = []
    heading = ""
    for margin, size, is_bold, text in found:
        if margin is not None and pages > 1 and repeated[furniture(margin, text)] > pages / 2:
            continue
        if len(text) <= 2 * HEADING_CHARS and (size > body_size * 1.1 or (is_bold and not body_bold)):
            heading = text
        else:
            blocks.append((heading, text))
    return blocks


# ── Word ─────────────────────────────────────────────────────────────────────

def _read_word(path: Path) -> list[tuple[str, str]]:
    import docx
    from docx.table import Table

    blocks: list[tuple[str, str]] = []
    heading = ""
    for item in docx.Document(str(path)).iter_inner_content():
        if isinstance(item, Table):
            rows = [[cell.text for cell in row.cells] for row in item.rows]
            blocks += [(heading, _row(rows[0], cells)) for cells in rows[1:]]
        elif item.style.name.startswith(("Heading", "Title")):
            heading = item.text.strip() or heading
        else:
            blocks.append((heading, item.text))
    return blocks


# ── Excel ────────────────────────────────────────────────────────────────────

def _read_workbook(path: Path) -> list[tuple[str, str]]:
    import openpyxl

    blocks: list[tuple[str, str]] = []
    # data_only: the result of a formula as the spreadsheet program last saved it
    workbook = openpyxl.load_workbook(str(path), read_only=True, data_only=True)
    try:
        for sheet in workbook.worksheets:
            rows = [[_cell(value) for value in row] for row in sheet.iter_rows(values_only=True)]
            rows = [row for row in rows if any(row)]
            if rows:
                blocks += [(sheet.title, _row(rows[0], cells)) for cells in rows[1:]]
    finally:
        workbook.close()
    return blocks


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


_READERS = {".txt": _read_text, ".md": _read_text, ".pdf": _read_pdf, ".docx": _read_word, ".xlsx": _read_workbook}

# The kinds of file that are read. The upload page takes the same ones; a
# test keeps the two in step.
FILE_TYPES = tuple(_READERS)
