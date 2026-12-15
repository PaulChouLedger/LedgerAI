"""
boot.without -- A start that has not got a model: she says so.

On 14 December the Orin NX's disk left two reads unanswered while Whisper
was being loaded. The boot gave up waiting after a minute and said she had
started; the lock opened and she welcomed the user. What he said next went
to a Whisper that was not there ("[whisper_engine] Model not loaded!"), and
his next question, heard, to an LLM that was not there ("[llm_client] LLM is
not loaded; no reply"). Nothing was said to him either time: "looks like
models were not loaded until later, no response after transcription
initially".

The boot now waits for a model for as long as it is being loaded
(boot/orchestrator.py), and says once that it is taking long. This file has
what she says then, what she says in place of her welcome when a model
could not be loaded at all, and `Without`: whenever she is spoken to and
cannot hear or cannot answer, she says which, where she used to say
nothing. With both models loaded it does nothing.

Every line is made by the voice when it is said; none is a recording.

    listens: "listener.state"  state "transcribing": a recording is given to Whisper
             "llm.error"       the LLM gave no reply
"""

from __future__ import annotations

import time
from typing import Callable, Iterable

from core.bus import bus
from device.health import check_service

# While the boot's screen is up and a model has been loading for longer
# than a start should take (BOOT_SERVICE_TIMEOUT_S). Said once.
TAKING_LONG = "This is taking me longer than usual. I am still getting ready."
# In place of the welcome, and whenever she is spoken to. A restart is what
# the user can do about it: the screen has one, and she cannot be told to.
CANNOT_HEAR = ("Something went wrong while I started, and I cannot hear what you say. "
               "Please restart me from my screen.")
CANNOT_ANSWER = ("Something went wrong while I started. I can hear you, but I cannot answer. "
                 "Please restart me from my screen.")
LINES = (TAKING_LONG, CANNOT_HEAR, CANNOT_ANSWER)

# The same line is not said twice within this long: one thing said to her
# is told once.
NOT_AGAIN_WITHIN_S = 6.0


def said_of(without: Iterable[str]) -> str:
    """What she says of a start without those models ("whisper", "llm"), or
    "" for a start that has both. Without Whisper she cannot hear, whatever
    else there is."""
    without = set(without)
    if "whisper" in without:
        return CANNOT_HEAR
    if "llm" in without:
        return CANNOT_ANSWER
    return ""


class Without:
    """Says that she cannot hear, or cannot answer, when she is spoken to
    and a model is not loaded. `speaker` is the app's (speech/speaker.py);
    `loaded` says whether "whisper" or "llm" is."""

    def __init__(self, speaker, loaded: Callable[[str], bool] = check_service,
                 now: Callable[[], float] = time.monotonic) -> None:
        self._speaker = speaker
        self._loaded = loaded
        self._now = now
        self._last: tuple[str, float] = ("", 0.0)
        bus.on("listener.state", self._on_listener)
        bus.on("llm.error", self._on_no_reply)

    def close(self) -> None:
        bus.off("listener.state", self._on_listener)
        bus.off("llm.error", self._on_no_reply)

    def _on_listener(self, state: str = "", **_kw) -> None:
        # What was recorded is given to Whisper now. Without Whisper nothing
        # comes of it, and nothing else would tell the user.
        if state == "transcribing" and not self._loaded("whisper"):
            self._say(CANNOT_HEAR, "heard nothing of what was said: Whisper is not loaded")

    def _on_no_reply(self, **_kw) -> None:
        # A reply that failed for another reason is not this file's to speak of.
        if not self._loaded("llm"):
            self._say(CANNOT_ANSWER, "has no reply to what was said: the LLM is not loaded")

    def _say(self, words: str, why: str) -> None:
        last, at = self._last
        now = self._now()
        if words == last and now - at < NOT_AGAIN_WITHIN_S:
            return
        self._last = (words, now)
        print(f"[boot] She {why}. She says so")
        self._speaker.enqueue(words)
