"""
rag.documents -- Reads a user's file and cuts it into passages.

A passage is the piece of a document that the search finds and the LLM is
given: a few sentences that belong together, with the heading they stand
under. `passages(path)` is all of a file's, in the order of the file.

How each kind of file is read:

    .txt    paragraphs are separated by blank lines; a paragraph that is one
            short line without a full stop is a heading
    .md     "#" headings, paragraphs, list items, tables
    .pdf    the text blocks and the tables of each page (PyMuPDF); a block
            in larger or bolder type than the body is a heading; lines
            repeated on the pages (a running title, "Page 3 of 9") are left
            out. A page that is a picture (a scan) is read with Tesseract,
            which is inside PyMuPDF, after the lines ruled on the page
            have been taken out of the picture.
    .docx   paragraphs and tables in the order of the document; the
            "Heading" and "Title" styles are headings
    .xlsx   each sheet is a section named after the sheet; its first row
            names the columns

A row of a table is written "Column: value; Column: value", so it can be
read without the row that names the columns. In a PDF a table is one whose
cells have lines around them; columns set apart by space alone are read as
the text they are, in the order of the page. So is a table on a page that
is a picture: each of its rows is a line of text, without the names of the
columns.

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

# A PDF page is a picture of a page (a scan, a photo) when it has a picture
# and fewer characters of text of its own than this: a scanner's stamp, not
# the page's text.
SCAN_TEXT_CHARS = 100

# On a page that is a picture, a heading is a line that ends before this part
# of the width of the page's text. A line that goes further is the first
# line of a paragraph, which Tesseract sometimes gives apart from the rest.
HEADING_WIDTH = 0.85

# The dots per inch a page that is a picture is given to Tesseract at; 300
# is what Tesseract is made for. On three kinds of scan of the household
# PDFs (CLAUDE.md) it made no difference to the running text between 150
# and 400: 12 to 21 words of 5,100 were lost.
OCR_DPI = 300

# A line ruled on a page that is a picture (the lines of a table, of a form,
# under a word) is ink for at least this many dots in a row, a third of an
# inch, at least RULE_DEPTH darker than the paper (of 255). The row may
# wander by RULE_SLACK dots, since a scan is seldom straight. With the rules
# left in, Tesseract lost a third of the words in the cells of tables; with
# these values it lost 9 of 573, on scans up to 1.5 degrees crooked.
RULE_DOTS = OCR_DPI // 3
RULE_DEPTH = 35
RULE_SLACK = 2

# Tesseract's data for English, one file, eng.traineddata. The install
# downloads it (setup/install_board.sh, TESSDATA_*).
TESSDATA_DIR = Path(__file__).resolve().parents[2] / "models" / "tessdata"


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


def _table(rows: list[list], pairs: bool = False) -> list[str]:
    """The rows of a table, each as a line that can be read without the
    others. The first row names the columns, and every row after it is
    written "Column: value; Column: value".

    With `pairs`, a table of two columns is read as names and what belongs
    to them, "Heat output: 24 kilowatts", its first row like the others. In
    a Word file or a PDF such a table is as often a form ("Policy number",
    "NG-4471") as a list under two column names, and nothing in the cells
    says which; read as pairs, either can be understood. A Markdown table
    and a sheet begin with the names of their columns."""
    rows = [[" ".join((cell or "").split()) for cell in row] for row in rows]
    rows = [row for row in rows if any(row)]
    if pairs and rows and max(len(row) for row in rows) == 2:
        return [": ".join(cell for cell in row if cell) for row in rows]
    return ["; ".join(f"{column}: {cell}" if column else cell
                      for column, cell in zip(rows[0] + [""] * len(cells), cells) if cell)
            for cells in rows[1:]]


def _is_heading(line: str) -> bool:
    """Where a heading cannot be told by its type (a text file, a page read
    from a picture): a line on its own, short, without a full stop."""
    return len(line) <= HEADING_CHARS and line[-1] not in ".,;:?!"


# ── Text and Markdown ────────────────────────────────────────────────────────

_MD_HEADING = re.compile(r"#{1,6}\s+(.*?)\s*#*$")
_LIST_ITEM = re.compile(r"\s*(?:[-*+•]|\d+[.)])\s+\S")
_TABLE_RULE = re.compile(r"[\s|:-]+")


def _read_text(path: Path) -> list[tuple[str, str]]:
    markdown = path.suffix.lower() == ".md"
    blocks: list[tuple[str, str]] = []
    heading = ""
    for paragraph in re.split(r"\n\s*\n", path.read_text(encoding="utf-8-sig", errors="replace")):
        lines = [line.rstrip() for line in paragraph.splitlines() if line.strip()]
        if not markdown and len(lines) == 1 and _is_heading(lines[0].strip()) and not _LIST_ITEM.match(lines[0]):
            heading = lines[0].strip()
            continue
        text: list[str] = []            # the lines of the paragraph or list item being read
        table: list[list[str]] = []     # the rows of the table being read

        def end() -> None:
            if text:
                blocks.append((heading, "\n".join(text)))
                text.clear()
            blocks.extend((heading, row) for row in _table(table))
            table.clear()

        for line in lines:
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
    return blocks


# ── PDF ──────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class _Block:
    """A block of text on a PDF page."""
    margin: bool        # in the top or bottom margin of its page
    size: float         # of its largest type
    bold: bool
    text: str
    picture: bool       # read from a picture of the page: the size of the type is a guess there, and nothing is bold
    short: bool         # one line that ends well before the right-hand edge of the page's text


def _read_pdf(path: Path) -> list[tuple[str, str]]:
    import pymupdf
    pymupdf.no_recommend_layout()       # or it prints an advertisement for another package

    # these flags: no pictures, and joined letters ("ﬁ") as the letters they are
    flags = pymupdf.TEXT_MEDIABOX_CLIP
    # In the order of the document: a _Block for each block of text, and
    # (number of the page, rows) for each table.
    found: list = []
    # How many characters are set in each size of type, and how many in bold: the tables' too.
    sizes, bold = Counter(), Counter()
    with pymupdf.open(path) as document:
        if document.needs_pass:
            raise Unreadable("it is protected by a password")
        pages = len(document)
        pictures = 0
        for page in document:
            content = page.get_text("dict", flags=flags)["blocks"]
            scan = (bool(page.get_image_info())
                    and sum(len(span["text"]) for block in content for line in block["lines"]
                            for span in line["spans"]) < SCAN_TEXT_CHARS)
            if scan:
                content = _recognised(page, flags)
                pictures += 1
            # A table is cells with lines around them, in more than one row: the first row names the columns.
            tables = [] if scan else [(pymupdf.Rect(table.bbox), table.extract()) for table in page.find_tables().tables
                                      if table.row_count > 1]
            placed: set = set()
            left = min((block["bbox"][0] for block in content), default=0)
            right = max((block["bbox"][2] for block in content), default=0)
            for block in content:
                spans = [span for line in block["lines"] for span in line["spans"] if span["text"].strip()]
                if not spans:
                    continue
                if not scan:
                    for span in spans:
                        sizes[round(span["size"], 1)] += len(span["text"])
                        bold[bool(span["flags"] & pymupdf.TEXT_FONT_BOLD)] += len(span["text"])
                box = pymupdf.Rect(block["bbox"])
                inside = [number for number, (area, _) in enumerate(tables) if area.contains((box.tl + box.br) / 2)]
                if inside:              # the table's own reading of its cells takes the place of the blocks in it
                    if inside[0] not in placed:
                        placed.add(inside[0])
                        found.append((page.number, tables[inside[0]][1]))
                    continue
                text = ""
                for line in block["lines"]:
                    line = " ".join("".join(span["text"] for span in line["spans"]).split())
                    # a word broken at the end of a line ("deduct-", "ible") is whole again
                    if re.search(r"[a-z]-$", text) and line[:1].islower():
                        text = text[:-1] + line
                    else:
                        text = f"{text} {line}".strip()
                found.append(_Block(box.y1 < page.rect.height * PDF_MARGIN or box.y0 > page.rect.height * (1 - PDF_MARGIN),
                                    max(span["size"] for span in spans),
                                    all(span["flags"] & pymupdf.TEXT_FONT_BOLD for span in spans),
                                    text, scan, len(block["lines"]) == 1 and box.x1 < left + (right - left) * HEADING_WIDTH))
    if pictures:
        print(f"[documents] {path.name}: {pictures} of {pages} pages are pictures; their text was read with Tesseract")

    # The type most of the text is set in is the body; larger or bolder is a heading.
    body_size, body_bold = (sizes.most_common(1)[0][0], bold.most_common(1)[0][0]) if sizes else (0, False)

    # What stands in the margin of most pages, page numbers aside, is not the document's text.
    def furniture(text: str) -> str:
        return re.sub(r"\d+", "#", text)

    repeated = Counter(furniture(block.text) for block in found if isinstance(block, _Block) and block.margin)
    pieces: list = []           # (heading, text), and (heading, rows) for a table
    heading = ""
    open_table = None           # (page, rows) of the table just read, while only page furniture has followed it
    for block in found:
        if not isinstance(block, _Block):
            page, rows = block
            # A table at the top of a page goes on from the one at the foot of the page before.
            if open_table and page == open_table[0] + 1 and len(rows[0]) == len(open_table[1][0]):
                open_table[1].extend(rows[1:] if rows[0] == open_table[1][0] else rows)
                open_table = (page, open_table[1])
            else:
                open_table = (page, list(rows))
                pieces.append((heading, open_table[1]))
            continue
        if block.margin and pages > 1 and repeated[furniture(block.text)] > pages / 2:
            continue
        open_table = None
        if block.picture:
            # Read from a picture, a heading is told by its words: one short line that begins as a
            # heading does. A "|" is what Tesseract writes for a ruled line it was left with.
            is_heading = (block.short and _is_heading(block.text) and "|" not in block.text
                          and (block.text[0].isupper() or block.text[0].isdigit()))
        else:
            is_heading = len(block.text) <= 2 * HEADING_CHARS and (block.size > body_size * 1.1 or (block.bold and not body_bold))
        if is_heading:
            heading = block.text
        else:
            pieces.append((heading, block.text.replace("|", " ") if block.picture else block.text))
    return [(heading, text) for heading, piece in pieces
            for text in (_table(piece, pairs=True) if isinstance(piece, list) else [piece])]


def _recognised(page, flags: int) -> list[dict]:
    """The blocks of text on a page that is a picture, as Tesseract reads
    them from the picture without its ruled lines."""
    import numpy
    import pymupdf

    if not (TESSDATA_DIR / "eng.traineddata").exists():
        raise Unreadable("it is a scan, and the text recognition is not installed")
    picture = page.get_pixmap(dpi=OCR_DPI, colorspace=pymupdf.csGRAY)
    grey = numpy.frombuffer(picture.samples, numpy.uint8).reshape(picture.height, picture.width)
    picture = pymupdf.Pixmap(pymupdf.csGRAY, picture.width, picture.height, _without_rules(grey).tobytes(), False)
    # Tesseract answers with a PDF of the picture and the text it read in it. It reads nothing in a grey picture.
    answer = pymupdf.Pixmap(pymupdf.csRGB, picture).pdfocr_tobytes(compress=False, language="eng", tessdata=str(TESSDATA_DIR))
    with pymupdf.open(stream=answer) as read:
        dots = page.rect.width / read[0].rect.width         # the blocks are placed as on the page, not on the picture
        return read[0].get_textpage(flags=flags, matrix=pymupdf.Matrix(dots, dots)).extractDICT()["blocks"]


def _without_rules(grey):
    """The picture of a page (a numpy array of greys, 0 for black) with the
    lines ruled on it painted over in the colour of the paper."""
    import numpy

    paper = numpy.median(grey)
    dark = grey < paper - RULE_DEPTH
    clean = grey.copy()
    for ink, picture in ((dark, clean), (dark.T, clean.T)):     # the rules across the page, then those down it
        near = ink.copy()                                       # ink here, or up to RULE_SLACK dots above or below
        for by in range(1, RULE_SLACK + 1):
            near[by:] |= ink[:-by]
            near[:-by] |= ink[by:]
        picture[_in_a_row(near, RULE_DOTS)] = paper
    return clean


def _in_a_row(ink, dots: int):
    """Where a dot is one of at least `dots` side by side that are all ink."""
    import numpy

    height, width = ink.shape
    if width < dots:
        return numpy.zeros(ink.shape, bool)
    def summed(values):                 # summed(values)[:, n] is the sum of the first n of each row
        return numpy.concatenate([numpy.zeros((height, 1), numpy.int32), numpy.cumsum(values, axis=1, dtype=numpy.int32)], axis=1)
    inked = summed(ink)
    whole = inked[:, dots:] - inked[:, :-dots] == dots      # whole[:, n]: the dots n to n + dots - 1 are all ink
    starts = summed(whole)
    last = numpy.arange(width) + 1
    return starts[:, numpy.minimum(last, width - dots + 1)] - starts[:, numpy.maximum(last - dots, 0)] > 0


# ── Word ─────────────────────────────────────────────────────────────────────

def _read_word(path: Path) -> list[tuple[str, str]]:
    import docx
    from docx.table import Table

    blocks: list[tuple[str, str]] = []
    heading = ""
    for item in docx.Document(str(path)).iter_inner_content():
        if isinstance(item, Table):
            blocks += [(heading, row) for row in _table([[cell.text for cell in row.cells] for row in item.rows], pairs=True)]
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
            blocks += [(sheet.title, row) for row in _table(rows)]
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
