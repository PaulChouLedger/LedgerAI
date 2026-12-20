"""Tests for what the chat side asks of the user's documents (aura/ingest/api.py): the one module
of the ingest it imports.

The ingest runs for real on files of the test's own, with a stand-in for the embedding model
(two texts are as close as the words they share).

Run:  .venv/bin/python -m pytest tests/aura/test_ingest_api.py -q
"""

import ast
import threading
import time

import numpy as np
import pytest

from ingest_stand_ins import REPO, Words, put

from ingest import api, config, run, store               # noqa: E402
from ingest.records import Found                         # noqa: E402

PLUMBER = "Tradespeople\n\nThe plumber is Dev Okafor, 555 0177.\n"
ALARM = "Alarm\n\nThe burglar alarm is by the front door. The code is 2749.\n"
LONG = "\n\n".join(f"Room {number}\n\nThe radiator in room {number} was bled in March and holds its heat." for number in range(1, 41))


@pytest.fixture
def data(tmp_path):
    (tmp_path / "input").mkdir()
    return tmp_path


@pytest.fixture
def ingest(data):
    one = run.Ingest(data, Words())
    yield one
    one.close()


# --- What there is ----------------------------------------------------------------------------

def test_the_files_and_the_database_are_where_the_ingest_has_them(data):
    assert api.input_dir(data) == run.input_dir(data) == data / "input"
    assert api.database(data) == store.database(data) == data / "embeddings" / "ingest.db"


def test_every_passage_that_can_be_asked_about_comes_in_the_order_of_the_names_and_of_each_file(data, ingest):
    put(data, "notes.txt", PLUMBER + "\n" + ALARM)
    put(data, "alarm.txt", ALARM)
    put(data, "empty.txt", "")
    ingest.sync()
    documents = api.Documents(data, Words())
    every = documents.every()
    assert [(one.file, one.heading, one.score) for one in every] == [
        ("alarm.txt", "Alarm", 0.0), ("notes.txt", "Tradespeople", 0.0), ("notes.txt", "Alarm", 0.0)]
    assert every[1].text == "The plumber is Dev Okafor, 555 0177." and every[1].parts and every[1].id
    assert documents.document("notes.txt") == every[1:] and [one.id for one in documents.document("notes.txt")] == [one.id for one in every[1:]]
    assert documents.document("empty.txt") == [] and documents.document("no such file") == []
    assert documents.unreadable() == {"empty.txt": "there is no text in it"}
    files = documents.files()
    about = (data / "input" / "notes.txt").stat()
    assert sorted(files) == ["alarm.txt", "notes.txt"], "only what can be asked about"
    assert files["notes.txt"] == {"size": about.st_size, "mtime_ns": about.st_mtime_ns, "counted": {}}
    documents.close()


def test_a_document_that_is_not_embedded_yet_is_not_among_them(data, ingest):
    put(data, "heating.txt", LONG)
    ingest.sync()
    documents = api.Documents(data, Words())
    assert len(documents.every()) == 40
    put(data, "heating.txt", LONG + "\n\nRoom 41\n\nIt has no radiator.")
    ingest.look()
    ingest.look()
    assert documents.every() == [] and documents.files() == {}, "it is another file now, and that one is not read yet"
    ingest.work()
    assert len(documents.every()) == 41
    documents.close()


def test_the_generation_is_another_when_a_document_can_be_asked_about_or_no_longer(data, ingest):
    documents = api.Documents(data, Words())
    seen = [documents.generation()]
    file = put(data, "notes.txt", PLUMBER)
    ingest.sync()
    seen.append(documents.generation())
    ingest.sync()
    assert documents.generation() == seen[-1], "nothing changed"
    file.unlink()
    ingest.sync()
    seen.append(documents.generation())
    assert len(set(seen)) == 3
    documents.close()


# --- The search, as the chat side asks it -----------------------------------------------------

def test_the_search_is_asked_through_it(data, ingest):
    put(data, "notes.txt", PLUMBER + "\n" + ALARM)
    put(data, "garden.txt", "Lawn\n\nMow the lawn weekly from April.\n")
    ingest.sync()
    asked = Words()
    documents = api.Documents(data, asked)
    assert documents.embed is asked
    assert [one.heading for one in documents.by_meaning("plumber", 1, 0.1)] == ["Tradespeople"]
    assert [one.heading for one in documents.by_words("What is the code of the alarm?", 4, 0.8)] == ["Alarm"]
    assert documents.share("What is the code of the alarm?") == 1.0 and documents.share("Thank you.") == 0.0
    assert documents.rare_together("the plumber's code", 0.5, 1) == 1
    assert documents.vector("Who is the plumber?") == pytest.approx(Words()(["Who is the plumber?"])[0])
    documents.close()


def test_passages_are_scored_again_for_another_question_in_the_order_given(data, ingest):
    put(data, "notes.txt", PLUMBER + "\n" + ALARM)
    ingest.sync()
    documents = api.Documents(data, Words())
    its = documents.document("notes.txt")
    again = documents.scored("the alarm by the front door", its)
    assert [(one.id, one.heading, one.text, one.parts) for one in again] == [(one.id, one.heading, one.text, one.parts) for one in its], \
        "the same passages, in their order"
    assert again[1].score > again[0].score and [one.score for one in its] == [0.0, 0.0]
    by_meaning = {one.id: one.score for one in documents.by_meaning("the alarm by the front door", 9, -1.0)}
    assert [one.score for one in again] == pytest.approx([by_meaning[one.id] for one in again])
    assert documents.scored("the alarm", []) == []
    documents.close()


def test_a_question_is_embedded_once_whatever_is_asked_of_it(data, ingest):
    put(data, "notes.txt", PLUMBER + "\n" + ALARM)
    ingest.sync()
    asked = Words()
    documents = api.Documents(data, asked)
    documents.by_meaning("Who is the plumber?", 3, 0.0)
    documents.by_words("Who is the plumber?", 3, 0.8)
    documents.vector("Who is the plumber?")
    documents.scored("Who is the plumber?", documents.document("notes.txt"))
    assert asked.texts == [["Who is the plumber?"]]
    documents.close()


# --- Which day a date is ----------------------------------------------------------------------

MAIL = ("From: Noor <noor@halden-books.example>\nDate: Monday 9 March 2026, 08:42\nSubject: The receipts\n\n"
        "Could you send me the receipts by Friday of next week? The return is due three weeks from today. "
        "I wrote to the bank today, and the shop is shut on 3 April 2026.\n")
INVOICE = "Halden Books\n\nInvoice date: 03/04/2026. Survey 14/02/2026. Fitted 27/03/2026. Paid 05/05/2026.\n"
LEASE = "This lease is made on 1 September 2023 between Corvane Estates and the tenant.\n\nThe rent is looked at again next year.\n"


def test_she_can_be_told_which_day_a_date_is_that_does_not_say_so_itself(data, ingest):
    put(data, "mail.txt", MAIL)
    put(data, "invoice.txt", INVOICE)
    put(data, "lease.txt", LEASE)
    ingest.sync()
    documents = api.Documents(data, Words())
    every = documents.every()
    assert documents.days(every) == [
        ("invoice.txt", "03/04/2026", "Friday 3 April 2026"),       # read the way its other dates are written
        ("mail.txt", "Friday of next week", "Friday 20 March 2026"),
        ("mail.txt", "three weeks from today", "Monday 30 March 2026")]
    # not: a date that is written out, "today", figures that read one way or the same both ways,
    # and what is counted from a day that is not surely the document's own (the lease's "next year")
    assert documents.days([one for one in every if one.file == "lease.txt"]) == []
    assert documents.days([]) == [] and documents.days([Found("Your documents", "", "You have three.", 0.4)]) == []
    documents.close()


def test_a_date_written_the_same_in_two_places_that_is_two_days_is_not_said(data, ingest):
    put(data, "log.txt", "\n\n".join(f"{day} June 2025, 09:00, Ilse Brandt: The yard rings back tomorrow about the mast and its "
                                     f"fittings, number {day} of the list." for day in (3, 17)) + "\n")
    put(data, "many.txt", "Date: 9 March 2026\n\n" + " ".join(f"Item {n} is due {n} days from today." for n in range(2, 12)) + "\n")
    ingest.sync()
    documents = api.Documents(data, Words())
    assert documents.days(documents.document("log.txt")) == []
    many = documents.days(documents.document("many.txt"))
    assert len(many) == config.DAYS_SAID and many[0] == ("many.txt", "2 days from today", "Wednesday 11 March 2026")
    documents.close()


# --- The listing, for the upload page ---------------------------------------------------------

def test_the_listing_says_what_became_of_each_file(data, ingest):
    assert api.listing(data) == []
    put(data, "notes.txt", PLUMBER + "\n" + ALARM)
    put(data, "scan.pdf", "not a PDF")
    put(data, "alarm.txt", ALARM)
    (data / "input" / ".upload-part").write_text("half a file")
    (data / "input" / "folder").mkdir()
    assert api.listing(data) == [{"name": "alarm.txt"}, {"name": "notes.txt"}, {"name": "scan.pdf"}]
    ingest.sync()
    found = api.listing(data)
    assert found[:2] == [{"name": "alarm.txt", "passages": 1}, {"name": "notes.txt", "passages": 2}]
    assert found[2].keys() == {"name", "error"} and found[2]["error"]

    time.sleep(0.01)
    put(data, "alarm.txt", ALARM + "\nIt is tested in May.\n")      # changed: what there is, is the old file's
    assert api.listing(data)[0] == {"name": "alarm.txt"}
    (data / "input" / "notes.txt").unlink()
    assert [file["name"] for file in api.listing(data)] == ["alarm.txt", "scan.pdf"]


def test_the_listing_of_a_folder_that_has_no_files_folder_is_empty(tmp_path):
    assert api.listing(tmp_path / "nothing here yet") == [] and api.settled(tmp_path / "nothing here yet")


def test_the_listing_makes_no_database_where_there_is_none(tmp_path):
    """A new device, or one just reset, before the ingest's process has looked: the upload page and
    the screen list what is there, and nothing is written for a reset to erase again."""
    put(tmp_path, "notes.txt", PLUMBER)
    assert api.listing(tmp_path) == [{"name": "notes.txt"}]
    assert sorted(path.relative_to(tmp_path).as_posix() for path in tmp_path.rglob("*")) == ["input", "input/notes.txt"]


def test_the_listing_says_how_far_a_file_is_while_it_is_read(data):
    """The user at the upload page, 15 December: the bars "should be progressive as ingestion progress is
    made and filled once ingestion is complete"."""
    seen = []

    class Watched(Words):
        def __call__(self, texts):
            seen.append((len(texts), api.listing(data)))
            return super().__call__(texts)

    put(data, "heating.txt", LONG)
    put(data, "alarm.txt", ALARM)
    ingest = run.Ingest(data, Watched())
    ingest.sync()
    ingest.close()
    assert [given for given, _found in seen] == [1] + [config.EMBEDDED_AT_ONCE] * (40 // config.EMBEDDED_AT_ONCE)
    assert seen[0][1] == [{"name": "alarm.txt", "progress": 0.0}, {"name": "heating.txt"}], "a file not begun says nothing"
    of_heating = [found[1] for _given, found in seen if found[0] == {"name": "alarm.txt", "passages": 1}]
    assert all(one.keys() == {"name", "progress"} for one in of_heating)
    how_far = [one["progress"] for one in of_heating]
    assert how_far == sorted(how_far) and how_far[0] == 0.0 and 0.5 < how_far[-1] < 1, "it goes on, and is never whole"
    assert api.listing(data) == [{"name": "alarm.txt", "passages": 1}, {"name": "heating.txt", "passages": 40}]


def test_the_documents_are_settled_when_every_file_is_taken_as_it_is_and_worked_on(data, ingest):
    documents = api.Documents(data, Words())
    assert documents.settled() and api.settled(data), "no file, nothing to wait for"
    put(data, "notes.txt", PLUMBER)
    put(data, "scan.pdf", "not a PDF")
    assert not documents.settled(), "the ingest has not seen them"
    ingest.look()
    ingest.look()
    assert not documents.settled(), "seen, and not read"
    ingest.work()
    assert documents.settled() and api.settled(data), "one can be asked about, and of the other nothing could be made"
    time.sleep(0.01)
    put(data, "notes.txt", PLUMBER + "\nThe electrician is Ana Ruiz.\n")
    assert not documents.settled(), "it is another file than the one that was read"
    documents.close()


def test_what_only_reads_may_be_asked_from_any_thread(data, ingest):
    """The upload page's server and the reader of long documents (llm/reads.py) have threads of their own."""
    put(data, "notes.txt", PLUMBER)
    ingest.sync()
    documents = api.Documents(data, Words())
    documents.every()
    said = []

    def asks():
        try:
            said.append((len(documents.every()), sorted(documents.files()), documents.settled(), documents.generation() > 0,
                         api.listing(data), documents.listing()))
        except Exception as error:      # pragma: no cover
            said.append(error)
    other = threading.Thread(target=asks)
    other.start()
    other.join()
    assert said == [(1, ["notes.txt"], True, True, [{"name": "notes.txt", "passages": 1}], [{"name": "notes.txt", "passages": 1}])]
    documents.close()


# --- How it is built --------------------------------------------------------------------------

def test_the_chat_side_imports_the_ingest_through_this_module_alone():
    """Whatever of the app is not the ingest names `ingest.api` and no other module of it."""
    others = []
    for path in sorted((REPO / "aura").rglob("*.py")):
        if "ingest" in path.relative_to(REPO / "aura").parts[:1]:
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            names = [node.module] if isinstance(node, ast.ImportFrom) and node.module else \
                [alias.name for alias in node.names] if isinstance(node, ast.Import) else []
            if isinstance(node, ast.ImportFrom) and node.module == "ingest":
                names = [f"ingest.{alias.name}" for alias in node.names]
            others += [(path.relative_to(REPO / "aura").as_posix(), name) for name in names
                       if name.split(".")[0] == "ingest" and name != "ingest.api"]
    assert others == []


def test_what_it_gives_is_a_found_passage_with_its_number(data, ingest):
    put(data, "notes.txt", PLUMBER)
    ingest.sync()
    documents = api.Documents(data, Words())
    (one,) = documents.every()
    assert isinstance(one, Found) and api.Found is Found
    assert api.where.sentences(one)[0].text == "The plumber is Dev Okafor, 555 0177."
    assert api.as_embedded("household_notes.txt", "Tradespeople", "The plumber.") == "household notes: Tradespeople\nThe plumber."
    assert np.asarray(documents.vector("plumber")).shape == (256,)
    documents.close()


# --- The names --------------------------------------------------------------------------------

YARD = "Korda Boatworks is run by Ottilie Brandis. Our accountant is Wilhelmina Korda of Upper Wick.\n"
SIGNED = "Our fee for the accounts is 1,900 this year, payable in April.\n\nYours sincerely,\n\nW. Korda\nPartner\n"
FROM_HER = "From: Willa <willa@korda-strand.example>\nTo: Ottilie Brandis\n\nI still have no receipts for the Harrow account.\n\nThanks,\nWilla\n"


def test_what_a_question_names_comes_with_its_other_names_and_its_passages_scored(data, ingest):
    put(data, "yard.md", YARD)
    put(data, "letter.txt", SIGNED)
    put(data, "mail.txt", FROM_HER)
    ingest.sync()
    documents = api.Documents(data, Words())
    [asked] = documents.named("What is the fee of Wilhelmina Korda?")
    assert (asked.name, asked.heard) == ("Wilhelmina Korda", False)
    assert [name for name, _sure in asked.others] == ["W. Korda", "willa@korda-strand.example", "Willa"]
    given = documents.numbered("What is the fee of Wilhelmina Korda?", asked.passages)
    assert [passage.file for passage in given] == ["yard.md", "letter.txt", "mail.txt"] and all(passage.score > 0 for passage in given)
    assert [passage.id for passage in given] == list(asked.passages)
    # how those passages write her under a name that does not say whose it is, and that she only may be it
    assert documents.written_as(given, [asked]) == [("Willa", "Wilhelmina Korda", False)]
    assert documents.written_as(given[:2], [asked]) == [] and documents.written_as([], [asked]) == []
    # a name heard a sound off
    [heard] = documents.named("Who is Wilhelmena Corda?")
    assert (heard.said, heard.name, heard.heard) == ("Wilhelmena Corda", "Wilhelmina Korda", True)
    assert documents.named("What is the capital of Norway?") == []


def test_nothing_is_named_on_a_device_without_documents(data):
    documents = api.Documents(data, Words())
    assert documents.named("What do I know about Wilhelmina Korda?") == [] and documents.numbered("Anything.", []) == []
