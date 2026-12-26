"""
llm.filler -- A phrase said while an answer is worked out ("Let me check the lease.").

A question that is given passages of the documents waits two to six seconds
for its answer's first sentence on the board: the model reads the passages
first. Meanwhile a small model (Qwen2.5-0.5B, on the CPU) writes one sentence
from the question's own words, which the speaker says before the answer. It
sees the question and nothing else, so it has no fact to say; and a phrase
is said only when it passes a test (`fit`): one that has a word which is
neither the question's own nor a small one is not said. In its place she
says a phrase that is written here and names nothing (PLAIN, "Let me look
into that."), so that no question whose answer is read for waits in silence:
on the Orin NX on 16 December a reply to her answer waited nine seconds
with nothing said, its phrase having "she's" for a name.

The small model is in a process of its own, as the voice's program is: this
file, run as a program (`python -m llm.filler --model FILE --threads N`),
which reads a question a line and writes its phrase. On the Jetson's build
of llama.cpp a model loaded for the CPU still goes through the GPU's library
when it reads a prompt, and a script that held six models there ended with a
CUDA error (14 December). A fall in a process of its own costs one phrase;
in the app's it would end the app. When the process ends it is started
again, FALLS_AN_HOUR times at the most.

Who asks for a phrase, and when it is said, is the client's (llm/client.py).

Zero Qt imports. Nothing of the app is imported by the process but the two
mends of the Jetson's build (llm/engine.py).
"""

from __future__ import annotations

import atexit
import json
import re
import subprocess
import sys
import threading
import time
from collections import deque
from pathlib import Path
from typing import Callable, Optional

from core.config import MODELS_DIR

# ---------------------------------------------------------------------------
# What can be tuned
# ---------------------------------------------------------------------------

# False: no phrase is ever said, and the small model is not loaded.
ENABLED = True

# The small model's file, in models/ (setup/install_board.sh downloads it,
# FILLER_MODEL_FILE there). Without the file no phrase is said, and the log
# says so once.
FILLER_MODEL_FILE = "Qwen2.5-0.5B-Instruct-Q4_K_M.gguf"

# The processor threads it writes with. On the Orin NX a phrase of nine
# tokens took 1.33 s with one, 0.73 s with two and 0.41 s with four (the
# model alone, 14 December).
THREADS = 2

# What it may read and write: the instructions and the examples are about
# 330 tokens, a question seldom thirty, and a phrase about nine.
N_CTX = 1024
MAX_TOKENS = 16

# A process that has not written a phrase this long after it was asked is
# ended (and started again): it would hold every phrase after it.
STUCK_AFTER_S = 10.0

# How often in an hour the process may end by itself and be started again.
# After that no phrase is said until the app is started again.
FALLS_AN_HOUR = 3

# False: the process is not shown the GPU (CUDA_VISIBLE_DEVICES is empty),
# so that nothing of it can go through the GPU's library. Not tried on a
# board: every time measured there is with the GPU seen.
SEES_THE_GPU = True

# ── What the small model is asked ──────────────────────────────────────────
# None of the examples is a question of the sets the phrases were measured on.
SYSTEM = ("The user asks about something in their own documents. Before the answer is ready, say one short sentence "
          "that tells them you are looking it up. Begin with \"Let me\". Name what they asked about in their own "
          "words. Do not answer the question and do not state any fact. At most ten words.")
EXAMPLES = [
    ("How much is the gym membership a month?", "Let me look at the gym membership."),
    ("Who signed the lease?", "Let me check the lease."),
    ("What did the vet say about Luna?", "Let me find what the vet said about Luna."),
    ("Summarize my travel bookings.", "Let me go through your travel bookings."),
    ("When is my next eye test?", "Let me check your next eye test."),
    ("What is her email?", "Let me look for her email."),
]

# ── The test a phrase must pass before it is said ──────────────────────────
# How a phrase begins. What may follow is held by its words, and not by a
# list of beginnings: the verb is one of looking (SMALL) or the question's
# own. Until 15 December only the ten beginnings of looking were let through,
# and on the Orin NX "summarize my expenses." was written "Let me summarize
# your expenses." and not said.
BEGINS = "Let me"
# Words a phrase may have that the question does not: those of looking,
# the small words of any sentence, and those for what a question asks for.
SMALL = set("""let me check look at for into up find go through see pull read what who when where which how much many
    the a an your you you've you're that this these those of in on to about and or is are was were it its their there here
    out whether if said says say has have had do does did with from by as be been one ones all any some
    information details documents document records list""".split())
# ... and the words for what a question asks for: "When was the car last serviced?" is written "the car's last
# service date", and "How much is it a night?" "the price for a night". They name the kind of thing that is
# looked for and no fact. Of 258 questions of the sets that are asked of documents, 14 phrases were refused
# for one of these and nothing else (16 December). They are not small words: a phrase that has one names
# something ("Let me check the cost.").
ASKED_FOR = set("date time price cost total amount number name".split())
MINE_TO_YOURS = {"my": "your", "our": "your", "mine": "yours", "ours": "yours", "i": "you", "we": "you", "me": "you",
                 "us": "you", "myself": "yourself", "i'm": "you're", "i've": "you've", "am": "are"}
ASSISTANT = r"\b(help|assist|happy|glad|sure|certainly|of course|please|sorry|great|question)\b"
MOST_WORDS = 12
# What she says when the small model's phrase may not be said, and when there is no small model to ask: one
# after another, so that two questions in a row do not hear the same, each with the next opening (OPENINGS) in
# place of its "Let me". Every word of them is a small one
# (tests/aura/test_llm_filler.py). (): nothing is said then, as until 16 December.
PLAIN = ("Let me look into that.", "Let me check on that.", "Let me have a look.")
# How what is said begins, one after another, in place of the "Let me" the phrase is written and tested
# with: every phrase that passes is "Let me" and a verb as it is (to check, to go through), and each of
# these takes that verb as it is, so nothing but the opening changes. The user, at the puck, 21 December:
# "i dont want fillerts to always start with let me. idea is for conversation to be more natural". Short,
# since a phrase that is still being said holds the answer's first sentence back (llm/client.py).
# ("Let me",): as until then.
# What she says, at once, while the conversation so far is read before an answer that is given nothing of the
# documents, or while a look at what was said for Memory still has the model (llm/client.py): one after another,
# and no opening in place of their first words. They are not of looking something up, since nothing is, and the
# small model is not asked for them: it is told that the user asks of his documents, and a second set of
# instructions would have it read the 330 tokens of its instructions again at every change. The user, 23 December:
# those waits are to have a phrase as a question that is given passages has. (): nothing is said for them.
THINKS = ("One moment.", "Let me think.", "Give me a moment.", "Let me think about that.")
OPENINGS = ("Let me", "I'll", "Okay, let me", "Give me a moment to", "One moment, I'll", "Let me just")
ENDINGS = ("ies", "es", "s", "ed", "ing", "al", "e")    # a word of the question's in another form is the question's
# The forms no ending makes: asked "How much did I spend in September?" the small model writes "how much you
# spent". English's, and nothing of anybody's documents.
SAME_WORD = {form: word for word, forms in {
    "go": "goes went gone", "use": "uses used using", "owe": "owes owed owing", "pay": "paid", "buy": "bought",
    "spend": "spent", "sell": "sold", "send": "sent", "make": "made", "take": "took taken", "give": "gave given",
    "get": "got", "tell": "told", "keep": "kept", "leave": "left", "lose": "lost", "write": "wrote written",
    "know": "knew known", "come": "came", "find": "found", "hold": "held", "bring": "brought", "meet": "met",
    "cost": "costs", "summarize": "summary summaries summarise summarized summarised",
}.items() for form in forms.split()}

_AURA_DIR = Path(__file__).resolve().parents[1]


def messages(question: str) -> list:
    """What the small model is given for `question`: the instructions, the
    examples as turns of a conversation, and the question."""
    turns = [{"role": "system", "content": SYSTEM}]
    for asked, said in EXAMPLES:
        turns += [{"role": "user", "content": asked}, {"role": "assistant", "content": said}]
    return turns + [{"role": "user", "content": question}]


def _words(text: str) -> list:
    return re.findall(r"[a-z0-9]+(?:'[a-z]+)?", text.lower().replace("\u2019", "'"))


def _stem(word: str) -> str:
    """A word without its endings, so that the question's "expire", "renew"
    and "agree" are the phrase's "expires", "renewal" and "agreed", and its
    "spend" the phrase's "spent" (SAME_WORD)."""
    word = re.sub(r"'s$", "", word)
    word = SAME_WORD.get(word, word)
    while True:
        for ending in ENDINGS:
            if word.endswith(ending) and len(word) - len(ending) >= 3:
                word = word[:-len(ending)]
                break
        else:
            return word


def said_to_the_user(phrase: str) -> str:
    """`phrase` with what speaks as the user made into what speaks to him. Asked "Who supplies our water?" the
    small model writes "Let me check who supplies our water.", which is the user's sentence and not hers:
    "our" is made "your" and "we" "you", as the test below takes the question's own (MINE_TO_YOURS). The
    words are the question's, so nothing is added by it."""
    begins, rest = phrase[:len(BEGINS)], phrase[len(BEGINS):]
    # "am" only after "I": "the 9 am train" stays as it is
    rest = re.sub(r"[A-Za-z]+(?:'[a-z]+)?",
                  lambda word: word.group() if word.group().lower() == "am"
                  else MINE_TO_YOURS.get(word.group().lower(), word.group()), rest)
    return begins + re.sub(r"\byou (am|was)\b", lambda verb: "you are" if verb.group(1) == "am" else "you were", rest)


LOOKING = set("check look find see pull read go have".split())    # a looking verb: "Give me a moment to check" is hers


def opened(phrase: str, turn: int) -> str:
    """`phrase`, which begins "Let me", with the opening of `turn` (OPENINGS, one after another) in its place:
    "Let me check the lease." as "I'll check the lease.", "Give me a moment to check the lease.".
    "Give me a moment to" is not put before a verb that is what he asked her to do: "Give me a moment to
    summarize the report." sounds as if she were asking him (the test puck, 25 December)."""
    if not OPENINGS or not phrase.startswith(BEGINS + " "):
        return phrase
    verb = phrase[len(BEGINS):].split()[0].lower().strip(".,")
    for step in range(len(OPENINGS)):
        opening = OPENINGS[(turn + step) % len(OPENINGS)]
        if opening == "Give me a moment to" and verb not in LOOKING:
            continue
        return opening + phrase[len(BEGINS):]
    return phrase


def fit(question: str, phrase: str) -> str:
    """"" when `phrase` may be said for `question`, and else why not. It
    names what was asked about and nothing else: one sentence that begins
    "Let me", MOST_WORDS words at the most, nothing an assistant says, and
    no word that is neither the question's own nor a small one, nor one
    for what a question asks for (ASKED_FOR). So no fact can be in it that
    the user did not say, and what she says she will do is to look, or
    what the user asked for in the user's word for it."""
    phrase = phrase.strip()
    if not re.fullmatch(re.escape(BEGINS) + r" [^.?!\n]+\.", phrase):
        return "not the shape"
    said = _words(phrase)
    if len(said) > MOST_WORDS:
        return "too long"
    if re.search(ASSISTANT, phrase, re.IGNORECASE):
        return "an assistant's word"
    if re.search(r"\b(i|my|me|we|our|us)\b", phrase[len("Let me"):], re.IGNORECASE):
        return "speaks as the user"
    asked = ({_stem(MINE_TO_YOURS.get(word, word)) for word in _words(question)}
             | {_stem(word) for word in _words(question)})
    new = [word for word in said if word not in SMALL and word not in ASKED_FOR and _stem(word) not in asked]
    if new:
        return "words of its own: " + " ".join(new)
    if not [word for word in said[2:] if word not in SMALL]:
        return "names nothing"
    # The question's "you" is her. Said back, it is him: asked "What do you recommend?" the small model
    # wrote "Let me check what you recommend.", which is what he asked her, said as if she would look up
    # what he recommends (the test puck, 25 December). A "you" made from his "I" or "we" is his, and stays.
    if _keeps_the_questions_you(question, phrase):
        return "asks him what he asked her"
    return ""


def _keeps_the_questions_you(question: str, phrase: str) -> bool:
    """Whether `phrase` says "you" or "your" of him where the question said it of her."""
    asked = set(_words(question))
    said = set(_words(phrase[len(BEGINS):]))
    # "I", "we" and the rest become "you" in said_to_the_user; "my" and "our" become "your".
    his = asked & {"i", "me", "we", "us", "i'm", "i've", "am"}
    ours = asked & {"my", "our", "mine", "ours"}
    if said & {"you", "you're", "you've"} and "you" in asked and not his:
        return True
    if said & {"your", "yours"} and asked & {"your", "yours"} and not ours:
        return True
    return False


# ---------------------------------------------------------------------------
# In the app: the process, and what is asked of it
# ---------------------------------------------------------------------------

def _command(model: Path) -> list:
    """What starts the process (the tests put another here)."""
    return [sys.executable, "-u", "-m", "llm.filler", "--model", str(model), "--threads", str(THREADS)]


class Filler:
    """The small model's process: started, asked for a phrase, ended."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._program: Optional[subprocess.Popen] = None
        self._asked: dict = {}                      # number: (question, then, when it was asked)
        self._number = 0
        self._falls: deque = deque()                # when the process ended by itself
        # No phrase is said until the app is started again: there is no file,
        # or the process has ended too often.
        self.given_up = False
        # Set when the process has loaded the model and read its instructions.
        self.ready = threading.Event()
        # The last phrase written, for whoever measures (tools/simulate):
        # "question", "phrase", "why" it is not said ("" when it is), and
        # "took_s" from when it was asked for.
        self.wrote: dict = {}
        self._plain = 0                             # how many plain phrases have been said
        self._thinks = 0                            # how many of THINKS have been said
        self._opened = 0                            # how many phrases have been given an opening (OPENINGS)

    def plain(self) -> str:
        """What is said in place of a phrase of the small model's that may
        not be said, or when there is no small model to ask: the next of
        PLAIN. "" when no phrase is ever said (ENABLED) or there is none."""
        if not ENABLED or not PLAIN:
            return ""
        with self._lock:
            self._plain += 1
            return self._open(PLAIN[(self._plain - 1) % len(PLAIN)])

    def thinks(self) -> str:
        """What is said while the conversation so far is read, or a look for Memory has the model: the next
        of THINKS. "" when no phrase is ever said (ENABLED) or there is none."""
        if not ENABLED or not THINKS:
            return ""
        with self._lock:
            self._thinks += 1
            return THINKS[(self._thinks - 1) % len(THINKS)]

    def _open(self, phrase: str) -> str:
        """`phrase` with the next opening (OPENINGS); with the lock held."""
        self._opened += 1
        return opened(phrase, self._opened - 1)

    def is_running(self) -> bool:
        program = self._program
        return program is not None and program.poll() is None

    def asked_and_not_written(self) -> int:
        """How many phrases it has been asked for and has not written yet.
        A process that ends takes those it was asked for with it."""
        return len(self._asked)

    def start(self) -> bool:
        """Start the process, unless it runs. It loads the model by itself,
        and what is asked of it meanwhile waits for that. False when there is
        nothing to start: switched off, no file, or given up."""
        with self._lock:
            return self._start()

    def _start(self) -> bool:
        if not ENABLED or self.given_up:
            return False
        if self.is_running():
            return True
        model = MODELS_DIR / FILLER_MODEL_FILE
        if not model.exists():
            self.given_up = True
            print(f"[filler] {model} is missing: no phrase is said while an answer is worked out "
                  "(setup/install_board.sh --stage models downloads it)")
            return False
        # The process has the app's environment. With the GPU hidden, `env` gives it the one word more:
        # the app itself reads and sets nothing there (tests/aura/test_no_env_settings.py).
        command = _command(model) if SEES_THE_GPU else ["env", "CUDA_VISIBLE_DEVICES="] + _command(model)
        try:
            program = subprocess.Popen(command, cwd=_AURA_DIR, stdin=subprocess.PIPE,
                                       stdout=subprocess.PIPE, text=True, errors="replace", bufsize=1)
        except OSError as e:
            self.given_up = True
            print(f"[filler] The small model's process could not be started, and no phrase is said: {e}")
            return False
        self._program = program
        threading.Thread(target=self._read, args=(program,), daemon=True, name="filler-program").start()
        return True

    def ask(self, question: str, then: Callable[[str, str, float], None]) -> bool:
        """Have a phrase written for `question`. `then(phrase, why, took_s)`
        is called when it is, on a thread of the filler's: `why` is "" when
        the phrase may be said, and else why it is not. It is not called at
        all when the process ends first. False when nothing was asked."""
        with self._lock:
            now = time.monotonic()
            if self._asked and now - min(when for _, _, when in self._asked.values()) > STUCK_AFTER_S:
                self._ended_as_stuck()
            if not self._start():
                return False
            self._number += 1
            self._asked[self._number] = (question, then, now)
            try:
                self._program.stdin.write(json.dumps({"n": self._number, "question": question}) + "\n")
                self._program.stdin.flush()
            except (OSError, ValueError):
                del self._asked[self._number]       # it has ended: the thread that reads it says so
                return False
            return True

    def _ended_as_stuck(self) -> None:
        program, self._program = self._program, None
        self._asked.clear()
        self.ready.clear()
        if program is not None:
            print(f"[filler] The small model wrote nothing in {STUCK_AFTER_S:.0f} s, and its process is ended. "
                  + self._after_a_fall())
            program.kill()

    def _after_a_fall(self) -> str:
        """The process has ended without being told to. Notes it, and says
        what comes of it: it is started again, or it has ended too often."""
        now = time.monotonic()
        self._falls.append(now)
        while now - self._falls[0] > 3600:
            self._falls.popleft()
        self.given_up = len(self._falls) > FALLS_AN_HOUR
        return (f"That is {len(self._falls)} times in an hour: no phrase is said until the app is started again"
                if self.given_up else "It is started again; the app is not touched by it")

    def stop(self) -> None:
        """End the process. It is not started again by itself."""
        with self._lock:
            program, self._program = self._program, None
            self._asked.clear()
            self.ready.clear()
        if program is not None and program.poll() is None:
            program.terminate()
            try:
                program.wait(timeout=3)
            except subprocess.TimeoutExpired:
                program.kill()

    def _read(self, program: subprocess.Popen) -> None:
        """What the process writes: that it is ready, and each phrase."""
        try:
            for line in program.stdout:
                try:
                    said = json.loads(line)
                except ValueError:
                    continue                        # a line of a library's, not ours
                if not isinstance(said, dict):
                    continue
                if said.get("ready"):
                    print(f"[filler] The small model is loaded ({said.get('loaded_s', 0):.1f} s) and has read its "
                          f"instructions ({said.get('read_s', 0):.2f} s): {FILLER_MODEL_FILE} on the CPU, "
                          f"{said.get('threads', THREADS)} threads, process {program.pid}")
                    if self._program is program:
                        self.ready.set()
                    continue
                with self._lock:
                    asked = self._asked.pop(said.get("n"), None) if self._program is program else None
                if asked is None:
                    continue
                question, then, when = asked
                phrase = said_to_the_user(str(said.get("text", "")).strip())
                why = f"the small model failed: {said['error']}" if said.get("error") else fit(question, phrase)
                took = time.monotonic() - when
                written = phrase
                if not why:                         # tested as it was written, and then given its opening
                    with self._lock:
                        phrase = self._open(phrase)
                self.wrote = {"question": question, "phrase": phrase, "written": written, "why": why, "took_s": took}
                try:
                    then(phrase, why, took)
                except Exception as e:
                    print(f"[filler] The phrase could not be given on: {e}")
        except (OSError, ValueError):
            pass
        code = program.wait()
        with self._lock:
            if self._program is not program:
                return                              # it was ended here: stopped, or stuck
            self._program = None
            self._asked.clear()
            self.ready.clear()
            print(f"[filler] The small model's process ended by itself (exit {code}). " + self._after_a_fall())
            self._start()


# Module-level singleton
filler = Filler()
atexit.register(filler.stop)


# ---------------------------------------------------------------------------
# The process: python -m llm.filler --model FILE --threads N
# ---------------------------------------------------------------------------

def _serve(model: str, threads: int) -> None:
    """Load the model, read the instructions, then a phrase for each
    question that comes on a line, until there are no more lines (the app
    has ended or has closed them)."""
    import llama_cpp
    from llm.engine import _name_the_sequence, _wait_for_each_batch

    def say(what: dict) -> None:
        sys.stdout.write(json.dumps(what) + "\n")
        sys.stdout.flush()

    began = time.monotonic()
    llm = llama_cpp.Llama(model_path=model, n_gpu_layers=0, n_ctx=N_CTX, n_threads=threads, n_threads_batch=threads,
                          chat_format="chatml", verbose=False)
    # The Jetson's build: as the app's own model is loaded (llm/engine.py).
    _name_the_sequence(llm)
    _wait_for_each_batch(llm, llama_cpp.llama_synchronize)
    loaded = time.monotonic()
    # The instructions and the examples are read once: llama.cpp reads a
    # prompt on from where it differs from the last, which is the question.
    llm.create_chat_completion(messages("Hello."), max_tokens=1, temperature=0.0)
    say({"ready": True, "loaded_s": loaded - began, "read_s": time.monotonic() - loaded, "threads": threads})
    for line in sys.stdin:
        try:
            asked = json.loads(line)
        except ValueError:
            continue
        began = time.monotonic()
        try:
            reply = llm.create_chat_completion(messages(asked["question"]), max_tokens=MAX_TOKENS, temperature=0.0,
                                               stop=["\n"])
            say({"n": asked["n"], "text": reply["choices"][0]["message"]["content"] or "",
                 "s": time.monotonic() - began})
        except Exception as e:
            say({"n": asked.get("n"), "error": str(e)})


if __name__ == "__main__":
    import argparse
    arguments = argparse.ArgumentParser(description="The small model that writes the phrase said while an answer is "
                                                    "worked out. Started by the app; reads a question a line.")
    arguments.add_argument("--model", required=True)
    arguments.add_argument("--threads", type=int, default=THREADS)
    given = arguments.parse_args()
    _serve(given.model, given.threads)
