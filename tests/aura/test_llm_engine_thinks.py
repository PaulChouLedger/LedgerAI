"""What asks her to think something new with him, a plan, an idea, the best way to do something, is
asked without the passages first however close they are, and the passages are then read only when she
does not know without them, as an aid (aura/llm/engine.py: THINKS_WITH, THINKS_SEES_ALL, THINKS_NOTE,
THINKS_AID).

On the Orin NX on 20 December, with a conversation of some 1,400 messages among the documents, a plan
for the day asked for four ways was given eight pieces of it at 0.62 to 0.80 each time, and answered
each time that the documents have no plan for today. The engine is run for real up to the model and
the search (the stand-ins of tests/aura/test_llm_engine.py).

Limit: what the model makes of the notes is only shown with the model (tools/simulate/advisor).

Run:  .venv/bin/python -m pytest tests/aura/test_llm_engine_thinks.py -q
"""

import pytest

import ingest_stand_ins                                  # noqa: F401  (aura/ on the path)
from test_llm_engine import (NOT_FOUND, Models, asks_first, engine_module, engine_with, files,  # noqa: E402, F401
                             last_of, rule, scored)

THINKS = ["Okay, well let's get started on that plan right now. Let's write a new one.",
          "Well, let's start a new plan.", "How about we start on that new plan, like you said?",
          "How about we get to work, yeah?", "What's the plan?", "Okay, so what's the plan?",
          "How can I best optimize the Jetson NX to use a 9 billion model?",
          "What if we optimized RAG architecture with the 9 billion parameter model?",
          "Okay, well for today, I do want to get the new update sequence done.",
          "Can you come up with a few ideas for the weekend?", "Let's brainstorm names for the boat."]
NOT = ["Well, let's do this. Just summarize my expenses.", "What's the plan for the Lisbon trip?",
       "Who is the plumber?", "When does my passport expire?", "I want to know when the boiler was serviced.",
       "Let's go over my bills.", "What is the capital of France?", "Thank you."]


@pytest.mark.parametrize("said", THINKS)
def test_what_asks_her_to_think_with_him_is_asked_without_them_however_close(asks_first, said, capsys):
    engine = engine_with(asks_first, Models(("We ", "start ", "with ", "the ", "update.")), scored(0.8, 0.75))
    assert list(engine.reply(said, [])) == ["We start with the update."]
    assert len(engine._llm.asked) == 1 and engine.gave == []
    assert last_of(engine._llm.asked[0][0]) == f"{asks_first.THINKS_NOTE}\n\n{said}", "her note, not that nothing was found"
    assert "Not sure of them (this asks her to think with him)" in capsys.readouterr().out


@pytest.mark.parametrize("said", ["Well, let's develop a plan to improve rag efficiency in the Jetson MX board."] + THINKS)
def test_what_asks_her_to_think_with_him_has_her_note_also_when_nothing_is_close(asks_first, said):
    """The Orin NX, 20 December: "Well, let's develop a plan to ..." found nothing close, was given her
    words without the note, and was answered in two sentences with no plan."""
    engine = engine_with(asks_first, Models(("We ", "start ", "with ", "the ", "update.")), scored(0.3))
    assert list(engine.reply(said, [])) == ["We start with the update."]
    assert len(engine._llm.asked) == 1 and engine.gave == [] and engine.thinks_with
    assert last_of(engine._llm.asked[0][0]).startswith(f"{asks_first.THINKS_NOTE}\n\n")


@pytest.mark.parametrize("said", NOT)
def test_what_does_not_is_weighed_as_any_question(asks_first, said):
    engine = engine_with(asks_first, Models(("It ", "is ", "on ", "12 ", "June.")), scored(0.8, 0.75))
    list(engine.reply(said, []))
    assert not engine.thinks_with and engine.not_sure == ""


def test_when_she_does_not_know_without_them_they_are_read_as_an_aid(asks_first):
    said = "What's the plan?"
    engine = engine_with(asks_first, Models(NOT_FOUND, ("We ", "start ", "with ", "the ", "update.")), scored(0.8))
    assert list(engine.reply(said, [])) == ["We start with the update."]
    second = last_of(engine._llm.asked[1][0])
    assert second.startswith(said + "\n\n[Found in my documents for this:]") and asks_first.THINKS_AID in second
    assert second.index("Passage 1.") < second.index(asks_first.THINKS_AID)
    assert files(engine.gave) == ["1.txt"]


def test_she_sees_what_he_said_before_also_where_its_answer_was_read_from_the_documents(asks_first, monkeypatch):
    """Hidden, as for any question asked without the passages, the turn in which he said what the plan is
    for is gone with the answer that was read for it."""
    goal = "When is the next update due?"
    history = [{"role": "user", "content": goal}, {"role": "assistant", "content": "On Friday."}]
    engine = engine_with(asks_first, Models(("Okay.",)), scored(0.8))
    engine._read_for = [goal]
    list(engine.reply("Let's write a new plan.", history))
    assert history[0] in engine._llm.asked[0][0]
    engine._read_for = [goal]
    monkeypatch.setattr(asks_first, "THINKS_SEES_ALL", False)
    list(engine.reply("Let's write a new plan.", history))
    assert history[0] not in engine._llm.asked[1][0]


def test_switched_off_it_is_weighed_as_any_question(asks_first, monkeypatch):
    monkeypatch.setattr(asks_first, "THINKS_WITH", None)
    engine = engine_with(asks_first, Models(("Okay.",)), scored(0.8))
    list(engine.reply("Let's write a new plan.", []))
    assert engine.not_sure == "" and files(engine.gave) == ["1.txt"]
    assert asks_first.THINKS_AID not in last_of(engine._llm.asked[0][0])


def test_on_a_device_with_nothing_found_she_is_asked_once_with_her_note(asks_first):
    engine = engine_with(asks_first, Models(("Okay.",)), [])
    list(engine.reply("Let's write a new plan.", []))
    assert engine.thinks_with and engine.not_sure == "" and len(engine._llm.asked) == 1
    assert last_of(engine._llm.asked[0][0]) == f"{asks_first.THINKS_NOTE}\n\nLet's write a new plan."
