"""What a question that follows others is searched for with, and what she is told of it
(aura/llm/engine.py, FOLLOWS_THE_SUBJECT and SUBJECT_IS_SAID): the questions asked of what the
conversation is about (aura/ingest/memory/thread.py), and where her last answer was read from.

The engine is run for real up to the model and the search, which are the stand-ins of
tests/aura/test_llm_engine.py. The documents and the names are made up.

Limit: which passages the real search finds so, and what the real model makes of the line, no test
here says; the follow-ups of tools/simulate/measure/ do.

Run:  .venv/bin/python -m pytest tests/aura/test_llm_engine_follow_up.py -q
"""

import sys
from collections import defaultdict

import pytest

import ingest_stand_ins                                  # noqa: F401  (aura/ on the path)
from ingest.records import Found                        # noqa: E402
from test_llm_engine import Model, Models, Search, engine_module, engine_with, last_of, rule    # noqa: E402, F401

SOFA = Found("sofa.txt", "Order", "The sofa was ordered from Marlow and Finch on 3 May.", 0.8, id=11)
WASHER = Found("washer.txt", "Warranty", "The washing machine was bought at Pell Appliances and is covered until 2029.", 0.8, id=21)
WALKER = Found("dog.txt", "Walks", "The dog is walked by Ines Varga, 555 0164.", 0.8, id=31)

Q_SOFA, A_SOFA = "Where did we buy the sofa?", ("You ", "bought ", "it ", "from ", "Marlow ", "and ", "Finch.")
Q_WASHER, A_WASHER = "Until when is the washing machine covered?", ("It ", "is ", "covered ", "until ", "2029.")
Q_IT, A_IT = "Where did we buy it?", ("At ", "Pell ", "Appliances.")
NOT_FOUND = ("I ", "did ", "not ", "find ", "it ", "in ", "your ", "documents.")
WHO, NORWAY, SWEDEN, NUMBER = "Who walks the dog?", "What is the capital of Norway?", "And of Sweden?", "What is her number?"


def finds(found):
    """What the search finds for each thing it is asked: nothing, but for what is named."""
    return defaultdict(list, found)


def conversation(engine, *asked):
    """Each of `asked` said to `engine` in turn, as one conversation; what she answered to each."""
    history, answers = [], []
    for said in asked:
        answers.append(" ".join(engine.reply(said, list(history))))
        history += [{"role": "user", "content": said}, {"role": "assistant", "content": answers[-1]}]
    return answers


def sofa_then_washer(module, *more, found=None):
    """A conversation about a sofa and then about a washing machine, to be gone on with."""
    return engine_with(module, Models(A_SOFA, A_WASHER, *more), finds({
        Q_SOFA: [SOFA], Q_WASHER: [WASHER], f"{Q_SOFA} {Q_WASHER} {Q_IT}": [SOFA, WASHER],
        f"{Q_WASHER} {Q_IT}": [WASHER, SOFA], **(found or {})}))


def the_dog_and_two_capitals(module):
    return engine_with(module, Models(("Ines ", "Varga ", "walks ", "her."), ("Oslo.",), ("Stockholm.",), ("It ", "is ", "555 ", "0164.")),
                       finds({WHO: [WALKER], NUMBER: [WALKER], f"{WHO} {NORWAY} {SWEDEN}": [WALKER],
                              f"{WHO} {NORWAY} {SWEDEN} {NUMBER}": [WALKER]}))


def searched_for(engine, since=0):
    """What the engine searched for, but for what it looks for of the document the conversation is
    about (FOLLOWS_AMONG)."""
    among = sys.modules[type(engine).__module__].FOLLOWS_AMONG
    return [query for query, most, *_ in engine._search.queries[since:] if most != among]


# --- What it is searched for with -------------------------------------------------------------

def test_a_follow_up_is_searched_for_with_what_was_asked_of_the_document_the_last_answer_was_read_from(rule, capsys):
    """After a question about a sofa and one about a washing machine, "Where did we buy it?" goes
    on from the washing machine, and from nothing that was asked about the sofa."""
    assert rule.FOLLOWS_THE_SUBJECT is True and rule.SUBJECT_LEADS == 0.0
    engine = sofa_then_washer(rule, A_IT)
    assert conversation(engine, Q_SOFA, Q_WASHER, Q_IT)[-1] == "At Pell Appliances."
    assert searched_for(engine, -2) == [Q_IT, f"{Q_WASHER} {Q_IT}"]
    given = last_of(engine._llm.asked[-1][0])
    assert given.index("From washer.txt") < given.index("From sofa.txt")
    assert engine._thread.subject.files == ("washer.txt",) and engine._thread.subject.passages == (21,)
    assert engine._thread.subject.questions == [Q_WASHER, Q_IT]
    out = capsys.readouterr().out
    assert out.count("[llm_engine] The conversation is about 1 document(s) from here: the answer rests on passage(s) ") == 3
    assert "the answer rests on passage(s) 21\n" in out
    assert "; searched for as the conversation, which it says little without\n" in out, "the report's log knows that line"


def test_as_it_was_it_is_searched_for_with_every_question_before_it(rule, monkeypatch):
    monkeypatch.setattr(rule, "FOLLOWS_THE_SUBJECT", False)
    monkeypatch.setattr(Search, "close_to", lambda *_: pytest.fail("nothing is kept of what the conversation is about"))
    engine = sofa_then_washer(rule, A_IT)
    conversation(engine, Q_SOFA, Q_WASHER, Q_IT)
    assert searched_for(engine, -2) == [Q_IT, f"{Q_SOFA} {Q_WASHER} {Q_IT}"]
    given = last_of(engine._llm.asked[-1][0])
    assert given.index("From sofa.txt") < given.index("From washer.txt") and "goes on from" not in given
    assert engine._thread.subject is None


def test_an_answer_from_the_same_document_goes_on_with_its_questions(rule):
    frame = "How long is its frame guaranteed for?"
    engine = engine_with(rule, Models(A_SOFA, ("For ", "ten ", "years.")), finds({Q_SOFA: [SOFA], f"{Q_SOFA} {frame}": [SOFA]}))
    conversation(engine, Q_SOFA, frame)
    assert searched_for(engine, -2) == [frame, f"{Q_SOFA} {frame}"]
    assert engine._thread.subject.questions == [Q_SOFA, frame]


def test_what_is_found_with_the_subjects_questions_leads_when_it_scores_as_well(rule, monkeypatch):
    """With the questions before it, which are about anything, it has to score a tenth better
    (FOLLOW_UP_LEADS); with those of what the conversation is about, as well is enough."""
    own = Found("notes.txt", "", "The shop is on Mill Lane.", 0.7, id=41)
    washer = Found("washer.txt", "Warranty", WASHER.text, 0.7, id=21)
    found = {Q_IT: [own], f"{Q_WASHER} {Q_IT}": [washer], f"{Q_SOFA} {Q_WASHER} {Q_IT}": [washer]}
    engine = sofa_then_washer(rule, A_IT, found=found)
    conversation(engine, Q_SOFA, Q_WASHER, Q_IT)
    given = last_of(engine._llm.asked[-1][0])
    assert given.index("From washer.txt") < given.index("From notes.txt")
    monkeypatch.setattr(rule, "FOLLOWS_THE_SUBJECT", False)
    engine = sofa_then_washer(rule, A_IT, found=found)
    conversation(engine, Q_SOFA, Q_WASHER, Q_IT)
    given = last_of(engine._llm.asked[-1][0])
    assert given.index("From notes.txt") < given.index("From washer.txt")


def test_what_does_not_point_back_keeps_its_own_passages_first(rule):
    asked = "How long is the frame of the sofa guaranteed for?"
    engine = sofa_then_washer(rule, A_IT, found={asked: [SOFA], f"{Q_WASHER} {asked}": [WASHER]})
    conversation(engine, Q_SOFA, Q_WASHER, asked)
    given = last_of(engine._llm.asked[-1][0])
    assert given.index("From sofa.txt") < given.index("From washer.txt")
    assert engine._thread.subject.files == ("washer.txt",), "the answer's words are the washing machine's"


def test_an_answer_that_says_it_was_not_found_leaves_the_conversation_about_what_it_was_about(rule):
    number = "What is their number?"
    engine = engine_with(rule, Models(A_SOFA, NOT_FOUND), finds({Q_SOFA: [SOFA], f"{Q_SOFA} {number}": [SOFA]}))
    assert conversation(engine, Q_SOFA, number)[-1] == "I did not find it in your documents."
    assert engine._thread.subject.files == ("sofa.txt",) and engine._thread.subject.questions == [Q_SOFA]
    assert engine._thread.aside is False


def test_a_conversation_that_is_about_nothing_yet_is_searched_for_with_the_questions_before_it(rule):
    """Nothing in it was answered from a document: the questions before it are all there is."""
    number, address = "What is the roofer's number?", "And his address?"
    engine = engine_with(rule, Models(NOT_FOUND, NOT_FOUND), finds({number: [SOFA], f"{number} {address}": [SOFA]}))
    conversation(engine, number, address)
    assert engine._thread.subject is None
    assert searched_for(engine, -2) == [address, f"{number} {address}"]


# --- What is not about the documents ----------------------------------------------------------

def test_what_is_not_about_the_documents_is_carried_on_to_what_follows_it(rule, capsys):
    """ "And of Sweden?" after "What is the capital of Norway?", in a conversation that began with
    the dog: searched for with the questions before it, it was given the dog's notes."""
    engine = the_dog_and_two_capitals(rule)
    assert conversation(engine, WHO, NORWAY, SWEDEN)[-1] == "Stockholm."
    assert searched_for(engine) == [WHO, NORWAY, f"{WHO} {NORWAY}", SWEDEN], "by itself, with nothing asked before the aside"
    assert "From dog.txt" not in last_of(engine._llm.asked[-1][0])
    assert engine._thread.aside is True and engine._thread.subject.files == ("dog.txt",)
    assert capsys.readouterr().out.count(
        "[llm_engine] It follows something that was answered with nothing of the documents: searched for by itself\n") == 1


def test_what_comes_back_to_the_documents_after_it_finds_its_own(rule):
    engine = the_dog_and_two_capitals(rule)
    assert conversation(engine, WHO, NORWAY, SWEDEN, NUMBER)[-1] == "It is 555 0164."
    assert searched_for(engine, -1) == [NUMBER]
    assert "From dog.txt" in last_of(engine._llm.asked[-1][0])
    assert engine._thread.aside is False and engine._thread.subject.questions == [WHO, NUMBER]


def test_as_it_was_what_follows_something_that_is_not_about_the_documents_is_given_the_conversations(rule, monkeypatch):
    monkeypatch.setattr(rule, "FOLLOWS_THE_SUBJECT", False)
    engine = the_dog_and_two_capitals(rule)
    conversation(engine, WHO, NORWAY, SWEDEN)
    assert searched_for(engine, -2) == [SWEDEN, f"{WHO} {NORWAY} {SWEDEN}"]
    assert "From dog.txt" in last_of(engine._llm.asked[-1][0])


def test_an_aside_that_begins_a_conversation_is_carried_on_too(rule):
    engine = engine_with(rule, Models(("Oslo.",), ("Stockholm.",)), finds({f"{NORWAY} {SWEDEN}": [WALKER]}))
    conversation(engine, NORWAY, SWEDEN)
    assert searched_for(engine) == [NORWAY, SWEDEN]
    assert "From dog.txt" not in last_of(engine._llm.asked[-1][0])


@pytest.mark.parametrize("said", ["Thank you.", "That is good to know.", "No, thank you. That's all."])
def test_a_remark_is_nothing_to_what_the_conversation_is_about(rule, said):
    engine = engine_with(rule, Models(A_SOFA, ("You're ", "welcome.")), finds({Q_SOFA: [SOFA]}))
    conversation(engine, Q_SOFA, said)
    assert engine._thread.aside is False and engine._thread.subject.questions == [Q_SOFA]


# --- How long it lasts ------------------------------------------------------------------------

def test_a_new_conversation_is_about_nothing(rule):
    engine = sofa_then_washer(rule, A_IT)
    conversation(engine, Q_SOFA, Q_WASHER)
    assert " ".join(engine.reply(Q_IT, [])) == "At Pell Appliances."
    assert searched_for(engine, -1) == [Q_IT] and engine._thread.subject is None


def test_what_is_no_longer_among_the_turns_before_her_is_no_longer_gone_on_from(rule):
    engine = sofa_then_washer(rule, A_IT, found={f"What day is it? {Q_IT}": [SOFA]})
    conversation(engine, Q_SOFA, Q_WASHER)
    history = [{"role": "user", "content": "What day is it?"}, {"role": "assistant", "content": "Friday."}]
    assert " ".join(engine.reply(Q_IT, history)) == "At Pell Appliances."
    assert searched_for(engine, -2) == [Q_IT, f"What day is it? {Q_IT}"], "as in a conversation that is about nothing yet"


# --- ... and she is told where her last answer was read from ----------------------------------

def test_she_is_told_where_her_last_answer_was_read_from_when_the_question_points_back(rule, capsys):
    assert rule.SUBJECT_IS_SAID is True
    engine = sofa_then_washer(rule, A_IT)
    conversation(engine, Q_SOFA, Q_WASHER, Q_IT)
    given = last_of(engine._llm.asked[-1][0])
    line = rule.GOES_ON_FROM.format(place="washer.txt, Warranty")
    assert line in given and given.index("From washer.txt") < given.index(line)
    assert capsys.readouterr().out.count("[llm_engine] She was told where her last answer was read from\n") == 1
    # not with the first question, nor with the one after it, which points back at nothing
    assert all("goes on from" not in last_of(messages) for messages, _ in engine._llm.asked[:2])


def test_she_is_not_told_so_for_what_does_not_point_back_or_is_given_nothing_of_it(rule):
    asked = "How long is the frame of the sofa guaranteed for?"
    engine = sofa_then_washer(rule, A_IT, found={asked: [SOFA], f"{Q_WASHER} {asked}": [WASHER]})
    conversation(engine, Q_SOFA, Q_WASHER, asked)
    assert "goes on from" not in last_of(engine._llm.asked[-1][0])
    # it points back, and what is found for it is of another document
    engine = sofa_then_washer(rule, A_IT, found={Q_IT: [SOFA], f"{Q_WASHER} {Q_IT}": []})
    conversation(engine, Q_SOFA, Q_WASHER, Q_IT)
    assert "From sofa.txt" in last_of(engine._llm.asked[-1][0]) and "goes on from" not in last_of(engine._llm.asked[-1][0])


def test_she_is_not_told_so_after_something_that_was_not_about_the_documents(rule):
    engine = the_dog_and_two_capitals(rule)
    conversation(engine, WHO, NORWAY, SWEDEN, NUMBER)
    given = last_of(engine._llm.asked[-1][0])
    assert "From dog.txt" in given and "goes on from" not in given


def test_telling_her_can_be_switched_off(rule, monkeypatch):
    monkeypatch.setattr(rule, "SUBJECT_IS_SAID", False)
    engine = sofa_then_washer(rule, A_IT)
    conversation(engine, Q_SOFA, Q_WASHER, Q_IT)
    given = last_of(engine._llm.asked[-1][0])
    assert given.index("From washer.txt") < given.index("From sofa.txt") and "goes on from" not in given


def test_the_line_is_written_as_his_own_words_and_names_where_alone(rule):
    assert rule.GOES_ON_FROM.startswith("[") and rule.GOES_ON_FROM.endswith("]")
    assert rule.GOES_ON_FROM.count("{") == 1 and "{place}" in rule.GOES_ON_FROM


# --- What the log has of it -------------------------------------------------------------------

def test_nothing_of_what_was_said_or_of_a_document_is_in_the_lines_about_the_conversation(rule, capsys):
    engine = sofa_then_washer(rule, A_IT)
    conversation(engine, Q_SOFA, Q_WASHER, Q_IT)
    conversation(the_dog_and_two_capitals(rule), WHO, NORWAY, SWEDEN, NUMBER)
    lines = [line for line in capsys.readouterr().out.splitlines()
             if "conversation is about" in line or "She was told where" in line or "It follows something" in line]
    assert len(lines) >= 6
    for line in lines:
        assert not any(word in line.lower() for word in ("sofa", "washer", "washing", "pell", "buy", ".txt", "dog", "sweden", "norway", "ines")), line


def test_thinking_with_him_without_the_passages_leaves_the_subject_as_it_was(rule, monkeypatch):
    """After a summary of an investor paper, "What would you change to make the plan stronger?" made
    the paper an aside, and what was asked of the paper next was searched for alone (21 December)."""
    stronger = "What would you change to make the plan stronger?"
    assert rule.THINKS_WITH.search(stronger)
    engine = sofa_then_washer(rule, ("Keep ", "the ", "receipt."))
    conversation(engine, Q_SOFA, Q_WASHER, stronger)
    assert engine.thinks_with and engine.gave == []
    assert engine._thread.subject.files == ("washer.txt",) and not engine._thread.aside
    monkeypatch.setattr(rule, "THINKING_KEEPS_THE_SUBJECT", False)
    engine = sofa_then_washer(rule, ("Keep ", "the ", "receipt."))
    conversation(engine, Q_SOFA, Q_WASHER, stronger)
    assert engine._thread.aside


def test_what_points_back_at_the_document_itself_has_its_passages_alone(rule, monkeypatch, capsys):
    """With the Orin NX's index, after a summary of an investor paper, "What are the biggest gaps or
    risks in this business plan?" was given others of a conversation too, and answered of those."""
    risks = "What are the biggest risks in this plan?"
    assert rule.THE_DOCUMENT_ITSELF.search(risks) and rule.POINTS_BACK.search(risks)
    found = {risks: [SOFA], f"{Q_WASHER} {risks}": [WASHER, SOFA]}
    engine = sofa_then_washer(rule, ("Rust.",), found=found)
    conversation(engine, Q_SOFA, Q_WASHER, risks)
    given = last_of(engine._llm.asked[-1][0])
    assert "From washer.txt" in given and "From sofa.txt" not in given
    assert "[llm_engine] It points back at what the conversation is about: 1 passage(s) of other documents are left out\n" \
        in capsys.readouterr().out
    monkeypatch.setattr(rule, "SUBJECT_ALONE", False)
    engine = sofa_then_washer(rule, ("Rust.",), found=found)
    conversation(engine, Q_SOFA, Q_WASHER, risks)
    assert "From sofa.txt" in last_of(engine._llm.asked[-1][0])


def test_what_points_back_at_a_thing_of_it_keeps_the_other_documents(rule):
    """"What does she charge for the annual accounts?" after who the accountant is, kept to that
    document, lost the letter with her fee (the things' follow-ups)."""
    assert not rule.THE_DOCUMENT_ITSELF.search(Q_IT) and not rule.THE_DOCUMENT_ITSELF.search("What does she charge?")
    engine = sofa_then_washer(rule, A_IT)
    conversation(engine, Q_SOFA, Q_WASHER, Q_IT)
    given = last_of(engine._llm.asked[-1][0])
    assert given.index("From washer.txt") < given.index("From sofa.txt")
