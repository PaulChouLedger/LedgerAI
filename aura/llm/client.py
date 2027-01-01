"""
llm.client -- One reply at a time, from the LLM to the speaker.

Asks the engine (llm/engine.py) for the reply to what the user said, puts
each sentence on the bus as soon as the model has finished it (a long first
sentence comes from the engine in two parts, the first ending in a comma),
and keeps the last few turns so the model sees the conversation so far. A conversation
ends when nothing has been asked for a while. The reply being generated can
be cancelled.

A question that is given passages of the documents waits for the model to
read them. For such a question a phrase is said meanwhile
("Let me check the lease."), which the small model writes from the question
(llm/filler.py). When what it wrote may not be said, or there is no small
model to ask, a plain one is said in its place ("Let me look into that."):
the user's rule of 16 December is that she says something whenever the
documents are read for what was said. It is said before the answer's first
sentence or not at all, and not before PHRASE_NOT_BEFORE_S after the
question; the speaker says the answer after it, and it is no
part of the turn the model is shown later: it is not the model's own.

An answer that is given nothing of the documents waits too: for the model
to read the conversation so far, and for a look at what was said for Memory
(llm/keeps.py) that has the model. For those a phrase of another kind is
said, at once (llm/filler.py, THINKS): the user's word of 23 December.

What the user said waits with the keeper (llm/keeps.py) until the
conversation has ended, and what he told her of himself is kept then.

    emits:   "llm.started"   text=str   (what the user said)
             "llm.filler"    text=str   (the phrase, to be said before the answer)
             "llm.sentence"  text=str
             "llm.error"     error=str
             "llm.finished"
             "chat.started"  id=int, text=str    the same of a line typed on the dashboard, which is answered in
             "chat.sentence" id=int, text=str    text only: the speaker and the face listen to none of these, and no
             "chat.finished" id=int              phrase is said before it
             "chat.refused"  id=int, why=str     it is not answered, in words the page shows
    listens: "mute.toggled"  muted=bool
             "sleep.begin", "shutdown.begin", "restart.begin"   the conversation is over: what was told is kept now

Zero Qt imports.
"""

from __future__ import annotations

import threading
import time
from typing import Callable, Optional

from core.bus import bus
from llm.engine import llm_engine
from llm.filler import filler
from llm import kept
from llm.keeps import Keeper
from llm.reads import reader
from llm.said import asks_one_simple_thing, ends_the_conversation, only_thanks

# The turns the model is shown of the conversation so far. Each is a question
# and its reply. 20 since 28 December, where they were 4 (the user chose it, for a
# longer conversation). When there are more, the oldest DROP_TURNS go at once and
# not one at a time, so that what is kept of the conversation as read
# (llm/engine.py, KEEP_THE_CONVERSATION) is the beginning of the next prompt for
# that many questions in a row: a turn dropped at every question would have it
# read whole again every time.
MAX_TURNS = 20
DROP_TURNS = 10

# A conversation is over when this many seconds have passed since its last
# reply. What is asked after that begins a new one: the model is not shown
# the old turns, and the documents are not searched for the question together
# with the old ones. Long enough to ring the plumber and come back for the
# electrician's number; not so long that the evening's questions are answered
# with the morning's in mind.
CONVERSATION_ENDS_AFTER_S = 300

# The phrase said while the answer is worked out is not said before this many seconds after what the user
# said reached the model: when it is written sooner, it waits; when the answer's first sentence comes first,
# it is not said. The user, 20 December, of the Orin NX: the phrase came the instant he stopped talking,
# 0.3 s after the passages were settled, and the silence was all after it; he took the delay over a larger
# model for the phrase (Qwen2.5-1.5B, on the Mac: no richer, refused by the phrase's test twice as often,
# twice as slow). Counted from the question and not from the passages, so what the search was not sure of,
# which waits for her answer without them first (llm/engine.py, SURE_FROM), waits no longer for it.
# 0: as soon as it is written, as until then.
PHRASE_NOT_BEFORE_S = 1.2

# What the dashboard shows for a typed line that has no answer.
TYPED_MUTED = "Aura is muted. Unmute her at the device first."
TYPED_ANSWERING = "She is answering. Send it when she is done."
TYPED_STOPPED = "That was stopped at the device. Send it again."
TYPED_NO_ANSWER = "Aura could not answer that. Send it again."


class _Reply(threading.Event):
    """One reply, as the event that cancels it. `typed`: the number of the dashboard's line it answers,
    None for what was said to her. A typed one is ended once, by whoever is first: the reply when it is
    written, or whoever cancels it, so that its "chat.finished" is always before the next reply's
    "llm.started" and never taken for that one's end."""

    def __init__(self, typed: Optional[int] = None) -> None:
        super().__init__()
        self.typed = typed
        self._turn = threading.RLock()
        self._began = self._over = self._said = False

    def begins(self, text: str) -> None:
        if self.typed is None:
            bus.emit("llm.started", text=text)
            return
        with self._turn:
            if not self._over:
                self._began = True
                bus.emit("chat.started", id=self.typed, text=text)

    def says(self, sentence: str) -> None:
        if self.typed is None:
            bus.emit("llm.sentence", text=sentence)
            return
        with self._turn:
            if not self._over:
                self._said = True
                bus.emit("chat.sentence", id=self.typed, text=sentence)

    def ends(self, why: str = TYPED_NO_ANSWER) -> None:
        """A typed reply is over; `why` is shown when nothing of an answer was given."""
        if self.typed is None:
            return
        with self._turn:
            if self._over:
                return
            self._over = True
            if not self._said:
                print(f"[llm_client] The typed line {self.typed} has no answer: {why}")
                bus.emit("chat.refused", id=self.typed, why=why)
            if self._began:
                bus.emit("chat.finished", id=self.typed)


class LLMClient:
    """Gets the reply to each thing the user says and emits it sentence by sentence."""

    def __init__(self) -> None:
        self._turn_history: list = []               # [(user_text, assistant_text), ...]
        self._last_reply_at = 0.0                   # when the last of them was kept, on the monotonic clock
        # The reply being generated, as the event that cancels it; None when
        # there is none. Each reply has its own, so starting the next reply
        # cannot un-cancel the last.
        self._reply: Optional[_Reply] = None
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
        kept.start(self.keeper, talk=lambda: llm_engine.forget_said())
        # A document that has arrived is read through for its map, and she
        # answers nothing meanwhile (llm/reads.py): from now on, as the boot
        # is complete.
        self.reader = reader
        reader.start()

    def _conversation_over(self, **_kw) -> None:
        def over() -> None:
            self.keeper.over()
            # ... and what was asked and answered is put away, to be found again (llm/engine.py, RECALLED)
            llm_engine.put_away(findable=True)
        threading.Thread(target=over, daemon=True, name="keeps-now").start()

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
        llm_engine.forget_said(what)
        return self.keeper.forget(what)

    def abort(self) -> bool:
        """Cancel the reply being generated: nothing more of it is sent to the
        speaker. Returns whether there was one."""
        with self._reply_lock:
            reply, self._reply = self._reply, None
        if reply is None:
            return False
        reply.set()
        reply.ends(TYPED_STOPPED)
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

        cancelled = _Reply()
        with self._reply_lock:
            previous, self._reply = self._reply, cancelled
        if previous is not None:
            previous.set()
            previous.ends(TYPED_STOPPED)

        cancelled.begins(text)
        answered = False
        try:
            answered = self._reply_to(text, cancelled)
        finally:
            with self._reply_lock:
                if self._reply is cancelled:
                    self._reply = None
        bus.emit("llm.finished")
        return answered

    def answer_typed(self, id: int, text: str, says: Optional[Callable[[], str]] = None) -> None:
        """Answer line `id`, typed on the dashboard, in text only: the same conversation, documents and
        model as what is said to her, on other events ("chat."). It never takes the place of another
        reply: it is refused while there is one. What is said to her takes the place of it, as of any.
        `says` does what the line asks without the model, and returns her answer; the turn is not kept."""
        reply = _Reply(typed=id)
        with self._reply_lock:
            why = TYPED_MUTED if self._muted else TYPED_ANSWERING if self._reply is not None else ""
            if not why:
                self._reply = reply
        if why:
            reply.ends(why)
            return
        reply.begins(text)
        try:
            if says is not None:
                reply.says(says())
            else:
                self._reply_to(text, reply)
        finally:
            with self._reply_lock:
                if self._reply is reply:
                    self._reply = None
            reply.ends()

    def _reply_to(self, text: str, cancelled: _Reply) -> bool:
        """Emit the sentences of the reply until `cancelled` is set, and keep
        the turn. Whether there was a sentence."""
        typed = cancelled.typed is not None
        if not typed:                           # what the conversation asks of the last thing said to her
            self.gave_passages = False
            self.last_sentence = ""
        if not llm_engine.loaded:
            print("[llm_client] LLM is not loaded; no reply")
            if not typed:                       # (boot/without.py says it aloud)
                bus.emit("llm.error", error="LLM is not loaded")
            return False
        looked = self.keeper.looking            # a look for Memory has the model: this waits for it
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
        began = time.monotonic()
        phrased: list = []                          # a phrase was asked for: one a reply

        def say(phrase: str, why: str, at_once: bool = False) -> None:
            """Under `order`: `phrase` to the speaker now, or when PHRASE_NOT_BEFORE_S has passed if the
            answer has not begun by then (at once: now)."""
            wait = 0.0 if at_once else began + PHRASE_NOT_BEFORE_S - time.monotonic()
            if wait <= 0:
                print(f"[llm_client] While the answer is worked out: \"{phrase}\" ({why})")
                bus.emit("llm.filler", text=phrase)
                return

            def when_it_is_time() -> None:
                with order:
                    if cancelled.is_set() or too_late.is_set():
                        print(f"[llm_client] No phrase while the answer is worked out: \"{phrase}\" ({why}) was "
                              f"held {wait:.2f} s, and the answer was there first or was called off")
                    else:
                        print(f"[llm_client] While the answer is worked out: \"{phrase}\" ({why}; held {wait:.2f} s)")
                        bus.emit("llm.filler", text=phrase)
            held = threading.Timer(wait, when_it_is_time)
            held.daemon = True
            held.start()

        def the_passages(found: list) -> None:
            """It is settled what the model is given: the search is back, or,
            for what the search was not sure of, she has been asked without it
            first (llm/engine.py, SURE_FROM). Only a question that is given
            passages gets a phrase of looking: the model reads them now, which is the wait. One that
            is given none gets one of the other kind, at once, when the model reads the conversation
            so far first or a look for Memory has it. None for what ends the conversation: "Give me a
            moment." before "You're welcome. Goodbye." (the Orin NX, 30 December), where the answer
            is a word or two and there is nothing to think about; nor for thanks alone; nor for one simple thing asked outright
            ("What year is it?"), whose answer is there as soon, unless the look has the model. Called again with the passages for
            what she did not know without them: what was said then stands for both.
            A typed line has none of either: nothing is said for it."""
            if typed:
                return
            if found:
                self.gave_passages = True
            if phrased:
                return
            if found:
                phrased.append(True)
                asked = llm_engine.as_written if getattr(llm_engine, "as_heard", None) else text
                if not filler.ask(asked or text, the_phrase):
                    the_plain_phrase("there is no small model to write one")
            elif (looked or history and not asks_one_simple_thing(text)) and not (ends_the_conversation(text) or only_thanks(text)):
                phrased.append(True)
                with order:
                    phrase = "" if cancelled.is_set() or too_late.is_set() else filler.thinks()
                    if phrase:
                        say(phrase, f"{len(history) // 2} turn(s) of the conversation are read first" if history
                            else "a look for Memory has the model", at_once=True)

        def the_plain_phrase(why: str) -> None:
            """Under `order`, or before anything else can be said."""
            phrase = "" if cancelled.is_set() or too_late.is_set() else filler.plain()
            if phrase:
                say(phrase, why)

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
                    say(phrase, f"written in {took_s:.2f} s")

        try:
            for sentence in llm_engine.reply(text, history, cancelled, the_passages):
                if cancelled.is_set():
                    break
                with order:
                    too_late.set()
                if not said and typed:
                    print(f"[llm_client] first sentence to the dashboard ({len(sentence)} chars)")
                elif not said:
                    part = ", as far as its first comma" if sentence.endswith((",", ";", ":")) else ""
                    print(f"[llm_client] first sentence to TTS{part} ({len(sentence)} chars)")
                said.append(sentence)
                if not typed:
                    self.last_sentence = sentence
                cancelled.says(sentence)
        except Exception as e:
            if cancelled.is_set():
                print("[llm_client] Generation aborted")
            else:
                print(f"[llm_client] Generation error: {e}")
                if not typed:
                    bus.emit("llm.error", error=str(e))
        finally:
            with order:
                too_late.set()

        # The turn as the user heard it: a reply that was cut short is kept
        # as far as it got. The question is kept as he said it, not as the documents write
        # it: the conversation's thread knows it so, and drops its subject for a question
        # it does not find among the turns before.
        if said:
            turns = [*self._turn_history, (text, " ".join(said))]
            self._turn_history = turns[-max(MAX_TURNS + 1 - DROP_TURNS, 1):] if len(turns) > MAX_TURNS else turns
            self._last_reply_at = time.monotonic()
        return bool(said)
