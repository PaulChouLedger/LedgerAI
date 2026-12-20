"""A question that sets two things side by side is searched for once for each, among the documents
that are that thing's own, and a conversation is asked of the thing its last question named
(aura/llm/engine.py: SIDE_PASSAGES, COMPARES, MINE, MINE_SAID, THERE; `_sides`).

On 18 December four of five comparisons were given one firm's passages and not the other's: two
were answered that the other's figure was not found, and two with one made up; and after the
user's own firm's turnover, "What about Brackenfield Cycles?" was not found and "How many people
work there?" was answered of his own firm (tools/simulate/things and its follow-ups). The ingest
says which documents are a thing's own (ingest/named.py, `files`); here the search is stood in
for and says so. The engine is run for real up to the model and the search (the stand-ins of
tests/aura/test_llm_engine.py). The firms are made up.

Limit: what the model makes of two sides' passages is only shown with the model.

Run:  .venv/bin/python -m pytest tests/aura/test_llm_engine_sides.py -q
"""

import pytest

import ingest_stand_ins                                  # noqa: F401  (aura/ on the path)
from ingest.named import Named                          # noqa: E402
from ingest.records import Found                        # noqa: E402
from test_llm_engine import Model, engine_module, engine_with, last_of, rule    # noqa: E402, F401

YARD_FILES, MILL_FILES = ("yard.md", "yard_lease.md"), ("mill.md",)
YARD = Named("Korda Boatworks", "Korda Boatworks", False, (), (1, 2), YARD_FILES)
MILL = Named("Harrow Mill", "Harrow Mill", False, (), (5,), MILL_FILES)
OWN = Found("own.md", "The money", "Turnover in 2025 was 410,000.", 0.6, id=9)
ITS = Found("yard.md", "The figures", "Turnover in 2025 was 230,000.", 0.7, id=1)
ITS_LEASE = Found("yard_lease.md", "Term", "Five years, ending on 30 June 2029.", 0.5, id=2)
OF_THE_MILL = Found("mill.md", "The figures", "Turnover in 2025 was 95,000.", 0.5, id=5)
BOTH = "Which has the higher turnover, Korda Boatworks or Harrow Mill?"
WITH_MINE = "Which has the higher turnover, my firm or Korda Boatworks?"


def engine_of(module, found, names, sides):
    engine = engine_with(module, Model(), found)
    engine._search.names, engine._search.of_sides = names, sides
    return engine


def asked(engine, said, history=()):
    assert list(engine.reply(said, list(history))) == ["It is 750 dollars."]
    return engine._llm.asked[-1][0]


def test_each_of_two_things_is_searched_for_among_its_own_documents(rule, capsys):
    engine = engine_of(rule, [ITS], [YARD, MILL], {(YARD_FILES, False): [ITS, ITS_LEASE], (MILL_FILES, False): [OF_THE_MILL]})
    said = last_of(asked(engine, BOTH))
    assert engine.gave == [ITS, ITS_LEASE, OF_THE_MILL], "after its own, and none twice"
    assert said.index(ITS.text) < said.index(OF_THE_MILL.text) < said.rindex(BOTH)
    # each side is searched for with what is asked of both, and no name
    assert engine._search.asked_sides == [("Which has the higher turnover, or ?", YARD_FILES, False),
                                          ("Which has the higher turnover, or ?", MILL_FILES, False)]
    printed = capsys.readouterr().out
    assert "[llm_engine] It is asked of 2 thing(s), each with documents of its own: 2 more passage(s), the closest of those\n" in printed
    [passages] = [line for line in printed.splitlines() if line.startswith("[llm_engine] Passages: ")]
    assert passages == "[llm_engine] Passages: yard.md 0.70, yard_lease.md 0.50, mill.md 0.50", "no mark a report does not know"
    for line in printed.splitlines():       # counts, and nothing of a name: the log goes to a report
        if "asked of" in line:
            assert "Korda" not in line and "Harrow" not in line and "yard" not in line


def test_the_users_own_set_against_one_thing_is_every_document_that_is_not_that_things(rule):
    engine = engine_of(rule, [ITS], [YARD], {(YARD_FILES, False): [ITS], (YARD_FILES, True): [OWN]})
    asked(engine, WITH_MINE)
    assert engine.gave == [ITS, OWN]
    assert engine._search.asked_sides == [("Which has the higher turnover, my firm or ?", YARD_FILES, False),
                                          ("Which has the higher turnover, my firm or ?", YARD_FILES, True)]
    assert engine._thread.side is None, "asked of both, the conversation is asked of neither from here"


HIS_NAME = "Ida Brenner"
HIS_FILES = ("own.md", "contract.md")
HIS_LEASE = Found("own.md", "The workshop", "Rented on a lease that runs to 31 March 2031.", 0.6, id=12)


def test_what_asks_after_his_own_is_given_the_best_of_the_documents_that_name_him(rule, monkeypatch, capsys):
    monkeypatch.setattr(rule.state, "active_user_name", HIS_NAME)
    said = "When does the lease on my workshop end?"
    his = Named(HIS_NAME, HIS_NAME, False, (), (9,), HIS_FILES)
    engine = engine_of(rule, [ITS_LEASE], {HIS_NAME: [his]}, {(HIS_FILES, False): [ITS_LEASE, HIS_LEASE]})
    asked(engine, said)
    assert engine.gave == [ITS_LEASE, HIS_LEASE], "after what was found, and nothing twice"
    assert engine._search.asked_sides == [(said, HIS_FILES, False)]
    assert "[llm_engine] It asks after the user's own: 1 more passage(s) of the documents that name him\n" in capsys.readouterr().out


@pytest.mark.parametrize("name, said, found", [
    (None, "When does the lease on my workshop end?", [ITS_LEASE]),
    (HIS_NAME, "When does the lease on the workshop end?", [ITS_LEASE]),
    (HIS_NAME, "When does the lease on my workshop end?", [])])
def test_without_his_name_his_own_or_anything_found_it_is_not_looked_for(rule, monkeypatch, name, said, found):
    monkeypatch.setattr(rule.state, "active_user_name", name)
    his = Named(HIS_NAME, HIS_NAME, False, (), (9,), HIS_FILES)
    engine = engine_of(rule, found, {HIS_NAME: [his]}, {(HIS_FILES, False): [HIS_LEASE]})
    asked(engine, said)
    assert HIS_LEASE not in engine.gave and engine._search.asked_sides == []


def test_switched_off_his_own_is_not_looked_for(rule, monkeypatch):
    monkeypatch.setattr(rule.state, "active_user_name", HIS_NAME)
    monkeypatch.setattr(rule, "HIS_OWN_PASSAGES", None)
    his = Named(HIS_NAME, HIS_NAME, False, (), (9,), HIS_FILES)
    engine = engine_of(rule, [ITS_LEASE], {HIS_NAME: [his]}, {(HIS_FILES, False): [HIS_LEASE]})
    asked(engine, "When does the lease on my workshop end?")
    assert engine._search.asked_sides == []


ROW = Found("activities.xlsx", "Costs", "Yoga | Ida | 12 dollars a class | On the day", 0.6, id=20)
RUNS = Found("own.md", "Who we are", "Founded by Ida Brenner, who runs the workshop.", 0.6, id=21)
FOR_HER = Found("overview.md", "", "An overview for Ida. The workshop is leased to 2028.", 0.6, id=22)


@pytest.mark.parametrize("passages, note", [
    ([ROW], '[Where my documents say "Ida", that is me.]'),
    ([RUNS], '[Where my documents say "Ida Brenner", that is me.]'),
    ([RUNS, FOR_HER], '[Where my documents say "Ida Brenner" or "Ida", that is me.]'),
    ([OWN], "")])
def test_what_asks_after_his_own_is_told_how_the_passages_write_his_name(rule, passages, note):
    assert rule.you_are("What does my class cost?", passages, HIS_NAME) == note


@pytest.mark.parametrize("said, name", [("What does the class cost?", HIS_NAME), ("What does my class cost?", None),
                                        ("What does my class cost?", "")])
def test_without_his_own_or_his_name_she_is_told_nothing_of_it(rule, said, name):
    assert rule.you_are(said, [ROW, RUNS], name) == ""


def test_the_note_of_his_name_comes_after_the_passages_and_says_nothing_in_the_log(rule, monkeypatch, capsys):
    monkeypatch.setattr(rule.state, "active_user_name", HIS_NAME)
    said = last_of(asked(engine_of(rule, [ROW], {}, {}), "What does my class cost?"))
    note = '[Where my documents say "Ida", that is me.]'
    assert said.index(ROW.text) < said.index(note) < said.rindex("What does my class cost?")
    printed = capsys.readouterr().out
    assert "[llm_engine] She was told how they write the user's name\n" in printed
    assert "Ida" not in printed, "the name is the user's own, and is in no log"
    monkeypatch.setattr(rule, "YOU_ARE", None)
    assert "that is me" not in last_of(asked(engine_of(rule, [ROW], {}, {}), "What does my class cost?"))


@pytest.mark.parametrize("said", ["What is the turnover of Korda Boatworks?", "Is my firm older than the others here?",
                                  "What is my turnover?"])
def test_one_thing_or_none_is_no_two_sides(rule, said, capsys):
    engine = engine_of(rule, [ITS], [YARD] if "Korda" in said else [], {(YARD_FILES, False): [ITS_LEASE], (YARD_FILES, True): [OWN]})
    asked(engine, said)
    assert engine.gave == [ITS] and engine._search.asked_sides == []
    assert "asked of" not in capsys.readouterr().out


def test_two_names_with_the_same_documents_are_one_thing(rule):
    short = Named("Korda", "Korda", False, (), (1,), YARD_FILES)
    engine = engine_of(rule, [ITS], [YARD, short], {(YARD_FILES, False): [ITS_LEASE]})
    asked(engine, "Is Korda short for Korda Boatworks?")
    assert engine._search.asked_sides == [] and engine._thread.side == (YARD_FILES, False)


def test_a_conversation_is_asked_of_the_thing_its_last_question_named(rule, capsys):
    first, about, there = "What was my turnover in 2025?", "What about Korda Boatworks?", "How many people work there?"
    engine = engine_of(rule, [OWN], {about: [YARD], f"{first} {about}": [YARD]}, {(YARD_FILES, False): [ITS]})
    asked(engine, first)
    assert engine._thread.side is None and engine._search.asked_sides == []
    # named with little else: looked for in its own documents, as the conversation and without the names
    history = [{"role": "user", "content": first}, {"role": "assistant", "content": "It is 750 dollars."}]
    asked(engine, about, history)
    assert engine._search.asked_sides == [(f"{first} What about ?", YARD_FILES, False)]
    assert ITS in engine.gave and engine._thread.side == (YARD_FILES, False)
    # ... and what goes on after it, naming nothing, is asked of that thing too: "there" points back
    history += [{"role": "user", "content": about}, {"role": "assistant", "content": "It is 750 dollars."}]
    asked(engine, there, history)
    assert engine._search.asked_sides[-1][1:] == (YARD_FILES, False) and there in engine._search.asked_sides[-1][0]
    assert engine._thread.side == (YARD_FILES, False) and ITS in engine.gave
    assert capsys.readouterr().out.count("[llm_engine] It is asked of 1 thing(s), each with documents of its own: 1 more passage(s)") == 2


def test_mine_said_after_a_thing_is_every_document_but_that_things_from_there_on(rule):
    first, mine, on = "What is the rent of Korda Boatworks?", "And what do I pay for mine?", "Until when does it run?"
    engine = engine_of(rule, [ITS_LEASE], {first: [YARD]}, {(YARD_FILES, True): [OWN]})
    asked(engine, first)
    assert engine._thread.side == (YARD_FILES, False) and engine._search.asked_sides == []
    history = [{"role": "user", "content": first}, {"role": "assistant", "content": "It is 750 dollars."}]
    asked(engine, mine, history)
    assert engine._search.asked_sides[-1][1:] == (YARD_FILES, True) and OWN in engine.gave
    history += [{"role": "user", "content": mine}, {"role": "assistant", "content": "It is 750 dollars."}]
    asked(engine, on, history)
    assert engine._search.asked_sides[-1][1:] == (YARD_FILES, True), "and it stays his own"


def test_something_that_stands_alone_and_names_nothing_ends_it(rule):
    first, alone, on = "What is the rent of Korda Boatworks?", "Who is the plumber?", "What is his number?"
    engine = engine_of(rule, [ITS_LEASE], {first: [YARD]}, {(YARD_FILES, False): [ITS]})
    asked(engine, first)
    asked(engine, alone, [{"role": "user", "content": first}, {"role": "assistant", "content": "It is 750 dollars."}])
    assert engine._thread.side is None
    asked(engine, on, [{"role": "user", "content": alone}, {"role": "assistant", "content": "It is 750 dollars."}])
    assert engine._search.asked_sides == []


def test_a_new_conversation_is_asked_of_no_thing(rule):
    engine = engine_of(rule, [ITS_LEASE], {"What is the rent of Korda Boatworks?": [YARD]}, {(YARD_FILES, False): [ITS]})
    asked(engine, "What is the rent of Korda Boatworks?")
    asked(engine, "And when does it end?", [])
    assert engine._search.asked_sides == [] and engine._thread.side is None


def test_switched_off_there_is_one_search(rule, monkeypatch):
    monkeypatch.setattr(rule, "SIDE_PASSAGES", None)
    engine = engine_of(rule, [ITS], [YARD, MILL], {(YARD_FILES, False): [ITS_LEASE], (MILL_FILES, False): [OF_THE_MILL]})
    asked(engine, BOTH)
    assert engine.gave == [ITS] and engine._search.asked_sides == [] and engine._thread.side is None


def test_a_question_is_said_of_no_side_without_its_names(engine_module):
    without = engine_module.without_the_names
    assert without("How does my rent compare with Korda Boatworks's?", [YARD]) == "How does my rent compare with ?"
    heard = Named("Corda Boatworks", "Korda Boatworks", True, (), (1,), YARD_FILES)
    assert without("Is Korda Boatworks older than Harrow Mill?", [heard, MILL]) == "Is older than ?"
    assert without("Korda Boatworks?", [YARD]) == "Korda Boatworks?", "with nothing else left, it is as it was"
    assert without("Kordas are boats.", [Named("Korda", "Korda", False, (), (), ())]) == "Kordas are boats."


@pytest.mark.parametrize("said, points", [
    ("How many people work there?", True), ("Who lives there now?", True), ("Is there a warranty?", False),
    ("There is a leak.", False), ("Are there any fees?", False), ("There's no heating.", False)])
def test_there_points_back_at_a_place_and_is_not_there_is(engine_module, said, points):
    assert bool(engine_module.THERE.search(said)) is points
