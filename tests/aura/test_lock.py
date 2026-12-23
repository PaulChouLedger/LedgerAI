"""The lock: her owner's voice or a passcode opens her, at the start and after she has slept
(aura/boot/lock.py), and the passcode itself (aura/boot/passcode.py).

The lock, the passcode and her lines are run for real, on the real bus. Stood in for: the
speaker (a line is noted, not made into sound), the listener (a test says what it recorded,
"lock.heard"), the screen (a test says what was tapped and typed, "security...") and the model
that tells voices apart: neither it nor what takes the speech out of a recording is on a
development machine, so a recording here is one number, which says whose voice it is. The clock
goes on when a test says so.

Limit: no voice was told from another here. That was done with the sound kept at the Orin NX
(tools/voice/score_kept.py), which is where EMBEDDING_MATCH_THRESHOLD is from.
"""

import ast
import importlib
import json
import math
import re
import stat
import sys
import time
import types
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[2]
RATE = 16000
CODE, ANOTHER = "418205", "770031"
NAME = "Elena Marsh"


def recording(seconds: float = 3.0, hers: bool = True) -> np.ndarray:
    return np.full(int(RATE * seconds), 0.1 if hers else 0.2, dtype=np.float32)


class Speaker:
    def __init__(self):
        self.said, self.playing, self.interrupted = [], False, 0

    def enqueue(self, text):
        self.said.append(text)

    def is_playing(self):
        return self.playing

    def interrupt(self):
        self.interrupted += 1


class Voices:
    """Stands in for VoiceEnrollment: a recording of 0.1 is the voice she learned."""

    def __init__(self, learned: bool):
        self.learned, self.enrolled, self.compared = learned, [], 0
        self.enough = []            # how little speech each comparison was told to take; None: as what opens her

    def is_first_boot(self):
        return not self.learned

    def warm_up(self):
        return 0.1

    def speech_seconds(self, audio, rate=RATE):
        return len(audio) / rate

    def compare(self, audio, rate=RATE, enough_s=None):
        self.compared += 1
        self.enough.append(enough_s)
        seconds = len(audio) / rate
        if seconds < (1.0 if enough_s is None else enough_s):
            return types.SimpleNamespace(user_id=None, score=None, speech_s=seconds)
        hers = float(audio[0]) == np.float32(0.1)
        return types.SimpleNamespace(user_id="u1" if hers else None, score=0.91 if hers else 0.31, speech_s=seconds)

    def enroll(self, name, audio, rate=RATE, more=(), anew=False):
        self.enrolled.append((name, [len(sample) / rate for sample in (audio, *more)], anew))
        self.learned = True
        return "u1"


class Device:
    """One device: the lock with its stand-ins, what it kept, and what it said on the bus."""

    def __init__(self, monkeypatch, tmp_path, *, on=None, unlocks=None, voice=False, code=None, start=True):
        monkeypatch.syspath_prepend(str(REPO / "aura"))
        for name in ("boot.lock", "boot.passcode", "boot.reset", "core.bus", "core.state"):
            monkeypatch.delitem(sys.modules, name, raising=False)
        self.module = module = importlib.import_module("boot.lock")
        self.resets = sys.modules["boot.reset"]
        self.passcodes = sys.modules["boot.passcode"]
        self.bus = module.bus

        class Clock:
            now = 9_000.0
            monotonic = staticmethod(lambda: Clock.now)

            @staticmethod
            def time():
                raise AssertionError("the lock measured a wait with the clock that can be set while it waits")

        self.clock = Clock
        monkeypatch.setattr(module, "time", Clock)
        monkeypatch.setattr(self.passcodes, "time", Clock)
        monkeypatch.setattr(module, "LOOKS_EVERY_S", 3600.0)
        monkeypatch.setattr(module, "state", types.SimpleNamespace(active_user_name=NAME))

        self.folder = tmp_path
        self.passcode = self.passcodes.Passcode(tmp_path / "passcode.json", rounds=1000)
        if code:
            self.passcode.set(code)
        self.kept = module.Kept(tmp_path / "lock.json")
        self.kept.enabled, self.kept.unlocks = on, unlocks
        self.voices, self.speaker = Voices(learned=voice), Speaker()
        self.events = []
        for event in ("lock.state", "lock.opened", "lock.listen", "security.state", "security.asked", "mute.toggled"):
            self.bus.on(event, lambda event=event, **said: self.events.append((event, said)))
        # The reset the lock keeps is one of the test's folder, and ends no app: never the repo's data/.
        self.restarted = []
        self.reset = self.resets.Reset(tmp_path, types.SimpleNamespace(), restart=lambda: self.restarted.append(True))
        self.lock = module.Lock(self.voices, self.passcode, self.kept, self.reset)
        self.started_locked = self.lock.start(self.speaker) if start else None

    # What the rest of the app says
    def says(self, event, **values):
        self.bus.emit(event, **values)
        return self

    def hears(self, seconds=3.0, hers=True, voiced_s=None, loudest=None):
        """`voiced_s`: for how long the listener's speech detector heard a voice in it, as the listener says it;
        `loudest`: how loud its loudest frame was."""
        said = {name: value for name, value in (("voiced_s", voiced_s), ("loudest", loudest)) if value is not None}
        return self.says("lock.heard", audio=recording(seconds, hers), sr=RATE, **said)

    def types(self, code):
        return self.says("security.code", code=code)

    def seconds_pass(self, seconds):
        """And then the lock looks whether anything has run out."""
        self.clock.now += seconds
        self.lock._look()
        return self

    # What the lock said
    def last(self, event):
        return next(said for name, said in reversed(self.events) if name == event)

    def all(self, event):
        return [said for name, said in self.events if name == event]

    def page(self):
        """The lock's page, as the screen was last told: (locked, up, what it asks for, what it says)."""
        said = self.last("lock.state")
        return said["locked"], said["asked"], said["by"], said["text"]

    def listens(self):
        """Whether the listener was last told to listen for the lock."""
        told = self.all("lock.listen")
        return bool(told) and told[-1]["on"]

    def asked(self):
        """What the Security page was last asked for: (step, by, text, refused)."""
        if not self.all("security.asked"):
            return None, None, None, None
        said = self.last("security.asked")
        return said["step"], said["by"], said["text"], said["refused"]

    def security(self):
        return self.last("security.state")

    def kinds(self):
        """What she said, as the kind of each line."""
        engine = sys.modules["boot.conversation_engine"]
        found = []
        for text in self.speaker.said:
            kinds = [kind for kind, (pool, _, _) in engine.LINES.items() if text in pool]
            found.append(kinds[0] if len(kinds) == 1 else "/".join(kinds) or f"NOT A LINE: {text}")
        return found

    def until(self, happened, wait=3.0):
        deadline = time.monotonic() + wait
        while time.monotonic() < deadline and not happened():
            time.sleep(0.005)
        return bool(happened())

    def close(self):
        self.lock.stop()
        self.bus.clear()


@pytest.fixture
def device(monkeypatch, tmp_path):
    made = []

    def make(**how) -> Device:
        made.append(Device(monkeypatch, tmp_path, **how))
        return made[-1]

    yield make
    for one in made:
        one.close()


# --- Whether she is locked at all ---------------------------------------------------------

@pytest.mark.parametrize("how", [
    dict(),                                     # a new device: nothing was set up
    dict(on=True),                              # switched on, with nothing to open her
    dict(on=False, code=CODE, voice=True),      # the user switched it off
])
def test_she_is_not_locked_unless_it_is_switched_on_and_something_opens_her(device, how):
    a = device(**how)
    assert a.started_locked is False and not a.lock.locked
    assert a.all("lock.state") == [] and a.speaker.said == []
    a.says("sleep.begin")
    assert not a.lock.locked and a.all("lock.state") == [], "nor after she has slept"


@pytest.mark.parametrize("has", [dict(voice=True), dict(code=CODE), dict(voice=True, code=CODE)])
def test_a_device_that_has_something_to_open_her_is_locked_unless_the_user_switched_it_off(device, has):
    """Nothing was ever said of the lock: the Orin NX, which learned a voice on 14 December before there
    was a switch, and any device from the moment it is given its first voice or passcode."""
    a = device(on=None, **has)
    assert a.started_locked is True and a.says("security.look").security()["lock"] is True


def test_a_lock_that_is_on_with_nothing_to_open_her_says_so_in_the_log(device, capsys):
    device(on=True)
    assert "[lock] The lock is switched on and she has neither a voice nor a passcode: not locked" in capsys.readouterr().out


# --- Locked at the start: the passcode ----------------------------------------------------

def test_with_a_passcode_she_starts_locked_and_says_once_what_opens_her(device):
    a = device(on=True, code=CODE)
    assert a.started_locked is True and a.lock.locked
    assert a.page() == (True, True, "passcode", "")
    assert a.last("lock.state")["passcode"] is True and a.last("lock.state")["voice"] is False
    assert a.kinds() == ["unlock_code"]
    assert not a.listens(), "no voice opens her, so none is listened for"


def test_the_passcode_opens_her(device, capsys):
    a = device(on=True, code=CODE).types(CODE)
    assert not a.lock.locked and a.page()[:2] == (False, False)
    assert a.last("lock.opened") == {"by": "passcode", "first": True, "score": None, "greeting": ""}
    assert [name for name, _ in a.events][-2:] == ["lock.state", "lock.opened"], "the page is told before the rest"
    assert "[lock] Opened by the passcode" in capsys.readouterr().out


def test_a_wrong_passcode_does_not_and_the_page_says_so(device):
    a = device(on=True, code=CODE).types(ANOTHER)
    assert a.lock.locked and a.all("lock.opened") == []
    assert a.page() == (True, True, "passcode", "Wrong passcode") and a.last("lock.state")["refused"] is True
    assert a.kinds() == ["unlock_code"], "she says nothing to a wrong passcode: the page does"
    a.types(CODE)
    assert not a.lock.locked


@pytest.mark.parametrize("typed", ["", "41820", "4182055", "41820a", "４１８２０５", None, 418205])
def test_what_is_not_six_digits_opens_nothing(device, typed):
    a = device(on=True, code=CODE).types(typed)
    assert a.lock.locked and a.all("lock.opened") == []


def test_after_five_wrong_passcodes_the_next_is_not_looked_at_for_a_while(device):
    a = device(on=True, code=CODE)
    for _ in range(4):
        a.types(ANOTHER)
    assert a.page()[3] == "Wrong passcode"
    a.types(ANOTHER)
    assert a.page()[3] == "Wrong passcode. Try again in 30 seconds"
    a.seconds_pass(10).types(CODE)
    assert a.lock.locked and a.page()[3] == "Try again in 20 seconds", "the right one is not looked at either"
    a.seconds_pass(21).types(CODE)
    assert not a.lock.locked


def test_the_waits_grow_and_the_count_is_kept_over_a_restart(device):
    a = device(on=True, code=CODE)
    waits = []
    for _ in range(9):
        a.types(ANOTHER)
        waits.append(a.passcode.wait_s())
        a.seconds_pass(a.passcode.wait_s() + 1)
    assert waits == [0, 0, 0, 0, 30, 60, 120, 300, 300]
    again = a.passcodes.Passcode(a.folder / "passcode.json", rounds=1000)
    assert again.wrong == 9 and again.wait_s() == 300, "a restart does not give five more"
    assert again.opens(CODE) is None
    a.clock.now += 301
    assert again.opens(CODE) is True and again.wrong == 0


def test_a_passcode_is_kept_as_what_it_comes_to_and_never_as_digits(device, capsys):
    a = device(on=True, code=CODE).types(ANOTHER).types(CODE)
    kept = (a.folder / "passcode.json").read_text()
    assert set(json.loads(kept)) == {"salt", "rounds", "hash", "wrong"}
    assert CODE not in kept and ANOTHER not in kept
    assert stat.S_IMODE((a.folder / "passcode.json").stat().st_mode) == 0o600, "for the app's account alone"
    log = capsys.readouterr().out
    assert CODE not in log and ANOTHER not in log
    said = json.dumps([[name, {key: value for key, value in told.items()}] for name, told in a.events], default=str)
    assert CODE not in said and ANOTHER not in said, "nor does the lock say them on the bus"


def test_the_same_passcode_is_kept_differently_each_time_it_is_set(device):
    a = device(code=CODE)
    first = json.loads((a.folder / "passcode.json").read_text())
    a.passcode.set(CODE)
    second = json.loads((a.folder / "passcode.json").read_text())
    assert first["salt"] != second["salt"] and first["hash"] != second["hash"]
    assert a.passcodes.ROUNDS >= 100_000 and a.passcodes.DIGITS == 6


def test_a_passcode_file_that_cannot_be_read_is_no_passcode(device, tmp_path, capsys):
    (tmp_path / "passcode.json").write_text("{not json")
    a = device(on=True)
    assert not a.passcode.is_set() and a.started_locked is False
    assert "cannot be read" in capsys.readouterr().out


# --- Locked at the start: her owner's voice ------------------------------------------------

def test_with_a_voice_she_starts_locked_asks_to_hear_it_and_listens(device):
    a = device(on=True, voice=True)
    assert a.started_locked is True and a.page() == (True, True, "voice", "")
    assert a.last("lock.state")["voice"] is True and a.last("lock.state")["passcode"] is False
    assert a.kinds() == ["unlock_ask"] and a.listens()


def test_her_owners_voice_opens_her(device, capsys):
    a = device(on=True, voice=True).hears()
    assert not a.lock.locked and not a.listens()
    assert a.last("lock.opened") == {"by": "voice", "first": True, "score": 0.91, "greeting": ""}, \
        "the start's lock: the boot's welcome follows, and the lock gives no greeting"
    assert a.kinds() == ["unlock_ask"], "what she says next is the welcome, which is not the lock's"
    assert "[lock] Opened by her voice (score 0.91, 0.50 needed)" in capsys.readouterr().out


def test_another_voice_does_not_open_her_and_is_not_learned(device, capsys):
    a = device(on=True, voice=True).hears(hers=False)
    assert a.lock.locked and a.listens() and a.voices.enrolled == []
    assert a.page() == (True, True, "voice", "Voice not recognized") and a.last("lock.state")["refused"] is True
    assert a.kinds() == ["unlock_ask", "not_known"]
    assert "[lock] Not the voice she learned (score 0.31, 0.50 needed): she stays locked" in capsys.readouterr().out
    a.hears()
    assert not a.lock.locked, "the user after it does"


def test_she_says_no_more_than_three_lines_to_voices_that_do_not_open_her(device):
    """A room with other people talking in it: she does not answer each of them for ever."""
    a = device(on=True, voice=True)
    for _ in range(8):
        a.hears(hers=False)
    assert a.kinds() == ["unlock_ask"] + ["not_known"] * 3 and a.voices.compared == 8
    assert len(set(a.speaker.said)) == 4, "and not the same line twice"
    a.seconds_pass(61).says("screen.touched").hears(hers=False)
    assert a.kinds()[-2:] == ["woken_ask", "not_known"] and len(a.kinds()) == 6, "brought up again, she answers again"


def test_too_little_speech_to_tell_is_asked_for_again(device, capsys):
    a = device(on=True, voice=True).hears(seconds=0.6)
    assert a.lock.locked and a.page()[3] == "Say a whole sentence" and a.kinds() == ["unlock_ask", "too_short"]
    assert "0.6 s of speech: too little to tell whose voice it is" in capsys.readouterr().out


def test_with_a_voice_and_a_passcode_either_opens_her(device):
    by_voice = device(on=True, voice=True, code=CODE)
    assert by_voice.page()[2] == "voice" and by_voice.last("lock.state")["passcode"] is True
    assert by_voice.kinds() == ["unlock_ask"] and by_voice.listens()
    assert by_voice.hears().last("lock.opened")["by"] == "voice"
    by_voice.close()

    by_code = device(on=True, voice=True, code=CODE)
    by_code.hears(hers=False).types(CODE)
    assert by_code.last("lock.opened")["by"] == "passcode", "the way in when she does not know the voice"


def test_when_the_user_chose_the_passcode_a_voice_does_not_open_her(device):
    a = device(on=True, unlocks="passcode", voice=True, code=CODE)
    assert a.page()[2] == "passcode" and a.last("lock.state")["voice"] is False
    assert a.kinds() == ["unlock_code"] and not a.listens()
    a.hears()
    assert a.lock.locked and a.voices.compared == 0, "what the listener records after the wake phrase is not compared"
    assert not a.types(CODE).lock.locked


def test_a_choice_she_has_nothing_for_is_not_what_the_page_asks(device):
    """The user chose the voice, and the profile is gone (the files were removed): the passcode is asked for."""
    assert device(on=True, unlocks="voice", code=CODE).page()[2] == "passcode"


def test_a_voice_that_cannot_be_compared_leaves_her_locked_and_says_why(device, capsys):
    a = device(on=True, voice=True, code=CODE)
    a.voices.compare = lambda audio, rate: (_ for _ in ()).throw(ImportError("libtorch_cpu.so: undefined symbol"))
    a.hears()
    assert a.lock.locked and "[lock] The voice could not be compared: ImportError: libtorch_cpu.so" in capsys.readouterr().out
    assert not a.types(CODE).lock.locked


def test_opening_her_stops_what_she_was_saying_to_whoever_did_not(device):
    a = device(on=True, voice=True)
    a.hears(hers=False)
    a.speaker.playing = True
    a.hears()
    assert a.speaker.interrupted == 1


# --- The lock's page comes up, and goes down ------------------------------------------------

def test_with_nobody_there_the_page_goes_down_after_a_minute_and_nothing_is_listened_for(device, capsys):
    a = device(on=True, voice=True, code=CODE)
    a.seconds_pass(59)
    assert a.page()[:2] == (True, True) and a.listens()
    a.seconds_pass(2)
    assert a.page()[:2] == (True, False) and not a.listens() and a.lock.locked
    assert "Nobody opened her: the lock's page is down until the wake phrase or a tap" in capsys.readouterr().out
    assert a.kinds() == ["unlock_ask"], "she asked once, and says nothing to an empty room"


@pytest.mark.parametrize("sign", ["listener.wake", "screen.touched", "sleep.wake"])
def test_the_wake_phrase_or_a_tap_brings_the_page_up_again(device, sign):
    a = device(on=True, voice=True).seconds_pass(61)
    a.says(sign)
    assert a.page()[:2] == (True, True) and a.listens()
    assert a.kinds() == ["unlock_ask", "woken_ask"], "she asks at once, and what was recorded before that is no try"
    a.seconds_pass(2.1)
    assert a.kinds() == ["unlock_ask", "woken_ask"], "once"
    a.seconds_pass(50).says(sign).seconds_pass(50)
    assert a.page()[:2] == (True, True), "a minute from the last sign of somebody"
    assert a.kinds() == ["unlock_ask", "woken_ask"], "the page was up: she does not say it again"


def test_something_typed_or_said_keeps_the_page_up(device):
    a = device(on=True, voice=True, code=CODE)
    a.seconds_pass(50).types(ANOTHER).seconds_pass(50)
    assert a.page()[:2] == (True, True)
    a.hears(hers=False).seconds_pass(50)
    assert a.page()[:2] == (True, True)
    a.seconds_pass(11)
    assert a.page()[:2] == (True, False)


def test_awake_and_open_the_wake_phrase_and_a_tap_are_not_the_locks(device):
    a = device(on=True, code=CODE).types(CODE)
    before = len(a.events)
    a.says("listener.wake").says("screen.touched").says("sleep.wake").hears().types(CODE)
    assert len(a.events) == before


# --- After she has slept ------------------------------------------------------------------

def test_she_is_locked_when_she_goes_to_sleep_and_the_page_is_down(device, capsys):
    a = device(on=True, voice=True, code=CODE).hears()
    a.says("sleep.begin")
    assert a.lock.locked and a.page()[:2] == (True, False) and not a.listens()
    assert a.kinds() == ["unlock_ask"], "she says nothing: she has just said that she goes to sleep"
    assert "[lock] Locked (asleep). Her voice or the passcode opens her" in capsys.readouterr().out


@pytest.mark.parametrize("sign", ["listener.wake", "sleep.wake", "screen.touched"])
def test_the_wake_phrase_or_a_tap_then_brings_the_lock_up_and_her_voice_opens_her(device, sign):
    a = device(on=True, voice=True).hears()
    a.says("sleep.begin").says(sign)
    assert a.page()[:2] == (True, True) and a.listens()
    a.hears()
    said = a.last("lock.opened")
    assert {**said, "greeting": ""} == {"by": "voice", "first": False, "score": 0.91, "greeting": ""}
    assert said["greeting"].split()[0] in ("Hello,", "Hi,", "Hey,"), "not the start's lock: she greets"


# --- Muted when she fell asleep (the user, 14 December: "aura fell asleep while muted, mute should
#     disable once woken up to receive voice unlock") -----------------------------------------------

@pytest.mark.parametrize("sign", ["sleep.wake", "screen.touched"])
def test_muted_when_she_fell_asleep_a_tap_ends_the_mute_and_her_voice_opens_her(device, sign, capsys):
    """The mute's control is not on the lock's page, and muted the listener hears nothing and the
    speaker says nothing: she could not be opened by voice, and did not say what opens her."""
    a = device(on=True, voice=True, code=CODE).hears()
    a.says("mute.toggled", muted=True).says("sleep.begin")
    assert a.all("mute.toggled") == [{"muted": True}], "asleep with nobody there, the microphone stays off"
    before = len(a.events)
    a.says(sign)
    told = [(event, said.get("on", said.get("asked", said.get("muted")))) for event, said in a.events[before:]]
    assert told == [("mute.toggled", False), ("lock.listen", True), ("lock.state", True)], \
        "the mute ends first: then the listener is told to listen, and the page is shown"
    assert "[lock] The microphone was muted: it is on again, now that somebody is at the lock" in capsys.readouterr().out
    assert a.kinds()[-1] == "woken_either", "and she says what opens her, once the speaker says things again"
    a.hears()
    assert a.last("lock.opened")["by"] == "voice" and a.all("mute.toggled")[-1] == {"muted": False}


def test_with_a_passcode_alone_the_tap_ends_the_mute_too(device):
    """She says what opens her, and greets when she is opened: muted she would do neither."""
    a = device(on=True, code=CODE).types(CODE)
    a.says("mute.toggled", muted=True).says("sleep.begin").says("screen.touched")
    assert a.all("mute.toggled") == [{"muted": True}, {"muted": False}] and not a.listens()
    assert a.page()[:3] == (True, True, "passcode")


def test_the_mute_is_ended_once_and_only_when_she_was_muted(device, capsys):
    a = device(on=True, voice=True, code=CODE).hears()
    a.says("sleep.begin").says("screen.touched")
    assert a.all("mute.toggled") == [], "not muted: the lock says nothing of it"
    a.hears().says("mute.toggled", muted=True).says("mute.toggled", muted=False).says("sleep.begin").says("sleep.wake")
    assert a.all("mute.toggled") == [{"muted": True}, {"muted": False}], "the user had taken it off before she slept"
    a.hears().says("mute.toggled", muted=True).says("sleep.begin").says("screen.touched").says("screen.touched")
    assert a.all("mute.toggled")[2:] == [{"muted": True}, {"muted": False}], "once, at the first sign of somebody"
    assert capsys.readouterr().out.count("The microphone was muted") == 1


def test_awake_and_open_a_finger_on_the_screen_leaves_the_mute(device):
    """Muted and not locked, the screen is touched all the time: the mute is the user's."""
    a = device(on=True, voice=True, code=CODE).hears()
    a.says("mute.toggled", muted=True).says("screen.touched").says("sleep.wake").says("listener.wake")
    assert a.all("mute.toggled") == [{"muted": True}]


def test_with_the_conversation_and_the_face_a_muted_device_that_fell_asleep_is_opened_by_voice_and_greets(
        device, monkeypatch):
    """The lock, the conversation (aura/dialog/conversation.py) and the screen's face (aura/screen/face.py)
    on one bus, as in the app, with a speaker that says nothing while it is muted, as the app's does."""
    a = device(on=True, voice=True, code=CODE).hears()
    for name in ("dialog.conversation", "core.state"):
        monkeypatch.delitem(sys.modules, name, raising=False)
    conversation = importlib.import_module("dialog.conversation")
    faces = importlib.import_module("screen.face")
    monkeypatch.setattr(conversation, "time", a.clock)
    monkeypatch.setattr(conversation, "LOOKS_EVERY_S", 3600.0)
    face = faces.Face(now=lambda: a.clock.now, volume=75)
    face.on("boot.complete")
    for event in faces.EVENTS:
        a.bus.on(event, lambda event=event, **said: face.on(event, **said))
    off, enqueue = [False], a.speaker.enqueue
    a.bus.on("mute.toggled", lambda muted=False, **_kw: off.__setitem__(0, bool(muted)))
    monkeypatch.setattr(a.speaker, "enqueue", lambda text: None if off[0] else enqueue(text))
    she = conversation.Conversation(a.speaker, types.SimpleNamespace(abort=lambda: False))
    try:
        a.says("mute.toggled", muted=True)
        a.clock.now += conversation.asleep_after_s() + 1
        she._look()
        shown = face.shows()
        assert (shown["mode"], shown["asked"], shown["muted"]) == ("locked", False, True), "dark, locked, and still muted"
        said_before = list(a.speaker.said)

        a.says("screen.touched")            # a finger on the dark screen
        shown = face.shows()
        assert (shown["mode"], shown["asked"], shown["muted"]) == ("locked", True, False), "the lock's page, and no mute"
        assert a.listens()
        assert a.kinds()[len(said_before):] == ["woken_either"], "she says what opens her: the speaker is not muted"

        a.hears()
        assert not a.lock.locked and face.shows()["mode"] == "unlocking" and not face.shows()["muted"]
        assert a.speaker.said[-1] == a.last("lock.opened")["greeting"] and f", {NAME}." in a.speaker.said[-1], \
            "opened by her voice, she greets by name"
    finally:
        she.stop()


def test_a_mute_that_came_while_the_page_was_up_ends_at_the_next_sign_of_somebody(device):
    """Nothing on the page says it, so it cannot be what whoever is there wants."""
    a = device(on=True, voice=True, code=CODE)
    a.says("mute.toggled", muted=True)
    assert a.page()[:2] == (True, True) and a.all("mute.toggled") == [{"muted": True}]
    before = len(a.events)
    a.says("screen.touched")
    assert a.events[before:] == [("mute.toggled", {"muted": False})], "the page was up: nothing else is said"


# --- Opened after she slept, she greets by name (the user, 14 December: "unlocking greeting should
#     always use users name") ----------------------------------------------------------------------

@pytest.mark.parametrize("how", ["voice", "passcode"])
def test_opened_after_sleep_her_greeting_has_the_users_name(device, how):
    """Until then she said "Hello. I'm here.", to whoever had opened her."""
    a = device(on=True, voice=True, code=CODE).hears()
    engine = sys.modules["boot.conversation_engine"]
    greetings = set()
    for _ in range(12):
        a.says("sleep.begin").says("screen.touched")
        a.hears() if how == "voice" else a.types(CODE)
        said = a.last("lock.opened")
        assert said["by"] == how and said["first"] is False
        assert f", {NAME}." in said["greeting"] and engine.hands_the_turn_over(said["greeting"]), said["greeting"]
        assert said["greeting"] in [text.format(name=NAME) for text in engine.WELCOME_RETURNING]
        greetings.add(said["greeting"])
    assert len(greetings) >= 6, "and another line each time"


def test_the_name_is_the_one_the_app_has_when_she_is_opened(device):
    a = device(on=True, voice=True).hears()
    a.says("user.named", name="Jonah Marsh")
    a.says("sleep.begin").says("screen.touched").hears()
    assert ", Jonah Marsh." in a.last("lock.opened")["greeting"]


def test_with_no_name_typed_she_greets_without_one_and_still_gives_the_turn(device):
    a = device(on=True, voice=True).hears()
    a.says("user.named", name="")
    a.says("sleep.begin").says("screen.touched").hears()
    engine = sys.modules["boot.conversation_engine"]
    assert a.last("lock.opened")["greeting"] in engine.WELCOME_GUEST


def test_the_greeting_is_not_in_the_locks_log(device, capsys):
    a = device(on=True, voice=True).hears()
    a.says("sleep.begin").says("screen.touched").hears()
    out = capsys.readouterr().out
    assert NAME in a.last("lock.opened")["greeting"] and NAME not in out and "<name>" not in out


@pytest.mark.parametrize("sign", ["listener.wake", "sleep.wake", "screen.touched"])
def test_a_minute_after_a_wake_phrase_or_a_tap_nobody_followed_the_page_is_down_and_the_screen_is_told(device, sign):
    """The screen is dark when she is locked and the page is not asked for, and it is the lock that
    says so: nothing says "sleep.begin" a second time."""
    a = device(on=True, voice=True, code=CODE).hears()
    a.says("sleep.begin").says(sign)
    assert a.page()[:2] == (True, True)
    since = len(a.events)
    a.seconds_pass(61)
    assert a.last("lock.state")["locked"] is True and a.last("lock.state")["asked"] is False
    assert not a.listens() and a.lock.locked
    assert {name for name, _ in a.events[since:]} == {"lock.state", "lock.listen"}, \
        "the lock says that its page is down, and neither that she sleeps nor that she woke"


def test_with_the_conversation_a_wake_phrase_nobody_followed_leaves_her_asleep_and_the_screen_dark(
        device, monkeypatch, capsys):
    """The lock and the conversation (aura/dialog/conversation.py) on one bus, as in the app: what a
    screen is told from the moment she falls asleep. Until 14 December the conversation said
    "sleep.wake" for the wake phrase though she slept on, and nothing made the screen dark again."""
    a = device(on=True, voice=True, code=CODE).hears()
    for name in ("dialog.conversation", "core.state"):
        monkeypatch.delitem(sys.modules, name, raising=False)
    conversation = importlib.import_module("dialog.conversation")
    assert conversation.bus is a.bus
    monkeypatch.setattr(conversation, "time", a.clock)
    monkeypatch.setattr(conversation, "LOOKS_EVERY_S", 3600.0)
    told = []       # what a screen hears: it asks the bus before the conversation does, as in aura.py
    for event in ("sleep.begin", "sleep.wake", "lock.state", "lock.opened"):
        a.bus.on(event, lambda event=event, **said: told.append(
            (event, said["locked"], said["asked"]) if event == "lock.state" else event))
    she = conversation.Conversation(a.speaker, types.SimpleNamespace(abort=lambda: False))
    try:
        a.clock.now += conversation.asleep_after_s() + 1
        she._look()
        # Which of the two a screen hears first is a matter of who asked the bus first: dark after either.
        assert sorted(told, key=str) == [("lock.state", True, False), "sleep.begin"], "asleep, locked, the page down: dark"
        capsys.readouterr()

        a.says("listener.wake")
        assert told[2:] == [("lock.state", True, True)], "the phrase brings the lock's page up, and that is all"
        a.seconds_pass(2.1).seconds_pass(61)
        assert told[3:] == [("lock.state", True, False)], "nobody followed it: the page is down, dark again"
        assert "Woken" not in capsys.readouterr().out, "she was not woken"
        assert a.kinds() == ["unlock_ask", "woken_ask"] and a.speaker.said[-1] != conversation.AWAKE, \
            "she asked for the voice, and did not greet"

        a.says("listener.wake").hears()
        assert told[4:] == [("lock.state", True, True), ("lock.state", False, False), "lock.opened", "sleep.wake"]
        assert a.speaker.said[-1] == a.last("lock.opened")["greeting"] and f", {NAME}." in a.speaker.said[-1], \
            "opened, she is awake and greets, by name"
        assert conversation.AWAKE not in a.speaker.said
    finally:
        she.stop()


# --- Brought up after she slept, she says what opens her ------------------------------------
# The user at the puck, 14 December: "when coming back from sleep, aura should speak to prompt unlock".
# He had said the wake phrase, the page came up, she said nothing, and ten seconds went by.

SIGNS = ["listener.wake", "sleep.wake", "screen.touched"]
TAPS = ["sleep.wake", "screen.touched"]         # a finger on the screen, dark or not


def asleep(device, **how):
    """A device that was opened, and has gone to sleep: locked, the page down."""
    a = device(on=True, **how)
    a.hears() if how.get("voice") and how.get("unlocks") != "passcode" else a.types(CODE)
    assert not a.lock.locked
    a.says("sleep.begin")
    a.spoken = len(a.speaker.said)      # what she had said by then
    return a


def since_she_slept(a):
    return a.kinds()[a.spoken:]


# The wake phrase that brings the page up is not a try (the user at the Orin NX, 14 December, 19:02: "woken up
# from sleep with wake word taken as attempt tyo unlock. it should wake up with wake word and once UI is up,
# aura asks for voice verification"). Until then she asked two seconds after the phrase as after a tap, and
# what the listener recorded meanwhile, the phrase's end and the room, was compared and refused.

def test_woken_by_the_wake_phrase_she_asks_at_once_and_nothing_has_been_compared(device, capsys):
    a = asleep(device, voice=True, code=CODE)
    compared = a.voices.compared
    a.says("listener.wake")
    assert a.page()[:2] == (True, True) and a.listens()
    assert since_she_slept(a) == ["woken_ask"], "as the phrase is heard: she is speaking before the listener's next frame"
    assert a.voices.compared == compared and a.page()[3] == "", "nothing was a try, and the page says nothing of one"
    assert f"[lock] She says (woken_ask): {a.speaker.said[-1]}" in capsys.readouterr().out
    a.seconds_pass(30)
    assert since_she_slept(a) == ["woken_ask"], "once"
    a.hears()
    assert a.last("lock.opened")["by"] == "voice", "what is said once she has asked opens her"


def test_woken_by_the_wake_phrase_with_a_passcode_alone_she_says_at_once_that_it_is_typed(device):
    a = asleep(device, code=CODE).says("listener.wake")
    assert since_she_slept(a) == ["woken_code"] and not a.listens()
    a.seconds_pass(30)
    assert since_she_slept(a) == ["woken_code"]


def test_the_wake_phrase_is_not_one_of_the_three_voices_that_are_not_hers(device):
    """Three voices that are not hers leave her to the passcode alone: the phrase that woke her is none of them."""
    a = asleep(device, voice=True, code=CODE)
    for _ in range(5):
        a.says("listener.wake").seconds_pass(61)
        assert a.page()[:2] == (True, False), "nobody followed it: the page is down again"
    a.says("listener.wake")
    assert a.page()[2] == "voice" and a.listens(), "her voice still opens her"
    a.hears()
    assert not a.lock.locked


# A tap is answered as the phrase is (the user at the Orin NX, 17 December, 08:07: "just tapped scrern to unlcok
# and first ing heard was 'too short for me, please say. whole sentene' wakin gup should have a greeting or
# something to indicate decice is locked waiting for voice or passcode instead of jumping straight into voice
# recognition when screen is tapped"). Until then she asked two seconds after a tap if nobody had begun to speak:
# the knock of the finger began a recording in those two seconds, and it was told that it was too short.

@pytest.mark.parametrize("sign", TAPS)
def test_woken_by_a_finger_she_says_at_once_that_she_is_locked_and_what_opens_her(device, sign, capsys):
    a = asleep(device, voice=True, code=CODE)
    compared = a.voices.compared
    a.says(sign)
    assert a.page()[:2] == (True, True) and a.listens()
    assert since_she_slept(a) == ["woken_either"], "as the page comes up: she is speaking before anything is recorded"
    said = a.speaker.said[-1].lower()
    assert "locked" in said and "passcode" in said and ("it's you" in said or "your voice" in said)
    assert a.voices.compared == compared and a.page()[3] == "", "nothing was a try, and the page says nothing of one"
    assert f"[lock] She says (woken_either): {a.speaker.said[-1]}" in capsys.readouterr().out
    a.seconds_pass(30)
    assert since_she_slept(a) == ["woken_either"], "once"
    a.hears()
    assert a.last("lock.opened")["by"] == "voice", "what is said once she has asked opens her"


def test_a_tap_says_it_before_the_tap_is_over(device):
    """On the thread that says the finger: the listener is shut from her first word, and has no recording of
    the knock by then (it takes three frames of the microphone to begin one)."""
    a = asleep(device, voice=True, code=CODE)
    order = []
    a.bus.on("lock.listen", lambda on=False, **_kw: order.append(("the listener listens for the lock", on)))
    enqueue = a.speaker.enqueue
    a.speaker.enqueue = lambda text: (order.append("she speaks"), enqueue(text))[1]
    a.says("screen.touched")
    order.append("the tap has been said")
    assert order == [("the listener listens for the lock", True), "she speaks", "the tap has been said"]


@pytest.mark.parametrize("sign", TAPS)
def test_woken_by_a_finger_where_only_her_voice_opens_her_she_asks_for_that(device, sign):
    a = asleep(device, voice=True).says(sign)
    assert since_she_slept(a) == ["woken_ask"], "a device that has a voice and no passcode"


def test_the_wake_phrase_still_asks_for_the_voice_alone(device):
    """Whoever said the phrase is speaking, and is asked to go on: "voice wake word works as intended"."""
    a = asleep(device, voice=True, code=CODE).says("listener.wake")
    assert since_she_slept(a) == ["woken_ask"]


def test_the_line_for_a_tap_says_that_she_is_locked_and_names_both(lines):
    assert len(lines.WOKEN_EITHER) >= 3
    others = {text for kind, (pool, _, _) in lines.LINES.items() if kind != "woken_either" for text in pool}
    for text in lines.WOKEN_EITHER:
        assert lines.says_she_is_locked_and_asks_for_either(text) and text not in others
        assert text.startswith("I'm locked.") and len(text.split()) <= 14, text
        assert "screen" not in text.lower() and "start" not in text.lower(), text
    for not_it in ("Say a sentence, so I know it's you.", "I'm locked. Type your passcode on the screen.",
                   "Say a sentence so I hear it's you, or enter your passcode.", "I'm locked. Say a sentence so I hear it's you."):
        assert not lines.says_she_is_locked_and_asks_for_either(not_it), not_it


@pytest.mark.parametrize("sign", SIGNS)
def test_with_a_passcode_alone_she_says_that_it_is_typed(device, sign):
    a = asleep(device, code=CODE).says(sign).seconds_pass(2.1)
    assert since_she_slept(a) == ["woken_code"]


def test_when_the_user_chose_the_passcode_that_is_what_she_asks_for_though_she_knows_a_voice(device):
    a = asleep(device, voice=True, code=CODE, unlocks="passcode").says("listener.wake").seconds_pass(2.1)
    assert since_she_slept(a) == ["woken_code"]


def test_she_says_it_once_each_time_the_page_comes_up_and_in_other_words(device):
    a = asleep(device, voice=True)
    a.says("listener.wake").seconds_pass(2.1)
    for sign in SIGNS:                          # the page is up: a finger on it, the phrase again
        a.says(sign).seconds_pass(5)
    assert since_she_slept(a) == ["woken_ask"]
    a.seconds_pass(61)
    assert a.page()[:2] == (True, False)
    a.says("screen.touched").seconds_pass(2.1)
    assert since_she_slept(a) == ["woken_ask", "woken_ask"], "it came up again: said again"
    assert a.speaker.said[-1] != a.speaker.said[-2], "in other words"


def test_what_is_said_after_her_asking_is_told_why_it_did_not_open_her(device):
    a = asleep(device, voice=True).says("screen.touched")
    a.seconds_pass(4).hears(hers=False)
    assert since_she_slept(a) == ["woken_ask", "not_known"]
    a.seconds_pass(10)
    assert since_she_slept(a) == ["woken_ask", "not_known"], "that line says what to do next"

    b = asleep(device, voice=True).says("screen.touched")
    b.seconds_pass(4).hears(seconds=0.5)
    b.seconds_pass(10)
    assert since_she_slept(b) == ["woken_ask", "too_short"], "a word, with nobody's finger on the screen: say a sentence"


def test_with_a_passcode_alone_what_is_said_is_not_the_locks(device):
    a = asleep(device, code=CODE).says("screen.touched")
    a.seconds_pass(2).hears()
    assert a.lock.locked and since_she_slept(a) == ["woken_code"]


@pytest.mark.parametrize("then", ["the passcode", "asleep again", "the reset"])
def test_she_says_it_once_whatever_comes_after_the_tap(device, then):
    a = asleep(device, voice=True, code=CODE).says("screen.touched").seconds_pass(1)
    if then == "the passcode":
        a.types(CODE)
        assert not a.lock.locked
    elif then == "asleep again":
        a.says("sleep.begin")
        assert a.page()[:2] == (True, False)
    else:
        a.says("reset.begin")                   # asked for at the lock's page: it is the reset that speaks now
        assert a.until(lambda: a.resets.BEGINS_WITH in a.speaker.said)
    a.seconds_pass(5)
    assert [kind for kind in since_she_slept(a) if kind.startswith("woken")] == ["woken_either"]
    if then == "the reset":
        a.says("reset.abort")
        assert a.until(lambda: a.resets.CALLED_OFF in a.speaker.said) and a.restarted == []
        a.seconds_pass(5)
        assert [kind for kind in since_she_slept(a) if kind.startswith("woken")] == ["woken_either"], \
            "called off: back at the page, and not asked again"


# --- What is nobody trying (the same morning: "I need a little more. Say a sentence or two.", said while he
#     keyed the passcode; the speech detector had heard a voice for 0.1 s in each of the two recordings) -------

@pytest.mark.parametrize("voiced_s", [0.0, 0.1, 0.19])
def test_a_sound_with_next_to_no_voice_in_it_is_nobody_trying(device, capsys, voiced_s):
    """A knock on the puck, a cough, a door: not compared, not told that it was too short, not counted."""
    a = asleep(device, voice=True, code=CODE).says("screen.touched").seconds_pass(10)
    compared, events = a.voices.compared, len(a.events)
    for _ in range(a.module.SAID_AT_MOST + a.module.VOICES_AT_MOST + 2):
        a.hears(seconds=1.2, voiced_s=voiced_s).hears(seconds=3.0, hers=False, voiced_s=voiced_s)
    assert since_she_slept(a) == ["woken_either"] and a.voices.compared == compared and len(a.events) == events
    assert a.page() == (True, True, "voice", ""), "the page says nothing of a try"
    assert (f"[lock] A sound in which the speech detector heard a voice for {voiced_s:.2f} s: "
            "nobody trying, and nothing is said to it") in capsys.readouterr().out
    a.hears(voiced_s=1.4)
    assert not a.lock.locked and a.kept.passcode_only is not True, "and her owner's voice opens her as before"


@pytest.mark.parametrize("sign, asks", [("listener.wake", "woken_ask"), ("screen.touched", "woken_either")])
def test_a_rooms_talk_far_off_is_nobody_speaking_to_her(device, capsys, sign, asks):
    """The Orin NX, 17 December, with her owner out of the room: the wake word went off on the room's talk, the
    lock's page came up, and what the room said next (15 s at a level of 0.01, its loudest frame at 0.04) was three
    voices that are not hers. She said four lines in a minute to people who had not spoken to her, and from
    there only the passcode opened her."""
    a = asleep(device, voice=True, code=CODE).says(sign).seconds_pass(5)
    compared, events = a.voices.compared, len(a.events)
    for loudest in (0.037, 0.044, 0.022, 0.029, 0.048, 0.036, 0.0):
        a.hears(seconds=15.0, hers=False, voiced_s=4.4, loudest=loudest)
    assert since_she_slept(a) == [asks], "she asked once, when the page came up, and said nothing to the room"
    assert a.voices.compared == compared and len(a.events) == events and a.page() == (True, True, "voice", "")
    assert ("[lock] A sound whose loudest frame was at 0.037 of full scale: nobody speaking to her, "
            "and nothing is said to it") in capsys.readouterr().out
    a.seconds_pass(56)
    assert a.page()[:2] == (True, False), "and the page goes down a minute after it came up, whatever the room said"
    a.says("screen.touched").hears(voiced_s=1.4, loudest=0.2)
    assert not a.lock.locked and a.kept.passcode_only is not True, "her owner's voice opens her when he is back"


def test_somebody_who_speaks_to_her_quietly_is_still_a_try(device):
    """The faintest thing said at the Orin NX to open her had its loudest frame at 0.13, and the faintest
    question to her open at 0.098; and a listener that says nothing of the level is heard as before."""
    a = asleep(device, voice=True, code=CODE).says("screen.touched").seconds_pass(5)
    assert a.module.NO_TRY_FAINTER_THAN < 0.098
    a.hears(hers=False, voiced_s=1.9, loudest=a.module.NO_TRY_FAINTER_THAN).hears(hers=False, voiced_s=1.9)
    assert since_she_slept(a) == ["woken_either", "not_known", "not_known"]
    a.hears(voiced_s=0.9, loudest=0.098)
    assert not a.lock.locked


def test_at_the_security_page_a_rooms_talk_is_no_try_either(device):
    a = device(on=True, voice=True, code=CODE).hears()
    a.says("security.lock", on=False)
    compared = a.voices.compared
    a.hears(hers=False, voiced_s=2.3, loudest=0.03)
    assert a.asked() == ("prove", "voice", "", False) and a.voices.compared == compared, \
        "the page is not told that it was not her owner's voice"
    a.hears(hers=False, voiced_s=2.3, loudest=0.3)
    assert a.asked()[2:] != ("", False) and a.voices.compared == compared + 1, "somebody who speaks to her is"


def test_such_a_sound_does_not_keep_the_page_up_or_bring_it_up(device):
    a = asleep(device, voice=True, code=CODE).says("screen.touched")
    a.seconds_pass(50).hears(seconds=1.2, voiced_s=0.1).seconds_pass(11)
    assert a.page()[:2] == (True, False), "a minute from the tap, whatever knocked meanwhile"
    a.hears(seconds=1.2, voiced_s=0.1)                      # with the wake word switched off the listener records on
    assert a.page()[:2] == (True, False) and since_she_slept(a) == ["woken_either"]


def test_a_word_is_still_told_that_a_sentence_is_wanted(device):
    """From NO_TRY_UNDER_S on somebody said something; and a listener that says nothing of it is heard as before."""
    a = asleep(device, voice=True, code=CODE).says("screen.touched").seconds_pass(10)
    a.hears(seconds=0.6, voiced_s=a.module.NO_TRY_UNDER_S).hears(seconds=0.6)
    assert since_she_slept(a) == ["woken_either", "too_short", "too_short"]


def test_too_little_speech_while_a_finger_is_on_the_screen_is_no_try(device, capsys):
    """Keying the passcode: fingers on the glass, which the lock's own count took for 0.6 s of speech."""
    a = asleep(device, voice=True, code=CODE).says("screen.touched").seconds_pass(25)
    compared = a.voices.compared
    for _ in range(a.module.SAID_AT_MOST + 2):
        a.says("screen.touched").seconds_pass(1.5).hears(seconds=0.6, voiced_s=0.4)     # began as the finger came down
    assert since_she_slept(a) == ["woken_either"] and a.page()[3] == "" and a.voices.compared == compared + 5
    assert "[lock] 0.6 s of speech with a finger on the screen: no try, and nothing is said to it" in capsys.readouterr().out
    a.seconds_pass(3).hears(seconds=0.6, voiced_s=0.4)
    assert since_she_slept(a) == ["woken_either", "too_short"], "none of them was counted: this is the first she answers"


def test_the_six_digits_typed_say_that_a_finger_was_there_too(device):
    """The screen says a finger once a second at the most; what is typed says it as well."""
    a = asleep(device, voice=True, code=CODE).says("screen.touched").seconds_pass(25)
    a.types(ANOTHER).seconds_pass(0.5).hears(seconds=0.6, voiced_s=0.4)
    assert since_she_slept(a) == ["woken_either"] and a.page()[3].startswith("Wrong passcode")


def test_a_finger_long_before_or_a_whole_sentence_with_one_is_as_it_was(device):
    a = asleep(device, voice=True, code=CODE).says("screen.touched")
    a.seconds_pass(1.5 + a.module.FINGER_S + 0.1).hears(seconds=1.5 - 0.6, voiced_s=0.4)
    assert since_she_slept(a) == ["woken_either", "too_short"], "the finger was gone before it began"
    a.says("screen.touched").hears(seconds=3.0, hers=False, voiced_s=2.0)
    assert since_she_slept(a)[-1] == "not_known", "a sentence in another voice is compared, finger or not"
    a.says("screen.touched").hears(seconds=3.0, voiced_s=2.0)
    assert not a.lock.locked


def test_at_the_security_page_a_knock_is_no_try_either(device, capsys):
    a = device(on=True, voice=True, code=CODE).hears()
    a.says("security.lock", on=False)
    assert a.asked()[:2] == ("prove", "voice")
    a.hears(seconds=1.2, voiced_s=0.1).says("screen.touched").hears(seconds=0.6, voiced_s=0.4)
    assert a.asked() == ("prove", "voice", "", False), "the page is not told that a sentence is wanted"
    assert "[lock] The Security page: 0.6 s of speech with a finger on the screen, no try" in capsys.readouterr().out
    a.seconds_pass(5).hears(seconds=0.6, voiced_s=0.4)
    assert a.asked()[2:] == ("Say a whole sentence", True)


def test_at_the_start_she_asks_at_once_and_only_once(device):
    a = device(on=True, voice=True)
    assert a.kinds() == ["unlock_ask"]
    a.says("screen.touched").says("listener.wake").seconds_pass(10)
    assert a.kinds() == ["unlock_ask"], "the page was up from the start: a finger on it is not asked again"


def test_with_the_wake_word_switched_off_a_voice_brings_the_page_up_and_is_answered_not_asked(device):
    a = asleep(device, voice=True)
    a.hears(hers=False)
    assert a.page()[:2] == (True, True) and since_she_slept(a) == ["not_known"]
    a.seconds_pass(10)
    assert since_she_slept(a) == ["not_known"]


def test_the_locks_own_watch_takes_the_page_down_with_nobody_else_looking(device):
    """The watch looks once a second. Here it looks once an hour, and is told to look now."""
    a = asleep(device, voice=True).says("screen.touched")
    a.clock.now += 61
    assert a.page()[:2] == (True, True)
    a.lock._looks.set()
    assert a.until(lambda: a.page()[:2] == (True, False), wait=5.0)
    assert since_she_slept(a) == ["woken_ask"], "and it says nothing"
    source = (REPO / "aura" / "boot" / "lock.py").read_text()
    assert "ASKS_AFTER_S" not in source and "_asks_at" not in source, "she asks when the page comes up, and not later"


def test_what_she_says_when_woken_is_short_and_is_not_the_starts(lines):
    for woken, starts in ((lines.WOKEN_ASKS, lines.UNLOCK_ASKS), (lines.WOKEN_CODE, lines.UNLOCK_CODE)):
        assert len(woken) >= 3 and not set(woken) & set(starts), "a line is of one kind"
        for text in woken:
            assert len(text.split()) <= 10, text
            assert "start" not in text.lower(), f"she has started long since: {text}"
    assert max(len(text.split()) for text in lines.WOKEN_ASKS) < max(len(text.split()) for text in lines.UNLOCK_ASKS)


def test_after_sleep_the_passcode_opens_her_too(device):
    a = device(on=True, code=CODE).types(CODE)
    a.says("sleep.begin").says("sleep.wake").types(CODE)
    said = a.last("lock.opened")
    assert {**said, "greeting": ""} == {"by": "passcode", "first": False, "score": None, "greeting": ""}
    assert f", {NAME}." in said["greeting"]


def test_falling_asleep_while_she_waits_to_be_opened_takes_the_page_down_and_it_is_still_the_starts_lock(device):
    a = device(on=True, code=CODE)
    a.says("sleep.begin")
    assert a.page()[:2] == (True, False)
    a.says("sleep.wake").types(CODE)
    assert a.last("lock.opened")["first"] is True, "the welcome is still to be said"


def test_a_device_whose_lock_is_off_sleeps_and_wakes_as_before(device):
    a = device(on=False, code=CODE)
    a.says("sleep.begin").says("sleep.wake")
    assert a.events == []


# --- After three voices that are not hers, only the passcode opens her ------------------------
# The user at the Orin NX, 14 December, after three tries in a voice put on: she "said she will stay
# locked. At that point ring should stop pulsating since shes no longer istening and ptompt user to
# use passcode instead". Asked: after three only the passcode opens her, until it has opened her
# once, "as a phone does after failed Face ID"; not the next time the page comes up, not after a wait.

def kept_in(a):
    return json.loads((a.folder / "lock.json").read_text())


def shut_to_voices(device, **how):
    a = device(on=True, voice=True, code=CODE, **how)
    for _ in range(3):
        a.hears(hers=False)
    return a


def test_at_the_third_voice_that_is_not_hers_she_listens_for_none_and_asks_for_the_passcode(device, capsys):
    a = device(on=True, voice=True, code=CODE)
    a.hears(hers=False).hears(hers=False)
    assert a.listens() and a.page()[2] == "voice" and a.last("lock.state")["voice"] is True, "two: she listens on"
    assert a.kinds() == ["unlock_ask", "not_known", "not_known"]
    a.hears(hers=False)
    assert a.lock.locked and not a.listens(), "the listener is told to listen for the lock no longer"
    assert a.kinds() == ["unlock_ask", "not_known", "not_known", "passcode_only"]
    assert a.page() == (True, True, "passcode", "Voice not recognized. Enter your passcode")
    state = a.last("lock.state")
    assert state["voice"] is False and state["passcode"] is True and state["refused"] is True, \
        "what the page of a device with a passcode alone is told: no ring, the keypad"
    assert "[lock] 3 voices were not hers: she listens for none now, and only the passcode opens her until it has" \
        in capsys.readouterr().out


def test_from_then_on_her_own_voice_does_not_open_her_and_none_is_compared(device):
    a = shut_to_voices(device)
    said = len(a.speaker.said)
    a.hears().hears(hers=False).hears()
    assert a.lock.locked and a.voices.compared == 3 and len(a.speaker.said) == said
    assert a.page()[2] == "passcode" and not a.listens()


@pytest.mark.parametrize("sign", SIGNS)
def test_whatever_brings_the_page_up_after_that_it_asks_for_the_passcode(device, sign):
    a = shut_to_voices(device)
    a.seconds_pass(61)
    assert a.page()[1] is False, "the page went down"
    said = len(a.speaker.said)
    a.says(sign)
    assert a.page() == (True, True, "passcode", "") and a.last("lock.state")["voice"] is False and not a.listens()
    a.seconds_pass(2.1)
    assert a.kinds()[said:] == ["woken_code"], "woken, she asks for the passcode and not for a sentence"
    assert a.hears().lock.locked and a.voices.compared == 3


def test_not_after_a_wait_and_not_after_she_has_slept(device):
    a = shut_to_voices(device)
    a.seconds_pass(3600).says("sleep.begin").seconds_pass(8 * 3600).says("listener.wake")
    assert a.page()[2] == "passcode" and not a.listens() and a.hears().lock.locked


def test_the_passcode_opens_her_and_then_her_voice_does_again(device, capsys):
    a = shut_to_voices(device)
    assert kept_in(a) == {"enabled": True, "unlocks": None, "passcode_only": True}, "that, and nothing of a voice"
    a.types(ANOTHER)
    assert a.lock.locked and a.page()[2] == "passcode" and kept_in(a)["passcode_only"] is True, "a wrong one does not"
    a.types(CODE)
    assert not a.lock.locked and a.last("lock.opened")["by"] == "passcode"
    assert "passcode_only" not in kept_in(a)
    assert "[lock] Opened by the passcode. Her voice opens her again" in capsys.readouterr().out
    a.says("sleep.begin").says("listener.wake")
    assert a.page()[2] == "voice" and a.last("lock.state")["voice"] is True and a.listens()
    a.hears(hers=False).hears(hers=False)
    assert a.listens(), "and the three are counted anew"
    assert a.hears().last("lock.opened")["by"] == "voice"


def test_it_holds_over_a_start_of_the_app_or_the_board(device, capsys):
    """Kept in data/lock.json: pulling the plug does not give three new tries."""
    shut_to_voices(device).close()
    capsys.readouterr()
    again = device(on=True, voice=True, code=CODE)
    assert again.started_locked and again.kinds() == ["unlock_code"], "at the start she asks for the passcode"
    assert again.page()[2] == "passcode" and again.last("lock.state")["voice"] is False and not again.listens()
    assert "[lock] Locked (the start). The passcode opens her (three voices were not hers, and it has not opened her since)" \
        in capsys.readouterr().out
    assert again.hears().lock.locked and again.voices.compared == 0
    again.types(CODE)
    assert not again.lock.locked and "passcode_only" not in kept_in(again)
    again.close()
    third = device(on=True, voice=True, code=CODE)
    assert third.kinds() == ["unlock_ask"] and third.listens(), "and the start after that is as any"


def test_a_recording_too_short_to_tell_is_not_one_of_the_three(device):
    a = device(on=True, voice=True, code=CODE)
    for _ in range(5):
        a.hears(seconds=0.6)
    a.hears(hers=False).hears(hers=False)
    assert a.listens() and a.page()[2] == "voice" and "passcode_only" not in a.kinds()
    assert a.kinds() == ["unlock_ask"] + ["too_short"] * 3, "three lines were said, and she was silent since"
    a.hears(hers=False)
    assert not a.listens() and a.kinds()[-1] == "passcode_only", "the third is said, whatever she said before"


def test_the_three_are_counted_from_when_she_was_last_opened_and_not_by_the_page(device):
    a = device(on=True, voice=True, code=CODE)
    a.hears(hers=False).hears(hers=False).seconds_pass(61)
    assert a.page()[1] is False
    a.says("listener.wake").hears(hers=False)
    assert not a.listens() and a.page()[2] == "passcode", "two, the page down and up again, and a third"


def test_her_own_voice_between_begins_the_three_again(device):
    b = device(on=True, voice=True, code=CODE)
    b.hears(hers=False).hears(hers=False).hears()
    assert not b.lock.locked
    b.says("sleep.begin").says("listener.wake").hears(hers=False).hears(hers=False)
    assert b.listens() and b.page()[2] == "voice", "her voice opened her between: these are the first two again"


def test_on_a_device_with_no_passcode_voices_are_listened_for_as_before(device):
    """Nothing else could open her: three lines, then she listens in silence."""
    a = device(on=True, voice=True)
    for _ in range(8):
        a.hears(hers=False)
    assert a.listens() and a.page()[2] == "voice" and a.last("lock.state")["voice"] is True
    assert a.kinds() == ["unlock_ask"] + ["not_known"] * 3 and a.voices.compared == 8
    assert not (a.folder / "lock.json").exists() or "passcode_only" not in kept_in(a)
    assert not a.hears().lock.locked


def test_what_was_kept_shuts_no_voice_out_once_she_has_no_passcode(device):
    """The passcode's file gone (a disk put right by hand): never locked with nothing to open her."""
    a = shut_to_voices(device)
    a.close()
    (a.folder / "passcode.json").unlink()
    again = device(on=True, voice=True)
    assert again.kinds() == ["unlock_ask"] and again.listens() and not again.hears().lock.locked


def test_showing_her_voice_at_the_security_page_is_not_this(device):
    """Open, asked to show what opens her before a change: any number of voices, and nothing is shut."""
    a = device(on=True, voice=True, code=CODE).hears()
    a.says("security.lock", on=False)
    assert a.asked()[:2] == ("prove", "voice")
    for _ in range(5):
        a.hears(hers=False)
    assert a.asked() == ("prove", "voice", "Voice not recognized", True)
    assert not (a.folder / "lock.json").exists() or "passcode_only" not in kept_in(a)
    a.hears()
    assert a.asked()[0] == "" and not a.lock.enabled


def test_the_line_says_why_and_names_the_passcode_and_asks_for_no_other_try(lines):
    pool, passes, otherwise = lines.LINES["passcode_only"]
    assert len(pool) >= 3 and len(set(pool)) == len(pool)
    for text in pool + [otherwise]:
        assert passes(text), text
        low = text.lower()
        assert "passcode" in low and "screen" in low and ("voice" in low or "it's you" in low), text
        assert not any(words in low for words in ("try again", "sentence", "closer", "say ")), text
    for text in lines.NOT_KNOWN + lines.UNLOCK_CODE + lines.WOKEN_CODE:
        assert text not in pool
    assert not passes("I don't know that voice. I'm staying locked."), "what she said at the third until now"
    assert not passes("I did not recognize your voice. Try again, or enter your passcode on the screen.")


# --- The Security page: a passcode ---------------------------------------------------------

def test_a_new_device_is_given_a_passcode_by_typing_it_twice_and_is_locked_from_then_on(device, capsys):
    a = device()
    a.says("security.passcode")
    assert a.asked() == ("new", "passcode", "", False), "she has nothing to be opened with, so nothing is asked for first"
    a.types(CODE)
    assert a.asked()[0] == "again" and not a.passcode.is_set()
    a.types(CODE)
    assert a.asked()[0] == "" and a.passcode.is_set()
    assert a.security() == {"lock": True, "unlocks": "passcode", "passcode": True, "voice": False, "owner_only": False}
    assert not (a.folder / "lock.json").exists(), "nothing was said of the lock itself: it follows from the passcode"
    assert not a.lock.locked, "from the next start, or the next sleep: not under the hand that set it"
    log = capsys.readouterr().out
    assert "[lock] She has a new passcode" in log and CODE not in log
    assert a.says("sleep.begin").lock.locked


def test_two_passcodes_that_are_not_the_same_are_asked_for_again(device):
    a = device().says("security.passcode").types(CODE).types(ANOTHER)
    assert a.asked() == ("new", "passcode", "They were not the same. Try again", True) and not a.passcode.is_set()
    a.types(ANOTHER)
    assert a.asked()[0] == "again", "and the first one typed is forgotten"
    a.types(ANOTHER)
    assert a.passcode.opens(ANOTHER) is True


@pytest.mark.parametrize("typed", ["4182", "41820x", ""])
def test_a_new_passcode_is_six_digits(device, typed):
    a = device().says("security.passcode").types(typed)
    assert a.asked() == ("new", "passcode", "6 digits", True)


def test_the_passcode_is_asked_for_before_anything_of_the_lock_is_changed(device):
    a = device(on=True, code=CODE).types(CODE)
    a.says("security.lock", on=False)
    assert a.asked() == ("prove", "passcode", "", False) and a.lock.enabled, "a tap alone changes nothing"
    a.types(ANOTHER)
    assert a.asked() == ("prove", "passcode", "Wrong passcode", True) and a.lock.enabled
    a.types(CODE)
    assert a.asked()[0] == "" and not a.lock.enabled
    assert a.security()["lock"] is False and a.security()["passcode"] is True, "switched off, the passcode is kept"
    assert not a.says("sleep.begin").lock.locked


def test_shown_a_moment_ago_it_is_not_asked_for_again(device):
    a = device(on=True, code=CODE).types(CODE)
    a.says("security.lock", on=False).types(CODE)
    a.seconds_pass(100).says("security.lock", on=True)
    assert a.asked()[0] == "" and a.lock.enabled
    a.seconds_pass(30).says("security.passcode")
    assert a.asked()[0] == "prove", "two minutes after it was shown"


def test_something_else_tapped_in_the_middle_of_a_new_passcode_ends_that(device):
    a = device(on=True, code=CODE).types(CODE)
    a.says("security.passcode").types(CODE).types(ANOTHER)
    assert a.asked()[0] == "again"
    a.says("security.lock", on=False)
    assert a.asked()[0] == "" and a.security()["lock"] is False, "the page is told that nothing more is asked for"
    a.types(ANOTHER)
    assert a.passcode.opens(CODE) is True, "and the new passcode came to nothing"


def test_opening_her_is_not_showing_it_at_the_security_page(device):
    """Whoever picks her up after her owner opened her and walked away changes nothing."""
    a = device(on=True, voice=True).hears()
    a.says("security.passcode")
    assert a.asked()[0] == "prove"


def test_a_new_passcode_takes_the_old_one_first(device):
    a = device(on=True, code=CODE).types(CODE)
    a.says("security.passcode").types(CODE).types(ANOTHER).types(ANOTHER)
    assert a.passcode.opens(CODE) is False and a.passcode.opens(ANOTHER) is True


def test_wrong_passcodes_at_the_security_page_are_waited_after_too(device):
    a = device(on=True, code=CODE).types(CODE).says("security.lock", on=False)
    for _ in range(5):
        a.types(ANOTHER)
    assert a.asked() == ("prove", "passcode", "Wrong passcode. Try again in 30 seconds", True)
    a.types(CODE)
    assert a.asked()[2] == "Try again in 30 seconds" and a.lock.enabled


def test_nothing_of_the_lock_is_changed_while_she_is_locked(device):
    a = device(on=True, code=CODE)
    before = len(a.events)
    a.says("security.lock", on=False).says("security.unlocks", by="voice").says("security.passcode").says("security.voice")
    assert len(a.events) == before and a.lock.enabled and a.lock.locked
    a.types(ANOTHER)
    assert a.passcode.opens(CODE) is True, "what is typed while she is locked is tried on the lock, and sets nothing"


def test_what_was_asked_for_can_be_called_off_and_runs_out_after_a_minute(device, capsys):
    a = device().says("security.passcode").types(CODE)
    a.says("security.cancel")
    assert a.asked()[0] == "" and not a.passcode.is_set()
    a.types(CODE)
    assert not a.passcode.is_set(), "what is typed after that is nobody's"

    a.says("security.passcode").seconds_pass(61)
    assert a.asked()[0] == "" and "[lock] The Security page: nothing came of what was asked for" in capsys.readouterr().out


def test_switched_on_with_nothing_to_open_her_she_asks_for_a_passcode(device):
    a = device().says("security.lock", on=True)
    assert a.asked()[0] == "new" and not a.lock.enabled
    a.types(CODE).types(CODE)
    assert a.lock.enabled and a.security()["lock"] is True


def test_the_first_passcode_does_not_switch_on_a_lock_the_user_switched_off(device):
    a = device(on=False).says("security.passcode").types(CODE).types(CODE)
    assert a.passcode.is_set() and not a.lock.enabled and a.security()["lock"] is False


def test_the_page_is_told_how_things_stand_when_it_asks(device):
    assert device().says("security.look").security() == {"lock": False, "unlocks": "voice", "passcode": False, "voice": False, "owner_only": False}
    both = device(on=True, voice=True, code=CODE, start=False).says("security.look").security()
    assert both == {"lock": True, "unlocks": "voice", "passcode": True, "voice": True, "owner_only": False}


def test_choosing_what_the_page_asks_for(device):
    a = device(on=True, voice=True, code=CODE).hears()
    a.says("security.unlocks", by="passcode")
    assert a.asked() == ("prove", "voice", "", False) and a.listens(), "shown by what opens her now: her voice"
    a.hears(hers=False)
    assert a.asked() == ("prove", "voice", "Voice not recognized", True) and a.lock.unlocks == "voice"
    a.hears()
    assert a.asked()[0] == "" and not a.listens()
    assert a.lock.unlocks == a.security()["unlocks"] == "passcode"
    assert json.loads((a.folder / "lock.json").read_text()) == {"enabled": True, "unlocks": "passcode"}
    a.says("security.unlocks", by="something else")
    assert a.lock.unlocks == "passcode"


def test_choosing_the_passcode_without_one_asks_for_one(device):
    a = device(on=True, voice=True).hears().says("security.unlocks", by="passcode").hears()
    assert a.asked()[0] == "new" and a.lock.unlocks == "voice", "until she has it, her voice is what opens her"
    a.types(CODE).types(CODE)
    assert a.lock.unlocks == "passcode"


def test_going_to_sleep_ends_what_the_security_page_was_asked_for(device):
    a = device(on=True, code=CODE).types(CODE).says("security.passcode").types(CODE)
    assert a.asked()[0] == "new"
    a.says("sleep.begin").says("sleep.wake").types(ANOTHER)
    assert a.asked()[0] == "" and a.page()[3] == "Wrong passcode", "what is typed now is tried on the lock"
    assert a.passcode.opens(CODE) is True


def test_what_the_lock_keeps_survives_a_restart_and_a_file_that_cannot_be_read_is_nothing_chosen(device, tmp_path):
    a = device(on=True, unlocks="passcode")
    a.kept.save()
    again = a.module.Kept(tmp_path / "lock.json")
    assert again.enabled is True and again.unlocks == "passcode"
    (tmp_path / "lock.json").write_text('{"enabled": "yes", "unlocks": "a key"}')
    odd = a.module.Kept(tmp_path / "lock.json")
    assert odd.enabled is None and odd.unlocks is None
    (tmp_path / "lock.json").write_text("[")
    assert a.module.Kept(tmp_path / "lock.json").enabled is None


# --- The Security page: learning the voice --------------------------------------------------

def learns(a, answers, wait=3.0):
    """Answer each thing she asks with the next of `answers` (seconds of speech, or None for nobody)
    until nothing more is asked for. Returns what the page was shown as she asked."""
    shown = []

    def asks():
        return len([said for said in a.all("security.asked") if said["step"] == "voice" and said["text"] != "Learning your voice"])

    for answer in answers:
        assert a.until(lambda: asks() > len(shown) or a.asked()[0] == "", wait), "she did not ask"
        if a.asked()[0] == "":
            break
        shown.append(a.asked()[2])
        a.says("tts.finished")
        if answer is not None:
            seconds, words = answer if isinstance(answer, tuple) else (answer, "")
            a.says("listener.vad", active=True).says("lock.heard", audio=recording(seconds), sr=RATE, text=words)
    assert a.until(lambda: a.asked()[0] == "" and a.lock._learning is None, wait), "the learning did not end"
    return shown


def asked_to_learn(device, **how):
    """A device that has a passcode (she learns no voice without one) and whose lock is switched off, asked
    to learn the voice: what opens her was shown, and she begins."""
    return device(on=False, code=CODE, **how).says("security.voice").types(CODE)


def test_she_learns_a_voice_from_three_things_she_asks_to_be_told(device, capsys):
    a = device(on=True, code=CODE).types(CODE)
    said_before = len(a.speaker.said)
    a.says("security.voice").types(CODE)
    shown = learns(a, [3.0, 3.0, 3.0])
    assert a.voices.enrolled == [("", [3.0, 3.0, 3.0], True)]
    assert a.kinds()[said_before:] == ["voice_first", "voice_next", "voice_next", "enrolled"]
    assert shown == a.speaker.said[said_before:said_before + 3], "the page shows what she asks"
    assert a.security() == {"lock": True, "unlocks": "voice", "passcode": True, "voice": True, "owner_only": False}
    assert not a.listens(), "the listener is the conversation's again"
    assert {"on": True, "words": True} in a.all("lock.listen"), "what was said to her needed no wake phrase"
    log = capsys.readouterr().out
    assert "[lock] A voice was learned from 9.0 s of speech in 3 recordings" in log
    assert NAME not in log and "Elena" not in log, "whose voice it is, is not the log's, nor the profile's"
    assert a.says("sleep.begin").lock.locked and a.says("sleep.wake").hears().last("lock.opened")["by"] == "voice"


@pytest.mark.parametrize("said", [
    "Can you repeat that?", "Say that again.", "What was that?", "Sorry?", "Pardon?", "Could you say that again, please?",
    "Sorry, I didn't catch that.", "Repeat the question.", "Aura, can you repeat the question please?", "Come again?",
    "I'm sorry, what did you say?", "One more time, please.", "Again?", "What?", "Sorry, could you repeat that once more?",
    "I didn\u2019t hear you. Say it again.", "Can I hear that again?",
])
def test_asked_to_say_it_again(device, said):
    assert device().module.asks_again(said)


@pytest.mark.parametrize("said", [
    "", "I had porridge and then I walked the dog again.", "This morning I got up at seven.",
    "I would say that it has been a quiet day.", "What I did yesterday was repeat the whole walk.",
    "Sorry, I had a late night, so I got up at ten and then went out again.",
    "We could not get the car to start, so we took the bus.", "Yes.", "Elena.", "I like to say it again and again.",
    "Once more I went to the shop.",
])
def test_something_told_her_is_not_a_request_to_say_it_again(device, said):
    assert not device().module.asks_again(said)


def test_asked_to_say_it_again_she_says_the_same_words_and_what_asked_is_no_sample(device, capsys):
    """The user at the Orin NX, 14 December: "can you repeat that" was taken for one of the three things told her."""
    a = asked_to_learn(device)
    shown = learns(a, [(1.2, "Can you repeat that?"), 3.0, 3.0, (1.5, "Sorry, say that again."), 3.0])
    assert a.voices.enrolled == [("", [3.0, 3.0, 3.0], True)], "three samples, and neither request among them"
    first, second, third = [text for text in dict.fromkeys(a.speaker.said[:-1])]
    assert a.speaker.said == [first, first, second, third, third, a.speaker.said[-1]]
    assert shown == [first, first, second, third, third], "the page shows the ask again as well"
    assert a.kinds()[-1] == "enrolled"
    log = capsys.readouterr().out
    assert log.count("[lock] Asked to say it again: she does, and what was said is not kept") == 2
    assert "repeat that" not in log and "say that again" not in log, "what was said to her is not in the log"


def test_asked_again_and_again_she_goes_on_to_the_next_thing(device, capsys):
    a = asked_to_learn(device)
    learns(a, [(1.0, "What?"), (1.0, "What?"), (1.0, "What?"), 3.0, 3.0, 3.0])
    assert a.speaker.said[:3] == [a.speaker.said[0]] * 3 and a.kinds()[3] == "voice_next"
    assert a.voices.enrolled == [("", [3.0, 3.0, 3.0], True)]
    assert "[lock] Asked to say it again once more: she goes on to the next" in capsys.readouterr().out


def test_a_sample_with_again_in_it_is_still_a_sample(device):
    a = asked_to_learn(device)
    learns(a, [(3.0, "I walked the dog again."), 3.0, 3.0])
    assert a.voices.enrolled == [("", [3.0, 3.0, 3.0], True)]


def test_to_prove_or_to_open_her_the_words_are_not_asked_for(device):
    a = device(on=True, voice=True)
    assert a.all("lock.listen")[-1] == {"on": True, "words": False}, "locked: what is said is not written down"
    a.hears().says("security.passcode")
    assert a.all("lock.listen")[-1] == {"on": True, "words": False}


# --- The user's name is typed ---------------------------------------------------------------

def test_the_name_typed_on_the_screen_is_the_one_the_app_has_and_is_not_in_the_log(device, capsys):
    a = device()
    a.module.state.active_user_name = None
    a.says("user.named", name="  Elena   Marsh ")
    assert a.module.state.active_user_name == "Elena Marsh"
    a.says("user.named", name="")
    assert a.module.state.active_user_name is None, "an empty one takes it away"
    log = capsys.readouterr().out
    assert "[lock] The user's name was set at the screen" in log and "taken away" in log and "Elena" not in log


def test_the_name_is_not_changed_while_she_is_locked_and_is_no_longer_than_sixty_letters(device):
    a = device(on=True, code=CODE)
    a.says("user.named", name="Somebody Else")
    assert a.module.state.active_user_name == NAME
    a.types(CODE).says("user.named", name="x" * 200).says("user.named", name=None)
    assert a.module.state.active_user_name == "x" * 60


def test_short_answers_are_asked_on_from_until_there_is_enough(device):
    a = asked_to_learn(device)
    learns(a, [1.5, 1.5, 1.5, 1.5, 1.5])
    assert a.voices.enrolled == [("", [1.5] * 4, True)], "six seconds of speech, in as many recordings as it took"
    assert a.kinds() == ["voice_first"] + ["voice_next"] * 3 + ["enrolled"]


def test_too_little_speech_in_six_answers_is_not_learned_from_and_she_says_so(device, capsys):
    a = asked_to_learn(device)
    learns(a, [0.5] * 8)
    assert a.voices.enrolled == [] and a.kinds() == ["voice_first"] + ["voice_next"] * 5 + ["not_enough"]
    assert a.security()["voice"] is False and not a.lock.enabled
    assert "3.0 s of speech in 6 recordings: too little to learn a voice from (6 s needed)" in capsys.readouterr().out


def test_when_nobody_answers_twice_running_no_voice_is_learned(device, monkeypatch, capsys):
    a = device(on=False, code=CODE)
    monkeypatch.setattr(a.module, "ANSWERED_WITHIN_S", 0.05)
    a.says("security.voice").types(CODE)
    learns(a, [3.0, None, None, 3.0])
    assert a.voices.enrolled == [] and a.kinds() == ["voice_first", "voice_next", "voice_next", "not_enough"]
    assert "[lock] Nobody went on: no voice was learned" in capsys.readouterr().out
    assert not a.listens()


def test_when_nobody_answers_at_all_she_asks_twice_and_says_no_more(device, monkeypatch):
    a = device(on=False, code=CODE)
    monkeypatch.setattr(a.module, "ANSWERED_WITHIN_S", 0.05)
    a.says("security.voice").types(CODE)
    learns(a, [None, None, 3.0])
    assert a.voices.enrolled == [] and a.kinds() == ["voice_first", "voice_next"]


def test_a_line_the_voice_never_says_does_not_hold_the_learning_for_ever(device, monkeypatch):
    a = device(on=False, code=CODE)
    monkeypatch.setattr(a.module, "SAID_WITHIN_S", 0.05)
    a.says("security.voice").types(CODE)
    assert a.until(lambda: a.asked()[0] == "" and a.lock._learning is None)
    assert a.voices.enrolled == []


def test_learning_is_called_off_from_the_page(device):
    a = asked_to_learn(device)
    assert a.until(lambda: a.asked()[0] == "voice")
    a.says("security.cancel")
    assert a.asked()[0] == "" and not a.listens()
    a.hears()
    time.sleep(0.05)
    assert a.voices.enrolled == [] and a.kinds() == ["voice_first"]


# The user at the Orin NX, 15 December, 22:21: when the voice is changed she should say that she has to be
# unlocked without the voice, by the passcode, before she learns a new one, and then listen for the voice.
# Until then the voice she knew was asked for (he said three things to it: 0.72, 0.63, 0.80), and let the
# new one in.

def test_learning_a_voice_anew_takes_the_passcode_first_and_she_says_so(device, capsys):
    a = device(on=True, voice=True, code=CODE).hears()
    said_before, compared = len(a.speaker.said), a.voices.compared
    a.says("security.voice")
    assert a.asked() == ("prove", "passcode", "", False), "the keypad, on a device whose page asks for the voice"
    assert a.kinds()[said_before:] == ["code_for_voice"] and not a.listens()
    assert "[lock] The Security page: a voice is to be learned anew, and the passcode is asked for first" in capsys.readouterr().out
    a.hears()
    time.sleep(0.05)
    assert a.asked()[0] == "prove" and a.lock._learning is None and a.voices.compared == compared, \
        "the voice she knows is not what lets the new one in, and is not compared"
    a.types(ANOTHER)
    assert a.asked() == ("prove", "passcode", "Wrong passcode", True) and a.lock._learning is None
    a.types(CODE)
    learns(a, [3.0, 3.0, 3.0])
    assert a.voices.enrolled == [("", [3.0, 3.0, 3.0], True)], "in place of the one before: one voice, one person"
    assert a.kinds()[said_before:] == ["code_for_voice", "voice_first", "voice_next", "voice_next", "enrolled"]
    assert "the voice she learned" not in capsys.readouterr().out


def test_a_voice_shown_a_moment_ago_does_not_stand_in_for_the_passcode_and_a_passcode_typed_then_does(device):
    a = device(on=True, voice=True, code=CODE).hears()
    a.says("security.lock", on=False)
    assert a.asked()[:2] == ("prove", "voice"), "anything else of the lock is as it was: what her page asks for"
    a.hears()
    assert a.asked()[0] == "" and not a.lock.enabled
    said_before = len(a.speaker.said)
    a.seconds_pass(5).says("security.voice")
    assert a.asked()[:2] == ("prove", "passcode") and a.kinds()[said_before:] == ["code_for_voice"]
    a.types(CODE)
    assert a.until(lambda: a.asked()[0] == "voice")
    a.says("security.cancel").seconds_pass(5).says("security.voice")
    assert a.until(lambda: a.asked()[0] == "voice" and len(a.speaker.said) == said_before + 3), "the passcode was typed a moment ago"
    assert a.kinds()[said_before:] == ["code_for_voice", "voice_first", "voice_first"]
    a.says("security.cancel").seconds_pass(a.module.PROVED_FOR_S).says("security.voice")
    assert a.asked()[:2] == ("prove", "passcode") and a.kinds()[-1] == "code_for_voice", "two minutes after it was"


# --- A new passcode asks for the one she has ---------------------------------------------------
# The user, 16 December, 03:09, asked whether it should: "yes of course". Until then it asked for what her
# page asks for: a voice that passed for her owner's gave her a new passcode, and with that passcode a new voice.

def test_a_new_passcode_takes_the_one_she_has_though_her_page_asks_for_the_voice(device, capsys):
    a = device(on=True, voice=True, code=CODE).hears()
    said_before, compared = len(a.speaker.said), a.voices.compared
    capsys.readouterr()
    a.says("security.passcode")
    assert a.asked() == ("prove", "passcode", a.module.OLD_FIRST, False), "the keypad, and what it is for"
    assert not a.listens() and a.kinds()[said_before:] == [], "the keypad asks; she says nothing"
    assert "[lock] The Security page: a new passcode is wanted, and the one she has is asked for first" in capsys.readouterr().out
    a.hears()
    time.sleep(0.05)
    assert a.asked()[0] == "prove" and a.voices.compared == compared, "her owner's voice is not what gives her another"
    a.types(ANOTHER)
    assert a.asked() == ("prove", "passcode", "Wrong passcode", True) and a.passcode.opens(CODE) is True
    a.types(CODE)
    assert a.asked() == ("new", "passcode", "", False)
    a.types(ANOTHER).types(ANOTHER)
    assert a.asked()[0] == "" and a.passcode.opens(ANOTHER) is True and a.passcode.opens(CODE) is False
    said = capsys.readouterr().out
    assert "[lock] She has a new passcode" in said and CODE not in said and ANOTHER not in said


def test_a_voice_shown_a_moment_ago_does_not_stand_in_for_the_old_passcode_and_one_typed_then_does(device):
    a = device(on=True, voice=True, code=CODE).hears()
    a.says("security.lock", on=False).hears()
    assert a.asked()[0] == "" and not a.lock.enabled, "anything else of the lock is as it was: what her page asks for"
    a.seconds_pass(5).says("security.passcode")
    assert a.asked()[:3] == ("prove", "passcode", a.module.OLD_FIRST)
    a.types(CODE)
    assert a.asked()[0] == "new"
    a.says("security.cancel").seconds_pass(5).says("security.passcode")
    assert a.asked()[0] == "new", "the one she has was typed a moment ago"
    a.says("security.cancel").seconds_pass(a.module.PROVED_FOR_S).says("security.passcode")
    assert a.asked()[:3] == ("prove", "passcode", a.module.OLD_FIRST), "two minutes after it was"


@pytest.mark.parametrize("has", [dict(code=CODE), dict(unlocks="passcode", voice=True, code=CODE)])
def test_where_her_page_asks_for_the_passcode_a_new_one_says_which_is_wanted(device, has):
    a = device(on=True, **has).types(CODE)
    a.says("security.passcode")
    assert a.asked() == ("prove", "passcode", a.module.OLD_FIRST, False)
    a.says("security.cancel").says("security.lock", on=False)
    assert a.asked() == ("prove", "passcode", "", False), "for anything else the page's own words"


def test_a_device_with_no_passcode_is_asked_for_none_before_its_first(device):
    """With a voice alone there is nothing else to show: the voice, as before. With neither, nothing."""
    a = device(on=True, voice=True).hears()
    a.says("security.passcode")
    assert a.asked() == ("prove", "voice", "", False) and a.listens()
    a.hears()
    assert a.asked() == ("new", "passcode", "", False)
    new = device(on=False)
    new.says("security.passcode")
    assert new.asked() == ("new", "passcode", "", False)


def test_what_her_page_asks_for_does_not_change_what_a_new_voice_asks_for(device):
    a = device(on=True, unlocks="passcode", voice=True, code=CODE).types(CODE)
    a.seconds_pass(a.module.PROVED_FOR_S).says("security.voice")
    assert a.asked()[:2] == ("prove", "passcode") and a.kinds()[-1] == "code_for_voice"


def test_the_first_voice_of_a_device_with_a_passcode_is_asked_for_as_it_was(device):
    """The page asks for the passcode, as for anything of the lock, and she says nothing of it."""
    a = device(on=True, code=CODE).types(CODE)
    said_before = len(a.speaker.said)
    a.says("security.voice")
    assert a.asked() == ("prove", "passcode", "", False) and a.kinds()[said_before:] == []


def test_choosing_the_voice_without_one_learns_it(device):
    a = device(on=True, code=CODE).types(CODE)
    a.says("security.unlocks", by="voice").types(CODE)
    learns(a, [3.0, 3.0, 3.0])
    assert a.security() == {"lock": True, "unlocks": "voice", "passcode": True, "voice": True, "owner_only": False}


def test_the_first_voice_does_not_switch_on_a_lock_the_user_switched_off(device):
    a = asked_to_learn(device)
    learns(a, [3.0, 3.0, 3.0])
    assert a.security()["voice"] is True and a.security()["lock"] is False


# --- No voice without a passcode ----------------------------------------------------------
# The user, 14 December, 14:43: "passcode must be set as part of setup wizard". A voice is never the only
# thing that opens her: three voices that are not hers shut the voice out, and then nothing else would.

@pytest.mark.parametrize("asks", [("security.voice", {}), ("security.unlocks", {"by": "voice"})])
def test_asked_to_learn_a_voice_with_no_passcode_she_asks_for_a_passcode_first(device, asks, capsys):
    a = device().says(asks[0], **asks[1])
    assert a.asked() == ("new", "passcode", a.module.PASSCODE_FIRST, False), "the page is told why the keypad is there"
    assert a.speaker.said == [] and a.lock._learning is None and not a.listens(), "and she has not begun"
    a.hears()
    assert a.voices.enrolled == [] and a.voices.compared == 0, "what is said meanwhile is nobody's sample"
    a.types(CODE)
    assert a.asked() == ("again", "passcode", "", False) and a.lock._learning is None
    a.types(CODE)
    assert a.passcode.opens(CODE) is True, "the passcode is set before a word is asked of the voice"
    assert a.security() == {"lock": True, "unlocks": "passcode", "passcode": True, "voice": False, "owner_only": False}, \
        "and the page is told she has one before the voice is begun: the learning may come to nothing"
    learns(a, [3.0, 3.0, 3.0])
    assert a.voices.enrolled == [("", [3.0, 3.0, 3.0], True)]
    assert a.security() == {"lock": True, "unlocks": "voice", "passcode": True, "voice": True, "owner_only": False}
    log = capsys.readouterr().out
    assert "[lock] No voice is learned on a device without a passcode: a new passcode is asked for first" in log
    assert log.index("She has a new passcode") < log.index("A voice was learned") and CODE not in log


def test_the_voice_follows_a_passcode_that_was_typed_differently_the_second_time(device):
    a = device().says("security.voice").types(CODE).types(ANOTHER)
    assert a.asked() == ("new", "passcode", "They were not the same. Try again", True) and not a.lock.coded
    a.types(CODE).types(CODE)
    learns(a, [3.0, 3.0, 3.0])
    assert a.lock.coded and a.lock.voiced


def test_a_voice_called_off_after_its_passcode_leaves_the_passcode_and_the_page_knows(device):
    a = device().says("security.voice").types(CODE).types(CODE)
    assert a.until(lambda: a.asked()[0] == "voice")
    a.says("security.cancel")
    assert a.asked()[0] == "" and a.lock.coded and not a.lock.voiced
    assert a.security()["passcode"] is True and a.security()["voice"] is False
    assert a.says("sleep.begin").lock.locked and a.types(CODE).last("lock.opened")["by"] == "passcode"


@pytest.mark.parametrize("how", ["called off", "left until it ran out", "something else was tapped"])
def test_a_passcode_step_that_came_to_nothing_is_followed_by_no_voice(device, how):
    a = device().says("security.voice").types(CODE)
    if how == "called off":
        a.says("security.cancel")
    elif how == "left until it ran out":
        a.seconds_pass(a.module.STEP_FOR_S + 1)
    else:
        a.says("security.lock", on=False)
    assert not a.lock.coded and not a.lock.voiced and a.asked()[0] == ""
    a.says("security.passcode").types(CODE).types(CODE)
    assert a.lock.coded and a.asked()[0] == "", "a passcode asked for on its own is a passcode and no more"
    time.sleep(0.05)
    assert a.lock._learning is None and a.speaker.said == [] and a.voices.enrolled == []


def test_a_device_with_a_voice_and_no_passcode_goes_on_as_it_was_and_the_log_says_so(device, capsys):
    """One set up before the passcode came first, or whose passcode file is gone."""
    a = device(on=True, voice=True)
    assert "[lock] She has learned a voice and has no passcode" in capsys.readouterr().out
    assert a.started_locked and a.page()[2] == "voice"
    for _ in range(a.module.VOICES_AT_MOST + 1):
        a.hears(hers=False)
    assert a.lock.locked and a.listens() and a.page()[2] == "voice", "the voice is not shut out: nothing else opens her"
    assert a.hears().last("lock.opened")["by"] == "voice"
    a.says("security.voice")
    assert a.asked()[:2] == ("prove", "voice") and "code_for_voice" not in a.kinds(), "she has no passcode to ask for"
    a.hears()
    assert a.asked() == ("new", "passcode", a.module.PASSCODE_FIRST, False), "learned anew, the passcode comes first too"
    a.says("security.cancel")
    assert a.voices.enrolled == [] and a.lock.voiced, "and the voice she has is left as it is"
    a.says("security.passcode").hears().types(CODE).types(CODE)
    assert a.security() == {"lock": True, "unlocks": "voice", "passcode": True, "voice": True, "owner_only": False}


@pytest.mark.parametrize("has", [dict(code=CODE), dict(voice=True, code=CODE), dict()])
def test_a_device_with_a_passcode_or_with_nothing_has_no_such_line_in_the_log(device, has, capsys):
    device(on=True, **has)
    assert "has no passcode" not in capsys.readouterr().out


def test_nothing_the_page_asks_takes_a_passcode_away(device):
    """It is replaced by another, and that is all: the lock has no way to forget it."""
    source = (REPO / "aura" / "boot" / "lock.py").read_text()
    assert ".forget(" not in source and "passcode.json" not in source
    a = device(on=True, voice=True, code=CODE).hears()
    for event, said in (("security.lock", {"on": False}), ("security.unlocks", {"by": "voice"}),
                        ("security.unlocks", {"by": "passcode"}), ("security.unlocks", {"by": ""}),
                        ("security.passcode", {}), ("security.code", {"code": ""}), ("security.code", {"code": None}),
                        ("security.cancel", {}), ("security.passcode", {}), ("security.code", {"code": "12"}),
                        ("security.cancel", {}), ("security.lock", {"on": True})):
        a.says(event, **said)
        assert a.lock.coded and a.passcode.opens(CODE) is True, f"after {event} {said}"


def test_a_voice_that_cannot_be_learned_ends_the_learning_and_says_why(device, capsys):
    a = device(on=False, code=CODE)
    a.voices.enroll = lambda *given, **how: (_ for _ in ()).throw(RuntimeError("No speech detected"))
    a.says("security.voice").types(CODE)
    learns(a, [3.0, 3.0, 3.0])
    assert "[lock] The voice could not be learned: RuntimeError: No speech detected" in capsys.readouterr().out
    assert a.security()["voice"] is False


# --- Her lines ---------------------------------------------------------------------------

def test_every_line_the_lock_says_is_of_a_kind_there_is_and_passes_its_own_test(monkeypatch):
    monkeypatch.syspath_prepend(str(REPO / "aura"))
    engine = importlib.import_module("boot.conversation_engine")
    source = (REPO / "aura" / "boot" / "lock.py").read_text()
    said = set(re.findall(r'_say\("([a-z_]+)"', source)) | set(re.findall(r'said="([a-z_]+)"', source))
    assert said and said <= set(engine.LINES), "every kind said is there"
    boot = (REPO / "aura" / "boot" / "orchestrator.py").read_text()
    assert set(re.findall(r'line\("([a-z_]+)"', boot)) == {"starting"}, "her first line is the boot's (test_boot_intro.py)"
    assert set(engine.LINES) - {"starting"} <= set(re.findall(r'"([a-z_]+)"', source)), "and every kind there is said"
    for kind, (pool, passes, spare) in engine.LINES.items():
        assert len(pool) >= 3 and all(passes(text) and engine.plain(text) for text in (*pool, spare)), kind
        assert "{" not in "".join(pool), f"{kind}: no line has a name in it"
    for text in engine.UNLOCK_CODE:
        assert "passcode" in text and "screen" in text and not re.search(r"\d", text)
    assert engine.line("unlock_code", not_these=engine.UNLOCK_CODE[:-1]) == engine.UNLOCK_CODE[-1]


@pytest.fixture
def lines(monkeypatch):
    monkeypatch.syspath_prepend(str(REPO / "aura"))
    return importlib.import_module("boot.conversation_engine")


def test_a_line_is_one_or_two_short_sentences_in_ordinary_letters(lines):
    assert lines.plain("Say a few words so I can hear that it's you.")
    for not_plain in ["", "One. Two. Three.", "No end", "Say a sentence \U0001F600.", "Sure! Here is a prompt: say your name.",
                      "Say a sentence.\nThen another.", "**Say** a sentence.", 'She said "hello".', "Say 3 words.",
                      "Say a sentence [warmly].", " Say a sentence.", "Say " + "a very " * 12 + "long sentence.",
                      "Output ONLY the question, under 22 words, no preamble, no quotes, no markdown, and vary your style each time.",
                      "<think>What is your name?"]:
        assert not lines.plain(not_plain), not_plain


def test_each_kind_of_line_says_the_thing_it_is_for(lines):
    assert lines.asks_for_the_voice("Now I'll learn your voice. Tell me about your day.")
    assert not lines.asks_for_the_voice("Pineapple on pizza, yes or no?")
    assert not lines.asks_for_the_voice("Tell me about your day.")
    assert lines.asks_to_unlock("Say a sentence so I know it's you.") and not lines.asks_to_unlock("Good to see you again.")
    assert lines.asks_for_the_passcode("Enter your passcode on the screen.")
    assert not lines.asks_for_the_passcode("Tell me your passcode."), "it is typed, never said"
    assert not lines.asks_for_the_passcode("Say a sentence so I know it's you.")
    assert lines.asks_for_the_passcode_before_a_voice("Before I learn a new voice, enter your passcode on the screen.")
    for not_it in ("Enter your passcode on the screen.", "I'm locked. Enter your passcode on the screen before your voice.",
                   "Say a sentence first. Then enter your passcode on the screen for a new voice.",
                   "I don't know that voice. Enter your passcode on the screen first."):
        assert not lines.asks_for_the_passcode_before_a_voice(not_it), not_it
    assert not set(lines.CODE_FOR_VOICE) & {text for kind, (pool, _, _) in lines.LINES.items()
                                            if kind != "code_for_voice" for text in pool}
    assert lines.says_it_is_not_her("I don't know that voice.") and not lines.says_it_is_not_her("Welcome back.")


def test_a_line_that_fails_is_not_said_and_another_is_taken(lines, monkeypatch):
    good = "Say a sentence so I can hear your voice."
    monkeypatch.setitem(lines.LINES, "unlock_ask", (["What's percolating?", good, "You have awakened \U0001F31F."],
                                                   lines.asks_to_unlock, "Say a sentence so I know it's you."))
    assert {lines.line("unlock_ask") for _ in range(40)} == {good}
    monkeypatch.setitem(lines.LINES, "unlock_ask", (["What's percolating?"], lines.asks_to_unlock, "Say a sentence so I know it's you."))
    assert lines.line("unlock_ask") == "Say a sentence so I know it's you."


def test_the_wording_changes_and_is_not_said_twice_while_there_is_another(lines):
    assert len({lines.line("unlock_ask") for _ in range(200)}) == len(lines.UNLOCK_ASKS) >= 8
    said = []
    for _ in lines.VOICE_NEXT:
        said.append(lines.line("voice_next", not_these=said))
    assert sorted(said) == sorted(lines.VOICE_NEXT)
    assert lines.line("voice_next", not_these=said) in lines.VOICE_NEXT, "when all have been said, one is said again"


def test_the_model_is_not_asked_for_a_line_and_nobody_is_asked_their_name(lines):
    source = "".join((REPO / "aura" / "boot" / file).read_text() for file in ("conversation_engine.py", "lock.py"))
    assert "chat_direct" not in source and not re.search(r"\bllm_engine\b|\.llm\b|\bimport llm\b|\bfrom llm\b", source)
    assert not re.search(r"^\s*(from|import) (speech|llm)\b", source, re.M), "what is said to the lock is not written down"
    for gone in ("name_in", "says_yes", "says_no", "asks_the_name"):
        assert not hasattr(lines, gone), "the name is typed (the upload page, the wizard), not asked for aloud"


# --- The voice she learned (aura/boot/enrollment.py) ---------------------------------------

def voice(degrees: float, seconds: float = 4.0) -> np.ndarray:
    """A recording whose voice points `degrees` round: two voices are as alike as the cosine between them."""
    sound = np.zeros(int(RATE * seconds), dtype=np.float32)
    sound[:2] = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
    return sound


@pytest.fixture
def voices(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(REPO / "aura"))
    monkeypatch.delitem(sys.modules, "boot.enrollment", raising=False)
    module = importlib.import_module("boot.enrollment")
    monkeypatch.setattr(module, "VOICE_PROFILES_DIR", tmp_path / "voice_profiles")
    monkeypatch.setattr(module.VoiceEnrollment, "_speech", lambda self, audio, rate: audio)
    monkeypatch.setattr(module.VoiceEnrollment, "_embed", lambda self, speech: speech[:2] / np.linalg.norm(speech[:2]))
    monkeypatch.setattr(module.VoiceEnrollment, "_get_model", lambda self: None)       # onnxruntime is the board's
    return module


def test_she_learns_one_voice_and_no_second(voices, tmp_path, capsys):
    kept = voices.VoiceEnrollment()
    assert kept.is_first_boot()
    user = kept.enroll("Elena Marsh", voice(0))
    assert not kept.is_first_boot()
    with pytest.raises(voices.OneUserOnly):
        kept.enroll("Jonah Marsh", voice(90))
    again = voices.VoiceEnrollment()                 # the next start
    assert not again.is_first_boot() and again.get_name(user) == "Elena Marsh"
    with pytest.raises(voices.OneUserOnly):
        again.enroll("Jonah Marsh", voice(90))
    assert len(list((tmp_path / "voice_profiles").glob("*_voice.npy"))) == 1
    assert not list((tmp_path / "voice_profiles").glob("*_embedding.npy")), "that was the model before's"
    said = capsys.readouterr().out
    assert "[enrollment] Learned a voice from 1 recordings" in said and "Elena" not in said and "Jonah" not in said


def test_a_voice_learned_anew_takes_the_place_of_the_one_before(voices, tmp_path, capsys):
    kept = voices.VoiceEnrollment()
    old = kept.enroll("Elena Marsh", voice(0), more=[voice(10)])
    new = kept.enroll("Elena Marsh", voice(90), more=[voice(80), voice(100)], anew=True)
    folder = tmp_path / "voice_profiles"
    assert [file.name for file in folder.glob("*_voice.npy")] == [f"{new}_voice.npy"]
    assert [file.name for file in folder.glob("*_samples")] == [f"{new}_samples"], "the old recordings are gone too"
    assert kept.compare(voice(0)).user_id is None and kept.compare(voice(90)).user_id == new
    again = voices.VoiceEnrollment()
    assert again.compare(voice(90)).user_id == new and again.get_name(old) is None
    assert f"[enrollment] Forgot the voice learned before ({old})" in capsys.readouterr().out


def test_a_voice_that_cannot_be_learned_anew_leaves_the_one_before(voices, monkeypatch):
    kept = voices.VoiceEnrollment()
    old = kept.enroll("", voice(0))
    with monkeypatch.context() as broken:
        broken.setattr(voices.VoiceEnrollment, "_embed", lambda self, speech: (_ for _ in ()).throw(RuntimeError("no speech")))
        with pytest.raises(RuntimeError):
            kept.enroll("", voice(90), anew=True)
    assert kept.compare(voice(0)).user_id == old
    assert not kept.is_first_boot() and old in kept._embeddings


def test_a_voice_is_hers_at_the_score_the_config_says_and_over(voices, monkeypatch):
    monkeypatch.setattr(voices, "EMBEDDING_MATCH_THRESHOLD", 0.75)
    kept = voices.VoiceEnrollment()
    user = kept.enroll("", voice(0))
    near = kept.compare(voice(30))                      # cos 30° is 0.87
    assert near.user_id == user and near.score == pytest.approx(0.866, abs=0.001) and near.speech_s == 4.0
    far = kept.compare(voice(60))                       # cos 60° is 0.5
    assert far.user_id is None and far.score == pytest.approx(0.5, abs=0.001)
    assert kept.identify(voice(30)) == (user, pytest.approx(0.866, abs=0.001))
    assert kept.identify(voice(60)) == (None, pytest.approx(0.5, abs=0.001))


def test_the_score_a_voice_must_reach_is_cam_plus_pluss_and_waits_for_a_second_live_voice():
    """0.50, from the sound kept at the Orin NX on 15 December: his whole sentences 0.51 and over, the
    highest of the Mac's voices 0.45. Until 16 December it was 0.75, his word, for resemblyzer's numbers,
    which are another scale. No second person's voice, live, has been held against his."""
    config = (REPO / "aura" / "core" / "config.py").read_text()
    line = next(line for line in config.splitlines() if line.startswith("EMBEDDING_MATCH_THRESHOLD"))
    assert re.match(r"EMBEDDING_MATCH_THRESHOLD = 0\.50\b", line) and "PENDING" in line
    about = config[:config.index(line)].rsplit("\n\n", 1)[-1]
    assert "CAM++" in about and "0.45" in about and "0.51" in about


def test_less_than_a_second_of_speech_is_not_compared(voices):
    kept = voices.VoiceEnrollment()
    kept.enroll("", voice(0))
    heard = kept.compare(voice(0, seconds=0.7))
    assert (heard.user_id, heard.score) == (None, None) and heard.speech_s == pytest.approx(0.7)
    assert voices.VoiceEnrollment().compare(voice(0, seconds=0.7)).score is None
    assert kept.identify(voice(0, seconds=0.7)) == (None, 0.0)


def test_with_no_voice_learned_nothing_is_hers(voices):
    assert voices.VoiceEnrollment().compare(voice(0)) == voices.Heard(None, None, 4.0)


def test_the_voice_is_the_middle_of_the_recordings_it_was_learned_from(voices, tmp_path):
    kept = voices.VoiceEnrollment()
    user = kept.enroll("", voice(0), more=[voice(40), voice(80)])
    assert kept.compare(voice(40)).score == pytest.approx(1.0, abs=0.001)
    assert kept.compare(voice(0)).score == pytest.approx(math.cos(math.radians(40)), abs=0.001)
    assert len(list((tmp_path / "voice_profiles" / f"{user}_samples").glob("*.npy"))) == 3


def test_torch_is_loaded_before_resemblyzer():
    """On the Orin NX `import resemblyzer` alone ends with "libtorch_cpu.so: undefined symbol: sbgemm_": it
    imports scipy first, whose BLAS library torch cannot use. With torch imported first both load.
    resemblyzer is what takes the speech out of a recording; its model is not loaded any more."""
    source = (REPO / "aura" / "boot" / "enrollment.py").read_text()
    tree = ast.parse(source)
    imports = [(node.lineno, ast.unparse(node)) for node in ast.walk(tree)
               if isinstance(node, (ast.Import, ast.ImportFrom)) and ("torch" in ast.unparse(node) or "resemblyzer" in ast.unparse(node))]
    assert [text for _, text in sorted(imports)] == ["import torch", "from resemblyzer import preprocess_wav"]
    speech = next(node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == "_speech")
    assert [ast.unparse(line) for line in speech.body[1:3]] == ["import torch", "from resemblyzer import preprocess_wav"]
    assert "VoiceEncoder" not in source


# --- The model that tells voices apart is CAM++, and a voice learned before it is made anew ---

def learned_with_the_model_before(folder, user="a1b2c3d4e5f6", recordings=(0, 40, 80), rate=None):
    """data/voice_profiles/ as a board has it that learned its voice before 16 December."""
    folder.mkdir(parents=True, exist_ok=True)
    np.save(str(folder / f"{user}_embedding.npy"), np.full(256, 1 / 16, np.float32))
    (folder / f"{user}_samples").mkdir()
    for number, degrees in enumerate(recordings):
        np.save(str(folder / f"{user}_samples" / f"enroll_1765800000_{number}.npy"), voice(degrees))
    about = {"name": "Elena Marsh", "created": "2026-12-15T22:20:00", "embedding_file": f"{user}_embedding.npy"}
    (folder / "profiles.json").write_text(json.dumps({user: {**about, **({"rate": rate} if rate else {})}}))
    return user


def test_a_voice_learned_with_the_model_before_is_made_anew_from_its_recordings(voices, tmp_path, capsys):
    """Her owner does not say his three things again: the board kept them."""
    folder = tmp_path / "voice_profiles"
    user = learned_with_the_model_before(folder)
    before = (folder / f"{user}_embedding.npy").read_bytes()
    kept = voices.VoiceEnrollment()
    assert not kept.is_first_boot() and not list(folder.glob("*_voice.npy")), "nothing is made until it is wanted"
    heard = kept.compare(voice(40))
    assert heard.user_id == user and heard.score == pytest.approx(1.0, abs=0.001), "the middle of the three"
    assert kept.compare(voice(130)).user_id is None
    index = json.loads((folder / "profiles.json").read_text())[user]
    assert index["voice"] == {"model": "cam++", "file": f"{user}_voice.npy"} and index["name"] == "Elena Marsh"
    assert index["embedding_file"] == f"{user}_embedding.npy" and (folder / f"{user}_embedding.npy").read_bytes() == before, \
        "the model before's numbers are as they were: a pack that is put back still has its voice"
    assert len(list((folder / f"{user}_samples").glob("*.npy"))) == 3
    said = capsys.readouterr().out
    assert said.count("[enrollment] The voice was learned with another model: its numbers were made anew from 3 of the 3 "
                      "recordings it was learned from") == 1
    assert user not in said and "Elena" not in said

    again = voices.VoiceEnrollment()                # the next start: they are there, and nothing is made
    assert again.compare(voice(40)).user_id == user and "made anew" not in capsys.readouterr().out


def test_the_voice_is_made_anew_when_the_model_is_loaded_before_anything_is_said(voices, tmp_path, monkeypatch, capsys):
    folder = tmp_path / "voice_profiles"
    user = learned_with_the_model_before(folder)

    class AModel:
        def numbers(self, speech):
            return np.ones(4)
    kept = voices.VoiceEnrollment()
    monkeypatch.setattr(kept, "_get_model", lambda: AModel())
    assert kept.warm_up() >= 0
    assert (folder / f"{user}_voice.npy").exists() and "made anew from 3 of the 3" in capsys.readouterr().out


def test_a_voice_whose_recordings_are_gone_is_not_compared_and_can_be_learned_anew(voices, tmp_path, capsys):
    folder = tmp_path / "voice_profiles"
    user = learned_with_the_model_before(folder, recordings=())
    kept = voices.VoiceEnrollment()
    with pytest.raises(voices.NothingToCompareWith):
        kept.compare(voice(0))
    assert kept.compare(voice(0, seconds=0.5)) == voices.Heard(None, None, 0.5), "too little to tell is still that"
    said = capsys.readouterr().out
    assert said.count("[enrollment] The voice was learned with another model, and the recordings it was learned from are "
                      "not there: no voice opens her until it is learned anew") == 1, "said once, not at every voice"
    assert not kept.is_first_boot(), "she has an owner, whose passcode opens her"
    with pytest.raises(voices.NothingToCompareWith):
        voices.VoiceEnrollment().compare(voice(0))
    new = kept.enroll("", voice(0), anew=True)
    assert kept.compare(voice(0)).user_id == new and not list(folder.glob(f"{user}*"))


def test_recordings_that_give_no_numbers_leave_her_without_a_voice_to_compare(voices, tmp_path, monkeypatch, capsys):
    folder = tmp_path / "voice_profiles"
    learned_with_the_model_before(folder)
    monkeypatch.setattr(voices.VoiceEnrollment, "_embed", lambda self, speech: (_ for _ in ()).throw(ValueError("too little")))
    with pytest.raises(voices.NothingToCompareWith):
        voices.VoiceEnrollment().compare(voice(0))
    assert "none of the 3 recordings it was learned from gave numbers" in capsys.readouterr().out
    assert not list(folder.glob("*_voice.npy"))


def test_a_model_that_does_not_load_is_asked_for_again_and_makes_nothing(voices, tmp_path, monkeypatch, capsys):
    """The model's file is not on the board: whoever asked says so, each time, and the recordings wait."""
    folder = tmp_path / "voice_profiles"
    user = learned_with_the_model_before(folder)
    kept = voices.VoiceEnrollment()
    with monkeypatch.context() as missing:
        missing.setattr(kept, "_get_model", lambda: (_ for _ in ()).throw(FileNotFoundError("no model file")))
        for _ in range(2):
            with pytest.raises(FileNotFoundError):
                kept.compare(voice(40))
        with pytest.raises(FileNotFoundError):
            kept.warm_up()
    assert capsys.readouterr().out == "" and not list(folder.glob("*_voice.npy"))
    monkeypatch.setattr(kept, "_get_model", lambda: None)
    assert kept.compare(voice(40)).user_id == user, "with the file there, at the next voice"


def test_the_recordings_are_read_at_the_rate_they_were_learned_at(voices, tmp_path, monkeypatch):
    folder = tmp_path / "voice_profiles"
    learned_with_the_model_before(folder, rate=48000)
    rates = []
    monkeypatch.setattr(voices.VoiceEnrollment, "_speech", lambda self, audio, rate: (rates.append(rate), audio)[1])
    voices.VoiceEnrollment().compare(voice(0), 16000)
    assert rates == [16000, 48000, 48000, 48000]
    kept = voices.VoiceEnrollment()
    user = kept.enroll("", voice(0), 16000, anew=True)
    assert json.loads((folder / "profiles.json").read_text())[user]["rate"] == 16000


def test_a_voice_learned_now_says_which_models_numbers_it_has(voices, tmp_path):
    kept = voices.VoiceEnrollment()
    user = kept.enroll("", voice(0), more=[voice(10)])
    index = json.loads((tmp_path / "voice_profiles" / "profiles.json").read_text())[user]
    assert index["voice"] == {"model": voices.MODEL_NAME, "file": f"{user}_voice.npy"} and "embedding_file" not in index
    other = dict(index, voice={"model": "another", "file": f"{user}_voice.npy"})
    (tmp_path / "voice_profiles" / "profiles.json").write_text(json.dumps({user: other}))
    again = voices.VoiceEnrollment()
    assert again._embeddings == {} and again._to_make == {user}, "numbers of another model's are not compared with this one's"
    assert again.compare(voice(5)).user_id == user, "they are made anew from the recordings"


def test_the_numbers_are_the_models_and_too_little_speech_gives_none():
    """`_embed` is the one place the model is asked, and the tests here stand in for it: read."""
    source = (REPO / "aura" / "boot" / "enrollment.py").read_text()
    embed = source[source.index("    def _embed("):source.index("    def warm_up(")]
    assert "self._get_model().numbers(speech)" in embed and "raise ValueError" in embed
    get = source[source.index("    def _get_model("):source.index("    def _speech(")]
    assert "from boot.voice_model import MODEL_PATH, Model" in get and "Model(MODEL_PATH)" in get
    assert "embed_utterance" not in source


def test_a_voice_that_opens_her_does_not_move_what_the_next_is_compared_with():
    assert "deepen_profile(" not in (REPO / "aura" / "boot" / "lock.py").read_text()


# --- Where it stands in the app ---------------------------------------------------------------

def test_the_lock_is_the_apps_and_not_the_boots():
    """The boot loads the models and asks nobody anything; the app has the lock from before the boot,
    and holds the welcome back until she is opened."""
    app = (REPO / "aura" / "aura.py").read_text()
    assert app.index("lock = Lock()") < app.index("orchestrator.start()"), "the model that tells voices apart loads meanwhile"
    assert "started_locked = lock is not None and lock.start(speaker)" in app
    assert 'bus.once("lock.opened", _welcome)' in app
    assert 'if state.setup_done:' in app and 'bus.once("setup.done", _say_the_welcome)' in app
    boot = (REPO / "aura" / "boot" / "orchestrator.py").read_text()
    for gone in ("voice_lock", "enrollment", "capture_utterance", "wait_for_mic", "VOICE_ENROLLMENT_ENABLED", "boot.unlocked"):
        assert gone not in boot, gone
    assert not (REPO / "aura" / "boot" / "voice_lock.py").exists()


def test_nothing_of_the_lock_prints_what_was_typed_or_who_it_is():
    for file in ("lock.py", "passcode.py"):
        source = (REPO / "aura" / "boot" / file).read_text()
        for printed in re.findall(r"print\((.*?)\)\n", source, re.S):
            assert not re.search(r"\{(code|name|self\._new|typed)\b", printed), f"{file}: {printed[:80]}"
            assert "active_user_name" not in printed, file


# --- Her owner's voice, where she is open: the wake phrase, what follows it, and a reply --------
#
# The user, 15 December: friends talking in the room were recorded in the five seconds after her
# answer and answered for minutes, and a television's "hey mark" brought the lock's page up. The
# listener asks the lock whose each of the three is (speech/listener.py). One setting holds all three
# to her owner's voice, General's row "Only your voice" (16 December, 19:35: "this should also be a
# toggel in settings menu, myabe under general?"), and it is off until somebody switches it on (19:39:
# "leave gate swithed off for now").

THINGS = ("wake", "question", "reply")
ON, OFF = "[lock] Her owner's voice only, where she is open: on\n", "[lock] Her owner's voice only, where she is open: off\n"


def test_nothing_is_held_to_her_owners_voice_until_it_is_switched_on_and_the_lock_is_asked_all_the_same(device):
    """Off, whoever says the phrase wakes her and whoever asks is answered, as before. The listener is
    still told that she tells voices apart, and asks beside what it does, so the log has every score."""
    source = (REPO / "aura" / "boot" / "lock.py").read_text()
    assert '\nHELD_TO_HER_OWNER = ("wake", "question", "reply")' in source
    assert 'self.owner_only: bool = kept.get("owner_only") is True' in source, "off unless the file says that it is on"
    for how, voiced in ((dict(on=True, voice=True, code=CODE), True), (dict(on=False, voice=True, code=CODE), True),
                        (dict(on=True, unlocks="passcode", voice=True, code=CODE), True),
                        (dict(on=True, code=CODE), False), (dict(), False)):
        a = device(**how)
        assert a.lock.tells_voices_apart() is voiced, how
        assert [a.lock.holds(what) for what in THINGS] == [False, False, False], how
        assert a.says("security.look").security()["owner_only"] is False
    listener = (REPO / "aura" / "speech" / "listener.py").read_text()
    asks = listener[listener.index("    def _held("):listener.index("    def _is_his(")]
    assert "owner.holds(what)" in asks, "the listener holds a thing said to a voice only when the lock says so"


@pytest.mark.parametrize("how", [
    dict(on=True, voice=True, code=CODE),
    dict(on=False, voice=True, code=CODE),              # the lock switched off: it is still the voice she knows him by
    dict(on=True, unlocks="passcode", voice=True, code=CODE),
])
def test_switched_on_at_generals_row_all_three_are_held_to_her_owners_voice(device, how, capsys):
    a = device(**how)
    a.hears() if a.lock.locked and how.get("unlocks") != "passcode" else a.types(CODE)
    assert not a.lock.locked
    states, said = len(a.all("security.state")), list(a.speaker.said)
    capsys.readouterr()

    a.says("security.owner_only", on=True)
    assert [a.lock.holds(what) for what in THINGS] == [True, True, True]
    assert a.security()["owner_only"] is True and len(a.all("security.state")) == states + 1, "answered with how things stand"
    assert kept_in(a)["owner_only"] is True and capsys.readouterr().out.count(ON) == 1
    assert a.asked() == (None, None, None, None) or a.asked()[0] == "", "nothing is asked for first"
    assert a.speaker.said == said, "and she says nothing"

    a.says("security.owner_only", on=True)
    assert a.security()["owner_only"] is True and len(a.all("security.state")) == states + 2, "answered each time"
    assert ON not in capsys.readouterr().out, "as it was: the log says nothing"

    a.says("security.owner_only", on=False)
    assert [a.lock.holds(what) for what in THINGS] == [False, False, False] and a.security()["owner_only"] is False
    assert "owner_only" not in kept_in(a) and capsys.readouterr().out.count(OFF) == 1


def test_the_setting_holds_over_a_start_of_the_app_or_the_board(device, tmp_path):
    a = device(on=True, voice=True, code=CODE).hears().says("security.owner_only", on=True)
    assert a.kept.owner_only is True
    again = a.module.Lock(Voices(learned=True), a.passcode, a.module.Kept(tmp_path / "lock.json"), a.reset)
    try:
        assert [again.holds(what) for what in THINGS] == [True, True, True], "locked or not: it is of what is said to her open"
        states = len(a.all("security.state"))
        a.bus.emit("security.look")
        assert [said["owner_only"] for said in a.all("security.state")[states:]] == [True, True], "both locks of this test say so"
    finally:
        again.stop()
    (tmp_path / "lock.json").write_text('{"enabled": true, "owner_only": "yes"}')
    assert a.module.Kept(tmp_path / "lock.json").owner_only is False, "only what this wrote is on"


@pytest.mark.parametrize("how", [dict(on=True, code=CODE), dict()])
def test_a_device_that_has_learned_no_voice_has_nothing_to_hold_it_to(device, how, capsys):
    """General's row is not switched there (aura/screen/face.py); asked all the same, the lock answers as it was."""
    a = device(**how)
    a.types(CODE) if a.lock.locked else None
    a.says("security.owner_only", on=True)
    assert a.security()["owner_only"] is False and [a.lock.holds(what) for what in THINGS] == [False, False, False]
    assert not (a.folder / "lock.json").exists() or "owner_only" not in kept_in(a)
    log = capsys.readouterr().out
    assert ON not in log and "not changed, she has learned no voice to hold it to" in log


def test_a_setting_kept_from_before_holds_nothing_while_she_knows_no_voice(device):
    a = device(on=True, code=CODE, start=False)
    a.kept.owner_only = True
    assert a.lock.owner_only is False and a.says("security.look").security()["owner_only"] is False
    a.voices.learned = True
    assert a.lock.owner_only is True, "it is the voice it is held to"


def test_nothing_of_it_is_changed_while_she_is_locked(device, capsys):
    a = device(on=True, voice=True, code=CODE)
    a.says("security.owner_only", on=True)
    assert a.lock.locked and a.security()["owner_only"] is False and not a.lock.holds("reply")
    assert "not changed, she is locked" in capsys.readouterr().out
    a.hears().says("security.owner_only", on=True).says("sleep.begin").says("security.owner_only", on=False)
    assert a.lock.locked and a.security()["owner_only"] is True, "and not switched off by whoever is at a locked device"


def test_the_setting_is_in_the_locks_own_file_which_a_reset_erases(device):
    """Everything of the user's is erased, that file among it (tests/aura/test_reset.py): off, as on a new device."""
    a = device(on=True, voice=True, code=CODE).hears().says("security.owner_only", on=True)
    assert kept_in(a) == {"enabled": True, "unlocks": None, "owner_only": True}
    assert '"lock.json"' in (REPO / "aura" / "boot" / "reset.py").read_text()
    (a.folder / "lock.json").unlink()
    assert a.module.Kept(a.folder / "lock.json").owner_only is False


def test_switched_on_the_model_that_tells_voices_apart_is_loaded_at_once_and_at_the_next_start(device, capsys, tmp_path):
    """Held to his voice, the wake phrase waits for the answer: the model is not loaded at the first phrase."""
    loaded, log = "[lock] The model that tells voices apart is loaded (0.1 s)", []

    def said_so():
        log.append(capsys.readouterr().out)
        return loaded in "".join(log)

    a = device(on=False, voice=True, code=CODE)
    time.sleep(0.2)
    assert not said_so(), "the lock is switched off and nothing is held to his voice: nothing loads it"
    a.says("security.owner_only", on=True)
    assert a.until(said_so)
    del log[:]
    again = a.module.Lock(Voices(learned=True), a.passcode, a.module.Kept(tmp_path / "lock.json"), a.reset)
    try:
        assert a.until(said_so)
    finally:
        again.stop()


def test_generals_row_and_the_lock_on_one_bus(device, monkeypatch, capsys):
    """The screen's face (aura/screen/face.py, Aura UI's) asks as the page does, and the lock answers: the row
    is there once the lock has said how things stand, the switch stays where it was put, and the face is not
    left waiting for a lock that says nothing (it would put the switch back and say "Not changed")."""
    a = device(on=True, voice=True, code=CODE).hears()
    faces = importlib.import_module("screen.face")
    face = faces.Face(now=lambda: a.clock.now)
    face.on("boot.complete")
    face.on("wifi.networks", networks=[], cable=True)
    a.bus.on("security.state", lambda **said: face.on("security.state", **said))

    def asked():
        for event, said in face.asks():
            a.bus.emit(event, **said)

    assert face.shows()["gated"] is False, "nothing said yet: no row"
    face.open("settings")
    face.open("general")
    asked()
    assert (face.shows()["gated"], face.shows()["ownerOnly"]) == (True, False), "the row, off"
    face.answer_her_owner_only()
    asked()
    assert ON in capsys.readouterr().out and a.lock.holds("reply")
    a.clock.now += faces.OWNER_WITHIN_S + 1
    face.tick()
    assert (face.shows()["ownerOnly"], face.shows()["ownerWhy"]) == (True, ""), "it stays where he put it"
    face.answer_her_owner_only()
    asked()
    a.clock.now += faces.OWNER_WITHIN_S + 1
    face.tick()
    assert (face.shows()["ownerOnly"], face.shows()["ownerWhy"]) == (False, "") and not a.lock.holds("reply")
    assert OFF in capsys.readouterr().out


def test_the_less_speech_there_is_to_tell_by_the_less_like_his_voice_it_has_to_be(device):
    """A little speech scores lower in anybody's voice. The numbers are of the Orin NX's log of 16 and
    17 December, to begin with (his voice, one other person's, and the room's talk with him out of it). From a
    second on each is under the lowest his own had and over the highest another's had. For the phrase no number
    is: his lowest (0.18) is under the highest the room's talk had when the wake word went off on it (0.20). It
    is over all of the room's, and under all of his twenty-two but that one."""
    needed = device().module.needed
    assert [needed(seconds) for seconds in (0.4, 0.7, 0.99, 1.0, 1.5, 1.99, 2.0, 6.0)] == [
        0.22, 0.22, 0.22, 0.40, 0.40, 0.40, 0.40, 0.40]
    for seconds, his_lowest, the_others_highest in ((1.5, 0.52, 0.15), (3.0, 0.52, 0.15)):
        assert the_others_highest < needed(seconds) < his_lowest
    the_rooms, his = (0.20, 0.16, 0.13), (0.18, 0.25, 0.27)         # the highest of twenty-five, his lowest
    assert max(the_rooms) < needed(0.7) < his[1] and not his[0] >= needed(0.7)
    source = (REPO / "aura" / "boot" / "lock.py").read_text()
    assert "NEEDS = ((1.0, 0.40), (TELLS_FROM_S, 0.22))" in source and "\nTELLS_FROM_S = 0.4\n" in source


@pytest.mark.parametrize("what, says", [("wake", "The wake phrase"), ("question", "What followed the wake phrase"),
                                        ("reply", "A reply with no wake phrase")])
@pytest.mark.parametrize("held", [True, False])
def test_a_thing_said_to_her_open_is_hers_only_in_the_voice_she_learned(device, capsys, monkeypatch, what, says, held):
    a = device(on=True, voice=True, code=CODE).types(CODE)
    a.says("security.owner_only", on=held)
    assert a.lock.holds(what) is held
    events, compared, said = len(a.events), a.voices.compared, list(a.speaker.said)
    end = "" if held else "; nothing is held to it"
    capsys.readouterr()

    assert a.lock.is_hers(what, recording(3.0), RATE) is True
    assert re.search(rf"\[lock\] {says}: the voice she learned "
                     rf"\(score 0\.91, 0\.40 needed; 3\.0 s of speech, compared in \d+\.\d\d s\){end}\n", capsys.readouterr().out)
    assert a.lock.is_hers(what, recording(3.0, hers=False), RATE) is False
    assert f"[lock] {says}: not the voice she learned (score 0.31, 0.40 needed; 3.0 s of speech, " in capsys.readouterr().out
    assert a.lock.is_hers(what, recording(0.7, hers=False), RATE) is True, "with so little speech less is asked"
    assert f"[lock] {says}: the voice she learned (score 0.31, 0.22 needed; 0.7 s of speech, " in capsys.readouterr().out
    assert a.lock.is_hers(what, recording(0.3), RATE) is None
    assert f"[lock] {says}: 0.3 s of speech, too little to tell whose voice it is\n" in capsys.readouterr().out
    assert a.voices.compared == compared + 4 and a.voices.enough == [a.module.TELLS_FROM_S] * 4
    assert len(a.events) == events and a.speaker.said == said, "nothing is said on the bus or aloud: nobody tried to open her"


def test_what_opens_her_still_takes_a_second_of_speech_and_its_own_number(device):
    """Less is asked of the phrase, which opens nothing. The lock's page is as it was."""
    a = device(on=True, voice=True, code=CODE)
    a.hears(0.7)
    assert a.lock.locked and a.voices.enough == [None], "0.7 s of his voice does not open her"
    a.hears(3.0)
    assert not a.lock.locked


def test_things_said_in_other_voices_do_not_count_as_tries_to_open_her(device):
    a = device(on=True, voice=True, code=CODE).types(CODE)
    for _ in range(a.module.VOICES_AT_MOST + 2):
        for what in THINGS:
            assert a.lock.is_hers(what, recording(3.0, hers=False), RATE) is False
    a.says("sleep.begin")
    assert a.lock.locked and a.kept.passcode_only is not True
    a.says("listener.wake").hears()
    assert not a.lock.locked, "her voice still opens her"


def test_what_cannot_be_compared_is_not_a_reply_of_his_and_costs_the_phrase_nothing(device, capsys):
    """The model's file gone: a reply is not answered (he says the phrase), and the phrase and what
    follows it are heard as they were. A fault costs the gate, and not her hearing."""
    a = device(on=True, voice=True, code=CODE).types(CODE)
    a.voices.compare = lambda audio, rate, enough_s=None: (_ for _ in ()).throw(ImportError("No module named 'resemblyzer'"))
    assert a.lock.is_hers("reply", recording(3.0), RATE) is False
    log = capsys.readouterr().out
    assert "[lock] The voice could not be compared: ImportError" in log
    assert "[lock] A reply with no wake phrase: whose voice it is could not be told" in log
    assert a.lock.is_hers("wake", recording(0.7), RATE) is None and a.lock.is_hers("question", recording(3.0), RATE) is None
    assert "[lock] The wake phrase: whose voice it is could not be told" in capsys.readouterr().out


def test_the_listener_is_given_the_lock_to_ask():
    app = (REPO / "aura" / "aura.py").read_text()
    assert "listener = Listener(her_owner=lock)" in app
    assert app.index("lock = Lock()") < app.index("listener = Listener(her_owner=lock)")
    listener = (REPO / "aura" / "speech" / "listener.py").read_text()
    assert "import boot" not in listener and "from boot" not in listener, "the listener is given the lock; it does not import it"
