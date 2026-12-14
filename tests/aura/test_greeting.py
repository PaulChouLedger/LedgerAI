"""The greeting spoken when the face comes up.

The model is not asked. A line is taken from the list, so it is a hello,
it has no emoji, and it is not the instruction's own words. Nothing here
loads a model.
"""

import re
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
    lines = (greeting.WELCOME_GUEST + greeting.WELCOME_RETURNING + greeting.WELCOME_FIRST_TIME
             + [greeting.WELCOME_ANYWAY, greeting.WELCOME_ANYWAY_BY_NAME])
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
    for name in ("", "friend", "User", "Rafael", "Elena Marsh", LONG_NAME):
        for _ in range(60):
            said = greeting.write_greeting(name=name)
            assert said.split()[0].strip(".,").lower() in ("hello", "hi", "hey"), said
            assert greeting.hands_the_turn_over(said) and not greeting.like_an_assistant(said), said


# --- With a name, the greeting has it (the user, 14 December: "unlocking greeting should always
#     use users name") -----------------------------------------------------------------------------

LONG_NAME = "María José de la Cruz y Fernández de Córdoba"


@pytest.mark.parametrize("name", ["Rafael", "Elena Marsh", "Mary Jane Watson Parker", LONG_NAME, "O'Neil-Smith", "X Æ A-12",
                                  "n" * 60])
def test_with_a_name_every_greeting_has_it(greeting, name):
    """Until then a name of three words made half the lines too long for "a short hello", and the
    line said in their place had no name."""
    for is_first in (False, True):
        said = {greeting.write_greeting(name=name, is_first=is_first) for _ in range(200)}
        assert len(said) >= 5 and all(f", {name}." in line for line in said), said


def test_the_name_is_said_as_it_was_typed_on_one_line(greeting):
    assert greeting.name_to_say("  Elena \n  Marsh ") == "Elena Marsh"
    assert ", Elena Marsh." in greeting.write_greeting(name=" Elena   Marsh ")
    assert ", {curly} name." in greeting.write_greeting(name="{curly} name"), "what is typed is not read as a place to fill"


@pytest.mark.parametrize("name", ["", None, "friend", "User", "   ", "42", "...", "n" * 61])
def test_without_a_name_to_say_the_greeting_has_none(greeting, name):
    """No name was typed, or what the app has is no name: no letter in it, or longer than can be typed."""
    assert greeting.name_to_say(name) == ""
    for _ in range(40):
        assert greeting.write_greeting(name=name) in greeting.WELCOME_GUEST


def test_every_line_for_a_user_she_knows_has_the_name_in_it(greeting):
    for line in greeting.WELCOME_RETURNING + greeting.WELCOME_FIRST_TIME + [greeting.WELCOME_ANYWAY_BY_NAME]:
        assert line.count("{name}") == 1 and line.split()[1] == "{name}.", line
        assert greeting.a_welcome(line.format(name=greeting.A_NAME)), line
    assert "{" not in "".join(greeting.WELCOME_GUEST + [greeting.WELCOME_ANYWAY])
    assert greeting.NAME_CHARS == 60, "the longest name that can be typed (boot/lock.py, device/upload.py)"
    for file in ("aura/boot/lock.py", "aura/device/upload.py"):
        assert re.search(r"^(MAX_USER_)?NAME_CHARS = 60\b", (REPO / file).read_text(), re.M), file


def test_a_line_is_held_to_its_test_by_its_own_words_and_a_line_that_fails_is_not_said(greeting, monkeypatch):
    good = "Hello, {name}. I'm listening."
    monkeypatch.setattr(greeting, "WELCOME_RETURNING", [
        "Hello, {name}.",                                               # gives nobody the turn
        "Hi, {name}. How can I help you today?",                        # an assistant's
        "Welcome back, {name}. What's on your mind?",                   # not a hello
        "Hey, {name}. There is a great deal that we could talk through today, is there not?",   # not short
        "Hello. What's on your mind?",                                  # has no name
        good])
    assert {greeting.write_greeting(name="Rafael") for _ in range(60)} == {good.format(name="Rafael")}
    monkeypatch.setattr(greeting, "WELCOME_RETURNING", ["Hello, {name}."])
    assert greeting.write_greeting(name="Rafael") == "Hello, Rafael. I'm listening.", "when none passes: still by name"
    monkeypatch.setattr(greeting, "WELCOME_GUEST", ["Good morning."])
    assert greeting.write_greeting() == "Hello. I'm listening."


def test_the_next_greeting_is_another(greeting):
    """The welcome of a start and what she says when she is opened after sleep are taken from the
    same lists: he hears one and then the other."""
    for name in ("Rafael", ""):
        said = [greeting.write_greeting(name=name) for _ in range(120)]
        assert all(len(set(said[at:at + 4])) == 4 for at in range(len(said) - 3)), "none of the last three again"


def test_the_model_is_not_asked_and_no_recording_stands_in_for_a_greeting(greeting):
    """The user, 14 December: "No promot or greeting should be hardcoded or pre-recorded"."""
    boot = (REPO / "aura" / "boot" / "orchestrator.py").read_text()
    app = (REPO / "aura" / "aura.py").read_text()
    for source in (boot, app, (REPO / "aura" / "boot" / "lock.py").read_text()):
        assert "voiceline" not in source and "chat_direct" not in source and "boot_prompts" not in source
    assert "speaker.enqueue(write_greeting(name=state.active_user_name))" in app, \
        "a welcome the boot did not make is made by the voice then, from the same lists"
    assert "WELCOME_ANYWAY" not in app and "INTRO_TEXT" not in boot


def test_the_returning_list_is_not_one_sentence_repeated(greeting):
    lines = greeting.WELCOME_RETURNING
    assert len(lines) >= 10 and len(set(lines)) == len(lines)
    assert len({" ".join(line.split()[2:]) for line in lines}) >= 8
    assert sum(line.rstrip().endswith("?") for line in lines) >= 5, "most ask him something"
