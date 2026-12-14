"""Tests for aura/rag/documents.py: reading a user's file and cutting it into passages.

These read real files of every kind the device takes. The text and Markdown
files are written here; the PDF, Word and Excel files are made here with the
libraries that read them on the board (PyMuPDF, python-docx, openpyxl), so
the test environment needs those three.

Run:  .venv/bin/python -m pytest tests/aura/test_rag_documents.py -q

A page that is a picture is read by Tesseract, which is inside PyMuPDF and
needs its data file for English, models/tessdata/eng.traineddata
(tools/simulate/setup.sh downloads it). Where that file is, the tests at the
end read scans with it; where it is not, they are skipped, and the tests
before them, which stand in for Tesseract, still run.

Limit: the PDFs are made by PyMuPDF, so they are tidy, and the scans are
pictures of those. What a scanner, a bank or a word processor writes into a
PDF differs, and only such files show how well those are read.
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
# Whether Tesseract's data is on this machine, and the household documents that are not read without it.
TESSERACT = (documents.TESSDATA_DIR / "eng.traineddata").exists()
SCANS = ["jury_summons.pdf"]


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
    monkeypatch.setattr(documents, "LEAD_CHARS", 0)     # the paragraph's first sentence before each later piece: below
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


# --- where a passage stands ------------------------------------------------------

def places(found: list) -> list:
    """(page, paragraph, sentence, the sentence) for every sentence of the passages `found`."""
    from rag import where
    return [(sentence.page, sentence.paragraph, sentence.sentence, sentence.text)
            for passage in found for sentence in where.sentences(passage)]


def test_a_passage_says_which_paragraph_and_sentence_each_part_of_it_begins_with(tmp_path):
    """A text file has no pages: its paragraphs are counted through the file, headings not among them."""
    found = documents.passages(written(tmp_path, "notes.txt", NOTES))
    assert [passage.parts for passage in found] == [((0, None, 1, 1), (85, None, 2, 1)), ((0, None, 3, 1),)]
    assert places(found) == [
        (None, 1, 1, "Rubbish is collected on Tuesday morning."),
        (None, 1, 2, "Recycling is collected every second\nFriday."),
        (None, 2, 1, "The bins have to be at the kerb by seven."),
        (None, 3, 1, "The plumber is Dev Okafor, 555 0177.")]


def test_where_it_stands_does_not_make_two_passages_differ():
    assert Passage("Alarm", "The code is 2749.", ((0, 3, 2, 1),)) == Passage("Alarm", "The code is 2749.")


@pytest.mark.parametrize("text, cut", [
    ("He founded it in 2014. It was the first.", ["He founded it in 2014.", "It was the first."]),
    ("Is it covered? Yes! Glass is not.", ["Is it covered?", "Yes!", "Glass is not."]),
    # a full stop that ends no sentence
    ("Tallyco was the first U.S. privately chartered exchange. It closed.",
     ["Tallyco was the first U.S. privately chartered exchange.", "It closed."]),
    ("It is defined in 18 U.S.C. § 1839(3). Read it.", ["It is defined in 18 U.S.C. § 1839(3).", "Read it."]),
    ("Dr. Park and Mr. Okafor came. J. Marsh did not.", ["Dr. Park and Mr. Okafor came.", "J. Marsh did not."]),
    ("See e.g. the notes. They say so.", ["See e.g. the notes.", "They say so."]),
    ("1. Scope of the cover. 2. What you pay.", ["1. Scope of the cover.", "2. What you pay."]),
    ("The total is 3,141.59 dollars. Pay by 4.30 p.m. on Friday.", ["The total is 3,141.59 dollars.", "Pay by 4.30 p.m. on Friday."]),
    ('She said "it is done." Then she left.', ['She said "it is done."', "Then she left."]),
    ("● Team allocation 12.25%", ["● Team allocation 12.25%"]),
    ("Column: value; Other: 12", ["Column: value; Other: 12"]),
])
def test_a_text_is_cut_into_its_sentences(text, cut):
    assert documents.sentences(text) == cut


def test_a_long_paragraph_is_cut_where_a_sentence_ends_and_each_piece_says_which_sentence_it_begins_with(tmp_path, monkeypatch):
    """Until 12 December it was cut after any full stop, and "the first U.S. privately chartered
    exchange" was cut after "U.S.", half in one passage and half in the next."""
    monkeypatch.setattr(documents, "PASSAGE_CHARS", 90)
    monkeypatch.setattr(documents, "LEAD_CHARS", 0)
    text = ("Omar studied mathematics. Before that he founded Tallyco, the first U.S. privately chartered "
            "exchange. He was a trader. He gives talks.")
    found = documents.passages(written(tmp_path, "people.md", text + "\n"))
    assert [passage.text for passage in found] == [
        "Omar studied mathematics.",
        "Before that he founded Tallyco, the first U.S. privately chartered exchange.",
        "He was a trader. He gives talks."]
    assert [passage.parts for passage in found] == [((0, None, 1, 1),), ((0, None, 1, 2),), ((0, None, 1, 3),)]
    assert places(found)[-1] == (None, 1, 4, "He gives talks.")


def test_a_sentence_too_long_for_a_passage_is_cut_after_a_semicolon_and_its_parts_have_its_number(tmp_path, monkeypatch):
    monkeypatch.setattr(documents, "PASSAGE_CHARS", 60)
    monkeypatch.setattr(documents, "LEAD_CHARS", 0)
    text = "It is short. The risks are these: (1) the outcome of a ruling; (2) a deal that is not completed; (3) the weather."
    found = documents.passages(written(tmp_path, "risks.md", text + "\n"))
    assert [passage.text for passage in found] == ["It is short.", "The risks are these: (1) the outcome of a ruling;",
                                                   "(2) a deal that is not completed; (3) the weather."]
    assert [passage.parts for passage in found] == [((0, None, 1, 1),), ((0, None, 1, 2),), ((0, None, 1, 2),)]


BIOGRAPHY = ("Omar Lind is a leader in finance. As its founder he runs LedgerAI, which makes Aura. "
             "Previously, he co-founded Tallyco, the first exchange of its kind. Before that he was a trader. "
             "He gives talks.")


def test_a_later_piece_of_a_long_paragraph_begins_with_the_paragraphs_first_sentence(tmp_path, monkeypatch):
    """ "Previously, he co-founded Tallyco" says whom it is about neither to the search nor to the model:
    asked what Omar Lind co-founded, the search did not find it and she said it was not in the documents."""
    monkeypatch.setattr(documents, "PASSAGE_CHARS", 140)
    found = documents.passages(written(tmp_path, "people.md", "# Founders\n\nThey are five.\n\n" + BIOGRAPHY + "\n"))
    assert [passage.text for passage in found] == [
        "They are five.\nOmar Lind is a leader in finance. As its founder he runs LedgerAI, which makes Aura.",
        "Omar Lind is a leader in finance.\nPreviously, he co-founded Tallyco, the first exchange of its kind. "
        "Before that he was a trader.",
        "Omar Lind is a leader in finance.\nHe gives talks."]
    assert all(len(passage.text) <= 140 and passage.heading == "Founders" for passage in found)
    assert [passage.parts for passage in found] == [((0, None, 1, 1), (15, None, 2, 1)),
                                                    ((0, None, 2, 1), (34, None, 2, 3)), ((0, None, 2, 1), (34, None, 2, 5))]
    assert places(found)[3:] == [(None, 2, 1, "Omar Lind is a leader in finance."),
                                 (None, 2, 3, "Previously, he co-founded Tallyco, the first exchange of its kind."),
                                 (None, 2, 4, "Before that he was a trader."),
                                 (None, 2, 1, "Omar Lind is a leader in finance."), (None, 2, 5, "He gives talks.")]


def test_a_long_first_sentence_is_cut_between_words_to_begin_the_later_pieces_with(tmp_path, monkeypatch):
    monkeypatch.setattr(documents, "PASSAGE_CHARS", 140)
    monkeypatch.setattr(documents, "LEAD_CHARS", 30)
    found = documents.passages(written(tmp_path, "people.md", BIOGRAPHY + "\n"))
    assert [passage.text.splitlines()[0] for passage in found[1:]] == ["Omar Lind is a leader in ..."] * (len(found) - 1)
    assert len(found) >= 2 and all(len(passage.text) <= 140 for passage in found)


def test_a_paragraph_that_fits_a_passage_and_one_that_is_a_single_sentence_begin_with_nothing_more(tmp_path, monkeypatch):
    monkeypatch.setattr(documents, "PASSAGE_CHARS", 160)
    one_sentence = "The risks are these: " + "; ".join(f"({number}) a ruling that goes against us" for number in range(1, 9)) + "."
    found = documents.passages(written(tmp_path, "risks.md", "It is short. It fits.\n\n" + one_sentence + "\n"))
    assert "\n".join(passage.text for passage in found).count("The risks are these") == 1
    assert found[0].text.startswith("It is short. It fits.") and len(found) > 2


def test_the_dots_of_a_table_of_contents_are_three(tmp_path):
    """A contents page of thirteen lines was 1,700 characters of dots, in three passages; found for a
    question, it was hundreds of tokens of dots for the model to read."""
    found = documents.passages(written(tmp_path, "paper.txt", "Contents\n\n1. Introduction " + "." * 140 + " 2\n\n"
                                       "2. The challenges today" + "." * 90 + "6\n\nIt costs 3.50 dollars... or so.\n"))
    assert [passage.text for passage in found] == [
        "1. Introduction ... 2\n2. The challenges today ... 6\nIt costs 3.50 dollars... or so."]


def test_the_pages_and_paragraphs_of_a_pdf_are_counted_as_a_reader_counts_them(tmp_path):
    """The first page of the file is 1; a paragraph is counted from the top of its page, each item of
    a list as one; the headings, the running title and the page number are not counted."""
    html = ("<h1>1. Cover</h1><p>We insure the house. We insure the shed.</p><ul><li>Fences are not covered.</li>"
            "<li>Glass is covered.</li></ul>" + "<p>Filler to fill the page. It goes on and on.</p>" * 6
            + "<h1>2. What you pay</h1><p>The deductible is 750 dollars. Storm damage is 1,500 dollars.</p>")
    path = pdf(tmp_path / "policy.pdf", html, title="Home insurance", pages_numbered=True)
    assert pages_of(path) == 2
    found = places(documents.passages(path))
    assert found[:4] == [(1, 1, 1, "We insure the house."), (1, 1, 2, "We insure the shed."),
                         (1, 2, 1, "• Fences are not covered."), (1, 3, 1, "• Glass is covered.")]
    assert found[-2:] == [(2, found[-1][1], 1, "The deductible is 750 dollars."),
                          (2, found[-1][1], 2, "Storm damage is 1,500 dollars.")]
    first_on_page_two = next(place for place in found if place[0] == 2)
    assert first_on_page_two[1] == 1, "the paragraphs of each page are counted from 1"
    assert not any("Home insurance" in text or "Page" in text or "Cover" == text for *_, text in found)


def test_a_list_that_a_pdf_gives_as_one_block_is_read_item_by_item(tmp_path):
    """A whitepaper's lists came as one block each, "● A ... ● B ...", and a long one was cut in the
    middle of an item."""
    import pymupdf
    path = tmp_path / "list.pdf"
    document = pymupdf.open()
    page = document.new_page(width=400, height=300)
    page.insert_textbox((30, 30, 370, 200), "What to bring:\n● Walking boots, which are kept\nin the hall "
                        "cupboard.\n● A torch.\n● Dry socks.", fontsize=10, fontname="china-s")
    document.save(path)
    document.close()
    found = documents.passages(path)
    assert [passage.text for passage in found] == [
        "What to bring:\n● Walking boots, which are kept in the hall cupboard.\n● A torch.\n● Dry socks."]
    assert places(found) == [(1, 1, 1, "What to bring:"), (1, 2, 1, "● Walking boots, which are kept in the hall cupboard."),
                             (1, 3, 1, "● A torch."), (1, 4, 1, "● Dry socks.")]


# --- PDF -----------------------------------------------------------------------

def pdf(path: Path, html: str, title: str = "", pages_numbered: bool = False, heading: str = "") -> Path:
    """A PDF of `html` on small pages, with `title` at the top of every page
    and "Page n of N" at the bottom if asked for. `heading` is more CSS for
    its h1 headings, which are larger than the body and bold."""
    import pymupdf
    page = pymupdf.Rect(0, 0, 300, 260)
    story = pymupdf.Story(html=html, user_css="body { font-size: 10px; } h1 { font-size: 14px; %s } "
                                              "td { padding: 2px; border: 0.5px solid #777; }" % heading)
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
    # a hyphen before a capital is the word's own
    assert documents.passages(tmp_path / "car.pdf") == [
        Passage("", "You pay the first 500 dollars: the deductible. Cover starts in mid-March.")]


def a_pdf_of_lines(path, lines):
    import pymupdf
    with pymupdf.open() as document:
        document.new_page().insert_text((72, 72), "\n".join(lines))
        document.save(path)
    return documents.passages(path)[0].text


def test_a_hyphen_at_the_end_of_a_line_is_kept_when_the_document_writes_the_word_with_it(tmp_path):
    assert a_pdf_of_lines(tmp_path / "a.pdf", [
        "We plan for long-term growth. Every long-",
        "term plan is reviewed in March."]) == "We plan for long-term growth. Every long-term plan is reviewed in March."


def test_a_hyphen_at_the_end_of_a_line_is_kept_when_both_halves_are_words_of_the_document(tmp_path):
    assert a_pdf_of_lines(tmp_path / "a.pdf", [
        "The data is checked each night. A plan is driven by it: a data-",
        "driven plan."]) == "The data is checked each night. A plan is driven by it: a data-driven plan."


def test_a_hyphen_at_the_end_of_a_line_is_taken_out_when_the_document_writes_the_word_as_one(tmp_path):
    # "in" and "formation" are both words of it, and "information" is too
    assert a_pdf_of_lines(tmp_path / "a.pdf", [
        "The information is in the formation of the report. More in-",
        "formation follows."]) == "The information is in the formation of the report. More information follows."


def test_a_hyphen_between_capitals_or_numbers_at_the_end_of_a_line_is_the_words_own(tmp_path):
    assert a_pdf_of_lines(tmp_path / "a.pdf", [
        "She is the Co-",
        "Founder of an AI-",
        "driven firm, on a pay-as-you-",
        "go plan, in the top-",
        "10 of its kind."]) == "She is the Co-Founder of an AI-driven firm, on a pay-as-you-go plan, in the top-10 of its kind."


def test_what_the_document_does_not_tell_is_read_as_its_other_line_ends_are(tmp_path):
    # three that are a word's own hyphen and none that is a broken word: "know-how" is taken for one too
    kept = a_pdf_of_lines(tmp_path / "kept.pdf", [
        "A long term. A real time. A high rate. It is long-",
        "term, real-",
        "time and high-",
        "rate, with know-",
        "how."])
    assert kept == "A long term. A real time. A high rate. It is long-term, real-time and high-rate, with know-how."
    # one broken word among them, and what is not told is a broken word, as it always was
    broken = a_pdf_of_lines(tmp_path / "broken.pdf", [
        "A long term. A real time. The information. It is long-",
        "term, real-",
        "time in-",
        "formation, with deduct-",
        "ible."])
    assert broken == "A long term. A real time. The information. It is long-term, real-time information, with deductible."


def test_a_dash_at_the_end_of_a_line_is_not_a_hyphen(tmp_path):
    assert a_pdf_of_lines(tmp_path / "a.pdf", [
        "Cover starts in March -",
        "not before."]) == "Cover starts in March - not before."


# --- PDF: tables -----------------------------------------------------------------

def test_each_row_of_a_table_in_a_pdf_names_its_columns(tmp_path):
    html = ("<h1>What is included</h1><table>"
            "<tr><td>Cover</td><td>Included</td><td>Limit</td></tr>"
            "<tr><td>Damage to the car</td><td>yes</td><td>market value</td></tr>"
            "<tr><td>Breakdown and roadside assistance</td><td>no</td><td></td></tr></table>"
            "<p>Breakdown cover is not part of this policy.</p>")
    assert documents.passages(pdf(tmp_path / "car.pdf", html)) == [
        Passage("What is included", "Cover: Damage to the car; Included: yes; Limit: market value\n"
                                    "Cover: Breakdown and roadside assistance; Included: no\n"
                                    "Breakdown cover is not part of this policy.")]


def test_a_table_of_two_columns_in_a_pdf_is_read_as_names_and_what_belongs_to_them(tmp_path):
    html = ("<h1>Technical data</h1><table><tr><td>Heat output</td><td>24 kilowatts</td></tr>"
            "<tr><td>Fuel</td><td>natural gas</td></tr><tr><td>Notes</td><td></td></tr></table>")
    assert documents.passages(pdf(tmp_path / "boiler.pdf", html)) == [
        Passage("Technical data", "Heat output: 24 kilowatts\nFuel: natural gas\nNotes")]


def ruled(page, top: float, rows: list[list[str]], widths: tuple = (40, 90, 110)) -> None:
    """Draws a table on `page` from `top` down: every cell with lines around it."""
    for number, cells in enumerate(rows):
        left = 30
        for cell, width in zip(cells, widths):
            page.draw_rect((left, top + 16 * number, left + width, top + 16 * number + 16), width=0.5)
            page.insert_text((left + 3, top + 16 * number + 11), cell, fontsize=9)
            left += width


CODES = [["Code", "What it means", "What to do"], ["F1", "Low pressure", "Top the pressure up"], ["F2", "No flame", "Press reset"]]
MORE_CODES = [["F5", "Overheated", "Wait thirty minutes"], ["F7", "Fan fault", "Call an engineer"]]
CODES_READ = ["Code: F1; What it means: Low pressure; What to do: Top the pressure up",
              "Code: F2; What it means: No flame; What to do: Press reset"]
MORE_CODES_READ = ["Code: F5; What it means: Overheated; What to do: Wait thirty minutes",
                   "Code: F7; What it means: Fan fault; What to do: Call an engineer"]


def two_pages(path: Path, second: list[list[str]], widths: tuple = (40, 90, 110), before: str = "") -> Path:
    """A PDF with the CODES table at the foot of its first page and the table
    `second` at the top of the next one, after the line `before` if there is
    one. Both pages have a running title and a page number."""
    import pymupdf
    with pymupdf.open() as document:
        for number in (1, 2):
            page = document.new_page(width=300, height=260)
            page.insert_text((30, 20), "Calder Heating - User guide", fontsize=8)
            page.insert_text((30, 250), f"Page {number} of 2", fontsize=8)
        document[0].insert_text((30, 60), "When something is wrong the display shows a code.", fontsize=9)
        ruled(document[0], 170, CODES)
        if before:
            document[1].insert_text((30, 50), before, fontsize=9)
        ruled(document[1], 60, second, widths)
        document[1].insert_text((30, 200), "If a code comes back, call an engineer.", fontsize=9)
        document.save(path)
    return path


def test_a_table_that_goes_on_over_the_page_is_one_table(tmp_path):
    assert documents.passages(two_pages(tmp_path / "boiler.pdf", MORE_CODES)) == [Passage("", "\n".join([
        "When something is wrong the display shows a code.", *CODES_READ, *MORE_CODES_READ,
        "If a code comes back, call an engineer."]))]


def test_the_names_of_the_columns_said_again_on_the_next_page_are_not_a_row(tmp_path):
    found = documents.passages(two_pages(tmp_path / "boiler.pdf", [CODES[0]] + MORE_CODES))
    assert found[0].text.split("\n")[1:-1] == CODES_READ + MORE_CODES_READ


def test_a_table_on_the_next_page_with_other_columns_is_another_table(tmp_path):
    parts = [["Part", "Number", "Price", "In stock"], ["Fan", "CA-204", "85 dollars", "yes"]]
    found = documents.passages(two_pages(tmp_path / "boiler.pdf", parts, widths=(50, 60, 70, 60)))
    assert found[0].text.split("\n")[1:-1] == CODES_READ + ["Part: Fan; Number: CA-204; Price: 85 dollars; In stock: yes"]


def test_a_table_after_other_text_on_the_next_page_is_another_table(tmp_path):
    parts = [["Part", "Number", "Price"], ["Fan", "CA-204", "85 dollars"]]
    found = documents.passages(two_pages(tmp_path / "boiler.pdf", parts, before="Parts you can order yourself:"))
    assert found[0].text.split("\n")[1:-1] == CODES_READ + ["Parts you can order yourself:", "Part: Fan; Number: CA-204; Price: 85 dollars"]


def test_boxes_that_are_not_a_table_are_read_as_the_text_in_them(tmp_path):
    import pymupdf
    with pymupdf.open() as document:
        page = document.new_page(width=300, height=260)
        page.draw_rect((25, 45, 280, 85), width=0.5)                        # a box around a paragraph
        page.insert_text((30, 60), "If you smell gas, leave the house\nand call 0800 555 0111.", fontsize=9)
        ruled(page, 120, [["Helpline", "555 0148", "Monday to Saturday"]])  # one row: nothing names its columns
        document.save(tmp_path / "boiler.pdf")
    assert documents.passages(tmp_path / "boiler.pdf") == [
        Passage("", "If you smell gas, leave the house and call 0800 555 0111.\nHelpline 555 0148 Monday to Saturday")]


def test_two_tables_on_one_page_are_two_tables(tmp_path):
    import pymupdf
    with pymupdf.open() as document:
        page = document.new_page(width=300, height=260)
        ruled(page, 50, CODES)
        ruled(page, 130, [["Part", "Number", "Price"], ["Fan", "CA-204", "85 dollars"]])
        document.save(tmp_path / "boiler.pdf")
    assert documents.passages(tmp_path / "boiler.pdf") == [
        Passage("", "\n".join(CODES_READ + ["Part: Fan; Number: CA-204; Price: 85 dollars"]))]


def test_a_title_that_changes_sides_from_page_to_page_is_left_out_too(tmp_path):
    import pymupdf
    with pymupdf.open() as document:
        for number in range(1, 5):
            page = document.new_page(width=300, height=260)
            page.insert_text((30 if number % 2 else 180, 20), "Northgate Mutual", fontsize=8)
            page.insert_text((30, 120), f"Section {number} says what is covered.", fontsize=9)
        document.save(tmp_path / "policy.pdf")
    assert documents.passages(tmp_path / "policy.pdf") == [
        Passage("", "\n".join(f"Section {number} says what is covered." for number in range(1, 5)))]


def test_a_pdf_that_needs_a_password_is_refused_with_the_reason(tmp_path):
    import pymupdf
    with pymupdf.open() as document:
        document.new_page().insert_text((72, 72), "The code is 2749.")
        document.save(tmp_path / "locked.pdf", encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="open sesame", owner_pw="owner")
    with pytest.raises(Unreadable, match="^it is protected by a password$"):
        documents.passages(tmp_path / "locked.pdf")


# --- PDF: pages that are pictures --------------------------------------------------

def as_pictures(path: Path, pages: tuple = ()) -> Path:
    """The PDF at `path` with a picture of each page in place of the page
    (only the pages numbered in `pages`, from 0, if any are given), as a
    scanner writes it. The PDF as it was is kept beside it, "<name>.typed.pdf"."""
    import pymupdf
    typed = path.with_suffix(".typed.pdf")
    path.rename(typed)
    with pymupdf.open(typed) as document, pymupdf.open() as scan:
        for number, page in enumerate(document):
            if pages and number not in pages:
                scan.insert_pdf(document, from_page=number, to_page=number)
            else:
                scan.new_page(width=page.rect.width, height=page.rect.height).insert_image(
                    page.rect, pixmap=page.get_pixmap(dpi=100))
        scan.save(path)
    return path


@pytest.fixture()
def recognised(monkeypatch):
    """Stands in for Tesseract: a page that is a picture is "read" from the
    PDF it is a picture of. The numbers of the pages asked for are returned."""
    import pymupdf
    asked = []

    def read(page, flags):
        asked.append(page.number)
        with pymupdf.open(Path(page.parent.name).with_suffix(".typed.pdf")) as typed:
            return typed[page.number].get_text("dict", flags=flags)["blocks"]

    monkeypatch.setattr(documents, "_recognised", read)
    return asked


def test_a_pdf_whose_pages_are_pictures_is_read_with_the_text_recognition(tmp_path, recognised, capsys):
    scan = as_pictures(pdf(tmp_path / "policy.pdf", POLICY))
    assert documents.passages(scan) == [
        Passage("1. Buildings", "We insure the house itself, the garage and the shed. The most we will pay to rebuild "
                                "the house is 420,000 dollars.\nFences are not covered against storm damage."),
        Passage("2. What you pay", "The deductible is 750 dollars for every claim, except storm damage, where it is "
                                   "1,500 dollars."),
    ]
    assert recognised == [0]
    assert capsys.readouterr().out == "[documents] policy.pdf: 1 of 1 pages are pictures; their text was read with Tesseract\n"


def test_only_the_pages_that_are_pictures_are_recognised(tmp_path, recognised, capsys):
    paragraphs = [f"Paragraph {number} of the policy says what is covered and what is not, in a few plain words." for number in range(1, 13)]
    path = pdf(tmp_path / "policy.pdf", "<h1>Cover</h1>" + "".join(f"<p>{text}</p>" for text in paragraphs),
               title="Northgate Mutual - Home policy", pages_numbered=True)
    assert pages_of(path) == 3
    said = "\n".join(passage.text for passage in documents.passages(as_pictures(path, pages=(0, 2))))
    assert said.split("\n") == paragraphs, "every paragraph once, in order, and what is repeated on the pages left out"
    assert recognised == [0, 2]
    assert "2 of 3 pages are pictures" in capsys.readouterr().out


def test_a_page_with_a_picture_and_text_of_its_own_is_read_as_it_is(tmp_path, recognised, capsys):
    import pymupdf
    text = ("The boiler must be serviced every twelve months by a registered gas engineer, or the warranty ends. "
            "A service takes about an hour.")
    assert len(text) >= documents.SCAN_TEXT_CHARS
    path = pdf(tmp_path / "boiler.pdf", f"<p>{text}</p>")
    with pymupdf.open(path) as document:
        logo = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 40, 40))
        logo.clear_with(90)
        document[0].insert_image((220, 5, 260, 45), pixmap=logo)
        document.save(tmp_path / "with_logo.pdf")
    assert documents.passages(tmp_path / "with_logo.pdf") == [Passage("", text)]
    assert recognised == [] and capsys.readouterr().out == ""


def test_a_scanner_s_few_words_on_a_page_do_not_make_it_a_page_of_text(tmp_path, recognised):
    import pymupdf
    scan = as_pictures(pdf(tmp_path / "policy.pdf", POLICY))
    with pymupdf.open(scan) as document:
        document[0].insert_text((30, 255), "Scanned by OfficeScan 3", fontsize=6)
        document.save(tmp_path / "stamped.pdf")
    (tmp_path / "policy.typed.pdf").rename(tmp_path / "stamped.typed.pdf")
    assert [passage.heading for passage in documents.passages(tmp_path / "stamped.pdf")] == ["1. Buildings", "2. What you pay"]
    assert recognised == [0]


def blocks_of(*texts: str) -> list[dict]:
    """Blocks as Tesseract gives them: each of `texts` a block, a line of the
    text a line of the block, 48 letters to the width of the page, and the
    size of the type a guess."""
    return [{"bbox": (40, 60 + 40 * number, 40 + 5 * min(max(len(line) for line in text.split("\n")), 48), 90 + 40 * number),
             "lines": [{"spans": [{"text": line, "size": 9 + 4.5 * (number % 2), "flags": 0}]} for line in text.split("\n")]}
            for number, text in enumerate(texts)]


@pytest.mark.parametrize("line, is_heading", [
    ("Deductibles", True),
    ("1. Your policy at a glance", True),
    ("What is included", True),
    ("You pay the first 500 dollars.", False),
    ("Cover | Included | Limit", False),            # what is left of a row of a table
    ("then press reset", False),                    # the end of a sentence, set apart
    ("_ then press reset", False),
    ("Calder Heating helpline:", False),
    ("The deductible on this policy is 500 dollars for every claim for damage, fire or theft", False),
    ("Send the claim form to the court within fourteen", False),      # from side to side: the first line of a paragraph
    ("Fire and\ntheft", False),                     # two lines
])
def test_on_a_page_that_is_a_picture_a_heading_is_told_by_its_words(tmp_path, monkeypatch, line, is_heading):
    scan = as_pictures(pdf(tmp_path / "car.pdf", "<p>.</p>"))
    first = "Harbour Line Insurance. Policy number HL-20-883154."
    monkeypatch.setattr(documents, "_recognised", lambda page, flags: blocks_of(first, line, "It is paid monthly."))
    said = " ".join(line.replace("|", " ").split())
    assert documents.passages(scan) == ([Passage("", first), Passage(said, "It is paid monthly.")] if is_heading
                                        else [Passage("", f"{first}\n{said}\nIt is paid monthly.")])


def test_the_size_of_type_guessed_on_a_picture_does_not_change_what_a_heading_is_on_the_other_pages(tmp_path, monkeypatch):
    import pymupdf
    path = pdf(tmp_path / "policy.pdf", POLICY, heading="font-weight: normal;")       # its headings are told by their size alone
    with pymupdf.open(path) as document:
        page = document.new_page()
        page.insert_image(page.rect, pixmap=document[0].get_pixmap(dpi=50))
        document.save(tmp_path / "with_scan.pdf")
    more = " ".join(["The agent wrote this page by hand and it was scanned."] * 12)      # most of the document, in "large type"
    monkeypatch.setattr(documents, "_recognised", lambda page, flags: blocks_of("Notes.", more))
    assert [passage.heading for passage in documents.passages(tmp_path / "with_scan.pdf")][:2] == ["1. Buildings", "2. What you pay"]


def test_a_pdf_of_pictures_with_no_words_in_them_is_refused(tmp_path, monkeypatch):
    scan = as_pictures(pdf(tmp_path / "photo.pdf", "<p>.</p>"))
    monkeypatch.setattr(documents, "_recognised", lambda page, flags: [])
    with pytest.raises(Unreadable, match="^there is no text in it$"):
        documents.passages(scan)


def test_a_scan_is_refused_with_the_reason_where_the_text_recognition_is_not_installed(tmp_path, monkeypatch):
    monkeypatch.setattr(documents, "TESSDATA_DIR", tmp_path / "tessdata")
    with pytest.raises(Unreadable, match="^it is a scan, and the text recognition is not installed$"):
        documents.passages(as_pictures(pdf(tmp_path / "policy.pdf", POLICY)))


def page_with_rules(crooked: float = 0.0, grain: float = 0.0, ink: int = 40):
    """A picture of a page, 600 by 500 dots: paper at 230, three words of
    text, and a box ruled around them with a line across it and one down."""
    import numpy
    page = numpy.full((500, 600), 230.0)
    words = numpy.zeros(page.shape, bool)
    for left in (80, 200, 320):                       # a "word": strokes no longer than a letter is wide
        for stroke in range(0, 60, 9):
            words[150:175, left + stroke:left + stroke + 4] = True
            words[150:154, left + stroke:left + stroke + 9] = True
    rules = numpy.zeros(page.shape, bool)
    across = numpy.arange(600)
    for top in (100, 200, 300):
        rows = (top + (across - 50) * numpy.tan(numpy.radians(crooked))).round().astype(int)
        for thick in range(3):
            rules[rows[50:550] + thick, across[50:550]] = True
    for left in (50, 300, 547):
        rules[100:303, left:left + 3] = True
    page[words] = 40
    page[rules] = ink
    if grain:
        page += numpy.random.default_rng(3).normal(0, grain, page.shape)
    return numpy.clip(page, 0, 255).astype(numpy.uint8), words, rules


@pytest.mark.parametrize("crooked, grain, ink", [(0.0, 0.0, 40), (0.6, 6.0, 60), (1.5, 14.0, 150)])
def test_the_lines_ruled_on_a_page_are_taken_out_of_its_picture_and_the_words_are_left(crooked, grain, ink):
    page, words, rules = page_with_rules(crooked, grain, ink)
    clean = documents._without_rules(page)
    assert clean.shape == page.shape and clean.dtype == page.dtype
    assert (clean[rules & ~words] > 200).mean() > 0.97, "the rules are the colour of the paper"
    near = rules.copy()                               # a rule, or within five dots of one
    for by in range(1, 6):
        near[by:] |= rules[:-by]
        near[:-by] |= rules[by:]
    for by in range(1, 6):
        near[:, by:] |= near[:, :-by].copy()
        near[:, :-by] |= near[:, by:].copy()
    assert (clean == page)[~near].all(), "the words and the rest of the page are as they were"


def test_a_line_shorter_than_a_rule_is_left_in_the_picture():
    import numpy
    page = numpy.full((300, 400), 230, numpy.uint8)
    page[100:103, 50:50 + documents.RULE_DOTS - 5] = 40         # a long dash, the stroke of a letter in a headline
    page[150:150 + documents.RULE_DOTS - 5, 200:203] = 40
    assert (documents._without_rules(page) == page).all()
    page[100:103, 50:50 + documents.RULE_DOTS] = 40
    page[150:150 + documents.RULE_DOTS, 200:203] = 40
    assert (documents._without_rules(page) > 200).all()


def test_a_line_that_runs_to_the_edge_of_the_picture_is_taken_out_too():
    import numpy
    page = numpy.full((documents.RULE_DOTS, 400), 230, numpy.uint8)       # no taller than a rule is long
    page[40:42, :] = 40
    page[:, 0:2] = 40
    page[:, 398:400] = 40
    assert (documents._without_rules(page) > 200).all()
    for height in (documents.RULE_DOTS - 5, 20):                          # too low for a rule to run down it
        low = numpy.full((height, 400), 230, numpy.uint8)
        low[:, 100:102] = 40
        assert (documents._without_rules(low) == low).all()


# --- PDF: scans, read by Tesseract --------------------------------------------------

tesseract = pytest.mark.skipif(not TESSERACT, reason="Tesseract's data is not in models/tessdata (tools/simulate/setup.sh downloads it)")


@tesseract
def test_tesseract_reads_a_scan(tmp_path, capsys):
    sys.path.insert(0, str(HOUSEHOLD))
    from make_documents import as_scan
    html = ("<h1>What you can claim</h1><p>You can claim what jury service costs you, up to the amounts below.</p><table>"
            "<tr><td>What</td><td>The most you can claim</td></tr>"
            "<tr><td>Loss of earnings</td><td>64.95 dollars a day</td></tr>"
            "<tr><td>Travel by car</td><td>31 cents a mile</td></tr></table>"
            "<p>Send the claim form to the court within fourteen days.</p>")
    scan = pdf(tmp_path / "summons.pdf", html)
    as_scan(scan)
    (passage,) = documents.passages(scan)
    assert passage.heading == "What you can claim"
    said = " ".join(passage.text.split())
    for line in ("You can claim what jury service costs you, up to the amounts below.", "What The most you can claim",
                 "Loss of earnings 64.95 dollars a day", "Travel by car 31 cents a mile",
                 "Send the claim form to the court within fourteen days."):
        assert line in said
    assert capsys.readouterr().out == "[documents] summons.pdf: 1 of 1 pages are pictures; their text was read with Tesseract\n"


@tesseract
def test_tesseract_says_where_on_the_page_the_words_are(tmp_path):
    """So that what is repeated at the top and the bottom of the pages is left out of a scan too."""
    paragraphs = [f"Paragraph {number} of the policy says what is covered and what is not, in a few plain words." for number in range(1, 13)]
    path = pdf(tmp_path / "policy.pdf", "<h1>Cover</h1>" + "".join(f"<p>{text}</p>" for text in paragraphs),
               title="Northgate Mutual - Home policy", pages_numbered=True)
    found = documents.passages(as_pictures(path))
    assert {passage.heading for passage in found} == {"Cover"}
    assert " ".join(" ".join(passage.text for passage in found).split()) == " ".join(paragraphs)


@tesseract
def test_tesseract_loses_words_in_a_table_whose_lines_are_left_in_the_picture(tmp_path, monkeypatch):
    """What taking the rules out is for. If this fails, Tesseract has learnt
    to read ruled tables and _without_rules can go."""
    monkeypatch.setattr(documents, "_without_rules", lambda grey: grey)
    read = " ".join(passage.text for passage in documents.passages(HOUSEHOLD / "documents" / "jury_summons.pdf"))
    assert "You are summoned to serve as a juror at Fairhaven Crown Court" in read
    assert "Travel by car 31 cents a mile" not in read


# --- the install's check that the text recognition runs (setup/check_board_env.py) ---------

@pytest.fixture()
def board_check():
    sys.path.insert(0, str(REPO / "setup"))
    try:
        import check_board_env
    finally:
        sys.path.pop(0)
    return check_board_env


@tesseract
def test_the_board_check_reads_a_picture_of_a_line_of_text(board_check, capsys):
    report = board_check.Report()
    board_check.check_text_recognition_runs(report, str(documents.TESSDATA_DIR / "eng.traineddata"), REPO)
    assert report.missing == 0
    assert capsys.readouterr().out == "ok       text recognition runs\n"


def test_the_board_check_fails_when_the_picture_is_read_wrong(board_check, monkeypatch, capsys):
    monkeypatch.setattr(documents, "_recognised", lambda page, flags: blocks_of("The alarm code is 2149."))
    report = board_check.Report()
    board_check.check_text_recognition_runs(report, __file__, REPO)
    assert report.missing == 1
    assert capsys.readouterr().out == ("MISSING  text recognition runs: it read 'The alarm code is 2149.' "
                                       "in a picture of 'The alarm code is 2749.'\n")


def test_the_board_check_fails_with_the_reason_when_the_picture_cannot_be_read(board_check, monkeypatch, tmp_path, capsys):
    (tmp_path / "eng.traineddata").write_bytes(b"an error page, not Tesseract's data\n")
    monkeypatch.setattr(documents, "TESSDATA_DIR", tmp_path)
    report = board_check.Report()
    board_check.check_text_recognition_runs(report, str(tmp_path / "eng.traineddata"), REPO)
    assert report.missing == 1
    assert capsys.readouterr().out.startswith("MISSING  text recognition runs: Unreadable: it is damaged, or is not a .pdf file")


def test_the_board_check_says_nothing_more_of_data_that_is_not_there(board_check, tmp_path, capsys):
    report = board_check.Report()
    board_check.check_text_recognition_runs(report, str(tmp_path / "eng.traineddata"), REPO)
    assert report.missing == 0 and capsys.readouterr().out == ""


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

def household_documents() -> list[Path]:
    """The documents of the household; without Tesseract's data, all but the scans."""
    return [path for path in sorted((HOUSEHOLD / "documents").iterdir()) if TESSERACT or path.name not in SCANS]


def test_every_fact_the_household_questions_ask_for_survives_the_reading():
    """Each question names words that a found passage must have. They are in
    a passage of the file as it is read, whole: not cut in two, not lost in a table."""
    sys.path.insert(0, str(REPO / "tools" / "simulate"))
    from simulate import plain
    read = {path.name: [plain(f"{passage.heading} {passage.text}") for passage in documents.passages(path)]
            for path in household_documents()}
    assert len(read) == 20 - len(SCANS) * (not TESSERACT) and all(read.values())
    entries = json.loads((HOUSEHOLD / "questions.json").read_text())
    asked = 0
    for question in (question for entry in entries for question in (entry if isinstance(entry, list) else [entry])):
        if "passage" in question:
            files = question["source"] if isinstance(question["source"], list) else [question["source"]]
            if not all(file in read for file in files):
                continue
            assert any(plain(question["passage"]) in passage for file in files for passage in read[file]), question["ask"]
            asked += 1
    assert asked >= 130


def test_the_household_documents_are_cut_within_the_limit():
    for path in household_documents():
        found = documents.passages(path)
        assert all(0 < len(passage.text) <= documents.PASSAGE_CHARS for passage in found), path.name
        assert all(passage.text == passage.text.strip() and "\n\n" not in passage.text for passage in found), path.name
        if path.suffix != ".txt" or path.name in ("household_notes.txt", "garden_notes.txt"):
            assert sum(bool(passage.heading) for passage in found) >= len(found) - 1, f"{path.name}: passages have headings"
