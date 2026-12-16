"""
rag.documents -- Reads a user's file and cuts it into passages.

A passage is the piece of a document that the search finds and the LLM is
given: a few sentences that belong together, with the heading they stand
under. `passages(path)` is all of a file's, in the order of the file.

A passage also says where its words stand in the document (`parts`): the
page, the paragraph on that page and the sentence of that paragraph each
part of it begins with, so that an answer can be traced to the sentence it
rests on (rag/where.py). They are counted from 1, as a reader would count
them: a page as a PDF viewer numbers it (the first page of the file is 1,
whatever is printed on it), a paragraph from the top of its page, each item
of a list and each row of a table as one, with the headings, the running
title and the page number not counted. A file without pages (a text file, a
Word file, a sheet) has no page, and its paragraphs are counted through the
file.

How each kind of file is read:

    .txt    paragraphs are separated by blank lines; a paragraph that is one
            short line without a full stop is a heading
    .md     "#" headings, paragraphs, list items, tables
    .pdf    the text blocks and the tables of each page (PyMuPDF); a block
            in larger or bolder type than the body is a heading; lines
            repeated on the pages (a running title, "Page 3 of 9") are left
            out; a block that is a list is read item by item; a word that
            goes on over the end of a line is one word, with its hyphen
            when it is the word's own ("long-term") and without when the
            page's setting broke the word ("deductible"). A page that
            is a picture (a scan) is read with Tesseract,
            which is inside PyMuPDF, after the lines ruled on the page
            have been taken out of the picture.
    .docx   paragraphs and tables in the order of the document; the
            "Heading" and "Title" styles are headings
    .xlsx   each sheet is a section named after the sheet; its first row
            names the columns
    .html   the text a browser would show (.htm too), read with Python's own
            parser: "h1" to "h6" are headings, and the page's title is the
            heading of what stands before the first of them; a paragraph,
            each item of a list and each row of a table is a paragraph of
            its own. Not read: scripts, styles, what the page hides, its
            menus ("nav") and its foot ("footer"), and on a page that says
            which part is what it is about ("main") everything outside
            that part. Nothing the page names is fetched: not a picture, a
            style, a script or a link.
    a conversation as a messenger exports it, a web page or a text file
            (rag/chats.py says how each is told): message by message, each a
            paragraph that says its day, its time and who wrote it, under
            the month it was written in. What is counted of it as a whole
            (how many messages, whose, from when to when) is facts().

A row of a table is written "Column: value; Column: value", so it can be
read without the row that names the columns. In a PDF a table is one whose
cells have lines around them; columns set apart by space alone are read as
the text they are, in the order of the page. So is a table on a page that
is a picture: each of its rows is a line of text, without the names of the
columns.

Nothing here knows the app; the ingest (rag/ingest.py) runs it.
"""

from __future__ import annotations

import bisect
import codecs
import datetime
import re
from collections import Counter
from dataclasses import dataclass, field, replace as _replace
from html.parser import HTMLParser
from pathlib import Path

from rag import chats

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
    # Where the text stands in the document: for each paragraph in it, or
    # part of a paragraph, (where in `text` it begins, the page, the
    # paragraph on that page, the sentence of that paragraph it begins
    # with), counted as the top of this file says. Two passages with the
    # same heading and text are the same passage.
    parts: tuple = field(default=(), compare=False)


def passages(path: Path, page_read=None) -> list[Passage]:
    """The passages of the file at `path`. Raises Unreadable if nothing can
    be made of it.

    `page_read(read, pages, scan)` is called after each page of a file that
    is read a page at a time (a PDF): how many pages are read, of how many,
    and whether this one was a picture whose text Tesseract read, which
    takes seconds where another page takes a fraction of one. It is for
    whoever says how far the reading is (rag/ingest.py), and what it raises
    is not the file's fault."""
    read = _READERS.get(path.suffix.lower())
    if read is None:
        raise Unreadable(f"{path.suffix or 'a file without an extension'} is not a kind of file that is read")
    try:
        blocks = read(path, page_read) if page_read is not None and read in _READ_BY_THE_PAGE else read(path)
    except Unreadable:
        raise
    except Exception as error:      # a damaged file: each library has its own errors
        raise Unreadable(f"it is damaged, or is not a {path.suffix.lower()} file") from error
    # A reader gives (heading, text) for each paragraph, and the page after them if the file has pages.
    paragraphs, on_page = [], Counter()
    for heading, text, *page in blocks:
        heading, text, page = _clean(heading), _clean(text), page[0] if page else None
        if any(character.isalnum() for character in text):
            on_page[page] += 1
            paragraphs.append((heading, text, page, on_page[page]))
    cut = _cut(paragraphs)
    if not cut:
        raise Unreadable("there is no text in it")
    return cut


def _clean(text: str) -> str:
    """`text` with one space wherever it has several or a no-break one, and
    none at the ends of a line. The row of dots that leads from a line of a
    table of contents to its page number is three: a contents page of a
    dozen lines was 1,700 characters of dots, in three passages."""
    return "\n".join(" ".join(_DOTS.sub(" ... ", line).split()) for line in text.strip().splitlines())


_DOTS = re.compile(r"\s*\.{4,}\s*")

# A later piece of a paragraph that was cut begins with the paragraph's first
# sentence, this much of it at the most: "Previously, he co-founded ..." says
# whom it is about neither to the search nor to the model.
LEAD_CHARS = 120


def _cut(paragraphs: list[tuple]) -> list[Passage]:
    """Paragraphs, each (heading, text, page, its number on the page), as
    passages: neighbours under one heading together, up to PASSAGE_CHARS."""
    cut: list[Passage] = []
    heading, texts, parts, size = "", [], [], 0

    def end() -> None:
        if texts:
            cut.append(Passage(heading, "\n".join(texts), tuple(parts)))

    for block_heading, text, page, number in paragraphs:
        lead = _lead(text)
        for piece, sentence in _pieces(text, PASSAGE_CHARS - len(lead) - 1 if lead else PASSAGE_CHARS):
            if texts and (block_heading != heading or size + len(piece) + 1 > PASSAGE_CHARS):
                end()
                texts, parts, size = [], [], 0
            heading = block_heading
            if lead and not texts and sentence > 1:
                # a part of its own, so that the sentence is known for the paragraph's first
                parts.append((size, page, number, 1))
                texts.append(lead)
                size += len(lead) + 1
            parts.append((size, page, number, sentence))
            texts.append(piece)
            size += len(piece) + 1
    end()
    return cut


def _lead(text: str) -> str:
    """What the later pieces of the paragraph `text` begin with: its first
    sentence, cut between words if it is long. "" for a paragraph that fits
    a passage, or is one sentence."""
    most = min(LEAD_CHARS, PASSAGE_CHARS // 4)
    if most <= 0 or len(text) <= PASSAGE_CHARS or len(_sentence_starts(text)) < 2:
        return ""
    first = sentences(text)[0]
    if len(first) <= most:
        return first
    return first[:max(first.rfind(" ", 0, most - 4), 0)].rstrip(" ,;:") + " ..."


def _pieces(text: str, most: int = 0) -> list[tuple[str, int]]:
    """`text` whole if it fits a passage; otherwise in pieces of `most`
    characters at the most (PASSAGE_CHARS if not given), cut after sentences and
    at the ends of lines; a sentence that alone is too long is cut after a
    ";", and failing that between words. With each piece, the number of the
    sentence of `text` it begins with (or begins inside).

    "After a sentence" is where sentences() says one ends. Until 12
    December it was after any full stop, and "he co-founded Tallyco, the
    first U.S. exchange of its kind" was cut
    after "U.S.", half in one passage and half in the next."""
    if len(text) <= PASSAGE_CHARS:
        return [(text, 1)]
    most = most or PASSAGE_CHARS
    begin = _sentence_starts(text)
    cuts = sorted({*begin, *(line.end() for line in re.finditer(r"\n", text))})
    fragments: list[tuple[int, str]] = []               # (where in `text` it begins, its words)
    for start, end in zip(cuts, [*cuts[1:], len(text)]):
        if end - start > most:
            inside = [start, *(start + gap.end() for gap in re.finditer(r"(?<=;)\s+", text[start:end]))]
            fragments += [(at, text[at:until]) for at, until in zip(inside, [*inside[1:], end])]
        else:
            fragments.append((start, text[start:end]))

    pieces: list[tuple[str, int]] = []
    piece, began = "", 0                # the piece being made, and where in `text` it began

    def end_piece() -> None:
        nonlocal piece
        if piece:
            pieces.append((piece, bisect.bisect_right(begin, began)))
        piece = ""

    for start, sentence in fragments:
        start, sentence = start + len(sentence) - len(sentence.lstrip()), sentence.strip()
        while len(sentence) > most:
            cut = sentence.rfind(" ", 0, most)
            cut = cut if cut > 0 else most
            end_piece()
            piece, began = sentence[:cut], start
            end_piece()
            rest = sentence[cut:].strip()
            start, sentence = start + len(sentence) - len(rest), rest
        if piece and len(piece) + len(sentence) + 1 > most:
            end_piece()
        if not piece:
            began = start
        piece = f"{piece} {sentence}".strip()
    end_piece()
    return pieces


# What may stand between the full stop that ends a sentence and the space
# after it, and what the next sentence may begin with besides a capital
# letter or a figure: quotation marks, brackets, a list's mark, "$".
_SENTENCE_END = re.compile(r"[.!?]+[\"'”’)\]]*\s+(?=[A-Z0-9\"'“‘(\[$●•○◦▪■])")
# A full stop after one of these does not end a sentence: a single letter
# ("U.S. Securities", "J. Smith"), a title or the short form of a word, and
# a number that stands alone, which numbers a heading or an item ("1. Scope").
_NO_END = re.compile(r"(?:\b[A-Za-z]|\b(?:Mr|Mrs|Ms|Dr|Prof|Inc|Ltd|Corp|Co|vs|St|No|Jr|Sr|e\.g|i\.e)|(?:^|\s)\(?\d{1,3})$")


def _sentence_starts(text: str) -> list[int]:
    """Where in `text` each of its sentences begins."""
    starts = [0]
    for end in _SENTENCE_END.finditer(text):
        if text[end.start()] == "." and not text.startswith("..", end.start()) and _NO_END.search(text[:end.start()]):
            continue
        starts.append(end.end())
    return starts


def sentences(text: str) -> list[str]:
    """The sentences of `text`, in order. A text that ends in none (the
    item of a list, the row of a table) is one."""
    starts = _sentence_starts(text)
    return [text[start:end].strip() for start, end in zip(starts, [*starts[1:], len(text)])]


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
    whole = path.read_text(encoding="utf-8-sig", errors="replace")
    conversation = None if markdown else chats.of_a_text(whole)
    if conversation:
        return chats.blocks(conversation[0])
    blocks: list[tuple[str, str]] = []
    heading = ""
    for paragraph in re.split(r"\n\s*\n", whole):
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
    page: int           # the page it is on, the first of the file being 1
    picture: bool       # read from a picture of the page: the size of the type is a guess there, and nothing is bold
    short: bool         # one line that ends well before the right-hand edge of the page's text


# What an item of a list begins with in a PDF. PyMuPDF gives a whole list as
# one block of text, and so do some programs that write PDFs.
_PDF_LIST_MARK = "●•○◦▪■"


def _read_pdf(path: Path, page_read=None) -> list[tuple[str, str, int]]:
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
                        found.append((page.number + 1, tables[inside[0]][1]))
                    continue
                texts = [""]            # the block's text; each item of a list on its own
                for line in block["lines"]:
                    line = " ".join("".join(span["text"] for span in line["spans"]).split())
                    # a word that goes on over the end of a line ("deduct-", "ible"; "long-", "term") is one
                    # word again; whether its hyphen is its own is told when the whole document is read
                    if re.search(r"[^\W_]-$", texts[-1]) and line[:1].isalnum():
                        texts[-1] = texts[-1][:-1] + _LINE_END + line
                    elif line[:1] in _PDF_LIST_MARK and line[:1] and texts[-1].strip(_PDF_LIST_MARK + " "):
                        texts.append(line)
                    else:
                        texts[-1] = f"{texts[-1]} {line}".strip()
                found += [_Block(box.y1 < page.rect.height * PDF_MARGIN or box.y0 > page.rect.height * (1 - PDF_MARGIN),
                                 max(span["size"] for span in spans),
                                 all(span["flags"] & pymupdf.TEXT_FONT_BOLD for span in spans),
                                 text, page.number + 1, scan,
                                 len(block["lines"]) == 1 and box.x1 < left + (right - left) * HEADING_WIDTH)
                          for text in texts]
            if page_read is not None:
                try:
                    page_read(page.number + 1, pages, scan)
                except Exception:       # how far it is could not be said: the page is read all the same
                    pass
    if pictures:
        print(f"[documents] {path.name}: {pictures} of {pages} pages are pictures; their text was read with Tesseract")
    found = _with_the_hyphens_told(found)

    # The type most of the text is set in is the body; larger or bolder is a heading.
    body_size, body_bold = (sizes.most_common(1)[0][0], bold.most_common(1)[0][0]) if sizes else (0, False)

    # What stands in the margin of most pages, page numbers aside, is not the document's text.
    def furniture(text: str) -> str:
        return re.sub(r"\d+", "#", text)

    repeated = Counter(furniture(block.text) for block in found if isinstance(block, _Block) and block.margin)
    pieces: list = []           # (heading, text, page), and (heading, rows, page) for a table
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
                pieces.append((heading, open_table[1], page))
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
            pieces.append((heading, block.text.replace("|", " ") if block.picture else block.text, block.page))
    return [(heading, text, page) for heading, piece, page in pieces
            for text in (_table(piece, pairs=True) if isinstance(piece, list) else [piece])]


# Stands where a line ended in a hyphen, until _with_the_hyphens_told() has said whether the hyphen is the word's own.
_LINE_END = "\x00"
# This many hyphens at line ends that are a word's own, and none that is not, and a document's others are taken for it too.
HYPHENS_TELL = 3


def _with_the_hyphens_told(found: list) -> list:
    """The blocks of a PDF, with each hyphen at the end of a line kept or
    taken out.

    A line ends in a hyphen for two reasons: the word has one ("long-",
    "term"), or the program that set the page broke a word that did not
    fit ("deduct-", "ible"). Until 14 December a small letter either side
    was always taken for the second, and anything else was left with a
    space after the hyphen. A paper of 29 pages has 21 lines that end so,
    every one of them a word's own hyphen, and it was read as "longterm",
    "decisionmaking", "datadriven", "Co- Founder" and "AI- driven".

    The document itself says which: the words it has elsewhere, where no
    line ends.

    - A capital or a number either side of it ("Co-", "Founder"; "AI-",
      "driven"), or a hyphen earlier in the same word ("pay-as-you-",
      "go"): the word's own.
    - The two halves written as one word elsewhere: a broken word.
    - The two halves written with the hyphen elsewhere, or each a word
      of the document by itself: the word's own.
    - Otherwise as most of the document's others: the word's own when
      HYPHENS_TELL or more were told so and none was told broken ("know-",
      "how" in a document that never breaks a word), and a broken word in
      any other document, as before.
    """
    texts = [block.text for block in found if isinstance(block, _Block)]
    if not any(_LINE_END in text for text in texts):
        return found
    elsewhere = " ".join(re.sub(rf"[^\W_]+{_LINE_END}[^\W_]+", " ", text) for text in texts).lower()
    words = Counter(re.findall(r"[^\W\d_]+", elsewhere))
    hyphened = Counter(re.findall(r"[^\W\d_]+-[^\W\d_]+", elsewhere))
    told: dict = {}                     # (the half before, the half after) -> the hyphen is the word's own; None: not told
    for text in texts:
        for before, after in re.findall(rf"([^\s{_LINE_END}]+){_LINE_END}([^\W_]+)", text):
            first, second = re.findall(r"[^\W_]+$", before)[0], after
            if (first, second) in told:
                continue
            if not (first[-1].islower() and second[0].islower()) or "-" in before:
                told[first, second] = True
            elif words[(first + second).lower()]:
                told[first, second] = False
            elif hyphened[f"{first}-{second}".lower()] or (words[first.lower()] and words[second.lower()]):
                told[first, second] = True
            else:
                told[first, second] = None
    by_the_document = [own for (first, second), own in told.items() if own is not None and first[-1].islower() and second[0].islower()]
    others = len(by_the_document) >= HYPHENS_TELL and all(by_the_document)

    def joined(match) -> str:
        own = told.get((re.findall(r"[^\W_]+$", match.group(1))[0], match.group(2)))
        return match.group(1) + ("-" if (others if own is None else own) else "") + match.group(2)

    return [block if not isinstance(block, _Block) or _LINE_END not in block.text else
            _replace(block, text=re.sub(rf"([^\s{_LINE_END}]+){_LINE_END}([^\W_]+)", joined, block.text))
            for block in found]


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


# ── HTML ─────────────────────────────────────────────────────────────────────

# What a browser shows nothing of, and what is not the page's own text: its menus, its foot, what is
# typed into or pressed. A form is read: some pages are one form from top to bottom.
_HTML_NOT_READ = {"script", "style", "noscript", "template", "head", "nav", "footer", "button", "select", "textarea",
                  "svg", "math", "canvas", "iframe", "object", "embed", "audio", "video", "map", "dialog"}
_HTML_ROLES_NOT_READ = {"navigation", "contentinfo", "search", "dialog", "alertdialog", "menu", "menubar"}
_HTML_HIDDEN = re.compile(r"(?:^|;)\s*(?:display\s*:\s*none|visibility\s*:\s*hidden)\b", re.IGNORECASE)
# Elements that have no end: nothing is in them.
_HTML_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}
# Where a paragraph ends and another begins.
_HTML_BLOCKS = {"address", "article", "aside", "blockquote", "body", "caption", "center", "dd", "details", "dialog",
                "div", "dl", "dt", "fieldset", "figcaption", "figure", "footer", "form", "header", "html", "li", "main",
                "nav", "ol", "p", "pre", "section", "summary", "table", "tbody", "td", "tfoot", "th", "thead", "tr", "ul"}
_HTML_HEADINGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
_HTML_LISTS = {"ul", "ol", "menu"}
# An element whose end is often left out ("<li>one<li>two", "<td>a<td>b"): what its beginning ends ...
_HTML_ENDS = {"li": {"li"}, "dt": {"dt", "dd"}, "dd": {"dt", "dd"}, "tr": {"tr", "td", "th"}, "td": {"td", "th"},
              "th": {"td", "th"}, "thead": {"tr", "td", "th"}, "tbody": {"tr", "td", "th", "thead", "tbody"},
              "tfoot": {"tr", "td", "th", "thead", "tbody"}}
# ... and what keeps it from ending something further out: an item of a list in an item ends no item of the outer list.
_HTML_HOLDS = {"li": _HTML_LISTS, "dt": {"dl"}, "dd": {"dl"}, "tr": {"table"}, "td": {"table"}, "th": {"table"},
               "thead": {"table"}, "tbody": {"table"}, "tfoot": {"table"}}
# The character set a file says it has, in its first lines.
_HTML_CHARSET = re.compile(rb"""<meta[^>]*?charset\s*=\s*["']?\s*([A-Za-z0-9_.:-]+)""", re.IGNORECASE)
_HTML_BOMS = ((codecs.BOM_UTF8, "utf-8-sig"), (codecs.BOM_UTF16_LE, "utf-16"), (codecs.BOM_UTF16_BE, "utf-16"))


class _Table:
    """A table being read: its rows, each a list of cells, each the paragraphs in that cell."""

    def __init__(self, heading: str, sets_out: bool):
        self.heading, self.sets_out = heading, sets_out
        self.rows: list[list[list[tuple[str, str]]]] = []
        self.loose: list[tuple[str, str]] = []      # what stands in it outside a cell: its caption
        self.first_row: set[str] = set()            # "th", "td": what the cells of its first row are

    def blocks(self) -> list[tuple[str, str]]:
        """The table as paragraphs. One that sets a page out (it says so, has a table in a cell, or has
        one column or one row: an e-mail's and an old page's) is the paragraphs in its cells, in their
        order. Any other is read as a Word file's: a row is "Column: value; Column: value", and two
        columns are pairs unless the page says that the first row names them (its cells are "th")."""
        if self.sets_out or len(self.rows) < 2 or max(len(row) for row in self.rows) < 2:
            return self.loose + [block for row in self.rows for cell in row for block in cell]
        rows = [[" ".join(text for _heading, text in cell) for cell in row] for row in self.rows]
        return self.loose + [(self.heading, row) for row in _table(rows, pairs=self.first_row != {"th"})]


class _Page(HTMLParser):
    """The paragraphs of a page, each (heading, text), in `blocks`. Python's own parser gives the
    beginnings and ends as they are written, so the ends that pages leave out are worked out here."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.blocks: list[tuple[str, str]] = []
        self._about: list[bool] = []    # of each of them: whether it stands in what the page is about ("main")
        self._title = ""                # the page's title: the heading of what stands before the first heading
        self._heading = None            # the heading read last; None before the first
        self._open: list[tuple[str, bool, bool]] = []   # the elements that are open; whether each is read, and is in "main"
        self._text: list[str] = []      # the paragraph being read, or the title, or a heading
        self._in_title = False
        self._tables: list[_Table] = []
        self._numbers: list = []        # of each list that is open: the number of its next item, or None

    def _read(self) -> bool:
        return not self._open or self._open[-1][1]

    def _in(self, names) -> bool:
        return any(element[0] in names for element in self._open)

    def _under(self) -> str:
        return self._title if self._heading is None else self._heading

    def _put(self, block: tuple[str, str]) -> None:
        """A paragraph has been read: it goes to the cell it stands in, or to the page."""
        table = self._tables[-1] if self._tables else None
        if table is None:
            self.blocks.append(block)
            self._about.append(bool(self._open) and self._open[-1][2])
        elif table.rows and table.rows[-1]:
            table.rows[-1][-1].append(block)
        else:
            table.loose.append(block)

    def _end_paragraph(self) -> None:
        if self._in(_HTML_HEADINGS):
            return                      # "<h2><div>Contacts</div></h2>" is one heading
        text, self._text = "".join(self._text), []
        if text.strip():
            self._put((self._under(), text))

    def handle_starttag(self, tag, attrs):
        about = {name: (value or "").strip().lower() for name, value in attrs}
        if tag in _HTML_ENDS:
            ends = None                 # the outermost of what this ends, inside what holds it
            for at in range(len(self._open) - 1, -1, -1):
                if self._open[at][0] in _HTML_HOLDS[tag]:
                    break
                if self._open[at][0] in _HTML_ENDS[tag]:
                    ends = at
            if ends is not None:
                self._close(ends)
        elif tag in _HTML_BLOCKS | _HTML_HEADINGS and self._in({"p"}):
            self._close(max(at for at, element in enumerate(self._open) if element[0] == "p"))
        read = (self._read() and tag not in _HTML_NOT_READ and "hidden" not in about
                and about.get("aria-hidden") != "true" and about.get("role") not in _HTML_ROLES_NOT_READ
                and not _HTML_HIDDEN.search(about.get("style", "")))
        if tag == "title" and not self._in(_HTML_NOT_READ - {"head"}):      # (a drawing has titles of its own)
            self._in_title, self._text = True, []
        elif tag == "br" and read:
            self._text.append("\n")
        elif tag in _HTML_BLOCKS | _HTML_HEADINGS | {"hr"} and self._read():
            self._end_paragraph()       # also where what follows is not read: it stands between two paragraphs
        if tag in _HTML_VOID:
            return
        self._open.append((tag, read, tag == "main" or about.get("role") == "main" or (bool(self._open) and self._open[-1][2])))
        if not read:
            return
        if tag == "table":
            if self._tables:
                self._tables[-1].sets_out = True
            self._tables.append(_Table(self._under(), about.get("role") in ("presentation", "none")))
        elif tag == "tr" and self._tables:
            self._tables[-1].rows.append([])
        elif tag in ("td", "th") and self._tables:
            if not self._tables[-1].rows:
                self._tables[-1].rows.append([])
            self._tables[-1].rows[-1].append([])
            if len(self._tables[-1].rows) == 1:
                self._tables[-1].first_row.add(tag)
        elif tag in _HTML_LISTS:
            start = about.get("start", "")
            self._numbers.append((int(start) if start.lstrip("-").isdigit() else 1) if tag == "ol" else None)
        elif tag == "li" and self._numbers and self._numbers[-1] is not None:
            # its number is what a browser shows, and what "the third step" is asked for by
            value = about.get("value", "")
            number = int(value) if value.lstrip("-").isdigit() else self._numbers[-1]
            self._numbers[-1] = number + 1
            self._text.append(f"{number}. ")

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in _HTML_VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        if tag == "title" and self._in_title:
            self._title = self._title or " ".join("".join(self._text).split())
            self._in_title, self._text = False, []
        for at in range(len(self._open) - 1, -1, -1):
            if self._open[at][0] == tag:
                self._close(at)
                return
            if self._open[at][0] in ("table", "td", "th") and tag not in ("table", "td", "th", "tr", "thead", "tbody", "tfoot"):
                return                  # an end without a beginning in this cell ends nothing outside the cell

    def _close(self, at: int) -> None:
        """The element at `at` of those that are open ends, and with it those in it."""
        while len(self._open) > at:
            tag, read, _main = self._open[-1]
            if read and tag in _HTML_HEADINGS and sum(element[0] in _HTML_HEADINGS for element in self._open) == 1:
                # (the mark a page puts after a heading for linking to it is not the heading's)
                heading, self._text = " ".join("".join(self._text).split()).rstrip(" ¶#"), []
                self._heading = heading or self._heading
            elif read and tag in _HTML_BLOCKS:
                self._end_paragraph()
            self._open.pop()
            if not read:
                continue
            if tag == "table" and self._tables:
                for block in self._tables.pop().blocks():
                    self._put(block)
            elif tag in _HTML_LISTS and self._numbers:
                self._numbers.pop()

    def handle_data(self, data):
        if self._in_title or self._read():
            self._text.append(data if self._in({"pre"}) else re.sub(r"\s+", " ", data))

    def close(self):
        super().close()
        self._close(0)
        self._end_paragraph()
        if any(self._about):            # the page says what it is about: its menus, notices and margins are not that
            self.blocks = [block for block, about in zip(self.blocks, self._about) if about]


def _html_text(data: bytes) -> str:
    """The file's bytes as text: by its byte order mark, by the character set it names in its first lines,
    as UTF-8 if it is that, and else as Windows-1252, which is what a file that says nothing mostly is."""
    for mark, name in _HTML_BOMS:
        if data.startswith(mark):
            return data.decode(name, errors="replace")
    said = _HTML_CHARSET.search(data[:4096])
    if said:
        try:
            return data.decode(codecs.lookup(said.group(1).decode("ascii")).name, errors="replace")
        except LookupError:
            pass
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def _read_html(path: Path) -> list[tuple[str, str]]:
    data = path.read_bytes()
    text = _html_text(data)
    if "\x00" in text:
        raise ValueError("it has bytes no page has")        # a picture or a program under a page's name
    conversation = chats.of_a_page(text)
    if conversation:
        return chats.blocks(conversation[0])
    page = _Page()
    page.feed(text)
    page.close()
    return page.blocks


_READERS = {".txt": _read_text, ".md": _read_text, ".pdf": _read_pdf, ".docx": _read_word, ".xlsx": _read_workbook,
            ".html": _read_html, ".htm": _read_html}

# The readers that say when each page is read (passages(), `page_read`).
_READ_BY_THE_PAGE = {_read_pdf}


def by_the_page(path: Path) -> bool:
    """Whether the file at `path` is of a kind that is read a page at a time,
    so that passages() can say when each page is read."""
    return _READERS.get(Path(path).suffix.lower()) in _READ_BY_THE_PAGE


def facts(path: Path) -> dict:
    """What the code counts of the file at `path` as a whole, for a question about the whole of it:
    of a conversation, how many messages, who wrote how many and from when to when (rag/chats.py).
    {} for any other file, and for one that cannot be read."""
    kind = Path(path).suffix.lower()
    try:
        if kind in (".html", ".htm"):
            conversation = chats.of_a_page(_html_text(Path(path).read_bytes()))
        elif kind == ".txt":
            conversation = chats.of_a_text(Path(path).read_text(encoding="utf-8-sig", errors="replace"))
        else:
            return {}
    except OSError:
        return {}
    return chats.facts(*conversation) if conversation else {}


# The kinds of file that are read. The upload page takes the same ones; a
# test keeps the two in step.
FILE_TYPES = tuple(_READERS)
