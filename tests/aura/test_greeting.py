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


# --- It is the user's turn (the user, 14 December: she "said hello rafael but nothing after that
#     despite ring pulsating"; "Her greeting should make clear it's my turn, in a line that fits an
#     advisor rather than an assistant") ---------------------------------------------------------

def every_line(greeting, name="Rafael"):
    lines = greeting.WELCOME_GUEST + greeting.WELCOME_RETURNING + greeting.WELCOME_FIRST_TIME + [greeting.WELCOME_ANYWAY]
    return [line.format(name=name) for line in lines]


def test_every_greeting_ends_by_giving_the_user_the_turn(greeting):
    for said in every_line(greeting):
        last = said.split(". ")[-1]
        assert last.endswith("?") or "listening" in last or "Go ahead" in last, said
        assert greeting.hands_the_turn_over(said), said


def test_a_hello_and_no_more_does_not_give_the_turn(greeting):
    """What the user heard on the Orin NX, and the lines of that kind that were in the lists."""
    for said in ("Hello, Rafael.", "Hi, Rafael. Good to see you.", "Hello. I'm Aura.", "Hi. Good to see you.",
                 "Hello. I'm here.", "Hi, Rafael. I'm Aura. Glad you're here.", ""):
        assert not greeting.hands_the_turn_over(said), said
    for said in ("Hello, Rafael. What's on your mind?", "Hi. I'm listening.", "Hey, Rafael. Go ahead, I'm listening.",
                 "Hello. Good to see you. Go ahead."):
        assert greeting.hands_the_turn_over(said), said


def test_no_greeting_speaks_like_an_assistant(greeting):
    """She is an advisor (the user's word); the model's instructions forbid her the same."""
    for said in every_line(greeting):
        assert not greeting.like_an_assistant(said), said
    for said in ("Hello. What can I do for you?", "Hi. Tell me what you need.", "Hey. Ask me anything.",
                 "Hello. How can I assist you?", "Hi. What would you like to know?", "Hi. Ready when you are.",
                 "Hello. How can I help?"):
        assert greeting.like_an_assistant(said), said
    instructions = (REPO / "aura" / "llm" / "engine.py").read_text()
    assert 'no "How can I assist you?"' in instructions, "the instructions forbid it for what the model writes"


def test_the_greeting_that_is_said_gives_the_turn_whatever_the_name(greeting):
    for name in ("", "friend", "User", "Rafael", "Elena Marsh", "María José de la Cruz y Fernández de Córdoba"):
        for _ in range(60):
            said = greeting.write_greeting(name=name)
            assert greeting.plain_hello(said) and greeting.hands_the_turn_over(said), said
            assert not greeting.like_an_assistant(said), said
    long_name = "María José de la Cruz y Fernández de Córdoba"
    assert greeting.write_greeting(name=long_name) == greeting.WELCOME_ANYWAY == "Hello. I'm listening.", \
        "a name too long for a short hello: she still says that she listens"


def test_the_returning_list_is_not_one_sentence_repeated(greeting):
    lines = greeting.WELCOME_RETURNING
    assert len(lines) >= 10 and len(set(lines)) == len(lines)
    assert len({" ".join(line.split()[2:]) for line in lines}) >= 8
    assert sum(line.rstrip().endswith("?") for line in lines) >= 5, "most ask him something"
