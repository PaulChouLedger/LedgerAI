"""Tests for what each stage makes of a document (aura/ingest/stages.py).

The files are read for real and kept in SQLite; the embedding model is stood in for.

Run:  .venv/bin/python -m pytest tests/aura/test_ingest_stages.py -q
"""

import numpy as np
import pytest

from ingest_stand_ins import Words, put

from ingest import config, queue, stages, store                             # noqa: E402
from ingest.records import ERROR, NEW, READY, Block, Parsed, Unreadable    # noqa: E402

NOTES = """# Tradespeople

The plumber is Gareth Pike. His number is 555 0177.

# The NorthGate lease

It was signed on 3 May 2026 and costs 1,450.00 dollars a month.
"""


@pytest.fixture
def db(tmp_path):
    held = store.Store(tmp_path)
    yield held
    held.close()


def taken(db, tmp_path, name="notes.md", text=NOTES):
    """A file of the user's as a document that has arrived, with its jobs."""
    put(tmp_path, name, text)
    queue.look(db, tmp_path / "input")
    queue.plan(db)
    return store.documents.named(db, name)


def a_pdf(path, pages: int):
    import pymupdf
    with pymupdf.open() as document:
        for number in range(pages):
            document.new_page().insert_text((72, 300), f"Page {number + 1} says that the boiler was looked at.")
        document.save(path)


# --- Reading ----------------------------------------------------------------------------------

def test_a_file_is_read_into_passages_with_where_each_stands(db, tmp_path):
    document = taken(db, tmp_path)
    stages.read(db, document, tmp_path / "input")
    found = store.passages.of(db, document.id)
    assert [(passage.order, passage.heading, passage.text) for passage in found] == [
        (0, "Tradespeople", "The plumber is Gareth Pike. His number is 555 0177."),
        (1, "The NorthGate lease", "It was signed on 3 May 2026 and costs 1,450.00 dollars a month.")]
    assert [passage.parts for passage in found] == [((0, None, 1, 1),), ((0, None, 2, 1),)]


def test_what_stands_in_a_passage_as_written_is_noted(db, tmp_path):
    document = taken(db, tmp_path)
    stages.read(db, document, tmp_path / "input")
    second = store.passages.of(db, document.id)[1]
    spans = store.passages.spans_of(db, [second.id])[second.id]
    assert ("date", "3 May 2026") in {(span.type, span.as_written) for span in spans}
    assert ("amount", "1,450.00 dollars") in {(span.type, span.as_written) for span in spans}


def test_a_passage_is_looked_up_by_its_sentences_its_heading_and_its_names_parts(db, tmp_path):
    document = taken(db, tmp_path)
    stages.read(db, document, tmp_path / "input")
    said = [row[0] for row in db.read("select said from sentences_fts order by rowid")]
    # Each by its words that say something: a sentence is as long as those.
    assert said == ["Tradespeople", "plumber Gareth Pike", "number 555 0177",
                    "NorthGate lease North Gate", "signed 3 May 2026 costs 1 450 00 dollars month"]


def test_a_file_that_is_read_cannot_be_asked_about_yet(db, tmp_path):
    document = taken(db, tmp_path)
    stages.read(db, document, tmp_path / "input")
    assert store.documents.numbered(db, document.id).state == NEW
    assert store.passages.vectors(db)[0] == [] and store.passages.having(db, '"plumber"') == []


def test_read_again_a_file_gives_the_same_and_nothing_twice(db, tmp_path):
    document = taken(db, tmp_path)
    stages.read(db, document, tmp_path / "input")
    first = [(passage.heading, passage.text, passage.parts) for passage in store.passages.of(db, document.id)]
    counts = [db.read(f"select count(*) from {table}") for table in ("passages", "spans", "passages_fts", "sentences_fts")]
    stages.read(db, document, tmp_path / "input")
    assert [(passage.heading, passage.text, passage.parts) for passage in store.passages.of(db, document.id)] == first
    assert [db.read(f"select count(*) from {table}") for table in ("passages", "spans", "passages_fts", "sentences_fts")] == counts


def test_what_the_code_counted_of_a_conversation_is_kept(db, tmp_path):
    chat = "\n".join(f"[{day:02d}/03/2026, 09:1{day % 10}:00] {'Ada' if day % 2 else 'Bo'}: Message number {day} about the boat."
                     for day in range(1, 29))
    document = taken(db, tmp_path, "chat.txt", chat)
    stages.read(db, document, tmp_path / "input")
    counted = store.documents.numbered(db, document.id).counted
    assert counted["messages"] == 28 and dict(counted["by"]) == {"Ada": 14, "Bo": 14}


def test_a_file_nothing_can_be_made_of_says_why(db, tmp_path):
    with pytest.raises(Unreadable, match="there is no text in it"):
        stages.read(db, taken(db, tmp_path, "empty.txt", "  \n"), tmp_path / "input")
    with pytest.raises(Unreadable, match=r"\.exe is not a kind of file that is read"):
        stages.read(db, taken(db, tmp_path, "setup.exe", "MZ"), tmp_path / "input")
    with pytest.raises(Unreadable, match="it is damaged, or is not a .pdf file"):
        stages.read(db, taken(db, tmp_path, "letter.pdf", "not a PDF"), tmp_path / "input")


def test_the_pages_of_a_file_that_has_them_are_counted(db, tmp_path):
    (tmp_path / "input").mkdir()
    a_pdf(tmp_path / "input" / "boiler.pdf", 3)
    queue.look(db, tmp_path / "input")
    document = store.documents.named(db, "boiler.pdf")
    stages.read(db, document, tmp_path / "input")
    now = store.documents.numbered(db, document.id)
    assert (now.pages, now.pictures) == (3, 0)
    assert store.documents.numbered(db, taken(db, tmp_path).id).pages == 0


def test_what_is_printed_names_the_document_by_its_number_and_counts(db, tmp_path, capsys):
    document = taken(db, tmp_path)
    capsys.readouterr()
    stages.read(db, document, tmp_path / "input")
    stages.embed(db, store.documents.numbered(db, document.id), Words())
    printed = capsys.readouterr().out
    assert printed.startswith(f"[ingest] Document {document.id} is read: 2 passages, in ")
    assert printed.count("\n") == 1
    for word in ("notes", "plumber", "Gareth", "NorthGate", "555"):
        assert word not in printed


# --- The vectors ------------------------------------------------------------------------------

LONG = "\n\n".join(f"# Matter {number}\n\nWhat was agreed about matter {number} is written here." for number in range(1, 21))


def test_the_passages_get_their_vectors_a_few_at_a_time(db, tmp_path):
    document = taken(db, tmp_path, "minutes.md", LONG)
    stages.read(db, document, tmp_path / "input")
    embedder, calls = Words(), 0
    assert len(store.passages.without_vector(db, document.id)) == 20
    while True:
        calls += 1
        whole = stages.embed(db, store.documents.numbered(db, document.id), embedder)
        left = len(store.passages.without_vector(db, document.id))
        assert left == max(20 - calls * config.EMBEDDED_AT_ONCE, 0) and whole == (left == 0)
        if whole:
            break
    assert [len(lot) for lot in embedder.texts] == [8, 8, 4]


def test_a_passage_is_embedded_under_its_files_name_and_its_heading(db, tmp_path):
    document = taken(db, tmp_path, "house_notes.md", NOTES)
    stages.read(db, document, tmp_path / "input")
    embedder = Words()
    stages.embed(db, store.documents.numbered(db, document.id), embedder)
    assert embedder.texts == [["house notes: Tradespeople\nThe plumber is Gareth Pike. His number is 555 0177.",
                               "house notes: The NorthGate lease\nIt was signed on 3 May 2026 and costs 1,450.00 dollars a month."]]
    first = store.passages.of(db, document.id)[0]
    kept = np.frombuffer(db.read("select vector from passages where id = ?", (first.id,))[0][0], np.float32)
    assert np.allclose(kept, embedder([embedder.texts[0][0]])[0])


def test_a_process_that_ended_between_two_lots_goes_on_where_it_left_off(db, tmp_path):
    """The vectors that were made are kept: only the passages without one are given to the model."""
    document = taken(db, tmp_path, "minutes.md", LONG)
    stages.read(db, document, tmp_path / "input")
    stages.embed(db, document, Words())
    later = Words()
    while not stages.embed(db, store.documents.numbered(db, document.id), later):
        pass
    assert sum(len(lot) for lot in later.texts) == 12
    assert stages.embed(db, document, later) is True and sum(len(lot) for lot in later.texts) == 12


def test_through_the_queue_a_file_can_be_asked_about_when_its_last_vector_is_made(db, tmp_path):
    document = taken(db, tmp_path, "minutes.md", LONG)
    do = stages.of(tmp_path / "input", Words())
    states = []
    while queue.work(db, do) is not None:
        states.append(store.documents.numbered(db, document.id).state)
    # read, eight, eight, four; and its dates and its names, asked about meanwhile
    assert states == [NEW, NEW, NEW, READY, READY, READY]
    assert len(store.passages.vectors(db)[0]) == 20 and len(store.passages.having(db, '"agreed"')) == 20


def test_a_file_nothing_can_be_made_of_is_said_so_through_the_queue(db, tmp_path):
    document = taken(db, tmp_path, "empty.txt", "\n")
    do = stages.of(tmp_path / "input", Words())
    while queue.work(db, do) is not None:
        pass
    now = store.documents.numbered(db, document.id)
    assert (now.state, now.error) == (ERROR, "there is no text in it")


# --- The days of its dates --------------------------------------------------------------------

MAIL = """From: Noor <noor@halden-books.example>
Date: Monday 9 March 2026, 08:42
Subject: The receipts

Could you send me the receipts by Friday of next week? The return is due three weeks from today.
"""


def days_kept(db):
    return db.read("select as_written, from_day, to_day, sure from spans where type = 'date' order by passage, at")


def test_the_days_of_a_documents_dates_are_noted_of_what_stands_in_its_passages(db, tmp_path, capsys):
    document = taken(db, tmp_path, "mail.txt", MAIL)
    stages.read(db, document, tmp_path / "input")
    as_read = days_kept(db)
    assert ("Friday of next week", None, None, 1.0) in as_read, "reading a passage says only what is written"
    capsys.readouterr()
    assert stages.dates(db, document) is None, "done in one go"
    assert days_kept(db) == [("Monday 9 March 2026", "2026-03-09", "2026-03-09", 1.0),
                             ("Friday of next week", "2026-03-20", "2026-03-20", 0.95),
                             ("three weeks from today", "2026-03-30", "2026-03-30", 0.95)]
    printed = capsys.readouterr().out
    assert printed == f"[ingest] Document {document.id}: the day of 3 of its 3 dates is worked out\n"
    # done again it gives the same, and nothing else that stands in a passage is touched
    others = db.read("select * from spans where type != 'date' order by passage, at")
    stages.dates(db, document)
    assert len(days_kept(db)) == 3 and days_kept(db)[1][1] == "2026-03-20"
    assert db.read("select * from spans where type != 'date' order by passage, at") == others and others


def test_the_days_are_worked_out_through_the_queue_after_the_file_can_be_asked_about(db, tmp_path):
    document = taken(db, tmp_path, "mail.txt", MAIL)
    do = stages.of(tmp_path / "input", Words())
    assert [stage for stage, _version in config.STAGES][2] == "dates" and config.FOUND_FROM == "embed"
    done = []
    while (job := queue.work(db, do)) is not None:
        done.append((job.stage, store.documents.numbered(db, document.id).state))
    assert done == [("parse", NEW), ("embed", READY), ("dates", READY), ("names", READY)]
    assert ("Friday of next week", "2026-03-20", "2026-03-20", 0.95) in days_kept(db)


def test_a_document_without_a_date_has_nothing_to_work_out(db, tmp_path, capsys):
    document = taken(db, tmp_path, "note.txt", "The plumber is Gareth Pike.\n")
    stages.read(db, document, tmp_path / "input")
    stages.dates(db, document)
    assert capsys.readouterr().out.endswith(f"[ingest] Document {document.id}: the day of 0 of its 0 dates is worked out\n")


# --- The names in it --------------------------------------------------------------------------

def test_the_names_in_a_document_are_noted_where_they_stand_and_linked(db, tmp_path, capsys):
    document = taken(db, tmp_path, "yard.md", "Korda Boatworks was founded by Ottilie Brandis. Ottilie draws every job.\n")
    stages.read(db, document, tmp_path / "input")
    capsys.readouterr()
    stages.named(db, document)
    [passage] = store.passages.of(db, document.id)
    assert db.read("select t.name, m.as_written, m.at, m.passage from mentions m join things t on t.id = m.thing order by m.at") == [
        ("Korda Boatworks", "Korda Boatworks", 0, passage.id), ("Ottilie Brandis", "Ottilie Brandis", 31, passage.id),
        ("Ottilie", "Ottilie", 48, passage.id)]
    assert [(link.relation, link.why) for link in store.things.links(db)] == [("same", "part")]
    # what it prints has counts, and no name
    assert capsys.readouterr().out == (f"[ingest] Document {document.id}: 3 names stand in it; of the 3 things there are, "
                                       "1 pair(s) are or may be one\n")
    # done again it gives the same
    before = (store.things.every(db), store.things.links(db), db.read("select * from mentions order by passage, at"))
    stages.named(db, document)
    assert (store.things.every(db), store.things.links(db), db.read("select * from mentions order by passage, at")) == before


def test_a_document_read_again_has_the_names_it_has_now(db, tmp_path):
    document = taken(db, tmp_path, "yard.md", "The yard is run by Ottilie Brandis.\n")
    stages.read(db, document, tmp_path / "input")
    stages.named(db, document)
    put(tmp_path, "yard.md", "The yard is run by Bram Tessel.\n")
    stages.read(db, document, tmp_path / "input")
    assert db.read("select count(*) from mentions") == [(0,)], "the passages it stood in are gone, and it with them"
    stages.named(db, document)
    assert [thing.name for thing in store.things.every(db)] == ["Bram Tessel"]
    assert db.read("select name from things") == [("Bram Tessel",)], "a name nothing has any more is no thing"


# --- How far a file is ------------------------------------------------------------------------

def how_far(db, document) -> float:
    return store.documents.numbered(db, document.id).progress


def test_a_file_without_pages_is_as_far_as_its_vectors_are(db, tmp_path):
    document = taken(db, tmp_path, "minutes.md", LONG)
    stages.read(db, document, tmp_path / "input")
    said = [how_far(db, document)]
    while not stages.embed(db, store.documents.numbered(db, document.id), Words()):
        said.append(how_far(db, document))
    said.append(how_far(db, document))
    assert said == [0.0, 0.4, 0.8, config.NOT_YET], "whole is said when it can be asked about, not before"


def pages_read(monkeypatch, pages: int, scans: int, passages: int, seen: list, db, document):
    """A file of `pages` pages, the first `scans` of them pictures, that becomes `passages`
    passages; `seen` gets how far the document was said to be after each page."""
    def read(path, page_read=None):
        for number in range(pages):
            page_read(number + 1, pages, number < scans)
            seen.append(how_far(db, document))
        return Parsed([Block(f"What page {number} says.", f"Matter {number}") for number in range(passages)], pictures=scans)
    monkeypatch.setattr(stages.parse, "read", read)


def test_a_file_with_pages_moves_while_they_are_read_and_goes_on_from_there(db, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "NOTED_EVERY_S", 0)
    document, seen = taken(db, tmp_path, "paper.pdf", "x"), []
    pages_read(monkeypatch, 10, 0, 40, seen, db, document)
    stages.read(db, document, tmp_path / "input")
    # Ten pages are worth five passages, and are taken to become forty: a ninth of the work.
    assert seen == pytest.approx([round(0.5 * read / 45, 3) for read in range(1, 11)])
    assert how_far(db, document) == pytest.approx(5 / 45, abs=0.001)
    stages.embed(db, store.documents.numbered(db, document.id), Words())
    assert how_far(db, document) == pytest.approx(13 / 45, abs=0.001)


def test_a_page_that_is_a_picture_counts_for_more_than_another(db, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "NOTED_EVERY_S", 0)
    document, seen = taken(db, tmp_path, "scan.pdf", "x"), []
    pages_read(monkeypatch, 4, 2, 4, seen, db, document)
    stages.read(db, document, tmp_path / "input")
    picture, page, guess = config.A_SCANNED_PAGE_AS_PASSAGES, config.A_PAGE_AS_PASSAGES, 4 * config.PASSAGES_A_PAGE
    worth = [picture, 2 * picture, 2 * picture + page, 2 * picture + 2 * page]
    # While the pages are read, those to come are taken to be as those so far.
    assert seen == pytest.approx([worth[0] / (worth[0] * 4 / 1 + guess),
                                  worth[1] / (worth[1] * 4 / 2 + guess),
                                  worth[2] / (worth[2] * 4 / 3 + guess),
                                  worth[3] / (worth[3] + guess)], abs=0.001)
    now = store.documents.numbered(db, document.id)
    assert (now.pages, now.pictures) == (4, 2) and now.progress == pytest.approx(worth[3] / (worth[3] + 4), abs=0.001)


def test_it_never_goes_back_when_a_file_becomes_more_passages_than_its_pages_promised(db, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "NOTED_EVERY_S", 0)
    document, seen = taken(db, tmp_path, "dense.pdf", "x"), []
    pages_read(monkeypatch, 2, 0, 200, seen, db, document)      # a hundred passages a page where four were guessed
    stages.read(db, document, tmp_path / "input")
    said = seen + [how_far(db, document)]
    while not stages.embed(db, store.documents.numbered(db, document.id), Words()):
        said.append(how_far(db, document))
    assert said == sorted(said) and said[1] == said[2] == said[3] == said[4] < said[5], "it stands still until the vectors have caught up"
    assert max(said) < 1


def test_how_far_it_is_is_not_written_for_every_page_of_a_hundred(db, tmp_path, monkeypatch):
    """A hundred pages are read in a few seconds: a write for each would be a hundred writes."""
    document, seen = taken(db, tmp_path, "long.pdf", "x"), []
    pages_read(monkeypatch, 100, 0, 10, seen, db, document)
    clock = iter([number * 0.1 for number in range(1000)])
    monkeypatch.setattr(stages.time, "monotonic", lambda: next(clock))
    stages.read(db, document, tmp_path / "input")
    assert 15 <= len(set(seen)) <= 21          # every half second of ten, not every tenth
    assert seen == sorted(seen)
