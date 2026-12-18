"""The new readers against the old, on every document of every scenario: the same passages, each
with the same heading, the same text and the same place, and the same counts of a conversation.

The readers of the new ingest (aura/ingest/parse/, aura/ingest/chunk.py) are written new. What they
are held to is what the code before them gave (aura/rag/documents.py, aura/rag/chats.py): a file is
to be read no worse. test_ingest_parse.py and test_ingest_chat.py hold them to the old tests'
cases; this holds them to the old code itself, on the forty documents the sets of questions are
asked of. It goes when the old code does: it is the proof that nothing was lost by then.

Run:  .venv/bin/python -m pytest tests/aura/test_ingest_parse_as_before.py -q
"""

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "aura"))

from ingest import chunk, config, parse                 # noqa: E402
from ingest.records import Unreadable                   # noqa: E402
from rag import documents as before                     # noqa: E402

DOCUMENTS = sorted(path for path in (REPO / "tools" / "simulate").glob("*/documents/*") if not path.name.startswith("."))
# A page that is a picture is read by Tesseract, whose data is not in git: without it both say so.
TESSERACT = (config.TESSDATA_DIR / "eng.traineddata").exists()


def as_before(path: Path):
    try:
        return [(passage.heading, passage.text, passage.parts) for passage in before.passages(path)], before.facts(path)
    except before.Unreadable as error:
        return str(error), {}


def as_now(path: Path):
    try:
        read = parse.read(path)
        return [(cut.heading, cut.text, cut.parts) for cut in chunk.cut(read.blocks)], read.counted
    except Unreadable as error:
        return str(error), {}


def test_the_sets_documents_are_all_here():
    assert len(DOCUMENTS) >= 40 and {path.suffix for path in DOCUMENTS} >= {".txt", ".md", ".pdf", ".docx", ".xlsx", ".html"}


@pytest.mark.parametrize("path", DOCUMENTS, ids=lambda path: f"{path.parent.parent.name}/{path.name}")
def test_a_document_is_read_as_it_was(path, capsys):
    old, new = as_before(path), as_now(path)
    assert new == old
    if TESSERACT or path.suffix != ".pdf":
        assert isinstance(new[0], list) and new[0], "it is read"


def test_the_two_are_set_alike():
    """The same cutting, or the comparison above says nothing of the readers."""
    for name in ("PASSAGE_CHARS", "LEAD_CHARS", "HEADING_CHARS", "PDF_MARGIN", "SCAN_TEXT_CHARS", "HEADING_WIDTH", "HYPHENS_TELL",
                 "OCR_DPI", "RULE_DOTS", "RULE_DEPTH", "RULE_SLACK"):
        assert getattr(config, name) == getattr(before, name), name
    assert parse.FILE_TYPES == before.FILE_TYPES
