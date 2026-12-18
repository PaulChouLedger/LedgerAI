"""
ingest.parse -- A file read into blocks: what a reader would call its paragraphs, in its order.

    parsed = parse.read(path)           # .blocks, each with its heading and its page; .counted

A reader for each kind of file: text and Markdown (text.py), PDF (pdf.py),
Word (word.py), a workbook (sheet.py), a web page (web.py), and a
conversation as a messenger exports it, which is a text or a page (chat.py).
Nothing here cuts passages (chunk.py does) or knows the database.
"""

from __future__ import annotations

from pathlib import Path

from ingest.parse import pdf, sheet, text, web, word
from ingest.records import Parsed, Unreadable

_READERS = {".txt": text.read, ".md": text.read, ".pdf": pdf.read, ".docx": word.read, ".xlsx": sheet.read,
            ".html": web.read, ".htm": web.read}

# The kinds of file that are read. The upload page takes the same ones.
FILE_TYPES = tuple(_READERS)

# The kinds that are read a page at a time, and say when each page is read.
_BY_THE_PAGE = {".pdf"}


def by_the_page(path: Path) -> bool:
    """Whether the file at `path` is of a kind that is read a page at a time."""
    return Path(path).suffix.lower() in _BY_THE_PAGE


def read(path: Path, page_read=None) -> Parsed:
    """The file at `path` as it is read. Raises Unreadable, with why in words for the user, if
    it is of a kind that is not read, is damaged, or is locked.

    `page_read(read, pages, scan)` is called after each page of a file that has pages; "pdf.py"
    says what it is given."""
    kind = Path(path).suffix.lower()
    reader = _READERS.get(kind)
    if reader is None:
        raise Unreadable(f"{Path(path).suffix or 'a file without an extension'} is not a kind of file that is read")
    try:
        return reader(Path(path), page_read) if page_read is not None and kind in _BY_THE_PAGE else reader(Path(path))
    except Unreadable:
        raise
    except Exception as error:      # a damaged file: each library has its own errors
        raise Unreadable(f"it is damaged, or is not a {kind} file") from error
