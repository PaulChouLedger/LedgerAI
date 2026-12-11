"""What the app does with each thing the user says (aura/dialog/conversation.py).

The module is run for real. The stand-ins are the speaker and the LLM client,
which only note what they were asked to do.
"""

import importlib
import re
import sys
import threading
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]


class Speaker:
    def __init__(self):
        self.said, self.played, self.interrupted, self.playing = [], [], 0, False

    def enqueue(self, text):
        self.said.append(text)

    def enqueue_wav(self, wav_path):
        self.played.append(wav_path)

    def is_playing(self):
        return self.playing

    def interrupt(self):
        self.interrupted += 1


class LLMClient:
    def __init__(self):
        self.asked, self.aborted, self.answered = [], 0, threading.Event()
        self.replying = False

    def abort(self):
        """As the real one: says whether a reply was being generated."""
        self.aborted += 1
        was_replying, self.replying = self.replying, False
        return was_replying

    def stream_chat(self, text):
        self.asked.append((text, self.aborted))
        self.answered.set()


@pytest.fixture
def app(monkeypatch):
    """A conversation wired to the real bus, with a stand-in speaker and LLM client."""
    monkeypatch.syspath_prepend(str(REPO / "aura"))
    for name in ("dialog.conversation", "core.bus", "core.state"):
        monkeypatch.delitem(sys.modules, name, raising=False)
    module = importlib.import_module("dialog.conversation")
    bus = importlib.import_module("core.bus").bus

    class App:
        speaker, llm, events = Speaker(), LLMClient(), []

        def hears(self, text):
            bus.emit("transcript.ready", text=text)

        def taps_the_dark_screen(self):
            bus.emit("sleep.wake")

        def mute(self, muted):
            bus.emit("mute.toggled", muted=muted)

        def asked_the_llm(self):
            self.llm.answered.wait(0.5)
            return [text for text, _ in self.llm.asked]

    app = App()
    for event in ("shutdown.begin", "sleep.begin", "sleep.wake"):
        bus.on(event, lambda event=event, **kw: app.events.append(event))
    module.Conversation(app.speaker, app.llm)
    app.state = module.state
    app.module = module
    yield app
    bus.clear()


@pytest.mark.parametrize("said", [
    "What is the deductible on my home insurance?",
    "Name the primary colors.",
    "Explain how the boiler's pressure is set and why it drops over the winter months.",
])
def test_a_question_goes_to_the_llm_and_nothing_is_said_while_it_is_answered(app, said):
    """No "Give me a second", no "This is a tough one": the first thing the
    user hears is the answer."""
    app.hears(said)
    assert app.asked_the_llm() == [said]
    assert app.speaker.said == [] and app.speaker.played == [] and app.events == []


def test_a_request_still_being_answered_is_cancelled_before_the_next_one_starts(app):
    app.hears("Tell me about the lease.")
    assert app.asked_the_llm() == ["Tell me about the lease."]
    [(_, aborts_before_asking)] = app.llm.asked
    assert aborts_before_asking == 1


@pytest.mark.parametrize("said, replies, event", [
    ("Aura, shut down.", [], "shutdown.begin"),        # what is said then is said by dialog/shutdown.py
    ("Go to sleep.", ["Going to sleep. Say my name when you need me."], "sleep.begin"),
])
def test_a_voice_command_is_answered_without_the_llm(app, said, replies, event):
    app.hears(said)
    assert app.speaker.said == replies
    assert app.events == [event]
    assert app.asked_the_llm() == []


STOP = ["Stop.", "stop", "Quiet.", "Be quiet.", "Stop it.", "Stop that, please.", "Okay, stop.",
        "Please stop.", "Aura, quiet!", "Stop now.", "Stop talking."]


@pytest.mark.parametrize("said", STOP)
def test_stop_cuts_off_the_answer_being_spoken_and_says_nothing(app, said):
    app.speaker.playing = True
    app.hears(said)
    assert app.speaker.interrupted == 1 and app.llm.aborted == 1
    assert app.speaker.said == [], "the silence is the reply"
    assert app.events == [] and app.asked_the_llm() == []


@pytest.mark.parametrize("said", ["Stop.", "Be quiet."])
def test_stop_cancels_the_answer_still_being_worked_out(app, said):
    """Before the first sentence is spoken. The speaker is emptied as well:
    a sentence the model has finished may be in its queue."""
    app.llm.replying = True
    app.hears(said)
    assert app.llm.aborted == 1 and app.speaker.interrupted == 1
    assert app.speaker.said == [] and app.asked_the_llm() == []


@pytest.mark.parametrize("said", ["Stop.", "Be quiet."])
def test_stop_with_nothing_to_stop_is_acknowledged(app, said):
    app.hears(said)
    assert app.speaker.said == ["Got it, I'll keep quiet."]
    assert app.events == [] and app.asked_the_llm() == []


@pytest.mark.parametrize("said", [
    "What time does the bus stop running?",
    "How do I stop the boiler from leaking?",
    "Is it quiet in the library on Sundays?",
    "Stop the timer.",
    "Stop it from happening again.",
    "A quiet place.",
    "Where is the nearest bus stop?",
    "Why is the house so quiet?",
])
def test_stop_and_quiet_inside_a_sentence_are_not_commands(app, said):
    app.hears(said)
    assert app.asked_the_llm() == [said]
    assert app.speaker.said == [] and app.speaker.interrupted == 0


@pytest.mark.parametrize("said", ["Shut down.", "Turn off.", "Power off.", "Shut down the computer in the office."])
def test_shutting_down_takes_more_than_the_bare_words(app, said):
    """One word stops an answer; switching the device off takes Aura's name
    or a whole phrase."""
    app.hears(said)
    assert app.events == [] and app.speaker.said == []
    assert app.asked_the_llm() == [said]


@pytest.mark.parametrize("said", ["Aura, shut down.", "Please shut down.", "Turn yourself off.", "Power off, Aura."])
def test_shutting_down_by_name_or_whole_phrase(app, said):
    app.hears(said)
    assert app.events == ["shutdown.begin"] and app.asked_the_llm() == []


def test_nothing_is_done_with_what_is_heard_while_muted(app):
    app.mute(True)
    app.hears("Aura, shut down.")
    app.hears("What is on my calendar tomorrow?")
    assert app.asked_the_llm() == [] and app.speaker.said == [] and app.events == []
    assert app.llm.aborted == 0 and app.speaker.played == []


def test_unmuting_brings_the_conversation_back(app):
    app.mute(True)
    app.mute(False)
    app.hears("What is on my calendar tomorrow?")
    assert app.asked_the_llm() == ["What is on my calendar tomorrow?"]


GOING_TO_SLEEP, AWAKE = "Going to sleep. Say my name when you need me.", "Good morning. I'm here."


def test_asleep_what_is_said_to_her_only_wakes_her(app):
    app.hears("Go to sleep.")
    app.hears("What is on my calendar tomorrow?")
    assert app.events == ["sleep.begin", "sleep.wake"]
    assert app.asked_the_llm() == [] and app.speaker.said == [GOING_TO_SLEEP, AWAKE]


def test_asleep_a_command_only_wakes_her_too(app):
    app.hears("Good night.")
    app.hears("Aura, shut down.")
    assert app.events == ["sleep.begin", "sleep.wake"]


def test_a_tap_on_the_dark_screen_wakes_her(app):
    app.hears("Go to sleep.")
    app.taps_the_dark_screen()
    assert app.speaker.said == [GOING_TO_SLEEP, AWAKE]


@pytest.mark.parametrize("woken_by", ["a tap", "a word"])
def test_once_awake_she_answers_again_and_is_not_woken_twice(app, woken_by):
    app.hears("Go to sleep.")
    if woken_by == "a tap":
        app.taps_the_dark_screen()
    else:
        app.hears("Hello?")
    app.taps_the_dark_screen()
    app.hears("What is on my calendar tomorrow?")
    assert app.speaker.said == [GOING_TO_SLEEP, AWAKE]
    assert app.asked_the_llm() == ["What is on my calendar tomorrow?"]


def test_awake_she_says_nothing_to_being_woken(app):
    app.taps_the_dark_screen()
    assert app.speaker.said == []


def test_a_new_question_cuts_off_the_answer_being_spoken(app):
    app.speaker.playing = True
    app.hears("Actually, what about the lease?")
    assert app.speaker.interrupted == 1 and app.llm.aborted == 1
    assert app.asked_the_llm() == ["Actually, what about the lease?"]


@pytest.mark.parametrize("said", ["Yeah.", "Mm-hmm.", "Okay"])
def test_a_word_of_agreement_does_not_cut_off_the_answer_being_spoken(app, said):
    """Nor the rest of it, which the LLM is still writing."""
    app.speaker.playing = True
    app.hears(said)
    assert app.speaker.interrupted == 0 and app.llm.aborted == 0
    assert app.asked_the_llm() == [] and app.speaker.said == []


def test_a_word_of_agreement_in_silence_is_answered(app):
    app.hears("Okay")
    assert app.asked_the_llm() == ["Okay"]


def test_an_empty_transcript_does_nothing(app):
    app.hears("")
    assert app.asked_the_llm() == [] and app.llm.aborted == 0 and app.speaker.said == []


def test_talking_keeps_the_window_without_the_wake_word_open(app, monkeypatch):
    """Only once something has opened it (the household service, when switched on)."""
    now = app.module.time.time()
    app.hears("Hello.")
    assert app.state.conversation_mode_until < now, "a question does not open the window by itself"
    app.state.conversation_mode_until = now + 5
    app.hears("And tomorrow?")
    assert app.state.conversation_mode_until >= now + app.module.HOUSEHOLD_CONVERSATION_MODE_S


def test_the_app_starts_the_conversation_and_has_no_copy_of_its_own():
    source = (REPO / "aura" / "aura.py").read_text()
    assert "Conversation(speaker, llm_client)\n" in source and "Shutdown(speaker)\n" in source
    assert "detect_intent" not in source and '"transcript.ready"' not in source
    assert ".enqueue(" not in source[source.index("Graceful shutdown"):], "what is said at a shutdown or on waking is said in dialog/"


def test_the_app_powers_the_board_off_when_the_count_is_over_and_only_then():
    source = (REPO / "aura" / "aura.py").read_text()
    assert source.count("poweroff") == 1 and source.count('"shutdown.execute"') == 1
    handler = source[source.index("def _on_shutdown_execute"):source.index('bus.on("shutdown.execute", _on_shutdown_execute)')]
    assert '["sudo", "systemctl", "poweroff"]' in handler


def test_the_screen_the_app_shows_today_draws_the_count_and_does_not_keep_it():
    """dialog/shutdown.py counts the seconds. A second count on the screen
    would say every second twice and switch the board off without the goodbye."""
    overlay = (REPO / "aura" / "gui" / "shutdown_overlay.py").read_text()
    assert set(re.findall(r'bus\.emit\("([a-z.]+)"', overlay)) == {"shutdown.abort"}
    assert set(re.findall(r'bus\.on\("([a-z.]+)"', overlay)) == {"shutdown.begin", "shutdown.abort"}


def test_the_screen_the_app_shows_today_goes_dark_when_she_sleeps_and_a_tap_on_it_wakes_her():
    """The conversation keeps whether she is asleep; the app has the window follow it."""
    app = (REPO / "aura" / "aura.py").read_text()
    assert 'bus.on("sleep.begin", lambda **_kw: window.enter_sleep())' in app
    assert 'bus.on("sleep.wake", lambda **_kw: window.exit_sleep())' in app
    window = (REPO / "aura" / "gui" / "window.py").read_text()
    assert "def enter_sleep(self)" in window and "def exit_sleep(self)" in window
    assert re.search(r'if self\._sleeping:\n +bus\.emit\("sleep\.wake"\)', window), "a tap while it is dark"
