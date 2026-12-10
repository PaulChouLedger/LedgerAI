"""Tests for aura/rag/documents.py: reading a user's file and cutting it into passages.

These read real files of every kind the device takes. The text and Markdown
files are written here; the PDF, Word and Excel files are made here with the
libraries that read them on the board (PyMuPDF, python-docx, openpyxl), so
the test environment needs those three.

Run:  .venv/bin/python -m pytest tests/aura/test_rag_documents.py -q

Limit: the PDFs are made by PyMuPDF, so they are tidy. What a scanner, a
bank or a word processor writes into a PDF differs, and only such files
show how well those are read.
"""

import datetime
import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "aura"))

from rag import documents                      # noqa: E402
from rag.documents import Passage, Unreadable  # noqa: E402

HOUSEHOLD = REPO / "tools" / "simulate" / "household"


def written(tmp_path: Path, name: str, text: str) -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


# --- text ----------------------------------------------------------------------

NOTES = """Household notes

Bins and recycling

Rubbish is collected on Tuesday morning. Recycling is collected every second
Friday.

The bins have to be at the kerb by seven.

Tradespeople

The plumber is Dev Okafor, 555 0177.
"""


def test_a_text_file_is_cut_at_its_headings(tmp_path):
    assert documents.passages(written(tmp_path, "notes.txt", NOTES)) == [
        Passage("Bins and recycling", "Rubbish is collected on Tuesday morning. Recycling is collected every second\n"
                                      "Friday.\nThe bins have to be at the kerb by seven."),
        Passage("Tradespeople", "The plumber is Dev Okafor, 555 0177."),
    ]


@pytest.mark.parametrize("line, is_heading", [
    ("Tradespeople", True),
    ("Where things are", True),
    ("The code is 2749.", False),                   # a sentence
    ("Insurer: Northgate Mutual, policy NG-4471:", False),
    ("Who is the plumber?", False),
    ("- the plumber", False),                       # an item of a list
    ("A line that is far too long to be a heading because it goes on and on and on", False),
])
def test_a_heading_in_a_text_file_is_one_short_line_without_a_full_stop(tmp_path, line, is_heading):
    found = documents.passages(written(tmp_path, "notes.txt", f"{line}\n\nThe text under it.\n"))
    assert found == ([Passage(line, "The text under it.")] if is_heading
                     else [Passage("", f"{line}\nThe text under it.")])


def test_a_text_file_without_headings_is_cut_between_paragraphs(tmp_path, monkeypatch):
    monkeypatch.setattr(documents, "PASSAGE_CHARS", 60)
    text = "The first paragraph is here.\n\nThe second paragraph is here.\n\nThe third paragraph is here.\n"
    assert documents.passages(written(tmp_path, "notes.txt", text)) == [
        Passage("", "The first paragraph is here.\nThe second paragraph is here."),
        Passage("", "The third paragraph is here."),
    ]


def test_a_text_file_from_windows_reads_the_same(tmp_path):
    path = tmp_path / "notes.txt"
    path.write_bytes(b"\xef\xbb\xbf" + NOTES.replace("\n", "\r\n").encode())
    assert documents.passages(path) == documents.passages(written(tmp_path, "same.txt", NOTES))


def test_bytes_that_are_not_text_do_not_stop_a_text_file_being_read(tmp_path):
    path = tmp_path / "notes.txt"
    path.write_bytes(b"The caf\xe9 opens at nine.\n")
    assert documents.passages(path) == [Passage("", "The caf\ufffd opens at nine.")]


# --- Markdown ------------------------------------------------------------------

def test_a_markdown_file_is_cut_at_its_headings(tmp_path):
    text = "# Biscuit\n\nBiscuit is a border terrier.\n\n## Food\n\nTwo meals a day:\none cup each time.\n\n## Walks ##\nAn hour at noon.\n"
    assert documents.passages(written(tmp_path, "biscuit.md", text)) == [
        Passage("Biscuit", "Biscuit is a border terrier."),
        Passage("Food", "Two meals a day:\none cup each time."),
        Passage("Walks", "An hour at noon."),
    ]


def test_a_short_line_is_not_a_heading_in_markdown(tmp_path):
    assert documents.passages(written(tmp_path, "a.md", "Tradespeople\n\nThe plumber is Dev.\n")) == [
        Passage("", "Tradespeople\nThe plumber is Dev.")]


def test_each_row_of_a_markdown_table_names_its_columns(tmp_path):
    text = ("# Appliances\n\n"
            "| Appliance | Bought | Price |\n|---|:--|--:|\n"
            "| Washing machine | 3 May 2024 | 549 dollars |\n"
            "| Oven | came with the house | |\n\n"
            "Receipts are in the box file.\n")
    assert documents.passages(written(tmp_path, "appliances.md", text)) == [Passage(
        "Appliances",
        "Appliance: Washing machine; Bought: 3 May 2024; Price: 549 dollars\n"
        "Appliance: Oven; Bought: came with the house\n"
        "Receipts are in the box file.")]


def test_a_second_table_has_its_own_columns(tmp_path):
    text = "| A | B |\n|---|---|\n| 1 | 2 |\n\nBetween.\n\n| C | D |\n|---|---|\n| 3 | 4 |\n"
    assert documents.passages(written(tmp_path, "t.md", text))[0].text == "A: 1; B: 2\nBetween.\nC: 3; D: 4"


def test_a_long_list_is_cut_between_its_items(tmp_path, monkeypatch):
    monkeypatch.setattr(documents, "PASSAGE_CHARS", 80)
    text = "# Service history\n\n- 14 March 2026: oil changed,\n  189 dollars.\n- 2 October 2025: brake pads, 412 dollars.\n- 20 April 2025: inspection, 96 dollars.\n"
    assert documents.passages(written(tmp_path, "car.md", text)) == [
        Passage("Service history", "- 14 March 2026: oil changed,\n189 dollars."),
        Passage("Service history", "- 2 October 2025: brake pads, 412 dollars."),
        Passage("Service history", "- 20 April 2025: inspection, 96 dollars."),
    ]


# --- cutting -------------------------------------------------------------------

def test_no_passage_is_longer_than_the_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(documents, "PASSAGE_CHARS", 100)
    sentences = [f"Sentence number {number} says a little about the house." for number in range(30)]
    word = "x" * 250
    text = "# Long\n\n" + " ".join(sentences) + f"\n\nA word that never ends: {word} and then it does.\n"
    found = documents.passages(written(tmp_path, "long.md", text))
    assert all(len(passage.text) <= 100 and passage.heading == "Long" for passage in found)
    said = " ".join(passage.text for passage in found)
    assert all(sentence in said for sentence in sentences), "a sentence that fits is not cut"
    assert said.replace(" ", "").count("x") == 250 and said.endswith("and then it does.")
    assert len(found) < 30, "sentences share a passage while they fit"


def test_a_file_with_nothing_to_read_is_refused(tmp_path):
    for name, text in (("empty.txt", ""), ("blank.md", "\n\n  \n"), ("rule.txt", "-----\n\n***\n"), ("title.md", "# Only a title\n")):
        with pytest.raises(Unreadable, match="there is no text in it"):
            documents.passages(written(tmp_path, name, text))


def test_a_kind_of_file_that_is_not_read_is_refused(tmp_path):
    with pytest.raises(Unreadable, match=r"\.xls is not a kind of file that is read"):
        documents.passages(written(tmp_path, "old.xls", "x"))
    with pytest.raises(Unreadable, match="a file without an extension"):
        documents.passages(written(tmp_path, "README", "x"))
    assert documents.FILE_TYPES == (".txt", ".md", ".pdf", ".docx", ".xlsx")


def test_the_kind_of_file_is_told_whatever_the_case_of_its_name(tmp_path):
    assert documents.passages(written(tmp_path, "NOTES.TXT", "The code is 2749.\n")) == [Passage("", "The code is 2749.")]
    assert documents.passages(written(tmp_path, "Notes.MD", "# Alarm\nThe code is 2749.\n")) == [Passage("Alarm", "The code is 2749.")]


@pytest.mark.parametrize("name", ["broken.pdf", "broken.docx", "broken.xlsx"])
def test_a_damaged_file_is_refused_with_the_reason(tmp_path, name):
    path = tmp_path / name
    path.write_bytes(b"this is not what the name says it is")
    with pytest.raises(Unreadable) as refused:
        documents.passages(path)
    # in words for the user, without the library's own or the folder the file is in ...
    assert str(refused.value) == f"it is damaged, or is not a {path.suffix} file"
    # ... which are kept for the log
    assert isinstance(refused.value.__cause__, Exception) and str(refused.value.__cause__)


def test_spaces_are_single_whatever_kind_they_were(tmp_path):
    path = written(tmp_path, "notes.txt", "The  alarm code\u00a0is 2749.   \n\tThe box is by the   front door.\n")
    assert documents.passages(path) == [Passage("", "The alarm code is 2749.\nThe box is by the front door.")]


# --- PDF -----------------------------------------------------------------------

def pdf(path: Path, html: str, title: str = "", pages_numbered: bool = False, heading: str = "") -> Path:
    """A PDF of `html` on small pages, with `title` at the top of every page
    and "Page n of N" at the bottom if asked for. `heading` is more CSS for
    its h1 headings, which are larger than the body and bold."""
    import pymupdf
    page = pymupdf.Rect(0, 0, 300, 260)
    story = pymupdf.Story(html=html, user_css="body { font-size: 10px; } h1 { font-size: 14px; %s }" % heading)
    unnumbered = path.with_suffix(".tmp.pdf")
    writer = pymupdf.DocumentWriter(str(unnumbered))
    more = True
    while more:
        device = writer.begin_page(page)
        more, _ = story.place(page + (30, 40, -30, -40))
        story.draw(device)
        writer.end_page()
    writer.close()
    document = pymupdf.open(unnumbered)
    for number, sheet in enumerate(document, 1):
        if title:
            sheet.insert_text((30, 25), title, fontsize=8)
        if pages_numbered:
            sheet.insert_text((30, 245), f"Page {number} of {len(document)}", fontsize=8)
    document.save(path)
    document.close()
    unnumbered.unlink()
    return path


def pages_of(path: Path) -> int:
    import pymupdf
    with pymupdf.open(path) as document:
        return len(document)


POLICY = ("<h1>1. Buildings</h1><p>We insure the house itself, the garage and the shed. The most we will pay to rebuild "
          "the house is 420,000 dollars.</p><p>Fences are not covered against storm damage.</p>"
          "<h1>2. What you pay</h1><p>The deductible is 750 dollars for every claim, except storm damage, where it is "
          "1,500 dollars.</p>")


def test_a_pdf_is_cut_at_the_headings_set_in_larger_type(tmp_path):
    found = documents.passages(pdf(tmp_path / "policy.pdf", POLICY))
    assert found == [
        Passage("1. Buildings", "We insure the house itself, the garage and the shed. The most we will pay to rebuild "
                                "the house is 420,000 dollars.\nFences are not covered against storm damage."),
        Passage("2. What you pay", "The deductible is 750 dollars for every claim, except storm damage, where it is "
                                   "1,500 dollars."),
    ]


def test_a_line_in_larger_type_is_a_heading_without_being_bold(tmp_path):
    found = documents.passages(pdf(tmp_path / "policy.pdf", POLICY, heading="font-weight: normal;"))
    assert [passage.heading for passage in found] == ["1. Buildings", "2. What you pay"]


def test_a_bold_line_in_a_pdf_is_a_heading_too(tmp_path):
    html = "<p><b>Deductibles</b></p><p>You pay the first 500 dollars of every claim.</p><p>It is <b>not</b> paid for glass.</p>"
    assert documents.passages(pdf(tmp_path / "car.pdf", html)) == [
        Passage("Deductibles", "You pay the first 500 dollars of every claim.\nIt is not paid for glass.")]


def test_what_is_repeated_on_the_pages_of_a_pdf_is_left_out(tmp_path):
    # paragraphs that differ only in a number, as the rows of a statement do: they stay
    paragraphs = [f"Paragraph {number} of the policy says what is covered and what is not, in a few plain words." for number in range(1, 13)]
    path = pdf(tmp_path / "policy.pdf", "<h1>Cover</h1>" + "".join(f"<p>{text}</p>" for text in paragraphs),
               title="Northgate Mutual - Home policy", pages_numbered=True)
    assert pages_of(path) >= 3
    said = "\n".join(passage.text for passage in documents.passages(path))
    assert said.split("\n") == paragraphs, "every paragraph once, in order, and nothing else"

    one_page = pdf(tmp_path / "short.pdf", "<p>The code is 2749.</p>", title="Alarm", pages_numbered=True)
    assert pages_of(one_page) == 1
    assert "Alarm" in " ".join(passage.text for passage in documents.passages(one_page)), "on one page nothing is repeated"


def test_a_paragraph_of_a_pdf_is_one_line_whatever_the_width_of_the_page(tmp_path):
    text = "The boiler must be serviced every twelve months by a registered gas engineer, or the warranty ends."
    found = documents.passages(pdf(tmp_path / "boiler.pdf", f"<p>{text}</p>"))
    assert found == [Passage("", text)]


def test_letters_a_pdf_joined_are_read_apart(tmp_path):
    import pymupdf
    path = pdf(tmp_path / "taps.pdf", "<p>Turn off the flow at the filling tap.&nbsp;Then wait.</p>")
    with pymupdf.open(path) as document:
        as_set = document[0].get_text()
    assert "\ufb00" in as_set and "\ufb02" in as_set and "\u00a0" in as_set, "the PDF has joined letters in it"
    assert documents.passages(path) == [Passage("", "Turn off the flow at the filling tap. Then wait.")]


def test_a_word_a_pdf_broke_at_the_end_of_a_line_is_whole_again(tmp_path):
    import pymupdf
    with pymupdf.open() as document:
        document.new_page().insert_text((72, 72), "You pay the first 500 dollars: the deduct-\nible. Cover starts in mid-\nMarch.")
        document.save(tmp_path / "car.pdf")
    # a hyphen before a capital is the document's own
    assert documents.passages(tmp_path / "car.pdf") == [
        Passage("", "You pay the first 500 dollars: the deductible. Cover starts in mid- March.")]


def test_a_scanned_pdf_is_refused(tmp_path):
    import pymupdf
    document = pymupdf.open()
    page = document.new_page()
    picture = pymupdf.Pixmap(pymupdf.csGRAY, pymupdf.IRect(0, 0, 40, 40))
    picture.clear_with(200)
    page.insert_image(page.rect, pixmap=picture)
    document.save(tmp_path / "scan.pdf")
    with pytest.raises(Unreadable, match=r"there is no text in it \(a scan\?\)"):
        documents.passages(tmp_path / "scan.pdf")


# --- Word ----------------------------------------------------------------------

def test_a_word_file_is_read_in_order_with_its_headings_and_tables(tmp_path):
    import docx
    document = docx.Document()
    document.add_heading("Fairhaven Primary School", level=0)
    document.add_paragraph("For the parents of Mira Marsh.")
    document.add_heading("Term dates", level=1)
    table = document.add_table(rows=3, cols=3)
    for row, cells in zip(table.rows, [["Term", "First day", "Last day"],
                                       ["Autumn", "Wednesday 2 September 2026", "Friday 18 December 2026"],
                                       ["Spring", "Tuesday 5 January 2027", ""]]):
        for cell, text in zip(row.cells, cells):
            cell.text = text
    document.add_paragraph("Dates may change.")
    document.add_heading("The school day", level=2)
    document.add_paragraph("Lessons start at 8:50.")
    document.add_paragraph("")
    document.save(tmp_path / "school.docx")

    assert documents.passages(tmp_path / "school.docx") == [
        Passage("Fairhaven Primary School", "For the parents of Mira Marsh."),
        Passage("Term dates", "Term: Autumn; First day: Wednesday 2 September 2026; Last day: Friday 18 December 2026\n"
                              "Term: Spring; First day: Tuesday 5 January 2027\n"
                              "Dates may change."),
        Passage("The school day", "Lessons start at 8:50."),
    ]


# --- Excel ---------------------------------------------------------------------

def test_each_sheet_of_a_workbook_is_a_section_and_each_row_names_its_columns(tmp_path):
    import openpyxl
    workbook = openpyxl.Workbook()
    weekly = workbook.active
    weekly.title = "Weekly"
    for row in (["Day", "Who", "Activity", "Cost", "Since"],
                ["Monday", "Mira", "Swimming lesson", 96.0, datetime.date(2026, 1, 12)],
                [None, None, None, None, None],
                ["Tuesday", "Toby", "Football training", 12.5, datetime.datetime(2025, 9, 2, 18, 30)],
                ["Wednesday", None, "Piano lesson", "=D2*2", datetime.time(17, 0)]):
        weekly.append(row)
    costs = workbook.create_sheet("Costs")
    costs.append(["Item", "A year"])
    costs.append(["Council tax", 2232])
    padded = workbook.create_sheet("Padded")       # the columns are named in the first row that has anything in it
    for row in ([None, None], [None, None], ["Bill", "A month"], ["Broadband", 45]):
        padded.append(row)
    workbook.create_sheet("Empty")
    workbook.create_sheet("Only columns").append(["Item", "A year"])
    workbook.save(tmp_path / "activities.xlsx")

    assert documents.passages(tmp_path / "activities.xlsx") == [
        Passage("Weekly", "Day: Monday; Who: Mira; Activity: Swimming lesson; Cost: 96; Since: 12 January 2026\n"
                          "Day: Tuesday; Who: Toby; Activity: Football training; Cost: 12.5; Since: 2 September 2025 18:30\n"
                          # a formula nothing has worked out yet has no value to read
                          "Day: Wednesday; Activity: Piano lesson; Since: 17:00"),
        Passage("Costs", "Item: Council tax; A year: 2232"),
        Passage("Padded", "Bill: Broadband; A month: 45"),
    ]


# --- the household scenario ----------------------------------------------------

def test_every_fact_the_household_questions_ask_for_survives_the_reading():
    """Each question names words that a found passage must have. They are in
    a passage of the file as it is read, whole: not cut in two, not lost in a table."""
    sys.path.insert(0, str(REPO / "tools" / "simulate"))
    from simulate import plain
    read = {path.name: [plain(f"{passage.heading} {passage.text}") for passage in documents.passages(path)]
            for path in (HOUSEHOLD / "documents").iterdir()}
    assert len(read) == 18 and all(read.values())
    entries = json.loads((HOUSEHOLD / "questions.json").read_text())
    asked = 0
    for question in (question for entry in entries for question in (entry if isinstance(entry, list) else [entry])):
        if "passage" in question:
            files = question["source"] if isinstance(question["source"], list) else [question["source"]]
            assert any(plain(question["passage"]) in passage for file in files for passage in read[file]), question["ask"]
            asked += 1
    assert asked >= 130


def test_the_household_documents_are_cut_within_the_limit():
    for path in (HOUSEHOLD / "documents").iterdir():
        found = documents.passages(path)
        assert all(0 < len(passage.text) <= documents.PASSAGE_CHARS for passage in found), path.name
        assert all(passage.text == passage.text.strip() and "\n\n" not in passage.text for passage in found), path.name
        if path.suffix != ".txt" or path.name in ("household_notes.txt", "garden_notes.txt"):
            assert sum(bool(passage.heading) for passage in found) >= len(found) - 1, f"{path.name}: passages have headings"
