"""The greeting spoken when the face comes up.

The model is not asked. A line is taken from the list, so it is a hello,
it has no emoji, and it is not the instruction's own words. Nothing here
loads a model.
"""

from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]


class Model:
    def __init__(self):
        self.loaded = True
        self.asked = []

    def chat_direct(self, *given):
        self.asked.append(given)
        return "You have awakened."


@pytest.fixture
def greeting(monkeypatch):
    monkeypatch.syspath_prepend(str(REPO / "aura"))
    from boot import conversation_engine
    return conversation_engine


def test_the_model_is_not_asked_and_the_line_is_from_the_list(greeting):
    model = Model()
    line = greeting.write_greeting(model)
    assert model.asked == []
    assert line in greeting.WELCOME_GUEST


def test_a_named_person_is_greeted_from_the_returning_list(greeting):
    line = greeting.write_greeting(name="Elena")
    assert any(line == item.format(name="Elena") for item in greeting.WELCOME_RETURNING)


def test_the_guest_list_is_not_one_sentence_repeated(greeting):
    assert len(greeting.WELCOME_GUEST) >= 12
    assert len(set(greeting.WELCOME_GUEST)) == len(greeting.WELCOME_GUEST)
    rest = {" ".join(line.split()[1:]) for line in greeting.WELCOME_GUEST}
    assert len(rest) >= 8


def test_every_line_is_a_short_hello(greeting):
    lines = greeting.WELCOME_GUEST + greeting.WELCOME_RETURNING + greeting.WELCOME_FIRST_TIME
    text = "\n".join(lines)
    for banned in ("percolating", "Throw something", "Don't be shy", "I missed you",
                   "AuraVision", "the play", "the move", "You have awakened"):
        assert banned not in text
    for line in lines:
        said = line.format(name="Elena")
        assert greeting.plain_hello(said), said
        assert said.split()[0].strip(".,!").lower() in ("hello", "hi", "hey")


def test_a_model_that_is_not_ready_still_has_a_greeting(greeting):
    assert greeting.write_greeting(None) in greeting.WELCOME_GUEST
