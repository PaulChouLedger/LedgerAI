"""Tests for the search of the user's documents (aura/ingest/search.py, embed.py).

The documents are taken in for real (read, cut, kept in SQLite, looked up by its full-text
search); the embedding model is stood in for by one that goes by the words two texts share.

Run:  .venv/bin/python -m pytest tests/aura/test_ingest_search.py -q
"""

import re
import sys
import types

import numpy as np
import pytest

from ingest_stand_ins import REPO, Words, put

from ingest import config, embed, store             # noqa: E402
from ingest.run import Ingest                       # noqa: E402
from ingest.search import Search                    # noqa: E402

HOUSE = """# Tradespeople

The plumber is Gareth Pike. His number is 555 0177.

The electrician is Noor Aziz. She comes on Fridays.

# The boiler

The boiler was fitted in March 2021 by Halden Heating. It is serviced every autumn.
"""

FIRM = """# The owner

Asha Verma, Co-Founder. She ran the workshop for nine years before it.

# The advisor

Tomas Lind, Advisor. He founded a bakery in Malmo, which he sold.

# The NorthGate lease

The lease of the workshop runs until 2031. The rent is 1,450 a month.
"""


@pytest.fixture
def data(tmp_path):
    put(tmp_path, "house_notes.md", HOUSE)
    put(tmp_path, "firm.md", FIRM)
    return tmp_path


@pytest.fixture
def ingest(data):
    held = Ingest(data, Words())
    held.sync()
    yield held
    held.close()


@pytest.fixture
def search(ingest):
    return Search(ingest.db, ingest.embedder)


def texts(found) -> list:
    return [one.text.split(".")[0] for one in found]


# --- By meaning -------------------------------------------------------------------------------

def test_the_nearest_among_some_documents_and_among_all_the_others(search):
    """What one side of a question that sets two things side by side is read from (aura/llm/engine.py)."""
    asked = "Who is the plumber, and until when does the lease run?"
    everywhere = search.by_meaning(asked, 6, 0.0)
    assert {one.file for one in everywhere[:2]} == {"house_notes.md", "firm.md"}
    of_the_firm = search.within(asked, ("firm.md",), 2)
    assert [one.file for one in of_the_firm] == ["firm.md", "firm.md"]
    assert of_the_firm == [one for one in everywhere if one.file == "firm.md"][:2], "nearest first, with the same scores"
    the_others = search.within(asked, ("firm.md",), 2, outside=True)
    assert the_others == [one for one in everywhere if one.file == "house_notes.md"][:2]
    # every document, or none that is there, tells nothing apart
    assert search.within(asked, ("firm.md", "house_notes.md"), 2) == [] and search.within(asked, ("gone.md",), 2) == []
    assert search.within(asked, ("firm.md", "house_notes.md"), 2, outside=True) == [] and search.within(asked, (), 2, outside=True) == []

def test_the_nearest_passages_come_nearest_first(search):
    found = search.by_meaning("The plumber's number", 3, 0.0)
    assert texts(found)[0] == "The plumber is Gareth Pike"
    assert [one.score for one in found] == sorted((one.score for one in found), reverse=True) and len(found) == 3


def test_a_passage_is_given_with_its_file_its_heading_where_it_stands_and_its_number(search, ingest):
    first = search.by_meaning("The plumber's number", 1, 0.0)[0]
    assert (first.file, first.heading) == ("house_notes.md", "Tradespeople")
    assert first.text.startswith("The plumber is Gareth Pike. His number is 555 0177.")
    assert first.parts and first.parts[0][0] == 0
    assert store.passages.by_id(ingest.db, [first.id])[0].text == first.text


def test_what_is_under_the_least_is_not_given(search):
    assert search.by_meaning("An aardvark's diet", 3, 0.3) == []
    scores = [one.score for one in search.by_meaning("The plumber's number", 6, 0.0)]
    assert len(search.by_meaning("The plumber's number", 6, scores[1])) == 2


def test_a_passage_is_embedded_under_its_files_name_and_its_heading(ingest):
    """So "It is serviced every autumn" is found for the boiler, and for the house's notes."""
    given = [text for lot in ingest.embedder.texts for text in lot]
    assert "house notes: The boiler\nThe boiler was fitted in March 2021 by Halden Heating. It is serviced every autumn." in given
    assert embed.as_embedded("car_insurance-2026.v2.pdf", "", "The deductible is 500.") == "car insurance 2026 v2\nThe deductible is 500."


def test_a_question_is_embedded_once_however_often_it_is_looked_up(search, ingest):
    before = len(ingest.embedder.texts)
    search.by_meaning("Who is the plumber?", 3, 0.0)
    search.by_words("Who is the plumber?", 3, 0.5)
    search.near("Who is the plumber?")
    assert ingest.embedder.texts[before:] == [["Who is the plumber?"]]


def test_only_the_last_few_questions_scores_are_kept(search, ingest):
    for number in range(config.QUESTIONS_KEPT + 1):
        search.near(f"Question {number}")
    before = len(ingest.embedder.texts)
    search.near(f"Question {config.QUESTIONS_KEPT}")
    assert len(ingest.embedder.texts) == before
    search.near("Question 0")
    assert len(ingest.embedder.texts) == before + 1


# --- By words ---------------------------------------------------------------------------------

def test_the_passage_that_has_the_questions_words_in_one_sentence_is_first(search):
    assert texts(search.by_words("What is the plumber's number?", 4, 0.8)) == ["The plumber is Gareth Pike"]


def test_within_some_documents_the_best_of_theirs_is_found_whatever_fits_better_elsewhere(search, data, ingest):
    put(data, "club.md", "The plumber's number is in the club's book, and the plumber's number is 0161 555 0101.")
    ingest.sync()
    assert texts(search.by_words("What is the plumber's number?", 4, 0.8))[0].startswith("The plumber's number is in")
    within = search.by_words("What is the plumber's number?", 4, 0.8, ("house_notes.md",))
    assert [found.file for found in within] == ["house_notes.md"] and texts(within) == ["The plumber is Gareth Pike"]


def test_one_sentence_with_both_words_beats_two_sentences_with_one_each(search, data, ingest):
    put(data, "spread.md", "The boiler is old.\n\nNothing here was fitted well.")
    ingest.sync()
    found = search.by_words("When was the boiler fitted?", 4, 0.0)
    assert texts(found)[0] == "The boiler was fitted in March 2021 by Halden Heating"


def test_a_heading_counts_with_the_sentence_under_it(search):
    """What a sentence says of somebody and what the heading says they all are count together."""
    assert texts(search.by_words("Which owner ran a workshop?", 4, 0.9)) == ["Asha Verma, Co-Founder"]
    # The heading alone finds its passage too.
    assert texts(search.by_words("the owner", 4, 0.9)) == ["Asha Verma, Co-Founder"]


def test_the_headings_fit_is_added_to_the_best_sentences(search, data, ingest):
    """Two passages say the same sentence; the one whose heading has another of the question's words fits better."""
    put(data, "kiln.md", "# Sundries\n\nThe kiln is fired on Mondays.\n\n# Notes on the workshop\n\nThe kiln is fired on Mondays.")
    ingest.sync()
    found = search.by_words("When is the workshop's kiln fired?", 4, 0.95)
    assert [one.heading for one in found] == ["Notes on the workshop"]


def test_a_sentence_is_not_long_for_its_words_that_say_nothing(search, data, ingest):
    """A sentence that has the word fits less the longer it is, and it is as long as what it says:
    two that say as much fit alike, however many of "the" and "is" one of them has. With those
    counted, the lines of a conversation fitted a question about its messages by how they were put,
    and four of them were given where one had been."""
    for name, said in (("one.md", "Kiln sold."), ("two.md", "And so it is that the kiln was sold to them."),
                       ("three.md", "The kiln went to a potter in Leeds who makes large garden pots and sells them.")):
        put(data, name, said)
    ingest.sync()
    assert texts(search.by_words("the kiln", 4, 0.999)) == ["Kiln sold", "And so it is that the kiln was sold to them"]
    assert len(search.by_words("the kiln", 4, 0.0)) == 3, "and one that says more is longer"


def test_only_those_that_fit_nearly_as_well_as_the_best_are_given(search):
    all_of_them = search.by_words("the workshop's lease and the plumber", 6, 0.0)
    close = search.by_words("the workshop's lease and the plumber", 6, 0.95)
    assert len(close) < len(all_of_them) and texts(close) == texts(all_of_them)[:len(close)]
    assert len(search.by_words("the workshop's lease and the plumber", 1, 0.0)) == 1


def test_a_word_is_found_in_its_other_forms(search):
    assert texts(search.by_words("Which services does the boiler get?", 2, 0.9)) == [
        "The boiler was fitted in March 2021 by Halden Heating"]


def test_what_was_done_finds_the_one_who_does_it(search):
    """ "Who founded it?" of a document that says "Co-Founder" of one and "founded" of another's bakery:
    both are found, the one that has the word itself first."""
    found = texts(search.by_words("Who founded it?", 4, 0.0))
    assert found == ["Tomas Lind, Advisor", "Asha Verma, Co-Founder"]
    assert texts(search.by_words("Who are the founders?", 4, 0.0))[0] == "Asha Verma, Co-Founder"


def test_the_one_who_does_it_counts_for_less_than_the_word_itself(search, monkeypatch):
    search.how_many()
    fit = search._fit("Who founded it?")
    by_text = {store.passages.by_id(search._db, [passage])[0].text.split(",")[0]: how_well for passage, how_well in fit.items()}
    assert 0 < by_text["Asha Verma"] < by_text["Tomas Lind"]
    monkeypatch.setattr(config, "DOER_COUNTS", 0)
    assert texts(search.by_words("Who founded it?", 4, 0.0)) == ["Tomas Lind, Advisor"]


def test_a_sentence_that_has_the_word_itself_gets_nothing_more_for_the_one_who_does_it(search, data, ingest, monkeypatch):
    """SQLite takes "manager" for "manage": a sentence with "manage" is not counted once more for it."""
    put(data, "letting.md", "The agent will manage the letting.")
    ingest.sync()
    search.how_many()
    with_the_doer = search._fit("manage")
    monkeypatch.setattr(config, "DOER_COUNTS", 0)
    assert len(with_the_doer) == 1 and list(with_the_doer.values())[0] > 0
    assert search._fit("manage") == with_the_doer


def test_a_name_written_as_one_word_is_found_by_its_two_and_the_other_way(search, data, ingest):
    assert texts(search.by_words("the north gate lease", 2, 0.9)) == ["The lease of the workshop runs until 2031"]
    put(data, "letter.md", "North Gate wrote on Monday that the roof is theirs to mend.")
    ingest.sync()
    assert "North Gate wrote on Monday that the roof is theirs to mend" in texts(search.by_words("NorthGate", 4, 0.0))
    # Written as one word with no capital inside it, it is found for the two words said one after the other.
    put(data, "bill.md", "Halden paid Westbrook in full.")
    ingest.sync()
    assert texts(search.by_words("the west brook bill", 4, 0.9)) == ["Halden paid Westbrook in full"]


def test_of_two_that_fit_alike_the_one_nearer_in_meaning_is_first(search, data, ingest):
    put(data, "a.md", "# One\n\nThe gardener is paid in cash. He brings a ladder.\n\n"
                      "# Other\n\nThe gardener is paid in cash. They would have had it so.")
    ingest.sync()
    # What the second one has more of the question is words that are not looked up.
    found = search.by_words("Is the gardener paid in cash, as they would have had it?", 2, 0.0)
    assert [one.heading for one in found] == ["Other", "One"]


def test_what_is_found_by_words_has_the_embedding_models_score(search):
    by_words = search.by_words("What is the plumber's number?", 1, 0.8)[0]
    by_meaning = {one.id: one.score for one in search.by_meaning("What is the plumber's number?", 10, -1.0)}
    assert by_words.score == pytest.approx(by_meaning[by_words.id])


def test_a_question_without_a_word_that_says_something_finds_nothing_by_words(search):
    assert search.by_words("What is it?", 4, 0.0) == []
    assert search.by_words("Zygomorphic quaternions?", 4, 0.0) == []


def test_what_a_question_has_besides_words_does_not_reach_the_search(search):
    """SQLite's full-text search has a way of asking of its own (NOT, NEAR, a star, a column's name)."""
    assert texts(search.by_words('NOT plumber* said:x heading:y NEAR(', 4, 0.9)) == ["The plumber is Gareth Pike"]
    assert search.by_words('" OR ( * ^', 4, 0.0) == []
    assert search.share('plumber" OR "boiler') > 0 and search.rare_together('plumber") OR (', 0.02, 1) == 1


# --- How much of a question the documents have -------------------------------------------------

def test_how_much_of_what_is_asked_one_passage_has(search):
    assert search.share("the plumber's number") == pytest.approx(1.0)
    assert search.share("What is the capital of Australia?") == 0.0
    part = search.share("the plumber's favourite capital of Australia")
    assert 0 < part < 0.5
    assert search.share("What is it?") == 0.0
    # The one who does it counts for what is done: the document says "Advisor" of him.
    assert search.share("Who advised?") == pytest.approx(1.0) and search.rare_together("Who advised?", 0.02, 1) == 1


def test_how_many_words_that_few_passages_have_stand_together(search):
    assert search.rare_together("the plumber's number", 0.02, 1) == 2
    assert search.rare_together("the plumber and the lease", 0.02, 1) == 1
    assert search.rare_together("How many hours are in a week?", 0.02, 1) == 0
    # A word every other passage has is not one that few have.
    assert search.rare_together("the workshop", 0.02, 1) == 0 and search.rare_together("the workshop", 0.02, 2) == 1


# --- What can be found --------------------------------------------------------------------------

def test_a_file_that_is_not_embedded_yet_is_not_found(data):
    """Read and cut, with its words in the full-text search: it can be asked about from its vectors on."""
    ingest = Ingest(data, Words())
    ingest.look()
    do = {"parse": ingest._do["parse"]}
    from ingest import queue
    while queue.work(ingest.db, do) is not None:
        pass
    search = Search(ingest.db, ingest.embedder)
    assert search.how_many() == 0 and search.ids() == []
    assert search.by_words("the plumber", 4, 0.0) == [] and search.by_meaning("the plumber", 4, 0.0) == []
    assert search.share("the plumber") == 0.0 and search.rare_together("the plumber", 0.02, 3) == 0
    ingest.work()
    assert search.how_many() == 5 and texts(search.by_words("the plumber", 4, 0.9)) == ["The plumber is Gareth Pike"]
    ingest.close()


def test_what_arrives_and_what_goes_is_found_and_not_found_without_a_new_search(search, data, ingest):
    assert search.how_many() == 5
    put(data, "garden.md", "The gardener is Wim Okoro.")
    ingest.sync()
    assert search.how_many() == 6 and texts(search.by_words("gardener", 2, 0.9)) == ["The gardener is Wim Okoro"]
    (data / "input" / "house_notes.md").unlink()
    ingest.sync()
    assert search.how_many() == 4 and search.by_words("plumber", 2, 0.0) == []
    assert all(one.file != "house_notes.md" for one in search.by_meaning("the plumber's number", 6, -1.0))


def test_the_passages_are_in_the_order_of_their_files_names_and_of_each_file(search, ingest):
    order = [(search._names[passage.document], passage.order) for passage in store.passages.by_id(ingest.db, search.ids())]
    assert order == [("firm.md", 0), ("firm.md", 1), ("firm.md", 2), ("house_notes.md", 0), ("house_notes.md", 1)]


def test_with_no_documents_nothing_is_found_and_the_model_is_not_asked(tmp_path):
    ingest = Ingest(tmp_path, Words())
    ingest.sync()
    search = Search(ingest.db, ingest.embedder)
    assert search.how_many() == 0
    assert search.by_meaning("Who is the plumber?", 3, 0.0) == [] and search.by_words("Who is the plumber?", 3, 0.0) == []
    assert search.share("Who is the plumber?") == 0.0 and search.rare_together("Who is the plumber?", 0.02, 3) == 0
    assert ingest.embedder.texts == []
    ingest.close()


# --- The embedding model ----------------------------------------------------------------------

@pytest.fixture
def package(monkeypatch):
    """A stand-in for the sentence-transformers package that notes how it was used."""
    used = types.SimpleNamespace(loaded=[], encoded=[])

    class SentenceTransformer:
        def __init__(self, name, **how):
            used.loaded.append((name, how))

        def encode(self, given, **how):
            used.encoded.append((list(given), how))
            return [[3.0, 4.0]] * len(given)

    monkeypatch.setitem(sys.modules, "sentence_transformers", types.SimpleNamespace(SentenceTransformer=SentenceTransformer))
    return used


def test_the_model_is_loaded_at_its_first_use_from_the_files_that_are_there(package):
    embedder = embed.Embedder()
    assert package.loaded == [] and embedder.used_at is None
    vectors = embedder(["one", "two"])
    assert package.loaded == [(config.EMBEDDING_MODEL, {"device": "cpu", "local_files_only": True})]
    assert vectors.dtype == np.float32 and vectors.shape == (2, 2)
    assert package.encoded == [(["one", "two"], {"normalize_embeddings": True, "show_progress_bar": False})]
    embedder(["three"])
    assert len(package.loaded) == 1 and embedder.used_at is not None


def test_the_model_is_the_one_the_install_downloads():
    install = (REPO / "setup" / "install_board.sh").read_text()
    assert re.search(r'^EMBEDDING_MODEL="(.+)"$', install, re.M).group(1) == config.EMBEDDING_MODEL
