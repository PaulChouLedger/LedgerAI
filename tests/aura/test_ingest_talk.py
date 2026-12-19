"""A conversation that has ended is put away, each exchange word for word, and found again
(aura/ingest/memory/keep.py, recall.py; aura/ingest/store/talk.py).

The user, 18 December: the memory of what was said follows the same principles as the documents'
ingest. An exchange is kept in the documents' own file, with the numbers of the passages it was
given and never their text; it is found again by the embedding model, as a passage is; and the
tables it is in are made of no file, so they are kept when the others are made anew.

The embedding model is stood in for (ingest_stand_ins.Words: texts that share words are close).
The people and what they say are made up.

Run:  .venv/bin/python -m pytest tests/aura/test_ingest_talk.py -q
"""

import inspect
import sqlite3

import pytest

from ingest_stand_ins import Words, put

from ingest import api, config, run, store                  # noqa: E402
from ingest.memory import keep, recall                      # noqa: E402
from ingest.records import Exchange                         # noqa: E402

BOAT = [Exchange("2026-12-14T09:00:00", "What does the berth at Saltby cost?", "The berth costs 1,150 a year.", (3, 4)),
        Exchange("2026-12-14T09:01:00", "We decided to repaint the hull in spring.", "Good. Spring gives the paint time to cure.")]
TRIP = [Exchange("2026-12-16T18:30:00", "Which ferry did you suggest for the trip to Orkney?", "The morning ferry from Scrabster."),
        Exchange("2026-12-16T18:31:00", "Thank you.", "You're welcome.")]


@pytest.fixture
def db(tmp_path):
    held = store.Store(tmp_path)
    yield held
    held.close()


def test_an_exchange_is_kept_word_for_word_with_the_numbers_of_what_it_was_given(db):
    assert keep.put_away(db, BOAT) == 2 and keep.put_away(db, TRIP) == 2
    assert store.talk.how_many(db) == (2, 4)
    kept = store.talk.every(db)
    assert [(one.at, one.said, one.answered, one.given) for one in kept] == [
        (one.at, one.said, one.answered, one.given) for one in BOAT + TRIP]
    assert [one.thread for one in kept] == [1, 1, 2, 2] and [one.id for one in kept] == [1, 2, 3, 4]
    # the thread has when it began and ended, and its first question as its title
    assert db.read("select began, last_turn, title from threads order by id") == [
        ("2026-12-14T09:00:00", "2026-12-14T09:01:00", "What does the berth at Saltby cost?"),
        ("2026-12-16T18:30:00", "2026-12-16T18:31:00", "Which ferry did you suggest for the trip to Orkney?")]
    # never the text of a passage: the table has no column it could be in
    assert [row[1] for row in db.read("pragma table_info(turns)")] == ["id", "thread", "at", "said", "answered", "given", "vector"]


def test_what_was_not_answered_is_not_kept_and_a_long_first_question_is_cut_for_the_title(db):
    long = "Tell me " + "everything about the boat and the berth " * 5
    assert keep.put_away(db, [Exchange("2026-12-14T09:00:00", long, "It is a wooden boat."),
                              Exchange("2026-12-14T09:01:00", "And the mast?", "  "),
                              Exchange("2026-12-14T09:02:00", "", "Nothing was said.")]) == 1
    [(title,)] = db.read("select title from threads")
    assert len(title) == config.TITLE_CHARS and title.endswith("...") and long.startswith(title[:-3])
    assert keep.put_away(db, []) == 0 and keep.put_away(db, [Exchange("2026-12-14T10:00:00", "Hm.", "")]) == 0
    assert store.talk.how_many(db) == (1, 1), "a conversation nothing was answered in is no row"


def test_an_exchange_is_found_again_once_it_has_its_vector(db):
    keep.put_away(db, BOAT + TRIP)
    asked = Words()(["What did we decide about the hull?"])[0]
    assert recall.nearest(db, asked, 3, 0.0) == [], "put away and no more: nobody waited for the embedding model"
    assert keep.embed(db, Words()) == 4 and keep.embed(db, Words()) == 0
    found = recall.nearest(db, asked, 3, 0.1)
    assert found[0][0].said == "We decided to repaint the hull in spring." and 0 < found[0][1] <= 1.0
    assert [score for _one, score in found] == sorted((score for _one, score in found), reverse=True)
    # none under the least, and no more than asked for
    assert recall.nearest(db, asked, 3, 0.99) == [] and len(recall.nearest(db, asked, 1, 0.0)) == 1


def test_what_was_read_from_the_documents_is_not_found_when_only_what_was_not_is_asked_for(db):
    keep.put_away(db, BOAT)
    keep.embed(db, Words())
    asked = Words()(["What does the berth at Saltby cost?"])[0]
    assert [one.said for one, _score in recall.nearest(db, asked, 3, 0.0)][0] == "What does the berth at Saltby cost?"
    apart = recall.nearest(db, asked, 3, 0.0, apart=True)
    assert [one.said for one, _score in apart] == ["We decided to repaint the hull in spring."]
    assert all(not one.given for one, _score in apart)


def test_the_last_exchanges_of_the_conversation_before_are_given_in_their_order(db):
    assert recall.last(db, 3) == []
    keep.put_away(db, BOAT)
    keep.put_away(db, TRIP)
    assert [one.said for one in recall.last(db, 3)] == ["Which ferry did you suggest for the trip to Orkney?", "Thank you."]
    assert [one.said for one in recall.last(db, 1)] == ["Thank you."]


def test_what_speaks_of_a_thing_is_forgotten_and_a_conversation_with_nothing_left_with_it(db):
    keep.put_away(db, BOAT)
    keep.put_away(db, TRIP)
    keep.embed(db, Words())
    assert keep.forget(db, "the trip to Orkney") == 1
    assert [one.said for one in store.talk.every(db)] == [BOAT[0].said, BOAT[1].said, "Thank you."]
    assert keep.forget(db, "the and of") == 0, "words that say nothing forget nothing"
    assert keep.forget(db, "thank you") == 1 and store.talk.how_many(db) == (1, 2), "the second conversation is gone"
    assert keep.forget_all(db) == 2 and store.talk.how_many(db) == (0, 0)
    assert recall.nearest(db, Words()(["the hull"])[0], 3, 0.0) == []


def test_the_chat_side_asks_for_all_of_it_through_the_api(tmp_path):
    put(tmp_path, "boat.md", "# The berth\n\nThe berth at Saltby costs 1,150 a year.\n")
    ingest = run.Ingest(tmp_path, Words())
    ingest.sync()
    ingest.close()
    documents = api.Documents(tmp_path, Words())
    assert documents.put_away(BOAT) == 2 and documents.embed_talk() == 2
    [(found, score)] = documents.recalled("What did we decide about the hull in spring?", 1, 0.1)
    assert found.said == BOAT[1].said and score > 0.1
    assert [one.said for one in documents.last_said(1)] == [BOAT[1].said]
    assert documents.forget_talk("the hull") == 1 and documents.forget_talk() == 1
    assert documents.recalled("the berth", 3, 0.0) == []


def test_the_documents_made_anew_leave_the_conversations_and_take_the_numbers_they_were_given(tmp_path, monkeypatch):
    """Everything else in the file is made of data/input/ and is made again; a conversation is not."""
    db = store.Store(tmp_path)
    keep.put_away(db, BOAT)
    db.close()
    at = sqlite3.connect(store.database(tmp_path))
    at.execute("update meta set value = '1' where key = 'schema'")     # a file made another way
    at.commit()
    at.close()
    db = store.Store(tmp_path)
    kept = store.talk.every(db)
    assert [(one.said, one.answered) for one in kept] == [(one.said, one.answered) for one in BOAT]
    assert [one.given for one in kept] == [(), ()], "the passages are numbered anew: what it was given is none of them"
    db.close()


def test_a_file_of_the_schema_before_is_given_the_tables_and_keeps_what_it_has(tmp_path):
    put(tmp_path, "boat.md", "# The berth\n\nThe berth at Saltby costs 1,150 a year.\n")
    ingest = run.Ingest(tmp_path, Words())
    ingest.sync()
    generation = ingest.db.generation()
    ingest.close()
    at = sqlite3.connect(store.database(tmp_path))
    at.executescript("drop table turns; drop table threads; update meta set value = '3' where key = 'schema';")
    at.close()
    db = store.Store(tmp_path)
    assert store.talk.how_many(db) == (0, 0) and keep.put_away(db, BOAT) == 2
    assert len(store.passages.vectors(db)[0]) == 1 and db.generation() == generation, "the documents are as they were"
    db.close()


def test_no_model_writes_anything_here_and_nothing_is_printed():
    for module in (keep, recall, store.talk):
        source = inspect.getsource(module)
        assert "print(" not in source and "chat_direct" not in source and "llama" not in source
        assert len(source.splitlines()) <= 300
