"""
llm.client -- One reply at a time, from the LLM to the speaker.

Asks the engine (llm/engine.py) for the reply to what the user said, puts
each sentence on the bus as soon as the model has finished it (a long first
sentence comes from the engine in two parts, the first ending in a comma),
and keeps the last few turns so the model sees the conversation so far. A conversation
ends when nothing has been asked for a while. The reply being generated can
be cancelled.

A question that is given passages of the documents waits for the model to
read them. For such a question, and for no other, a phrase is said meanwhile
("Let me check the lease."), which the small model writes from the question
(llm/filler.py). When what it wrote may not be said, or there is no small
model to ask, a plain one is said in its place ("Let me look into that."):
the user's rule of 16 December is that she says something whenever the
documents are read for what was said. It is said before the answer's first
sentence or not at all, the speaker says the answer after it, and it is no
part of the turn the model is shown later: it is not the model's own.

What the user said waits with the keeper (llm/keeps.py) until the
conversation has ended, and what he told her of himself is kept then.

    emits:   "llm.started"   text=str   (what the user said)
             "llm.filler"    text=str   (the phrase, to be said before the answer)
             "llm.sentence"  text=str
             "llm.error"     error=str
             "llm.finished"
    listens: "mute.toggled"  muted=bool
             "sleep.begin", "shutdown.begin", "restart.begin"   the conversation is over: what was told is kept now

Zero Qt imports.
"""

from __future__ import annotations

import threading
import time
from typing import Optional

from core.bus import bus
from llm.engine import llm_engine
from llm.filler import filler
from llm import kept
from llm.keeps import Keeper
from llm.reads import reader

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

# The phrase said while she reads names what is looked up ("Let me check the lease.") only when the
# search was sure of what it found (llm/engine.py, SURE_FROM). What she reads after she did not know
# without it may be about something else altogether, and a plain phrase is said then ("Let me have a
# look."): on the Orin NX on 17 December "Okay, so what's the plan?", said to her welcome, got "Let me
# check the plan." while she read ten passages of a household's budget. False: the small model's
# phrase whenever she reads, as until then.
NAMES_IT_ONLY_WHEN_SURE = True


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
        # Whether the reply that was asked for last was given passages of
        # the user's documents: the conversation listens for a reply to an
        # answer that came from them, whatever the words it was asked in.
        self.gave_passages = False
        # The last sentence of that reply as it was given to the speaker:
        # when she ended with a question of her own, the conversation
        # listens for the reply to it.
        self.last_sentence = ""
        # While muted no reply is started, and the one being generated is
        # cancelled: the speaker would drop its sentences anyway.
        self._muted = False
        bus.on("mute.toggled", self._on_mute_toggled)
        # The small model that writes the phrases is loaded now, in a process
        # of its own, so the first question does not wait for it.
        filler.start()
        # What the user tells her of himself is kept when the conversation
        # has ended: by itself after a while with nothing said, and at once
        # when she is put to sleep or the power is to go.
        self.keeper = Keeper(lambda *asked, **how: llm_engine.chat_direct(*asked, **how),
                             busy=lambda: self._reply is not None,
                             after=lambda: llm_engine.instructions_again())
        for event in ("sleep.begin", "shutdown.begin", "restart.begin"):
            bus.on(event, self._conversation_over)
        # What is kept is said on the bus for the screen's Memory page, which
        # can have her forget a thing or all of them and switch the keeping
        # off (llm/kept.py).
        kept.start(self.keeper)
        # A document that has arrived is read through for its map, and she
        # answers nothing meanwhile (llm/reads.py): from now on, as the boot
        # is complete.
        self.reader = reader
        reader.start()

    def _conversation_over(self, **_kw) -> None:
        threading.Thread(target=self.keeper.over, daemon=True, name="keeps-now").start()

    def _on_mute_toggled(self, muted: bool = False, **_kw) -> None:
        self._muted = muted
        if muted:
            print("[llm_client] Mute on — aborting any in-flight generation")
            self.abort()

    def forgot(self, what: str) -> list:
        """The user had her forget something he told her of himself
        (dialog/conversation.py): she does not answer from the conversation
        so far, in which he may have said it, and what he said of it there
        is not kept when it ends. Returns those sentences."""
        self._turn_history = []
        return self.keeper.forget(what)

    def abort(self) -> bool:
        """Cancel the reply being generated: nothing more of it is sent to the
        speaker. Returns whether there was one."""
        with self._reply_lock:
            reply, self._reply = self._reply, None
        if reply is None:
            return False
        reply.set()
        return True

    def stream_chat(self, text: str) -> bool:
        """Generate the reply to `text` and emit it sentence by sentence.
        Returns when the reply is finished or cancelled: whether anything of
        an answer was given to the speaker (the phrase said while it is
        worked out is not an answer)."""
        if self._muted:
            print(f"[llm_client] Skipping stream_chat — muted: '{text[:60]}'")
            bus.emit("llm.finished")
            return False

        cancelled = threading.Event()
        with self._reply_lock:
            previous, self._reply = self._reply, cancelled
        if previous is not None:
            previous.set()

        bus.emit("llm.started", text=text)
        answered = False
        try:
            answered = self._reply_to(text, cancelled)
        finally:
            with self._reply_lock:
                if self._reply is cancelled:
                    self._reply = None
        bus.emit("llm.finished")
        return answered

    def _reply_to(self, text: str, cancelled: threading.Event) -> bool:
        """Emit the sentences of the reply until `cancelled` is set, and keep
        the turn. Whether there was a sentence."""
        self.gave_passages = False
        self.last_sentence = ""
        if not llm_engine.loaded:
            print("[llm_client] LLM is not loaded; no reply")
            bus.emit("llm.error", error="LLM is not loaded")
            return False
        self.keeper.heard(text)

        if time.monotonic() - self._last_reply_at > CONVERSATION_ENDS_AFTER_S:
            self._turn_history = []
        history = []
        for question, reply in self._turn_history:
            history += [{"role": "user", "content": question}, {"role": "assistant", "content": reply}]

        said: list = []
        # The phrase is given to the speaker before the answer's first
        # sentence or not at all: whichever of the two comes first closes
        # the way for the other, under this lock.
        order = threading.Lock()
        too_late = threading.Event()                # the answer has begun, or there will be none

        def the_passages(found: list) -> None:
            """It is settled what the model is given: the search is back, or,
            for what the search was not sure of, she has been asked without it
            first (llm/engine.py, SURE_FROM). Only a question that is given
            passages gets a phrase: the model reads them now, which is the wait."""
            if found:
                self.gave_passages = True
                if NAMES_IT_ONLY_WHEN_SURE and not getattr(llm_engine, "sure", True):
                    the_plain_phrase("the search was not sure of what she reads")
                elif not filler.ask(text, the_phrase):
                    the_plain_phrase("there is no small model to write one")

        def the_plain_phrase(why: str) -> None:
            """Under `order`, or before anything else can be said."""
            phrase = "" if cancelled.is_set() or too_late.is_set() else filler.plain()
            if phrase:
                print(f"[llm_client] While the answer is worked out: \"{phrase}\" ({why})")
                bus.emit("llm.filler", text=phrase)

        def the_phrase(phrase: str, why: str, took_s: float) -> None:
            with order:
                if why:
                    print(f"[llm_client] The small model's phrase is not said: \"{phrase}\" ({why}); "
                          f"written in {took_s:.2f} s")
                    the_plain_phrase("in its place")
                elif cancelled.is_set() or too_late.is_set():
                    print(f"[llm_client] No phrase while the answer is worked out: it was written in {took_s:.2f} s, "
                          "and the answer was there first or was called off")
                else:
                    print(f"[llm_client] While the answer is worked out: \"{phrase}\" (written in {took_s:.2f} s)")
                    bus.emit("llm.filler", text=phrase)

        try:
            for sentence in llm_engine.reply(text, history, cancelled, the_passages):
                if cancelled.is_set():
                    break
                with order:
                    too_late.set()
                if not said:
                    part = ", as far as its first comma" if sentence.endswith((",", ";", ":")) else ""
                    print(f"[llm_client] first sentence to TTS{part} ({len(sentence)} chars)")
                said.append(sentence)
                self.last_sentence = sentence
                bus.emit("llm.sentence", text=sentence)
        except Exception as e:
            if cancelled.is_set():
                print("[llm_client] Generation aborted")
            else:
                print(f"[llm_client] Generation error: {e}")
                bus.emit("llm.error", error=str(e))
        finally:
            with order:
                too_late.set()
        # What was read did not have it, and she answered without it (llm/engine.py, NOT_FOUND_IS_ASKED_AGAIN).
        if self.gave_passages and getattr(llm_engine, "gave", None) == []:
            self.gave_passages = False

        # The turn as the user heard it: a reply that was cut short is kept
        # as far as it got.
        if said:
            self._turn_history = [*self._turn_history, (text, " ".join(said))][-MAX_TURNS:]
            self._last_reply_at = time.monotonic()
        return bool(said)
