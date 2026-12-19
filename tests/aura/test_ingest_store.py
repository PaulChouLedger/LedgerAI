"""Tests for the database of the user's documents (aura/ingest/store/).

It runs for real, on a file in a temporary data folder: SQLite is Python's
own. What a stage makes is made up here (a few passages, vectors of three
numbers); the stages have tests of their own.

Run:  .venv/bin/python -m pytest tests/aura/test_ingest_store.py -q
"""

import ast
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "aura"))

from ingest import config, store                                                    # noqa: E402
from ingest.records import DONE, ERROR, NEW, READY, WAITING, Cut, Indexed, Job, Span    # noqa: E402

PACKAGE = REPO / "aura" / "ingest"


@pytest.fixture
def db(tmp_path):
    held = store.Store(tmp_path)
    yield held
    held.close()


def a_document(db, name="notes.txt", sha256="a" * 64):
    return store.documents.add(db, name, sha256, 120, 1_000)


CUTS = [
    Cut("Tradespeople", "The plumber is Gareth Pike. His number is 555 0177.", ((0, None, 3, 1), (27, None, 3, 2)),
        (Span("id", "555 0177", 41),)),
    Cut("Tradespeople", "The electrician walks over on Fridays.", ((0, None, 4, 1),)),
    Cut("", "The café opens on 3 May 2026.", ((0, 2, 9, 1),), (Span("date", "3 May 2026", 18, "2026-05-03", "2026-05-03", 0.9),)),
]


# --- The file ---------------------------------------------------------------------------------

def test_the_database_is_one_file_in_the_folder_the_reset_erases(tmp_path, db):
    a_document(db)
    assert store.database(tmp_path) == tmp_path / "embeddings" / "ingest.db"
    assert store.database(tmp_path).is_file()
    # ... and nothing of it is anywhere else in the data folder.
    assert {path.name for path in tmp_path.iterdir()} == {"embeddings"}


def test_it_is_in_the_mode_in_which_one_process_writes_while_the_other_reads(db):
    assert db.read("pragma journal_mode") == [("wal",)]


def test_the_search_by_words_is_there(db):
    """FTS5, which SQLite may be built without: the board's, the Mac's and the container's have it."""
    assert db.read("select count(*) from passages_fts") == db.read("select count(*) from sentences_fts") == [(0,)]


def test_a_file_made_another_way_is_emptied_and_made_again(tmp_path, db, monkeypatch):
    document = a_document(db)
    store.passages.put(db, document.id, CUTS)
    before = db.generation()
    db.close()
    monkeypatch.setattr(config, "SCHEMA", config.SCHEMA + 1)
    again = store.Store(tmp_path)
    assert store.documents.every(again) == []
    assert again.read("select count(*) from passages") == [(0,)]
    assert again.read("select count(*) from passages_fts") == [(0,)]
    # Whoever read the old tables finds that what can be found has changed.
    assert again.generation() != before
    again.close()


def test_a_file_that_only_lacks_the_tables_that_came_since_is_given_them_and_keeps_what_it_has(tmp_path, db):
    """The names' tables came with schema 3 (base.py, ADDED). A database of schema 2, which a
    board has that was installed before, is not emptied for them: its documents would be read
    and embedded again for tables they do not fill."""
    document = a_document(db)
    store.passages.put(db, document.id, CUTS)
    with db.writing() as at:                        # as the code of before left it
        for table in ("links", "mentions", "things"):
            at.execute(f"drop table {table}")
        at.execute("update meta set value = '2' where key = 'schema'")
    before = db.generation()
    db.close()
    again = store.Store(tmp_path)
    assert [passage.text for passage in store.passages.of(again, document.id)] == [cut.text for cut in CUTS]
    assert again.read("select value from meta where key = 'schema'") == [(str(config.SCHEMA),)]
    assert store.things.every(again) == [] and store.things.links(again) == []
    assert again.generation() == before, "nothing that can be found has changed"
    again.close()


def test_the_same_file_opened_again_keeps_what_it_has(tmp_path, db):
    document = a_document(db)
    store.passages.put(db, document.id, CUTS)
    db.close()
    again = store.Store(tmp_path)
    assert [passage.text for passage in store.passages.of(again, document.id)] == [cut.text for cut in CUTS]
    again.close()


def test_after_the_reset_has_erased_the_folder_the_store_is_empty_and_works(tmp_path, db):
    """The reset removes data/embeddings/ while the ingest's process and the app both have the
    file open. Each goes on with a new one, which has nothing."""
    document = a_document(db)
    store.passages.put(db, document.id, CUTS)
    shutil.rmtree(tmp_path / "embeddings")
    assert store.documents.every(db) == []
    assert store.passages.vectors(db)[0] == []
    again = a_document(db, "other.txt")
    assert store.passages.put(db, again.id, CUTS) == 3
    assert store.database(tmp_path).is_file()


def test_two_processes_use_it_at_once(tmp_path, db):
    """The app reads while the ingest's process writes, and each finds what the other wrote."""
    document = a_document(db)
    # The writer rests between two writes: without that it may do all forty while this process
    # waits its turn to write once, and this test would have read nothing in between (it failed
    # so three times in twenty-five, on a Mac that had just compiled the package).
    writer = ("import sys, time; sys.path.insert(0, sys.argv[1])\n"
              "from pathlib import Path\n"
              "from ingest import store\n"
              "from ingest.records import Cut\n"
              "db = store.Store(Path(sys.argv[2]))\n"
              "for number in range(40):\n"
              "    store.passages.put(db, int(sys.argv[3]), [Cut('', f'passage {number} of {more}') for more in range(number + 1)])\n"
              "    time.sleep(0.005)\n")
    other = subprocess.Popen([sys.executable, "-c", writer, str(REPO / "aura"), str(tmp_path), str(document.id)])
    seen = set()
    while other.poll() is None:
        texts = [passage.text for passage in store.passages.of(db, document.id)]
        # Never half of a write: every passage there is, is of one and the same writing.
        assert len({text.split(" of ")[0] for text in texts}) <= 1, texts
        seen.add(len(texts))
        store.documents.note(db, document.id, progress=0.5)         # and this one writes meanwhile
    assert other.returncode == 0
    assert len(store.passages.of(db, document.id)) == 40
    assert len(seen) > 1


def test_whoever_opens_it_to_read_does_not_wait_for_the_one_who_writes(tmp_path, db, monkeypatch):
    """The app opens it in a thread of its own each time the upload page asks what became of the
    files, while the ingest may be in the middle of writing a document's passages."""
    document = store.documents.add(db, "notes.txt", "abc", 3, 1)
    monkeypatch.setattr(config, "BUSY_S", 0.2)
    with db.writing() as at:
        at.execute("update documents set progress = 0.5 where id = ?", (document.id,))
        began = time.monotonic()
        other = store.Store(tmp_path)
        assert [one.progress for one in store.documents.every(other)] == [0.0], "as it was before the write"
        assert time.monotonic() - began < 0.15
        other.close()
    assert [one.progress for one in store.documents.every(db)] == [0.5]


def test_each_thread_of_a_process_has_a_connection_of_its_own(db):
    document = a_document(db)
    found = []
    thread = threading.Thread(target=lambda: found.append(store.documents.named(db, "notes.txt")))
    thread.start()
    thread.join()
    assert found == [document]


# --- A write is whole or not at all -----------------------------------------------------------

def test_a_write_that_raises_leaves_nothing(db):
    document = a_document(db)
    with pytest.raises(RuntimeError):
        with db.writing():
            store.passages.put(db, document.id, CUTS)
            store.documents.note(db, document.id, state=READY)
            raise RuntimeError("the power went")
    assert store.passages.of(db, document.id) == []
    assert store.documents.named(db, "notes.txt").state == NEW
    # ... and the next write is not part of the one that failed.
    store.passages.put(db, document.id, CUTS[:1])
    assert len(store.passages.of(db, document.id)) == 1


# --- Documents --------------------------------------------------------------------------------

def test_a_document_is_kept_as_it_arrived(db):
    document = a_document(db)
    assert (document.name, document.sha256, document.size, document.mtime_ns) == ("notes.txt", "a" * 64, 120, 1_000)
    assert (document.state, document.error, document.kind, document.counted, document.progress) == (NEW, "", "", {}, 0)
    assert store.documents.named(db, "notes.txt") == document
    assert store.documents.numbered(db, document.id) == document
    assert store.documents.named(db, "other.txt") is None


def test_documents_come_in_the_order_of_their_names(db):
    for name in ("b.txt", "a.txt", "c.txt"):
        a_document(db, name)
    assert [document.name for document in store.documents.every(db)] == ["a.txt", "b.txt", "c.txt"]


def test_what_is_noted_of_a_document_is_read_back(db):
    document = a_document(db)
    store.documents.note(db, document.id, state=ERROR, error="it wants a password", kind="policy", kind_sure=0.8,
                         counted={"messages": 1430}, progress=0.4)
    now = store.documents.named(db, "notes.txt")
    assert (now.state, now.error, now.kind, now.kind_sure, now.counted, now.progress) == \
        (ERROR, "it wants a password", "policy", 0.8, {"messages": 1430}, 0.4)
    with pytest.raises(ValueError):
        store.documents.note(db, document.id, name="another.txt")


def test_a_file_that_is_another_than_it_was_keeps_its_number_and_nothing_else(db):
    document = a_document(db)
    store.passages.put(db, document.id, CUTS)
    store.jobs.put(db, Job(document.id, "parse", "1", DONE, 0))
    store.documents.note(db, document.id, state=READY, kind="notes", counted={"messages": 3})
    again = store.documents.add(db, "notes.txt", "b" * 64, 150, 2_000)
    assert again.id == document.id
    assert (again.sha256, again.size, again.state, again.kind, again.counted) == ("b" * 64, 150, NEW, "", {})
    assert store.passages.of(db, document.id) == []
    assert store.jobs.of(db, document.id) == []
    assert db.read("select count(*) from passages_fts") == db.read("select count(*) from spans") == [(0,)]
    assert db.read("select count(*) from sentences_fts") == [(0,)]


def test_a_file_written_again_with_what_it_had_keeps_everything(db):
    document = a_document(db)
    store.passages.put(db, document.id, CUTS)
    store.documents.same_bytes(db, document.id, 120, 9_000)
    assert store.documents.named(db, "notes.txt").mtime_ns == 9_000
    assert len(store.passages.of(db, document.id)) == 3


def test_a_document_that_is_forgotten_leaves_nothing(db):
    document, other = a_document(db), a_document(db, "other.txt")
    store.passages.put(db, document.id, CUTS)
    store.passages.put(db, other.id, CUTS[:1])
    store.jobs.put(db, Job(document.id, "parse", "1", DONE, 0))
    assert store.documents.forget(db, "notes.txt") is True
    assert store.documents.forget(db, "notes.txt") is False
    assert [one.name for one in store.documents.every(db)] == ["other.txt"]
    for table, left in (("passages", 1), ("passages_fts", 1), ("spans", 1), ("jobs", 0), ("sentences_fts", 1)):
        assert db.read(f"select count(*) from {table}") == [(left,)], table


def test_a_passages_number_is_never_given_to_another(db):
    """What a conversation was given is kept by these numbers."""
    document = a_document(db)
    store.passages.put(db, document.id, CUTS)
    first = [passage.id for passage in store.passages.of(db, document.id)]
    store.documents.forget(db, "notes.txt")
    again = a_document(db)
    store.passages.put(db, again.id, CUTS)
    assert not set(first) & {passage.id for passage in store.passages.of(db, again.id)}


# --- What can be found has changed ------------------------------------------------------------

def test_the_generation_is_another_when_what_can_be_found_has_changed(db):
    numbers = [db.generation()]

    def another() -> bool:
        numbers.append(db.generation())
        return numbers[-1] != numbers[-2]

    document = a_document(db)
    assert another()
    store.passages.put(db, document.id, CUTS)
    store.documents.note(db, document.id, progress=0.5)
    store.jobs.put(db, Job(document.id, "parse", "1", DONE, 0))
    assert not another(), "the work on a document that cannot be asked about yet changes nothing that can be found"
    store.documents.note(db, document.id, state=READY)
    assert another()
    store.documents.add(db, "notes.txt", "b" * 64, 150, 2_000)
    assert another()
    store.documents.forget(db, "notes.txt")
    assert another()


# --- Passages ---------------------------------------------------------------------------------

def test_passages_are_read_back_in_the_documents_order_with_where_they_stand(db):
    document = a_document(db)
    assert store.passages.put(db, document.id, CUTS) == 3
    found = store.passages.of(db, document.id)
    assert [(passage.order, passage.heading, passage.text, passage.parts) for passage in found] == \
        [(order, cut.heading, cut.text, cut.parts) for order, cut in enumerate(CUTS)]
    assert all(passage.document == document.id for passage in found)
    # The page and the paragraph a passage begins on are kept beside, for whoever asks by them.
    assert db.read("select page, paragraph from passages order by ord") == [(None, 3), (None, 4), (2, 9)]


def test_new_passages_take_the_place_of_the_old(db):
    document = a_document(db)
    store.passages.put(db, document.id, CUTS)
    store.passages.put(db, document.id, CUTS[2:])
    assert [passage.text for passage in store.passages.of(db, document.id)] == [CUTS[2].text]
    assert db.read("select count(*) from passages_fts") == [(1,)]
    assert db.read("select as_written from spans") == [("3 May 2026",)]


def test_passages_are_had_by_their_numbers_in_the_order_asked(db):
    document = a_document(db)
    store.passages.put(db, document.id, CUTS)
    first, second, third = [passage.id for passage in store.passages.of(db, document.id)]
    assert [passage.id for passage in store.passages.by_id(db, [third, first, 999_999, second])] == [third, first, second]
    assert store.passages.by_id(db, []) == []


def test_how_many_passages_each_document_is_in(db):
    document, other, empty = a_document(db), a_document(db, "other.txt"), a_document(db, "empty.txt")
    store.passages.put(db, document.id, CUTS)
    store.passages.put(db, other.id, CUTS[:1])
    assert store.passages.how_many(db) == {document.id: 3, other.id: 1}


def test_what_stands_in_a_passage_is_read_back(db):
    document = a_document(db)
    store.passages.put(db, document.id, CUTS)
    first, second, third = [passage.id for passage in store.passages.of(db, document.id)]
    assert store.passages.spans_of(db, [first, second, third]) == {
        first: [Span("id", "555 0177", 41)],
        third: [Span("date", "3 May 2026", 18, "2026-05-03", "2026-05-03", 0.9)],
    }


def test_the_days_of_a_passages_dates_are_noted_of_the_spans_it_has(db):
    from dataclasses import replace
    document = a_document(db)
    store.passages.put(db, document.id, CUTS)
    first, _second, third = [passage.id for passage in store.passages.of(db, document.id)]
    before = store.passages.spans_of(db, [first, third])
    store.passages.put_days(db, {third: [replace(before[third][0], from_day="2026-05-04", to_day="2026-05-10", sure=0.6)],
                                 first: before[first]})
    assert store.passages.spans_of(db, [first, third]) == {
        first: before[first], third: [Span("date", "3 May 2026", 18, "2026-05-04", "2026-05-10", 0.6)]}
    store.passages.put_days(db, {})
    assert db.read("select count(*) from spans") == [(2,)], "none is added and none goes"


# --- Vectors ----------------------------------------------------------------------------------

def test_vectors_are_kept_a_lot_at_a_time_and_those_still_to_make_are_known(db):
    document = a_document(db)
    store.passages.put(db, document.id, CUTS)
    first, second, third = store.passages.without_vector(db, document.id)
    store.passages.put_vectors(db, {first.id: np.array([1, 0, 0]), second.id: [0.0, 1.0, 0.0]})
    assert store.passages.without_vector(db, document.id) == [third]


def test_only_the_passages_of_a_document_that_can_be_asked_about_are_found(db):
    document, other = a_document(db), a_document(db, "a_first.txt")
    store.passages.put(db, document.id, CUTS)
    store.passages.put(db, other.id, CUTS[:1])
    ids = [passage.id for passage in store.passages.of(db, document.id)]
    store.passages.put_vectors(db, {ids[0]: [1, 0, 0], ids[1]: [0, 1, 0], ids[2]: [0, 0, 1]})
    store.passages.put_vectors(db, {store.passages.of(db, other.id)[0].id: [0.5, 0.5, 0]})
    assert store.passages.vectors(db)[0] == []
    assert store.passages.having(db, "plumber") == [] and store.passages.by_sentence(db, "tradespeople") == []
    store.documents.note(db, document.id, state=READY)
    found, vectors = store.passages.vectors(db)
    assert found == ids
    assert vectors.dtype == np.float32 and vectors.tolist() == [[1, 0, 0], [0, 1, 0], [0, 0, 1]]
    assert store.passages.having(db, "plumber") == [ids[0]]
    assert [passage for _, passage, _, _ in store.passages.by_sentence(db, "tradespeople")] == ids[:2]
    # In the order of the documents' names, and of each in its own.
    store.documents.note(db, other.id, state=READY)
    assert store.passages.vectors(db)[0] == [store.passages.of(db, other.id)[0].id, *ids]


# --- By words ---------------------------------------------------------------------------------

def ready(db, cuts=CUTS):
    document = a_document(db)
    store.passages.put(db, document.id, cuts)
    store.documents.note(db, document.id, state=READY)
    return [passage.id for passage in store.passages.of(db, document.id)]


def test_a_word_finds_its_other_forms_and_a_letter_its_plain_form(db):
    first, second, third = ready(db)
    assert store.passages.having(db, "walk") == [second]        # "walks"
    assert store.passages.having(db, "cafe") == [third]         # "café"
    assert store.passages.having(db, "PLUMBER") == [first]


def test_a_heading_is_found_by_its_words_too(db):
    first, second, _ = ready(db)
    assert set(store.passages.having(db, "tradespeople")) == {first, second}


def test_a_passage_is_looked_up_by_what_it_is_given_to_be_looked_up_by(db):
    """Whoever keeps the passages says what each is found by: its words, and its sentences one by one."""
    document = a_document(db)
    cuts = [Cut("Boiler", "The boiler was serviced. The valve was changed in March."), Cut("", "Nothing of it here.")]
    store.passages.put(db, document.id, cuts, [
        Indexed("Boiler heating", "The boiler was serviced. The valve was changed in March.",
                ("The boiler was serviced.", "The valve was changed in March.")),
        Indexed("", "Nothing of it here.", ("Nothing of it here.",))])
    store.documents.note(db, document.id, state=READY)
    first, second = [passage.id for passage in store.passages.of(db, document.id)]
    assert store.passages.having(db, "heating") == [first]                      # of what it is looked up by
    assert store.passages.of(db, document.id)[0].heading == "Boiler"            # and the passage is as it was cut
    found = store.passages.by_sentence(db, "boiler OR valve")
    assert sorted((passage, heading) for _, passage, heading, _ in found) == [(first, False), (first, False), (first, True)]
    assert all(how_well > 0 for *_, how_well in found) and len({sentence for sentence, *_ in found}) == 3
    # A passage with no heading has no row for one, and new passages take the old ones' sentences away.
    assert [(passage, heading) for _, passage, heading, _ in store.passages.by_sentence(db, "nothing")] == [(second, False)]
    store.passages.put(db, document.id, cuts[1:])
    assert store.passages.by_sentence(db, "boiler OR valve OR nothing") == []
    assert db.read("select count(*) from sentences_fts") == [(0,)]


def test_a_sentence_fits_better_the_more_of_the_words_it_has(db):
    document = a_document(db)
    cuts = [Cut("", "The boiler was serviced."), Cut("", "The boiler has a valve."), Cut("", "Nothing of it here."),
            Cut("", "Nor here."), Cut("", "Nor there.")]
    store.passages.put(db, document.id, cuts, [Indexed("", cut.text, (cut.text,)) for cut in cuts])
    store.documents.note(db, document.id, state=READY)
    first, second = [passage.id for passage in store.passages.of(db, document.id)][:2]
    found = {passage: how_well for _, passage, _, how_well in store.passages.by_sentence(db, "boiler OR valve")}
    assert set(found) == {first, second} and found[second] > found[first] > 0


def test_how_many_pages_a_document_has_is_noted(db):
    document = a_document(db)
    assert (document.pages, document.pictures) == (0, 0)
    store.documents.note(db, document.id, pages=12, pictures=3)
    assert (store.documents.named(db, "notes.txt").pages, store.documents.named(db, "notes.txt").pictures) == (12, 3)
    again = store.documents.add(db, "notes.txt", "b" * 64, 150, 2_000)
    assert (again.pages, again.pictures) == (0, 0)


# --- Jobs -------------------------------------------------------------------------------------

def test_a_job_is_noted_in_place_of_what_was_noted_of_that_stage(db):
    document = a_document(db)
    store.jobs.put(db, Job(document.id, "parse", "1", WAITING, 0))
    store.jobs.put(db, Job(document.id, "embed", "1", WAITING, 0))
    store.jobs.put(db, Job(document.id, "parse", "1", DONE, 2, "ValueError"))
    assert store.jobs.of(db, document.id) == [Job(document.id, "embed", "1", WAITING, 0),
                                              Job(document.id, "parse", "1", DONE, 2, "ValueError")]
    assert store.jobs.of(db) == store.jobs.of(db, document.id)


# --- The package ------------------------------------------------------------------------------

def modules() -> list:
    return sorted(PACKAGE.rglob("*.py"))


def test_the_package_imports_nothing_of_the_code_it_takes_the_place_of():
    """The lead's design, 18 December: one package, importing nothing of aura/rag/."""
    assert modules()
    for module in modules():
        for node in ast.walk(ast.parse(module.read_text())):
            names = ([alias.name for alias in node.names] if isinstance(node, ast.Import)
                     else [node.module or ""] if isinstance(node, ast.ImportFrom) else [])
            assert not [name for name in names if name.split(".")[0] == "rag"], module


def test_no_module_of_it_is_long():
    """A module a job: one that passes about 300 lines is split."""
    for module in modules():
        assert len(module.read_text().splitlines()) <= 320, module


def test_only_the_store_writes_sql():
    for module in modules():
        if PACKAGE / "store" not in module.parents:
            source = module.read_text()
            assert "sqlite3" not in source and ".execute(" not in source, module


def test_the_sqlite_here_is_no_older_than_the_boards():
    """What the store uses (FTS5, a row put in place of another) is in SQLite 3.37.2, the board's."""
    assert sqlite3.sqlite_version_info >= (3, 37, 2)
