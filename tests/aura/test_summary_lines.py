"""What she says of the summary report (aura/boot/conversation_engine.py, the summary lists).

The user, 20 December: "Summary line should behave the same way all spoken lines do. Pocket tts
develops a line based on a change in status. If no new summary is available, regular starting greet
line. If summary is available, then a line stating so". So each kind is a list held to a test, as the
lock's lines and the welcome are, and the store says which is due. Nothing here loads a model.
"""

import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture
def lines(monkeypatch):
    monkeypatch.syspath_prepend(str(REPO / "aura"))
    from boot import conversation_engine
    return conversation_engine


@pytest.fixture
def due(monkeypatch):
    monkeypatch.syspath_prepend(str(REPO / "aura"))
    from boot import summary
    return summary


def test_every_line_passes_its_own_test_and_every_kind_has_four(lines):
    for kind, (pool, passes, spare) in lines.SUMMARY_LINES.items():
        assert len(pool) >= 4 and all(passes(text) for text in pool), kind
        assert passes(spare), f"{kind}: the line said when none passes"
        assert len(set(pool)) == len(pool), kind


def test_nothing_of_his_documents_is_in_a_line_only_his_name_is_put_in(lines):
    """No title, no figure, no file's name, no count: the lines are fixed, and `{name}` is all that is
    put in."""
    for kind, (pool, _, spare) in lines.SUMMARY_LINES.items():
        for text in (*pool, spare):
            assert set(re.findall(r"\{(\w*)\}", text)) <= {"name"}, kind
            shown = text.replace("{name}", "")
            assert not re.search(r"\d|[\"“”:/]|\.(pdf|docx|xlsx|txt|html)\b", shown, re.I), text


def test_the_ready_line_says_where_it_is_read_and_gives_him_the_turn(lines):
    for kind in ("summary_ready", "summary_ready_hello"):
        for text in lines.SUMMARY_LINES[kind][0]:
            assert "summary report" in text and "upload page" in text and "Reports" in text, text
            assert lines.hands_the_turn_over(text.format(name=lines.A_NAME)), text


def test_the_question_ends_with_a_question_and_offers_no_help(lines):
    for kind in ("summary_asks", "summary_asks_hello"):
        for text in lines.SUMMARY_LINES[kind][0]:
            assert text.endswith("?") and "documents" in text and not lines.like_an_assistant(text), text


def test_a_line_that_sounds_like_an_assistant_or_has_a_figure_fails(lines):
    assert not lines.says_a_summary_is_ready("Your summary report of 3 documents is ready on the upload page, "
                                             "under Reports. Go ahead.")
    assert not lines.asks_for_a_new_summary("Your documents have changed since my last summary report. "
                                            "Would you like a new one?")
    assert not lines.says_a_summary_is_ready("Your summary report is ready. Go ahead."), "where it is read"


@pytest.mark.parametrize("name, begins", [("Sam", "Sam."), ("", None), ("User", None)])
def test_the_hello_lines_have_his_name_when_the_app_has_one_and_none_otherwise(lines, name, begins):
    for kind in ("summary_ready_hello", "summary_asks_hello"):
        for _ in range(12):
            said = lines.summary_line(kind, name)
            assert "{" not in said
            first = said.split(". ")[0] + "."
            assert first.endswith(", Sam.") if begins else first in ("Hello.", "Hi.", "Hey."), said


def test_the_next_line_is_another(lines):
    said = [lines.summary_line("summary_ready") for _ in range(3)]
    assert said[0] != said[1] and said[1] != said[2]


@pytest.mark.parametrize("said, answer", [
    ("Yes.", "yes"), ("Yes, please.", "yes"), ("Sure.", "yes"), ("Okay.", "yes"), ("Go ahead.", "yes"),
    ("Do it.", "yes"), ("Yeah, thanks.", "yes"),
    ("No.", "no"), ("No, thank you.", "no"), ("Not now.", "no"), ("Maybe later.", "no"), ("Nope.", "no"),
    ("Okay, not now.", "no"), ("Not tonight, thanks.", "no"), ("Don’t.", "no"), ("Not now, Aura.", "no"),
    ("Thank you.", ""), ("Thanks.", ""), ("Yes no.", ""), ("", ""),
    ("Yes, and what does the lease say?", ""), ("No idea what you mean.", ""), ("Who is the plumber?", ""),
])
def test_his_answer_is_a_short_yes_or_no_and_anything_else_is_a_question(lines, said, answer):
    assert lines.summary_answer(said) == answer


def test_what_is_due_is_read_off_the_store_ready_first_then_the_question(due, tmp_path):
    from llm import digest
    inbox = tmp_path / "input"
    inbox.mkdir()
    (inbox / "lease.pdf").write_text("x")
    store = digest.Digests(digest.folder(tmp_path))
    assert due.summary_due(tmp_path) == ("", "")
    id = store.begin(digest.documents_in(inbox))
    store.update(id, state=digest.READY)
    assert due.summary_due(tmp_path) == ("ready", id)
    (inbox / "insurance.pdf").write_text("y")
    assert due.summary_due(tmp_path) == ("ready", id), "ready first"
    store.said(id)
    assert due.summary_due(tmp_path) == ("asks", "")
    store.asked_aloud(digest.documents_in(inbox))
    assert due.summary_due(tmp_path) == ("", ""), "asked once of the documents as they are"
    assert due.summary_greeting(False, "", tmp_path) == ("", "", {})


def test_a_store_that_cannot_be_read_gives_the_regular_greeting(due, tmp_path):
    (tmp_path / "digests").write_text("not a folder")
    assert due.summary_due(tmp_path) == ("", "")


def test_the_welcome_after_a_start_is_the_summary_line_when_one_is_due_and_is_marked_by_the_conversation():
    boot = (REPO / "aura" / "boot" / "orchestrator.py").read_text()
    app = (REPO / "aura" / "aura.py").read_text()
    assert "summary_greeting(True, name)" in boot and "self._welcome_summary = (event, values)" in boot
    assert "welcome_text = said or write_greeting(name=name)" in boot
    assert 'getattr(orchestrator, "_welcome_summary", ())' in app and "conversation.the_welcome(summary)" in app
    assert "summary_greeting(True, state.active_user_name)" in app, "the welcome made when the boot made none"
