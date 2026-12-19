"""Tests for what a conversation is about (aura/ingest/memory/thread.py): the documents its last
answer from the documents rests on, and the questions asked of them since.

No model and no file: the passages are made here, and how close each is to the answer is given.

Run:  .venv/bin/python -m pytest tests/aura/test_ingest_thread.py -q
"""

import ast

from ingest_stand_ins import REPO

from ingest import config                                # noqa: E402
from ingest.memory import thread as memory               # noqa: E402
from ingest.memory.thread import Thread, rests_on        # noqa: E402
from ingest.records import Found                         # noqa: E402

SOFA = Found("sofa_order.txt", "Order", "The sofa was ordered from Marlow and Finch on 3 May for 1,240 dollars.", 0.7, id=11)
FRAME = Found("sofa_order.txt", "Guarantee", "The frame is guaranteed for ten years.", 0.6, id=12)
WASHER = Found("washer_warranty.txt", "Warranty", "The washing machine was bought at Pell Appliances and is covered until 2029.", 0.7, id=21)
LIST = Found("Your documents", "", "You have two documents.", 0.5)       # no passage of a document: it has no number


# --- What it is about -------------------------------------------------------------------------

def test_a_conversation_is_about_nothing_until_an_answer_was_read_from_a_document():
    thread = Thread()
    assert thread.subject is None and thread.aside is False
    thread.read("Where did we buy the sofa?", [SOFA])
    assert thread.subject.files == ("sofa_order.txt",) and thread.subject.passages == (11,)
    assert thread.subject.questions == ["Where did we buy the sofa?"]


def test_an_answer_from_the_same_document_goes_on_with_what_was_asked_of_it():
    thread = Thread()
    thread.read("Where did we buy the sofa?", [SOFA])
    thread.read("How long is the frame guaranteed for?", [FRAME])
    assert thread.subject.files == ("sofa_order.txt",) and thread.subject.passages == (12,)
    assert thread.subject.questions == ["Where did we buy the sofa?", "How long is the frame guaranteed for?"]


def test_an_answer_from_another_document_begins_another_subject():
    """After three questions about a sofa and one about a washing machine, "Where did we buy it?"
    goes on from the washing machine and from nothing asked about the sofa."""
    thread = Thread()
    thread.read("Where did we buy the sofa?", [SOFA])
    thread.read("How long is the frame guaranteed for?", [FRAME])
    thread.read("Until when is the washing machine covered?", [WASHER])
    assert thread.subject.files == ("washer_warranty.txt",) and thread.subject.passages == (21,)
    assert thread.subject.questions == ["Until when is the washing machine covered?"]


def test_an_answer_that_rests_on_two_documents_is_about_both_and_goes_on_from_either():
    thread = Thread()
    thread.read("Which cost more?", [SOFA, WASHER])
    assert thread.subject.files == ("sofa_order.txt", "washer_warranty.txt") and thread.subject.passages == (11, 21)
    thread.read("And when did it come?", [SOFA])
    assert thread.subject.files == ("sofa_order.txt",)
    assert thread.subject.questions == ["Which cost more?", "And when did it come?"]


def test_an_answer_that_rests_on_nothing_leaves_it_about_what_it_was_about():
    """The documents did not have it: what is asked next still goes on from the last thing they had."""
    thread = Thread()
    thread.read("Where did we buy the sofa?", [SOFA])
    thread.read("What is their number?", [])
    assert thread.subject.files == ("sofa_order.txt",) and thread.subject.questions == ["Where did we buy the sofa?"]
    assert thread.aside is False


def test_what_is_no_passage_of_a_document_is_a_subject_by_its_name_and_has_no_number():
    thread = Thread()
    thread.read("Which documents do I have?", [LIST])
    assert thread.subject.files == ("Your documents",) and thread.subject.passages == ()


# --- What is not about the documents ----------------------------------------------------------

def test_something_answered_with_nothing_of_the_documents_is_an_aside_and_the_subject_stays():
    thread = Thread()
    thread.read("Who walks the dog?", [SOFA])
    thread.apart("What is the capital of Norway?")
    assert thread.aside is True
    assert thread.subject.files == ("sofa_order.txt",) and thread.subject.questions == ["Who walks the dog?"]
    thread.apart("And of Sweden?")
    assert thread.aside is True and thread.subject.questions == ["Who walks the dog?"]


def test_an_answer_from_the_documents_ends_the_aside():
    thread = Thread()
    thread.read("Where did we buy the sofa?", [SOFA])
    thread.apart("What is the capital of Norway?")
    thread.read("How long is the frame guaranteed for?", [FRAME])
    assert thread.aside is False
    assert thread.subject.questions == ["Where did we buy the sofa?", "How long is the frame guaranteed for?"]


def test_an_aside_with_nothing_before_it_is_about_nothing():
    thread = Thread()
    thread.apart("What is the capital of Norway?")
    assert thread.subject is None and thread.aside is True


# --- How long it lasts ------------------------------------------------------------------------

def test_with_nothing_asked_before_the_conversation_is_a_new_one():
    thread = Thread()
    thread.read("Where did we buy the sofa?", [SOFA])
    thread.apart("What is the capital of Norway?")
    thread.keep_to([])
    assert thread.subject is None and thread.aside is False


def test_what_is_no_longer_before_whoever_answers_is_no_longer_gone_on_from():
    thread = Thread()
    thread.read("Where did we buy the sofa?", [SOFA])
    thread.read("How long is the frame guaranteed for?", [FRAME])
    thread.keep_to(["How long is the frame guaranteed for?", "What is the capital of Norway?"])
    assert thread.subject.questions == ["How long is the frame guaranteed for?"]
    thread.keep_to(["What is the capital of Norway?", "And of Sweden?"])
    assert thread.subject is None


def test_begun_again_it_is_about_nothing():
    thread = Thread()
    thread.read("Where did we buy the sofa?", [SOFA])
    thread.begin()
    assert thread.subject is None and thread.aside is False


def test_the_thing_it_is_asked_of_is_whoever_asks_the_searchs_to_say_and_ends_with_the_conversation():
    """The engine notes the thing the last question named, by its own documents, and whether what
    is asked now is of those or of every other (aura/llm/engine.py, `_sides`)."""
    thread = Thread()
    assert thread.side is None
    thread.side = (("yard.md", "yard_lease.md"), False)
    thread.read("Where did we buy the sofa?", [SOFA])
    thread.apart("Thank you.")
    assert thread.side == (("yard.md", "yard_lease.md"), False), "what is read and what is apart leave it"
    thread.keep_to([])
    assert thread.side is None


# --- Which passages an answer rests on --------------------------------------------------------

def test_an_answer_rests_on_the_passage_that_has_what_it_says():
    answer = "You bought it at Pell Appliances."
    assert rests_on(answer, "Where did we buy it?", [SOFA, FRAME, WASHER], [0.5, 0.5, 0.5]) == [WASHER]


def test_what_the_question_said_itself_does_not_count():
    """The question names the sofa, and so does every answer to it: it is what the answer adds
    that says where it was read."""
    answer = "The sofa's frame is guaranteed for ten years."
    assert rests_on(answer, "How long is the sofa covered?", [SOFA, FRAME], [0.5, 0.5]) == [FRAME]


def test_of_two_that_have_as_much_of_it_the_one_the_model_has_closer_comes_first():
    one = Found("a.txt", "", "The fee is forty dollars a month.", 0.5, id=1)
    other = Found("b.txt", "", "The fee is forty dollars a year.", 0.5, id=2)
    assert rests_on("It is forty dollars.", "What is the fee?", [one, other], [0.85, 0.9]) == [other, one]
    assert rests_on("It is forty dollars.", "What is the fee?", [one, other], [0.9, 0.85]) == [one, other]


def test_a_passage_that_is_far_behind_the_best_is_not_rested_on():
    one = Found("a.txt", "", "The fee is forty dollars a month.", 0.5, id=1)
    other = Found("b.txt", "", "The fee is forty dollars a year.", 0.5, id=2)
    behind = 0.9 - config.RESTS_ON_WITHIN
    assert rests_on("It is forty dollars.", "What is the fee?", [one, other], [behind - 0.01, 0.9]) == [other]
    assert rests_on("It is forty dollars.", "What is the fee?", [one, other], [behind + 0.01, 0.9]) == [other, one]
    assert rests_on("It is forty dollars.", "What is the fee?", [FRAME, other], [0.9, 0.9]) == [other], "it has nothing of what the answer says"


def test_no_more_are_rested_on_than_the_setting_says():
    alike = [Found(f"{number}.txt", "", "The fee is forty dollars.", 0.5, id=number) for number in range(1, 6)]
    rested = rests_on("It is forty dollars.", "What is the fee?", alike, [0.5] * 5)
    assert len(rested) == config.RESTS_ON == 2 and rested == alike[:2]


def test_an_answer_that_only_says_the_question_again_is_told_by_all_its_words():
    assert rests_on("The sofa.", "The sofa?", [SOFA, WASHER], [0.5, 0.5]) == [SOFA]


def test_with_nothing_given_an_answer_rests_on_nothing():
    assert rests_on("Oslo.", "What is the capital of Norway?", [], []) == []


# --- What it is made of -----------------------------------------------------------------------

def test_it_writes_nothing_prints_nothing_and_asks_no_model():
    source = (REPO / "aura" / "ingest" / "memory" / "thread.py").read_text()
    tree = ast.parse(source)
    called = {node.func.id for node in ast.walk(tree) if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)}
    assert not called & {"print", "open"}
    imported = {node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    imported |= {name.name for node in ast.walk(tree) if isinstance(node, ast.Import) for name in node.names}
    assert imported == {"__future__", "dataclasses", "typing", "ingest", "ingest.records"}
    assert memory.words.asked and len(source.splitlines()) < 300
