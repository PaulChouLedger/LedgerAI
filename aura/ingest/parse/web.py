"""
ingest.parse.web -- A web page (.html, .htm): the text a browser would show.

Read with Python's own parser. "h1" to "h6" are headings, and the page's
title is the heading of what stands before the first of them; a paragraph,
each item of a list and each row of a table is a block of its own. Not
read: scripts, styles, what the page hides, its menus ("nav") and its foot
("footer"), and on a page that says which part is what it is about ("main")
everything outside that part.

Nothing the page names is fetched or run: not a picture, a style, a script
or a link.

A page that is a conversation as a messenger exports it is read as one,
message by message (parse/chat.py, parse/chat_page.py).
"""

from __future__ import annotations

import codecs
import re
from html.parser import HTMLParser
from pathlib import Path

from ingest.parse import chat, chat_page, tables
from ingest.records import PARAGRAPH, ROW, Block, Parsed

# What a browser shows nothing of, and what is not the page's own text: its menus, its foot, what is
# typed into or pressed. A form is read: some pages are one form from top to bottom.
_NOT_READ = {"script", "style", "noscript", "template", "head", "nav", "footer", "button", "select", "textarea",
             "svg", "math", "canvas", "iframe", "object", "embed", "audio", "video", "map", "dialog"}
_ROLES_NOT_READ = {"navigation", "contentinfo", "search", "dialog", "alertdialog", "menu", "menubar"}
_HIDDEN = re.compile(r"(?:^|;)\s*(?:display\s*:\s*none|visibility\s*:\s*hidden)\b", re.IGNORECASE)
# Elements that have no end: nothing is in them.
_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}
# Where a paragraph ends and another begins.
_BLOCKS = {"address", "article", "aside", "blockquote", "body", "caption", "center", "dd", "details", "dialog",
           "div", "dl", "dt", "fieldset", "figcaption", "figure", "footer", "form", "header", "html", "li", "main",
           "nav", "ol", "p", "pre", "section", "summary", "table", "tbody", "td", "tfoot", "th", "thead", "tr", "ul"}
_HEADINGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
_LISTS = {"ul", "ol", "menu"}
_OF_A_TABLE = ("table", "td", "th", "tr", "thead", "tbody", "tfoot")
# An element whose end is often left out ("<li>one<li>two", "<td>a<td>b"): what its beginning ends ...
_ENDS = {"li": {"li"}, "dt": {"dt", "dd"}, "dd": {"dt", "dd"}, "tr": {"tr", "td", "th"}, "td": {"td", "th"},
         "th": {"td", "th"}, "thead": {"tr", "td", "th"}, "tbody": {"tr", "td", "th", "thead", "tbody"},
         "tfoot": {"tr", "td", "th", "thead", "tbody"}}
# ... and what keeps it from ending something further out: an item of a list in an item ends no item of the outer list.
_HOLDS = {"li": _LISTS, "dt": {"dl"}, "dd": {"dl"}, "tr": {"table"}, "td": {"table"}, "th": {"table"},
          "thead": {"table"}, "tbody": {"table"}, "tfoot": {"table"}}
# The character set a file says it has, in its first lines.
_CHARSET = re.compile(rb"""<meta[^>]*?charset\s*=\s*["']?\s*([A-Za-z0-9_.:-]+)""", re.IGNORECASE)
_BOMS = ((codecs.BOM_UTF8, "utf-8-sig"), (codecs.BOM_UTF16_LE, "utf-16"), (codecs.BOM_UTF16_BE, "utf-16"))


def text_of(data: bytes) -> str:
    """The file's bytes as text: by its byte order mark, by the character set it names in its first lines,
    as UTF-8 if it is that, and else as Windows-1252, which is what a file that says nothing mostly is."""
    for mark, name in _BOMS:
        if data.startswith(mark):
            return data.decode(name, errors="replace")
    said = _CHARSET.search(data[:4096])
    if said:
        try:
            return data.decode(codecs.lookup(said.group(1).decode("ascii")).name, errors="replace")
        except LookupError:
            pass
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def read(path: Path) -> Parsed:
    text = text_of(path.read_bytes())
    if "\x00" in text:
        raise ValueError("it has bytes no page has")        # a picture or a program under a page's name
    conversation = chat_page.of_a_page(text)
    if conversation:
        return chat.parsed(*conversation)
    page = _Page()
    page.feed(text)
    page.close()
    return Parsed(page.blocks)


class _Table:
    """A table being read: its rows, each a list of cells, each the blocks in that cell."""

    def __init__(self, heading: str, sets_out: bool):
        self.heading, self.sets_out = heading, sets_out
        self.rows: list[list[list[Block]]] = []
        self.loose: list[Block] = []                # what stands in it outside a cell: its caption
        self.first_row: set[str] = set()            # "th", "td": what the cells of its first row are

    def blocks(self) -> list[Block]:
        """The table as blocks. One that sets a page out (it says so, has a table in a cell, or has
        one column or one row: an e-mail's and an old page's) is the paragraphs in its cells, in their
        order. Any other is read as a Word file's: a row is "Column: value; Column: value", and two
        columns are pairs unless the page says that the first row names them (its cells are "th")."""
        if self.sets_out or len(self.rows) < 2 or max(len(row) for row in self.rows) < 2:
            return self.loose + [block for row in self.rows for cell in row for block in cell]
        rows = [[" ".join(block.text for block in cell) for cell in row] for row in self.rows]
        return self.loose + [Block(row, self.heading, kind=ROW) for row in tables.lines(rows, pairs=self.first_row != {"th"})]


class _Page(HTMLParser):
    """The blocks of a page, in `blocks`. Python's own parser gives the beginnings and ends as they
    are written, so the ends that pages leave out are worked out here."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.blocks: list[Block] = []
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

    def _put(self, block: Block) -> None:
        """A block has been read: it goes to the cell it stands in, or to the page."""
        table = self._tables[-1] if self._tables else None
        if table is None:
            self.blocks.append(block)
            self._about.append(bool(self._open) and self._open[-1][2])
        elif table.rows and table.rows[-1]:
            table.rows[-1][-1].append(block)
        else:
            table.loose.append(block)

    def _end_paragraph(self) -> None:
        if self._in(_HEADINGS):
            return                      # "<h2><div>Contacts</div></h2>" is one heading
        text, self._text = "".join(self._text), []
        if text.strip():
            self._put(Block(text, self._under(), kind=PARAGRAPH))

    def handle_starttag(self, tag, attrs):
        about = {name: (value or "").strip().lower() for name, value in attrs}
        self._end_what_this_ends(tag)
        read = (self._read() and tag not in _NOT_READ and "hidden" not in about
                and about.get("aria-hidden") != "true" and about.get("role") not in _ROLES_NOT_READ
                and not _HIDDEN.search(about.get("style", "")))
        if tag == "title" and not self._in(_NOT_READ - {"head"}):      # (a drawing has titles of its own)
            self._in_title, self._text = True, []
        elif tag == "br" and read:
            self._text.append("\n")
        elif tag in _BLOCKS | _HEADINGS | {"hr"} and self._read():
            self._end_paragraph()       # also where what follows is not read: it stands between two paragraphs
        if tag in _VOID:
            return
        self._open.append((tag, read, tag == "main" or about.get("role") == "main" or (bool(self._open) and self._open[-1][2])))
        if read:
            self._begin(tag, about)

    def _end_what_this_ends(self, tag: str) -> None:
        """The beginning of `tag` ends what was left open before it: an item the item before it, a
        block the paragraph it stands after."""
        if tag in _ENDS:
            ends = None                 # the outermost of what this ends, inside what holds it
            for at in range(len(self._open) - 1, -1, -1):
                if self._open[at][0] in _HOLDS[tag]:
                    break
                if self._open[at][0] in _ENDS[tag]:
                    ends = at
            if ends is not None:
                self._close(ends)
        elif tag in _BLOCKS | _HEADINGS and self._in({"p"}):
            self._close(max(at for at, element in enumerate(self._open) if element[0] == "p"))

    def _begin(self, tag: str, about: dict) -> None:
        """An element that is read begins: a table, a row, a cell, a list, a numbered item."""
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
        elif tag in _LISTS:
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
        if tag not in _VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        if tag == "title" and self._in_title:
            self._title = self._title or " ".join("".join(self._text).split())
            self._in_title, self._text = False, []
        for at in range(len(self._open) - 1, -1, -1):
            if self._open[at][0] == tag:
                self._close(at)
                return
            if self._open[at][0] in ("table", "td", "th") and tag not in _OF_A_TABLE:
                return                  # an end without a beginning in this cell ends nothing outside the cell

    def _close(self, at: int) -> None:
        """The element at `at` of those that are open ends, and with it those in it."""
        while len(self._open) > at:
            tag, read, _main = self._open[-1]
            if read and tag in _HEADINGS and sum(element[0] in _HEADINGS for element in self._open) == 1:
                # (the mark a page puts after a heading for linking to it is not the heading's)
                heading, self._text = " ".join("".join(self._text).split()).rstrip(" ¶#"), []
                self._heading = heading or self._heading
            elif read and tag in _BLOCKS:
                self._end_paragraph()
            self._open.pop()
            if not read:
                continue
            if tag == "table" and self._tables:
                for block in self._tables.pop().blocks():
                    self._put(block)
            elif tag in _LISTS and self._numbers:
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
