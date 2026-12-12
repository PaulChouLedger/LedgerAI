"""
dialog.conversation -- What happens to each thing the user says, and whether she is asleep.

A transcript from the listener is either a voice command (shut down, sleep,
stop), which is carried out here, or anything else, which goes to the LLM;
the speaker reads the reply out.

She is asleep when she was told to sleep, or when nothing has happened for
ASLEEP_AFTER_S. The wake phrase wakes her, at the moment it is heard, and so
does a tap on the screen; she then says AWAKE.

    listens: "transcript.ready"  text=str
             "mute.toggled"      muted=bool
             "listener.wake"     the wake phrase was heard
             "sleep.wake"        the screen was tapped while she slept
             and what else shows that somebody is there (SOMEBODY_IS_THERE)
             or that she is in the middle of something (BEGINS, ENDS)
    emits:   "shutdown.begin"    she was told to shut down (shutdown.py counts the seconds)
             "sleep.begin"       she was told to sleep, or was left alone: the screen goes dark
             "sleep.wake"        the wake phrase was heard while she slept

Zero Qt imports. Whether she is asleep is kept here; a screen shows it.
"""

from __future__ import annotations

import threading
import time

from core.bus import bus
from core.config import HOUSEHOLD_CONVERSATION_MODE_S
from core.state import state
from dialog.intents import detect_intent

# With nothing happening for this long she goes to sleep by herself: the
# screen goes dark, as when she is told to, and she says nothing, because
# nobody is there to hear it.
ASLEEP_AFTER_S = 15 * 60.0
LOOKS_EVERY_S = 1.0         # how often it is looked at whether that long has passed
# Something happens when the wake phrase is heard, something is said to her
# (a transcript, below), she works out an answer or speaks, or a finger is on
# the screen. A document arriving, the ingest, an update and a report being
# sent are not somebody at the device.
SOMEBODY_IS_THERE = ("listener.wake", "screen.touched", "sleep.wake", "llm.started", "llm.finished",
                     "tts.started", "tts.finished", "shutdown.begin", "shutdown.called_off",
                     "report.arm", "report.heard", "report.missed", "report.cancel")
# She does not fall asleep in the middle of one of these, however long it
# lasts, nor while she speaks: what begins each, and what ends it.
BEGINS = {"llm.started": "an answer", "shutdown.begin": "a shutdown", "report.arm": "a report"}
ENDS = {"llm.finished": "an answer", "shutdown.called_off": "a shutdown",
        "report.heard": "a report", "report.missed": "a report", "report.cancel": "a report"}

GOING_TO_SLEEP = "Going to sleep. Say my name when you need me."
# What she says when she is woken, by the wake phrase or by a tap: short, and
# right at any hour (it was "Good morning. I'm here.", at four in the afternoon too).
AWAKE = "Hello. I'm here."


class Conversation:
    """Routes each transcript to a voice command or to the LLM, and keeps whether she is asleep."""

    def __init__(self, speaker, llm_client) -> None:
        self._speaker = speaker
        self._llm_client = llm_client
        self._lock = threading.RLock()      # for the three that follow
        self._asleep = False
        self._last_happened = time.monotonic()      # when somebody was last there
        self._in_the_middle_of: set = set()         # of BEGINS, what has not ended
        # The listener stops the mic stream when muted, but a frame captured
        # just before the toggle can still produce a transcript. This flag
        # makes sure it is discarded.
        self._muted = False
        bus.on("mute.toggled", self._on_mute)
        bus.on("transcript.ready", self._on_transcript)
        bus.on("listener.wake", self._on_wake_phrase)
        bus.on("sleep.wake", self._on_wake)
        for event in {*SOMEBODY_IS_THERE, *BEGINS, *ENDS}:
            bus.on(event, lambda event=event, **_kw: self._happened(event))
        self._stopped = threading.Event()
        threading.Thread(target=self._watch, daemon=True, name="asleep-after").start()

    def stop(self) -> None:
        """End the thread that looks whether she has been left alone."""
        self._stopped.set()

    # ----- Asleep and awake -----

    def _happened(self, event: str = "") -> None:
        """Somebody is there: the time she is left alone begins again."""
        with self._lock:
            self._last_happened = time.monotonic()
            if event in BEGINS:
                self._in_the_middle_of.add(BEGINS[event])
            elif event in ENDS:
                self._in_the_middle_of.discard(ENDS[event])

    def _watch(self) -> None:
        while not self._stopped.wait(LOOKS_EVERY_S):
            self._look()

    def _look(self) -> None:
        """Asleep by herself, if nothing has happened for ASLEEP_AFTER_S and
        she is not in the middle of something. Muted makes no difference:
        the screen goes dark, and a tap wakes her."""
        with self._lock:
            left_alone_s = time.monotonic() - self._last_happened
            if self._asleep or left_alone_s < ASLEEP_AFTER_S or self._in_the_middle_of or self._speaker.is_playing():
                return
            self._asleep = True
            print(f"[conversation] Nothing has happened for {left_alone_s / 60:.0f} minutes: asleep")
            bus.emit("sleep.begin")

    def _on_wake_phrase(self, **_kw) -> None:
        """The wake phrase wakes her at the moment it is heard, whatever follows it."""
        if self._asleep:
            print("[conversation] Woken by the wake phrase")
            bus.emit("sleep.wake")

    def _on_wake(self, **_kw) -> None:
        """Woken, by the wake phrase (above) or by a tap on the dark screen: she says so."""
        with self._lock:
            if not self._asleep:
                return
            self._asleep = False
        print("[conversation] Awake")
        self._speaker.enqueue(AWAKE)

    # ----- What is said to her -----

    def _on_mute(self, muted: bool = False, **_kw) -> None:
        self._muted = muted

    def _on_transcript(self, text: str = "", **_kw) -> None:
        if not text:
            return
        speaker, llm_client = self._speaker, self._llm_client

        # Inviolable mute gate: if muted, discard everything — no LLM, no TTS.
        if self._muted:
            print(f"[conversation] Ignoring transcript while muted: \"{text[:60]}\"")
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

        # Check for local intents (shutdown, etc.) before LLM
        intent = detect_intent(text)
        if intent == "shutdown":
            print(f"[conversation] Shutdown intent detected: \"{text}\"")
            bus.emit("shutdown.begin")
            return
        if intent == "sleep":
            print(f"[conversation] Sleep intent detected: \"{text}\"")
            speaker.enqueue(GOING_TO_SLEEP)
            with self._lock:
                self._asleep = True
                bus.emit("sleep.begin")
            return
        if intent == "quiet":
            # Stop the answer being worked out and the one being spoken. The
            # silence is the reply; with nothing to stop, say it was heard.
            stopped = llm_client.abort()
            stopped = speaker.is_playing() or stopped
            speaker.interrupt()
            print(f"[conversation] Quiet intent detected: \"{text}\""
                  f" ({'an answer was stopped' if stopped else 'nothing to stop'})")
            if not stopped:
                speaker.enqueue("Got it, I'll keep quiet.")
            return

        # A word or two heard while Aura is speaking ("yeah", "mm-hmm", "ok")
        # is not a question: she goes on, with what she is saying and with
        # the rest of the reply.
        if speaker.is_playing() and len(text.split()) <= 2 and len(text) < 15:
            print(f"[conversation] Backchannel during speech, not interrupting: \"{text}\"")
            return

        # Anything else is the next question: the reply being worked out and
        # the one being spoken end here.
        llm_client.abort()
        if speaker.is_playing():
            speaker.interrupt()
            print(f"[conversation] Interrupted speech for: \"{text[:60]}\"")

        # Nothing is said while the answer is worked out: the first thing the
        # user hears is its first sentence.
        threading.Thread(
            target=llm_client.stream_chat,
            args=(text,),
            daemon=True,
            name="llm-stream",
        ).start()
