"""A question that names something of the documents is also given the passages that have it under
another name, and is told which names are it; a name heard a sound off is searched for as the
documents write it (aura/llm/engine.py: NAMED_PASSAGES, NAMES_ARE, HEARD_AS, HEARD_ONE_OF).

On 18 December "What do I know about Margaret Oyelaran?" was answered from the one document that
has that name, and nothing of her fee or of what she waits for: her letter is signed with an
initial and her mail with a short name (tools/simulate/things). The ingest says which names are
one thing (ingest/entities.py) and which a question names (ingest/named.py); here the search is
stood in for and says so. The engine is run for real up to the model and the search (the
stand-ins of tests/aura/test_llm_engine.py). The people are made up.

Limit: what the model makes of the passages and the notes is only shown with the model
(tools/simulate/things).

Run:  .venv/bin/python -m pytest tests/aura/test_llm_engine_names.py -q
"""

import ingest_stand_ins                                  # noqa: F401  (aura/ on the path)
from ingest.named import Named                          # noqa: E402
from ingest.records import Found                        # noqa: E402
from test_llm_engine import Model, engine_module, engine_with, last_of, rule    # noqa: E402, F401

ASKED = "What do I know about Wilhelmina Korda?"
PROFILE = Found("profile.md", "Who advises us", "Our accountant is Wilhelmina Korda of Korda & Strand.", 0.7, id=1)
LETTER = Found("letter.txt", "", "Our fee is 1,900. Yours sincerely, W. Korda", 0.4, id=2)
MAIL = Found("mail.txt", "", "From: Willa. I still have no receipts for the Harrow account.", 0.3, id=3)
HER = Named("Wilhelmina Korda", "Wilhelmina Korda", False, (("W. Korda", 0.9), ("Willa", 0.45)), (1, 2, 3))


def asked_with(module, found, names=(), of_names=(), written=(), said=ASKED):
    """She is asked with the search finding `found`, the question naming `names`, `of_names` being
    the passages that have them and `written` how those write them: the engine and the prompt."""
    engine = engine_with(module, Model(), list(found))
    engine._search.names, engine._search.of_names, engine._search.written = list(names), list(of_names), list(written)
    assert list(engine.reply(said, [])) == ["It is 750 dollars."]
    [(messages, _settings)] = engine._llm.asked
    return engine, messages


def test_the_passages_that_have_it_under_another_name_come_after_the_questions_own(rule, capsys):
    engine, messages = asked_with(rule, [PROFILE], [HER], [LETTER, MAIL],
                                  [("Wil Korda-Strand", "Wilhelmina Korda", True), ("Willa", "Wilhelmina Korda", False)])
    said = last_of(messages)
    assert said.index(PROFILE.text) < said.index(LETTER.text) < said.index(MAIL.text) < said.rindex(ASKED)
    assert engine.gave == [PROFILE, LETTER, MAIL]
    assert engine._search.asked_names == [ASKED], "asked once, of the question as it was said"
    # ... and she is told which names in them are what was asked for, and which only may be
    note = '[In my documents "Wil Korda-Strand" is Wilhelmina Korda; "Willa" may be Wilhelmina Korda.]'
    assert said.index(MAIL.text) < said.index(note) < said.rindex(ASKED)
    printed = capsys.readouterr().out
    assert "[llm_engine] It names 1 thing(s) of the documents: 2 more passage(s) that have them, under this name or another\n" in printed
    assert "[llm_engine] She was told of 2 name(s) in them that are, or may be, what was asked for\n" in printed
    # counts, and nothing of a name: the log goes to a report
    for line in printed.splitlines():
        if line.startswith("[llm_engine] It names") or "name(s) in them" in line:
            assert "Korda" not in line and "Willa" not in line


def test_the_line_of_the_passages_has_no_mark_the_report_does_not_know(rule, capsys):
    asked_with(rule, [PROFILE], [HER], [LETTER])
    [passages] = [line for line in capsys.readouterr().out.splitlines() if line.startswith("[llm_engine] Passages: ")]
    assert passages == "[llm_engine] Passages: profile.md 0.70, letter.txt 0.40"


def test_a_question_that_names_nothing_is_given_what_it_was_and_told_nothing(rule, capsys):
    engine, messages = asked_with(rule, [PROFILE], [], [LETTER], [("W. Korda", "Wilhelmina Korda", True)])
    assert engine.gave == [PROFILE] and "In my documents" not in last_of(messages)
    assert "It names" not in capsys.readouterr().out


def test_with_no_other_name_in_the_passages_she_is_told_of_none(rule):
    _engine, messages = asked_with(rule, [PROFILE], [HER], [], [])
    assert "In my documents" not in last_of(messages) and "heard" not in last_of(messages)


def test_a_name_heard_a_sound_off_is_searched_for_as_the_documents_write_it_and_she_is_told(rule, capsys):
    heard = Named("Wilhelmena Corda", "Wilhelmina Korda", True, (), (1,))
    engine, messages = asked_with(rule, [PROFILE], [heard], said="Who is Wilhelmena Corda?")
    assert engine._search.asked_names == ["Who is Wilhelmena Corda?"]
    searched = [question for question, _most, _least in engine._search.queries]
    assert "Who is Wilhelmina Korda?" in searched, "the search is asked with the name as they write it"
    assert "Who is Wilhelmena Corda?" not in searched
    said = last_of(messages)
    note = '[You may have heard a name wrongly: my documents write "Wilhelmina Korda" where you heard "Wilhelmena Corda".]'
    assert said.index(PROFILE.text) < said.index(note) < said.rindex("Who is Wilhelmena Corda?"), "her question stays as she heard it"
    printed = capsys.readouterr().out
    assert "[llm_engine] It names 1 thing(s) of the documents, heard a sound off: 0 more passage(s)" in printed
    assert "[llm_engine] She was told that a name may have been heard wrongly\n" in printed


def test_of_two_things_near_what_was_heard_she_is_told_to_ask_which(rule):
    both = [Named("Eleina Marsh", "Elena Marsh", True, (), (1,)), Named("Eleina Marsh", "Elina Marsh", True, (), (1,))]
    engine, messages = asked_with(rule, [PROFILE], both, said="What does Eleina Marsh do?")
    assert "What does Eleina Marsh do?" in [question for question, _most, _least in engine._search.queries], \
        "searched for as it was heard: neither is taken"
    assert ('[You may have heard a name wrongly: for what you heard as "Eleina Marsh" my documents have "Elena Marsh" and '
            '"Elina Marsh". Ask me which I mean.]') in last_of(messages)


def test_names_are_not_looked_for_when_that_is_switched_off(rule, monkeypatch):
    monkeypatch.setattr(rule, "NAMED_PASSAGES", None)
    engine, messages = asked_with(rule, [PROFILE], [HER], [LETTER], [("W. Korda", "Wilhelmina Korda", True)])
    assert engine._search.asked_names == [] and engine.gave == [PROFILE] and "In my documents" not in last_of(messages)


def test_she_can_be_given_the_passages_and_not_told_the_names(rule, monkeypatch):
    monkeypatch.setattr(rule, "NAMES_ARE", None)
    engine, messages = asked_with(rule, [PROFILE], [HER], [LETTER], [("W. Korda", "Wilhelmina Korda", True)])
    assert engine.gave == [PROFILE, LETTER] and "In my documents" not in last_of(messages)

