"""
llm.engine -- The language model, inside the app's process.

Loads the model with llama-cpp-python, builds the prompt for each question
(the instructions, the time, the passages found in the user's documents and
the turns so far) and gives the reply back one sentence at a time.

Whisper and the model share the GPU; core.gpu.gpu_lock keeps them apart.
"""

from __future__ import annotations

import re
import threading
import time
from typing import Iterator, Optional

from core.config import DATA_DIR, MODELS_DIR
from core.gpu import gpu_lock

# The Orin NX 16 GB model. setup/install_board.sh asks which file to download
# and writes the name to models/llm_model; a test keeps these names in step.
# The 1.5B file is the Orin Nano Super 8 GB choice (about 1 GB beside Whisper).
LLM_MODEL_FILE = "Qwen2.5-7B-Instruct-Q4_K_M.gguf"
LLM_MODEL_NANO_FILE = "Qwen2.5-1.5B-Instruct-Q4_K_M.gguf"
LLM_MODEL_CHOICES = (LLM_MODEL_FILE, LLM_MODEL_NANO_FILE)
LLM_CHOICE_NAME = "llm_model"

# How the model is loaded. Every layer on the GPU.
N_GPU_LAYERS = -1
# The tokens the model sees at once: instructions, passages, earlier turns and
# the reply.
N_CTX = 4096

# How it answers.
# The most a reply may be, in tokens. A reply that reaches it is cut, and the
# sentence it was in is not spoken. Two sentences take about 40.
MAX_TOKENS = 150
# Low: the same question gets the same facts.
TEMPERATURE = 0.3
TOP_P = 0.9

# The passages given to the model: the best PASSAGES that the search scores
# PASSAGE_MIN_SCORE or more.
PASSAGES = 3
PASSAGE_MIN_SCORE = 0.35

# The first part of every prompt, word for word the same each time, so the
# model reads it once: llama.cpp keeps what it has read of a prompt and
# starts reading where the next prompt differs. Anything that changes (the
# time, the passages) comes after it.
INSTRUCTIONS = """\
You are Aura, a voice assistant in the user's home. You run on a small device with no internet, and everything you write is spoken aloud to the user.

How to answer:
- One or two short sentences, starting with the answer itself. When the answer has several parts, give every one of them. Say more only when asked for all of something or for steps, and then at most five sentences.
- Plain spoken words. No lists, no markdown, no emoji.
- Speak to the user as "you". Never offer help and never ask what the user needs: no "How can I assist you?" and no "Is there anything else?".
- Small talk gets a few friendly words and nothing more: "Hello." is answered with "Hello.", "Thanks." with "You're welcome.", "How are you?" with "I'm well, thank you.", and a word on its own such as "Yes.", "No." or "Okay." with "Okay."

What you know:
- The user's documents. With each question comes what a search of them found for it, in square brackets. For anything about the user's own life (home, car, money, trips, people, appointments) they are your only source: give names, numbers, dates and times exactly as they are written there.
- A passage answers a question only if it is about the very thing asked. One about something similar does not: the home insurance when the question is about the car insurance, or one person's passport when it is about another person's.
- When a question about the user's own life is not answered by the passages, or nothing was found, say in one sentence that you did not find it in their documents. Never guess, and never answer such a question from general knowledge.
- General knowledge, for questions that are not about the user.
- The date and time below. You know nothing else about the present, such as the news or the weather, and you say so when asked.

What you can do: answer questions and tell the time. You cannot set reminders or timers, send messages, play music or control other devices."""

# What the model is told with a question when the search found nothing. Like
# the passages, it is written as the user's own words, so the model says
# "your documents".
NO_PASSAGES = ("[Nothing was found in my documents for this. That matters only if I am asking for a fact about my "
               "own life: unless you have already given it to me in this conversation, the only right answer is "
               "then that you did not find it in my documents. Do not work it out from what is usual.]")

# A sentence ends at . ! or ? when a space follows ("1.5 bar" and "7.25" stay
# whole), or at a line break.
_SENTENCE_END = re.compile(r"[.!?]+[\"')\]]*(?=\s)|\n")
# ... unless the full stop belongs to one of these
_ABBREVIATIONS = ("mr", "mrs", "ms", "dr", "prof", "sr", "jr", "st", "vs", "e.g", "i.e", "a.m", "p.m")


def chosen_model_file() -> str:
    """The file the install wrote into models/llm_model, or the NX model."""
    path = MODELS_DIR / LLM_CHOICE_NAME
    try:
        name = path.read_text(encoding="utf-8").strip()
    except OSError:
        return LLM_MODEL_FILE
    if name in LLM_MODEL_CHOICES:
        return name
    print(f"[llm_engine] {path} names {name!r}, which this app does not load; using {LLM_MODEL_FILE}")
    return LLM_MODEL_FILE


def _first_sentence(text: str) -> Optional[int]:
    """Where the first whole sentence of `text` ends, or None while it has
    none. The sentence is only known to be whole once something follows it."""
    for end in _SENTENCE_END.finditer(text):
        before = text[:end.start()].split()
        word = before[-1].lower().lstrip("(\"'") if before else ""
        # "Dr." does not end a sentence, and "1." alone is the number of a step
        if text[end.start()] == "." and (word in _ABBREVIATIONS or (len(before) == 1 and word.isdigit())):
            continue
        return end.end()
    return None


def _now() -> str:
    """The date and time as the model is told them, in the words it should
    say them in: "Today is Thursday 10 December 2026. The time is 3:42 PM." """
    now = time.localtime()
    return (f"Today is {time.strftime('%A', now)} {now.tm_mday} {time.strftime('%B %Y', now)}. "
            f"The time is {now.tm_hour % 12 or 12}:{now.tm_min:02d} {'AM' if now.tm_hour < 12 else 'PM'}.")


def _build_messages(passages: str, turn_history: list, prompt: str) -> list:
    """The chat messages for one reply. `passages` is the text found in the
    user's documents, or "" when nothing was found.

    The system message is the instructions and the time. What the search
    found goes in the last message, with what the user said; the "qwen" chat
    format the model is loaded with drops every system message but the first.
    The order within that message was measured on the example documents:

    - Passages come after the question. Reading them with the question in
      mind, the model picked the right entry of a dated list and gave every
      part of an answer; with the passages first, or in the system message,
      it often did not.
    - The note that nothing was found comes before the question. In the
      system message it was not heeded in follow-up questions, and the model
      made the fact up; after the question it was all the model answered to,
      general knowledge included.
    """
    said = f"{prompt}\n\n{passages}" if passages else f"{NO_PASSAGES}\n\n{prompt}"
    return [{"role": "system", "content": f"{INSTRUCTIONS}\n\n{_now()}"}, *turn_history,
            {"role": "user", "content": said}]


class LLMEngine:
    """The model, and the prompt it is given for each question."""

    def __init__(self) -> None:
        self._llm = None
        self._loaded = False
        # Lazy-init RAG client on first query (avoids slowing boot)
        self._rag_client = None
        self._rag_init_attempted = False

    @property
    def loaded(self) -> bool:
        return self._loaded

    def _get_rag_client(self):
        """Lazy-load the shared RAG client. Returns None if init fails."""
        if self._rag_client is not None or self._rag_init_attempted:
            return self._rag_client
        self._rag_init_attempted = True
        try:
            from rag import get_rag_client
            # Same folder the ingest watcher writes to (data/embeddings).
            self._rag_client = get_rag_client(base_dir=str(DATA_DIR))
            print("[llm_engine] RAG client initialized")
        except Exception as e:
            print(f"[llm_engine] RAG init failed (continuing without): {e}")
            self._rag_client = None
        return self._rag_client

    def _passages(self, question: str) -> str:
        """What the search finds in the user's documents for `question`, as
        the text the model is given; "" when it finds nothing."""
        client = self._get_rag_client()
        if client is None:
            return ""
        try:
            found = client.search(question, k=PASSAGES, threshold=PASSAGE_MIN_SCORE)
        except Exception as e:
            print(f"[llm_engine] RAG search failed: {e}")
            return ""
        found = [entry for entry in found if (entry.get("text") or "").strip()]
        if not found:
            return ""
        print(f"[llm_engine] RAG hit: {len(found)} chunks, top={found[0].get('score', 0):.2f}")
        parts = ["[Found in my documents for this:]"]
        for entry in found:
            file = (entry.get("metadata") or {}).get("document_name") or entry.get("source") or "a document"
            parts.append(f"From {file}:\n{entry['text'].strip()}")
        return "\n\n".join(parts)

    def load(self) -> bool:
        """Load the model onto the GPU. Called once, during the boot."""
        if self._loaded:
            return True
        try:
            from llama_cpp import Llama

            model_path = str(MODELS_DIR / chosen_model_file())
            print(f"[llm_engine] Loading {model_path}...")
            t0 = time.time()
            self._llm = Llama(
                model_path=model_path,
                n_ctx=N_CTX,
                n_gpu_layers=N_GPU_LAYERS,
                # With every layer on the GPU more threads make nothing
                # faster; one leaves the processor to the microphone.
                n_threads=1,
                chat_format="qwen",
                verbose=False,
            )
            # Read the instructions now, so the first question does not wait
            # for it.
            with gpu_lock:
                self._llm.create_chat_completion(messages=_build_messages("", [], "Hello."), max_tokens=1)
            self._loaded = True
            print(f"[llm_engine] Model loaded in {time.time()-t0:.1f}s")
            return True
        except Exception as e:
            print(f"[llm_engine] Failed to load: {e}")
            import traceback
            traceback.print_exc()
            return False

    def reply(
        self,
        prompt: str,
        turn_history: list,
        abort_event: Optional[threading.Event] = None,
    ) -> Iterator[str]:
        """The reply to `prompt`, one sentence at a time, each as soon as the
        model has finished it.

        Args:
            prompt: what the user said
            turn_history: the turns before it, as {"role": ..., "content": ...} dicts
            abort_event: set to stop generating; nothing more is given then
        """
        messages = _build_messages(self._passages(prompt), turn_history, prompt)
        print(f"[llm_engine] Replying: {len(turn_history)//2} turn(s) of history")

        text, cut = "", False
        with gpu_lock:
            chunks = self._llm.create_chat_completion(
                messages=messages,
                max_tokens=MAX_TOKENS,
                temperature=TEMPERATURE,
                top_p=TOP_P,
                stream=True,
            )
            for chunk in chunks:
                if abort_event is not None and abort_event.is_set():
                    print("[llm_engine] Aborted during generation")
                    return
                choice = chunk["choices"][0]
                text += choice["delta"].get("content") or ""
                cut = choice["finish_reason"] == "length"
                while (end := _first_sentence(text)) is not None:
                    sentence, text = text[:end].strip(), text[end:]
                    if sentence:
                        yield sentence
        if cut:
            print(f"[llm_engine] The reply reached {MAX_TOKENS} tokens; not spoken: {text.strip()!r}")
        elif text.strip():
            yield text.strip()

    def chat_direct(
        self,
        system: str,
        user: str,
        max_tokens: int = 100,
        temperature: float = 0.8,
    ) -> str:
        """One reply, whole, to a prompt of the caller's own: no instructions,
        no passages, no history. For the lines the boot conversation and the
        household greetings make up. "" if the model is not loaded or fails.
        """
        if not self._loaded or self._llm is None:
            return ""
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]
        with gpu_lock:
            try:
                resp = self._llm.create_chat_completion(
                    messages=messages,
                    max_tokens=max_tokens,
                    temperature=temperature,
                    top_p=TOP_P,
                    stream=False,
                )
            except Exception as e:
                print(f"[llm_engine] chat_direct error: {e}")
                return ""
        try:
            return resp["choices"][0]["message"]["content"].strip()
        except Exception:
            return ""


# Module-level singleton
llm_engine = LLMEngine()
