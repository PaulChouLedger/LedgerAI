"""
dialog.conversation -- What happens to each thing the user says, and whether she is asleep.

A transcript from the listener is either a voice command (shut down, sleep,
stop), which is carried out here, or anything else, which goes to the LLM;
the speaker reads the reply out.

She is asleep when she was told to sleep, or when nothing has happened for
as long as the Security page says (`asleep_after_s`). The wake phrase wakes
her, at the moment it is heard, and so does a tap on the screen; she then
says AWAKE.

After an answer to something that asked her for something, after that
greeting, and after the welcome that ends the boot, the user may go on
without the wake phrase: when the last of it has
sounded, the listener is told to listen ("follow_up.open"; how long is the
listener's, FOLLOW_UP_S). Nothing else she says is followed so: not the line
while she is still starting, not the reply to a command, not a shutdown's
lines, not an answer that was stopped, and nothing while she is muted or
asleep. **And not her answer to the user ending the conversation** ("No,
thank you. That's all.": `ends_the_conversation` in llm/said.py): she
answers it, and what comes next needs the wake phrase. **Nor her answer to a
remark** (LISTENS_ONLY_AFTER_WHAT_WAS_ASKED, below), **unless she ended that
answer with a question of her own** (LISTENS_AFTER_HER_QUESTION, below).

Locked (boot/lock.py), she answers nobody, and the wake phrase and a tap
do not wake her: they bring the lock's page up, and she is woken when she
has been opened.

**While the first setup is on the screen she answers nothing** (`setup_done`
is false): the names are typed, and what the room says is not a question.
She answers from "setup.done", as at any start.

**While she reads a document through she answers nothing** (llm/reads.py:
the model is at the document). She says so when the reading begins, with
how long it will take, and again to whatever is said to her meanwhile, in
words that need no model; woken meanwhile, she says it in place of her
greeting; and when it is over she says that she has read it. Told to stop
("Stop reading.", "Read it later.", or "Stop." when she is not speaking),
she stops and answers again. After a line she says to somebody who spoke
to her she listens as after an answer; after one she says unasked (that
the reading begins, that it is over) she does not. Shutting down and going to sleep are done as
ever. Nothing of it is said while she is locked, muted or asleep.

**When a summary report is ready, her greeting says so** (the user, 20
December: "If no new summary is available, regular starting greet line. If
summary is available, then a line stating so"): woken, or opened by the
lock, she says a line of boot/conversation_engine.py's summary lists in
place of her greeting, once; and when the documents have changed since the
last summary, she asks at a greeting of its own whether a new one is
wanted. A short yes or no to that is his answer to it; anything else is
answered as ever. The store says what is due, and keeps that it was said
when it has been said to its end; the lines and the store's reading are
boot/summary.py's, which aura.py hands her (`greets_with_the_summary`):
dialog does not reach into boot. The reading's line comes first.

**A line typed on the dashboard is the same conversation** (the user, 31
December: "if typed, reponse should be text only in the dashboard. puck
only reponsds when spoken to"): it goes to the same model with the same
turns before it, and is refused where something said to her is not
answered. Nothing is spoken for it, she does not listen after it, and it is
nobody at the device: it does not keep her awake. **It is answered while she
is asleep and while she is locked** (the user, 31 December, 21:50: whoever
types is not at the device, and after a quarter of an hour with nobody
there she is both): asleep she stays asleep, and locked she stays locked.
It waits for the first setup, and while she reads documents through she
answers nothing, typed or said. **It is no command**:
"go to sleep" typed is answered by the model. What it asks her to forget is
forgotten, because the model would say that it was.

    listens: "transcript.ready"  text=str
             "chat.typed"        id=int, text=str    a line typed on the dashboard (device/upload.py)
             "mute.toggled"      muted=bool
             "listener.wake"     the wake phrase was heard
             "sleep.wake"        the screen was tapped while she slept
             "sleep.ask"         "Sleep" was tapped on the screen's Shut down page: asleep, as when told to by voice
             "lock.state"        locked=bool     she is locked, or no longer; locked, the wake phrase does
                                 not wake her and "sleep.wake" is not said for it
             "lock.opened"       first=bool, greeting=str    she was opened: awake, and she greets with
                                 the lock's `greeting` (it has the user's name), unless it was the
                                 start's lock (`first`), after which the welcome is said as at any start
             "tts.started", "tts.finished"   she speaks
             "reading.waits"     documents=int    documents wait to be read through while the ingest still
                                 takes files in: she says she will read them, and how long when it is known
             "reading.begin"     documents=int, left_s=float, quiet=bool    she reads documents through, and
                                 answers nothing until "reading.end" (stopped=bool, quiet=bool); `quiet`:
                                 while she is asleep, and nothing is said of it
             "setup.done"                     the first setup on the screen is gone through: from then
                                 she answers what is said to her, as at any start
             and what else shows that somebody is there (SOMEBODY_IS_THERE)
             or that she is in the middle of something (BEGINS, ENDS)
    emits:   "chat.refused"      id=int, why=str     the typed line is not answered, in words the page shows
             "shutdown.begin"    she was told to shut down (shutdown.py counts the seconds)
             "sleep.begin"       she was told to sleep, or was left alone: the screen goes dark
             "sleep.wake"        the wake phrase was heard while she slept
             "mute.toggled"      muted=False     she was woken with the microphone muted: it is on again
             "follow_up.open"    since=float     an answer to what asked for something, the greeting, or the boot's welcome
                                 has been said to its end, at `since` by time.monotonic():
                                 what is said next needs no wake phrase
             "digest.said"       id=str          she has said to its end, as her greeting, that this summary report is ready
             "digest.asked"      she has asked him, as her greeting, whether a new summary report is wanted
             "digest.now", "digest.not_now"      his spoken yes or no to that (llm/digest_writer.py), as the page's
                                 "Write a new one" and "Not now"

Zero Qt imports. Whether she is asleep is kept here; a screen shows it.
"""

from __future__ import annotations

import re
import threading
import time

from core.bus import bus
from core.config import HOUSEHOLD_CONVERSATION_MODE_S
from core.state import state
from dialog.intents import detect_intent
from llm import engine as rule
from llm import reads
from llm.said import ends_the_conversation
from llm.told import NOTHING_TO_FORGET, SHE_FORGOT, asks_to_forget, told

# With nothing happening for as long as the Security page says she goes to
# sleep by herself (`asleep_after_s`): the screen goes dark, as when she is
# told to, and she says nothing, because nobody is there to hear it.
LOOKS_EVERY_S = 1.0         # how often it is looked at whether that long has passed
# Something happens when the wake phrase is heard, something is said to her
# (a transcript, below), she works out an answer or speaks, or a finger is on
# the screen. A document arriving, the ingest, an update and a report being
# sent are not somebody at the device.
SOMEBODY_IS_THERE = ("listener.wake", "screen.touched", "sleep.wake", "llm.started", "llm.finished",
                     "tts.started", "tts.finished", "shutdown.begin", "restart.begin", "shutdown.called_off",
                     "report.arm", "report.heard", "report.missed", "report.cancel")
# She does not fall asleep in the middle of one of these, however long it
# lasts, nor while she speaks: what begins each, and what ends it.
# (A restart is counted as a shutdown is, by dialog/shutdown.py, and called off by the same tap.)
BEGINS = {"llm.started": "an answer", "chat.started": "a typed answer", "shutdown.begin": "a shutdown", "restart.begin": "a shutdown",
          "report.arm": "a report"}
ENDS = {"llm.finished": "an answer", "chat.finished": "a typed answer", "shutdown.called_off": "a shutdown",
        "report.heard": "a report", "report.missed": "a report", "report.cancel": "a report"}

# What begins here is not an answer, and what she says from then on is not
# replied to without the wake phrase (a shutdown's lines, a restart's, the
# report page's): an answer that was being said when it began is not either.
NOT_REPLIED_TO = ("shutdown.begin", "restart.begin", "report.arm")

# What the dashboard shows for a typed line she does not answer now.
TYPED_IN_SETUP = "Finish the setup at the device first."
TYPED_READING = "She is reading your documents. Send it when she has finished."

GOING_TO_SLEEP = "Going to sleep. Say my name when you need me."
# What she says when she is woken, by the wake phrase or by a tap: short,
# right at any hour (it was "Good morning. I'm here.", at four in the afternoon
# too), and it gives the user the turn. Until 14 December it was "Hello. I'm
# here.": on the Orin NX she said it, listened for five seconds, and the user
# waited for her to go on. Like the welcome's lines (boot/conversation_engine.py)
# it offers no help and asks for nothing she could do.
AWAKE = "I'm here. Go ahead."


# She listens for a reply, with no wake phrase, to what she says in answer to
# something that asked her for something: a question or a request (by its
# words, as the engine tells one: a question mark, the way it begins, "my"
# and "our"), or anything she answered from the user's documents ("The boiler
# says F2."), or what asks her to think something through with him (the
# engine's THINKS_WITH, since 20 December: "Well, let's develop a plan to
# improve rag efficiency." was answered without the documents and not listened
# after, and his next words wanted the wake phrase). A remark she only
# acknowledges is answered and not listened after. Until 15 December every answer was: on the Orin NX that morning,
# opened by the passcode with friends in the room, their talk was taken for
# replies for four minutes, each "Okay.", "Good to know." and "How can I
# assist you now?" opening five seconds more ("We're not starting, we're done
# with the show.", "got some water on it."), until the user muted her. None
# of what was said there asked for anything by this rule. False: after every
# answer, as it was.
LISTENS_ONLY_AFTER_WHAT_WAS_ASKED = True


# ... and to an answer she herself ended with a question, whatever it was an
# answer to: she has asked him something, and he answers her. The Orin NX,
# 15 December, 22:21: asked who somebody was she said "Can you describe the
# person or provide more context?" and listened; what came was heard as two
# words that asked for nothing, she said "Can you ask something else related
# to your home or the documents I have?", and did not listen. The user: the
# conversation "ended with a question but the listener did not stay live".
# By her words alone: her last sentence ends in a question mark.
#
# Not when that question offers help (AN_OFFER_OF_HELP): "How can I assist
# you now?" in answer to the room's talk is what kept her listening that
# morning, and the user chose that such a line opens nothing. And not more
# than HER_QUESTIONS_IN_A_ROW times one after the other with nothing asked
# of her between: on a device that has learned no voice, a room that talks
# and a model that asks back would go on as that morning did. False: only
# what was said to her counts, as until 15 December, 22:23.
LISTENS_AFTER_HER_QUESTION = True
HER_QUESTIONS_IN_A_ROW = 2
# ... and to an answer to a remark, where a reply is held to the voice she has
# learned (boot/lock.py: she tells voices apart, and holds "reply" to her
# owner's): the room's talk that kept her listening on 15 December is then
# not taken for a reply, and his own remarks are a conversation going on. The
# board at 10.0.0.99, 23 December, 09:20 to 09:23: after three of seven
# answers she did not listen, and the user had to say the wake phrase to go
# on; he wanted her to stay live. Not more than REMARKS_IN_A_ROW times one
# after the other with nothing asked between. False: a remark is listened
# after only where she ended her answer with a question, as until 23 December.
LISTENS_AFTER_A_REMARK_IN_HIS_VOICE = True
REMARKS_IN_A_ROW = 3
AN_OFFER_OF_HELP = re.compile(r"\b(help|assist(ance)?)\b|\banything else\b|\bwhat (else )?can i do\b", re.IGNORECASE)


def asleep_after_s() -> float:
    """How long she is left alone before she sleeps, and is locked if the
    lock is on: what the Security page has now (state.asleep_after_min,
    fifteen minutes on a new device). Read at each look, so a change holds
    from the next one."""
    return state.asleep_after_min * 60.0


def she_asks(sentence: str) -> bool:
    """Whether she ended with a question that asks the user for something:
    her last sentence ends in a question mark and offers no help."""
    sentence = str(sentence or "").strip().rstrip("\"'”’)*").rstrip()
    return bool(LISTENS_AFTER_HER_QUESTION and sentence.endswith("?") and not AN_OFFER_OF_HELP.search(sentence))


_PARTS = re.compile(r"[,;:.!…]+|\s+(?:and|but|so)\s+", re.IGNORECASE)


def asks_for_something(text: str) -> bool:
    """Whether what was said asks her for something, by its words: all of
    it, or a part of it that begins as a question or a request does ("Not
    now, tell me about the lease"), or asks her to think something through
    with him ("Well, let's develop a plan")."""
    if not LISTENS_ONLY_AFTER_WHAT_WAS_ASKED or rule.ASKS is None:
        return True
    thinks = getattr(rule, "THINKS_WITH", None)
    return any(rule.ASKS.search(part) or rule.REQUEST.search(part) or (thinks is not None and thinks.search(part))
               for part in (text, *_PARTS.split(text)) if part.strip())


class Conversation:
    """Routes each transcript to a voice command or to the LLM, and keeps whether she is asleep."""

    def __init__(self, speaker, llm_client, data_dir=None, her_owner=None) -> None:
        """`her_owner` is the lock (boot/lock.py): whether a reply is held to
        the voice she has learned (LISTENS_AFTER_A_REMARK_IN_HIS_VOICE).
        Without one, none is."""
        self._speaker = speaker
        self._her_owner = her_owner
        self._llm_client = llm_client
        self._data_dir = data_dir           # where the summary reports are (llm/digest.py); None: the app's data/
        self._lock = threading.RLock()      # for what follows
        self._asleep = False
        self._last_happened = time.monotonic()      # when somebody was last there
        self._in_the_middle_of: set = set()         # of BEGINS, what has not ended
        # What she is doing now, counted: an answer, the greeting, a command.
        # An answer that ends after something else has begun is no longer
        # what the user would reply to.
        self._turn = 0
        self._then_listens = False      # what she says in this turn is all asked for, and may be replied to
        self._hers_in_a_row = 0         # answers listened after only because she ended them with a question, one after the other
        self._remarks_in_a_row = 0      # answers to remarks listened after because a reply is held to his voice, one after the other
        self._sounded = False           # she has begun to say something in this turn
        self._spoke_at = 0.0            # when her last sound ended
        # The listener stops the mic stream when muted, but a frame captured
        # just before the toggle can still produce a transcript. This flag
        # makes sure it is discarded.
        self._muted = False
        self._locked = False            # she is locked: nobody is answered, and she is not woken until she is opened
        # The first setup is on the screen (the names, the zone, the passcode):
        # the names are typed, and what the room says is not a question.
        # A process that has not loaded the settings is not in that setup
        # (the tests of this module, the simulation).
        self._in_setup = bool(getattr(state, "_loaded", False) and state.get("setup_done") is False)
        self._greets_with = ""          # what she says as she wakes, when the lock has opened her: its greeting
        self._answers_while_reading = False     # opened by the lock while she reads: she answers, and reads on between
        self._summary = None            # boot/summary.py, from aura.py: None, and no summary line is said
        self._marks = None              # (event, values, turn): said when her summary line has been said to its end
        self._asked_in = None           # the turn in which she asked whether a new summary is wanted
        bus.on("lock.state", self._on_lock)
        bus.on("lock.opened", self._on_opened)
        bus.on("mute.toggled", self._on_mute)
        bus.on("transcript.ready", self._on_transcript)
        bus.on("chat.typed", self._on_typed)
        bus.on("listener.wake", self._on_wake_phrase)
        bus.on("sleep.wake", self._on_wake)
        bus.on("sleep.ask", self._on_sleep_asked)
        bus.on("reading.waits", self._on_reading_waits)
        bus.on("reading.begin", self._on_reading)
        bus.on("reading.end", self._on_read)
        bus.on("setup.done", self._on_setup_done)
        for event in {*SOMEBODY_IS_THERE, *BEGINS, *ENDS}:
            bus.on(event, lambda event=event, **_kw: self._happened(event))
        bus.on("tts.started", self._on_speech)
        bus.on("tts.finished", self._on_speech_over)
        for event in NOT_REPLIED_TO:
            bus.on(event, lambda **_kw: self._something_else())
        self._stopped = threading.Event()
        threading.Thread(target=self._watch, daemon=True, name="asleep-after").start()

    def stop(self) -> None:
        """End the thread that looks whether she has been left alone."""
        self._stopped.set()

    # ----- Asleep and awake -----

    def _happened(self, event: str = "") -> None:
        """Somebody is there: the time she is left alone begins again. (Not for a typed line: whoever
        types is not at the device, and it would be kept awake, and open, with nobody there.)"""
        with self._lock:
            if not event.startswith("chat."):
                self._last_happened = time.monotonic()
            if event in BEGINS:
                self._in_the_middle_of.add(BEGINS[event])
            elif event in ENDS:
                self._in_the_middle_of.discard(ENDS[event])

    def _watch(self) -> None:
        while not self._stopped.wait(LOOKS_EVERY_S):
            self._look()

    def _look(self) -> None:
        """Asleep by herself, if nothing has happened for `asleep_after_s` and
        she is not in the middle of something. Muted makes no difference:
        the screen goes dark, and a tap wakes her (and ends the mute:
        `_on_wake`). The mute is not ended here: the microphone would come on
        by itself a quarter of an hour after somebody switched it off."""
        with self._lock:
            left_alone_s = time.monotonic() - self._last_happened
            if self._asleep or left_alone_s < asleep_after_s() or self._in_the_middle_of or self._speaker.is_playing():
                return
            self._asleep = True
            self._something_else()
            print(f"[conversation] Nothing has happened for {left_alone_s / 60:.0f} minutes: asleep")
            bus.emit("sleep.begin")

    def _go_to_sleep(self) -> None:
        """Told to sleep, by voice or at the screen: she says so, and the screen goes dark."""
        self._something_else()
        self._speaker.enqueue(GOING_TO_SLEEP)
        with self._lock:
            self._asleep = True
            bus.emit("sleep.begin")

    def _on_sleep_asked(self, **_kw) -> None:
        """"Sleep" was tapped on the screen: as when she is told to by voice.
        An answer she was working out or saying ends there, since whoever
        tapped it is no longer listening to it: by voice there is none, she
        hears nothing while she speaks. Not in the ten seconds before a
        shutdown or a restart, which go on to their end or to a tap."""
        with self._lock:
            if self._asleep or "a shutdown" in self._in_the_middle_of:
                return
        self._happened()
        self._something_else()      # before she is stopped: an answer that ends so is not one to reply to
        stopped = self._llm_client.abort()
        if self._speaker.is_playing():
            self._speaker.interrupt()
            stopped = True
        print("[conversation] Told to sleep at the screen" + (" (an answer was stopped)" if stopped else ""))
        self._go_to_sleep()

    def _on_wake_phrase(self, **_kw) -> None:
        """The wake phrase wakes her at the moment it is heard, whatever follows it.
        Not while she is locked: the lock hears the phrase too and brings its
        page up ("lock.state" with `asked`), she sleeps on, and nothing says
        that she was woken until she has been opened."""
        if self._in_setup:
            return
        if self._asleep and not self._locked:
            print("[conversation] Woken by the wake phrase")
            bus.emit("sleep.wake")

    def _on_wake(self, **_kw) -> None:
        """Woken, by the wake phrase (above) or by a tap on the dark screen:
        she says so, and then listens for what the user wants of her.

        Woken, she is no longer muted (the user, 14 December: "waking always
        ends the mute"). Muted, the speaker says nothing and the listener
        throws away what the microphone hears, so a device that fell asleep
        muted was awake at a tap, said no greeting and heard nothing until
        the control was tapped. It is said as the control says it, before
        the greeting is given to the speaker. Only here: awake, the mute is
        the user's, and locked it is the lock that ends it (boot/lock.py),
        before it opens her, so it is said once."""
        with self._lock:
            if not self._asleep or self._locked:
                return          # locked: it is the lock's page that comes up, and she sleeps on until she is opened
            self._asleep = False
            self._something_else()
            self._then_listens = True
            opened_with, self._greets_with = self._greets_with, ""
            greeting = opened_with or AWAKE
            reader = self._reader()
            if reader is not None and self._answers_while_reading:
                # Opened by the lock while she reads: the lock's greeting, how long the reading still
                # takes, and that she answers meanwhile.
                greeting = " ".join(filter(None, (opened_with, reads.answers_meanwhile(reader.documents, reader.left_s))))
            elif reader is not None:
                # She reads, and what he says next would not be answered: she says so in place of the
                # greeting, and listens as after it ("Read it later."). A summary's line waits.
                greeting = reads.says(reader.documents, reader.left_s)
            elif self._summary is not None:
                # A summary report ready, or the question whether a new one is wanted: in place of the
                # greeting, as a hello with his name when the lock has opened her.
                said, event, values = self._summary.summary_greeting(bool(opened_with), state.active_user_name,
                                                                     self._data_dir)
                if said:
                    greeting = said
                    self._says_of_the_summary(event, values)
            was_muted = self._muted
        if was_muted:
            print("[conversation] The microphone was muted: it is on again, now that she is woken")
            bus.emit("mute.toggled", muted=False)
        print("[conversation] Awake")
        self._speaker.enqueue(greeting)
        with self._lock:
            # She may have been speaking still ("Going to sleep...", and a
            # tap at once), and the greeting then begins no new speech.
            self._sounded = self._sounded or self._speaker.is_playing()
            if not self._sounded:
                self._then_listens = False      # the speaker did not take it

    # ----- While she reads a document through -----

    def _reader(self):
        """The reader (llm/reads.py) while she reads and answers nothing; None when she does not."""
        reader = getattr(self._llm_client, "reader", None)
        return reader if reader is not None and reader.reading else None

    def _may_speak_of_it(self) -> bool:
        with self._lock:
            return not (self._asleep or self._locked or self._muted)

    def _on_reading_waits(self, documents: int = 1, **_kw) -> None:
        """Documents wait to be read through, and the ingest is still taking files in: she says she
        will read them when they are all in. (Said at a quiet moment, as a reading begins.)"""
        if not self._may_speak_of_it():
            return
        self._something_else()
        print("[conversation] Documents wait to be read through while the ingest takes files in: she says so")
        self._speaker.enqueue(reads.will_read())

    def _on_reading(self, documents: int = 1, left_s: float = 0.0, quiet: bool = False, **_kw) -> None:
        """A reading has begun: she says so, and how long it will take. (It begins when she has
        neither spoken nor been spoken to for a while, so there is nothing of hers to end.)"""
        self._answers_while_reading = False
        if quiet:
            return
        self._something_else()
        if not self._may_speak_of_it():
            return
        print("[conversation] She reads documents through, and says how long it will take")
        self._speaker.enqueue(reads.says(documents, left_s, begins=True))

    def _on_read(self, documents: int = 0, stopped: bool = False, quiet: bool = False, **_kw) -> None:
        """The reading is over: she says so, unless she was told to stop, which she has answered."""
        self._answers_while_reading = False
        if quiet or stopped or not documents or not self._may_speak_of_it():
            return
        self._something_else()
        print("[conversation] She has read the documents through, and says so")
        self._speaker.enqueue(reads.has_read(documents))

    def _while_she_reads(self, text: str, intent, reader) -> None:
        """Something was said to her while she reads: told to stop she stops, and to anything else
        she says how long it will still take."""
        self._something_else()
        was_speaking = self._speaker.is_playing()
        if reads.asks_to_stop(text) or (intent == "quiet" and not was_speaking):
            reader.later()
            print("[conversation] Told to stop reading: she reads the rest when she is asleep")
            self._speaker.interrupt()
            self._says_and_listens(reads.READ_LATER)
            return
        if intent == "quiet":
            self._speaker.interrupt()
            print("[conversation] Told to be quiet while she reads: she is")
            return
        print("[conversation] Spoken to while she reads documents through: she says how long it will still take")
        self._says_and_listens(reads.says(reader.documents, reader.left_s))

    def _says_and_listens(self, line: str) -> None:
        """Say `line` to somebody who spoke to her, and listen when it has been said, as after an
        answer: "Read it later." then needs no wake phrase. (What she says of a reading unasked,
        that it begins and that it is over, is not listened after: nobody may be there, and the
        room's talk would be taken for a reply.)"""
        self._speaker.enqueue(line)
        with self._lock:
            if self._speaker.is_playing():
                self._then_listens = self._sounded = True

    # ----- What he told her of himself -----

    def _forget(self, what: str) -> str:
        """Forget the thing nearest to `what`, and what she says of it."""
        says, thing = told.forgets(what)
        # ... and what he said of it in this conversation, which is not kept yet, and which she is not to
        # answer from either.
        waiting = self._llm_client.forgot(what)
        if thing is None and waiting and says == NOTHING_TO_FORGET:
            says = SHE_FORGOT.format(said=waiting[-1])
        print("[conversation] Asked to forget something he told her: "
              + ("one thing is forgotten" if thing or waiting else "nothing is forgotten"))
        return says

    # ----- Locked -----

    def _on_lock(self, locked: bool = False, **_kw) -> None:
        with self._lock:
            if locked and not self._locked:
                self._something_else()      # what she was saying is not replied to
            self._locked = bool(locked)

    def _on_opened(self, first: bool = False, greeting: str = "", **_kw) -> None:
        """She was opened, by her owner's voice or the passcode."""
        with self._lock:
            self._locked = False
            self._happened()
            was_asleep = self._asleep
            # Opened after she slept, she greets with the lock's line, which
            # has the user's name; the start's lock is followed by the welcome.
            self._greets_with = "" if first else str(greeting or "")
            # Opened while she reads (the user, 29 December: she answers, and the reading goes on
            # between); until the reading ends.
            self._answers_while_reading = self._answers_while_reading or (not first and self._reader() is not None)
            if first:
                # The start's lock: the welcome follows (aura.py), as at any
                # start, also when she fell asleep waiting to be opened.
                self._asleep = False
        if was_asleep:
            # Awake, for the screen too; and she greets (_on_wake hears it),
            # but after the start's lock.
            bus.emit("sleep.wake")

    # ----- Listening on after she has spoken -----

    def _something_else(self) -> int:
        """She begins on something new: what she was saying is no longer what
        the user would reply to. Returns the new turn's number."""
        with self._lock:
            self._turn += 1
            self._then_listens = self._sounded = False
            return self._turn

    def _answer(self, text: str, turn: int, ended: bool = False) -> None:
        """Have the LLM answer, and when the answer is all written, listen on
        once it has been said: when what is answered here asked for
        something or was answered from the user's documents, or when she
        ended the answer with a question of her own; and not when the user
        `ended` the conversation with it. On a thread of its own."""
        answered = self._llm_client.stream_chat(text)
        asked = ended or asks_for_something(text) or bool(getattr(self._llm_client, "gave_passages", False))
        hers = not ended and she_asks(getattr(self._llm_client, "last_sentence", ""))
        with self._lock:
            if turn != self._turn:
                return          # stopped, or the next question has come
            if asked:
                self._hers_in_a_row = self._remarks_in_a_row = 0
            elif self._sounded and answered is not False:
                if hers and self._hers_in_a_row < HER_QUESTIONS_IN_A_ROW:
                    self._hers_in_a_row += 1
                    asked = True
                    print("[conversation] What was said asked for nothing, and she ended her answer with a question: "
                          "she listens for a reply to it")
                elif hers:
                    self._hers_in_a_row = 0
                    print(f"[conversation] What was said asked for nothing, and she has ended {HER_QUESTIONS_IN_A_ROW} "
                          "answers in a row with a question already: she answers, and does not listen for a reply")
                elif not ended and self._held_to_his_voice() and self._remarks_in_a_row < REMARKS_IN_A_ROW:
                    self._remarks_in_a_row += 1
                    asked = True
                    print("[conversation] What was said asked for nothing, and a reply is held to his voice: "
                          "she listens for one")
                elif self._held_to_his_voice():
                    self._remarks_in_a_row = 0
                    print(f"[conversation] What was said asked for nothing {REMARKS_IN_A_ROW} times in a row: "
                          "she answers, and does not listen for a reply")
                else:
                    print("[conversation] What was said asked for nothing: she answers, and does not listen for a reply")
            # Every sentence was given to the speaker as it was written, so
            # an answer of which nothing has begun to sound has none. The
            # phrase said while an answer is worked out ("Let me check the
            # lease.") is not one: after it alone there is nothing to reply to.
            self._then_listens = self._sounded and answered is not False and asked and not ended
        self._listen_on()

    def _held_to_his_voice(self) -> bool:
        """Whether a reply with no wake phrase is heard only in the voice she
        has learned (LISTENS_AFTER_A_REMARK_IN_HIS_VOICE)."""
        owner = self._her_owner
        try:
            return bool(LISTENS_AFTER_A_REMARK_IN_HIS_VOICE and owner is not None
                        and owner.tells_voices_apart() and owner.holds("reply"))
        except Exception as e:
            print(f"[conversation] Whether a reply is held to his voice could not be told: {type(e).__name__}")
            return False

    def _on_speech(self, **_kw) -> None:
        with self._lock:
            self._sounded = True

    def _on_speech_over(self, **_kw) -> None:
        with self._lock:
            self._spoke_at = time.monotonic()
            marks = None
            if self._marks and self._marks[2] == self._turn and not self._speaker.is_playing():
                marks, self._marks = self._marks, None
        if marks:
            print("[conversation] " + ("She has said that a summary report is ready" if marks[0] == "digest.said"
                                       else "She has asked whether a new summary report is wanted"))
            bus.emit(marks[0], **marks[1])
        self._listen_on()

    # ----- The summary report -----

    def greets_with_the_summary(self, summary) -> None:
        """`summary`: boot/summary.py (`summary_greeting`, `summary_answer`, `summary_line`)."""
        self._summary = summary

    def _says_of_the_summary(self, event: str, values: dict) -> None:
        """Her greeting in this turn is a summary's line: it is marked when it has been said to its end
        (`_on_speech_over`), and a question opens his answer to it. Cut short, it is said again."""
        with self._lock:
            self._marks = (event, dict(values), self._turn)
            self._asked_in = self._turn if event == "digest.asked" else None
        print("[conversation] Her greeting " + ("says that a summary report is ready" if event == "digest.said"
                                                else "asks whether a new summary report is wanted"))

    def _summary_answered(self, answer: str) -> None:
        """His yes or no to whether a new summary is wanted: what the page's two buttons do."""
        self._something_else()
        if self._speaker.is_playing():
            self._speaker.interrupt()
        if answer == "yes":
            print("[conversation] He wants a new summary report: it is begun")
            bus.emit("digest.now")
            self._speaker.enqueue(self._summary.summary_line("summary_will_write"))
        else:
            print("[conversation] He wants no new summary report now")
            bus.emit("digest.not_now")
            self._speaker.enqueue(self._summary.summary_line("summary_not_now"))

    def the_welcome(self, summary: tuple = ()) -> None:
        """The welcome that ends the boot has been given to the speaker.
        When it has been said to its end she listens, as after she is woken,
        so what is said next needs no wake phrase. The line while she is
        still starting is not this: the listener is not running then.
        `summary`: (event, values) when the welcome is a summary's line
        (boot/summary.py's `summary_greeting`), marked as at a wake."""
        with self._lock:
            if not self._speaker.is_playing() and not self._sounded:
                return
            self._then_listens = True
            self._sounded = True
        if summary:
            self._says_of_the_summary(*summary)
        self._listen_on()

    def _listen_on(self) -> None:
        """If an answer, the greeting or the boot's welcome has now been said
        to its end, tell the listener, once. Her last sound ends when the
        speaker says so, which may be before the model has written the
        answer's last token."""
        with self._lock:
            if not (self._then_listens and self._sounded) or self._speaker.is_playing():
                return
            self._then_listens = False
            if self._muted or self._asleep or self._in_setup:
                return
            since = self._spoke_at
        bus.emit("follow_up.open", since=since)

    def _on_setup_done(self, **_kw) -> None:
        """The first setup is gone through: she answers as at any start."""
        with self._lock:
            self._in_setup = False
        print("[conversation] The first setup is done: she listens")

    # ----- What is said to her -----

    def _on_mute(self, muted: bool = False, **_kw) -> None:
        self._muted = muted
        if muted:
            self._something_else()

    def _on_transcript(self, text: str = "", **_kw) -> None:
        if not text:
            return
        speaker, llm_client = self._speaker, self._llm_client

        # Inviolable mute gate: if muted, discard everything — no LLM, no TTS.
        if self._muted:
            print(f"[conversation] Ignoring transcript while muted: \"{text[:60]}\"")
            return
        if self._locked:
            print("[conversation] Ignoring what was said while she is locked")
            return
        if self._in_setup:
            print("[conversation] Ignoring what was said while the first setup is on the screen")
            return
        self._happened()

        # Reset conversation mode timer (keep wake-word bypass active
        # while a conversation is flowing)
        if time.monotonic() < state.conversation_mode_until:
            state.conversation_mode_until = time.monotonic() + HOUSEHOLD_CONVERSATION_MODE_S

        # Asleep, the wake phrase has woken her before a transcript comes, and
        # she speaks while what followed it was said. A transcript reaches her
        # asleep only with the wake word switched off, when there is no phrase
        # to wake her with: it wakes her then, and nothing else comes of it.
        if self._asleep:
            print(f"[conversation] Woken by: \"{text}\"")
            bus.emit("sleep.wake")
            return

        # Her question whether a new summary is wanted: a short yes or no is
        # his answer to it, and the window is shut by anything said.
        with self._lock:
            asked = self._asked_in is not None and self._asked_in == self._turn and not speaker.is_playing()
            if asked:
                self._asked_in = None
        answer = self._summary.summary_answer(text) if asked and self._summary is not None else ""
        if answer:
            self._summary_answered(answer)
            return

        # Check for local intents (shutdown, etc.) before LLM
        intent = detect_intent(text)
        if intent == "shutdown":
            print(f"[conversation] Shutdown intent detected: \"{text}\"")
            bus.emit("shutdown.begin")
            return
        if intent == "sleep":
            print(f"[conversation] Sleep intent detected: \"{text}\"")
            self._go_to_sleep()
            return
        reader = self._reader()
        if reader is not None and (not self._answers_while_reading or reads.asks_to_stop(text)):
            self._while_she_reads(text, intent, reader)
            return
        if reader is not None:
            print("[conversation] Spoken to while she reads, after the lock opened her: she answers, and reads on after")
        if intent == "quiet":
            # Stop the answer being worked out and the one being spoken. The
            # silence is the reply; with nothing to stop, say it was heard.
            self._something_else()
            stopped = llm_client.abort()
            stopped = speaker.is_playing() or stopped
            speaker.interrupt()
            print(f"[conversation] Quiet intent detected: \"{text}\""
                  f" ({'an answer was stopped' if stopped else 'nothing to stop'})")
            if not stopped:
                speaker.enqueue("Got it, I'll keep quiet.")
            return

        # "Forget that I get up at six.": what she keeps of what he told her
        # of himself (llm/told.py) loses the thing nearest to those words,
        # and she says which, in his own words, so that a wrong one is heard.
        forget = asks_to_forget(text)
        if forget is not None:
            self._something_else()
            llm_client.abort()
            speaker.interrupt()
            speaker.enqueue(self._forget(forget))
            return

        # A word or two heard while Aura is speaking ("yeah", "mm-hmm", "ok")
        # is not a question: she goes on, with what she is saying and with
        # the rest of the reply.
        if speaker.is_playing() and len(text.split()) <= 2 and len(text) < 15:
            print(f"[conversation] Backchannel during speech, not interrupting: \"{text}\"")
            return

        # Anything else is the next question: the reply being worked out and
        # the one being spoken end here.
        turn = self._something_else()
        llm_client.abort()
        if speaker.is_playing():
            speaker.interrupt()
            print(f"[conversation] Interrupted speech for: \"{text[:60]}\"")

        # The user has said that there is nothing more: she answers that, as
        # she answers anything, and does not listen for a reply to it. The
        # Orin NX, 14 December: told "I don't need anything right now. Thank
        # you." she said "Okay." and the face listened for five seconds more.
        ended = ends_the_conversation(text)
        if ended:
            print("[conversation] The user ended the conversation: she answers, and does not listen for a reply")

        # Nothing is said while the answer is worked out: the first thing the
        # user hears is its first sentence.
        threading.Thread(
            target=self._answer,
            args=(text, turn, ended),
            daemon=True,
            name="llm-stream",
        ).start()

    def _on_typed(self, id: int = 0, text: str = "", **_kw) -> None:
        """A line typed on the dashboard. What she is saying, and what she listens for after it, are
        left as they are. (Muted, or answering already, the client refuses it.)"""
        with self._lock:
            why = (TYPED_IN_SETUP if self._in_setup
                   else TYPED_READING if self._reader() is not None and not self._answers_while_reading else "")
        if why:
            print(f"[conversation] The typed line {id} is not answered: {why}")
            bus.emit("chat.refused", id=id, why=why)
            return
        forget = asks_to_forget(text)
        threading.Thread(
            target=self._llm_client.answer_typed,
            args=(id, text, None if forget is None else lambda: self._forget(forget)),
            daemon=True,
            name="llm-typed",
        ).start()
