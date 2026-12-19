"""With the passages she is told which day a date in them is that does not say so itself
(aura/llm/engine.py, DAYS_ARE).

On 18 December, asked by when the accountant wants the bank statements, she said the mail's own
words again ("by Friday of next week"), and "three weeks from today" she counted from the day she
was asked and not from the mail's (tools/simulate/things). The ingest works the days out from the
document (ingest/days.py); here the search is stood in for and says which they are. The engine is
run for real up to the model and the search (the stand-ins of tests/aura/test_llm_engine.py). The
people are made up.

Limit: what the model makes of the note is only shown with the model (tools/simulate/things).

Run:  .venv/bin/python -m pytest tests/aura/test_llm_engine_days.py -q
"""

import ingest_stand_ins                                  # noqa: F401  (aura/ on the path)
from ingest.records import Found                        # noqa: E402
from test_llm_engine import Model, engine_module, engine_with, last_of, rule    # noqa: E402, F401

ASKED = "By when does Noor want the receipts?"
MAIL = Found("mail_receipts.txt", "", "Date: Monday 9 March 2026. Could you send me the receipts by Friday of next week? "
             "The return is due three weeks from today.", 0.8, id=1)
INVOICE = Found("invoice_118.txt", "Invoice 118", "Invoice date: 03/04/2026. Fitted 27/03/2026.", 0.7, id=2)
DAYS = [("mail_receipts.txt", "Friday of next week", "Friday 20 March 2026"),
        ("mail_receipts.txt", "three weeks from today", "Monday 30 March 2026"),
        ("invoice_118.txt", "03/04/2026", "Friday 3 April 2026")]


def asked_with(module, found, days, said=ASKED):
    """She is asked with the search finding `found` and saying `days` of them: the engine and the prompt."""
    engine = engine_with(module, Model(), list(found))
    engine._search.days = list(days)
    assert list(engine.reply(said, [])) == ["It is 750 dollars."]
    [(messages, _settings)] = engine._llm.asked
    return engine, messages


def test_she_is_told_which_day_each_such_date_is_after_the_passages(rule, capsys):
    engine, messages = asked_with(rule, [MAIL, INVOICE], DAYS)
    said = last_of(messages)
    note = ('[Which day each of these is, worked out from the document it stands in: in mail_receipts.txt, "Friday of next week" '
            'is Friday 20 March 2026; in mail_receipts.txt, "three weeks from today" is Monday 30 March 2026; '
            'in invoice_118.txt, "03/04/2026" is Friday 3 April 2026.]')
    assert note in said
    assert said.index(MAIL.text) < said.index(INVOICE.text) < said.index(note) < said.rindex(ASKED), "after them, before the question again"
    assert engine._search.asked_days == [[MAIL, INVOICE]], "asked of the passages she is given, once"
    printed = capsys.readouterr().out
    assert "[llm_engine] She was told which day 3 date(s) in them are\n" in printed
    assert "Friday" not in printed.split("She was told")[1], "a count, and nothing of the document"


def test_with_no_such_date_the_prompt_is_as_it_was(rule, capsys, monkeypatch):
    _engine, with_none = asked_with(rule, [MAIL, INVOICE], [])
    assert "Which day" not in last_of(with_none) and "She was told which day" not in capsys.readouterr().out
    monkeypatch.setattr(rule, "DAYS_ARE", None)
    engine, switched_off = asked_with(rule, [MAIL, INVOICE], DAYS)
    assert switched_off == with_none and engine._search.asked_days == [], "and the search is not asked"


def test_only_the_passages_of_his_documents_are_asked_for_their_days(rule):
    """What she is given beside them (the list of the documents, what he told her) has no days of the ingest's."""
    engine, _messages = asked_with(rule, [MAIL], DAYS[:2], "Which documents do I have, and by when does Noor want the receipts?")
    assert all(passage in (MAIL,) for asked in engine._search.asked_days for passage in asked)


def test_nothing_found_asks_for_no_days(rule):
    engine, messages = asked_with(rule, [], DAYS)
    assert engine._search.asked_days in ([], [[]]) and "Which day" not in last_of(messages)


def test_the_note_is_one_line_in_brackets_and_names_no_document_of_anyones(rule):
    assert rule.DAYS_ARE.startswith("[") and rule.DAYS_ARE.endswith("]") and "\n" not in rule.DAYS_ARE
    assert rule.DAYS_ARE.count("{") == 1 and "{days}" in rule.DAYS_ARE
