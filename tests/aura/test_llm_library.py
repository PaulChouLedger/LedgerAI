"""Tests for the user's documents as the answering code asks for them (aura/llm/library.py): the
search the engine holds, and the listing the upload page shows.

The ingest (aura/ingest/) runs for real on files of the test's own and the search asks it through
ingest/api.py, both with a stand-in for the embedding model (two texts are as close as the words
they share). The cases are those the search of before was held to (tests/aura/test_rag_index.py).

Limit: what the real embedding model finds, no test here says; tools/simulate/ask.py --search does.

Run:  .venv/bin/python -m pytest tests/aura/test_llm_library.py -q
"""

import inspect
import math
import re
import types

import pytest

from ingest_stand_ins import REPO, Words, put

from ingest import run, store                            # noqa: E402
from ingest.records import READY, Cut                    # noqa: E402
from llm import library                                  # noqa: E402
from llm.library import Found, Search, as_listed, listing  # noqa: E402
from llm import maps                                     # noqa: E402

PLUMBER = "Tradespeople\n\nThe plumber is Dev Okafor, 555 0177.\n"
ALARM = "Alarm\n\nThe burglar alarm is by the front door. The code is 2749.\n"
HOUSE = (PLUMBER + "\n" + ALARM + "\nPaint\n\nThe living room walls are Slate Mist. The front door is Deep Juniper.\n")
MANUAL = "".join(f"{word.capitalize()} valve\n\nThe {word} valve is opened with the {word} key.\n\n"
                 for word in "red blue green grey black white brown pink amber olive teal plum".split())
ALARM_CODE = "what is the code of the burglar alarm"


@pytest.fixture
def data(tmp_path):
    (tmp_path / "input").mkdir()
    return tmp_path


@pytest.fixture
def ingest(data):
    one = run.Ingest(data, Words())
    yield one
    one.close()


def search_of(data) -> Search:
    return Search(data, Words())


# --- What is found ----------------------------------------------------------------------------

def test_the_closest_passages_come_first_with_where_they_are_from(data, ingest):
    put(data, "household_notes.txt", HOUSE)
    ingest.sync()
    found = search_of(data).find(ALARM_CODE, most=2, least_score=0.0)
    assert [passage.heading for passage in found] == ["Alarm", "Paint"]
    assert found[0] == Found("household_notes.txt", "Alarm", "The burglar alarm is by the front door. The code is 2749.",
                             found[0].score)
    assert 0.5 < found[0].score <= 1.0 and found[0].score > found[1].score > 0
    assert found[0].parts, "it says where it stands in its document"


def test_a_single_unlabelled_record_is_searchable_after_ingest_with_its_source(data, ingest):
    import openpyxl
    book = openpyxl.Workbook()
    book.active.title = "Workshop"
    book.active.append(["Radiator valve", 31])
    book.save(data / "input/scan.xlsx")
    ingest.sync()
    search = search_of(data)
    found = search.by_words("radiator valve", 2, 0.8)
    assert len(found) == 1
    assert (found[0].file, found[0].heading, found[0].text) == (
        "scan.xlsx", "Workshop", "Column A: Radiator valve; Column B: 31")
    assert found[0].parts and search.facts_of("scan.xlsx")["sheet_layout"]


def test_no_more_passages_than_asked_for_and_none_under_the_score(data, ingest):
    put(data, "household_notes.txt", HOUSE)
    ingest.sync()
    search = search_of(data)
    assert len(search.find(ALARM_CODE, most=3, least_score=0.0)) == 3
    assert len(search.find(ALARM_CODE, most=1, least_score=0.0)) == 1
    best = search.find(ALARM_CODE, most=3, least_score=0.0)[0].score
    assert [passage.heading for passage in search.find(ALARM_CODE, most=3, least_score=best)] == ["Alarm"], \
        "a passage that scores exactly the least is kept"
    assert search.find(ALARM_CODE, most=3, least_score=best + 0.01) == []
    assert search.find("zebra", most=3, least_score=0.1) == []


def test_the_passages_that_have_a_number_are_those_that_have_it_whole(data, ingest):
    """For following a number from one document to another (llm/engine.py, _linked)."""
    put(data, "invoice.txt", "Invoice\n\nInvoice INV-1201, for matter M-2063.\n")
    put(data, "letter.txt", "Engagement\n\nMatter M-2063: the grant application.\n")
    put(data, "other.txt", "Others\n\nMatter M-20634 and matter M-2063-2 are other matters.\n")
    ingest.sync()
    search = search_of(data)
    assert sorted(passage.file for passage in search.having("M-2063", 5)) == ["invoice.txt", "letter.txt"]
    assert [passage.file for passage in search.having("M-2063-2", 5)] == ["other.txt"]
    assert len(search.having("M-2063", 1)) == 1 and search.having("INV-9999", 5) == []


def test_before_there_is_a_document_nothing_is_found(data):
    search = search_of(data)
    assert search.find("plumber", most=3, least_score=0.0) == []
    assert search.by_words("plumber", most=3, within=0.8) == []
    assert search.has_of_its_words("plumber") == 0.0
    assert search.rare_words_together("plumber", 0.02, 3) == 0
    assert search.all_of("household_notes.txt", "plumber", 8) == []
    assert search.how_many_of("household_notes.txt") == 0
    assert search.their_list("Which documents do I have?") is None
    assert search.facts_of("household_notes.txt") == {} and search.map_of("household_notes.txt") == {}
    assert search.in_short("household_notes.txt", 6000) is None and search.begins("household_notes.txt", "Alarm") == []
    assert search_of(data / "nothing here yet").ready() == 0


def test_all_of_a_short_document_is_given_in_its_order_with_how_close_each_passage_is(data, ingest):
    """For what asks for the whole of something (llm/engine.py, WHOLE): the passages that score best are
    a part of it."""
    put(data, "household_notes.txt", HOUSE)
    put(data, "other.txt", "Garden\n\nThe burglar alarm of the shed has the code 1188.\n")
    ingest.sync()
    search = search_of(data)
    whole = search.all_of("household_notes.txt", ALARM_CODE, 3)
    assert [passage.heading for passage in whole] == ["Tradespeople", "Alarm", "Paint"]
    assert whole[1].score > whole[0].score and whole[1].score > whole[2].score
    best = search.find(ALARM_CODE, most=1, least_score=0.0)[0]
    assert whole[1] == best and whole[1].score == pytest.approx(best.score)
    assert search.how_many_of("household_notes.txt") == 3 and search.how_many_of("other.txt") == 1
    # a document with more passages than that is not given, nor one that is not there
    assert search.all_of("household_notes.txt", ALARM_CODE, 2) == []
    assert search.all_of("nothing.txt", "alarm", 8) == [] and search.how_many_of("nothing.txt") == 0
    # what says what the documents are (llm/about.py) is no passage of a document
    assert all(passage.file == "household_notes.txt" for passage in whole)


def test_the_search_says_how_close_an_answer_is_to_each_passage_it_was_given(data, ingest):
    """For which passages an answer rests on (ingest/memory/thread.py): the scores they were found
    with are of the question."""
    put(data, "household_notes.txt", HOUSE)
    ingest.sync()
    search = search_of(data)
    given = search.find("plumber Dev Okafor", most=3, least_score=0.0)
    assert given[0].heading == "Tradespeople"
    the_list = Found("Your documents", "", "You have one document.", 0.4)
    close = search.close_to("The code of the burglar alarm is 2749.", [*given, the_list])
    by_heading = {passage.heading: score for passage, score in zip(given, close)}
    assert by_heading["Alarm"] > by_heading["Tradespeople"] and by_heading["Alarm"] > by_heading["Paint"]
    assert close[-1] == 0.4, "what is no passage of a document keeps the score it came with"
    assert [passage.score for passage in given] == sorted((passage.score for passage in given), reverse=True), "and they are as they were"
    assert search.close_to("Anything.", []) == []


def test_the_search_says_which_day_a_date_in_the_passages_is(data, ingest):
    """ingest/days.py works it out from the document; the engine tells her with the passages."""
    put(data, "mail.txt", "Date: Monday 9 March 2026, 08:42\n\nCould you send me the receipts by Friday of next week?\n")
    put(data, "household_notes.txt", HOUSE)
    ingest.sync()
    search = search_of(data)
    given = search.find("receipts by Friday", most=3, least_score=0.0)
    assert search.days_of(given) == [("mail.txt", "Friday of next week", "Friday 20 March 2026")]
    assert search.days_of([Found("Your documents", "", "You have two documents.", 0.4)]) == [] and search.days_of([]) == []


def test_the_search_says_what_a_question_names_and_gives_the_passages_that_have_it(data, ingest):
    """ingest/named.py says which things a question names and ingest/entities.py which names are
    one thing; the engine gives the passages that have it under another name after its own."""
    put(data, "yard.md", "Korda Boatworks is run by Ottilie Brandis. Our accountant is Wilhelmina Korda of Upper Wick.\n")
    put(data, "letter.txt", "Our fee for the accounts is 1,900 this year, payable in April.\n\nYours sincerely,\n\nW. Korda\nPartner\n")
    put(data, "household_notes.txt", HOUSE)
    ingest.sync()
    search = search_of(data)
    asked = "What is the fee of Wilhelmina Korda?"
    [named] = search.named(asked)
    assert (named.name, named.heard) == ("Wilhelmina Korda", False)
    own = [passage for passage in search.find(asked, most=6, least_score=0.0) if passage.file == "yard.md"]
    more = search.of_the_named([named], asked, own, 3, 6)
    assert [passage.file for passage in more] == ["letter.txt"] and more[0].score > 0 and more[0].id
    assert search.written_as(more, [named]) == [], "a name with her own word in it says itself whose it is"
    # what it has already is not given again, and no more than asked for
    assert search.of_the_named([named], asked, own + more, 3, 6) == [] and search.of_the_named([named], asked, [], 1, 6)[0].file in (
        "yard.md", "letter.txt") and len(search.of_the_named([named], asked, [], 1, 6)) == 1
    # a thing that stands in more passages than that brings none
    assert search.of_the_named([named], asked, own, 3, 1) == []
    assert search.named("What is the capital of Norway?") == [] and search.of_the_named([], asked, own, 3, 6) == []


def test_the_search_gives_the_nearest_of_a_things_own_documents_and_of_all_the_others(data, ingest):
    """ingest/named.py says which documents are a thing's own; the engine searches each side of a
    question that sets two things side by side among its own."""
    put(data, "yard.md", "# Korda Boatworks\n\nKorda Boatworks is run by Ottilie Brandis.\n\n# The figures\n\nTurnover in 2025 was 230,000.\n")
    put(data, "household_notes.txt", HOUSE)
    ingest.sync()
    search = search_of(data)
    asked = "Which has the higher turnover, my firm or Korda Boatworks?"
    [named] = search.named(asked)
    assert named.files == ("yard.md",)
    its = search.of_a_side(asked, named.files, False, [], 2)
    assert [passage.file for passage in its] == ["yard.md", "yard.md"] and its[0].score >= its[1].score and its[0].id
    assert search.of_a_side(asked, named.files, False, its[:1], 2) == its[1:], "what it has is not given again"
    mine = search.of_a_side(asked, named.files, True, [], 2)
    assert mine and all(passage.file == "household_notes.txt" for passage in mine)


def test_the_words_of_a_question_are_asked_of_the_documents_passages(data, ingest):
    put(data, "household_notes.txt", HOUSE)
    ingest.sync()
    search = search_of(data)
    assert [passage.heading for passage in search.by_words(ALARM_CODE, most=4, within=0.8)] == ["Alarm"]
    assert [passage.heading for passage in search.by_words(ALARM_CODE, 4, 0.8, ("household_notes.txt",))] == ["Alarm"]
    assert search.by_words(ALARM_CODE, 4, 0.8, ("another.txt",)) == [], "within a document it is not in, nothing"
    assert search.has_of_its_words(ALARM_CODE) == pytest.approx(1.0)
    assert 0 < search.has_of_its_words("What is the code of the safe at the bank?") < 1, "the code, and no safe or bank"
    assert search.has_of_its_words("Thank you.") == 0.0
    assert search.rare_words_together(ALARM_CODE, 0.02, 3) >= 2
    assert search.rare_words_together("How many days are in a year?", 0.02, 3) == 0
    by_meaning = {passage.heading: passage.score for passage in search.find(ALARM_CODE, most=9, least_score=0.0)}
    found = search.by_words(ALARM_CODE, most=4, within=0.0)
    assert [passage.score for passage in found] == pytest.approx([by_meaning[passage.heading] for passage in found]), \
        "what is found by words has the embedding model's score"


def test_a_question_asked_for_by_meaning_and_then_by_words_is_embedded_once(data, ingest):
    put(data, "household_notes.txt", HOUSE)
    put(data, "manual.txt", MANUAL)             # ... also with something written about a document, which is scored too
    ingest.sync()
    asked = Words()
    search = Search(data, asked)
    search.ready()
    asked.texts.clear()
    search.find("Who is the plumber?", most=2, least_score=0.0)
    search.by_words("Who is the plumber?", most=4, within=0.8)
    search.their_list("Who is the plumber?")
    search.all_of("household_notes.txt", "Who is the plumber?", 8)
    assert asked.texts == [["Who is the plumber?"]]


TEAM = ("The team\n\nAnn Reed is an engineer. She runs Northwind.\n\n"
        "Ben Ortiz is a builder of bridges. " + " ".join(f"He built the bridge at mile {mile} in a year." for mile in range(1, 31))
        + "\n\nCara Lund is a lawyer of note.\n\n"
        "Paint\n\nThe living room walls are Slate Mist.\n")


def test_the_search_says_how_each_paragraph_under_a_heading_begins(data, ingest):
    """In the document's order, each once: a long paragraph is in several passages."""
    put(data, "northwind.txt", TEAM)
    ingest.sync()
    search = search_of(data)
    assert search.how_many_of("northwind.txt") > 3, "the long paragraph is cut"
    assert search.begins("northwind.txt", "The team") == [
        (None, 1, "Ann Reed is an engineer."), (None, 2, "Ben Ortiz is a builder of bridges."), (None, 3, "Cara Lund is a lawyer of note.")]
    assert search.begins("northwind.txt", "Paint") == [(None, 4, "The living room walls are Slate Mist.")]
    assert search.begins("northwind.txt", "Wallpaper") == [] and search.begins("other.txt", "The team") == []


def test_the_piece_of_a_paragraph_between_two_found_pieces_of_it_is_given_with_them(data, ingest):
    """A long paragraph is cut in pieces; of its first and its third, the second is what stands between.
    Not of pieces further apart than asked, and not of two paragraphs."""
    put(data, "northwind.txt", "The team\n\nAnn Reed is an engineer.\n\nBen Ortiz is a builder of bridges. "
        + " ".join(f"He built the bridge at mile {mile} in the year {1900 + mile}." for mile in range(1, 121))
        + "\n\nCara Lund is a lawyer of note.\n")
    ingest.sync()
    search = search_of(data)
    every = search.all_of("northwind.txt", "Where did Ben study?", 100)
    bens = [passage for passage in every if passage.text.startswith("Ben Ortiz")]
    assert len(bens) >= 4, "the long paragraph is cut in four pieces or more"
    between = search.between("Where did Ben study?", [bens[0], bens[2]], 2)
    assert [passage.id for passage in between] == [bens[1].id]
    assert between[0].score > 0, "with how close it is to the question"
    assert [passage.id for passage in search.between("q", [bens[0], bens[3]], 2)] == [bens[1].id, bens[2].id]
    assert search.between("q", [bens[0], bens[3]], 1) == [], "further apart than asked"
    assert search.between("q", [bens[0], bens[1]], 2) == [], "nothing stands between"

    cuts = [Cut("Staff", "Eve Hale sells.", parts=((0, 1, 1, 1),)), Cut("Staff", "Finn Roe drives.", parts=((0, 1, 2, 1),)),
            Cut("Staff", "Gus Lee cooks.", parts=((0, 1, 3, 1),))]
    db = store.Store(data)
    document = store.documents.add(db, "staff.pdf", "its bytes", 9, 5)
    store.passages.put(db, document.id, cuts)
    store.passages.put_vectors(db, dict(zip([passage.id for passage in store.passages.of(db, document.id)],
                                            Words()([cut.text for cut in cuts]))))
    store.documents.note(db, document.id, state=READY)
    db.close()
    staff = search_of(data).all_of("staff.pdf", "q", 10)
    assert search_of(data).between("q", [staff[0], staff[2]], 2) == [], "of two paragraphs, what stands between is of neither"


def test_a_paragraph_begins_with_its_whole_first_sentence_where_a_passage_has_it(data):
    """A later piece of a long paragraph begins with the start of its first sentence, cut short: the
    whole sentence is taken from the piece that has it, in whichever order the passages are."""
    long = "Dan Moss, who " + ", who ".join(f"kept the books of {year}" for year in range(1990, 2002)) + ", keeps the books."
    cuts = [Cut("The team", long[:117] + "... He is thorough.", parts=((0, 2, 1, 1), (121, 2, 1, 3))),
            Cut("The team", long + " He joined in 1990.", parts=((0, 2, 1, 1),)),
            Cut("The team", "Eve Hale sells.", parts=((0, 1, 4, 1),))]
    db = store.Store(data)
    document = store.documents.add(db, "northwind.pdf", "its bytes", 9, 5)
    store.passages.put(db, document.id, cuts)
    store.passages.put_vectors(db, dict(zip([passage.id for passage in store.passages.of(db, document.id)],
                                            Words()([cut.text for cut in cuts]))))
    store.documents.note(db, document.id, state=READY)
    db.close()
    assert search_of(data).begins("northwind.pdf", "The team") == [(1, 4, "Eve Hale sells."), (2, 1, long)]


BOILER = "Boiler\n\nThe boiler was serviced by Dev Okafor in March.\n"
BOILER_SERVICED = "when was the boiler serviced"


def ledger(rows: int) -> str:
    """A document of `rows` passages that have nothing of the boiler, and the boiler's last."""
    return "".join(f"Row {number}\n\nEntry {number} of the {word} ledger.\n\n"
                   for number, word in zip(range(1, rows + 1), ["kitchen", "garden", "garage"] * rows)) + BOILER


def test_a_passage_of_a_long_document_scores_less_by_how_many_times_longer_it_is(data, ingest, monkeypatch):
    """A document is found by its best passage, so one of many passages had more chances to come
    first: a chronology that tells again what the records say took their places."""
    put(data, "chronology.txt", ledger(99))
    put(data, "service_record.txt", BOILER)
    ingest.sync()
    search = search_of(data)
    assert search.how_many_of("chronology.txt") == 100
    monkeypatch.setattr(library, "LONG_DOCUMENT_LESS", 0)
    was = search.find(BOILER_SERVICED, most=2, least_score=0.0)
    assert [one.file for one in was] == ["chronology.txt", "service_record.txt"], "the same passage, a little closer in the long one"
    alike = {one.file: one.score for one in was}
    monkeypatch.setattr(library, "LONG_DOCUMENT_LESS", 0.02)
    found = search.find(BOILER_SERVICED, most=2, least_score=0.0)
    assert [one.file for one in found] == ["service_record.txt", "chronology.txt"]
    assert found[0].score == pytest.approx(alike["service_record.txt"])
    assert found[1].score == pytest.approx(alike["chronology.txt"] - 0.02 * math.log(100 / 20))
    assert search.find(BOILER_SERVICED, most=2, least_score=found[0].score - 0.001) == [found[0]], \
        "a passage the length takes under the least score is not given"


def test_a_document_of_twenty_passages_or_fewer_scores_as_it_did(data, ingest, monkeypatch):
    put(data, "ledger.txt", ledger(19))
    ingest.sync()
    search = search_of(data)
    assert search.how_many_of("ledger.txt") == 20
    found = search.find(BOILER_SERVICED, most=3, least_score=0.0)
    monkeypatch.setattr(library, "LONG_DOCUMENT_LESS", 0)
    assert search.find(BOILER_SERVICED, most=3, least_score=0.0) == found


def test_the_best_passage_of_more_documents_close_to_the_best_is_given_too(data, ingest, monkeypatch):
    """An answer that rests on several records has a place for each: the passages asked for, then
    the best passage of each other document that scored within 0.1 of the best, OTHER_DOCUMENTS at
    the most (three here)."""
    monkeypatch.setattr(library, "OTHER_DOCUMENTS", 3)
    for name in ["march", "april", "may", "june", "july"]:
        put(data, f"{name}.txt", f"Boiler\n\nThe boiler was serviced in {name.capitalize()}.\n")
    put(data, "paint.txt", "Paint\n\nThe boiler cupboard is painted Deep Juniper.\n")
    ingest.sync()
    search = search_of(data)
    every = search.find(BOILER_SERVICED, most=99, least_score=0.0)
    found = search.find(BOILER_SERVICED, most=1, least_score=0.0)
    assert found[0] == every[0]
    others = found[1:]
    assert len(others) == 3 and len({one.file for one in found}) == 4, "one passage of each document, three more"
    assert all(one.score >= found[0].score - 0.1 for one in others)
    assert "paint.txt" not in {one.file for one in found}
    assert every[0].score - next(one for one in every if one.file == "paint.txt").score > 0.1, "the test's own premise"
    monkeypatch.setattr(library, "OTHER_DOCUMENTS", 0)
    assert search.find(BOILER_SERVICED, most=1, least_score=0.0) == found[:1]
    monkeypatch.setattr(library, "OTHER_DOCUMENTS", 3)
    monkeypatch.setattr(library, "LONG_DOCUMENT_LESS", 0)
    assert search.find(BOILER_SERVICED, most=1, least_score=0.0) == found[:1], "0: as until 29 December"


# --- In step with the ingest ------------------------------------------------------------------

def test_a_document_is_found_from_the_moment_it_can_be_asked_about_and_not_once_it_is_deleted(data, ingest):
    search = search_of(data)                    # the app is running before any document arrives
    assert search.find("plumber", most=3, least_score=0.1) == []
    assert search.by_words("Who is the plumber?", most=4, within=0.8) == []

    path = put(data, "household_notes.txt", HOUSE)
    ingest.sync()
    assert [passage.heading for passage in search.find("plumber", most=1, least_score=0.1)] == ["Tradespeople"]
    assert [passage.heading for passage in search.by_words("Who is the plumber?", most=4, within=0.8)] == ["Tradespeople"]

    put(data, "garden.txt", "Lawn\n\nThe plumber fixed the outside tap by the lawn.\n")
    ingest.sync()
    assert {passage.file for passage in search.find("plumber", most=3, least_score=0.1)} == {"household_notes.txt", "garden.txt"}

    path.unlink()
    ingest.sync()
    assert {passage.file for passage in search.find("plumber", most=3, least_score=0.1)} == {"garden.txt"}
    assert [passage.file for passage in search.by_words("Who is the plumber?", most=4, within=0.8)] == ["garden.txt"]


def test_the_documents_are_read_again_only_when_they_have_changed(data, ingest, monkeypatch, capsys):
    reads = []
    every = library.api.Documents.every
    monkeypatch.setattr(library.api.Documents, "every", lambda self: reads.append(1) or every(self))
    put(data, "household_notes.txt", HOUSE)
    ingest.sync()
    search = search_of(data)
    for _ in range(3):
        search.find("the plumber", most=1, least_score=0.0)
    after_the_first = len(reads)
    assert after_the_first >= 1
    for _ in range(3):
        search.by_words("the plumber", most=1, within=0.8)
        search.how_many_of("household_notes.txt")
    assert len(reads) == after_the_first
    put(data, "garden.txt", "Lawn\n\nMow it weekly.\n")
    ingest.sync()
    for _ in range(3):
        search.find("the plumber", most=1, least_score=0.0)
    assert len(reads) == 2 * after_the_first
    assert [line for line in capsys.readouterr().out.splitlines() if line.startswith("[search]")] == [
        "[search] There are 3 passages of 1 documents", "[search] There are 4 passages of 2 documents"]


def test_made_ready_the_search_has_read_the_documents_and_run_the_model_before_anything_is_asked(data, ingest, capsys):
    """The app does so as it loads the search (llm/engine.py): on the Orin NX the first search after a start
    took 0.8 to 1.6 s, the others 0.01 to 0.15 s."""
    put(data, "household_notes.txt", HOUSE)
    ingest.sync()
    asked = Words()
    search = Search(data, asked)
    assert search.ready() == 3 + 1, "its three passages, and the list of the documents"
    assert asked.texts[-1] == ["Hello."], "the model has run"
    capsys.readouterr()
    assert [passage.heading for passage in search.find("plumber", most=1, least_score=0.1)] == ["Tradespeople"]
    assert "[search]" not in capsys.readouterr().out, "the first question does not read them again"


def test_nothing_of_a_document_is_in_what_the_search_prints(data, ingest, capsys):
    put(data, "household_notes.txt", HOUSE)
    put(data, "manual.txt", MANUAL)
    ingest.sync()
    capsys.readouterr()
    search = search_of(data)
    search.ready()
    search.find(ALARM_CODE, 3, 0.0)
    search.by_words(ALARM_CODE, 3, 0.8)
    printed = capsys.readouterr().out
    assert printed == "[search] There are 15 passages of 2 documents\n"


# --- What the documents are (llm/about.py) ----------------------------------------------------

def test_the_search_finds_a_passage_that_lists_the_documents(data, ingest):
    put(data, "notes.txt", PLUMBER)
    put(data, "alarm.txt", ALARM)
    ingest.sync()
    search = search_of(data)
    found = search.find("Which documents do I have on this device?", most=1, least_score=0.0)[0]
    assert (found.file, found.heading) == ("my documents", "The list of my documents")
    assert found.text == "I have 2 documents on this device.\nalarm.txt: Alarm\nnotes.txt: Tradespeople"
    assert found.parts == () and found.id == 0, "it stands nowhere in a document"
    assert sorted({passage["file"] for passage in as_listed(library.api.Documents(data, Words()))[1]}) == ["alarm.txt", "notes.txt"], \
        "the ingest has the documents' passages and no others"


def test_the_search_finds_a_passage_about_a_long_document_and_none_about_a_short_one(data, ingest):
    put(data, "manual.txt", MANUAL)
    put(data, "notes.txt", PLUMBER)
    ingest.sync()
    search = search_of(data)
    assert search.how_many_of("manual.txt") == 12
    about = [found for found in search.find("What is the manual about?", most=99, least_score=0.0)
             if found.heading == "About this document"]
    assert [found.file for found in about] == ["manual.txt"]
    assert about[0].text.startswith("manual.txt is one of my documents: a text file.\nIt begins: Red valve. The red valve")
    assert "Its headings: Red valve; Blue valve; " in about[0].text and about[0].text.endswith("; Plum valve.")


def test_what_is_written_about_the_documents_is_in_step_with_them(data, ingest):
    search = search_of(data)
    assert search.find("Which documents do I have?", most=9, least_score=0.0) == [], "none: no list of nothing"
    path = put(data, "notes.txt", PLUMBER)
    ingest.sync()
    assert "I have one document on this device.\nnotes.txt: Tradespeople" in \
        [found.text for found in search.find("Which documents do I have?", most=9, least_score=0.0)]
    put(data, "alarm.txt", ALARM)
    path.unlink()
    ingest.sync()
    assert "I have one document on this device.\nalarm.txt: Alarm" in \
        [found.text for found in search.find("Which documents do I have?", most=9, least_score=0.0)]


def test_what_is_written_about_the_documents_is_not_found_by_its_words(data, ingest):
    put(data, "manual.txt", MANUAL)
    ingest.sync()
    search = search_of(data)
    for question in ("Which documents do I have on this device?", "What are the headings of the manual, a text file?"):
        assert all(found.parts for found in search.by_words(question, most=9, within=0.0)), question


def test_of_two_that_score_alike_the_documents_own_passage_comes_first(data, ingest, monkeypatch):
    put(data, "notes.txt", PLUMBER)
    ingest.sync()
    search = search_of(data)
    monkeypatch.setattr(library.api.Documents, "by_meaning", lambda self, question, most, least: [
        Found("notes.txt", "Tradespeople", "The plumber.", 0.5, id=1)])
    monkeypatch.setattr(Search, "_written", lambda self, question: [Found("my documents", "The list of my documents", "I have one.", 0.5),
                                                                    Found("notes.txt", "About this document", "It is short.", 0.4)])
    assert [one.heading for one in search.find("anything", 3, 0.45)] == ["Tradespeople", "The list of my documents"]
    assert [one.heading for one in search.find("anything", 1, 0.0)] == ["Tradespeople"]


def in_folders(data, files: dict) -> None:
    for name, text in files.items():
        (data / "input" / name).parent.mkdir(parents=True, exist_ok=True)
        put(data, name, text)


CAR = {"Car/Transmission/gearbox.txt": "Gearbox\n\nA five-speed manual gearbox.\n",
       "Car/Transmission/notes.txt": "Gear oil\n\nGear oil is changed every 60,000 km.\n",
       "Car/Transmission/clutch.txt": "Receipt\n\nNew clutch kit fitted.\n",
       "Car/Brakes/brakes.txt": "Brakes\n\nThe front pads were replaced.\n"}


def test_a_question_for_a_folder_is_given_the_folder_and_the_best_passage_of_each_of_its_documents(data, ingest, monkeypatch):
    in_folders(data, CAR)
    ingest.sync()
    written = Search._written
    # (the stand-in for the embedding model counts words, and the folder Car names Transmission too)
    monkeypatch.setattr(Search, "_written", lambda self, question: [
        one if not one.file.startswith("the folder ") else
        library.dataclasses.replace(one, score=0.9 if one.file == "the folder Car/Transmission" else 0.3)
        for one in written(self, question)])
    found = search_of(data).find("What is in my Transmission folder?", most=6, least_score=0.0)
    assert found[0].file == "the folder Car/Transmission" and found[0].text.startswith(
        "Car/Transmission is a folder of my documents, with 3 documents in it.")
    assert sorted(one.file for one in found[1:4]) == sorted(name for name in CAR if "/Transmission/" in name), \
        "a passage of each of its documents"
    assert {one.score for one in found[:4]} == {found[0].score}, "each with the folder's score"
    assert found[-1].file == "Car/Brakes/brakes.txt" and found[-1].score < found[0].score, \
        "and the last place is the best of another document: the folder shuts nothing out"
    assert [one.file for one in found].count("the folder Car") == 0, "one folder's passage, not every folder's"


def test_a_folder_named_by_its_name_leads_over_a_closer_folder_whose_path_has_that_name(data, ingest, monkeypatch):
    """The lead, 28 December: on the car's index "What's in my Kestrel folder?" was led by "the folder
    Kestrel/Brakes", and Kestrel holds every document, which `within` tells nothing apart of."""
    in_folders(data, CAR)
    ingest.sync()
    written = Search._written
    monkeypatch.setattr(Search, "_written", lambda self, question: [
        one if not one.file.startswith("the folder ") else
        library.dataclasses.replace(one, score=0.9 if one.file == "the folder Car/Brakes" else 0.3)
        for one in written(self, question)])
    found = search_of(data).find("What's in my car folder?", most=6, least_score=0.0)
    assert found[0].file == "the folder Car" and found[0].score == 0.9, "the folder it names, as close as the one that led"
    assert len({one.file for one in found[1:]}) == len(found) - 1 >= 4, "the best passage of each of its documents"
    assert all(one.file.startswith("Car/") for one in found[1:])
    found = search_of(data).find("What's in my Transmission folder?", most=6, least_score=0.0)
    assert found[0].file == "the folder Car/Transmission"
    found = search_of(data).find("Which pads were replaced on the car?", most=6, least_score=0.0)
    assert found[0].file == "the folder Car/Brakes", \
        "a name that is said as a word, and not of a folder (\"for which clients?\" and the folder Clients), leads nothing"


def test_the_passages_that_have_a_number_are_one_a_document_in_its_text_heading_or_path(data, ingest):
    """The lead, 28 December: a log with the number in every row filled what was asked for, and a
    number only in a heading or in a file's name was not seen."""
    put(data, "payments.txt", "".join(f"Row {n}\n\nPaid against INV-1192, part {n}.\n\n" for n in range(20)))
    put(data, "INV-1192.txt", "Invoice\n\nFor matter M-2057. Amount: 450.\n")
    put(data, "letter.txt", "Matter M-2057\n\nThe bookkeeping for the year.\n")
    ingest.sync()
    search = search_of(data)
    assert sorted(one.file for one in search.having("INV-1192", 8)) == ["INV-1192.txt", "payments.txt"], \
        "one passage of the log, and the invoice by its file's name"
    assert sorted(one.file for one in search.having("M-2057", 8)) == ["INV-1192.txt", "letter.txt"], "and by a heading"
    assert len(search.having("INV-1192", 1)) == 1


def test_a_folders_name_is_embedded_whole(data, ingest):
    in_folders(data, {"Clients/Client v1.2/terms.txt": "Terms\n\nPayment in thirty days.\n"})
    ingest.sync()
    embedder = Words()
    Search(data, embedder).ready()
    embedded = [text for texts in embedder.texts for text in texts if text.startswith("the folder Clients/Client v1.2")]
    assert embedded and embedded[0].startswith("the folder Clients/Client v1.2\nClients/Client v1.2 is a folder")


def test_a_folder_is_given_to_the_embedding_model_again_only_when_what_it_says_has_changed(data, ingest):
    in_folders(data, CAR)
    ingest.sync()
    embedder = Words()
    search = Search(data, embedder)
    search.ready()
    in_folders(data, {"Car/Brakes/fluid.txt": "Brake fluid\n\nDOT 4, changed every two years.\n"})
    ingest.sync()
    embedder.texts.clear()
    search.ready()
    again = [text for texts in embedder.texts for text in texts]
    assert any("Car/Brakes is a folder of my documents, with 2 documents" in text for text in again)
    assert any("Car is a folder of my documents, with 5 documents" in text for text in again)
    assert not any("Car/Transmission is a folder" in text for text in again), "nothing of it has changed"


def about_embedded(embedder) -> list:
    """What of the passages written about the documents `embedder` was given (not a question)."""
    return [text for texts in embedder.texts for text in texts if text != "Hello."]


def test_a_later_start_with_the_documents_as_they_were_embeds_nothing_written_about_them_again(data, ingest, capsys):
    """The lead, 31 December: the Orin NX with 108 documents had its search ready 34 s after each
    start, 6 s with none; what is written about the documents was given to the model again at each."""
    in_folders(data, CAR)
    ingest.sync()
    first = Words()
    Search(data, first).ready()
    assert about_embedded(first) and (data / library.ABOUT_VECTORS).is_file()
    capsys.readouterr()
    later = Words()
    search = Search(data, later)
    search.ready()
    assert about_embedded(later) == [], "every one was kept from the start before"
    assert "were kept from before and 0 embedded" in capsys.readouterr().out
    # ... and it is found by what it means as it was at the start before
    assert search.their_list("Which documents do I have?") is not None


def test_only_what_has_changed_is_embedded_at_a_later_start(data, ingest):
    in_folders(data, CAR)
    ingest.sync()
    Search(data, Words()).ready()
    in_folders(data, {"Car/Brakes/fluid.txt": "Brake fluid\n\nDOT 4, changed every two years.\n"})
    ingest.sync()
    later = Words()
    Search(data, later).ready()
    again = about_embedded(later)
    assert any("Car/Brakes is a folder of my documents, with 2 documents" in text for text in again)
    assert not any("Car/Transmission is a folder" in text for text in again), "kept from before"
    # what is no longer written about them is no longer kept
    now = Search(data, Words())
    now.ready()
    kept = library.kept_vectors(data)
    assert set(kept) == {library.digest_of(text) for text in now._vector_of}
    assert all(vector.dtype.name == "float32" for vector in kept.values())


def test_kept_vectors_that_cannot_be_read_are_made_again(data, ingest, capsys):
    in_folders(data, CAR)
    ingest.sync()
    (data / library.ABOUT_VECTORS).parent.mkdir(parents=True, exist_ok=True)
    (data / library.ABOUT_VECTORS).write_bytes(b"half a file")
    embedder = Words()
    Search(data, embedder).ready()
    assert about_embedded(embedder) and "could not be read, and are made again" in capsys.readouterr().out
    assert library.kept_vectors(data), "and kept whole"


def test_vectors_of_another_model_are_not_taken(data, ingest, monkeypatch):
    in_folders(data, CAR)
    ingest.sync()
    Search(data, Words()).ready()
    monkeypatch.setattr(library, "EMBEDDING_MODEL", "another/model")
    embedder = Words()
    Search(data, embedder).ready()
    assert about_embedded(embedder)


# --- What is counted of a document as a whole -------------------------------------------------

def a_conversation(messages: int = 4) -> str:
    """A conversation as a messenger exports it, a web page; made up."""
    lines = ['<html><head><meta charset="utf-8"><title>Exported Data</title></head><body><div class="page_wrap">',
             '<div class="page_header chat_header"><div class="content bubble"><div class="body">',
             '<div class="name bold">Tobias Renner</div></div></div></div><div class="page_body chat_page"><div class="history">']
    for number in range(messages):
        who = ("Tobias Renner", "Mara Lind")[number % 2]
        lines.append(f'<div class="message default clearfix" id="message{number}"><div class="body">'
                     f'<div class="pull_right date details" title="{14 + number % 3} June 2025, 18:{number % 60:02d}:00">18:{number % 60:02d}</div>'
                     f'<div class="from_name">{who}</div><div class="text">The boat needs paint, coat {number}.</div></div></div>')
    return "\n".join(lines) + "\n</div></div></div></body></html>\n"


def test_the_search_says_what_was_counted_of_a_document_and_writes_it_about_the_conversation(data, ingest):
    put(data, "messages.html", a_conversation(5))
    put(data, "notes.txt", PLUMBER)
    ingest.sync()
    search = search_of(data)
    assert search.facts_of("messages.html")["messages"] == 5
    assert search.facts_of("notes.txt") == {} and search.facts_of("no such file") == {}
    assert search.every_fact() == {"messages.html": search.facts_of("messages.html")}, "every document's at one look"
    # one passage of it, and still a passage about it: what is counted of it stands nowhere else
    assert search.how_many_of("messages.html") == 1
    found = {(passage.file, passage.heading): passage.text for passage in search.find("how many messages", 10, 0.0)}
    assert found[("messages.html", "About this document")].splitlines()[:2] == [
        'messages.html is one of my documents: a conversation named "Tobias Renner" of 5 messages, from 14 June 2025 to '
        '16 June 2025: 3 from Tobias Renner and 2 from Mara Lind; the first message is from Tobias Renner, the last from Tobias Renner.',
        "Messages in each month: June 2025: 5."]
    assert ('messages.html: a conversation named "Tobias Renner" of 5 messages, from 14 June 2025 to 16 June 2025\n'
            in found[("my documents", "The list of my documents")] + "\n")


def test_what_was_counted_is_forgotten_with_the_document(data, ingest):
    file = put(data, "messages.html", a_conversation(5))
    ingest.sync()
    search = search_of(data)
    assert search.facts_of("messages.html")
    file.unlink()
    ingest.sync()
    assert search.facts_of("messages.html") == {}


# --- The maps (llm/maps.py) -------------------------------------------------------------------

HANDBOOK = "".join(f"Chapter {n}\n\nRule {n} of the club is about thing{n}.\n\n" for n in range(1, 15))


MATTERS = ("The burst pipe", "The rents", "The break-in", "The compost bays", "Bees on plot 31", "The summer fete",
           "Last things before the fete", "The hosepipe ban", "The lease", "The annual show", "The general meeting", "A new plot")
MINUTES = "".join(f"# Meeting {number} of 2025\n\nPresent: eight.\n\n## {matter}\n\nThe committee spoke of {matter.lower()}.\n\n"
                  for number, matter in enumerate(MATTERS, 1))


def test_what_the_headings_of_a_document_name_come_after_its_parts_in_the_whole_of_it_in_short(data, ingest):
    """A committee's minutes, read through in two parts by their size, whose notes name some of its matters:
    what each meeting was about is what its headings say (ingest/matters.py)."""
    put(data, "minutes.md", MINUTES)
    put(data, "handbook.txt", HANDBOOK)
    ingest.sync()
    files, passages = as_listed(library.api.Documents(data, Words()))
    for name in ("minutes.md", "handbook.txt"):
        made = maps.new(name, files[name], [p for p in passages if p["file"] == name])
        for part in made["parts"]:
            part["about"] = "Notes on it."
        made["whole"], made["section"] = "What it is.", "papers"
        maps.save(data, made)
    search = search_of(data)
    lines = search.in_short("minutes.md", 6000).text.splitlines()
    assert lines[:2] == ["What it is about: What it is.", "What it treats, heading by heading:"], "after the whole, before the parts"
    assert lines[2:2 + 2 * len(MATTERS)] == [line for number, matter in enumerate(MATTERS, 1)
                                             for line in (f"Meeting {number} of 2025: Present: eight.",
                                                          f"{matter}: The committee spoke of {matter.lower()}.")]
    assert lines[2 + 2 * len(MATTERS)].endswith("Notes on it."), "and then the notes on its parts"
    assert "heading by heading" not in search.in_short("handbook.txt", 6000).text, "\"Chapter 3\" names nothing it treats"
    short = search.in_short("minutes.md", 600).text
    assert len(short) < 600 + 80 and "A new plot" in short, "half the room the whole has, and every heading in it"


def test_the_documents_are_listed_as_the_maps_and_what_is_written_about_them_take_them(data, ingest):
    put(data, "messages.html", a_conversation(5))
    put(data, "notes.txt", PLUMBER)
    ingest.sync()
    files, passages = as_listed(library.api.Documents(data, Words()))
    about = (data / "input" / "notes.txt").stat()
    assert files["notes.txt"] == {"size": about.st_size, "mtime_ns": about.st_mtime_ns}, "nothing counted, nothing said of it"
    assert files["messages.html"]["facts"]["messages"] == 5 and sorted(files["messages.html"]) == ["facts", "mtime_ns", "size"]
    assert [(passage["file"], passage["heading"]) for passage in passages] == [("messages.html", "June 2025"), ("notes.txt", "Tradespeople")]
    assert passages[1] == {"file": "notes.txt", "heading": "Tradespeople", "text": "The plumber is Dev Okafor, 555 0177.",
                           "parts": [[0, None, 1, 1]]}


def test_the_search_says_what_a_document_is_about_once_its_map_is_written_and_no_longer_when_the_file_changes(data, ingest, capsys):
    """The map (llm/maps.py) is written minutes after the document can be asked about, by the app
    (llm/reads.py): the search reads it when it is there, without the documents having changed."""
    handbook = put(data, "handbook.txt", HANDBOOK)
    put(data, "notes.txt", PLUMBER)
    ingest.sync()
    search = search_of(data)

    def about_it() -> str:
        search.ready()
        return next(one["text"] for one in search._more if (one["file"], one["heading"]) == ("handbook.txt", "About this document"))
    assert search.map_of("handbook.txt") == {} and "What it is about" not in about_it()
    assert search.in_short("handbook.txt", 6000) is None
    assert "with a map" not in capsys.readouterr().out

    files, passages = as_listed(library.api.Documents(data, Words()))
    made = maps.new("handbook.txt", files["handbook.txt"], [p for p in passages if p["file"] == "handbook.txt"])
    made["parts"][0]["about"] = "The first rules."
    maps.save(data, made)
    assert search.map_of("handbook.txt") == {}, "half made, it is not used"
    assert search.in_short("handbook.txt", 6000) is None
    made["whole"], made["section"] = "The rules of a sailing club, fourteen of them.", "papers"
    maps.save(data, made)
    assert search.map_of("handbook.txt")["section"] == "papers" and search.map_of("notes.txt") == {}
    assert about_it().splitlines()[1] == "What it is about: The rules of a sailing club, fourteen of them."
    assert "[search] There are 15 passages of 2 documents, 1 of them with a map" in capsys.readouterr().out
    # ... and it is found by what the document is about, in words the document does not have.
    assert any(found.heading == "About this document" for found in search.find("sailing club", 3, 0.0))
    # The whole of it in short is what the map has, as something found; it is asked for, and not found.
    in_short = search.in_short("handbook.txt", 6000, "Summarize the handbook.", 0.7)
    assert (in_short.file, in_short.heading, in_short.score, in_short.parts) == \
        ("handbook.txt", "what it says from its beginning to its end, part by part", 0.7, ())
    assert in_short.text.splitlines()[:2] == ["What it is about: The rules of a sailing club, fourteen of them.",
                                              f"{made['parts'][0]['called']}: The first rules."]
    assert search.in_short("notes.txt", 6000) is None
    # The list of the documents is to be had whatever is asked, with how close it is to that.
    their_list = search.their_list("What is rule 9 of the handbook?")
    assert (their_list.file, their_list.heading) == ("my documents", "The list of my documents")
    assert their_list.text.splitlines()[0] == "I have 2 documents on this device."
    # The file is sent again, another one: the map was of the file before.
    handbook.write_text(HANDBOOK + "Chapter 15\n\nRule 15 is new.\n")
    ingest.sync()
    assert search.map_of("handbook.txt") == {} and "What it is about" not in about_it()


# --- The listing, for the upload page ---------------------------------------------------------

def test_the_listing_is_the_ingests_with_how_far_a_reading_through_is(data, ingest):
    put(data, "handbook.txt", HANDBOOK)
    put(data, "notes.txt", PLUMBER)
    put(data, "scan.pdf", "not a PDF")
    assert listing(data) == [{"name": "handbook.txt"}, {"name": "notes.txt"}, {"name": "scan.pdf"}]
    ingest.sync()
    plain = [{"name": "handbook.txt", "passages": 14}, {"name": "notes.txt", "passages": 1}]
    assert listing(data)[:2] == plain and listing(data)[2].keys() == {"name", "error"}
    maps.note(data, {"handbook.txt": {"read_through": 0.25, "ready_in_s": 140}, "scan.pdf": {"read_through": 0.5, "ready_in_s": 9}})
    found = listing(data)
    assert found[0] == {"name": "handbook.txt", "passages": 14, "read_through": 0.25, "ready_in_s": 140}
    assert found[1] == plain[1] and found[2].keys() == {"name", "error"}, "only of what can be asked about"
    maps.note(data, {"handbook.txt": {"read_through": 0.5, "ready_in_s": None}})
    assert listing(data)[0] == {"name": "handbook.txt", "passages": 14, "read_through": 0.5, "ready_in_s": None}, \
        "she reads it asleep: nobody waits for it"
    maps.note(data, {"handbook.txt": {"read_through": 0.0, "ready_in_s": None, "estimating": True}})
    assert listing(data)[0] == {"name": "handbook.txt", "passages": 14, "read_through": 0.0, "ready_in_s": None,
                                "estimating": True}, "it waits for the ingest to take in the rest: how long is not known yet"
    maps.note(data, None)
    assert listing(data)[:2] == plain


# --- After a reset ----------------------------------------------------------------------------

def test_after_a_reset_nothing_of_the_documents_is_found_or_left_and_the_ingest_goes_on(data, ingest, capsys):
    """The reset erases the files and the folder the ingest's database is in (aura/boot/reset.py),
    while the ingest and the app go on running."""
    from boot import reset
    put(data, "household_notes.txt", HOUSE)
    put(data, "manual.txt", MANUAL)
    ingest.sync()
    search = search_of(data)
    assert search.find("plumber", 1, 0.1) and search.their_list("anything") is not None

    reset.erase(data, types.SimpleNamespace(_data=True, _FIELDS={}))
    ingest.sync()                                                   # its look does not fail
    assert ingest.passages() == 0 and listing(data) == []
    assert search.find("plumber", 3, 0.0) == [] and search.by_words("Who is the plumber?", 4, 0.8) == []
    assert search.their_list("anything") is None and search.how_many_of("manual.txt") == 0
    readable = b"".join(path.name.encode() + b"\n" + (path.read_bytes() if path.is_file() else b"") for path in sorted(data.rglob("*")))
    for theirs in ("Dev Okafor", "plumber", "2749", "valve", "household_notes", "manual.txt"):
        assert theirs.encode() not in readable, theirs
    # ... and a document sent after it is taken in and found
    put(data, "garden.txt", "Lawn\n\nThe plumber fixed the outside tap by the lawn.\n")
    ingest.sync()
    assert [passage.file for passage in search.find("plumber", 3, 0.1)] == ["garden.txt"]


# --- Earlier conversations --------------------------------------------------------------------

def test_a_conversation_put_away_is_found_again_with_the_passages_read_then_until_it_is_forgotten(data, ingest, capsys):
    from ingest.records import Exchange
    put(data, "household_notes.txt", HOUSE)
    ingest.sync()
    search = search_of(data)
    [alarm] = search.find(ALARM_CODE, most=1, least_score=0.0)
    assert search.recalled("the alarm", 3, 0.0) == [] and search.last_said(3) == []
    assert search.put_away([
        Exchange("2026-12-14T09:00:00", "What is the code of the burglar alarm?", "It is 2749.", (alarm.id,)),
        Exchange("2026-12-14T09:01:00", "We are repainting the shed in spring.", "Spring is a good time for it.")]) == 2
    assert search.recalled("repainting the shed in spring", 3, 0.0) == [], "not before it is embedded"
    assert search.embed_talk() == 2 and search.embed_talk() == 0
    [shed] = search.recalled("when are we repainting the shed", 1, 0.3)
    assert (shed.said, shed.answered, shed.given) == ("We are repainting the shed in spring.", "Spring is a good time for it.", ())
    [code] = search.recalled("the code of the burglar alarm", 1, 0.3)
    assert code.given == (alarm.id,)
    assert search.recalled("the code of the burglar alarm", 3, 0.3, apart=True) == [], "that one was read from a document"
    assert [one.said for one in search.last_said(3)] == ["What is the code of the burglar alarm?", "We are repainting the shed in spring."]
    # what was read then is read again, unless it is among what was found
    [again] = search.read_then("the alarm", list(code.given), [], 2)
    assert (again.id, again.text) == (alarm.id, alarm.text)
    assert search.read_then("the alarm", list(code.given), [alarm], 2) == []
    # a document that is gone is not read again, and the exchange stays
    (data / "input" / "household_notes.txt").unlink()
    ingest.sync()
    assert search.read_then("the alarm", list(code.given), [], 2) == []
    assert [one.said for one in search.recalled("the code of the burglar alarm", 1, 0.3)] == ["What is the code of the burglar alarm?"]
    # forgotten by what it speaks of, and all of them
    assert search.forget_talk("the shed") == 1 and search.recalled("repainting the shed", 3, 0.3) == []
    assert search.forget_talk() == 1 and search.last_said(3) == []
    printed = capsys.readouterr().out
    for theirs in ("alarm", "2749", "shed", "spring"):
        assert theirs not in printed, theirs


def test_the_reset_erases_the_conversations_that_were_put_away(data, ingest):
    from boot import reset
    from ingest.records import Exchange
    search = search_of(data)
    assert search.put_away([Exchange("2026-12-14T09:01:00", "We are repainting the shed in spring.", "A good time.")]) == 1
    search.embed_talk()
    reset.erase(data, types.SimpleNamespace(_data=True, _FIELDS={}))
    ingest.sync()
    assert search.recalled("repainting the shed", 3, 0.0) == [] and search.last_said(3) == []
    readable = b"".join(path.read_bytes() for path in sorted(data.rglob("*")) if path.is_file())
    assert b"shed" not in readable and b"spring" not in readable


# --- How it is built --------------------------------------------------------------------------

CONTRACT = ("Confidentiality\n\nEach party keeps what it learns to itself.\n\nIntellectual Property Rights\n\n"
            "All the work is the property of the company.\n\nThe licence is irrevocable.\n\nTermination\n\nEither may end it.\n")


@pytest.mark.parametrize("said, heading", [
    ("What are your thoughts on the contract, especially the intellectual property clause?", "Intellectual Property Rights"),
    ("What does the confidentiality section say?", "Confidentiality"),
    ("Read me the termination provision.", "Termination"),
    ("What does the last clause say?", None),
    ("What does the payment clause say?", None),
    ("Who owns the intellectual property?", None),      # no section is named: searched as before
])
def test_a_section_is_named_by_words_of_its_title(data, ingest, said, heading):
    put(data, "contract.txt", CONTRACT)
    ingest.sync()
    search = search_of(data)
    named = search.section_named(said, ["contract.txt"])
    assert named == (("contract.txt", heading) if heading else None)
    if heading == "Intellectual Property Rights":
        text = "\n".join(one.text for one in search.all_under(*named, said))
        assert "property of the company" in text and "irrevocable" in text and "Either may" not in text


@pytest.mark.parametrize("sentence, said", [
    ("You must disclose every idea and are not paid extra for inventions.", True),     # two points, each said in a sentence of its own
    ("You must disclose every idea within thirty days of its date.", False),
    ("You are not paid extra for inventions after 2031.", False),        # a figure she has not given
    ("The licence covers data that was delivered.", False),
])
def test_two_points_said_again_as_one_sentence_are_said_before(data, sentence, said):
    """The test puck, 31 December: what-else answers put earlier sentences together in new ones."""
    from types import SimpleNamespace
    search = search_of(data)
    near = [[0.8, 0.6], [1.0, 0.0], [0.6, 0.8]]
    search._documents = SimpleNamespace(embed=lambda texts: near[:len(texts)])
    hers = ["You must disclose every idea to them.", "You are not paid extra for your inventions."]
    assert search.said_before(sentence, hers, 0.97, 0.75, 0.8) == said
    search._documents = SimpleNamespace(embed=lambda texts: [[1.0, 0.0], [0.0, 1.0], [0.0, 1.0]])
    assert not search.said_before(sentence, hers, 0.97, 0.75, 0.8), "nothing near it"


def test_it_has_every_call_the_engine_makes_on_the_search():
    """The engine's tests stand in for the search by these names (tests/aura/test_llm_engine.py)."""
    engine = (REPO / "aura" / "llm" / "engine.py").read_text()
    called = set(re.findall(r"\b_search\.([a-z_]+)\(", engine))
    assert called == {"ready", "facts_of", "every_fact", "in_short", "their_list", "find", "by_words", "has_of_its_words",
                      "rare_words_together", "begins", "between", "all_of", "ends_of", "how_many_of", "said_in", "close_to", "having", "days_of",
                      "named", "of_the_named", "written_as", "of_a_side", "files", "as_written", "in_its_own_words", "is_common", "tells_its_reader", "is_an_account",
                      "section_named", "all_under", "said_before", "put_away", "embed_talk", "recalled", "last_said", "read_then", "forget_talk"}
    for name in called | {"map_of"}:
        assert callable(getattr(Search, name)), name
    assert list(inspect.signature(Search.find).parameters) == ["self", "question", "most", "least_score"]
    assert list(inspect.signature(Search.by_words).parameters) == ["self", "question", "most", "within", "files"]
    assert "from llm.library import Found, Search" in engine
    assert not re.search(r"\b(from|import) rag\b", engine), "the search of before was deleted on 19 December"


def test_the_sentences_an_answer_rests_on_are_asked_of_the_ingest(data, ingest):
    put(data, "household_notes.txt", HOUSE)
    ingest.sync()
    search = search_of(data)
    found = search.find(ALARM_CODE, 2, 0.0)
    said = search.said_in("The code is 2749.", found, ALARM_CODE)
    sentence, how_nearly = said[0]
    assert (sentence.text, sentence.file) == ("The code is 2749.", "household_notes.txt") and how_nearly > 0.9


def test_a_sentence_that_half_the_documents_have_is_common_and_one_a_few_quote_is_not():
    """The case file of 31 December: 17 sentences stand in 54 or more of its 108 documents (a notice
    that it is a simulation), and are what every passage given for a document's takeaway had. What an
    index or a chronology quotes of another document stands in a few of them, and is what is asked."""
    def one(file, *sentences):
        text = " ".join(sentences)
        parts, at = [], 0
        for number, sentence in enumerate(sentences, 1):
            parts.append((at, 1, 1, number))
            at += len(sentence) + 1
        return [Found(file, "", text, 0.5, parts=tuple(parts))]
    of = {f"DOC{n:03}.pdf": one(f"DOC{n:03}.pdf", "An allegation is not a finding.", f"Document {n} says its own thing.")
          for n in range(1, 11)}
    of["DOC001.pdf"] += one("DOC001.pdf", "The ledger shows 9,850 in payments.")
    of["DOC002.pdf"] += one("DOC002.pdf", "The ledger shows 9,850 in payments.")
    common = library.common_sentences(of)
    assert common == {"an allegation is not a finding."}
    assert library.common_sentences(dict(list(of.items())[:4])) == frozenset(), "fewer than COMMON_LEAST documents"
    assert library.said_as("  An allegation   is not a finding...") == "an allegation is not a finding"


# --- What a document copies out of others ------------------------------------------------------

def a_paper(file, *sentences, first_id=1, a_passage=3):
    """The passages of `file`, `a_passage` sentences in each, that say where each sentence stands."""
    made = []
    for start in range(0, len(sentences), a_passage):
        its, parts, at = sentences[start:start + a_passage], [], 0
        for number, sentence in enumerate(its, 1):
            parts.append((at, 1, start + 1, number))
            at += len(sentence) + 1
        made.append(Found(file, "", " ".join(its), 0.5, parts=tuple(parts), id=first_id + start))
    return made


LEASE = ("Section 1. The lease of the workshop runs for five years.", "Section 2. The rent is due on the first of the month.",
         "The tenant keeps the roof in repair.")
ANSWERS = ("The tenant admits that it paid late in March.", "The tenant denies that any notice was sent.",
           "The tenant asks for the ledger of the year.")
QUOTED = ("The records are set out here.", "This paper sets out DOC012, a lease.", "The sentences below are its own.",
          "The lease of the workshop runs for five years.", "The rent is due on the first of the month.",
          "The tenant keeps the roof in repair.")


def test_what_a_document_copies_out_of_another_it_names_is_not_its_own():
    """The 31st of December: asked what a set of answers was about, she said the limits of the
    contracts copied into it as what the answers say."""
    of = {"DOC012_Lease.pdf": a_paper("DOC012_Lease.pdf", *LEASE), "DOC056_Answers.pdf": a_paper("DOC056_Answers.pdf", *ANSWERS, *QUOTED)}
    copied, count = library.copied_from("DOC056_Answers.pdf", of, frozenset())
    assert count == 1
    assert copied == {library.said_as(one) for one in QUOTED[1:]}, "and what leads into it, from where it is named"
    assert library.copied_from("DOC012_Lease.pdf", of, frozenset()) == (frozenset(), 0), "the lease's words are its own"


def test_a_draft_and_the_same_paper_in_another_format_are_not_copied_from():
    letter = ("We end the lease in May.", "The keys are with the porter.", "Please return the deposit.")
    of = {"draft letter.txt": a_paper("draft letter.txt", *letter),
          "final letter.txt": a_paper("final letter.txt", *letter, "We thank you for the years.")}
    assert library.copied_from("final letter.txt", of, frozenset()) == (frozenset(), 0), "it does not name the draft"
    of = {"DOC033_Ledger.xlsx": a_paper("DOC033_Ledger.xlsx", *LEASE),
          "DOC033_Ledger.pdf": a_paper("DOC033_Ledger.pdf", *LEASE, "This is the ledger DOC033 as printed.")}
    assert library.copied_from("DOC033_Ledger.pdf", of, frozenset()) == (frozenset(), 0)


def a_search_of(data, of):
    search = Search(data, Words())
    search._current = lambda: 0
    search._of = of
    search._documents.scored = lambda question, passages: list(passages)
    return search


def test_a_document_is_given_in_its_own_words_and_others_of_its_own_take_the_place_of_the_copied(data):
    paper = a_paper("DOC056_Answers.pdf", *ANSWERS, *QUOTED, "The tenant signs this on the ninth.", "It is sent by post.", "Nobody else signs.")
    of = {"DOC012_Lease.pdf": a_paper("DOC012_Lease.pdf", *LEASE, first_id=101), "DOC056_Answers.pdf": paper}
    search = a_search_of(data, of)
    found, copied, count = search.in_its_own_words(["DOC056_Answers.pdf"], "What is it about?", [paper[2], paper[0]])
    assert paper[2] not in found and found[0] == paper[0] and len(found) == 2, "the copied passage went, another came"
    assert count == 1 and library.said_as(LEASE[2]) in copied
    # ... and a document that copies nothing is given as it was found
    lease = of["DOC012_Lease.pdf"]
    assert search.in_its_own_words(["DOC012_Lease.pdf"], "What is it about?", lease) == (lease, frozenset(), 0)


def test_what_stands_word_for_word_in_another_document_it_names_is_not_its_own_either(data, monkeypatch):
    """The 31st of December: two sets of requests copy the same records in and each other's requests, so neither
    is the shorter, and she gave the other set's requests as this one's."""
    mine = ("These are the first requests, under DOC053.", "Produce the ledger of the year.", "Produce the bank statements.",
            "Produce every mail about refunds.", "Produce the roster of volunteers.", "Produce the minutes of the board.")
    paper = a_paper("DOC055_Requests.pdf", *mine, *QUOTED, "Admit that the rent was late.", "Admit that notice was sent.",
                    "Admit that the roof leaked.", first_id=201)
    of = {"DOC012_Lease.pdf": a_paper("DOC012_Lease.pdf", *LEASE, first_id=101), "DOC055_Requests.pdf": paper,
          "DOC053_Requests.pdf": a_paper("DOC053_Requests.pdf", *mine[1:], *(f"Request {n} of the set is held back." for n in range(20)),
                                          first_id=301),
          "DOC060_Letter.pdf": a_paper("DOC060_Letter.pdf", "Admit that the rent was late.", first_id=401)}
    assert library.copied_from("DOC055_Requests.pdf", of, frozenset())[1] == 1, "DOC053 is not the shorter: only the lease is copied"
    search = a_search_of(data, of)
    assert search._elsewhere(["DOC055_Requests.pdf"]) >= {library.said_as(one) for one in mine[1:]}, "in DOC053, which it names"
    assert library.said_as("Admit that the rent was late.") not in search._elsewhere(["DOC055_Requests.pdf"]), \
        "DOC060 has it too, and is not named: it may have copied it out of this one"
    found, left_out, _ = search.in_its_own_words(["DOC055_Requests.pdf"], "What is it about?", [paper[1], paper[0]])
    assert paper[1] not in found and paper[0] in found and len(found) == 2, "the other set's requests went, another of its own came"
    assert {library.said_as(one) for one in mine[1:]} <= left_out, "and they are taken out of what is kept of it too"
    monkeypatch.setattr(library, "OWN_IS_ITS_ALONE", False)
    found, _, _ = search.in_its_own_words(["DOC055_Requests.pdf"], "What is it about?", [paper[1], paper[0]])
    assert paper[1] in found


def test_a_note_to_the_reader_that_several_documents_have_is_known_and_a_manuals_own_instruction_is_not_one(data, monkeypatch):
    """The test puck, 1 January: a note that tells the reader what to do was said as what the document does."""
    note = "Working note: record where every entry is from, and check the sums."
    bare = "Verify every sum before you rely on it."
    of = {f"LOG{n}.pdf": a_paper(f"LOG{n}.pdf", f"The log has {n} entries.", note, bare, "The porter keeps the keys.", "Record LOG2",
                                 first_id=100 * n) for n in (1, 2, 3)}
    of["Manual.pdf"] = a_paper("Manual.pdf", "Keep the filter clean and dry.", "Check the oil every month.", first_id=900)
    search = a_search_of(data, of)
    assert search.tells_its_reader(note) and search.tells_its_reader(bare)
    checklist = "Filing checklist: confirm the sender; keep the envelope; compare the dates."
    of = {f"LOG{n}.pdf": a_paper(f"LOG{n}.pdf", f"The log has {n} entries.", checklist, first_id=500 + 10 * n) for n in (1, 2, 3)}
    assert a_search_of(data, of).tells_its_reader(checklist)
    search = a_search_of(data, {f"LOG{n}.pdf": a_paper(f"LOG{n}.pdf", f"The log has {n} entries.", note, bare, "The porter keeps the keys.",
                                                         "Record LOG2", first_id=100 * n) for n in (1, 2, 3)}
                             | {"Manual.pdf": a_paper("Manual.pdf", "Keep the filter clean and dry.", "Check the oil every month.", first_id=900)})
    for own in ("Keep the filter clean and dry.", "The porter keeps the keys.", "Record LOG2", "The log has 1 entries."):
        assert not search.tells_its_reader(own), own
    monkeypatch.setattr(library, "TO_ITS_READER", None)
    assert not search.tells_its_reader(note)


def test_what_a_deposition_reads_back_of_the_witness_s_interview_is_the_interview_s_and_not_her_testimony(data):
    """The test puck, 1 January: what a deposition read back of the witness's interview was said as her sworn testimony."""
    interview = ("Owen says he parked the van in the yard.", "He recalls telling the day shift about the brake.", "Yes.")
    own = ("1 Q: Did you report the brake?", "2 A: Yes.", "3 Q: In writing?", "4 A: No.", "The excerpt is incomplete.")
    back = ("5 Q: Is this what your interview records?", "6 A: Owen says he parked the van in the yard.",
            "7 Q: Is this what your interview records?", "8 A: He recalls telling the day shift about the brake.")
    paper = a_paper("DOC070_Deposition_Owen_Tarrant.pdf", *own, "The witness is asked about the account in DOC047.", *back,
                    *interview[:2], first_id=201)
    of = {"DOC047_Interview_Owen_Tarrant.pdf": a_paper("DOC047_Interview_Owen_Tarrant.pdf", *interview, "He was not on shift that night.",
                                                       first_id=101),
          "DOC070_Deposition_Owen_Tarrant.pdf": paper}
    search = a_search_of(data, of)
    assert search.is_an_account("DOC070_Deposition_Owen_Tarrant.pdf")
    _, left_out, _ = search.in_its_own_words(["DOC070_Deposition_Owen_Tarrant.pdf"], "What is it about?", list(paper))
    assert {library.said_as(one) for one in interview[:2] + back[1::2]} <= left_out, "read back, with its line's marker or without"
    assert not {library.said_as(one) for one in own} & left_out, "a short answer is hers, though the interview has it too"


def test_a_document_with_next_to_nothing_of_its_own_is_given_as_it_was(data):
    paper = a_paper("DOC056_Bundle.pdf", *QUOTED[1:], "End of bundle.")
    of = {"DOC012_Lease.pdf": a_paper("DOC012_Lease.pdf", *LEASE, first_id=101), "DOC056_Bundle.pdf": paper}
    assert a_search_of(data, of).in_its_own_words(["DOC056_Bundle.pdf"], "What is it about?", paper) == (paper, frozenset(), 0)


SAID = ("Owen says he left the van in the yard. He recalls telling the day shift about the brake. He does not recall who came after him. "
        "He believes the door was open. The notes were taken by the manager of the depot and were not signed.")


@pytest.mark.parametrize("file, text, account", [
    ("case/interview_owen_tarrant.txt", SAID, True), ("Deposition-of-Owen-Tarrant.pdf", SAID, True),
    ("Statement of Nadia Brook.md", "I was loading the van. I heard a bang and I did not see who had been there.", True),
    ("bank_statement_march.pdf", "Opening balance 410. Paid in 1,200. Paid out 380. Closing balance 1,230.", False),
    ("deposition_exhibit_list.pdf", "Exhibit 1, the invoice. Exhibit 2, the photograph of the yard. Exhibit 3, the repair of the door.", False),
    ("depot_report.pdf", SAID, False),                  # its name does not say that it is somebody's account
    ("interview_empty.pdf", "", False),
])
def test_what_somebody_said_is_told_by_its_name_and_its_words(file, text, account):
    from llm.library import gives_an_account
    assert gives_an_account(file, text) is account


def test_the_search_says_which_document_is_an_account(data, ingest):
    put(data, "interview_owen_tarrant.txt", SAID)
    put(data, "household_notes.txt", HOUSE)
    ingest.sync()
    search = search_of(data)
    assert search.is_an_account("interview_owen_tarrant.txt") and not search.is_an_account("household_notes.txt")
    assert not search.is_an_account("gone.txt")
