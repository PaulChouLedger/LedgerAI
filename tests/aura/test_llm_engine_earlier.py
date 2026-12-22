"""A conversation that has ended is put away, and what is asked later is given of it
(aura/llm/engine.py: RECALLED, ASKS_BACK, A_TIME_BEFORE, EARLIER_ARE; `put_away`, `_recalls`).

The user, 18 December: what was said days ago is found as a document's passages are, when the
question asks for it or is near it by meaning, and a figure is always read from the document
again, never from her own earlier answer. The ingest keeps and finds the exchanges
(ingest/memory/keep.py, recall.py); here the search is stood in for and says what was put away
and what is found. The engine is run for real up to the model and the search (the stand-ins of
tests/aura/test_llm_engine.py). What is said is made up.

Limit: what the model makes of an earlier exchange is only shown with the model.

Run:  .venv/bin/python -m pytest tests/aura/test_llm_engine_earlier.py -q
"""

import sys
import time

import pytest

import ingest_stand_ins                                  # noqa: F401  (aura/ on the path)
from ingest.records import Exchange, Found              # noqa: E402
from test_llm_engine import Model, engine_module, engine_with, last_of, rule    # noqa: E402, F401

BERTH = Found("boat.md", "The berth", "The berth at Saltby costs 1,150 a year.", 0.7, id=3)
LEASE = Found("boat.md", "The lease", "The lease of the shed runs to 2031.", 0.66, id=4)
READ = Exchange("2026-12-14T09:00:00", "What does the berth cost?", "It costs 1,100 a year.", (3,), id=1, thread=1)
APART = Exchange("2026-12-14T09:01:00", "We decided to repaint the hull in spring.", "Good. Spring gives the paint time to cure.",
                 (), id=2, thread=1)
HISTORY = [{"role": "user", "content": "Who built the boat?"}, {"role": "assistant", "content": "It is 750 dollars."}]


@pytest.fixture
def on_the_19th(rule, monkeypatch):
    monkeypatch.setattr(rule, "_local", lambda: time.strptime("2026-12-19 10:00:00", "%Y-%m-%d %H:%M:%S"))
    monkeypatch.setattr(rule, "keeps_what_is_said", lambda: True)
    return rule


def asked(engine, said, history=()):
    assert list(engine.reply(said, list(history))) == ["It is 750 dollars."]
    return last_of(engine._llm.asked[-1][0])


# --- Put away ---------------------------------------------------------------------------------

def test_a_conversation_is_put_away_when_the_next_one_begins(on_the_19th, capsys):
    engine = engine_with(on_the_19th, Model(), [BERTH])
    asked(engine, "What does the berth cost?")
    asked(engine, "And the lease?", HISTORY)
    assert engine._search.put == [], "it is going on"
    asked(engine, "Who is the harbour master?")
    [[first, second]] = engine._search.put
    assert (first.said, first.answered, first.given, first.at) == ("What does the berth cost?", "It is 750 dollars.", (3,),
                                                                   "2026-12-19T10:00:00")
    assert (second.said, second.given) == ("And the lease?", (3,))
    # ... and it can be found when the answer has been written: nobody waited for the embedding model
    assert engine._search.embedded == 1
    printed = capsys.readouterr().out
    assert "[llm_engine] The conversation that ended is put away: 2 exchange(s)\n" in printed
    assert "exchange(s) that were put away can be found from here" in printed
    for line in printed.splitlines():       # counts, and nothing of what was said
        if "put away" in line:
            assert "berth" not in line and "lease" not in line


def test_put_to_sleep_it_is_put_away_and_findable_at_once(on_the_19th):
    engine = engine_with(on_the_19th, Model(), [BERTH])
    asked(engine, "What does the berth cost?")
    assert engine.put_away(findable=True) == 1 and engine._search.embedded == 1
    assert engine.put_away(findable=True) == 0, "once"
    asked(engine, "Who is the harbour master?")
    assert len(engine._search.put) == 1


def test_with_the_keeping_switched_off_nothing_is_put_away(on_the_19th, monkeypatch):
    monkeypatch.setattr(on_the_19th, "keeps_what_is_said", lambda: False)
    engine = engine_with(on_the_19th, Model(), [BERTH])
    asked(engine, "What does the berth cost?")
    asked(engine, "Who is the harbour master?")
    assert engine._search.put == [] and engine.put_away() == 0


def test_what_the_search_cannot_keep_is_said_in_the_log_by_its_kind_and_she_answers(on_the_19th, capsys):
    engine = engine_with(on_the_19th, Model(), [BERTH])

    def fails(exchanges):
        raise OSError("the disk, with what was said in its words: the berth")
    engine._search.put_away = fails
    asked(engine, "What does the berth cost?")
    asked(engine, "Who is the harbour master?")
    assert "[llm_engine] The conversation that ended was not put away: OSError\n" in capsys.readouterr().out


def test_told_to_forget_the_conversation_that_is_going_on_is_not_put_away(on_the_19th):
    engine = engine_with(on_the_19th, Model(), [BERTH])
    engine._search.earlier = [READ, APART]
    asked(engine, "What does the berth cost?")
    assert engine.forget_said("the berth") == 2 and engine._search.forgotten == ["the berth"]
    asked(engine, "Who is the harbour master?")
    assert engine._search.put == []
    assert engine.forget_said() == 2 and engine._search.forgotten == ["the berth", None]


# --- Recalled ---------------------------------------------------------------------------------

def test_what_asks_for_an_earlier_conversation_is_given_its_exchanges_and_the_passages_read_then(on_the_19th, capsys):
    engine = engine_with(on_the_19th, Model(), [LEASE])
    engine._search.earlier, engine._search.then = [APART, READ], [BERTH]
    said = asked(engine, "What did I ask you about the berth last week?")
    # in the order they were said; what was read from the documents with her answer, said to be of them as they were
    note = ('[From our earlier conversations, which are not my documents:\n'
            'On Monday 14 December 2026 I asked: "What does the berth cost?" '
            'You answered, with my documents as they were then: "It costs 1,100 a year."\n'
            'On Monday 14 December 2026 I said: "We decided to repaint the hull in spring." '
            'You answered: "Good. Spring gives the paint time to cure."]')
    assert note in said
    # ... and the passage she was given then is read again, after the question's own
    assert engine.gave == [LEASE, BERTH] and said.index(note) < said.index(LEASE.text) < said.index(BERTH.text)
    # searched for without its asking words, which are closest to whatever has "I" and "you" in it
    assert engine._search.asked_back == [("berth?", 3, 0.6, False)]
    printed = capsys.readouterr().out
    assert ("[llm_engine] Of earlier conversations she is given 2 exchange(s), which were asked for, "
            "and 1 passage(s) that were read then\n") in printed
    for line in printed.splitlines():
        if "earlier conversations" in line:
            assert "berth" not in line and "hull" not in line


def test_what_asks_back_and_names_nothing_is_given_the_last_of_the_conversation_before(on_the_19th, capsys):
    """... and nothing of the documents: what the search finds for "What did we talk about last time?" is
    whatever is nearest, and with it before her the model said it has no memory of past conversations."""
    engine = engine_with(on_the_19th, Model(), [LEASE])
    engine._search.earlier, engine._search.last, engine._search.then = [APART], [READ, APART], [BERTH]
    said = asked(engine, "What did we talk about last time?")
    assert "I asked: \"What does the berth cost?\"" in said and "repaint the hull" in said
    assert engine._search.asked_back == [], "there is nothing to search for"
    assert "The lease of the shed" not in said and "1,150" not in said and engine.gave == [], "nothing of the documents"
    assert "she is given 2 exchange(s), which were asked for, and nothing of the documents" in capsys.readouterr().out


def test_what_asks_back_for_something_nothing_is_close_to_is_told_so_when_she_has_nothing_else_for_it(on_the_19th, capsys):
    engine = engine_with(on_the_19th, Model(), [])
    engine._search.last = [READ, APART]
    said = asked(engine, "What did you say about my brother's wedding?")
    assert ("[Nothing that was said in our earlier conversations is about this, and nothing was found in my documents "
            "for it.]") in said and "berth" not in said
    assert engine._search.asked_back == [("my brother's wedding?", 3, 0.6, False)] and engine.of_earlier == 0
    assert "[llm_engine] Of earlier conversations it asks for something, and none that was put away is close to it\n" \
        in capsys.readouterr().out
    # ... and a device that has put nothing away is asked as it always was
    engine._search.last = []
    for said in ("What did you say about my brother's wedding?", "What did we talk about last time?"):
        assert last_of(engine._llm.asked[-1][0]) != asked(engine, said) == f"{sys.modules[type(engine).__module__].NO_PASSAGES}\n\n{said}"
    # with a passage of the documents for it she is asked as she was before there was any of this
    engine = engine_with(on_the_19th, Model(), [BERTH])
    said = asked(engine, "Remind me what the berth costs.")
    assert "earlier conversation" not in said and BERTH.text in said


def test_what_does_not_ask_for_it_is_given_only_what_is_very_close_and_was_not_read_from_the_documents(on_the_19th, capsys):
    engine = engine_with(on_the_19th, Model(), [BERTH])
    engine._search.earlier, engine._search.then = [READ, APART], [LEASE]
    said = asked(engine, "When do we repaint the hull?")
    assert engine._search.asked_back == [("When do we repaint the hull?", 3, 0.85, True)]
    assert "repaint the hull in spring" in said and "What does the berth cost?" not in said
    assert engine.gave == [BERTH], "and no passage of then: it asked for none"
    assert "she is given 1 exchange(s), which are close to it\n" in capsys.readouterr().out


def test_asked_what_he_told_her_she_is_not_told_that_he_told_her_nothing_when_an_earlier_conversation_has_it(on_the_19th):
    """ "What did I tell you about ...?" also asks what he told her of himself (llm/told.py), and with
    nothing kept of that the question comes with "[I have not told you anything about myself yet.]"."""
    nothing_known = "[I have not told you anything about myself yet.]"
    engine = engine_with(on_the_19th, Model(), [])
    engine._search.last = [APART]
    said = asked(engine, "What did I tell you about my brother's wedding?")
    assert nothing_known in said and "earlier conversations" not in said, "one word for it, and that was there before"
    engine._search.earlier = [APART]
    said = asked(engine, "What did I tell you about the hull?")
    assert "repaint the hull in spring" in said and nothing_known not in said


def test_what_does_not_ask_back_is_told_nothing_of_earlier_conversations_when_none_is_close(on_the_19th, capsys):
    engine = engine_with(on_the_19th, Model(), [])
    engine._search.last = [READ]
    said = asked(engine, "Who is the harbour master?")
    assert "earlier conversation" not in said and "earlier conversations" not in capsys.readouterr().out
    assert engine.of_earlier == 0


def test_the_engine_says_how_many_exchanges_the_last_question_was_given(on_the_19th):
    engine = engine_with(on_the_19th, Model(), [])
    engine._search.earlier = [READ, APART]
    asked(engine, "What did I ask you about the berth last week?")
    assert engine.of_earlier == 2
    asked(engine, "Who is the harbour master?", HISTORY)
    assert engine.of_earlier == 1, "the one that was answered with nothing of the documents"
    list(engine.reply("No, thank you. That's all.", HISTORY))
    assert engine.of_earlier == 0


def test_in_a_conversation_that_is_going_on_you_said_is_of_this_conversation(on_the_19th):
    engine = engine_with(on_the_19th, Model(), [BERTH])
    engine._search.earlier = [READ, APART]
    asked(engine, "You said 750 dollars. Is that a year?", HISTORY)
    assert engine._search.asked_back[-1][2:] == (0.85, True), "not asked for: only what is very close"
    asked(engine, "What did you say about the berth last week?", HISTORY)
    assert engine._search.asked_back[-1][2:] == (0.6, False), "a time before it: an earlier conversation"


def test_what_ends_the_conversation_is_given_nothing_of_earlier_ones(on_the_19th):
    engine = engine_with(on_the_19th, Model(), [])
    engine._search.earlier = [APART]
    list(engine.reply("No, thank you. That's all.", HISTORY))
    assert engine._search.asked_back == []


def test_switched_off_nothing_is_put_away_or_recalled(on_the_19th, monkeypatch):
    monkeypatch.setattr(on_the_19th, "RECALLED", None)
    engine = engine_with(on_the_19th, Model(), [BERTH])
    engine._search.earlier = [APART]
    said = asked(engine, "What did we decide about the hull?")
    asked(engine, "Who is the harbour master?")
    assert "earlier conversations" not in said and engine._search.put == [] and engine._search.asked_back == []


def test_a_search_that_fails_to_recall_is_said_by_its_kind_and_she_answers(on_the_19th, capsys):
    engine = engine_with(on_the_19th, Model(), [BERTH])

    def fails(*asked_with, **how):
        raise OSError("with what was said: the hull")
    engine._search.recalled = fails
    asked(engine, "What did we decide about the hull?")
    assert "[llm_engine] Nothing of earlier conversations is given: OSError\n" in capsys.readouterr().out


def test_an_exchange_of_today_says_so_and_a_long_answer_is_cut(on_the_19th):
    today = Exchange("2026-12-19T08:00:00", "Which ferry?", "The morning one. " * 40, (), id=5, thread=2)
    line = on_the_19th.as_said_then(today)
    assert line.startswith('Earlier today I said: "Which ferry?" You answered: "The morning one.') and line.endswith(' ..."')
    assert len(line) < on_the_19th.RECALL_CHARS + 80
    assert on_the_19th.as_said_then(READ) == ('On Monday 14 December 2026 I asked: "What does the berth cost?" '
                                              'You answered, with my documents as they were then: "It costs 1,100 a year."')


@pytest.mark.parametrize("said, asks", [
    ("What did I ask you about the boat?", True), ("What did we talk about last time?", True),
    ("Did I tell you when the lease ends?", True), ("You said the ferry leaves early.", True),
    ("Do you remember the name of the harbour master?", True), ("Remind me what we decided.", True),
    ("What did you suggest the other day?", True), ("What does the berth cost?", False),
    ("I am trying to remember what was done to the house last year.", False), ("Do you remember what I asked?", True),
    ("Who told the landlord?", False), ("When did the plumber last come?", False), ("What is the capital of Norway?", False)])
def test_what_asks_for_an_earlier_conversation(engine_module, said, asks):
    assert bool(engine_module.ASKS_BACK.search(said)) is asks


@pytest.mark.parametrize("said, sought", [
    ("What did I ask you about the accountant last week?", "accountant?"),
    ("What did I tell you about Fridays?", "Fridays?"),
    ("Remind me what you said about drying oak.", "drying oak."),
    ("How much did you say the annual accounts cost?", "annual accounts cost?"),
    ("Do you remember what I asked about the hourly rate?", "hourly rate?"),
    ("What did we talk about last time?", ""), ("What did you say yesterday?", ""), ("Do you remember our last conversation?", "")])
def test_what_is_asked_back_is_searched_for_without_its_asking_words(engine_module, said, sought):
    assert engine_module.asked_back_for(said) == sought
