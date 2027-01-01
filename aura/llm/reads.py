"""
llm.reads -- She reads a document through when it has arrived, and writes its map.

The ingest (aura/ingest/, a process of its own) cuts a document into
passages and keeps them (asked for through ingest/api.py). That is all a question about one
thing needs. For a question about a document as a whole there is its map
(llm/maps.py): its parts, what each is about, what the whole is about and
where in his library it belongs. The sentences of it are written here, by
the model her answers come from, which has to read every word of the
document once for it.

**While she reads she answers nothing** (the user, 16 December: "Aura
should be suspended while ingestion takes place and user should be warned
aura cannot be used during that time with approximate time needed"). There
is one model and one GPU: a question would wait behind a part that is being
read, and the reading would be given up for every question. So from the
moment a reading begins until it ends, `reader.reading` is true, and what
is said to her is answered with how long it will still take
(dialog/conversation.py), in words that need no model. Whisper and the
model share the GPU: while somebody speaks to her the reading gives way,
at the model's next token, and the part it was at is begun again when she
has said her line.

**How long** is worked out before it begins and said on the bus, and
again after each part, by how long the parts so far have taken:

    emits:   "reading.waits"     documents=int    once, when documents wait to be read through and
                                 the ingest still has files to take in: how long is not known yet
             "reading.begin"     documents=int, parts=int, left_s=float, quiet=bool
             "reading.progress"  documents=int, parts=int, done=int, left_s=float, quiet=bool
             "reading.end"       documents=int (read to their end), stopped=bool, quiet=bool, took_s=float
    listens: "reading.stop"      he had her stop (the screen): the rest is read when she is asleep
             "listener.state", "tts.started", "tts.finished", "llm.started", "llm.finished",
             "chat.started", "chat.finished"    (a line typed on the dashboard)
                                 somebody speaks to her, or she speaks: the reading gives way
             "lock.state", "lock.opened"
                                 somebody is at the lock's page: no reading begins, and one gives way
             "sleep.begin", "sleep.wake"

and noted for whoever lists the documents (`llm.maps.note`): of each
document that waits, how far it is and in how many seconds it will be done;
while the reading waits for the ingest, of each one that waits already,
that it is "estimating" and no seconds yet.

**Told to stop** ("Stop reading.", or the screen), she answers again at
once. What is written is kept, a document that was half read goes on where
it was, and the rest is read when she is next asleep, `quiet`: nothing is
said of it, she is not suspended, and it gives way for good when she is
woken. A document that arrives after that is read at once again, with the
others that wait.

**What the model is given and asked** is OF_A_PART, OF_THE_WHOLE and
FILED_UNDER, below. A sentence of its that has a number the part does not
have is left out (GROUNDED): the 7B wrote "2000 euros" of a sail that the
conversation says cost 1,240 (16 December, the Mac). A conversation is
filed under "people" by what it is, without the model.

Nothing of a document, not its name and not a word of it, is written to
the log: how many documents, parts and seconds, and the section's name.

    [reads] 2 document(s) to read through, 23 parts: about 6 minutes, and she answers nothing until then
    [reads] A document of 17 parts is read through in 312 s (2 parts begun again when somebody spoke to her; 1 sentence left out for a number its part does not have); filed under people
    [reads] Read through: 2 document(s) in 371 s, where 350 s were worked out
    [reads] Told to stop: 1 document(s) are read when she is asleep
    [reads] She was woken: 1 document(s) are read when she is next asleep
    [reads] The documents were not read through: OSError; it is tried again in 10 minutes

Zero Qt imports.
"""

from __future__ import annotations

import math
import re
import threading
import time
from pathlib import Path
from typing import Callable, Optional

from core import config
from core.bus import bus
from core.state import state
from ingest import api
from llm.library import as_listed
from llm import chats, maps

# Whether documents are read through at all. The tools that ask a set of questions switch it off,
# and have the maps made before the first question where they are wanted (tools/simulate).
READS_THROUGH = True

LOOKS_EVERY_S = 2.0
# A reading begins when nobody has spoken to her and she has said nothing for this long: longer
# than she listens for a reply to an answer (FOLLOW_UP_S in speech/listener.py), so it does not
# begin between an answer and the reply to it.
QUIET_BEFORE_S = 8.0
# ... and goes on this long after she has said her line to somebody who spoke to her meanwhile.
SETTLES_S = 1.0
# While the ingest still has files to read, the reading waits, so that what it says of how long
# is of all of them; but not for ever, for an ingest that does not run: it begins when the ingest
# has got no further with any file for this long.
WAITS_FOR_THE_INGEST_S = 180.0
# While the reading gives way to somebody, it looks this often whether they are done.
GIVES_WAY_LOOKS_EVERY_S = 0.2
# A reading that failed (the disk, a map that cannot be written) is tried again after this long,
# and not at every look: she says that she reads each time one begins.
TRIES_AGAIN_AFTER_S = 600.0

# What the model may write of a part, of the whole, and for where it belongs, in tokens.
PART_TOKENS = 200
WHOLE_TOKENS = 130
FILED_TOKENS = 6
# How much of the parts' notes the whole is written of, in characters: as much of each as fits.
WHOLE_CHARS = 8000

# How long a reading takes, before any of it is done: what the 9B reads and writes in a second on
# the Orin NX (16 December: a prompt of 1,916 tokens in 4.01 s, 11.3 tokens written a second), a
# part's instructions, and how many characters of a document are a token. After the first part
# the figure is put right by how long the parts so far took.
READS_TOKENS_A_S = 450.0
WRITES_TOKENS_A_S = 11.0
CHARS_A_TOKEN = 3.0
INSTRUCTIONS_TOKENS = 300
A_PART_IS_WRITTEN_IN_TOKENS = 110
THE_WHOLE_IS_WRITTEN_IN_TOKENS = 80

OF_A_PART = ("You make notes on one part of one of the user's documents. The notes are all that will be known of this part "
             "later, when the user asks what the document is about, so they are short and hold what matters. Read the whole "
             "part before you choose: what matters is as often at its end as at its beginning. Do not retell it in its "
             "order. Write plain sentences. First, one sentence that says what this part is mostly about. Then at most four "
             "things, each in a sentence of its own with the names, amounts and dates exactly as the part writes them: of "
             "what was paid or agreed, the largest amounts; of what happened, what happens once (something bought or sold, "
             "a contract, a result, a journey, a date that was set) and not what comes round every week. Everyday "
             "back-and-forth belongs in the first sentence at most. Under 100 words. Only what the part says: add nothing, "
             "work nothing out, and make no comment. No list, no heading, no opening words.")
OF_THE_WHOLE = ("Below are notes on each part of one of the user's documents, in order. Say in two or three plain sentences "
                "what the document is as a whole: what kind of document it is, who or what it is about, and its main matters. "
                "Only what the notes say. No list, no opening words.")
FILED_UNDER = ("Below is what one of the user's documents is about. Answer with one word and nothing else: the one of these "
               "it belongs under. " + "; ".join(f"{key} ({holds})" for key, _name, holds in maps.SECTIONS) + ".")

# A sentence of the model's that has a number its part does not have is left out. False: every
# sentence is kept as it was written.
GROUNDED = True

_SENTENCES = re.compile(r"(?<=[.!?])\s+")
_NUMBER = re.compile(r"\d[\d,.]*\d|\d")
_LIST_MARK = re.compile(r"^\s*(?:[-*•]+|\d+[.)])\s+")
_THOUGHT = re.compile(r"<think>.*?(?:</think>|$)", re.DOTALL)

READ_LATER = "Okay. I'll read the rest later."
_ASKS_TO_STOP = re.compile(r"\b(?:stop|cancel|pause|quit)\s+(?:the\s+)?reading\b|\bread\s+(?:it|them|that|this|the\s+rest)\s+later\b"
                           r"|\b(?:don'?t|do\s+not)\s+read\b|\bstop\b.*\bread", re.IGNORECASE)


def asks_to_stop(text: str) -> bool:
    """Whether what was said while she reads tells her to stop reading, by its words."""
    return bool(_ASKS_TO_STOP.search(text or ""))


def in_about(left_s: float) -> str:
    """How long it will still take, as she says it."""
    if left_s < 50:
        return "in under a minute"
    minutes = max(1, int(left_s / 60 + 0.5))
    return "in about a minute" if minutes == 1 else f"in about {minutes} minutes"


def says(documents: int, left_s: float, begins: bool = False) -> str:
    """What she says when a reading begins, and to whoever speaks to her while it goes on."""
    what = "your document" if documents == 1 else "your documents"
    doing = f"I'm reading {what}." if begins else f"I'm still reading {what}."
    return f"{doing} I'll be ready {in_about(left_s)}."


def answers_meanwhile(documents: int, left_s: float) -> str:
    """What she says when the lock has opened her while she reads: she answers, and reads on between."""
    what = "your document" if documents == 1 else "your documents"
    return f"I'm still reading {what}, and I'll be done {in_about(left_s)}. Ask me anything meanwhile."


def will_read() -> str:
    """What she says when documents wait to be read through and the ingest is still taking files in."""
    return ("I'm taking in your documents. When they're all in, I'll read them through "
            "and tell you how long it will take.")


def has_read(documents: int) -> str:
    """What she says when it is over."""
    return "I've read your document." if documents == 1 else "I've read your documents."


def as_notes(answer: str, source: str = "") -> tuple:
    """(the model's `answer` as plain sentences, how many of them were left out): no list marks, no
    thought, nothing after its last whole sentence, and, with a `source`, no sentence that has a
    number the source does not have."""
    lines = [_LIST_MARK.sub("", line).strip() for line in _THOUGHT.sub("", answer or "").replace("**", "").splitlines()]
    text = " ".join(line.strip("#* ") for line in lines if line.strip("#* "))
    sentences = [sentence.strip() for sentence in _SENTENCES.split(text) if sentence.strip()]
    if sentences and not sentences[-1].endswith((".", "!", "?", '"', "”")):
        sentences.pop()         # the tokens ran out in the middle of it
    kept = sentences
    if GROUNDED and source:
        plain = source.replace(",", "")
        kept = [sentence for sentence in sentences
                if all(number.replace(",", "").rstrip(".") in plain for number in _NUMBER.findall(sentence))]
    return " ".join(kept), len(sentences) - len(kept)


def as_section(answer: str) -> str:
    """The section the model's `answer` names, or the last one."""
    keys = {key for key, _name, _holds in maps.SECTIONS}
    return next((word for word in re.findall(r"[a-z]+", (answer or "").lower()) if word in keys), maps.OTHER)


class Reader:
    """Reads through the documents that have no map, one after another, part by part, and says how
    far it is."""

    def __init__(self, ask: Callable[..., str], data_dir: Optional[Path] = None,
                 loaded: Callable[[], bool] = lambda: True, after: Optional[Callable[[], None]] = None,
                 clock: Callable[[], float] = time.monotonic, ends: Callable[[], bool] = lambda: False) -> None:
        """`ask(system, user, max_tokens=..., temperature=..., again=False, until=...)` is the
        engine's `chat_direct`; `loaded()` says whether the model is there; `after()` is called when
        a reading is over (the engine reads her instructions again, where it does not keep them);
        `ends()` says that the app is ending: the model is given up at its next token, so that it
        is not at a part when the process is taken down."""
        self._ask = ask
        self._ends = ends
        self._data_dir = Path(data_dir) if data_dir else None
        self._loaded = loaded
        self._after = after
        self._clock = clock
        self.reading = False                    # she reads, and answers nothing until she has
        self.left_s = 0.0                       # how long it will still take, as last worked out
        self.documents = 0                      # how many documents this reading is of
        self.last: list = []                    # of each document the last reading read to its end, what it took (the tools)
        self._later = False                     # told to stop: the rest when she is asleep
        self._stopped_with: set = set()         # the documents that waited when she was told to
        self._asleep = False
        self._heard = False                     # the listener hears somebody, or Whisper writes what was said
        self._speaking = False
        self._answering = False
        self._at_the_lock = False               # she is locked and its page is up: somebody is opening her
        self._somebody_at = clock()             # when somebody last spoke to her, or she spoke
        self._listed_as: Optional[tuple] = None     # the documents and the maps as they were when what waits was last listed
        self._documents: Optional[api.Documents] = None     # the documents as the ingest has them, and of which folder
        self._documents_of: Optional[Path] = None
        self._listed: list = []
        self._at_work_s = self._worked_out_s = 0.0  # of this reading: how long the model was at it, and how long was worked out for that
        self._pending_since: Optional[float] = None     # since when the ingest has got no further
        self._ingest_was: Optional[tuple] = None        # how far it was then
        self._estimating: tuple = ()                    # the documents noted as waiting for the ingest
        self._said_it_waits = False                     # "reading.waits" was said of this wait
        self._not_before: Optional[float] = None    # a reading failed: none is begun before this
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        bus.on("listener.state", self._on_listener)
        bus.on("tts.started", lambda **_kw: self._on_her(speaking=True))
        bus.on("tts.finished", lambda **_kw: self._on_her(speaking=False))
        bus.on("llm.started", lambda **_kw: self._on_her(answering=True))
        bus.on("chat.started", lambda **_kw: self._on_her(answering=True))
        bus.on("llm.finished", lambda **_kw: self._on_her(answering=False))
        bus.on("chat.finished", lambda **_kw: self._on_her(answering=False))
        bus.on("lock.state", self._on_lock)
        bus.on("lock.opened", lambda **_kw: self._on_lock(locked=False))
        bus.on("sleep.begin", lambda **_kw: setattr(self, "_asleep", True))
        bus.on("sleep.wake", lambda **_kw: setattr(self, "_asleep", False))
        bus.on("reading.stop", lambda **_kw: self.later())

    # ----- Who else is at it -----

    def _on_listener(self, state: str = "", **_kw) -> None:
        self._heard = state != "waiting"
        self._somebody_at = self._clock()

    def _on_her(self, speaking: Optional[bool] = None, answering: Optional[bool] = None) -> None:
        if speaking is not None:
            self._speaking = speaking
        if answering is not None:
            self._answering = answering
        self._somebody_at = self._clock()

    def _on_lock(self, locked: bool = False, asked: bool = False, **_kw) -> None:
        self._at_the_lock = bool(locked and asked)
        self._somebody_at = self._clock()

    def _somebody(self) -> bool:
        """Somebody speaks to her or is at the lock, or she speaks or works out an answer."""
        if self._heard or self._speaking or self._answering or self._at_the_lock:
            self._somebody_at = self._clock()
            return True
        return False

    def _gives_way(self) -> bool:
        """Whether the model is to be given up now: asked after every token it writes."""
        return self._over() or self._somebody() or (self._later and not self._asleep)

    def _over(self) -> bool:
        """The app ends, or the reader was stopped."""
        return self._stop.is_set() or self._ends()

    # ----- Started and stopped -----

    def start(self) -> None:
        """Look for documents to read through from now on, on a thread of its own. Once."""
        if self._thread is None and READS_THROUGH:
            self._stop.clear()
            maps.note(self._folder(), None)         # a note left by a reading that was cut off
            self._thread = threading.Thread(target=self._watch, daemon=True, name="reads")
            self._thread.start()

    def stop(self) -> None:
        """The app ends."""
        self._stop.set()

    def later(self) -> bool:
        """He had her stop. Whether she was reading."""
        was = self.reading
        if was:
            self._later = True
        return was

    def _folder(self) -> Path:
        return self._data_dir or Path(config.DATA_DIR)

    def _waits(self, seconds: float) -> bool:
        """Wait so long. Whether the app has ended meanwhile."""
        return self._stop.wait(seconds) or self._ends()

    def _watch(self) -> None:
        while not self._waits(LOOKS_EVERY_S):
            try:
                self.look()
            except Exception as error:      # the documents could not be read: tried at the next look
                print(f"[reads] The documents were not looked at: {type(error).__name__}")

    # ----- What waits -----

    def waiting(self) -> list:
        """The documents that are to be read through, as the ingest has them now: (name, its file's
        size and time, its passages, whether it is a conversation, what was counted of it) of each."""
        folder = self._folder()
        documents = self._documents_in(folder)
        seen = (documents.generation(), maps.as_they_are(folder))
        if seen == self._listed_as:
            return self._listed         # nothing has changed since they were listed
        files, passages = as_listed(documents)
        try:
            unread = not documents.settled()
        except OSError:
            unread = False
        # The maps of documents that are gone or are another file now are removed, once the ingest has
        # got to every file there is: one it has not read yet (an ingest that begins anew reads them
        # all again) keeps its map, which holds if the file is read as it was.
        if not unread and maps.tidy(folder, files, passages):
            return []                   # (the folder has changed by it: listed at the next look)
        names = maps.missing(folder, files, passages)
        if not names:
            self._estimates(())
            self._listed_as, self._listed = seen, []
            self._later, self._stopped_with = False, set()
            return []
        now = self._clock()
        if unread:
            # The ingest has files still to read: wait for them, so that the time is said of them all,
            # for as long as it gets on with them.
            at = tuple(tuple(sorted(one.items())) for one in documents.listing())
            if at != self._ingest_was:
                self._ingest_was, self._pending_since = at, now
            if now - self._pending_since < WAITS_FOR_THE_INGEST_S:
                self._estimates(tuple(names))
                return []
            print(f"[reads] The ingest has got no further for {WAITS_FOR_THE_INGEST_S:.0f} s with "
                  f"{sum(len(one) == 1 or 'progress' in one for one in documents.listing())} file(s) left: "
                  f"the reading begins without them")
        else:
            self._pending_since = self._ingest_was = None
        self._listed_as = seen
        self._listed = _as_waiting(names, files, passages)
        return self._listed

    def _estimates(self, names: tuple) -> None:
        """Note the documents `names` as waiting for the ingest, with no time yet; () when none does."""
        if names == self._estimating:
            return
        if names or self._estimating:
            maps.note(self._folder(), {name: {"read_through": 0.0, "ready_in_s": None, "estimating": True}
                                       for name in names} or None)
        self._estimating = names
        if not names:
            self._said_it_waits = False

    def _more(self, plan: list) -> list:
        """What waits now that the reading `plan` does not have: a document the ingest has finished
        since the reading began."""
        documents = self._documents_in(self._folder())
        files, passages = as_listed(documents)
        planned = {one["made"]["file"] for one in plan}
        return _as_waiting([name for name in maps.missing(self._folder(), files, passages) if name not in planned],
                           files, passages)

    def _documents_in(self, folder: Path) -> api.Documents:
        """The documents of the data folder `folder`, as the ingest has them (ingest/api.py)."""
        if self._documents is None or self._documents_of != folder:
            self._documents, self._documents_of = api.Documents(folder), folder
        return self._documents

    def look(self) -> bool:
        """Read through what waits, if anything does and this is a moment for it. Whether a reading
        was made."""
        if not READS_THROUGH or not self._loaded():
            return False
        if self._not_before is not None and self._clock() < self._not_before:
            return False
        if self._somebody() or (not self._asleep and self._clock() - self._somebody_at < QUIET_BEFORE_S):
            return False
        waits = self.waiting()
        if not waits:
            if self._estimating and not self._said_it_waits and not self._later:
                self._said_it_waits = True
                print(f"[reads] {len(self._estimating)} document(s) wait to be read through, and the ingest "
                      f"is still taking files in: how long is said when it is through")
                bus.emit("reading.waits", documents=len(self._estimating))
            return False
        if self._later and not self._asleep:
            # Told to stop, she reads on when she is asleep; a document that came since is read now.
            if not {name for name, *_rest in waits} - self._stopped_with:
                return False
            self._later = False
        self.read(waits)
        return True

    # ----- A reading -----

    def read(self, waits: list) -> list:
        """Read the documents `waits` (of `waiting`) through, one after another. Returns of each one
        read to its end {"parts", "chars", "took_s", "worked_out_s", "begun_again", "left_out", "section"}."""
        folder = self._folder()
        quiet = self._later                 # asleep, after she was told to stop: nothing is said of it
        plan = _planned(folder, waits)
        self._estimating, self._said_it_waits = (), False     # the note is written anew below
        began = self._clock()
        self._at_work_s = self._worked_out_s = 0.0
        self.documents = len(plan)
        self.left_s = self._left(plan)
        self.reading = not quiet
        parts = sum(len(one["made"]["parts"]) for one in plan)
        print(f"[reads] {len(plan)} document(s) to read through, {parts} parts: {in_about(self.left_s)[3:]}"
              + (", while she is asleep" if quiet else ", and she answers nothing until then"))
        self._say_how_far(plan, quiet)
        bus.emit("reading.begin", documents=len(plan), parts=parts, left_s=self.left_s, quiet=quiet)
        if not quiet:
            self._somebody_at = self._clock()       # she says that she reads: the model is asked when she has
        self.last = []
        stopped, failed = False, None
        try:
            number = 0
            while number < len(plan):
                took = self._read_one(plan[number], plan, quiet)
                if took is None:
                    stopped = True
                    break
                self.last.append(took)
                number += 1
                more = _planned(folder, self._more(plan))
                if more:
                    plan += more
                    self.documents = len(plan)
                    print(f"[reads] {len(more)} more document(s) to read through, "
                          f"{sum(len(one['made']['parts']) for one in more)} parts, finished by the ingest meanwhile")
                    self._say_how_far(plan, quiet)
        except Exception as error:          # the disk, a map that cannot be written
            stopped, failed = True, error
        finally:
            self._end_of_reading()
            if self._after is not None:
                self._after()
        took_s = self._clock() - began
        self._listed_as = None              # what waits now is another list
        self._not_before = None
        if failed is not None:
            self._not_before = self._clock() + TRIES_AGAIN_AFTER_S
            print(f"[reads] The documents were not read through: {type(failed).__name__}; it is tried again in "
                  f"{TRIES_AGAIN_AFTER_S / 60:.0f} minutes")
        elif stopped and not self._over():
            self._later = True
            self._stopped_with = {one["made"]["file"] for one in plan if not maps.is_made(one["made"])}
            print(f"[reads] {'She was woken' if quiet else 'Told to stop'}: {len(self._stopped_with)} document(s) are read "
                  f"when she is {'next ' if quiet else ''}asleep")
        elif not stopped:
            worked_out = sum(one["worked_out_s"] for one in self.last)
            print(f"[reads] Read through: {len(self.last)} document(s) in {took_s:.0f} s, where {worked_out:.0f} s were worked out")
        bus.emit("reading.end", documents=len(self.last), stopped=stopped, quiet=quiet, took_s=took_s)
        return self.last

    def _end_of_reading(self) -> None:
        self.reading = False
        self.left_s = 0.0
        maps.note(self._folder(), None)

    def _read_one(self, one: dict, plan: list, quiet: bool) -> Optional[dict]:
        """Write what is not written yet of one document's map. None when she was told to stop."""
        folder, made, its = self._folder(), one["made"], one["its"]
        name, conversation = made["file"].rsplit("/", 1)[-1], one["conversation"]      # (its folders are not its)
        kind = "a conversation exported from a messenger" if conversation else "a document"
        began, worked_out = self._clock(), self._takes(one)
        begun_again = left_out = 0
        number = 0
        while number < len(made["parts"]):
            part = made["parts"][number]
            if part["about"] is not None:
                number += 1
                continue
            text = maps.text_of(its, part, conversation)
            given = f"[{name}, {kind}. This part: {part['called']}]\n\n{text}"
            answer, again = self._asked(OF_A_PART, given, PART_TOKENS, (len(text), A_PART_IS_WRITTEN_IN_TOKENS))
            begun_again += again
            if answer is None:
                return None
            if not answer and part["last"] > part["first"]:
                # Nothing came of it: most likely it is more than the model reads at once (a table of
                # figures is more tokens than text of its length). In two halves, then.
                made["parts"][number:number + 1] = _in_two(part)
                continue
            # (Held against all it was given: the year of a conversation's month is in the part's name alone.)
            part["about"], out = as_notes(answer, given)
            left_out += out
            maps.save(folder, made)
            number += 1
            self._say_how_far(plan, quiet)

        each = max(120, WHOLE_CHARS // len(made["parts"]) - 30)
        notes = "\n".join(f"{part['called']}: {_as_far_as(part['about'], each)}" for part in made["parts"] if part["about"])
        what = f"{name}: {chats.described(one['counted'])}" if conversation else name
        answer, again = self._asked(OF_THE_WHOLE, f"[{what}]\n\n{notes}", WHOLE_TOKENS,
                                    (len(notes), THE_WHOLE_IS_WRITTEN_IN_TOKENS))
        begun_again += again
        if answer is None:
            return None
        whole, _out = as_notes(answer)
        section = "people"
        if not conversation:
            answer, again = self._asked(FILED_UNDER, whole or notes[:600], FILED_TOKENS, (300, 2))
            begun_again += again
            if answer is None:
                return None
            section = as_section(answer)
        made["whole"], made["section"] = whole, section
        maps.save(folder, made)
        self._say_how_far(plan, quiet)
        took_s = self._clock() - began
        chars = sum(len(maps.text_of(its, part, conversation)) for part in made["parts"])
        print(f"[reads] A document of {len(made['parts'])} parts is read through in {took_s:.0f} s"
              + (f" ({begun_again} part(s) begun again when somebody spoke to her" if begun_again else "")
              + ((", " if begun_again else " (") + f"{left_out} sentence(s) left out for a number their part does not have"
                 if left_out else "")
              + (")" if begun_again or left_out else "") + f"; filed under {section}")
        return {"parts": len(made["parts"]), "chars": chars, "took_s": round(took_s, 1), "worked_out_s": round(worked_out, 1),
                "begun_again": begun_again, "left_out": left_out, "section": section}

    def _asked(self, system: str, user: str, tokens: int, size: tuple) -> tuple:
        """(the model's answer, how many times it was begun again): the answer is None when she was
        told to stop, "" when nothing came of it. While somebody speaks to her, or she speaks, the
        model is not asked; what it was writing when somebody began is thrown away, and it is
        asked again when they are done."""
        again = 0
        while True:
            while self._gives_way() or self._clock() - self._somebody_at < SETTLES_S:
                if self._over() or (self._later and not self._asleep):
                    return None, again
                if self._waits(GIVES_WAY_LOOKS_EVERY_S):
                    return None, again
            began = self._clock()
            answer = self._ask(system, user, max_tokens=tokens, temperature=0.0, again=False, until=self._gives_way)
            if self._gives_way():
                if self._over() or (self._later and not self._asleep):
                    return None, again
                again += 1
                continue
            self._at_work_s += self._clock() - began
            self._worked_out_s += _on_a_board(*size)
            return answer, again

    # ----- How long -----

    def _takes(self, one: dict) -> float:
        """How long what is not written yet of one document's map takes, worked out."""
        made, its, conversation = one["made"], one["its"], one["conversation"]
        left = [part for part in made["parts"] if part["about"] is None]
        if maps.is_made(made):
            return 0.0
        notes = min(WHOLE_CHARS, len(made["parts"]) * A_PART_IS_WRITTEN_IN_TOKENS * CHARS_A_TOKEN * 1.3)
        return (sum(_on_a_board(len(maps.text_of(its, part, conversation)), A_PART_IS_WRITTEN_IN_TOKENS) for part in left)
                + _on_a_board(notes, THE_WHOLE_IS_WRITTEN_IN_TOKENS) + (0.0 if conversation else _on_a_board(300, 2)))

    def _pace(self) -> float:
        """How much longer this machine takes than was worked out, by what is done so far."""
        if self._worked_out_s < 5.0:
            return 1.0
        return min(max(self._at_work_s / self._worked_out_s, 0.2), 8.0)

    def _left(self, plan: list) -> float:
        return sum(self._takes(one) for one in plan) * self._pace()

    def _say_how_far(self, plan: list, quiet: bool) -> None:
        """On the bus and in the note: how far each document is, and when it will be done."""
        self.left_s = self._left(plan)
        pace, before, of_each = self._pace(), 0.0, {}
        for one in plan:
            parts = one["made"]["parts"]
            done = sum(part["about"] is not None for part in parts) + (1 if maps.is_made(one["made"]) else 0)
            before += self._takes(one) * pace
            if not maps.is_made(one["made"]):
                of_each[one["made"]["file"]] = {"read_through": round(done / (len(parts) + 1), 3),
                                                "ready_in_s": None if quiet else int(math.ceil(before))}
        maps.note(self._folder(), of_each or None)
        bus.emit("reading.progress", documents=len(plan), parts=sum(len(one["made"]["parts"]) for one in plan),
                 done=sum(part["about"] is not None for one in plan for part in one["made"]["parts"]),
                 left_s=self.left_s, quiet=quiet)


def _as_waiting(names: list, files: dict, passages: list) -> list:
    """Of each document `names`: (name, its file's size and time, its passages, whether it is a
    conversation, what was counted of it)."""
    by_file: dict = {}
    for passage in passages:
        by_file.setdefault(passage["file"], []).append(passage)
    return [(name, files[name], by_file[name], chats.is_one(files[name].get("facts")), files[name].get("facts") or {})
            for name in names]


def _planned(folder: Path, waits: list) -> list:
    """Of each document of `waits`: its map as far as it is made, its passages, and what it is."""
    return [{"made": maps.load(folder, name, about, len(its)) or maps.new(name, about, its, conversation),
             "its": its, "conversation": conversation, "counted": counted}
            for name, about, its, conversation, counted in waits]


def _on_a_board(chars: float, writes_tokens: float) -> float:
    """How long the model takes to read `chars` of a document with its instructions and to write
    `writes_tokens`, on a board."""
    return (chars / CHARS_A_TOKEN + INSTRUCTIONS_TOKENS) / READS_TOKENS_A_S + writes_tokens / WRITES_TOKENS_A_S


def _in_two(part: dict) -> list:
    """`part` as two, each half of its passages; what each is called says which half."""
    middle = (part["first"] + part["last"]) // 2
    return [{**part, "called": f"{part['called']}, first half", "last": middle, "about": None},
            {**part, "called": f"{part['called']}, second half", "first": middle + 1, "about": None}]


def _as_far_as(text: str, chars: int) -> str:
    """`text`, or as many of its first sentences as fit in `chars`."""
    if len(text) <= chars:
        return text
    cut = text[:chars].rsplit(". ", 1)[0]
    return cut if cut.endswith(".") else cut + "."


def _engine():
    from llm.engine import llm_engine       # (not at the top: the engine is the heavy import, and the tests' stand-in)
    return llm_engine


# The app's own: the client starts it when the boot is complete (llm/client.py).
reader = Reader(lambda *asked, **how: _engine().chat_direct(*asked, **how),
                loaded=lambda: _engine().loaded,
                after=lambda: _engine().instructions_again(),
                ends=lambda: state.shutdown_requested)
