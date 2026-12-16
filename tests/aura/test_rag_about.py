"""Tests for what the search writes about the user's documents (aura/rag/about.py):
a passage that lists them, and one about each long document.

Run:  .venv/bin/python -m pytest tests/aura/test_rag_about.py -q
"""

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "aura"))

from rag import about                                                                     # noqa: E402


def of(file: str, count: int, pages: int = 0, heading: str = "Part {n}", text: str = "Sentence {n} of it.") -> list:
    """`count` passages of `file`, spread over `pages` pages (0: a file without pages)."""
    return [{"file": file, "heading": heading.format(n=number), "text": text.format(n=number),
             "parts": [[0, (number * pages) // (count + 1) + 1 if pages else None, number, 1]]}
            for number in range(1, count + 1)]


def test_there_is_nothing_to_say_of_no_documents():
    assert about.passages([]) == []


def test_the_documents_are_listed_by_name_each_with_its_pages_and_what_it_begins_with():
    written = about.passages(of("notes.txt", 2, heading="", text="The plumber is Dev Okafor. Number {n}.")
                             + of("policy.pdf", 3, pages=4, heading="Home insurance policy")
                             + of("letter.pdf", 1, pages=1, heading="Jury summons"))
    assert written == [{"file": "my documents", "heading": "The list of my documents", "parts": [],
                        "text": "I have 3 documents on this device.\n"
                                "letter.pdf: Jury summons\n"
                                "notes.txt: The plumber is Dev Okafor. Number 1.\n"
                                "policy.pdf (4 pages): Home insurance policy"}]
    assert about.passages(of("notes.txt", 2))[0]["text"] == "I have one document on this device.\nnotes.txt: Part 1"


def test_a_list_too_long_to_read_says_how_many_more_there_are_and_a_long_beginning_is_cut(monkeypatch):
    monkeypatch.setattr(about, "LIST_CHARS", 60)
    monkeypatch.setattr(about, "TITLE_CHARS", 12)
    documents = [passage for number in range(1, 10)
                 for passage in of(f"document_{number}.txt", 1, heading="", text="It is a long sentence.")]
    assert about.passages(documents)[0]["text"] == \
        "I have 9 documents on this device.\ndocument_1.txt: It is a ...\ndocument_2.txt: It is a ...\nAnd 7 more."


def test_a_long_document_gets_a_passage_about_itself_and_a_short_one_none():
    long, short = of("paper.pdf", about.LONG_FROM_PASSAGES, pages=5), of("notes.txt", about.LONG_FROM_PASSAGES - 1)
    written = about.passages(long + short)
    assert [(passage["file"], passage["heading"]) for passage in written] == \
        [("my documents", "The list of my documents"), ("paper.pdf", "About this document")]
    assert written[1]["parts"] == []
    lines = written[1]["text"].splitlines()
    assert lines[0] == "paper.pdf is one of my documents: a PDF of 5 pages."
    assert lines[1].startswith("It begins: Part 1. Sentence 1 of it. Part 2. Sentence 2 of it. ")
    assert lines[2] == "Its headings: " + "; ".join(f"Part {number}" for number in range(1, about.LONG_FROM_PASSAGES + 1)) + "."


@pytest.mark.parametrize("name, kind", [("budget.xlsx", "an Excel workbook"), ("minutes.docx", "a Word document"),
                                        ("notes.md", "a text file"), ("notes.txt", "a text file"),
                                        ("order.html", "a web page"), ("statement.htm", "a web page")])
def test_it_says_what_kind_of_file_the_document_is(name, kind):
    written = about.passages(of(name, about.LONG_FROM_PASSAGES))
    assert written[1]["text"].splitlines()[0] == f"{name} is one of my documents: {kind}."


def test_the_beginning_and_the_headings_are_cut_to_what_can_be_read(monkeypatch):
    monkeypatch.setattr(about, "BEGINS_CHARS", 60)
    monkeypatch.setattr(about, "HEADINGS_CHARS", 20)
    written = about.passages(of("paper.pdf", 20, heading="Section {n}", text="It is a long sentence, number {n} of them."))
    lines = written[1]["text"].splitlines()
    assert lines[1] == "It begins: Section 1. It is a long sentence, number 1 of them. Section ..."
    assert lines[2] == "The first 2 of its 20 headings: Section 1; Section 2."


def test_a_heading_is_named_once_and_a_line_of_a_contents_page_is_not_one():
    documents = of("paper.pdf", 6, heading="Introduction") + of("paper.pdf", 6, heading="3. The Evolution ... 8") \
        + of("paper.pdf", 2, heading="")
    lines = about.passages(documents)[1]["text"].splitlines()
    assert lines[2] == "Its headings: Introduction."
    assert len(about.passages(of("paper.pdf", 14, heading=""))[1]["text"].splitlines()) == 2, "no headings, no line of them"


# --- a conversation -------------------------------------------------------------------------------

COUNTED = {"kind": "conversation", "title": "Tobias Renner", "messages": 1430, "by": [["Tobias Renner", 720], ["Mara Lind", 710]],
           "first": "2025-06-14", "last": "2026-09-26", "months": [["2025-06", 72], ["2025-07", 112], ["2026-09", 61]]}


def test_a_conversation_has_a_passage_about_itself_that_says_what_was_counted_of_it():
    """The Orin NX, 15 December: asked to summarise a conversation of about 1,400 messages she said there
    were twenty-eight. Nothing she was given said how many there are."""
    its = of("messages.html", 20, heading="June 2025", text="14 June, 18:0{n}, Mara Lind: Message {n}.")
    written = about.passages(its + of("notes.txt", 2), {"messages.html": {"size": 1, "mtime_ns": 2, "facts": COUNTED},
                                                        "notes.txt": {"size": 1, "mtime_ns": 2, "facts": {}}})
    assert [(passage["file"], passage["heading"]) for passage in written] == \
        [("my documents", "The list of my documents"), ("messages.html", "About this document")]
    lines = written[1]["text"].splitlines()
    assert lines[0] == ('messages.html is one of my documents: a conversation named "Tobias Renner" of 1,430 messages, '
                        'from 14 June 2025 to 26 September 2026: 720 from Tobias Renner and 710 from Mara Lind.')
    assert lines[1] == "Messages in each month: June 2025: 72; July 2025: 112; September 2026: 61."
    assert lines[2].startswith("It begins: June 2025. 14 June, 18:01, Mara Lind: Message 1.")
    assert len(lines) == 3, "its headings are its months, which are said with their counts"
    assert written[0]["text"].splitlines()[1] == \
        'messages.html: a conversation named "Tobias Renner" of 1,430 messages, from 14 June 2025 to 26 September 2026'


def test_a_short_conversation_has_one_too():
    its = of("messages.html", 1, heading="June 2025")
    written = about.passages(its, {"messages.html": {"facts": {**COUNTED, "messages": 3}}})
    assert [passage["heading"] for passage in written] == ["The list of my documents", "About this document"]


@pytest.mark.parametrize("files", [None, {}, {"messages.html": {"size": 1}}, {"messages.html": {"facts": {}}},
                                   {"messages.html": {"facts": {"kind": "something new", "messages": 4}}}])
def test_a_document_nothing_is_counted_of_is_written_about_as_it_was(files):
    its = of("messages.html", about.LONG_FROM_PASSAGES)
    assert about.passages(its, files) == about.passages(its)
    assert about.passages(its, files)[1]["text"].startswith("messages.html is one of my documents: a web page.")
