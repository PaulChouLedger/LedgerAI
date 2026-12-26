"""
ingest.parse.picture -- An image file of a note (.jpg, .jpeg, .png, .webp): its words, read as a
page that is a picture.

The upload page does not take these kinds yet. A file of one that is in
data/input/ is read all the same.
"""

from __future__ import annotations

from pathlib import Path

from ingest import config
from ingest.parse import scan
from ingest.records import Block, Parsed, Unreadable


def read(path: Path, page_read=None) -> Parsed:
    """The image as one page. `page_read` is told as pdf.py tells it."""
    import pymupdf
    pymupdf.no_recommend_layout()
    try:
        document = pymupdf.open(path)
    except Exception as error:
        raise Unreadable("it is damaged, or is not a picture") from error
    with document:
        if document.page_count < 1:
            raise Unreadable("there is no text in it")
        page = document[0]
        blocks = scan.recognised(page, pymupdf.TEXT_MEDIABOX_CLIP)
        if page_read is not None:
            try:
                page_read(1, 1, True)
            except Exception:
                pass
    found = []
    for block in blocks:
        lines = [" ".join(span["text"] for span in line["spans"]).strip()
                 for line in block.get("lines", [])]
        text = " ".join(line for line in lines if line)
        if text:
            found.append(Block(text, config.READ_FROM_A_PICTURE, 1))
    if not found:
        raise Unreadable("there is no text in it")
    return Parsed(found, pictures=1)
