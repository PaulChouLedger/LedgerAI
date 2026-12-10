"""
llm.client -- Turns the LLM's token stream into sentences for the speaker.

Runs the in-process engine (llm/engine.py), splits its sentence-tagged
token stream and emits one bus event per sentence. Keeps a short history of
turns so the model sees the recent conversation.

Zero Qt imports.
"""

from __future__ import annotations

import re
import threading
from typing import Optional

from core.bus import bus
from llm.router import choose_style

# Text cleaner (subset of speech/speaker.py's _CLEAN_RE — keep in sync)
_CLEAN_RE = [
    (re.compile(r"^#{1,6}\s+", re.M), ""),
    (re.compile(r"\*\*([^*]+)\*\*"), r"\1"),
    (re.compile(r"\*([^*\n]+)\*"), r"\1"),
    (re.compile(r"\*\*+"), ""),
    (re.compile(r"([a-zA-Z0-9])([.!?])([a-zA-Z-])"), r"\1\2 \3"),
    (re.compile(r"([,.!?:;])([a-zA-Z])"), r"\1 \2"),
    (re.compile(r" {2,}"), " "),
]


def _clean(text: str) -> str:
    for pat, repl in _CLEAN_RE:
        text = pat.sub(repl, text)
    return text.strip()


def _is_empty(text: str) -> bool:
    return not text or bool(re.match(r"^[\s.,!?]+$", text))


# ---------------------------------------------------------------------------
# LLM Client
# ---------------------------------------------------------------------------

class LLMClient:
    """Streams a reply from the in-process LLM and emits it sentence by sentence."""

    _MAX_TURNS = 4  # sliding window — 4 turns for conversational continuity

    def __init__(self) -> None:
        self._turn_history: list = []               # [(user_text, assistant_text), ...]
        # The reply being generated, as the event that cancels it; None when
        # there is none. Each reply has its own, so starting the next reply
        # cannot un-cancel the last.
        self._reply: Optional[threading.Event] = None
        self._reply_lock = threading.Lock()
        self._muted = False                         # blocks new stream_chat starts
        # Abort any in-flight generation when the user mutes — without
        # this, the LLM keeps tokens streaming and they get queued for
        # TTS even though the speaker drops them. Cleaner to stop the
        # generation entirely.
        bus.on("mute.toggled", self._on_mute_toggled)

    def _on_mute_toggled(self, muted: bool = False, **_kw) -> None:
        self._muted = muted
        if muted:
            print("[llm_client] Mute on — aborting any in-flight generation")
            self.abort()

    # ------------------------------------------------------------------
    # Turn history
    # ------------------------------------------------------------------

    def _build_history_messages(self) -> list:
        """Build message list from sliding-window turn history."""
        msgs = []
        for user_msg, asst_msg in self._turn_history:
            msgs.append({"role": "user", "content": user_msg})
            msgs.append({"role": "assistant", "content": asst_msg})
        return msgs

    def _record_turn(self, user_text: str, assistant_text: str) -> None:
        """Append a turn and trim to sliding window."""
        if assistant_text.strip():
            self._turn_history.append((user_text, assistant_text))
            if len(self._turn_history) > self._MAX_TURNS:
                self._turn_history = self._turn_history[-self._MAX_TURNS:]

    def abort(self) -> bool:
        """Cancel the reply being generated: nothing more of it is sent to the
        speaker. Returns whether there was one."""
        with self._reply_lock:
            reply, self._reply = self._reply, None
        if reply is None:
            return False
        reply.set()
        return True

    # ------------------------------------------------------------------
    # Generation
    # ------------------------------------------------------------------

    def _get_llm_engine(self):
        """Lazy import to avoid circular deps during boot."""
        try:
            from llm.engine import llm_engine
            return llm_engine
        except Exception:
            return None

    def _emit_sentences(self, token_stream, cancelled: threading.Event, user_text: str = "") -> str:
        """Process the sentence-tagged token stream from the LLM engine.

        Emits bus events per sentence for the speaker to consume, until
        `cancelled` is set: the engine ends its stream then, and what it had
        of an unfinished sentence is not spoken.
        Returns the full response text for turn history.
        """
        all_text: list = []
        sentence_buf: list = []
        in_sentence = False
        first_flushed = False

        def emit_sentence(text: str):
            nonlocal first_flushed
            text = re.sub(r"\s+", " ", text).strip()
            text = _clean(text)
            if not _is_empty(text) and not cancelled.is_set():
                all_text.append(text)
                style = ""
                if not first_flushed:
                    style = choose_style(user_text, text, "qwen")
                    print(f"[llm_client] first chunk to TTS ({len(text)} chars, style={style})")
                    first_flushed = True
                bus.emit("llm.sentence", text=text, style=style)

        for token in token_stream:
            if not token:
                continue
            if token == "<sentence_start>":
                sentence_buf = []
                in_sentence = True
                continue
            if token == "<sentence_end>":
                if sentence_buf:
                    chunk = "".join(sentence_buf)
                    emit_sentence(chunk)
                sentence_buf = []
                in_sentence = False
                continue
            if in_sentence:
                sentence_buf.append(token)

        # Flush remaining
        if sentence_buf:
            emit_sentence("".join(sentence_buf))

        return " ".join(all_text)

    def stream_chat(self, text: str) -> None:
        """Generate a reply to `text` and emit it sentence by sentence."""
        # Inviolable: don't even start a generation while muted.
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
        """Generate the reply and emit its sentences until `cancelled` is set."""
        # Every transcript — including short pleasantries — goes through
        # the LLM so the reply is contextual and varied, not a canned
        # one-liner from a lookup table.
        engine = self._get_llm_engine()
        if engine is None or not engine.loaded:
            print("[llm_client] LLM is not loaded; no reply")
            bus.emit("llm.error", error="LLM is not loaded")
            return

        try:
            history = self._build_history_messages()
            if history:
                print(f"[llm_client] {len(history)//2} turn(s) of history")
            token_stream = engine.generate_stream(
                prompt=text,
                turn_history=history,
                abort_event=cancelled,
            )
            full_response = self._emit_sentences(token_stream, cancelled, user_text=text)
            self._record_turn(text, full_response)
        except Exception as e:
            if cancelled.is_set():
                print("[llm_client] Generation aborted")
            else:
                print(f"[llm_client] Generation error: {e}")
                bus.emit("llm.error", error=str(e))
