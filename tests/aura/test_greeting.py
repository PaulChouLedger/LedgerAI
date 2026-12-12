"""The greeting written when the face comes up.

Stood in for: the model. A line is kept only when it is a hello. The two
the boards wrote are not, and a second refusal leaves the stored welcome
to be used. Nothing here loads a model or speaks.
"""

from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]


class Model:
    def __init__(self, lines):
        self.loaded = True
        self.lines = list(lines)
        self.asked = []

    def chat_direct(self, system, user, max_tokens, temperature):
        self.asked.append((system, user, max_tokens, temperature))
        return self.lines.pop(0)


@pytest.fixture
def greet(monkeypatch):
    monkeypatch.syspath_prepend(str(REPO / "aura"))
    from boot.conversation_engine import write_greeting
    return write_greeting


def test_a_hello_is_kept(greet):
    model = Model(["Hello. I'm here."])
    assert greet(model) == "Hello. I'm here."
    assert model.asked[0][1] == "One greeting."


def test_a_named_person_is_named_in_what_is_asked(greet):
    model = Model(["Hi, Elena."])
    assert greet(model, name="Elena") == "Hi, Elena."
    assert model.asked[0][1] == "This is Elena. One greeting."


def test_the_lines_the_boards_wrote_are_refused_and_a_hello_is_kept(greet, monkeypatch):
    monkeypatch.syspath_prepend(str(REPO / "aura"))
    from boot.conversation_engine import _usable_greeting
    assert not _usable_greeting("You have awakened.")
    assert not _usable_greeting("Sweet, you lit something in me—just perfect.")
    model = Model(["You have awakened.", "Hey. Good to see you."])
    assert greet(model) == "Hey. Good to see you."
    assert len(model.asked) == 2


def test_refused_twice_nothing_is_kept(greet):
    model = Model(["You have awakened.", "Sweet, you lit something in me—just perfect."])
    assert greet(model) is None
    assert len(model.asked) == 2


def test_a_model_that_is_not_ready_writes_nothing(greet):
    assert greet(None) is None
    class NotLoaded:
        loaded = False
    assert greet(NotLoaded()) is None
    class NoChat:
        loaded = True
    assert greet(NoChat()) is None


def test_the_instruction_does_not_ask_for_those_two_words(greet, monkeypatch):
    monkeypatch.syspath_prepend(str(REPO / "aura"))
    from boot import conversation_engine
    text = conversation_engine.GREETING_INSTRUCTION.lower()
    assert "friendly" not in text and "assistant" not in text
    assert "hello, hi, or hey" in text
