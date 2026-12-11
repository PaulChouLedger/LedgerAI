"""
dialog.conversation -- What happens to each thing the user says.

A transcript from the listener is either a voice command (shut down, sleep,
stop), which is carried out here, or anything else, which goes to the LLM;
the speaker reads the reply out.

    listens: "transcript.ready"  text=str
             "mute.toggled"      muted=bool
    emits:   "shutdown.begin", "sleep.begin", "sleep.wake"

Zero Qt imports: whether the screen is asleep comes in as a function.
"""

from __future__ import annotations

import threading
import time
from typing import Callable

from core.bus import bus
from core.config import HOUSEHOLD_CONVERSATION_MODE_S
from core.state import state
from dialog.intents import detect_intent


class Conversation:
    """Routes each transcript to a voice command or to the LLM."""

    def __init__(self, speaker, llm_client, is_sleeping: Callable[[], bool]) -> None:
        self._speaker = speaker
        self._llm_client = llm_client
        self._is_sleeping = is_sleeping
        # The listener stops the mic stream when muted, but a frame captured
        # just before the toggle can still produce a transcript. This flag
        # makes sure it is discarded.
        self._muted = False
        bus.on("mute.toggled", self._on_mute)
        bus.on("transcript.ready", self._on_transcript)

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

        # Reset conversation mode timer (keep wake-word bypass active
        # while a conversation is flowing)
        if time.time() < state.conversation_mode_until:
            state.conversation_mode_until = time.time() + HOUSEHOLD_CONVERSATION_MODE_S

        # If sleeping, any speech wakes up
        if self._is_sleeping():
            print(f"[conversation] Voice wake from sleep: \"{text}\"")
            bus.emit("sleep.wake")
            return

        # Check for local intents (shutdown, etc.) before LLM
        intent = detect_intent(text)
        if intent == "shutdown":
            print(f"[conversation] Shutdown intent detected: \"{text}\"")
            speaker.enqueue("Initiating shutdown.")
            bus.emit("shutdown.begin")
            return
        if intent == "sleep":
            print(f"[conversation] Sleep intent detected: \"{text}\"")
            speaker.enqueue("Going to sleep. Say my name when you need me.")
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
