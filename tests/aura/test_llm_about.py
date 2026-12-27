"""Tests for what the search writes about the user's documents (aura/llm/about.py):
a passage that lists them, and one about each long document.

Run:  .venv/bin/python -m pytest tests/aura/test_llm_about.py -q
"""

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "aura"))

from llm import about                                                                     # noqa: E402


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
                                        ("order.html", "a web page"), ("statement.htm", "a web page"),
                                        ("note.jpg", "a picture"), ("note.jpeg", "a picture"),
                                        ("note.png", "a picture"), ("note.webp", "a picture")])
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


# --- the whole of a document in short, from its map ------------------------------------------------

def a_map(parts: int = 3, notes: str = "This part records a conversation between Mara Lind and Tobias Renner about the berth. "
                                      "The mooring fee is 310 a quarter. Power is on a meter.") -> dict:
    months = ["June 2025", "July 2025", "August 2025", "September 2025", "October 2025", "March 2026", "June 2026"]
    return {"whole": "Two people write to each other about a boat they bought.\nThey repair and sail her.",
            "parts": [{"called": months[number % len(months)] + (f", part {number}" if number >= len(months) else ""),
                       "first": number, "last": number, "about": notes} for number in range(parts)]}


def test_the_whole_of_a_document_in_short_is_what_it_is_about_and_then_the_notes_on_each_part_in_its_order():
    """The Orin NX, 17 December: a conversation of 1,412 messages in 35 parts, read through a minute before,
    was summarised from seven pieces of it. "answer provided incomplete, looks like it oncly focused on
    the first few chats of the conversation"."""
    notes = a_map()["parts"][0]["about"]
    assert about.in_short(a_map(), 6000).splitlines() == [
        "What it is about: Two people write to each other about a boat they bought. They repair and sail her.",
        f"June 2025: {notes}", f"July 2025: {notes}", f"August 2025: {notes}"]


def test_a_part_nothing_is_written_of_is_left_out_and_a_map_with_nothing_of_the_whole_begins_with_its_parts():
    its_map = a_map(2)
    its_map["whole"], its_map["parts"][0]["about"] = None, None
    assert about.in_short(its_map, 6000) == "July 2025: " + its_map["parts"][1]["about"]


def test_notes_that_do_not_fit_are_shortened_alike_and_every_part_is_still_there():
    """35 parts' notes were 14,163 characters on the board, and the window is of 4,096 tokens. What is
    lost last of every part is what it is mostly about, which its notes say first."""
    in_short = about.in_short(a_map(30), 2400)
    lines = in_short.splitlines()
    assert len(in_short) <= 2400 and len(lines) == 31
    # the opening that every part's notes have ("This part records a conversation between ... about") is not said thirty times
    assert lines[1] == "June 2025: The berth. The mooring fee is 310 a quarter."
    assert all(line.endswith((".", "...")) for line in lines)
    assert len({line.split(": ", 1)[1] for line in lines[1:]}) == 1, "alike"
    # with still less room each has what it is about, and no part is left out for another
    in_short = about.in_short(a_map(30), 1300)
    lines = in_short.splitlines()
    assert len(in_short) <= 1300 and len(lines) == 31 and lines[30].endswith(": The berth.")


def test_a_short_note_is_left_whole_and_leaves_its_room_to_the_longer_ones():
    its_map = a_map(4, notes="First of it. " + "Then a long sentence about what was done that month. " * 8)
    its_map["parts"][1]["about"] = "Little was written."
    lines = about.in_short(its_map, 900).splitlines()
    assert lines[2] == "July 2025: Little was written."
    notes = [line.split(": ", 1)[1] for line in lines[1:]]
    assert notes[0] == notes[2] == notes[3] and len(notes[0]) > 200 and len("\n".join(lines)) <= 900


def test_one_long_sentence_is_cut_at_a_word():
    its_map = a_map(3, notes="A sentence that goes on and on " * 20 + "to its end.")
    lines = about.in_short(its_map, 500).splitlines()
    assert all(line.endswith(" ...") and len(line) < 140 for line in lines[1:])


def test_the_month_that_was_asked_about_keeps_its_notes_whole():
    its_map = a_map(14)
    notes = its_map["parts"][0]["about"]
    for said, whole in (("What did we write about in March?", ["March 2026", "March 2026, part 12"]),
                        ("Summarize June 2026 for me.", ["June 2026", "June 2026, part 13"]),
                        ("What did we write about in June?", ["June 2025", "June 2026", "June 2025, part 7", "June 2026, part 13"]),
                        ("Summarize the conversation.", []), ("What may we do in the spring?", [])):
        lines = about.in_short(its_map, 1600, said).splitlines()[1:]
        assert [line.split(": ", 1)[0] for line in lines if line.endswith(notes)] == whole, said
        assert len(lines) == 14
    # (what names most of it names nothing)
    assert notes not in about.in_short(a_map(2), 200, "June and July 2025")


# --- the list says what each document is ------------------------------------------------------------

def test_the_list_says_of_a_workbook_its_sheets():
    """The Orin NX, 17 December, "summarize all my documents.": a workbook of three sheets, each a time of
    its own, was spoken of as its first sheet's alone. The user: "thats not accurate"."""
    its = [{"file": "bought.xlsx", "heading": heading, "text": "A row.", "parts": []}
           for heading in ("March", "March", "April", "May-June")]
    assert about.passages(its)[0]["text"].splitlines()[1] == "bought.xlsx: its sheets: March; April; May-June"
    # one sheet is what it begins with, as of any document; and a text's first heading is its title, as it was
    assert about.passages(its[:2])[0]["text"].splitlines()[1] == "bought.xlsx: March"
    as_text = [{**passage, "file": "bought.txt"} for passage in its]
    assert about.passages(as_text)[0]["text"].splitlines()[1] == "bought.txt: March"


BOUGHT = [{"file": "bought.xlsx", "heading": "March", "parts": [],
           "text": "Item: Kiln element; Qty: 1; Total: 229.49\nItem: Wheel head; Qty: 1; Total: 160.75"},
          {"file": "bought.xlsx", "heading": "May-June", "parts": [], "text": "Invoice number: 88140277; Cost: 412"}]


def test_the_list_says_of_a_workbook_its_columns_after_its_sheets(monkeypatch):
    """whole 13.1, 19 December: of a workbook of three sheets named for their months, "Summarize all my
    documents." was answered "an Excel file with monthly summaries", and nothing of what its rows were."""
    line = about.passages(BOUGHT)[0]["text"].splitlines()[1]
    assert line == "bought.xlsx: its sheets: March; May-June; its columns: Item, Qty, Total, Invoice number, Cost"
    assert about.passages(BOUGHT[:1])[0]["text"].splitlines()[1] == "bought.xlsx: March; its columns: Item, Qty, Total"
    monkeypatch.setattr(about, "WORKBOOK_COLUMNS", False)
    assert about.passages(BOUGHT)[0]["text"].splitlines()[1] == "bought.xlsx: its sheets: March; May-June"


def test_a_workbooks_columns_that_do_not_fit_and_a_texts_are_not_said(monkeypatch):
    monkeypatch.setattr(about, "TITLE_CHARS", 60)       # the least room a document has in a long list
    others = [passage for number in range(30) for passage in of(f"note_{number}.txt", 1)]
    assert about.passages(BOUGHT + others)[0]["text"].splitlines()[1] == "bought.xlsx: its sheets: March; May-June"
    as_text = [{**passage, "file": "bought.txt"} for passage in BOUGHT]
    assert about.passages(as_text)[0]["text"].splitlines()[1] == "bought.txt: March"


def test_of_many_sheets_it_says_the_first_and_how_many_there_are(monkeypatch):
    its = [{"file": "a_year.xlsx", "heading": f"Month number {number}", "text": "A row.", "parts": []} for number in range(1, 13)]
    others = [passage for number in range(30) for passage in of(f"note_{number}.txt", 1)]
    line = about.passages(its + others)[0]["text"].splitlines()[1]
    assert line == "a_year.xlsx: the first 4 of its 12 sheets: Month number 1; Month number 2; Month number 3; Month number 4"


def test_the_list_says_what_a_document_with_a_map_is_about():
    its = of("paper.pdf", 14, pages=5) + of("notes.txt", 2)
    whole = "A paper about wood-fired kilns. It compares three of them over a year of firings."
    lines = about.passages(its, {}, {"paper.pdf": {"whole": whole}})[0]["text"].splitlines()
    assert lines[1:] == ["notes.txt: Part 1", f"paper.pdf (5 pages): {whole}"]
    # ... in the room there is: with many documents, its first sentence
    many = its + [passage for number in range(30) for passage in of(f"note_{number}.txt", 1)]
    lines = about.passages(many, {}, {"paper.pdf": {"whole": whole}})[0]["text"].splitlines()
    assert "paper.pdf (5 pages): A paper about wood-fired kilns." in lines


def test_the_list_says_of_a_conversation_what_was_counted_and_then_what_it_is_about():
    its = of("messages.html", 20, heading="June 2025")
    files = {"messages.html": {"facts": COUNTED}}
    counted = 'messages.html: a conversation named "Tobias Renner" of 1,430 messages, from 14 June 2025 to 26 September 2026'
    assert about.passages(its, files, {"messages.html": {"whole": "They write about a boat."}})[0]["text"].splitlines()[1] == \
        counted + ". They write about a boat."
    assert about.passages(its, files)[0]["text"].splitlines()[1] == counted


def test_each_folder_has_a_passage_with_its_folders_and_what_each_of_its_documents_is():
    written = about.passages(of("Car/about_the_car.md", 1, heading="The car")
                             + of("Car/Engine/notes.txt", 1, heading="Engine notes")
                             + of("Car/Engine/spec.md", 1, heading="Engine")
                             + of("Car/Engine/Cooling/quote.txt", 1, heading="", text="Radiator quote.")
                             + of("budget.txt", 1, heading="Budget"))
    folders = {passage["file"]: passage for passage in written if passage["file"].startswith(about.FOLDER_FILE)}
    assert sorted(folders) == ["the folder Car", "the folder Car/Engine", "the folder Car/Engine/Cooling"], \
        "a folder each, of every depth, and none for the documents at the top"
    assert folders["the folder Car"]["text"] == ("Car is a folder of my documents, with 4 documents in it.\n"
                                                 "Its folders: Engine (3 documents).\n"
                                                 "about_the_car.md: The car")
    assert folders["the folder Car/Engine"]["text"] == ("Car/Engine is a folder of my documents, with 3 documents in it.\n"
                                                        "Its folders: Cooling (1 document).\n"
                                                        "notes.txt: Engine notes\nspec.md: Engine")
    assert folders["the folder Car/Engine/Cooling"]["text"] == \
        "Car/Engine/Cooling is a folder of my documents, with 1 document in it.\nquote.txt: Radiator quote."
    assert {passage["heading"] for passage in folders.values()} == {about.ABOUT_HEADING}
    assert all(passage["parts"] == [] for passage in folders.values()), "it stands nowhere in a document"


def test_a_folder_of_more_documents_than_can_be_read_says_how_many_more(monkeypatch):
    monkeypatch.setattr(about, "FOLDER_CHARS", 120)
    many = [passage for number in range(1, 10) for passage in of(f"Bills/bill_{number}.txt", 1, heading=f"Bill {number}")]
    folder = next(passage for passage in about.passages(many) if passage["file"] == "the folder Bills")
    lines = folder["text"].splitlines()
    assert lines[0] == "Bills is a folder of my documents, with 9 documents in it."
    assert lines[1:3] == ["bill_1.txt: Bill 1", "bill_2.txt: Bill 2"] and lines[-1].startswith("And ")
    assert lines[-1] == f"And {9 - (len(lines) - 2)} more documents."


def test_a_folder_of_more_folders_than_can_be_read_says_how_many_more(monkeypatch):
    monkeypatch.setattr(about, "FOLDER_CHARS", 80)
    many = [passage for number in range(1, 30) for passage in of(f"Years/{2000 + number}/note.txt", 1)]
    folder = next(passage for passage in about.passages(many) if passage["file"] == "the folder Years")
    line = folder["text"].splitlines()[1]
    assert line.startswith("Its folders: 2001 (1 document); 2002 (1 document); ")
    assert len(line) < 80 and line.endswith(" more folders.")
    shown = line.count("(1 document)")
    assert line.endswith(f"; and {29 - shown} more folders.")
