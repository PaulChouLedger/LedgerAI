"""Tests for what a question and a passage are looked up by (aura/ingest/words.py).

The words themselves are looked up by SQLite; `test_ingest_search.py` has what comes of it.

Run:  .venv/bin/python -m pytest tests/aura/test_ingest_words.py -q
"""

import ast

import pytest

from ingest_stand_ins import REPO

from ingest import words                    # noqa: E402
from ingest.records import Cut              # noqa: E402


# --- A question's words -----------------------------------------------------------------------

def test_a_question_is_looked_up_by_the_words_that_say_something():
    assert words.asked("Who is the plumber, and what is his number?") == ["plumber", "number"]


def test_each_word_once_and_in_the_questions_order():
    assert words.asked("The roof: when was the roof last looked at, and by which roofer?") == [
        "roof", "last", "looked", "roofer"]


def test_a_letter_alone_is_no_word_and_a_digit_alone_is():
    assert words.asked("Is plan B on page 4?") == ["plan", "page", "4"]


def test_words_of_other_alphabets_and_with_accents_are_words():
    assert words.asked("Where is the café in Zürich?") == ["café", "zürich"]


def test_a_name_the_question_writes_as_one_word_is_looked_up_by_its_parts_too():
    assert words.asked("When does the NorthGate lease end?") == ["northgate", "north", "gate", "lease", "end"]
    assert words.asked("Is it an ERC20 token?") == ["erc20", "erc", "20", "token"]


def test_a_question_of_nothing_but_common_words_is_looked_up_by_nothing():
    assert words.asked("What is it, and who are they?") == []


def test_two_words_that_follow_one_another_are_also_looked_up_as_one():
    assert words.as_one(["north", "gate", "lease"]) == ["northgate", "gatelease"]
    assert words.as_one(["lease"]) == []


# --- The one who does it ----------------------------------------------------------------------

@pytest.mark.parametrize("word, others", [
    ("founder", ["founded"]),
    ("founders", ["founded"]),
    ("advisor", ["advised"]),
    ("founded", ["founder", "foundor"]),
    ("advise", ["adviser", "advisor"]),
    ("advising", ["adviser", "advisor"]),
    ("inspects", ["inspecter", "inspector"]),
])
def test_what_is_done_finds_the_one_who_does_it_and_the_other_way(word, others):
    assert words.doers(word) == others


@pytest.mark.parametrize("word", ["use", "user", "own", "owner", "pay", "car"])
def test_a_short_word_is_not_taken_for_another(word):
    """ "user" is not somebody who "uses" in the way a founder founded: under four letters, nothing."""
    assert words.doers(word) == []


# --- What the search is asked ------------------------------------------------------------------

def test_any_of_the_words_fits():
    assert words.match(["plumber", "number"]) == '"plumber" OR "number"'
    assert words.match([]) == ""


def test_nothing_but_a_word_is_given_to_the_search():
    """What a question has besides letters and digits never reaches SQLite's own way of asking."""
    assert words.match(["plumber", 'a" OR b', "x*", ""]) == '"plumber"'


# --- A passage's words -------------------------------------------------------------------------

def test_a_name_written_as_one_word_is_looked_up_by_its_parts_too():
    assert words.parts("The lease with NorthGate runs out.") == "North Gate"
    assert words.parts("An ERC20 token, an iPhone.") == "ERC 20 Phone"
    assert words.parts("Nothing of the kind here. Not In Two Words either.") == ""
    # A letter with an accent is a letter like another.
    assert words.parts("Zürich and the café, and ÅlandFärjan.") == "Åland Färjan"


def test_a_passage_is_looked_up_by_its_heading_its_text_and_each_sentence():
    cut = Cut("Tradespeople", "The plumber is Gareth Pike. His number is 555 0177.\nThe roofer is NorthGate Roofing.")
    assert words.indexed(cut) == words.Indexed(
        "Tradespeople",
        "The plumber is Gareth Pike. His number is 555 0177.\nThe roofer is NorthGate Roofing. North Gate",
        ("plumber Gareth Pike", "number 555 0177", "roofer NorthGate Roofing North Gate"))


def test_a_sentence_is_as_long_as_the_words_in_it_that_say_something():
    """The search counts a word for less the longer its sentence: a sentence is not long for its
    "the" and "is", which the old search did not count either."""
    short, long = Cut("", "Messages: 40."), Cut("", "And how is it that we have so many of the messages?")
    assert words.indexed(short).sentences == ("Messages 40",)
    assert words.indexed(long).sentences == ("many messages",)
    assert words.indexed(Cut("", "So it is. Then we will.")).sentences == (), "a sentence that says nothing is not looked up"
    assert words.indexed(Cut("What we have", "It is here.")).heading == "", "nor a heading"


def test_the_first_sentence_said_again_before_a_later_piece_is_another_passages():
    """A later piece of a long paragraph begins with the paragraph's first sentence, cut short."""
    cut = Cut("", "Previously, he founded a firm that made ... It was sold in 2019.")
    assert words.indexed(cut).sentences == ("sold 2019",)


def test_a_heading_with_a_name_in_one_word_has_its_parts():
    assert words.indexed(Cut("The NorthGate lease", "It runs out.")).heading == "NorthGate lease North Gate"


# --- What it is made of ------------------------------------------------------------------------

def test_there_is_no_list_of_names_in_it():
    """Nothing is told by what a document of ours says: the only words listed are those that say nothing."""
    tree = ast.parse((REPO / "aura/ingest/words.py").read_text())
    listed = [node.targets[0].id for node in tree.body if isinstance(node, ast.Assign)
              and not isinstance(node.value, (ast.Call, ast.Tuple)) or
              isinstance(node, ast.Assign) and isinstance(node.value, ast.Call) and "frozenset" in ast.unparse(node.value)]
    assert listed == ["COMMON"]
    assert all(len(word) <= 5 and word.islower() for word in words.COMMON)
