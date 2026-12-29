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
    """Notes what it is asked. Given the bus (`app.speaker_speaks()`), it also says there what the
    real one says: "tts.started" when it is given something with nothing to say, and "tts.finished"
    when the test has it finish or it is stopped."""

    def __init__(self):
        self.said, self.played, self.interrupted, self.playing = [], [], 0, False
        self.bus = None

    def enqueue(self, text):
        self.said.append(text)
        if self.bus and not self.playing:
            self.playing = True
            self.bus.emit("tts.started")

    def enqueue_wav(self, wav_path):
        self.played.append(wav_path)

    def is_playing(self):
        return self.playing

    def interrupt(self):
        self.interrupted += 1
        self.finishes()

    def finishes(self):
        """All it was given has been said."""
        if self.bus and self.playing:
            self.playing = False
            self.bus.emit("tts.finished")


class LLMClient:
    def __init__(self):
        self.asked, self.aborted, self.answered = [], 0, threading.Event()
        self.replying = False
        self.writes = None          # what happens while it writes a reply, if a test says
        self.forgotten, self.waiting = [], []

    def abort(self):
        """As the real one: says whether a reply was being generated."""
        self.aborted += 1
        was_replying, self.replying = self.replying, False
        return was_replying

    def forgot(self, what):
        """As the real one: what he said of it in this conversation and was not kept yet."""
        self.forgotten.append(what)
        return list(self.waiting)

    def stream_chat(self, text):
        """As the real one: says whether anything of an answer was given to the speaker, when the test says
        (`writes` returns it); the tests from before the phrase say nothing, and it is taken that there was."""
        self.asked.append((text, self.aborted))
        answered = self.writes(text) if self.writes else None
        self.answered.set()
        return answered


@pytest.fixture
def app(monkeypatch, tmp_path):
    """A conversation wired to the real bus, with a stand-in speaker and LLM client. Its clock
    goes on when the test says so, and it looks whether she has been left alone when the test does:
    the thread that looks every second is there and waits an hour."""
    monkeypatch.syspath_prepend(str(REPO / "aura"))
    for name in ("dialog.conversation", "core.bus", "core.state"):
        monkeypatch.delitem(sys.modules, name, raising=False)
    module = importlib.import_module("dialog.conversation")
    bus = importlib.import_module("core.bus").bus
    # What the user told her of himself (llm/told.py): nothing, in a folder of the test's own.
    monkeypatch.setattr(module, "told", type(module.told)(tmp_path / "told"))

    class Clock:
        now = 5_000.0
        monotonic = staticmethod(lambda: Clock.now)

        @staticmethod
        def time():
            # The network sets that clock, by minutes after a power cut, at any moment.
            raise AssertionError("the conversation measured a wait with the clock that can be set while it waits")

    class App:
        speaker, llm, events = Speaker(), LLMClient(), []

        def hears(self, text):
            bus.emit("transcript.ready", text=text)

        def says(self, event, **values):
            """Another part of the app says this on the bus."""
            bus.emit(event, **values)

        def hears_the_wake_phrase(self):
            bus.emit("listener.wake")

        def taps_the_dark_screen(self):
            bus.emit("sleep.wake")

        def mute(self, muted):
            bus.emit("mute.toggled", muted=muted)

        def asked_the_llm(self):
            self.llm.answered.wait(0.5)
            return [text for text, _ in self.llm.asked]

        def minutes_pass(self, minutes):
            """And then it is looked at whether she has been left alone."""
            Clock.now += minutes * 60
            self.conversation._look()
            return self

        def asleep(self):
            return self.events.count("sleep.begin") > self.events.count("sleep.wake")

        # For what follows an answer: the speaker says on the bus when it speaks, the LLM client
        # gives the speaker a sentence, and the clock goes on while she says it.
        listens_on = []         # each time the listener was told to listen on: `since`, counted from the test's start

        def speaker_speaks(self):
            self.speaker.bus = bus
            self.llm.writes = lambda text: self.speaker.enqueue("An answer to: " + text)
            return self

        def answer_is_written(self):
            """The LLM client has returned, and what the conversation does then is done."""
            for thread in threading.enumerate():
                if thread.name == "llm-stream":
                    thread.join(2)

        def seconds_pass(self, seconds):
            Clock.now += seconds

        def she_has_said_it(self, after=2.0):
            self.seconds_pass(after)
            self.speaker.finishes()
            return round(Clock.now - 5_000.0, 3)

    app = App()
    for event in ("shutdown.begin", "sleep.begin", "sleep.wake"):
        bus.on(event, lambda event=event, **kw: app.events.append(event))
    bus.on("follow_up.open", lambda since, **kw: app.listens_on.append(round(since - 5_000.0, 3)))
    app.mutes = []          # each time the microphone was muted or put on again, whoever said it
    bus.on("mute.toggled", lambda muted=False, **kw: app.mutes.append(muted))
    monkeypatch.setattr(module, "time", Clock)
    monkeypatch.setattr(module, "LOOKS_EVERY_S", 3600.0)
    app.data_dir = tmp_path / "data"       # the summary reports (llm/digest.py): none, unless a test writes one
    app.conversation = module.Conversation(app.speaker, app.llm, data_dir=app.data_dir)
    app.conversation.greets_with_the_summary(importlib.import_module("boot.summary"))
    app.state = module.state
    app.module = module
    yield app
    app.conversation.stop()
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


GOING_TO_SLEEP, AWAKE = "Going to sleep. Say my name when you need me.", "I'm here. Go ahead."


def test_the_wake_phrase_alone_wakes_her_at_the_moment_it_is_heard(app):
    """Not when a transcript comes, a second or two later, and not only when words follow the phrase."""
    app.hears("Go to sleep.")
    app.hears_the_wake_phrase()
    assert app.events == ["sleep.begin", "sleep.wake"]
    assert app.asked_the_llm() == [] and app.speaker.said == [GOING_TO_SLEEP, AWAKE]


def test_a_tap_on_the_dark_screen_wakes_her(app):
    app.hears("Go to sleep.")
    app.taps_the_dark_screen()
    assert app.speaker.said == [GOING_TO_SLEEP, AWAKE]


def test_she_greets_in_a_few_words_that_are_right_at_any_hour_and_give_the_user_the_turn(app):
    """The Orin NX, 14 December: she said "Hello. I'm here." and listened for five seconds, and the user
    waited for her to go on. Like the welcome after a start it says that it is his turn, and offers no
    help. The simulation's `commands` looks for "I'm here" in it."""
    assert app.module.AWAKE == AWAKE and len(AWAKE.split()) <= 4
    assert not re.search(r"morning|afternoon|evening|night|day", AWAKE, re.I)
    assert AWAKE.endswith("Go ahead.") and "I'm here" in AWAKE
    assert not re.search(r"help|assist|need|anything|can I do|would you like", AWAKE, re.I)


def test_awake_the_wake_phrase_is_only_the_wake_phrase(app):
    app.hears_the_wake_phrase()
    assert app.events == [] and app.speaker.said == []


@pytest.mark.parametrize("said", ["What is on my calendar tomorrow?", "Aura, shut down."])
def test_with_the_wake_word_switched_off_what_is_said_to_her_asleep_only_wakes_her(app, said):
    """There is no phrase to wake her with then, and every transcript reaches her. With the wake word
    on, the phrase has woken her before there is a transcript."""
    app.hears("Good night.")
    app.hears(said)
    assert app.events == ["sleep.begin", "sleep.wake"]
    assert app.asked_the_llm() == [] and app.speaker.said == [GOING_TO_SLEEP, AWAKE]


@pytest.mark.parametrize("woken_by", ["a tap", "the wake phrase"])
def test_once_awake_she_answers_again_and_is_not_woken_twice(app, woken_by):
    app.hears("Go to sleep.")
    if woken_by == "a tap":
        app.taps_the_dark_screen()
    else:
        app.hears_the_wake_phrase()
    app.taps_the_dark_screen()
    app.hears_the_wake_phrase()
    app.hears("What is on my calendar tomorrow?")
    assert app.speaker.said == [GOING_TO_SLEEP, AWAKE]
    assert app.asked_the_llm() == ["What is on my calendar tomorrow?"]


# ── Asleep by herself ─────────────────────────────────────────────────────────

def test_left_alone_for_fifteen_minutes_she_goes_to_sleep_and_says_nothing(app):
    """Nobody is there: a voice in an empty room at night would be a fault. The screen is told what it
    is told when she is sent to sleep."""
    assert app.module.asleep_after_s() == 15 * 60, "a new device's"
    assert app.minutes_pass(14.9).events == []
    assert app.minutes_pass(0.1).events == ["sleep.begin"]
    assert app.minutes_pass(60).events == ["sleep.begin"], "once"
    assert app.speaker.said == [] and app.speaker.played == [] and app.asked_the_llm() == []


def test_she_is_left_alone_for_as_long_as_the_security_page_says_and_a_change_holds_at_once(app, monkeypatch):
    """The Security page keeps it (state.asleep_after_min); she is not started again for it."""
    monkeypatch.setattr(app.state, "_save", lambda: None)       # (the test's state is not kept in the tree's data/)
    app.state.asleep_after_min = 5
    assert app.minutes_pass(4.9).events == []
    assert app.minutes_pass(0.1).events == ["sleep.begin"]
    app.taps_the_dark_screen()
    app.state.asleep_after_min = 30         # changed while she is awake: from the next look
    assert app.minutes_pass(29.9).events == ["sleep.begin", "sleep.wake"]
    assert app.minutes_pass(0.1).events == ["sleep.begin", "sleep.wake", "sleep.begin"]
    app.taps_the_dark_screen()
    app.state.asleep_after_min = 60
    app.minutes_pass(45)
    app.state.asleep_after_min = 15         # shortened after longer than that: at the next look
    assert app.minutes_pass(1 / 60).events[-1] == "sleep.begin"


SOMEBODY_IS_THERE = [
    ("listener.wake", {}),                              # the wake phrase, whatever follows it
    ("transcript.ready", {"text": "What time is it?"}),
    ("llm.finished", {}), ("tts.finished", {}),         # she has answered
    ("screen.touched", {}),                             # a finger on the screen
    ("shutdown.called_off", {}), ("report.cancel", {}),
]


@pytest.mark.parametrize("event, values", SOMEBODY_IS_THERE)
def test_the_fifteen_minutes_begin_again_when_somebody_is_there(app, event, values):
    app.minutes_pass(14)
    app.says(event, **values)
    assert not app.minutes_pass(14).asleep()
    assert app.minutes_pass(1).asleep()


@pytest.mark.parametrize("event, values", [
    ("files.listed", {"documents": []}),                # a document arrived
    ("update.ready", {"commit": "0123abcd"}),           # the pucks' own update
    ("report.sent", {}), ("report.saved", {}),          # a report on its way to Telegram
    ("wifi.joined", {"name": "Home"}),
    ("mic.level", {"rms": 0.2}), ("listener.vad", {"active": True}),    # a noise in the room
])
def test_what_nobody_need_be_there_for_does_not_keep_her_awake(app, event, values):
    app.minutes_pass(14)
    app.says(event, **values)
    assert app.minutes_pass(1).asleep()


@pytest.mark.parametrize("begins, ends", [
    ("llm.started", "llm.finished"),                    # an answer is being worked out
    ("shutdown.begin", "shutdown.called_off"),          # the ten seconds of a shutdown
    ("restart.begin", "shutdown.called_off"),           # and of a restart, which the same tap calls off
    ("report.arm", "report.heard"), ("report.arm", "report.missed"), ("report.arm", "report.cancel"),
])
def test_she_does_not_fall_asleep_in_the_middle_of_something(app, begins, ends):
    """However long it lasts. The fifteen minutes begin when it is over."""
    app.minutes_pass(14)
    app.says(begins)
    assert not app.minutes_pass(40).asleep()
    app.says(ends)
    assert not app.minutes_pass(14).asleep()
    assert app.minutes_pass(1).asleep()


def test_she_does_not_fall_asleep_while_she_speaks(app):
    app.says("tts.started")
    app.speaker.playing = True
    assert not app.minutes_pass(40).asleep()
    app.speaker.playing = False
    app.says("tts.finished")
    assert not app.minutes_pass(14).asleep()
    assert app.minutes_pass(1).asleep()


def test_muted_she_still_goes_dark_and_a_tap_wakes_her(app):
    app.mute(True)
    assert app.minutes_pass(15).asleep()
    app.taps_the_dark_screen()
    assert app.events == ["sleep.begin", "sleep.wake"]


def test_woken_she_is_no_longer_muted_and_her_greeting_is_said_and_what_follows_listened_to(app, capsys):
    """The user, 14 December: "aura fell asleep while muted, mute should disable once woken up", and
    asked whether that holds for a device that is not locked: "Yes, waking always ends the mute".
    Until then she was awake at the tap, said no greeting (the speaker says nothing while muted) and
    heard nothing until the control was tapped."""
    app.mute(True)
    assert app.minutes_pass(15).asleep()
    assert app.mutes == [True], "not as she falls asleep: the microphone does not come on by itself"
    muted_as_she_greeted, enqueue = [], app.speaker.enqueue
    app.speaker.enqueue = lambda text: (muted_as_she_greeted.append(app.mutes[-1]), enqueue(text))
    app.speaker_speaks().taps_the_dark_screen()
    assert app.mutes == [True, False] and app.speaker.said == [AWAKE]
    assert muted_as_she_greeted == [False], "the speaker is told before it is given the greeting"
    assert "[conversation] The microphone was muted: it is on again, now that she is woken\n" in capsys.readouterr().out
    assert app.listens_on == [app.she_has_said_it()], "and a reply to the greeting needs no wake phrase"
    app.hears("Who is the plumber?")
    assert app.asked_the_llm() == ["Who is the plumber?"]


def test_awake_her_mute_is_the_users(app):
    """What wakes her ends the mute only when it wakes her: awake, the screen is tapped all the time."""
    app.mute(True)
    app.taps_the_dark_screen()
    app.hears_the_wake_phrase()
    app.says("screen.touched")
    assert app.mutes == [True] and app.speaker.said == []


def test_woken_when_she_was_not_muted_nothing_is_said_of_the_mute(app):
    assert app.minutes_pass(15).asleep()
    app.taps_the_dark_screen()
    assert app.mutes == [] and app.speaker.said == [AWAKE]


def test_locked_it_is_the_lock_that_ends_the_mute_and_it_is_ended_once(app):
    """Locked, a tap does not wake her: the lock's page comes up, and the lock ends the mute there
    (boot/lock.py), so that her owner's voice can open her. Opened, she is woken and greets."""
    app.says("lock.state", locked=True)
    app.mute(True)
    assert app.minutes_pass(15).asleep()
    app.taps_the_dark_screen()
    assert app.mutes == [True] and app.speaker.said == [], "she sleeps on, and the mute is not hers to end"
    app.mute(False)                                 # the lock, at the sign of somebody
    app.says("lock.state", locked=False)
    app.says("lock.opened", greeting="Welcome back, Elena.")
    assert app.mutes == [True, False], "once"
    assert app.speaker.said == ["Welcome back, Elena."] and not app.asleep()


def test_opened_while_still_muted_she_is_woken_without_it(app):
    """A mute that came while the lock's page was up, and no sign of somebody after it: the passcode
    opens her, and waking ends the mute as at any waking."""
    app.says("lock.state", locked=True)
    assert app.minutes_pass(15).asleep()
    app.mute(True)
    app.says("lock.state", locked=False)
    app.says("lock.opened", greeting="Welcome back, Elena.")
    assert app.mutes == [True, False] and app.speaker.said == ["Welcome back, Elena."]


@pytest.mark.parametrize("woken_by", ["a tap", "the wake phrase"])
def test_asleep_by_herself_she_is_woken_as_when_she_was_told_to_sleep_and_the_minutes_begin_again(app, woken_by):
    app.minutes_pass(600)
    app.taps_the_dark_screen() if woken_by == "a tap" else app.hears_the_wake_phrase()
    assert app.events == ["sleep.begin", "sleep.wake"] and app.speaker.said == [AWAKE]
    assert not app.minutes_pass(14).asleep(), "not at once again, for the ten hours she slept"
    assert app.minutes_pass(1).events == ["sleep.begin", "sleep.wake", "sleep.begin"]


def test_told_to_sleep_she_is_not_put_to_sleep_again_by_the_minutes(app):
    app.hears("Go to sleep.")
    assert app.minutes_pass(60).events == ["sleep.begin"]


def test_it_is_looked_at_every_second_whether_she_has_been_left_alone(monkeypatch):
    """On a thread of the conversation's own, which ends when it is stopped."""
    monkeypatch.syspath_prepend(str(REPO / "aura"))
    for name in ("dialog.conversation", "core.bus", "core.state"):
        monkeypatch.delitem(sys.modules, name, raising=False)
    module = importlib.import_module("dialog.conversation")
    bus = importlib.import_module("core.bus").bus
    assert module.LOOKS_EVERY_S == 1.0
    monkeypatch.setattr(module, "LOOKS_EVERY_S", 0.01)
    monkeypatch.setattr(module, "asleep_after_s", lambda: 0.05)
    asleep = threading.Event()
    bus.on("sleep.begin", lambda **_: asleep.set())
    conversation = module.Conversation(Speaker(), LLMClient())
    try:
        assert asleep.wait(5)
    finally:
        conversation.stop()
        bus.clear()
    looking = [thread for thread in threading.enumerate() if thread.name == "asleep-after"]
    for thread in looking:
        thread.join(1)
    assert not any(thread.is_alive() for thread in looking)


# ── After an answer and after her greeting the user may go on without the wake phrase ───────────────

def test_when_an_answer_has_been_said_to_its_end_the_listener_is_told_to_listen_on(app):
    """Once, with the moment her last sound ended: the listener counts its five seconds from there."""
    app.speaker_speaks().hears("Who is the plumber?")
    app.answer_is_written()
    assert app.listens_on == [], "she is still saying it"
    ended = app.she_has_said_it()
    assert app.listens_on == [ended]
    app.seconds_pass(3)
    app.says("tts.started"), app.says("tts.finished")       # something else is said later: not an answer
    assert app.listens_on == [ended]


def test_a_pause_between_two_sentences_of_an_answer_is_not_its_end(app):
    """The speaker says "tts.finished" whenever it has nothing more to say, and the model may be slower
    than the voice. The listener is told when the answer is all written and all said."""
    def writes(text):
        app.speaker.enqueue("Its first sentence.")
        app.she_has_said_it()
        assert app.listens_on == []
        app.seconds_pass(1)
        app.speaker.enqueue("Its second.")

    app.speaker_speaks().llm.writes = writes
    app.hears("Tell me about the lease.")
    app.answer_is_written()
    assert app.listens_on == []
    assert app.listens_on == [app.she_has_said_it()]


def test_an_answer_the_voice_was_done_with_before_the_model_was_is_counted_from_her_last_sound(app):
    """The model writes on after its last whole sentence (a reply cut at the token limit): the five
    seconds are not begun anew when it stops."""
    ended = []

    def writes(text):
        app.speaker.enqueue("All of it.")
        ended.append(app.she_has_said_it())
        app.seconds_pass(1.5)

    app.speaker_speaks().llm.writes = writes
    app.hears("Tell me about the lease.")
    app.answer_is_written()
    assert app.listens_on == ended


def test_the_silence_between_the_phrase_and_a_late_answer_is_not_listened_in(app):
    """A question that is given passages has a phrase said while the model reads them ("Let me check the
    lease."). When the phrase is over and the answer is not there yet, the speaker has nothing to say: that
    is not the end of an answer, and what the user says then still wants the wake phrase."""
    def writes(text):
        app.speaker.enqueue("Let me check the lease.")      # the phrase, as the speaker is given it
        app.she_has_said_it()
        app.seconds_pass(2.7)                               # the model is still reading
        assert app.listens_on == []
        app.speaker.enqueue("Mara Voss signed it.")
        return True

    app.speaker_speaks().llm.writes = writes
    app.hears("Who signed the lease?")
    app.answer_is_written()
    assert app.listens_on == [], "she is still saying the answer"
    assert app.listens_on == [app.she_has_said_it()], "from the answer's end, not the phrase's"


def test_a_phrase_that_no_answer_followed_is_not_followed_by_listening(app):
    """The reply broke down after the phrase was said: there is nothing to reply to."""
    def writes(text):
        app.speaker.enqueue("Let me check the lease.")
        app.she_has_said_it()
        return False

    app.speaker_speaks().llm.writes = writes
    app.hears("Who signed the lease?")
    app.answer_is_written()
    assert app.listens_on == []


@pytest.mark.parametrize("woken_by", ["a tap", "the wake phrase"])
def test_after_her_greeting_she_listens_for_what_the_user_wants(app, woken_by):
    app.speaker_speaks().hears("Go to sleep.")
    app.she_has_said_it()
    assert app.listens_on == [], '"Going to sleep." is not to be replied to'
    app.taps_the_dark_screen() if woken_by == "a tap" else app.hears_the_wake_phrase()
    assert app.speaker.said[-1] == AWAKE and app.listens_on == []
    assert app.listens_on == [app.she_has_said_it()]


def test_woken_while_she_was_still_saying_that_she_goes_to_sleep_she_listens_after_the_greeting(app):
    """A tap at once: the greeting is said after what she was saying, and begins no new speech."""
    app.speaker_speaks().hears("Go to sleep.")
    app.taps_the_dark_screen()
    assert app.speaker.said == [GOING_TO_SLEEP, AWAKE]
    assert app.listens_on == [app.she_has_said_it()]


@pytest.mark.parametrize("said, reply", [
    ("Go to sleep.", GOING_TO_SLEEP),
    ("Stop.", "Got it, I'll keep quiet."),
])
def test_the_reply_to_a_command_is_not_followed_by_listening(app, said, reply):
    app.speaker_speaks().hears(said)
    assert app.speaker.said == [reply]
    app.she_has_said_it()
    assert app.listens_on == []


def test_what_she_says_at_a_shutdown_is_not_followed_by_listening(app):
    """Told to by voice, or from the settings while she was answering: neither the answer that was being
    said nor "Shutting down in ten seconds." nor "Shutdown cancelled." is to be replied to."""
    app.speaker_speaks().hears("Who is the plumber?")
    app.answer_is_written()
    app.says("shutdown.begin")                      # from the screen; dialog/shutdown.py then speaks
    app.speaker.enqueue("Shutting down in ten seconds. Tap the screen to cancel.")
    app.she_has_said_it()
    app.says("shutdown.called_off")
    app.speaker.enqueue("Shutdown cancelled.")
    app.she_has_said_it()
    assert app.listens_on == []
    app.hears("Turn yourself off.")
    app.speaker.enqueue("Shutting down in ten seconds. Tap the screen to cancel.")
    app.she_has_said_it()
    assert app.listens_on == []


def test_what_she_says_at_a_restart_is_not_followed_by_listening(app):
    app.speaker_speaks().hears("Who is the plumber?")
    app.answer_is_written()
    app.says("restart.begin")                       # from the screen; dialog/shutdown.py then speaks
    app.speaker.enqueue("Restarting in ten seconds. Tap the screen to cancel.")
    app.she_has_said_it()
    app.says("shutdown.called_off")
    app.speaker.enqueue("Restart cancelled.")
    app.she_has_said_it()
    assert app.listens_on == []


def test_the_report_page_opened_while_she_answers_is_not_followed_by_listening(app):
    app.speaker_speaks().hears("Who is the plumber?")
    app.answer_is_written()
    app.says("report.arm")
    app.she_has_said_it()
    assert app.listens_on == []


def test_what_is_said_with_nothing_asked_is_not_followed_by_listening(app):
    """The line while she is still starting, and anything else nobody marked:
    she is not waiting for a reply."""
    app.speaker_speaks().speaker.enqueue("Welcome back.")
    app.she_has_said_it()
    assert app.listens_on == []


def test_after_the_boot_welcome_she_listens(app):
    """The welcome that ends the boot is a greeting. The five seconds begin
    when it has been said, and not when it is given to the speaker."""
    app.speaker_speaks()
    app.speaker.enqueue("Hello. I'm Aura.")
    app.conversation.the_welcome()
    assert app.listens_on == []
    assert app.listens_on == [app.she_has_said_it()]


def test_a_welcome_already_said_is_still_listened_after(app):
    """Counted from her last sound, even if that sound ended as she was marked."""
    app.speaker_speaks()
    app.speaker.enqueue("Hello. I'm Aura.")
    ended = app.she_has_said_it()
    app.conversation.the_welcome()
    assert app.listens_on == [ended]


def test_a_welcome_the_speaker_did_not_take_opens_nothing(app):
    app.speaker_speaks()
    app.conversation.the_welcome()
    assert app.listens_on == []


# ── Told to forget something he told her of himself (llm/told.py) ───────────

def told_a_few_things(app):
    told = app.module.told
    told.add("I get up at six every day.", "The user gets up at six every day.", "work", False, ["wake", "morning"])
    told.add("I don't like fish.", "The user does not like fish.", "likes", False, ["food", "seafood"])
    told.add("My plumber is called Dev Okafor.", "The user's plumber is called Dev Okafor.", "people", False, ["pipes"])
    return told


@pytest.mark.parametrize("said, forgotten", [
    ("Forget that I don't like fish.", "I don't like fish."),
    ("Aura, forget that I get up at six.", "I get up at six every day."),
    ("Please forget what I told you about my plumber.", "My plumber is called Dev Okafor."),
    ("Don't remember that I get up at six.", "I get up at six every day."),
])
def test_told_to_forget_something_she_forgets_the_nearest_thing_and_says_which_in_his_words(app, said, forgotten, capsys):
    """She says which, so that a wrong one is heard. The model is not asked."""
    told = told_a_few_things(app)
    app.hears(said)
    assert app.speaker.said == [f'I have forgotten this. You had told me: "{forgotten}"']
    assert [thing.said for thing in told.things()] == [thing for thing in (
        "I get up at six every day.", "I don't like fish.", "My plumber is called Dev Okafor.") if thing != forgotten]
    assert app.asked_the_llm() == []
    log = capsys.readouterr().out
    assert "[conversation] Asked to forget something he told her: one thing is forgotten" in log
    assert forgotten not in log, "what he told her is not in the log"


def test_told_to_forget_what_she_was_never_told_she_says_that_she_has_nothing_of_it(app):
    told = told_a_few_things(app)
    app.hears("Forget what I told you about my car.")
    assert app.speaker.said == ["I have nothing kept about that."] and len(told.things()) == 3
    assert app.asked_the_llm() == []


def test_what_he_said_in_this_conversation_and_is_not_kept_yet_is_forgotten_too(app):
    """Said a minute ago, it waits with the keeper until the conversation has ended: it is not kept then,
    and she does not answer from the conversation so far either (the client is told)."""
    told = told_a_few_things(app)
    app.llm.waiting = ["My car is a red Volvo."]
    app.hears("Forget what I told you about my car.")
    assert app.speaker.said == ['I have forgotten this. You had told me: "My car is a red Volvo."']
    assert app.llm.forgotten == ["my car"] and len(told.things()) == 3


def test_she_forgets_one_thing_at_a_time(app):
    told = told_a_few_things(app)
    app.hears("Forget everything.")
    assert app.speaker.said == ["I forget one thing at a time. Tell me which."] and len(told.things()) == 3


@pytest.mark.parametrize("said", ["Forget it.", "Never mind, forget that.", "Did I forget my keys?",
                                  "I always forget that the bins go out on Tuesday."])
def test_what_is_not_told_her_to_forget_is_answered_as_anything_is(app, said):
    told = told_a_few_things(app)
    app.hears(said)
    assert app.asked_the_llm() == [said] and app.speaker.said == [] and len(told.things()) == 3


def test_what_she_says_of_forgetting_is_not_listened_after_and_stops_what_she_was_saying(app):
    told_a_few_things(app)
    app.speaker_speaks()
    app.hears("What is the capital of France?")
    app.answer_is_written()
    assert app.speaker.playing
    app.hears("Forget that I don't like fish.")
    assert app.speaker.interrupted == 1 and app.llm.aborted >= 1
    app.she_has_said_it()
    assert app.listens_on == [], "neither the answer that was stopped nor the line about forgetting is replied to"


def test_an_answer_that_was_stopped_is_not_followed_by_listening(app):
    """ "Stop." means stop: she is not to wait for more."""
    app.speaker_speaks().hears("Tell me about the lease.")
    app.answer_is_written()
    app.seconds_pass(1)
    app.hears("Stop.")
    assert app.speaker.interrupted == 1 and not app.speaker.is_playing()
    assert app.listens_on == []


def test_an_answer_cut_off_by_the_next_question_is_not_followed_by_listening_and_the_next_one_is(app):
    stopped = threading.Event()

    def writes(text):
        app.speaker.enqueue("An answer to: " + text)
        if "lease" in text:
            stopped.wait(2)             # still writing when the next question comes; ends when it is told to

    app.speaker_speaks().llm.writes = writes
    app.hears("Tell me about the lease.")
    app.llm.answered.wait(0.5)
    app.seconds_pass(1)
    app.hears("Actually, who is the plumber?")          # she is stopped, and the first reply ends
    stopped.set()
    app.answer_is_written()
    assert app.speaker.interrupted == 1 and app.listens_on == []
    assert app.listens_on == [app.she_has_said_it()]


def test_muted_while_she_answers_nothing_is_listened_for_after_it(app):
    app.speaker_speaks().hears("Who is the plumber?")
    app.answer_is_written()
    app.mute(True)
    app.she_has_said_it()
    app.mute(False)
    assert app.listens_on == []


# ── The user ends the conversation: she answers, and does not listen for a reply ────────────────────

ENDS_IT = [
    "I don't need anything right now. Thank you.",      # the Orin NX, 14 December, said back to her welcome
    "Thank you and nothing further.",                   # the Orin NX, 15 December, after an answer
    "No, thank you.", "That's all.", "Thanks, that's it.", "Never mind.", "Goodbye.", "Nothing right now.",
    "No thanks.", "Okay, thanks, bye.", "I'm good, thanks.", "No, I'm all set.", "That will be all, thank you.",
    "Not right now.", "Nothing else, thank you.", "We're done.", "That\u2019s everything.", "Nope, thanks.",
    "Alright, see you later.", "nothing", "Bye bye.", "I am fine for now, thank you.",
]
ENDS_NOTHING = [
    # Thanks alone are thanks, and "No." alone answers something: often the next question follows.
    "Thank you.", "Thanks.", "Thank you very much.", "No.", "Okay.",
    # Something else was said with it, or it is a question.
    "No thanks, but what time is it?", "Never mind, what time is it?", "Not now, tell me about the lease",
    "I'm done with the report, what is next", "So that's it?", "Is that all?", "Nothing was found in the lease?",
    # The words in something that is no ending. The first four were said back to her welcome on the Orin NX.
    "I have nothing on right now.", "Not much.", "Well, and...", "Just testing you.", "I'm hungry.",
    "I don't know.", "It's nothing.", "That is all I know.", "I'm fine with the second option.",
    "No, the other one.", "That's it, the blue one.", "Goodbye is a song by who", "Hello.",
    "Who is the plumber?", "Okay, so what's the plan?",
]


@pytest.mark.parametrize("said", ENDS_IT)
def test_her_answer_to_the_user_ending_the_conversation_is_not_followed_by_listening(app, said, capsys):
    """She said "Okay." and the face listened for five seconds more: "it should have stopped listening and
    closed the loop after responding"."""
    app.speaker_speaks().hears(said)
    app.answer_is_written()
    assert app.asked_the_llm() == [said], "it is answered as anything is: what she says to it is the model's"
    assert app.speaker.said == ["An answer to: " + said]
    app.she_has_said_it()
    assert app.listens_on == []
    log = capsys.readouterr().out
    assert "[conversation] The user ended the conversation: she answers, and does not listen for a reply" in log
    assert said[:8] not in log, "the log does not have what was said"


@pytest.mark.parametrize("said", ENDS_NOTHING)
def test_what_is_not_plainly_an_ending_is_listened_after_as_ever(app, said, capsys, monkeypatch):
    """Taking something else for an ending would cost the user the wake phrase. (With every answer
    listened after, as until 15 December: a remark is not, for a reason of its own, below.)"""
    monkeypatch.setattr(app.module, "LISTENS_ONLY_AFTER_WHAT_WAS_ASKED", False)
    app.speaker_speaks().hears(said)
    app.answer_is_written()
    assert app.listens_on == [app.she_has_said_it()]
    assert "ended the conversation" not in capsys.readouterr().out


# ── She listens for a reply only to her answer to what asked for something ─────

# The Orin NX, 15 December, opened by the passcode with friends in the room: for four minutes their
# talk was taken for replies to her, each of her answers opening five seconds more.
THE_ROOMS = ["We're not starting, we're done with the show.", "Oh, it's getting cute…",
             "Dude, I don't need bar in that pen…", "got some water on it."]
ASKS_NOTHING = THE_ROOMS + [
    "Hello.", "Good morning.", "Thank you.", "Thanks.", "Okay.", "Yes.", "No.", "Good to know.", "Not much.",
    "I'm hungry.", "I have nothing on right now.", "Just testing you.", "I don't know.", "It's nothing.",
    "I think the earth is flat.", "No, the other one.", "That's it, the blue one.",
]
ASKS_FOR_SOMETHING = [
    "Who is the plumber?", "Who is the plumber", "And Jonah's?", "How are you", "Okay, so what's the plan?",
    "Tell me about the lease.", "Summarize the lease for me.", "Can you check the lease", "Is that all?",
    "Not now, tell me about the lease", "I'm done with the report, what is next", "No thanks, but what time is it?",
    "Thank you, and what about the boiler", "I want to put all my savings into one stock.",
    # what asks her to think something through with him (the Orin NX, 20 December, 18:56: not listened after)
    "Well, let's develop a plan to improve rag efficiency in the Jetson MX board.", "How about we get to work, yeah?",
    "Okay, well let's get started on that plan right now. Let's write a new one.",
]


@pytest.mark.parametrize("said", ASKS_NOTHING)
def test_her_answer_to_a_remark_is_not_followed_by_listening(app, said, capsys):
    """It is answered, as anything said to her is, and the room is not listened to after it."""
    app.speaker_speaks().hears(said)
    app.answer_is_written()
    assert app.asked_the_llm() == [said] and app.speaker.said == ["An answer to: " + said]
    app.she_has_said_it()
    assert app.listens_on == []
    log = capsys.readouterr().out
    assert "[conversation] What was said asked for nothing: she answers, and does not listen for a reply" in log
    assert said[:8] not in log, "the log does not have what was said"


@pytest.mark.parametrize("said", ASKS_FOR_SOMETHING)
def test_her_answer_to_what_asked_for_something_is_followed_by_listening(app, said, capsys):
    app.speaker_speaks().hears(said)
    app.answer_is_written()
    assert app.listens_on == [app.she_has_said_it()]
    assert "asked for nothing" not in capsys.readouterr().out


def test_what_she_answered_from_the_documents_is_listened_after_whatever_its_words(app, capsys):
    """ "The boiler says F2." asks for nothing by its words, and the answer is in the boiler's manual:
    "How do I put that right?" is what follows."""
    def writes(text):
        app.llm.gave_passages = True
        app.speaker.enqueue("That is low pressure.")
    app.speaker_speaks().llm.writes = writes
    app.hears("The boiler says F2.")
    app.answer_is_written()
    assert app.listens_on == [app.she_has_said_it()]
    assert "asked for nothing" not in capsys.readouterr().out


def test_the_rooms_talk_is_answered_once_and_she_does_not_go_on_listening(app):
    """The latch: the welcome is listened after, somebody says something to somebody else, she
    answers it, and that used to be listened after as well, and so on until she was muted."""
    app.speaker_speaks().speaker.enqueue("Good morning.")
    app.conversation.the_welcome()
    assert app.listens_on == [app.she_has_said_it()], "after her welcome, as ever"
    for said in THE_ROOMS:
        app.hears(said)                 # the first within the five seconds; the others would not be recorded
        app.answer_is_written()
        app.she_has_said_it()
    assert len(app.listens_on) == 1, "none of her answers opened five seconds more"
    app.hears("Who is the plumber?")    # with the wake phrase
    app.answer_is_written()
    at = app.she_has_said_it()
    assert app.listens_on[1:] == [at], "and a question is listened after as ever"


# ── ... and to an answer she herself ended with a question ───────────────────

def she_answers(app, *sentences):
    """The model's answer to whatever is said next: these sentences, the last of which the client notes."""
    def writes(text):
        for sentence in sentences:
            app.speaker.enqueue(sentence)
        app.llm.last_sentence = sentences[-1]
    app.speaker_speaks().llm.writes = writes
    return app


def test_what_she_ended_with_a_question_is_listened_after_though_nothing_was_asked_of_her(app, capsys):
    """The Orin NX, 15 December, 22:21: she had asked him to describe somebody, what came was heard as two
    words that asked for nothing, she asked him something again, and did not listen."""
    she_answers(app, "I don't have information about specific people.",
                "Can you ask something else related to your home or the documents I have?")
    app.hears("Vegas, Pickups.")
    app.answer_is_written()
    assert app.listens_on == [app.she_has_said_it()]
    log = capsys.readouterr().out
    assert ("[conversation] What was said asked for nothing, and she ended her answer with a question: "
            "she listens for a reply to it") in log
    assert "Vegas" not in log and "documents" not in log, "the log has neither what was said nor what she said"


HER_QUESTIONS = ["Can you describe the person or provide more context?", "Which one do you mean?", "What do you fancy?",
                 'Did you mean "the lease"?', "Do you mean the one in the hall? ", "Shall I go on?"]
NOT_HER_QUESTIONS = ["Okay.", "Good to know.", "You're welcome.", "I don't know who you're referring to.",
                     "What you fancy is yours to say.", "", "?!", "Is that so!"]
# What kept her listening on the morning of 15 December, and what the user chose opens nothing.
OFFERS = ["How can I assist you now?", "How can I help?", "Do you need help drying it or replacing it?",
          "Is there anything else?", "Is there anything else you need?", "What can I do for you?", "Can I be of assistance?"]


@pytest.mark.parametrize("hers", HER_QUESTIONS)
def test_a_question_of_hers_is_her_last_sentence_ending_in_a_question_mark(app, hers):
    assert app.module.she_asks(hers)
    she_answers(app, "I see.", hers).hears("It's nothing.")
    app.answer_is_written()
    assert app.listens_on == [app.she_has_said_it()]


@pytest.mark.parametrize("hers", NOT_HER_QUESTIONS + OFFERS)
def test_what_is_no_question_of_hers_or_offers_help_is_not_listened_after(app, hers, capsys):
    assert not app.module.she_asks(hers)
    she_answers(app, "Is that so?", hers or "Okay.").hears("got some water on it.")
    app.answer_is_written()
    app.she_has_said_it()
    assert app.listens_on == [], "a question earlier in her answer is not what she ended with"
    assert "[conversation] What was said asked for nothing: she answers, and does not listen for a reply" in capsys.readouterr().out


def test_a_room_that_talks_and_a_model_that_asks_back_is_listened_to_twice_and_no_more(app, capsys):
    """On a device that has learned no voice, the morning's latch again: each remark answered with a
    question, each question opening five seconds more."""
    she_answers(app, "Which pen do you mean?")
    for said in THE_ROOMS[:3]:
        app.hears(said)
        app.answer_is_written()
        app.she_has_said_it()
    assert len(app.listens_on) == app.module.HER_QUESTIONS_IN_A_ROW == 2
    assert "she has ended 2 answers in a row with a question already: she answers, and does not listen" in capsys.readouterr().out
    app.hears(THE_ROOMS[3])             # with the wake phrase: it begins anew
    app.answer_is_written()
    app.she_has_said_it()
    assert len(app.listens_on) == 3


# ── ... and to an answer to a remark, where a reply is held to his voice ─────

class Owner:
    """The lock as the conversation asks it: whether she knows a voice, and holds a reply to it."""
    def __init__(self, knows=True, holds=True):
        self.knows, self.held = knows, holds

    def tells_voices_apart(self):
        return self.knows

    def holds(self, what):
        return self.held and what == "reply"


def with_owner(app, owner):
    app.conversation._her_owner = owner
    return app


def test_a_remark_is_listened_after_where_a_reply_is_held_to_his_voice(app, capsys):
    """The board at 10.0.0.99, 23 December, 09:20 to 09:23: after three of seven answers she did not listen,
    and the user had to say the wake phrase to go on; he wanted her to stay live."""
    with_owner(app, Owner()).speaker_speaks().hears("I'm hungry.")
    app.answer_is_written()
    assert app.listens_on == [app.she_has_said_it()]
    log = capsys.readouterr().out
    assert "[conversation] What was said asked for nothing, and a reply is held to his voice: she listens for one" in log
    assert "hungry" not in log


@pytest.mark.parametrize("owner", [Owner(knows=False), Owner(holds=False), None])
def test_a_remark_is_not_listened_after_where_a_reply_is_not_held_to_a_voice(app, owner, capsys):
    """No voice learned, or the user did not hold a reply to it: the room's talk of 15 December again."""
    with_owner(app, owner).speaker_speaks().hears("I'm hungry.")
    app.answer_is_written()
    app.she_has_said_it()
    assert app.listens_on == []
    assert "[conversation] What was said asked for nothing: she answers, and does not listen for a reply" in capsys.readouterr().out


def test_remarks_held_to_his_voice_are_listened_after_three_times_in_a_row_and_no_more(app, capsys):
    with_owner(app, Owner()).speaker_speaks()
    for said in ("Okay.", "Good to know.", "Not much.", "I'm hungry."):
        app.hears(said)
        app.answer_is_written()
        app.she_has_said_it()
    assert len(app.listens_on) == app.module.REMARKS_IN_A_ROW == 3
    assert "asked for nothing 3 times in a row: she answers, and does not listen for a reply" in capsys.readouterr().out
    app.hears("Who is the plumber?")        # asks for something: it begins the count anew
    app.answer_is_written()
    app.she_has_said_it()
    app.hears("Thanks.")
    app.answer_is_written()
    app.she_has_said_it()
    assert len(app.listens_on) == 5


def test_what_ends_the_conversation_is_not_listened_after_though_a_reply_is_held(app):
    with_owner(app, Owner()).speaker_speaks().hears("No, thank you. That's all.")
    app.answer_is_written()
    app.she_has_said_it()
    assert app.listens_on == []


def test_a_remark_held_to_his_voice_can_be_switched_off(app, monkeypatch):
    monkeypatch.setattr(app.module, "LISTENS_AFTER_A_REMARK_IN_HIS_VOICE", False)
    with_owner(app, Owner()).speaker_speaks().hears("I'm hungry.")
    app.answer_is_written()
    app.she_has_said_it()
    assert app.listens_on == []


def test_what_asks_her_for_something_between_begins_the_count_anew(app):
    she_answers(app, "Which one do you mean?")
    for said in ("It's nothing.", "The blue one.", "Who is the plumber?", "No, the other one.", "That's it, the blue one."):
        app.hears(said)
        app.answer_is_written()
        app.she_has_said_it()
    assert len(app.listens_on) == 5, "two of hers, his question, and two of hers again"


def test_her_question_to_the_user_ending_the_conversation_is_not_listened_after(app):
    she_answers(app, "Okay.", "Are you sure?").hears("No, thank you. That's all.")
    app.answer_is_written()
    app.she_has_said_it()
    assert app.listens_on == []


def test_an_answer_that_was_stopped_is_not_listened_after_though_it_ended_with_a_question(app):
    she_answers(app, "Which one do you mean?").hears("It's nothing.")
    app.answer_is_written()
    app.hears("Stop.")
    app.she_has_said_it()
    assert app.listens_on == []


def test_her_own_question_can_be_left_out_of_it_as_it_was(app, monkeypatch):
    monkeypatch.setattr(app.module, "LISTENS_AFTER_HER_QUESTION", False)
    she_answers(app, "Which one do you mean?").hears("It's nothing.")
    app.answer_is_written()
    app.she_has_said_it()
    assert app.listens_on == []


def test_every_answer_can_be_listened_after_as_it_was(app, monkeypatch):
    monkeypatch.setattr(app.module, "LISTENS_ONLY_AFTER_WHAT_WAS_ASKED", False)
    app.speaker_speaks().hears("got some water on it.")
    app.answer_is_written()
    assert app.listens_on == [app.she_has_said_it()]


def test_what_comes_after_an_ending_is_listened_after_again(app):
    """Said with the wake phrase, the next question is a conversation as any."""
    app.speaker_speaks().hears("No, thank you. That's all.")
    app.answer_is_written()
    app.she_has_said_it()
    app.hears("Who is the plumber?")
    app.answer_is_written()
    assert app.listens_on == [app.she_has_said_it()]


def test_an_ending_is_no_command():
    """The commands are carried out without the model; an ending is answered by it."""
    sys.path.insert(0, str(REPO / "aura"))
    try:
        intents, said_is = importlib.import_module("dialog.intents"), importlib.import_module("llm.said")
    finally:
        sys.path.remove(str(REPO / "aura"))
    assert [said for said in ENDS_IT if intents.detect_intent(said)] == []
    assert all(said_is.ends_the_conversation(said) for said in ENDS_IT)
    assert not any(said_is.ends_the_conversation(said) for said in ENDS_NOTHING)


def test_an_answer_of_which_nothing_was_said_is_not_followed_by_listening(app):
    """The model wrote nothing that could be spoken. Something said later is not that answer."""
    app.speaker_speaks().llm.writes = lambda text: None
    app.hears("Who is the plumber?")
    app.answer_is_written()
    app.speaker.enqueue("Welcome back.")
    app.she_has_said_it()
    assert app.listens_on == []


def test_a_word_of_agreement_while_she_answers_leaves_the_listening_after_it(app):
    app.speaker_speaks().hears("Tell me about the lease.")
    app.answer_is_written()
    app.hears("Yeah.")
    assert app.listens_on == [app.she_has_said_it()]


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
    now = app.module.time.monotonic()
    app.hears("Hello.")
    assert app.state.conversation_mode_until < now, "a question does not open the window by itself"
    app.state.conversation_mode_until = now + 5
    app.hears("And tomorrow?")
    assert app.state.conversation_mode_until >= now + app.module.HOUSEHOLD_CONVERSATION_MODE_S


def test_the_app_starts_the_conversation_and_has_no_copy_of_its_own():
    source = (REPO / "aura" / "aura.py").read_text()
    assert "Conversation(speaker, llm_client, her_owner=lock)\n" in source and "Shutdown(speaker)\n" in source
    assert "detect_intent" not in source and '"transcript.ready"' not in source
    assert ".enqueue(" not in source[source.index("Graceful shutdown"):], "what is said at a shutdown or on waking is said in dialog/"


def test_the_app_powers_the_board_off_when_the_count_is_over_and_only_then():
    source = (REPO / "aura" / "aura.py").read_text()
    assert source.count("poweroff") == 1 and source.count('"shutdown.execute"') == 1
    handler = source[source.index("def _on_shutdown_execute"):source.index('bus.on("shutdown.execute", _on_shutdown_execute)')]
    assert '["sudo", "systemctl", "poweroff"]' in handler


def test_the_screen_draws_the_count_and_her_sleep_and_keeps_neither():
    """dialog/shutdown.py counts the seconds and the conversation keeps whether she is asleep. A second
    count on the screen would say every second twice and switch the board off without the goodbye. The
    screen hears both on the bus, and a tap on it says so there; the app connects nothing by hand."""
    screen = (REPO / "aura" / "screen" / "screen.py").read_text()
    assert 'bus.emit("sleep.wake")' in screen and 'bus.emit("shutdown.abort")' in screen
    assert "shutdown.execute" not in screen and "poweroff" not in screen
    events = (REPO / "aura" / "screen" / "face.py").read_text()
    for heard in ("sleep.begin", "sleep.wake", "shutdown.tick", "shutdown.called_off", "shutdown.execute"):
        assert f'"{heard}"' in events
    app = (REPO / "aura" / "aura.py").read_text()
    assert "sleep." not in app and "shutdown.tick" not in app


# --- Locked (aura/boot/lock.py): she answers nobody, and is woken when she has been opened ---

def opened(app, **how):
    """As the lock says it: the page first, then that she was opened."""
    app.says("lock.state", locked=False)
    app.says("lock.opened", **how)


def test_locked_asleep_the_wake_phrase_and_a_tap_do_not_wake_her(app):
    """They bring the lock's page up (the lock hears them too); she greets when she has been opened."""
    app.speaker_speaks().hears("Go to sleep.")
    app.she_has_said_it()
    app.says("lock.state", locked=True)
    app.hears_the_wake_phrase()
    app.taps_the_dark_screen()
    assert app.speaker.said == [GOING_TO_SLEEP], "no greeting to somebody who has not opened her"
    assert app.listens_on == [], "and nothing is listened for as after a greeting"
    assert app.events.count("sleep.wake") == 1, "the tap's own, which the screen says; she says none"


def test_locked_asleep_nothing_says_she_was_woken_by_the_wake_phrase(app, capsys):
    """She sleeps on behind the lock's page, and when nobody opens her the page goes down again:
    a "sleep.wake" here would have left the screen lit with nothing to make it dark, and the
    journal saying she was woken when she was not."""
    app.speaker_speaks().hears("Go to sleep.")
    app.she_has_said_it()
    app.says("lock.state", locked=True)
    capsys.readouterr()
    app.hears_the_wake_phrase()
    assert "sleep.wake" not in app.events and app.asleep()
    assert "Woken" not in capsys.readouterr().out
    app.says("lock.state", locked=False)          # the lock switched off, say: the phrase wakes her again
    app.hears_the_wake_phrase()
    assert app.events.count("sleep.wake") == 1 and not app.asleep()


def test_opened_after_sleep_she_greets_and_listens_as_when_she_is_woken(app):
    app.speaker_speaks().hears("Go to sleep.")
    app.she_has_said_it()
    app.says("lock.state", locked=True)
    app.hears_the_wake_phrase()
    opened(app, by="voice", first=False, score=0.8)
    assert app.speaker.said == [GOING_TO_SLEEP, AWAKE]
    assert app.listens_on == [app.she_has_said_it()]
    app.hears("Who is the plumber?")
    assert app.asked_the_llm() == ["Who is the plumber?"], "and answers again"


def test_opened_after_sleep_she_says_the_locks_greeting_which_has_the_users_name(app):
    """The user, 14 December: "unlocking greeting should always use users name". The lock writes it
    (boot/conversation_engine.py, which this part may not import) and says it with "lock.opened"."""
    greeting = "Hello, Elena Marsh. What's on your mind?"
    app.speaker_speaks().hears("Go to sleep.")
    app.she_has_said_it()
    app.says("lock.state", locked=True)
    app.taps_the_dark_screen()
    opened(app, by="passcode", first=False, score=None, greeting=greeting)
    assert app.speaker.said == [GOING_TO_SLEEP, greeting], "in place of the greeting of one who was only woken"
    assert app.listens_on == [app.she_has_said_it()], "and she listens after it, as after any greeting"
    # It is that opening's: woken the next time with no lock, she says what she says then.
    app.hears("Go to sleep.")
    app.she_has_said_it()
    app.taps_the_dark_screen()
    assert app.speaker.said[-1] == AWAKE


def test_a_greeting_given_with_the_starts_lock_is_not_said_then_or_later(app):
    app.speaker_speaks()
    app.says("lock.state", locked=True)
    opened(app, by="voice", first=True, score=0.8, greeting="Hello, Elena Marsh. I'm listening.")
    assert app.speaker.said == []
    app.hears("Go to sleep.")
    app.she_has_said_it()
    app.taps_the_dark_screen()
    assert app.speaker.said == [GOING_TO_SLEEP, AWAKE]


def test_while_the_first_setup_is_on_the_screen_nothing_said_is_answered(app):
    """The names are typed. What the room says meanwhile is not a question."""
    app.conversation._in_setup = True
    app.hears("Who is the plumber?")
    app.hears_the_wake_phrase()
    assert app.asked_the_llm() == [] and app.speaker.said == []
    app.speaker_speaks()
    app.speaker.enqueue("Hello. I'm Aura.")
    app.conversation.the_welcome()
    app.she_has_said_it()
    assert app.listens_on == []
    app.says("setup.done")
    app.hears("Who is the plumber?")
    assert app.asked_the_llm() == ["Who is the plumber?"]


def test_locked_nothing_that_reaches_her_is_answered_or_carried_out(app):
    """The listener gives her nothing while she is locked; this is the second door."""
    app.says("lock.state", locked=True)
    for said in ("Who is the plumber?", "Aura, shut down.", "Go to sleep.", "Stop."):
        app.hears(said)
    assert app.asked_the_llm() == [] and app.speaker.said == [] and app.events == []


def test_opened_at_the_start_she_says_nothing_herself_and_the_welcome_is_listened_after(app):
    """The welcome is the app's to play (aura.py), as at a start with no lock."""
    app.speaker_speaks()
    app.says("lock.state", locked=True)
    opened(app, by="passcode", first=True, score=None)
    assert app.speaker.said == [] and app.events == []
    app.speaker.enqueue("Hello. I'm Aura.")
    app.conversation.the_welcome()
    assert app.listens_on == [app.she_has_said_it()]


def test_fallen_asleep_while_she_waited_to_be_opened_at_the_start_she_is_awake_once_opened(app):
    app.says("lock.state", locked=True)
    app.minutes_pass(16)
    assert app.asleep()
    app.taps_the_dark_screen()
    opened(app, by="passcode", first=True, score=None)
    assert app.speaker.said == [], "the welcome follows, not the greeting"
    app.hears("Who is the plumber?")
    assert app.asked_the_llm() == ["Who is the plumber?"], "answered, and not taken for what wakes her"


def test_being_opened_counts_as_somebody_being_there(app):
    app.hears("Go to sleep.")
    app.says("lock.state", locked=True)
    app.minutes_pass(14)
    opened(app, by="voice", first=False, score=0.8)
    app.minutes_pass(14)
    assert not app.asleep(), "the fifteen minutes begin when she is opened"


def test_locked_while_she_answers_what_she_says_is_not_replied_to(app):
    app.speaker_speaks().hears("What is on my calendar?")
    app.answer_is_written()
    app.says("lock.state", locked=True)
    app.she_has_said_it()
    assert app.listens_on == []


# --- "Sleep" on the screen's Shut down page ("sleep.ask"): asleep, as when she is told to by voice ---

def test_sleep_tapped_on_the_screen_puts_her_to_sleep_as_the_words_do(app):
    app.says("sleep.ask")
    assert app.speaker.said == ["Going to sleep. Say my name when you need me."]
    assert app.events == ["sleep.begin"] and app.asleep()
    assert app.asked_the_llm() == []
    app.says("sleep.ask")
    assert app.events == ["sleep.begin"] and len(app.speaker.said) == 1, "asleep already: nothing more"


@pytest.mark.parametrize("woken_by", ["hears_the_wake_phrase", "taps_the_dark_screen"])
def test_put_to_sleep_at_the_screen_she_is_woken_as_ever(app, woken_by):
    app.says("sleep.ask")
    getattr(app, woken_by)()
    assert not app.asleep() and app.speaker.said[-1] == AWAKE
    app.hears("Who is the plumber?")
    assert app.asked_the_llm() == ["Who is the plumber?"]


def test_sleep_tapped_while_she_answers_ends_the_answer_and_nothing_listens_after_it(app):
    """Whoever tapped it is no longer listening to the answer: it is not said on in the dark."""
    app.speaker_speaks().hears("Who is the plumber?")
    app.answer_is_written()
    assert app.speaker.is_playing()
    app.llm.replying = True                         # and the model is still writing the rest of it
    aborted = app.llm.aborted
    app.says("sleep.ask")
    assert app.llm.aborted == aborted + 1 and app.speaker.interrupted == 1
    assert app.speaker.said[-1] == "Going to sleep. Say my name when you need me." and app.asleep()
    app.she_has_said_it()
    assert app.listens_on == []


def test_sleep_is_not_taken_in_the_seconds_before_a_shutdown_or_a_restart(app):
    for begins in ("shutdown.begin", "restart.begin"):
        app.says(begins)
        app.says("sleep.ask")
        assert not app.asleep() and app.speaker.said == []
        app.says("shutdown.called_off")
    app.says("sleep.ask")
    assert app.asleep()


def test_the_fifteen_minutes_do_not_put_her_to_sleep_twice_after_the_screen_did(app):
    app.says("sleep.ask")
    assert app.minutes_pass(60).events == ["sleep.begin"]


def test_locked_sleep_from_the_screen_still_makes_the_screen_dark_and_the_lock_hears_it():
    """With the lock on she is locked when she sleeps: boot/lock.py hears "sleep.begin", which is all
    the conversation says, however she was put to sleep."""
    lock = (REPO / "aura" / "boot" / "lock.py").read_text()
    assert 'bus.on("sleep.begin", self._on_sleep)' in lock
    screen = (REPO / "aura" / "screen" / "face.py").read_text()
    assert '("sleep.ask", {})' in screen and '("restart.begin", {})' in screen, "what the Shut down page's rows say"


# ── While she reads a document through (llm/reads.py) ───────────────────────

class Reader:
    """Stands in for llm.reads.reader, as the client has it: whether she reads, of how many documents
    and how long it will still take; and it notes when it is told to read the rest later."""

    def __init__(self, reading=True, documents=1, left_s=400.0):
        self.reading, self.documents, self.left_s, self.told_later = reading, documents, left_s, 0

    def later(self):
        self.told_later += 1
        was, self.reading = self.reading, False
        return was


@pytest.fixture
def reading(app):
    """She reads one document through, which takes seven minutes more."""
    app.llm.reader = Reader()
    yield app
    del app.llm.reader


def test_when_a_reading_begins_she_says_so_and_how_long_it_will_take_and_does_not_listen_for_a_reply(reading, capsys):
    app = reading
    app.speaker_speaks().says("reading.begin", documents=2, parts=9, left_s=290.0, quiet=False)
    assert app.speaker.said == ["I'm reading your documents. I'll be ready in about 5 minutes."]
    app.she_has_said_it()
    assert app.listens_on == [], "nobody asked: the room's talk is not taken for a reply"
    assert "[conversation] She reads documents through, and says how long it will take" in capsys.readouterr().out


@pytest.mark.parametrize("said", ["Who is the plumber?", "What time is it?", "Thank you.", "How long will it take?"])
def test_whatever_is_said_while_she_reads_is_answered_with_how_long_it_still_takes_and_not_by_the_model(reading, said):
    app = reading
    app.speaker_speaks().hears(said)
    assert app.speaker.said == ["I'm still reading your document. I'll be ready in about 7 minutes."]
    assert app.asked_the_llm() == [] and app.llm.reader.told_later == 0
    # He spoke to her: what he says to that needs no wake phrase.
    assert app.listens_on == [app.she_has_said_it()]


@pytest.mark.parametrize("said", ["Stop reading.", "Read it later.", "Stop.", "Aura, quiet!"])
def test_told_to_stop_she_stops_reading_says_so_and_answers_again(reading, said):
    app = reading
    app.speaker_speaks().hears(said)
    assert app.llm.reader.told_later == 1 and app.speaker.said == ["Okay. I'll read the rest later."]
    assert app.listens_on == [app.she_has_said_it()]
    app.hears("Who is the plumber?")
    assert app.asked_the_llm() == ["Who is the plumber?"]


def test_stop_while_she_says_how_long_it_takes_ends_what_she_says_and_not_the_reading(reading):
    app = reading
    app.speaker_speaks().hears("Who is the plumber?")
    app.hears("Stop.")
    assert app.speaker.interrupted == 1 and app.llm.reader.told_later == 0
    assert app.speaker.said == ["I'm still reading your document. I'll be ready in about 7 minutes."]
    # ... and "Stop reading." ends the reading whether she speaks or not.
    app.hears("Who is the plumber?")
    app.hears("No, stop reading.")
    assert app.llm.reader.told_later == 1 and app.speaker.said[-1] == "Okay. I'll read the rest later."


def test_woken_while_she_reads_she_says_how_long_it_still_takes_in_place_of_her_greeting(reading):
    app = reading
    app.llm.reader.reading = False
    app.speaker_speaks().hears("Go to sleep.")
    app.she_has_said_it()
    app.llm.reader.reading = True              # a document arrived while she slept
    app.says("reading.begin", documents=1, parts=4, left_s=400.0, quiet=False)
    assert app.speaker.said == [GOING_TO_SLEEP], "asleep, she says nothing of it"
    app.hears_the_wake_phrase()
    assert app.speaker.said[-1] == "I'm still reading your document. I'll be ready in about 7 minutes."
    assert app.listens_on == [app.she_has_said_it()]


def test_she_can_still_be_put_to_sleep_and_shut_down_while_she_reads(reading):
    app = reading
    app.hears("Go to sleep.")
    assert app.events == ["sleep.begin"] and app.speaker.said == [GOING_TO_SLEEP]
    app.taps_the_dark_screen()
    app.hears("Aura, shut down.")
    assert app.events[-1] == "shutdown.begin" and app.llm.reader.told_later == 0 and app.asked_the_llm() == []


def test_when_the_reading_is_over_she_says_so_and_answers_again(reading):
    app = reading
    app.llm.reader.reading = False
    app.speaker_speaks().says("reading.end", documents=2, stopped=False, quiet=False, took_s=300.0)
    assert app.speaker.said == ["I've read your documents."]
    app.she_has_said_it()
    assert app.listens_on == []
    app.hears("Who is the plumber?")
    assert app.asked_the_llm() == ["Who is the plumber?"]


def test_while_the_ingest_still_takes_files_in_she_says_she_will_read_them_and_does_not_listen_for_a_reply(app, capsys):
    app.speaker_speaks().says("reading.waits", documents=3)
    assert app.speaker.said == ["I'm taking in your documents. When they're all in, I'll read them through "
                                "and tell you how long it will take."]
    app.she_has_said_it()
    assert app.listens_on == [], "nobody asked: the room's talk is not taken for a reply"
    assert "[conversation] Documents wait to be read through while the ingest takes files in: she says so" in capsys.readouterr().out


@pytest.mark.parametrize("state", ["asleep", "locked", "muted"])
def test_asleep_locked_or_muted_she_does_not_say_that_documents_wait_to_be_read(app, state):
    if state == "asleep":
        app.says("sleep.ask")
    elif state == "locked":
        app.says("lock.state", locked=True)
    else:
        app.mute(True)
    said = list(app.speaker.said)
    app.says("reading.waits", documents=3)
    assert app.speaker.said == said


def test_opened_by_the_lock_while_she_reads_she_answers_and_reads_on_until_the_reading_ends(reading, capsys):
    app = reading
    app.says("lock.state", locked=True)
    assert app.minutes_pass(15).asleep()
    app.says("lock.state", locked=False)
    app.says("lock.opened", greeting="Welcome back, Elena.")
    assert app.speaker.said == ["Welcome back, Elena. I'm still reading your document, and I'll be done in about 7 minutes. "
                                "Ask me anything meanwhile."]
    app.she_has_said_it()
    app.speaker.said.clear()
    app.hears("Who is the plumber?")
    assert app.asked_the_llm() == ["Who is the plumber?"] and app.speaker.said == []
    assert "[conversation] Spoken to while she reads, after the lock opened her: she answers" in capsys.readouterr().out
    app.hears("Stop reading.")
    assert app.llm.reader.told_later == 1, "told to stop, she stops as before"
    # A reading that begins after this one ended is one she answers nothing during, as before.
    app.says("reading.end", documents=1, stopped=False, quiet=False, took_s=300.0)
    app.llm.reader.reading = True
    app.says("reading.begin", documents=1, parts=4, left_s=400.0, quiet=False)
    app.speaker.said.clear()
    app.hears("What time is it?")
    assert app.speaker.said == ["I'm still reading your document. I'll be ready in about 7 minutes."]


def test_the_starts_lock_opened_while_she_reads_does_not_have_her_answer_meanwhile(reading):
    app = reading
    app.says("lock.state", locked=True)
    app.says("lock.state", locked=False)
    app.says("lock.opened", first=True, greeting="")
    app.speaker.said.clear()
    app.hears("Who is the plumber?")
    assert app.speaker.said == ["I'm still reading your document. I'll be ready in about 7 minutes."]


@pytest.mark.parametrize("how", [{"stopped": True}, {"quiet": True}, {"documents": 0}])
def test_nothing_is_said_of_a_reading_that_was_stopped_or_made_while_she_slept_after_she_was_told_to_stop(reading, how):
    app = reading
    app.says("reading.begin", documents=1, parts=4, left_s=400.0, quiet=True)
    app.llm.reader.reading = False
    app.says("reading.end", **{"documents": 1, "stopped": False, "quiet": False, "took_s": 9.0, **how})
    assert app.speaker.said == []


@pytest.mark.parametrize("state", ["asleep", "locked", "muted"])
def test_asleep_locked_or_muted_she_says_nothing_of_a_reading(reading, state):
    app = reading
    if state == "asleep":
        app.says("sleep.ask")
    elif state == "locked":
        app.says("lock.state", locked=True)
    else:
        app.mute(True)
    said = list(app.speaker.said)
    app.says("reading.begin", documents=1, parts=4, left_s=400.0, quiet=False)
    app.llm.reader.reading = False
    app.says("reading.end", documents=1, stopped=False, quiet=False, took_s=300.0)
    assert app.speaker.said == said


def test_with_no_reading_and_with_a_client_that_has_no_reader_everything_is_as_it_was(app):
    app.hears("Who is the plumber?")
    assert app.asked_the_llm() == ["Who is the plumber?"]
    app.llm.reader = Reader(reading=False)
    app.hears("Who signed the lease?")
    assert app.asked_the_llm() == ["Who is the plumber?", "Who signed the lease?"] and app.speaker.said == []
    del app.llm.reader


# --- The summary report: her greeting says that one is ready, or asks for a new one ------------------------

@pytest.fixture
def summary(app):
    """The store of the summary reports, in the test's data folder, and what the writing does with the
    conversation's events (llm/digest_writer.py): `said` and `asked` are kept, `now` and `not_now` noted."""
    digest = importlib.import_module("llm.digest")
    lines = importlib.import_module("boot.conversation_engine")
    bus = importlib.import_module("core.bus").bus
    store = digest.Digests(digest.folder(app.data_dir))
    inbox = app.data_dir / "input"
    inbox.mkdir(parents=True)

    class Summary:
        events = []

        def documents(self):
            return digest.documents_in(inbox)

        def a_document(self, name):
            (inbox / name).write_text(name)
            return self

        def is_ready(self):
            id = store.begin(self.documents())
            store.update(id, state=digest.READY)
            return id

        def kinds(self):
            """What she said, as the kind of each summary line, or the line itself."""
            found = []
            for text in app.speaker.said:
                kinds = [kind for kind, (pool, _, _) in lines.SUMMARY_LINES.items()
                         if text in pool or text in {line.replace(", {name}", "") for line in pool}
                         or any(re.fullmatch(re.escape(line).replace(re.escape("{name}"), ".+"), text) for line in pool)]
                found.append(kinds[0] if kinds else text)
            return found

    s = Summary()
    s.store, s.lines = store, lines
    bus.on("digest.said", lambda id="", **_kw: (s.events.append(("digest.said", id)), store.said(id)))
    bus.on("digest.asked", lambda **_kw: (s.events.append(("digest.asked", "")), store.asked_aloud(s.documents())))
    bus.on("digest.now", lambda **_kw: s.events.append(("digest.now", "")))
    bus.on("digest.not_now", lambda **_kw: (s.events.append(("digest.not_now", "")), store.not_now(s.documents())))
    return s


def asleep_then_woken(app):
    app.speaker_speaks().hears("Go to sleep.")
    app.she_has_said_it()
    app.taps_the_dark_screen()


def test_with_no_summary_ready_her_greeting_is_the_regular_one(app, summary):
    summary.a_document("lease.pdf")
    asleep_then_woken(app)
    assert app.speaker.said[-1] == AWAKE and summary.events == []


def test_a_summary_ready_is_her_greeting_once_when_it_has_been_said_to_its_end(app, summary):
    """The user, 20 December: "If no new summary is available, regular starting greet line. If summary is
    available, then a line stating so"."""
    id = summary.a_document("lease.pdf").is_ready()
    asleep_then_woken(app)
    assert summary.kinds()[-1] == "summary_ready"
    assert summary.events == [], "not marked before it has been said"
    app.she_has_said_it()
    assert summary.events == [("digest.said", id)]
    assert app.listens_on, "she listens after it, as after any greeting"
    app.hears("Go to sleep.")
    app.she_has_said_it()
    app.taps_the_dark_screen()
    assert app.speaker.said[-1] == AWAKE, "said once: the next greeting is the regular one"


def test_a_summary_line_cut_short_is_said_again_at_the_next_greeting(app, summary):
    summary.a_document("lease.pdf").is_ready()
    asleep_then_woken(app)
    app.hears("Who is the plumber?")       # before it was over: the next question stops it
    app.answer_is_written()
    assert summary.events == []
    app.speaker.finishes()
    app.hears("Go to sleep.")
    app.she_has_said_it()
    app.taps_the_dark_screen()
    assert summary.kinds()[-1] == "summary_ready"


def test_opened_by_the_lock_she_greets_with_a_hello_by_name_that_says_the_summary_is_ready(app, summary, monkeypatch):
    summary.a_document("lease.pdf").is_ready()
    monkeypatch.setattr(app.state, "active_user_name", "Sam")
    app.speaker_speaks().hears("Go to sleep.")
    app.she_has_said_it()
    app.says("lock.state", locked=True)
    app.taps_the_dark_screen()
    app.says("lock.state", locked=False)
    app.says("lock.opened", first=False, greeting="Hello, Sam. I'm listening.")
    said = app.speaker.said[-1]
    assert summary.kinds()[-1] == "summary_ready_hello" and said.startswith(("Hello, Sam.", "Hi, Sam.", "Hey, Sam."))


def test_locked_no_summary_line_is_said(app, summary):
    summary.a_document("lease.pdf").is_ready()
    app.speaker_speaks().hears("Go to sleep.")
    app.she_has_said_it()
    app.says("lock.state", locked=True)
    app.hears_the_wake_phrase()
    app.taps_the_dark_screen()
    assert app.speaker.said == [GOING_TO_SLEEP] and summary.events == []


def test_while_she_reads_a_document_through_the_readings_line_comes_first(app, summary):
    summary.a_document("lease.pdf").is_ready()
    app.llm.reader = type("Reader", (), {"reading": True, "documents": 1, "left_s": 300.0})()
    asleep_then_woken(app)
    assert summary.kinds()[-1] not in summary.lines.SUMMARY_LINES
    app.she_has_said_it()
    assert summary.events == [], "the summary waits"


def documents_changed_since_a_summary(summary):
    id = summary.a_document("lease.pdf").is_ready()
    summary.store.said(id)
    summary.store.seen(id)
    summary.a_document("insurance.pdf")


def test_documents_changed_since_the_last_summary_she_asks_whether_a_new_one_is_wanted_once(app, summary):
    documents_changed_since_a_summary(summary)
    asleep_then_woken(app)
    assert summary.kinds()[-1] == "summary_asks" and app.speaker.said[-1].endswith("?")
    app.she_has_said_it()
    assert summary.events == [("digest.asked", "")]
    app.hears("Who is the plumber?")
    app.answer_is_written()
    app.speaker.finishes()
    app.hears("Go to sleep.")
    app.she_has_said_it()
    app.taps_the_dark_screen()
    assert app.speaker.said[-1] == AWAKE, "asked once of the documents as they are"


def test_a_summary_ready_comes_first_and_the_question_at_a_greeting_of_its_own(app, summary):
    summary.a_document("lease.pdf").is_ready()
    summary.store.update(summary.store.every()[0]["id"], documents=[])      # made of less than there is now
    asleep_then_woken(app)
    assert summary.kinds()[-1] == "summary_ready"
    app.she_has_said_it()
    app.hears("Go to sleep.")
    app.she_has_said_it()
    app.taps_the_dark_screen()
    assert summary.kinds()[-1] == "summary_asks"


@pytest.mark.parametrize("said, event, kind", [
    ("Yes.", "digest.now", "summary_will_write"),
    ("Yes, please.", "digest.now", "summary_will_write"),
    ("Sure.", "digest.now", "summary_will_write"),
    ("No, thank you.", "digest.not_now", "summary_not_now"),
    ("Not now.", "digest.not_now", "summary_not_now"),
    ("Okay, not now.", "digest.not_now", "summary_not_now"),
])
def test_his_yes_or_no_to_the_question_is_what_the_pages_buttons_do(app, summary, said, event, kind):
    documents_changed_since_a_summary(summary)
    asleep_then_woken(app)
    app.she_has_said_it()
    app.hears(said)
    assert summary.events[-1] == (event, "")
    assert summary.kinds()[-1] == kind
    assert app.asked_the_llm() == [], "the model is not asked"


@pytest.mark.parametrize("said", ["Yes, and what does the lease say?", "Who is the plumber?", "Thank you."])
def test_anything_but_a_short_yes_or_no_to_the_question_is_answered_as_ever(app, summary, said):
    documents_changed_since_a_summary(summary)
    asleep_then_woken(app)
    app.she_has_said_it()
    app.hears(said)
    assert app.asked_the_llm() == [said]
    assert [event for event, _ in summary.events] == ["digest.asked"]


def test_a_yes_later_in_the_conversation_is_no_answer_to_the_question(app, summary):
    documents_changed_since_a_summary(summary)
    asleep_then_woken(app)
    app.she_has_said_it()
    app.hears("Who is the plumber?")
    app.answer_is_written()
    app.she_has_said_it()
    app.hears("Yes.")
    assert [event for event, _ in summary.events] == ["digest.asked"]
    assert app.asked_the_llm() == ["Who is the plumber?", "Yes."]


def test_without_the_summary_from_aura_py_her_greeting_is_the_regular_one(app, summary):
    """dialog may not reach into boot (tests/aura/test_structure.py): the app hands the lines over."""
    summary.a_document("lease.pdf").is_ready()
    app.conversation.greets_with_the_summary(None)
    asleep_then_woken(app)
    assert app.speaker.said[-1] == AWAKE
    source = (REPO / "aura" / "aura.py").read_text()
    assert "conversation.greets_with_the_summary(summary)" in source


@pytest.mark.parametrize("asked", ["Please write a very detailed summary report of the lease, with gaps and suggestions.",
                                   "Can you build a summary report about the player guide?",
                                   "Summarize the lease."])
def test_a_summary_report_is_begun_on_the_page_alone_and_what_is_said_is_answered_aloud(app, asked):
    """The user, 26 December: asked aloud for a summary report, she did not ask which he wanted; summary
    reports are to be asked for on the upload page only, where he will choose what they are of."""
    began = []
    importlib.import_module("core.bus").bus.on("digest.now", lambda **_kw: began.append(True))
    app.speaker_speaks()
    app.hears(asked)
    app.answer_is_written()
    assert app.asked_the_llm() == [asked]
    assert began == []


def test_the_welcome_after_a_start_that_is_a_summary_line_is_marked_when_it_has_been_said(app, summary):
    id = summary.a_document("lease.pdf").is_ready()
    greeting = importlib.import_module("boot.summary").summary_greeting
    said, event, values = greeting(True, "", app.data_dir)
    assert summary.lines.says_a_summary_is_ready(said) and said.startswith(("Hello.", "Hi.", "Hey."))
    app.speaker_speaks()
    app.speaker.enqueue(said)
    app.conversation.the_welcome((event, values))
    assert summary.events == []
    app.she_has_said_it()
    assert summary.events == [("digest.said", id)]
    assert greeting(True, "", app.data_dir) == ("", "", {}), "and not again"
