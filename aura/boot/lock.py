"""
boot.lock -- She is locked, and her owner's voice or a passcode opens her.

With the lock switched on (the Security page of the screen), she is locked
when she starts and whenever she has gone to sleep. Locked, she answers
nobody: the listener gives what it records to the lock and not to Whisper,
and the conversation does nothing with the wake phrase but bring the lock's
page up. A tap on the screen brings it up too. Each time the page comes up
so, she says at once what opens her (the user at the puck, 14 December:
"when coming back from sleep, aura should speak to prompt unlock"). Then

  - her owner's voice opens her: a sentence, said with no wake phrase while
    the page is up, that is like the voice she learned (boot/enrollment.py);
  - the passcode opens her: six digits, typed on the page (boot/passcode.py).

Which of the two the page asks for is the user's choice (`unlocks`). With
"voice" the passcode opens her as well, when she has one: it is the way in
when she does not know the voice (a cold, a noise). With "passcode" a voice
does not open her.

**After three voices that are not hers, only the passcode opens her, until
it has** (the user at the Orin NX, 14 December, having tried three times in
a voice put on: she "said she will stay locked. At that point ring should
stop pulsating since shes no longer istening and ptompt user to use
passcode instead"; and, asked: after three only the passcode, "as a phone
does after failed Face ID"). At the third (VOICES_AT_MOST) she says that
the passcode opens her, the listener is told to listen for the lock no
longer, and "lock.state" says `by="passcode"` and `voice=False`, which is
what the page of a device with a passcode alone is told: no ring, the
keypad. It holds whatever brings the page up after that, and over a start
of the app or the board (data/lock.json has that the passcode is wanted,
and nothing of a voice). The three are counted from when she was last
opened: a recording too short to tell whose it is is not one of them. **On
a device with no passcode it does not hold**: nothing else could open her,
so she goes on as before, three lines and then listening in silence.

**No voice is learned on a device without a passcode** (the user, 14
December: "passcode must be set as part of setup wizard"): a voice is never
the only thing that opens her. Asked to learn one with no passcode set
("security.voice", or "security.unlocks" with the voice on a device that
has none), the lock asks for a new passcode first ("security.asked" with
the step "new" and the line PASSCODE_FIRST), and learns the voice when the
passcode has been typed twice. Nothing here takes a passcode away: it is
only ever replaced by another. A device that has a voice and no passcode
all the same (one set up before this) goes on as it was, and the log says
so at each start.

**The wake phrase that brings the page up is not a try** (the user at the
Orin NX, 14 December: "woken up from sleep with wake word taken as attempt
tyo unlock. it should wake up with wake word and once UI is up, aura asks
for voice verification"). Until then the page came up at the phrase, the
listener gave the lock what followed it, and she asked only if nobody spoke
for two seconds: the end of the phrase and two seconds of the room were
compared with the voice she learned, counted as a voice that is not hers,
and she said so before she had asked for anything. Now the phrase is a sign
of somebody and no more: the page comes up and she asks at once
("listener.wake"), so she is speaking before the listener reads its next
frame, and the listener records nothing of the phrase or of what is said in
the same breath (speech/listener.py). Only what is said once she has asked
is compared.

**A tap that brings the page up is answered as the phrase is, and its sound
is no try** (the user at the Orin NX, 17 December, 08:07: "just tapped
scrern to unlcok and first ing heard was 'too short for me, please say.
whole sentene' wakin gup should have a greeting or something to indicate
decice is locked waiting for voice or passcode instead of jumping straight
into voice recognition when screen is tapped"). Until then she asked two
seconds after a tap, if nobody had begun to speak: the puck is touched
where the microphone is, the knock began a recording within those two
seconds, the lock was given it, and the first thing a locked device said
was that it had been too short. Now she says what opens her as the page
comes up, on the thread that says the tap, and the listener, shut while
she speaks, records nothing of the knock. Where her voice and the passcode
both open her the line names both ("woken_either"); after the wake phrase
it asks for the voice, as it did. Somebody who speaks as they tap is
spoken over, as after the phrase, and says it again to her asking.

**What is nobody trying is dropped without a word, and is not counted.**
The same morning she said "I need a little more" while he keyed the
passcode: fingers on the glass, a tenth of a second of voice by the speech
detector, 0.6 s of speech by the lock's own count. Three things are no
try, with the page up or not:
  - a recording in which the listener's speech detector heard a voice for
    less than NO_TRY_UNDER_S (`voiced_s` of "lock.heard"): a knock, a cough,
    a door. It is not compared, the page is not brought up or kept up by
    it, and nothing is said of it but in the log;
  - a recording with too little speech to tell whose it is, made while a
    finger was on the screen (the screen says a finger once a second at the
    most, "screen.touched"; one in the FINGER_S before the recording began,
    or in it, is that finger): somebody is keying the passcode;
  - a recording whose loudest frame was fainter than NO_TRY_FAINTER_THAN
    (`loudest` of "lock.heard"): the room's talk, far off. The user, 17
    December, of an evening he was out: "Did something trigger aura? I was
    told she spoke but I was not in the room." The wake word had gone off
    on the room, and what the room said next was three voices that are not
    hers: four lines in a minute to people who had not spoken to her.
None of them is one of the lines she says to voices that do not open her
(SAID_AT_MOST) or of the voices that are not hers (VOICES_AT_MOST). Too
little speech with nobody's finger on the screen is still told so
("too_short"): somebody said a word, and is told to say a sentence.

**Somebody at the lock ends the mute** (the user, 14 December: "aura fell
asleep while muted, mute should disable once woken up to receive voice
unlock"). Muted, the listener throws away what the microphone hears and the
speaker says nothing, and the control that mutes is not on the lock's page:
a device that fell asleep muted came up locked, heard no voice and did not
say what opens her. So when a sign of somebody reaches the lock while she is
locked and muted, it says "mute.toggled" with `muted=False`, before the
listener is told to listen and the page is shown. Asleep with nobody there
she stays muted: the microphone does not come on by itself.

    lock = Lock()               # before the boot: the model that tells voices apart is loaded meanwhile
    lock.start(speaker)         # when the app has started; True when she starts locked

Nothing of the lock is changed while she is locked, and nothing by a tap
alone: the Security page asks, and the lock answers each time with what it
wants next ("security.asked"): what opens her first ("prove"), then a new
passcode twice ("new", "again"), or the voice, which she learns from a few
things she asks to be told ("voice"). On a device that has neither, nothing
is asked for first.

**A voice is learned anew only after the passcode, and she says so** (the
user at the Orin NX, 15 December, 22:21: when the voice is changed she is
to say that she has to be unlocked without the voice, by the passcode,
before she learns a new one, and then listen for the voice). Until then the
page asked for what opens her, which on a device that asks for the voice is
the voice she knows: he said three things to it (scores 0.72 and 0.63, not
hers, then 0.80), and the voice that was to be replaced, because it is not
known well, was what let the new one in. Now "security.voice" on a device
that has a voice and a passcode asks for the passcode ("security.asked" with
the step "prove" and `by="passcode"`, which is the keypad), she says a line
of the kind "code_for_voice", the listener is not told to listen for the
lock, and her three asks follow the passcode. A voice shown a moment ago
(PROVED_FOR_S) does not stand in for it; a passcode typed a moment ago
does. A device that has a voice and no passcode (one set up before the
passcode came first) has nothing else to show: there the voice is asked for
as before, and then a new passcode, and then she learns. A first voice, on
a device that has a passcode and no voice, was asked the passcode already
and is as it was: the page asks, and she says nothing.

**A new passcode asks for the one she has** (the user, 16 December, 03:09,
asked whether it should: "yes of course"). Until then "security.passcode"
asked for what her page asks for, as every other change of the lock does:
on a device that asks for the voice, a voice that passed for her owner's
gave her a new passcode, and with that passcode a new voice. Now it asks
for the passcode ("security.asked" with the step "prove", `by="passcode"`
and the text OLD_FIRST), whatever her page asks for; she says nothing, the
keypad is what asks. A voice shown a moment ago does not stand in for it; a
passcode typed there a moment ago does, as for the voice. A device that has
a voice and no passcode has nothing else to show, and is asked for the
voice as before; one that has neither is asked for nothing.
What it costs: a passcode that is forgotten can no longer be replaced by
the voice, and the way back is the reset (boot/reset.py).

    listens: "sleep.begin"                      she goes to sleep: locked
             "listener.wake"                    the wake phrase: the lock's page comes up, and she says at once
                                                what opens her. With the page up already, it stays up
             "sleep.wake", "screen.touched"     a finger on the screen: the lock's page comes up, and she says at
                                                once what opens her. "screen.touched" is also what says that a
                                                finger is there while something is recorded
             "reset.begin", "reset.called_off"  the page comes up, and it is the reset that speaks
             "listener.vad"     active          somebody began to speak (while a voice is learned)
             "mute.toggled"     muted           the microphone was muted (the screen's control), or is on again
             "lock.heard"       audio, sr, text, voiced_s, loudest
                                                the listener: something said while it listened for the lock. `text`
                                                only while a voice is learned and what was said was short: its words,
                                                so that "say that again" is not taken for something told her.
                                                `voiced_s`: for how long its speech detector heard a voice in it
             "user.named"       name            the user's name, as they typed it on the screen
             "security.code"    code            six digits, for whatever was asked for, or to open her
             "security.look"                    how do things stand
             "security.lock"    on=bool         she is to be locked, or no longer
             "security.unlocks" by              "voice" or "passcode"
             "security.passcode"                she is to have a new passcode
             "security.voice"                   she is to learn the voice (anew)
             "security.owner_only"  on=bool     what is said to her open is held to her owner's voice, or no longer
                                                (General's row, "Only your voice")
             "security.cancel"                  nothing more is to come of what was asked
    emits:   "lock.state"       locked, asked, by, passcode, voice, text, refused
                                                whether she is locked; whether the page is up (`asked`); what it
                                                asks for (`by`); whether digits can open her and whether a voice
                                                can; and what the lock says of the last thing typed or said
             "lock.opened"      by, first, score, greeting    she was opened. `first`: it was the start's lock,
                                                and the boot's welcome follows; otherwise `greeting` is what she
                                                says now, with the user's name when the app has one
             "lock.listen"      on, words       to the listener: what is said is for the lock, with no wake phrase;
                                                `words`: and what is short is written down for it as well
             "mute.toggled"     muted=False     somebody is at the lock and the microphone was muted: it is on again
             "security.state"   lock, unlocks, passcode, voice, owner_only
             "security.asked"   step, by, text, refused     "" when nothing more is asked for

What she says is a line of boot/conversation_engine.py, made by the voice
as it is said. The log has what opened her and a voice's score, and never a
passcode, a name, or what was said to her.

The user's name is typed, at the screen ("user.named") or at the upload
page, and is kept where it always was (state.active_user_name). She does
not ask for it aloud, and the voice she learns is kept without it.

When neither opens her there is the reset (boot/reset.py, which the lock
keeps): asked for and confirmed at the lock's page, it erases everything of
the user's, what opens her included, and she starts again as a new device.
"""

from __future__ import annotations

import collections
import json
import os
import queue
import re
import threading
import time
from pathlib import Path
from typing import Callable, Optional

import numpy as np

from core.bus import bus
from core.config import DATA_DIR, EMBEDDING_MATCH_THRESHOLD, SAMPLE_RATE
from core.state import state
from boot.conversation_engine import line, write_greeting
from boot.passcode import DIGITS, Passcode, is_one
from boot.reset import Reset

ASKED_FOR_S = 60.0          # the lock's page is up this long after the last sign of somebody
# A recording in which the listener's speech detector heard a voice for less
# than this is nobody trying to open her. On the Orin NX, 16 and 17 December,
# of twenty recordings the lock was given: the tap that woke her and fingers
# on the keypad 0.1 s each, two others 0.0 s; five 0.3 to 0.8 s; and eleven
# 0.9 to 3.7 s, ten of them somebody saying a sentence.
NO_TRY_UNDER_S = 0.2
# A recording whose loudest frame was fainter than this (of full scale, as
# the listener's log has it, "the loudest frame") is nobody speaking to her.
# On the Orin NX, 16 and 17 December, of the twenty-seven recordings the lock
# was given: eleven had their loudest frame at 0.008 to 0.048, six of them a
# room's talk that was compared and counted, the wake word having gone off
# on that talk, and none of them somebody at the puck; sixteen at 0.13 to
# 0.69, fifteen of them somebody speaking at the puck; nothing lay between.
# The faintest of his questions to her open was at 0.098. It stands nearer
# the room's than his: a try that is dropped is somebody who hears nothing,
# and a room's sentence that is not is what it was before.
NO_TRY_FAINTER_THAN = 0.06
# A finger said this long before a recording began, or in it, was on the
# screen while it was made. The screen says a finger once a second at the
# most, so the one that knocked may be up to a second after the one it said;
# a recording begins half a second before its first sound.
FINGER_S = 1.5
SAID_AT_MOST = 3            # lines in a row to voices that do not open her, until the page is brought up again
VOICES_AT_MOST = 3          # voices that are not hers, since she was last opened: then only the passcode opens her
STEP_FOR_S = 60.0           # what the Security page was asked for is waited for this long
PROVED_FOR_S = 120.0        # after what opens her was shown there, it is not asked for again this long
PASSCODE_FIRST = "First a passcode, then your voice"    # what the page is told when a voice is asked for with none set
OLD_FIRST = "The one you have now, to change it"        # and when the passcode she has is asked for before a new one
SAMPLES = 3                 # things she asks to be told, to learn a voice from
ASKS_AT_MOST = 6            # and no more than this, when they held too little speech
ENOUGH_SPEECH_S = 6.0       # of them together
SAID_WITHIN_S = 20.0        # her ask is made and said within this
ANSWERED_WITHIN_S = 12.0    # and somebody begins to answer it within this of its end
RECORDED_WITHIN_S = 25.0    # and the answer has been recorded within this of its beginning
AGAIN_AT_MOST = 2           # times she says one ask again when asked to; asked once more, she goes on to the next
NAME_CHARS = 60             # of the user's name, at most
LOOKS_EVERY_S = 1.0
# --- Her owner's voice, where she is open ---------------------------------
# Three things said to her open are compared with the voice she learned
# (`is_hers`), each asked by the listener (speech/listener.py):
#   "wake"      the wake phrase itself, as it was heard
#   "question"  what followed the wake phrase, with the phrase before it
#   "reply"     what is said after she spoke, with no wake phrase
# One setting holds all three to it, and it is the user's: General's row
# "Only your voice" ("security.owner_only"), kept in data/lock.json, off on
# every device until somebody switches it on (his word of 16 December, 19:39:
# "leave gate swithed off for now", and of 19:35, that it is to be a toggle in
# the settings). On, what is not in his voice comes to nothing: the phrase
# wakes nobody, the question or the reply is not written down and not
# answered, and she says nothing to whoever it was. Off, it is compared all
# the same, beside, and nothing waits for it: so the log has the score of
# everything said to her, his and the room's.
HELD_TO_HER_OWNER = ("wake", "question", "reply")       # what the one setting holds, when it is on
SAID = {"wake": "The wake phrase", "question": "What followed the wake phrase", "reply": "A reply with no wake phrase"}
# With less speech than this nothing is said of whose voice it was: the
# phrase alone is 0.5 to 0.8 s of speech as the model is given it.
TELLS_FROM_S = 0.4
# How like the voice she learned it has to be, by how much speech there was
# to tell by: (from this many seconds, this score), the longest first. A
# little speech scores lower in anybody's voice, his own too, so the less
# there is the less is asked. PENDING, until the session at the puck with a
# second person has been run (tools/voice/session.py). They are from the
# Orin NX's log of 16 and 17 December, 81 things said to her open with
# nothing held to them, and for the phrase all of the 17th as well. Whose
# voice a thing was is the lead's table of the evening of the 16th; of the
# morning after there is none, and he was at the puck:
#   a second of speech and more   his 0.54 to 0.72 (fifteen), the morning's
#                                 0.52 to 0.64 (four); the other person's 0.04
#                                 to 0.15 (six); nobody placed 0.46 and 0.31,
#                                 and 0.00 to 0.22 (four); and the wake word
#                                 gone off on a second and more of something,
#                                 twenty-two times, twenty-one of them in one
#                                 evening with no question after: 0.00 to 0.13
#   under a second (the phrase)   his 0.18 to 0.53 (eleven), the morning's 0.33
#                                 to 0.49 (seven); the other person's 0.00 to
#                                 0.09 (seven); nobody placed 0.00, 0.08, 0.27,
#                                 and two replies, 0.05 and 0.37
# Under a second the number was 0.15 for a day, 0.03 under his lowest and
# 0.06 over the other person's highest. On the evening of 17 December, with
# him out of the room and the setting on, the wake word went off on the
# room's talk twice in two hours and the phrase's frames scored 0.20 and
# 0.16: she spoke to a room. The phrase, 16 and 17 December, by how loud
# the wake word heard it:
#   said to her (level 0.47 to 1.00)   his 0.18, 0.25, and twenty at 0.27 to
#                                      0.53; the other person's and a phone's
#                                      0.00 to 0.09 (ten)
#   the room's talk (0.04 to 0.18)     twenty-five: 0.20, 0.16, and the rest
#                                      0.00 to 0.13
# So it is 0.22: over all the room's, and under all of his but the one at
# 0.18, which he would have said again. No number parts the two: his lowest
# is under the room's highest. Until 17 December they were 0.45, 0.40 and
# 0.30, of 15 December's kept tries and six of the Mac's voices from a
# loudspeaker (the highest of those 0.25 for the phrase, 0.38 for a second
# and a half, 0.45 for a whole sentence): at 0.30 two of his eleven phrases
# of that evening would not have woken her. What opens her is not one of
# these: that is EMBEDDING_MATCH_THRESHOLD, of a whole sentence, and errs the
# other way (a voice refused there costs him six digits).
NEEDS = ((1.0, 0.40), (TELLS_FROM_S, 0.22))


def needed(speech_s: float) -> float:
    """How like the voice she learned a thing said with this much speech has to be."""
    return next((score for seconds, score in NEEDS if speech_s >= seconds), NEEDS[-1][1])

# "Say that again", as the whole of what was said. Not inside something told
# her: "I went there again" is a sample of the voice like any other.
_POLITE = (r"(?:i'm sorry|i am sorry|sorry|pardon me|pardon|excuse me|please|aura|hey|wait|hold on|um|uh|oh|hmm|what|huh|"
           r"can you|could you|would you|will you|can i|could i|may i|just|for me|and|but|so)")
_AGAIN = (r"(?:repeat (?:that|it|this|the question|yourself)(?: again| once more| one more time)?|"
          r"(?:say|ask|tell me|hear) (?:that|it|this|the question) (?:again|once more|one more time)|"
          r"say again|come again|again|once more|one more time|"
          r"what was (?:that|it|the question)(?: again)?|what did you (?:say|ask)(?: me)?(?: again)?|"
          r"(?:i )?(?:didn't|did not|couldn't|could not) (?:hear|catch|get|understand) (?:that|you|it|the question))")
_ONLY_POLITE_OR_AGAIN = re.compile(rf"(?:(?:{_AGAIN}|{_POLITE})(?: |$))+")
_BARE = re.compile(r"(?:i'm sorry|i am sorry|sorry|pardon me|pardon|excuse me|what|huh)")


def asks_again(said: str) -> bool:
    """Whether what was said is a request to hear her ask once more, and nothing else."""
    words = " ".join(re.sub(r"[^a-z' ]", " ", (said or "").lower().replace("\u2019", "'")).split())
    if not words or len(words.split()) > 12 or not _ONLY_POLITE_OR_AGAIN.fullmatch(words):
        return False
    return bool(re.search(rf"(?:^| ){_AGAIN}(?: |$)", words) or _BARE.fullmatch(words))


class Kept:
    """What the user chose: whether she is locked at all, and what the
    lock's page asks for. In data/lock.json, put in place whole."""

    def __init__(self, path: Optional[Path] = None) -> None:
        self._path = Path(path) if path else Path(DATA_DIR) / "lock.json"
        try:
            kept = json.loads(self._path.read_text())
        except (OSError, ValueError):
            kept = {}
        kept = kept if isinstance(kept, dict) else {}
        self.enabled: Optional[bool] = kept.get("enabled") if isinstance(kept.get("enabled"), bool) else None
        self.unlocks: Optional[str] = kept.get("unlocks") if kept.get("unlocks") in ("voice", "passcode") else None
        # Three voices that were not hers were heard, and the passcode has not opened her since.
        self.passcode_only: bool = kept.get("passcode_only") is True
        # What is said to her open is held to her owner's voice (General's row).
        self.owner_only: bool = kept.get("owner_only") is True

    def save(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        being_written = self._path.with_name(self._path.name + ".new")
        kept = {"enabled": self.enabled, "unlocks": self.unlocks}
        if self.passcode_only:
            kept["passcode_only"] = True
        if self.owner_only:
            kept["owner_only"] = True
        with open(being_written, "w") as file:
            json.dump(kept, file)
        os.replace(being_written, self._path)


class Lock:
    def __init__(self, enrollment=None, passcode: Optional[Passcode] = None, kept: Optional[Kept] = None,
                 reset: Optional[Reset] = None) -> None:
        if enrollment is None:
            from boot.enrollment import VoiceEnrollment
            enrollment = VoiceEnrollment()
        self._enrollment = enrollment
        self._passcode = passcode or Passcode()
        self._kept = kept or Kept()
        self._reset = reset or Reset()          # the way back when neither opens her: everything is erased
        self._speaker = None
        self._mutex = threading.RLock()         # for what follows; nothing is said on the bus while it is held
        self._locked = False
        self._asked = False                     # the lock's page is up
        self._asked_until = 0.0
        self._fingers: collections.deque = collections.deque(maxlen=120)    # when a finger was said to be on the screen
        self._first = False                     # it is the start's lock, which has not been opened yet
        self._refusals = 0                      # voices in a row that did not open her
        self._not_hers = 0                      # voices that were not hers, since she was last opened
        self._text, self._refused = "", False   # what the lock says of the last thing typed or said
        self._listens = (False, False)          # what the listener was last told: to listen for the lock, and for words
        self._muted = False                     # the microphone is muted: nothing is heard, and she says nothing
        self._said: list[str] = []
        # The Security page
        self._step = ""                         # "prove", "new", "again", "voice" or ""
        self._step_until = 0.0
        self._then: Optional[tuple] = None      # what is to be done when what opens her has been shown
        self._proves = "passcode"               # what "prove" asks for
        self._proved_until = 0.0
        self._proved_by = ""                    # what was shown then: "voice" or "passcode"
        self._new = ""                          # the new passcode as it was typed first; gone once it is typed again
        self._voice_follows = False             # the passcode being set was asked for because a voice is to be learned
        self._learning: Optional[threading.Event] = None    # set to end the learning of a voice that is going on
        self._to_learning: queue.Queue = queue.Queue()

        bus.on("sleep.begin", self._on_sleep)
        bus.on("listener.wake", self._on_wake_phrase)
        bus.on("sleep.wake", self._on_somebody)
        bus.on("screen.touched", lambda **_kw: self._on_somebody(finger=True))
        for event in ("reset.begin", "reset.called_off"):
            bus.on(event, self._on_the_reset)
        bus.on("lock.heard", self._on_heard)
        bus.on("security.code", self._on_code)
        bus.on("security.look", lambda **_kw: self._say_how_things_stand())
        bus.on("security.lock", lambda on=False, **_kw: self._want(("lock", bool(on))))
        bus.on("security.unlocks", lambda by="", **_kw: self._want(("unlocks", by)) if by in ("voice", "passcode") else None)
        bus.on("security.passcode", lambda **_kw: self._want(("passcode",)))
        bus.on("security.voice", lambda **_kw: self._want(("voice",)))
        bus.on("security.cancel", lambda **_kw: self._leave_the_step())
        bus.on("security.owner_only", self._on_owner_only)
        bus.on("user.named", self._on_named)
        bus.on("tts.finished", lambda **_kw: self._while_learning("said"))
        bus.on("listener.vad", lambda active=False, **_kw: self._while_learning("speaking") if active else None)
        bus.on("mute.toggled", self._on_mute)
        self._stopped = threading.Event()
        self._looks = threading.Event()         # set for the watch to look now
        self._looking = threading.RLock()       # one look at a time: what a look does is done when the next begins
        threading.Thread(target=self._watch, daemon=True, name="lock-watch").start()
        if (self.enabled and self._voice_opens) or self.owner_only:
            threading.Thread(target=self._warm_up, daemon=True, name="lock-warm").start()

    def stop(self) -> None:
        self._stopped.set()
        self._looks.set()
        self._leave_the_step()

    # ------------------------------------------------------------------
    # How things stand
    # ------------------------------------------------------------------

    @property
    def voiced(self) -> bool:
        """She has learned a voice."""
        return not self._enrollment.is_first_boot()

    @property
    def coded(self) -> bool:
        """She has a passcode."""
        return self._passcode.is_set()

    @property
    def unlocks(self) -> str:
        """What the lock's page asks for: the user's choice, if she has
        that; else the one she has."""
        has = {"voice": self.voiced, "passcode": self.coded}
        if self._kept.unlocks and has[self._kept.unlocks]:
            return self._kept.unlocks
        return "passcode" if self.coded and not self.voiced else "voice"

    @property
    def enabled(self) -> bool:
        """She is locked when she starts and when she has slept: she has
        something to be opened with, and the user did not switch the lock
        off. So the first voice or passcode she is given locks her from
        then on, and a device given neither is not locked."""
        return self._kept.enabled is not False and (self.voiced or self.coded)

    @property
    def locked(self) -> bool:
        return self._locked

    @property
    def owner_only(self) -> bool:
        """What is said to her open is held to her owner's voice: the
        user switched it on, and she has learned a voice to hold it to."""
        return self._kept.owner_only and self.voiced

    @property
    def _voice_opens(self) -> bool:
        """The user's choice: a voice opens her."""
        return self.voiced and self.unlocks == "voice"

    @property
    def _passcode_only(self) -> bool:
        """Three voices were not hers, and the passcode has not opened her
        since. Never without a passcode: nothing could open her then."""
        return self._kept.passcode_only and self.coded

    @property
    def _voice_opens_now(self) -> bool:
        return self._voice_opens and not self._passcode_only

    @property
    def _asks_for(self) -> str:
        """What the lock's page asks for now."""
        return "passcode" if self._passcode_only else self.unlocks

    def _keep(self) -> None:
        try:
            self._kept.save()
        except OSError as error:
            print(f"[lock] What the lock keeps could not be written: {type(error).__name__}: {error}")

    # Nothing is said on the bus with the mutex held: those who hear it have
    # locks of their own, and say things back. What is to be said is put
    # together while it is held, as things to do once it is let go (`_tell`).

    def _state(self) -> Callable[[], None]:
        with self._mutex:
            said = dict(locked=self._locked, asked=self._asked, by=self._asks_for, passcode=self.coded,
                        voice=self._voice_opens_now, text=self._text, refused=self._refused)
        return lambda: bus.emit("lock.state", **said)

    def _say_how_things_stand(self) -> None:
        bus.emit("security.state", lock=self.enabled, unlocks=self.unlocks, passcode=self.coded, voice=self.voiced,
                 owner_only=self.owner_only)

    def _listen(self, on: bool, words: bool = False) -> list:
        """What to say to the listener, if anything, so that it listens for
        the lock or no longer; `words`: and writes down what is short (while
        a voice is learned). With the mutex held."""
        words = bool(on and words)
        if (on, words) == self._listens:
            return []
        self._listens = (on, words)
        return [lambda: bus.emit("lock.listen", on=on, words=words)]

    @staticmethod
    def _tell(events: list) -> None:
        for say in events:
            say()

    def _warm_up(self) -> None:
        """Load the model that tells voices apart, so the first voice does not wait for it."""
        try:
            print(f"[lock] The model that tells voices apart is loaded ({self._enrollment.warm_up():.1f} s)")
        except Exception as error:
            print(f"[lock] The model that tells voices apart did not load, and no voice opens her: "
                  f"{type(error).__name__}: {error}")

    def _say(self, kind: str) -> str:
        """Have her say a line of that kind. Returns the line."""
        text = line(kind, not_these=self._said)
        self._said.append(text)
        self._say_again(text, kind)
        return text

    def _say_again(self, text: str, kind: str = "again") -> None:
        if self._speaker is not None:
            try:
                self._speaker.enqueue(text)
                print(f"[lock] She says ({kind}): {text}")
            except Exception as error:
                print(f"[lock] A line was not said ({kind}): {type(error).__name__}: {error}")

    # ------------------------------------------------------------------
    # Locked, and opened
    # ------------------------------------------------------------------

    def start(self, speaker) -> bool:
        """The app has started. She is locked now if the lock is on, and
        says once what opens her. Returns whether she is."""
        self._speaker = self._reset.speaker = speaker
        if self.voiced and not self.coded:
            print("[lock] She has learned a voice and has no passcode (she was set up before a passcode came first): "
                  "her voice alone opens her, and voices that are not hers do not shut it out. "
                  "A passcode is set on the Security page")
        if not self._lock_her(first=True):
            if self._kept.enabled and not (self.voiced or self.coded):
                print("[lock] The lock is switched on and she has neither a voice nor a passcode: not locked")
            return False
        self._bring_the_page_up()
        self._say("unlock_ask" if self._voice_opens_now else "unlock_code")
        return True

    def _lock_her(self, first: bool = False) -> bool:
        with self._mutex:
            if self._locked or not self.enabled:
                return False
            events = self._end_the_step()       # whatever the Security page was asked for is over
            self._locked, self._asked, self._first = True, False, first
            self._refusals, self._text, self._refused = 0, "", False
            events += self._listen(False) + [self._state()]
        print(f"[lock] Locked ({'the start' if first else 'asleep'}). "
              f"{'Her voice or the passcode' if self._voice_opens_now and self.coded else 'Her voice' if self._voice_opens_now else 'The passcode'} opens her"
              + (" (three voices were not hers, and it has not opened her since)" if self._passcode_only else ""))
        self._tell(events)
        return True

    def _on_sleep(self, **_kw) -> None:
        """She goes to sleep: locked, and the page is down."""
        if not self._lock_her():
            with self._mutex:
                if not (self._locked and self._asked):
                    return
                self._asked = False
                events = self._listen(False) + [self._state()]
            self._tell(events)

    def _on_wake_phrase(self, **_kw) -> None:
        """The wake phrase: the page comes up, and she says at once what
        opens her. On the listener's thread, as her greeting is when the
        phrase wakes a device that is not locked: she is speaking before
        the next frame of the microphone is read, so neither the phrase nor
        what is said in the same breath is recorded, and nothing is
        compared that was said before she asked."""
        if self._locked and self._bring_the_page_up():
            with self._mutex:
                asks, voice = self._locked and self._asked, self._voice_opens_now
            if asks:
                self._say("woken_ask" if voice else "woken_code")

    def _on_somebody(self, finger: bool = False, **_kw) -> None:
        """A finger on the screen: the page comes up, and she says at once
        what opens her, her voice and the passcode where both do. On the
        thread that says the finger, before the listener has a recording of
        the knock: it is shut from her first word, so what the finger did
        to the microphone is not the lock's to compare, and what is said
        once she has asked is. `finger`: it is the screen saying that one
        is there ("screen.touched"), which is kept for what is recorded
        meanwhile (`_a_finger_was_there`)."""
        if finger:
            with self._mutex:
                self._fingers.append(time.monotonic())
        if self._locked and self._bring_the_page_up():
            with self._mutex:
                asks, voice, coded = self._locked and self._asked, self._voice_opens_now, self.coded
            if asks:
                self._say("woken_either" if voice and coded else "woken_ask" if voice else "woken_code")

    def _on_the_reset(self, **_kw) -> None:
        """The reset was asked for at the lock's page, or called off: the
        page is up, and it is the reset that speaks (boot/reset.py)."""
        if self._locked:
            self._bring_the_page_up()

    def _a_finger_was_there(self, audio: np.ndarray, sr: int) -> bool:
        """Whether a finger was on the screen while a recording that has
        just ended was made, or in the FINGER_S before it began."""
        began = time.monotonic() - len(audio) / float(sr) - FINGER_S
        with self._mutex:
            return any(at >= began for at in self._fingers)

    def _on_mute(self, muted: bool = False, **_kw) -> None:
        with self._mutex:
            self._muted = bool(muted)

    def _bring_the_page_up(self) -> bool:
        """The lock's page is up, and stays up ASKED_FOR_S from now. While
        it is, and a voice can open her, the listener listens for one.
        Somebody is there, so a mute ends: before the listener is told to
        listen and the page is shown. Returns whether the page came up now."""
        with self._mutex:
            if not self._locked:
                return False
            was_up, self._asked = self._asked, True
            self._asked_until = time.monotonic() + ASKED_FOR_S
            # Muted she would neither hear the voice that opens her nor say
            # what does, and nothing on the lock's page takes the mute off.
            events, was_muted, self._muted = [], self._muted, False
            if was_muted:
                events.append(lambda: bus.emit("mute.toggled", muted=False))
            if not was_up:
                self._refusals, self._text, self._refused = 0, "", False
                events += self._listen(self._voice_opens_now) + [self._state()]
        if was_muted:
            print("[lock] The microphone was muted: it is on again, now that somebody is at the lock")
        self._tell(events)
        return not was_up

    def _take_the_page_down(self) -> None:
        with self._mutex:
            if not (self._locked and self._asked):
                return
            self._asked = False
            events = self._listen(False) + [self._state()]
        print("[lock] Nobody opened her: the lock's page is down until the wake phrase or a tap")
        self._tell(events)

    def _open(self, by: str, score: Optional[float] = None) -> None:
        with self._mutex:
            if not self._locked:
                return
            first, self._first = self._first, False
            self._locked = self._asked = False
            self._text, self._refused = "", False
            self._not_hers = 0
            again = by == "passcode" and self._kept.passcode_only
            if again:
                self._kept.passcode_only = False
                self._keep()
            # Opened at the start, the boot's welcome is said (aura.py). Opened
            # after she slept, she greets with a line of the same lists, which
            # has the user's name whenever the app has one.
            greeting = "" if first else write_greeting(name=state.active_user_name)
            events = self._listen(False) + [self._state(),
                                            lambda: bus.emit("lock.opened", by=by, first=first, score=score,
                                                             greeting=greeting)]
        print(f"[lock] Opened by {'her voice' if by == 'voice' else 'the passcode'}"
              + (f" (score {score:.2f}, {EMBEDDING_MATCH_THRESHOLD:.2f} needed)" if score is not None else "")
              + (". Her voice opens her again" if again else ""))
        # What she was saying to whoever did not open her is not said on.
        if self._speaker is not None and self._speaker.is_playing():
            self._speaker.interrupt()
        self._tell(events)

    def _refuse(self, text: str, said: Optional[str] = None) -> None:
        """Say on the page why she was not opened; and aloud (`said`, a kind
        of line), SAID_AT_MOST times while the page is up."""
        with self._mutex:
            if not self._locked:
                return
            self._text, self._refused = text, True
            says = False
            if said:
                self._refusals += 1
                says = self._refusals <= SAID_AT_MOST
                if says:
                    self._asked_until = time.monotonic() + ASKED_FOR_S      # the next try is listened for
                elif self._refusals == SAID_AT_MOST + 1:
                    print("[lock] She says no more to voices that do not open her until the page is brought up again")
            else:
                self._asked_until = time.monotonic() + ASKED_FOR_S
            events = [self._state()]
        self._tell(events)
        if says:
            self._say(said)

    def _not_her(self) -> None:
        """A voice was compared and is not the one she learned. The third
        since she was last opened ends it for voices, on a device that has
        a passcode: she says so, the listener listens for the lock no
        longer, and the page asks for the passcode from now on."""
        with self._mutex:
            if not self._locked:
                return
            self._not_hers += 1
            ends = self.coded and self._not_hers >= VOICES_AT_MOST
            if ends:
                self._kept.passcode_only = True
                self._keep()
                self._text, self._refused = "Voice not recognized. Enter your passcode", True
                self._asked_until = time.monotonic() + ASKED_FOR_S
                events = self._listen(False) + [self._state()]
        if not ends:
            self._refuse("Voice not recognized", said="not_known")
            return
        print(f"[lock] {VOICES_AT_MOST} voices were not hers: she listens for none now, "
              "and only the passcode opens her until it has")
        self._tell(events)
        self._say("passcode_only")

    # ------------------------------------------------------------------
    # A voice, and a passcode
    # ------------------------------------------------------------------

    def _whose(self, audio: np.ndarray, sr: int, enough_s: Optional[float] = None):
        """What the recording is found to be (enrollment.Heard), or None when
        it could not be compared. `enough_s`: how little speech is compared,
        where it is not what opens her."""
        try:
            if enough_s is not None:
                return self._enrollment.compare(audio, sr, enough_s)
            return self._enrollment.compare(audio, sr)
        except Exception as error:
            print(f"[lock] The voice could not be compared: {type(error).__name__}: {error}")
            return None

    def tells_voices_apart(self) -> bool:
        """She has learned a voice, so what is said to her open can be
        compared with it (`is_hers`). Whether the lock is switched on, and
        what the user chose to open her with, make no difference to that: it
        is the voice she knows him by."""
        return self.voiced

    def holds(self, what: str) -> bool:
        """Whether a thing said to her open ("wake", "question", "reply")
        comes to nothing unless it is said in the voice she learned: the
        user's setting (`owner_only`). Never while that is off: then the
        listener asks beside what it does, for the log, and whoever says it
        is heard as before."""
        return what in HELD_TO_HER_OWNER and self.owner_only

    def _on_owner_only(self, on: bool = False, **_kw) -> None:
        """General's row, "Only your voice": what is said to her open is
        held to her owner's voice from now on, or no longer. Kept, so it
        holds over a start. Nothing is asked for first: the page is reached
        only while she is open, and this is not what keeps her shut. On a
        device that has learned no voice it is off and stays off, and while
        she is locked nothing of the lock is changed. Answered each time
        with how things stand ("security.state")."""
        on = bool(on)
        with self._mutex:
            was, voiced = self.owner_only, self.voiced
            changes = voiced and not self._locked and on != was
            if changes:
                self._kept.owner_only = on
                self._keep()
        if changes:
            print(f"[lock] Her owner's voice only, where she is open: {'on' if on else 'off'}")
            if on:
                threading.Thread(target=self._warm_up, daemon=True, name="lock-warm").start()
        elif on != was:
            print("[lock] Her owner's voice only, where she is open: not changed, "
                  + ("she is locked" if voiced else "she has learned no voice to hold it to"))
        self._say_how_things_stand()

    def is_hers(self, what: str, audio: np.ndarray, sr: int = SAMPLE_RATE) -> Optional[bool]:
        """Whether a thing said to her open was said in the voice she
        learned: the wake phrase ("wake"), what followed it ("question") or
        what was said after she spoke, with no wake phrase ("reply"). The
        listener asks (speech/listener.py), on a thread of Whisper's or its
        own, and the log has the score whether anything is held to it or not.

        The user, 15 December: friends talking in the room were recorded in
        the five seconds after her answer and answered, each answer opening
        the next five, for minutes; and a television's "hey mark" brought
        the lock's page up and had her speak. So, where its switch is on, a
        thing said is his or it comes to nothing.

        True if it is his; False if it is not; None if it holds too little
        speech to tell by (TELLS_FROM_S). What could not be compared at all
        (the model's file gone, a voice whose numbers could not be made) is
        False for a reply, which he can say again after the wake phrase, and
        None for the phrase and what follows it: a fault costs the gate, and
        not her hearing. What the listener makes of None is its own to say.
        Nobody tried to open her, so the count of voices that are not hers
        is not touched, and nothing is said."""
        began = time.monotonic()
        says, held = SAID[what], self.holds(what)
        heard = self._whose(audio, sr, TELLS_FROM_S)
        if heard is None:
            print(f"[lock] {says}: whose voice it is could not be told")
            return False if what == "reply" else None
        if heard.score is None:
            print(f"[lock] {says}: {heard.speech_s:.1f} s of speech, too little to tell whose voice it is")
            return None
        needs = needed(heard.speech_s)
        hers = heard.score >= needs
        print(f"[lock] {says}: {'the voice she learned' if hers else 'not the voice she learned'} "
              f"(score {heard.score:.2f}, {needs:.2f} needed; {heard.speech_s:.1f} s of speech, "
              f"compared in {time.monotonic() - began:.2f} s)" + ("" if held else "; nothing is held to it"))
        return hers

    def _on_heard(self, audio=None, sr: int = SAMPLE_RATE, text: str = "", voiced_s: Optional[float] = None,
                  loudest: Optional[float] = None, **_kw) -> None:
        """Something was said while the listener listened for the lock.
        `voiced_s`: for how long the listener's speech detector heard a
        voice in it; under NO_TRY_UNDER_S it is nobody trying. `loudest`:
        how loud its loudest frame was; fainter than NO_TRY_FAINTER_THAN it
        is nobody speaking to her."""
        if audio is None:
            return
        with self._mutex:
            learning = self._learning is not None
            proving = self._step == "prove" and self._proves == "voice" and self.voiced
            locked = self._locked
        if learning:
            self._to_learning.put(("heard", (audio, text or "")))
            return
        if (locked or proving) and voiced_s is not None and voiced_s < NO_TRY_UNDER_S:
            print(f"[lock] A sound in which the speech detector heard a voice for {voiced_s:.2f} s: "
                  "nobody trying, and nothing is said to it")
            return
        if (locked or proving) and loudest is not None and loudest < NO_TRY_FAINTER_THAN:
            print(f"[lock] A sound whose loudest frame was at {loudest:.3f} of full scale: "
                  "nobody speaking to her, and nothing is said to it")
            return
        if locked:
            self._bring_the_page_up()           # with the wake word switched off, a voice is what brings it up
            if not self._voice_opens_now:
                return
            heard = self._whose(audio, sr)
            if heard is None:
                return
            if heard.score is None and self._a_finger_was_there(audio, sr):
                print(f"[lock] {heard.speech_s:.1f} s of speech with a finger on the screen: "
                      "no try, and nothing is said to it")
            elif heard.score is None:
                print(f"[lock] {heard.speech_s:.1f} s of speech: too little to tell whose voice it is")
                self._refuse("Say a whole sentence", said="too_short")
            elif heard.user_id is None:
                print(f"[lock] Not the voice she learned (score {heard.score:.2f}, "
                      f"{EMBEDDING_MATCH_THRESHOLD:.2f} needed): she stays locked")
                self._not_her()
            else:
                self._open("voice", heard.score)
        elif proving:
            heard = self._whose(audio, sr)
            if heard is None:
                return
            if heard.score is None and self._a_finger_was_there(audio, sr):
                print(f"[lock] The Security page: {heard.speech_s:.1f} s of speech with a finger on the screen, no try")
            elif heard.user_id is None:
                print("[lock] The Security page: " + (f"not the voice she learned (score {heard.score:.2f})"
                                                       if heard.score is not None else "too little speech to tell"))
                self._ask_for("prove", text="Voice not recognized" if heard.score is not None else "Say a whole sentence",
                              refused=True)
            else:
                print(f"[lock] The Security page: the voice she learned (score {heard.score:.2f})")
                self._proved("voice")

    def _wrong(self) -> str:
        """What the page says of a passcode that did not open her."""
        wait = self._passcode.wait_s()
        return f"Wrong passcode. Try again in {wait:.0f} seconds" if wait > 0 else "Wrong passcode"

    def _on_code(self, code: str = "", **_kw) -> None:
        """Six digits were typed: to open her, or for what the Security page was asked."""
        code = code if isinstance(code, str) else ""
        with self._mutex:
            locked, step = self._locked, self._step
            self._fingers.append(time.monotonic())      # typed: a finger was there
        if locked:
            self._bring_the_page_up()
            opens = self._passcode.opens(code)
            if opens:
                self._open("passcode")
            elif opens is None and self.coded:
                self._refuse(f"Try again in {self._passcode.wait_s():.0f} seconds")
            elif opens is False:
                print(f"[lock] A wrong passcode ({self._passcode.wrong} in a row)")
                self._refuse(self._wrong())
        elif step == "prove":
            opens = self._passcode.opens(code)
            if opens:
                self._proved("passcode")
            elif opens is None and self.coded:
                self._ask_for("prove", text=f"Try again in {self._passcode.wait_s():.0f} seconds", refused=True)
            elif opens is False:
                print(f"[lock] The Security page: a wrong passcode ({self._passcode.wrong} in a row)")
                self._ask_for("prove", text=self._wrong(), refused=True)
        elif step == "new":
            if not is_one(code):
                self._ask_for("new", text=f"{DIGITS} digits", refused=True)
                return
            with self._mutex:
                self._new = code
            self._ask_for("again")
        elif step == "again":
            with self._mutex:
                same, self._new = bool(self._new) and code == self._new, ""
            if not same:
                self._ask_for("new", text="They were not the same. Try again", refused=True)
                return
            self._passcode.set(code)
            print("[lock] She has a new passcode" + ("" if self.enabled else "; the lock is switched off"))
            with self._mutex:
                voice_follows, self._voice_follows = self._voice_follows, False
            if voice_follows:
                self._say_how_things_stand()        # she has a passcode from here, whatever comes of the voice
                self._learn_the_voice()             # what was asked for when she had no passcode
            else:
                self._done()

    # ------------------------------------------------------------------
    # The Security page
    # ------------------------------------------------------------------

    def _ask_for(self, step: str, text: str = "", refused: bool = False) -> None:
        """Say what is wanted next of whoever is at the Security page."""
        with self._mutex:
            self._step = step
            self._step_until = time.monotonic() + STEP_FOR_S
            by = self._proves if step == "prove" else "voice" if step == "voice" else "passcode"
            events = self._listen(step == "voice" or (step == "prove" and by == "voice"), words=step == "voice")
            events.append(lambda: bus.emit("security.asked", step=step, by=by, text=text, refused=refused))
        self._tell(events)

    def _end_the_step(self, said: bool = True) -> list:
        """Nothing more is asked for. With the mutex held; returns what to
        say of it (nothing when something else is asked for at once)."""
        was, self._step, self._then, self._new = self._step, "", None, ""
        self._voice_follows = False
        if self._learning is not None:
            self._learning.set()
            self._learning = None
            self._to_learning.put(("stop", None))
        by = self.unlocks
        return [lambda: bus.emit("security.asked", step="", by=by, text="", refused=False)] if was and said else []

    def _leave_the_step(self) -> None:
        with self._mutex:
            events = self._end_the_step()
            if not self._locked:
                events = self._listen(False) + events
        self._tell(events)

    def _done(self) -> None:
        """What was tapped is done, or has come to nothing: the page is told
        that nothing more is asked for, and how things stand now."""
        with self._mutex:
            events = self._end_the_step(said=False)
            if not self._locked:
                events = self._listen(False) + events
            by = self.unlocks
            events.append(lambda: bus.emit("security.asked", step="", by=by, text="", refused=False))
        self._tell(events)
        self._say_how_things_stand()

    def _want(self, then: tuple) -> None:
        """Something on the Security page was tapped. What opens her is
        asked for first, unless she has nothing to be opened with or it was
        shown a moment ago. **For a voice that is to take the place of the
        one she knows it is the passcode, and she says so**: the voice that
        is to be replaced does not let the new one in. **For a passcode that
        is to take the place of the one she has it is that passcode too**:
        a voice that passes for her owner's does not give her another."""
        with self._mutex:
            if self._locked:
                return
            events = self._listen(False) + self._end_the_step(said=False)
            self._then = then
            anew = then[0] == "voice" and self.voiced and self.coded
            replaced = then[0] == "passcode" and self.coded
            shown = time.monotonic() < self._proved_until and (not (anew or replaced) or self._proved_by == "passcode")
            needs = (self.voiced or self.coded) and not shown
            # What her page asks for is what is asked for here; the passcode when she has no voice.
            self._proves = "voice" if self._voice_opens_now and not (anew or replaced) else "passcode"
        self._tell(events)
        if needs and anew:
            print("[lock] The Security page: a voice is to be learned anew, and the passcode is asked for first")
            self._say("code_for_voice")
        if needs and replaced:
            print("[lock] The Security page: a new passcode is wanted, and the one she has is asked for first")
        if needs:
            self._ask_for("prove", text=OLD_FIRST if replaced else "")
        else:
            self._carry_out()

    def _proved(self, by: str) -> None:
        with self._mutex:
            self._proved_until = time.monotonic() + PROVED_FOR_S
            self._proved_by = by
            if self._kept.passcode_only:        # kept from before she was open: whoever shows what opens her ends it
                self._kept.passcode_only = False
                self._keep()
        self._carry_out()

    def _carry_out(self) -> None:
        """Do what was tapped, or ask for what it needs."""
        with self._mutex:
            then, self._then = self._then, None
        if then is None:
            self._done()
        elif then[0] == "lock":
            self._kept.enabled = then[1]
            self._kept.save()
            print(f"[lock] The lock is switched {'on' if then[1] else 'off'}")
            if then[1] and not (self.voiced or self.coded):
                self._ask_for("new")                # on, with nothing to open her: a passcode first
            else:
                self._done()
        elif then[0] == "unlocks":
            self._kept.unlocks = then[1]
            self._kept.save()
            print(f"[lock] The lock's page asks for {'her voice' if then[1] == 'voice' else 'the passcode'}")
            if then[1] == "voice" and not self.voiced:
                self._learn_the_voice()
            elif then[1] == "passcode" and not self.coded:
                self._ask_for("new")
            else:
                self._done()
        elif then[0] == "passcode":
            self._ask_for("new")
        elif then[0] == "voice":
            self._learn_the_voice()

    # ------------------------------------------------------------------
    # Learning the voice
    # ------------------------------------------------------------------

    def _learn_the_voice(self) -> None:
        """Learn the voice, on a device that has a passcode. On one that has
        none the passcode is asked for first, and the voice is learned when
        it has been set: a voice is never the only thing that opens her."""
        if not self.coded:
            print("[lock] No voice is learned on a device without a passcode: a new passcode is asked for first")
            with self._mutex:
                self._voice_follows = True
            self._ask_for("new", text=PASSCODE_FIRST)
            return
        with self._mutex:
            ended = self._learning = threading.Event()
            while not self._to_learning.empty():
                self._to_learning.get_nowait()
        threading.Thread(target=self._learning_the_voice, args=(ended,), daemon=True, name="lock-learn").start()

    def _while_learning(self, what: str) -> None:
        """She has said her ask to its end, or somebody has begun to answer it."""
        if self._learning is not None:
            self._to_learning.put((what, None))

    def _answer(self, ended: threading.Event) -> Optional[tuple]:
        """What is said to her ask (the recording, and its words where the
        listener wrote them down), or None when nobody answers it."""
        deadline, waits_for = time.monotonic() + SAID_WITHIN_S, "her line"
        while not ended.is_set():
            try:
                what, audio = self._to_learning.get(timeout=max(0.01, deadline - time.monotonic()))
            except queue.Empty:
                return None
            if what == "heard":
                return audio
            if what == "said" and waits_for == "her line":
                deadline, waits_for = time.monotonic() + ANSWERED_WITHIN_S, "an answer"
            elif what == "speaking":
                deadline, waits_for = time.monotonic() + RECORDED_WITHIN_S, "its end"
        return None

    def _learning_the_voice(self, ended: threading.Event) -> None:
        """She asks to be told a few things and learns the voice from the
        recordings together. On a thread of its own."""
        threading.Thread(target=self._warm_up, daemon=True, name="lock-warm").start()
        samples: list[np.ndarray] = []
        unanswered, speech_s = 0, 0.0
        try:
            for ask in range(ASKS_AT_MOST):
                if ended.is_set():
                    return
                while not self._to_learning.empty():
                    self._to_learning.get_nowait()
                text = self._say("voice_first" if ask == 0 else "voice_next")
                self._ask_for("voice", text=text)
                audio = None
                for again in range(AGAIN_AT_MOST + 1):
                    heard = self._answer(ended)
                    if ended.is_set():
                        return
                    if heard is None:
                        break
                    if not asks_again(heard[1]):
                        audio = heard[0]
                        break
                    # Asked to say it again: the same words, and what asked
                    # for them is no sample of the voice.
                    if again == AGAIN_AT_MOST:
                        print("[lock] Asked to say it again once more: she goes on to the next")
                        break
                    print("[lock] Asked to say it again: she does, and what was said is not kept")
                    while not self._to_learning.empty():
                        self._to_learning.get_nowait()
                    self._say_again(text)
                    self._ask_for("voice", text=text)
                if audio is None:
                    unanswered += 1
                    if unanswered == 2:
                        print("[lock] Nobody went on: no voice was learned")
                        break
                    continue
                unanswered = 0
                samples.append(audio)
                if len(samples) >= SAMPLES:
                    self._ask_for("voice", text="Learning your voice")
                    speech_s = sum(self._enrollment.speech_seconds(sample, SAMPLE_RATE) for sample in samples)
                    if speech_s >= ENOUGH_SPEECH_S:
                        break
            if ended.is_set():
                return
            if len(samples) >= SAMPLES and speech_s >= ENOUGH_SPEECH_S:
                self._enrollment.enroll("", samples[0], SAMPLE_RATE, more=samples[1:], anew=True)
                print(f"[lock] A voice was learned from {speech_s:.1f} s of speech in {len(samples)} recordings"
                      + ("" if self.enabled else "; the lock is switched off"))
                self._say("enrolled")
            elif samples:
                speech_s = sum(self._enrollment.speech_seconds(sample, SAMPLE_RATE) for sample in samples)
                print(f"[lock] {speech_s:.1f} s of speech in {len(samples)} recordings: too little to learn a voice from "
                      f"({ENOUGH_SPEECH_S:.0f} s needed)")
                self._say("not_enough")
        except Exception as error:
            print(f"[lock] The voice could not be learned: {type(error).__name__}: {error}")
        finally:
            with self._mutex:
                mine = self._learning is ended
                if mine:
                    self._learning = None
            if mine:
                self._done()

    # ------------------------------------------------------------------
    # The user's name
    # ------------------------------------------------------------------

    def _on_named(self, name: str = "", **_kw) -> None:
        """The user typed their name on the screen: it is the one the app
        has for them from now on (the model is told it, and the upload page
        shows it). Empty takes it away. Not while she is locked."""
        if self._locked or not isinstance(name, str):
            return
        name = " ".join(name.split())[:NAME_CHARS].strip()
        state.active_user_name = name or None
        print("[lock] The user's name was " + ("set" if name else "taken away") + " at the screen")

    # ------------------------------------------------------------------
    # What runs out
    # ------------------------------------------------------------------

    def _watch(self) -> None:
        while not self._stopped.is_set():
            self._looks.wait(LOOKS_EVERY_S)
            self._looks.clear()
            if not self._stopped.is_set():
                self._look()

    def _look(self) -> None:
        with self._looking:
            now = time.monotonic()
            with self._mutex:
                page_over = self._locked and self._asked and now >= self._asked_until
                step_over = self._step in ("prove", "new", "again") and now >= self._step_until
            if page_over:
                self._take_the_page_down()
            if step_over:
                print("[lock] The Security page: nothing came of what was asked for")
                self._leave_the_step()
