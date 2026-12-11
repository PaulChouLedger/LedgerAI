"""
llm.client -- One reply at a time, from the LLM to the speaker.

Asks the engine (llm/engine.py) for the reply to what the user said, puts
each sentence on the bus as soon as the model has finished it (a long first
sentence comes from the engine in two parts, the first ending in a comma),
and keeps the last few turns so the model sees the conversation so far. A conversation
ends when nothing has been asked for a while. The reply being generated can
be cancelled.

    emits:   "llm.started"   text=str   (what the user said)
             "llm.sentence"  text=str
             "llm.error"     error=str
             "llm.finished"
    listens: "mute.toggled"  muted=bool

Zero Qt imports.
"""

from __future__ import annotations

import threading
import time
from typing import Optional

from core.bus import bus
from llm.engine import llm_engine

# The turns the model is shown of the conversation so far. Each is a question
# and its reply.
MAX_TURNS = 4

# A conversation is over when this many seconds have passed since its last
# reply. What is asked after that begins a new one: the model is not shown
# the old turns, and the documents are not searched for the question together
# with the old ones. Long enough to ring the plumber and come back for the
# electrician's number; not so long that the evening's questions are answered
# with the morning's in mind.
CONVERSATION_ENDS_AFTER_S = 300


class LLMClient:
    """Gets the reply to each thing the user says and emits it sentence by sentence."""

    def __init__(self) -> None:
        self._turn_history: list = []               # [(user_text, assistant_text), ...]
        self._last_reply_at = 0.0                   # when the last of them was kept, on the monotonic clock
        # The reply being generated, as the event that cancels it; None when
        # there is none. Each reply has its own, so starting the next reply
        # cannot un-cancel the last.
        self._reply: Optional[threading.Event] = None
        self._reply_lock = threading.Lock()
        # While muted no reply is started, and the one being generated is
        # cancelled: the speaker would drop its sentences anyway.
        self._muted = False
        bus.on("mute.toggled", self._on_mute_toggled)

    def _on_mute_toggled(self, muted: bool = False, **_kw) -> None:
        self._muted = muted
        if muted:
            print("[llm_client] Mute on — aborting any in-flight generation")
            self.abort()

    def abort(self) -> bool:
        """Cancel the reply being generated: nothing more of it is sent to the
        speaker. Returns whether there was one."""
        with self._reply_lock:
            reply, self._reply = self._reply, None
        if reply is None:
            return False
        reply.set()
        return True

    def stream_chat(self, text: str) -> None:
        """Generate the reply to `text` and emit it sentence by sentence.
        Returns when the reply is finished or cancelled."""
        if self._muted:
            print(f"[llm_client] Skipping stream_chat — muted: '{text[:60]}'")
            bus.emit("llm.finished")
            return

        cancelled = threading.Event()
        with self._reply_lock:
            previous, self._reply = self._reply, cancelled
        if previous is not None:
            previous.set()

        bus.emit("llm.started", text=text)
        try:
            self._reply_to(text, cancelled)
        finally:
            with self._reply_lock:
                if self._reply is cancelled:
                    self._reply = None
        bus.emit("llm.finished")

    def _reply_to(self, text: str, cancelled: threading.Event) -> None:
        """Emit the sentences of the reply until `cancelled` is set, and keep
        the turn."""
        if not llm_engine.loaded:
            print("[llm_client] LLM is not loaded; no reply")
            bus.emit("llm.error", error="LLM is not loaded")
            return

        if time.monotonic() - self._last_reply_at > CONVERSATION_ENDS_AFTER_S:
            self._turn_history = []
        history = []
        for question, reply in self._turn_history:
            history += [{"role": "user", "content": question}, {"role": "assistant", "content": reply}]

        said: list = []
        try:
            for sentence in llm_engine.reply(text, history, cancelled):
                if cancelled.is_set():
                    break
                if not said:
                    part = ", as far as its first comma" if sentence.endswith((",", ";", ":")) else ""
                    print(f"[llm_client] first sentence to TTS{part} ({len(sentence)} chars)")
                said.append(sentence)
                bus.emit("llm.sentence", text=sentence)
        except Exception as e:
            if cancelled.is_set():
                print("[llm_client] Generation aborted")
            else:
                print(f"[llm_client] Generation error: {e}")
                bus.emit("llm.error", error=str(e))

        # The turn as the user heard it: a reply that was cut short is kept
        # as far as it got.
        if said:
            self._turn_history = [*self._turn_history, (text, " ".join(said))][-MAX_TURNS:]
            self._last_reply_at = time.monotonic()
