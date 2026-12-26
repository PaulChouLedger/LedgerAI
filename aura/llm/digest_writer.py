"""
llm.digest_writer -- She writes the summary report, in the hours he set, while nobody speaks to her.

The user, 19 December, 21:27: "After all documents are ingested, model gets a
general sense of what they are about and builds the summary accordingly
focusing on relevant topics." No question is asked: what she looks into comes
from what the documents are about. The summaries are kept by llm/digest.py.

One model and a window of 4,096 tokens, so no call sees more than about two
thousand tokens of the documents, and the work is cut so that the model is
asked narrow things of small pieces, and code does what code can:

1. **What the documents are** (one call): given what each document is about
   (its map's sentences, or its first lines), she says what kind of set it is
   and five to eight things worth finding out, each with the documents that
   bear on it.
2. **Gathering** (a call or two a thing): the passages of those documents
   closest to it, and she writes what they say of it, a finding a line. **A
   finding with a figure its passages do not have is thrown away.**
3. **Working out** (code only): a change from one figure to another, in percent.
4. **Writing** (a call a section), each from the findings alone.
5. **Checking** (code only): a sentence with a figure that is in no finding,
   no passage she was given and nothing worked out is left out, and counted.

**When** (`Digester`): once a minute it looks whether one is due: the switch
is on and the clock is in his hours, or he asked for one now; every document
is ingested and none waits to be read through (llm/reads.py); nobody has
spoken to her, nor she spoken, for QUIET_S. A new summary is not begun while
she is locked. One that is being written, or that stopped, goes on while she
is locked (the user, 26 December: "report should go on even if locked, it
should continue in the background"). While the lock's page is up it gives
way, as it does while somebody speaks to her. **When the
documents changed after the last summary she does not write one by herself**
(the user, 19 December, 21:39): she says she would ask him ("digest.asks"),
and writes one when he says yes ("digest.now", from the upload page). **She
answers while she writes**: the model is given up at its next token when
anybody speaks to her, and the call it was at is made again when they are
done. A summary cut short at the end of his hours goes on the next night from
the thing it was at, if the documents are as they were.

    emits:   "digest.begin"     id=str
             "digest.progress"  id=str, done=int (percent), step=str
             "digest.ready"     id=str      ready: the page, the face, and her line at the next wake
             "digest.asks"                  the documents changed since the last: ask him
             "digest.end"       id=str, state=str
    listens: "digest.now", "digest.remove", and what llm/reads.py listens to, to give way
"""

from __future__ import annotations

import re
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

from core import config
from core.bus import bus
from core.state import state
from llm import digest, maps
from llm.library import as_listed

QUIET_S = 600.0             # nobody has spoken to her, nor she spoken, for this long before one is begun
LOOKS_EVERY_S = 60.0
GIVES_WAY_LOOKS_EVERY_S = 0.2
SETTLES_S = 1.0             # after the last word, before the model is asked again

TOPICS_MOST = 8
TOPICS_LEAST = 3
PASSAGES_A_TOPIC = 10       # the passages a thing to find out is given, closest first
CALL_CHARS = 5000           # the most of the documents one call is given: about two thousand tokens
ABOUT_CHARS = 4500          # the most of what the documents are about the first call is given
FINDINGS_CHARS = 4500       # the most of the findings a section is written from
BEFORE_CHARS = 2000         # the most of the sections already written a section is given, the last of them
PLAN_TOKENS = 320
FINDING_TOKENS = 300
SECTION_TOKENS = 480          # six sentences and room to end the last: at 320 a section was cut off mid-sentence
# She thinks before each call, as far as this many tokens: nobody waits by night, and the 9B
# reasons better so (the user, 20 December). Thinking is not done greedily (Qwen's advice).
THINKS_TOKENS = 2048
THINKS_TEMPERATURE = 0.6

WHAT_THEY_ARE = (
    "You are given the list of a person's documents, each with what it is about. First write one line "
    "beginning KIND: and say in a few words what this set of documents is (for example: a small business's "
    "accounts, a person's papers before a trial, a household's papers). Then write five to eight lines, "
    "each beginning TOPIC:, each a thing worth finding out from these documents for their owner, then | "
    "and the names of the documents that bear on it, separated by ;. Look for what their owner would want "
    "to be told and might not see: what is paid twice, what is late, costs that rose, months in which more "
    "went out than came in, growth from one year to the next, one payment that falls due before the money "
    "for it comes in, what a conversation decided or left open. Documents may be about different matters "
    "that have nothing to do with each other: then look into each on its own, and name two documents for "
    "one thing only where both are about the same matter (an invoice and the order it bills, two years of "
    "the same accounts). Never set a document against one about another matter. Write each as a question "
    "to look into (\"Do the payroll's months add up to the year's wages?\"), not as what you expect the "
    "answer to be: you have not read the documents yet. Write nothing else.")
FINDINGS = (
    "You are given passages of a person's documents and one thing to find out. Write what the passages say "
    "that bears on it, one finding a line, each beginning FINDING:, then the finding in one sentence with "
    "its names, figures and dates exactly as the passages give them, then | and the name of the document. "
    "Work out no figure yourself, no sum, difference or percentage: say in words which is larger, that "
    "something rose or fell, or that the same thing is there twice. Write only what the passages say. "
    "The passages are a few parts of each document, not the whole of it: never write that a document "
    "does not have, name or mention something. Sheets of one workbook, or separate orders or invoices, "
    "each have their own total: different totals in them are not a disagreement. Of a conversation, say "
    "what was planned, decided or asked, not one message after another. Name who says or saw a thing as "
    "the passage names them. If they say nothing of it, write NONE.")
A_SECTION = (
    "You write one section of a written summary report of a person's documents, for that person, from the "
    "findings below and nothing else. Plain sentences, no headings, no markdown, no more than six "
    "sentences. Use no figure that is not in the findings. Where the findings give times in the order of "
    "the clock, say before and after only as that order does. Never say a document lacks something: "
    "the findings are of a few passages of it. Name who said or saw a thing as its finding does. "
    "Documents about different matters are not compared, and their figures are not set against each "
    "other. The sections already written follow the findings: say nothing they say again. {how}")
SECTIONS = [
    ("In short", "Say in three or four sentences what matters most in these findings for their owner."),
    ("What the documents show", "Say what the findings show, each figure with the document it is from. "
                                "Of a conversation, say what it was about and what came of it."),
    ("What stands out", "Say what stands out: what is late, paid twice, rising or falling, a loss, or what two "
                        "documents about the same matter do not agree on. Only what the findings show; if "
                        "nothing does, say so in one sentence."),
    ("Suggestions", "Give two to four suggestions, each tied to a finding, and say which finding."),
    ("What could not be told", "Say what the findings leave open that their owner would want to know about "
                               "the matters these documents are about, in two or three sentences."),
    ("Questions for you", "Ask the owner two or three questions that the findings raise."),
]

_NUMBER = re.compile(r"(?<![\w.])(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+\.\d+|\d+)(\s*%)?")
_FROM_TO = re.compile(r"from\s+\D{0,3}?(\d[\d,]*(?:\.\d+)?)[^.;\d]{0,20}(?:\d{4}[^.;\d]{0,6})?\s+to\s+\D{0,3}?(\d[\d,]*(?:\.\d+)?)", re.I)


# ----- Figures -----

def _plain(number: str) -> str:
    number = number.replace(",", "")
    if "." in number:
        number = number.rstrip("0").rstrip(".")
    return number or "0"


def figures(text: str) -> list:
    """The figures of a text as they are compared: a number with a decimal point, a thousands
    separator or three digits or more, or a percentage. Small whole numbers (days, counts) are not."""
    found = []
    for match in _NUMBER.finditer(text):
        number, percent = match.group(1), match.group(2)
        if percent or "," in number or "." in number or len(number) >= 3:
            found.append(_plain(number) + ("%" if percent else ""))
    return found


def _every_number(text: str) -> set:
    return {_plain(m.group(1)) + ("%" if m.group(2) else "") for m in _NUMBER.finditer(text)}


def grounded(sentence: str, source: str) -> bool:
    """Whether every figure of `sentence` is a number of `source`."""
    there = _every_number(source)
    return all(figure in there for figure in figures(sentence))


def worked_out(findings: list) -> list:
    """What code works out of the findings: a change from one figure to another, in percent.
    (the finding it is of, the sentence, the percentage as it is written)"""
    out = []
    for finding in findings:
        for before, after in _FROM_TO.findall(finding["says"]):
            if all(re.fullmatch(r"(19|20)\d\d", number) for number in (before, after)):
                continue
            a, b = float(_plain(before)), float(_plain(after))
            if a <= 0 or a == b:
                continue
            change = round((b - a) / a * 100)
            if change == 0:
                continue
            percent = f"{abs(change)}%"
            out.append({"says": f"From {before} to {after} is {'up' if change > 0 else 'down'} {percent} "
                                f"(worked out).", "file": finding["file"], "figure": percent})
    return out


_CLOCK = re.compile(r"(?<![\d.,:])(?:([01]?\d|2[0-3]):([0-5]\d)(?!\d)|(1[0-2]|0?[1-9])[.:]([0-5]\d)\s*"
                    r"(a\.?m\.?|p\.?m\.?|in the (?:morning|afternoon|evening)|at night))", re.I)


def times_in_order(findings: list) -> list:
    """The times of day the findings give, in the order of the clock, as one line: which came first is
    worked out by code (the 9B put 21:32 after 21:15 and 22:05, 20 December). [] for fewer than two."""
    times = []
    for finding in findings:
        for match in _CLOCK.finditer(finding["says"]):
            if match.group(1) is not None:
                hour, minute = int(match.group(1)), int(match.group(2))
            else:
                hour, minute = int(match.group(3)) % 12, int(match.group(4))
                if not match.group(5).lower().startswith(("a", "in the morning")):
                    hour += 12
            label = " ".join(finding["says"].split())[:110]
            times.append((hour * 60 + minute, f"{hour:02d}:{minute:02d}", label))
    if len({minutes for minutes, _at, _label in times}) < 2:
        return []
    ordered = "; ".join(f"{at} ({label})" for _minutes, at, label in sorted(times))
    return [{"says": f"The times of day in the findings, in the order of the clock (worked out): {ordered}.",
             "file": ""}]


_DRAFTING = re.compile(r"^(?:wait\b|let me\b|let's\b|let us\b|i need\b|i should\b|i must\b|i will\b|i'll\b|okay\b|"
                       r"(?:that |my |the )?draft\b|sentence \d|\d+\.$)|sections already written|"
                       r"\bthe constraints?\b|\bno markdown\b|\bsentence count\b", re.I)


def undrafted(text: str, written: str) -> tuple:
    """The section without her drafting and without what was said already: from the first sentence in
    which she speaks of her own writing ("Wait, I need to check the sentence count"), everything is
    left out, and so is a sentence that a section before, or this one, has word for word (the 9B,
    26 December: a section ran on into its draft, and another began with the one before it again).
    The section, and how many sentences were left out."""
    sentences = [s for s in re.split(r"(?<=[.!?])\s+", text.strip()) if s]
    seen = {" ".join(s.split()).lower() for s in re.split(r"(?<=[.!?])\s+", written) if s}
    kept = []
    for sentence in sentences:
        if _DRAFTING.search(sentence.strip()):
            break
        plain = " ".join(sentence.split()).lower()
        if plain not in seen:
            kept.append(sentence)
            seen.add(plain)
    return " ".join(kept), len(sentences) - len(kept)


def checked(text: str, allowed: str) -> tuple:
    """The section with every sentence whose figure is not in `allowed` left out; and how many were."""
    sentences = re.split(r"(?<=[.!?])\s+", text.strip())
    if sentences and not sentences[-1].rstrip().endswith((".", "!", "?")):
        sentences = sentences[:-1]      # cut off by the token limit: not shown half
    kept = [s for s in sentences if s and grounded(s, allowed)]
    return " ".join(kept), sum(1 for s in sentences if s) - len(kept)


# ----- What the model is asked, and what is made of its answers -----

def topics_of(answer: str, names: list) -> tuple:
    """(the kind of set, [(thing to find out, [documents])]) of the first call's answer. A document
    it names that is not one of `names` is left out; a thing with none is given every document."""
    kind, topics = "", []
    lower = {name.lower(): name for name in names}
    for line in answer.splitlines():
        line = line.strip().lstrip("-*0123456789. ").strip()
        if line.upper().startswith("KIND:") and not kind:
            kind = line[5:].strip().rstrip(".")[:80]
        elif line.upper().startswith("TOPIC:"):
            what, _, documents = line[6:].partition("|")
            what = what.strip().rstrip(".")
            named = [lower[d.strip().lower()] for d in documents.split(";") if d.strip().lower() in lower]
            if what and len(topics) < TOPICS_MOST:
                topics.append((what, named or list(names)))
    return kind, topics


_LACKS = re.compile(r"\b(?:do(?:es)?|did)\s+not\s+(?:explicitly\s+|specifically\s+)?(?:have|list|name|mention|"
                    r"include|contain|state|say|give|describe|identify|show|link|connect|tie|refer|reference|cover|specify|detail)\b|\bno\s+mentions?\b|\bnot\s+mentioned\b|"
                    r"\bcontains?\s+no\b|\bmakes?\s+no\s+mention\b|\bnowhere\b", re.I)


def says_it_lacks(finding: str) -> bool:
    """Whether a finding says a document lacks something: she was given a few of its passages, so it
    cannot be told (26 December: a paper that names its founders was said to name nobody)."""
    return bool(_LACKS.search(finding))


def findings_of(answer: str, given: str, names: list) -> list:
    """The findings of a gathering call: those whose figures stand in what it was given, and that do
    not say a document lacks something."""
    found = []
    for line in answer.splitlines():
        line = line.strip().lstrip("-* ").strip()
        if not line.upper().startswith("FINDING:"):
            continue
        says, _, file = line[8:].partition("|")
        says, file = says.strip(), file.strip()
        if not says or re.match(r"none\b", says, re.I):
            continue
        if not grounded(says, given) or says_it_lacks(says):
            found.append({"dropped": True})
            continue
        found.append({"says": says, "file": file if file in names else ""})
    return found


class Writer:
    """Writes one summary of the documents, step by step, with `ask` (the engine's `chat_direct`).
    `asked` asks the model and gives way: it returns None when the writing is to stop."""

    def __init__(self, asked: Callable[[str, str, int], Optional[str]], documents, data_dir: Path,
                 said: Callable[[str, int], None] = lambda step, done: None) -> None:
        self._asked = asked
        self._documents = documents         # ingest.api.Documents
        self._data_dir = Path(data_dir)
        self._said = said
        self.kept: dict = {}                # the summary as far as it is: what a summary that gave way keeps

    def _of_this(self, names) -> list:
        """The documents of the summary being written: every one, or those of its folder."""
        folder = (self.kept or {}).get("folder") or ""
        return sorted(name for name in names if digest.in_folder(name, folder))

    def _about(self) -> tuple:
        """What each document is about, as a list for the first call; and the documents' names."""
        files, passages = as_listed(self._documents)
        made = maps.made(self._data_dir, files, passages) if passages else {}
        names = self._of_this(files)
        each = max(200, ABOUT_CHARS // max(1, len(names)))
        lines = []
        for name in names:
            if name in made and made[name].get("whole"):
                about = made[name]["whole"]
            else:
                about = " ".join(p["text"] for p in passages if p["file"] == name)
            lines.append(f"- {name}: {' '.join(about.split())[:each]}")
        return "\n".join(lines), names

    def write(self, kept: dict) -> Optional[dict]:
        """Go on with the summary `kept` from where it is, and give back what is to be kept of it then.
        None when it was stopped: what was done so far is then in `self.kept`."""
        kept = self.kept = dict(kept)
        if not kept.get("topics"):
            about, names = self._about()
            if not names:
                return {**kept, "state": digest.FAILED, "why": "there are no documents to summarise"}
            answer = self._asked(WHAT_THEY_ARE, about, PLAN_TOKENS)
            if answer is None:
                return None
            kind, topics = topics_of(answer, names)
            if len(topics) < TOPICS_LEAST:
                return {**kept, "state": digest.FAILED, "why": "she could not tell what to look into"}
            kept.update(kind=kind, topics=[{"what": what, "documents": documents, "done": False}
                                           for what, documents in topics], findings=[])
            self._said("planned", 10)
        names = self._of_this(self._documents.files())
        for n, topic in enumerate(kept["topics"]):
            if topic["done"]:
                continue
            found = self._documents.within(topic["what"], tuple(topic["documents"]), PASSAGES_A_TOPIC)
            given, pieces = "", []
            for passage in found:
                piece = f"[{passage.file}] {passage.text}"
                if len(given) + len(piece) > CALL_CHARS:
                    break
                given += piece + "\n\n"
            if given:
                answer = self._asked(FINDINGS, f"Thing to find out: {topic['what']}\n\n{given}", FINDING_TOKENS)
                if answer is None:
                    return None
                of_it = findings_of(answer, given, names)
                kept["findings"] += [{**finding, "topic": topic["what"]} for finding in of_it if not finding.get("dropped")]
                kept["dropped"] = int(kept.get("dropped") or 0) + sum(1 for finding in of_it if finding.get("dropped"))
                kept.setdefault("given", []).append(given)
            topic["done"] = True
            self._said("gathering", 10 + int(60 * (n + 1) / len(kept["topics"])))
        worked = worked_out(kept["findings"]) + times_in_order(kept["findings"])
        kept["worked_out"] = [w["figure"] for w in worked if w.get("figure")]
        findings = self._as_read(kept["findings"] + worked)
        allowed = findings + "\n" + "\n".join(kept.get("given") or [])
        sections = list(kept.get("sections") or [])
        for n, (title, how) in enumerate(SECTIONS):
            if n < len(sections):
                continue
            before = "\n\n".join(f"{done['title']}: {done['text']}" for done in sections)[-BEFORE_CHARS:] or "(none yet)"
            answer = self._asked(A_SECTION.format(how=how), f"[{kept.get('kind') or 'documents'}]\n\nFindings:\n{findings}"
                                 f"\n\nSections already written:\n{before}", SECTION_TOKENS)
            if answer is None:
                return None
            text, out = checked(answer.replace("**", ""), allowed)
            text, drafted = undrafted(text, " ".join(done["text"] for done in sections))
            kept["left_out"] = int(kept.get("left_out") or 0) + out
            kept["drafted"] = int(kept.get("drafted") or 0) + drafted
            sections.append({"title": title, "text": text})
            kept["sections"] = sections
            self._said("writing", 70 + int(30 * (n + 1) / len(SECTIONS)))
        kept.pop("given", None)
        return {**kept, "state": digest.READY}

    @staticmethod
    def _as_read(findings: list) -> str:
        """The findings as a section is given them: a thing at a time, as far as FINDINGS_CHARS."""
        lines, used = [], 0
        for finding in findings:
            line = f"- {finding['says']}" + (f" ({finding['file']})" if finding.get("file") else "")
            if used + len(line) > FINDINGS_CHARS:
                break
            lines.append(line)
            used += len(line) + 1
        return "\n".join(lines) or "- (nothing was found)"


class Digester:
    """Begins a summary when one is due, and writes it on a thread of its own, giving way."""

    def __init__(self, ask: Callable[..., str], data_dir: Optional[Path] = None,
                 loaded: Callable[[], bool] = lambda: True, reading: Callable[[], bool] = lambda: False,
                 settings=None, documents: Optional[Callable] = None,
                 clock: Callable[[], float] = time.monotonic, now: Callable[[], datetime] = datetime.now,
                 ends: Callable[[], bool] = lambda: False, after: Optional[Callable[[], None]] = None,
                 listens: bool = True) -> None:
        self._ask = ask
        self._data_dir = Path(data_dir) if data_dir else None
        self._loaded = loaded
        self._reading = reading             # the reader reads a document through, or has one waiting
        self._settings = settings or state
        self._documents_of = documents      # data folder -> ingest.api.Documents
        self._clock, self._now, self._ends, self._after = clock, now, ends, after
        self.writing: Optional[str] = None
        self._removed: set = set()
        self._told_asks_for: Optional[list] = None
        self._heard = self._speaking = self._answering = self._at_the_lock = False
        self._locked = False
        self._somebody_at = clock()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._listening = False
        if listens:
            self.listen()

    def listen(self) -> None:
        """Hear the bus: who else is at her, the lock, and what is asked of the summaries. The app's own
        does from its start and not from being imported, so a process that only imports this module
        (a test, a tool) has nothing written to its data folder by what is said on its bus."""
        if self._listening:
            return
        self._listening = True
        bus.on("listener.state", lambda state="", **_kw: self._somebody(heard=state != "waiting"))
        bus.on("tts.started", lambda **_kw: self._somebody(speaking=True))
        bus.on("tts.finished", lambda **_kw: self._somebody(speaking=False))
        bus.on("llm.started", lambda **_kw: self._somebody(answering=True))
        bus.on("llm.finished", lambda **_kw: self._somebody(answering=False))
        bus.on("lock.state", self._on_lock)
        bus.on("lock.opened", lambda **_kw: self._on_lock(locked=False))
        bus.on("digest.now", lambda folder="", **_kw: self._store().want(folder=folder or ""))
        bus.on("digest.not_now", lambda **_kw: self._store().not_now(self._documents_now()))
        bus.on("digest.said", lambda id="", **_kw: self._store().said(id))
        bus.on("digest.asked", lambda **_kw: self._store().asked_aloud(self._documents_now()))
        bus.on("digest.remove", lambda id="", **_kw: self._removed.add(id))

    # ----- Who else is at it -----

    def _somebody(self, heard=None, speaking=None, answering=None) -> None:
        if heard is not None:
            self._heard = heard
        if speaking is not None:
            self._speaking = speaking
        if answering is not None:
            self._answering = answering
        self._somebody_at = self._clock()

    def _on_lock(self, locked: bool = False, asked: bool = False, **_kw) -> None:
        self._locked = bool(locked)
        was = self._at_the_lock
        self._at_the_lock = bool(locked and asked)
        if self._at_the_lock or was:
            self._somebody_at = self._clock()

    def _busy(self) -> bool:
        if self._heard or self._speaking or self._answering or self._at_the_lock:
            self._somebody_at = self._clock()
            return True
        return False

    def _over(self) -> bool:
        return self._stop.is_set() or self._ends()

    def _gives_way(self) -> bool:
        return self._over() or self._busy() or (self.writing in self._removed)

    # ----- Started and stopped -----

    def _folder(self) -> Path:
        return self._data_dir or Path(config.DATA_DIR)

    def _store(self) -> digest.Digests:
        return digest.Digests(digest.folder(self._folder()))

    def _documents_now(self) -> list:
        return digest.documents_in(self._folder() / "input")

    @property
    def _asked_now(self) -> bool:
        """He asked for one (the page, or a spoken yes), and it is not begun: kept in the store, so a
        start of the app in between does not lose it."""
        return self._store().wanted()

    def _he_asked_for_this(self) -> bool:
        """He asked for one now: it is not begun yet, or it was begun and cut short, and is to go on.
        `wanted.json` is taken away when the writing begins, so a summary cut short keeps that he asked
        (`asked_now` on it). Without that, one asked for now with the overnight switch off never went on
        after it had given way."""
        if self._asked_now:
            return True
        cut = self._store().writing()
        return bool(cut and cut.get("asked_now"))

    def start(self) -> None:
        self.listen()
        unopened = self._store().unopened()
        if unopened:
            bus.emit("digest.ready", id=unopened)       # the face's light, after a start
        if self._thread is None:
            self._stop.clear()
            self._thread = threading.Thread(target=self._watch, daemon=True, name="digest")
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _watch(self) -> None:
        while not (self._stop.wait(LOOKS_EVERY_S) or self._ends()):
            try:
                self.look()
            except Exception as error:      # tried again at the next look
                print(f"[digest] The summary report could not be looked at: {type(error).__name__}")

    # ----- When -----

    def _documents(self):
        if self._documents_of is not None:
            return self._documents_of(self._folder())
        from ingest import api
        return api.Documents(self._folder())

    def due(self) -> str:
        """Why no summary is begun now, or "" when one is."""
        settings = self._settings
        if not self._loaded():
            return "the model is not loaded"
        asked_now = self._he_asked_for_this()
        if self._locked and self._store().writing() is None:
            return "she is locked"
        if not asked_now:
            if not settings.get("digest_on", False):
                return "it is switched off"
            hour = self._now().hour
            if not digest.in_hours(hour, settings.get("digest_from", digest.FROM_HOUR), settings.get("digest_to", digest.TO_HOUR)):
                return "it is not in his hours"
        if self._busy() or self._clock() - self._somebody_at < (SETTLES_S if asked_now else QUIET_S):
            return "somebody spoke to her a while ago"
        if self._reading():
            return "a document is being read through"
        return ""

    def look(self) -> Optional[str]:
        """Begin, or go on with, a summary if one is due; returns the id of the one written."""
        why_not = self.due()
        if why_not:
            return None
        store = self._store()
        documents = self._documents()
        if not documents.settled():
            return None
        asked_now = self._he_asked_for_this()
        cut_short = store.writing()
        # Resume a cut-short summary when he has not asked for a new one since (`wanted.json`) and the
        # documents are as they were. A summary asked for now keeps `asked_now` on it after `wanted.json`
        # is taken away, so that one is resumed too. A folder's report is compared with that folder's
        # documents; the overnight one, and "asks", with every document.
        resume = False
        if cut_short and not self._asked_now:
            folder = cut_short.get("folder") or ""
            now_documents = digest.documents_in(self._folder() / "input", folder)
            if not digest.changed_since(cut_short, now_documents):
                id = cut_short["id"]
                resume = True
                if cut_short.get("state") == digest.STOPPED:
                    store.update(id, state=digest.WRITING)
                    print(f"[digest] The summary report {id} goes on, at {int(cut_short.get('done') or 0)}%")
            else:
                store.update(cut_short["id"], state=digest.FAILED, why="the documents changed while it was written")
                cut_short = None
        if not resume:
            if cut_short:
                store.update(cut_short["id"], state=digest.FAILED, why="the documents changed while it was written")
            folder = store.wanted_folder() if asked_now else ""
            now_documents = digest.documents_in(self._folder() / "input", folder)
            if not now_documents:
                store.unwant()
                return None
            if store.last_made_of() is not None and not asked_now:
                of_all = digest.documents_in(self._folder() / "input")
                if store.asks(of_all):
                    if self._told_asks_for != of_all:
                        self._told_asks_for = of_all
                        bus.emit("digest.asks")
                        print("[digest] The documents changed since the last summary report: he is to be asked")
                return None
            id = store.begin(now_documents, self._now(), folder=folder)
            bus.emit("digest.begin", id=id)
            print(f"[digest] A summary report of {len(now_documents)} document(s) is begun: {id}")
        if asked_now:
            store.update(id, asked_now=True)
        store.unwant()
        return self._write(store, id, documents)

    def _write(self, store: digest.Digests, id: str, documents) -> Optional[str]:
        self.writing = id
        began, at_work = self._clock(), 0.0
        try:
            kept = store.one(id) or {}

            def said(step: str, done: int) -> None:
                store.update(id, step=step, done=done)
                bus.emit("digest.progress", id=id, done=done, step=step)

            def asked(system: str, user: str, tokens: int) -> Optional[str]:
                nonlocal at_work
                while True:
                    while self._gives_way() or self._clock() - self._somebody_at < SETTLES_S:
                        if self._over() or id in self._removed or not self._in_hours_or_asked(kept):
                            return None
                        if self._stop.wait(GIVES_WAY_LOOKS_EVERY_S):
                            return None
                    at = self._clock()
                    cut = []

                    def until() -> bool:
                        if self._gives_way():
                            cut.append(True)
                        return bool(cut)

                    answer = self._ask(system, user, max_tokens=tokens, temperature=THINKS_TEMPERATURE if THINKS_TOKENS else 0.0,
                                       again=False, until=until, thinking=THINKS_TOKENS)
                    if cut or self._gives_way():
                        continue
                    at_work += self._clock() - at
                    return answer

            writer = Writer(asked, documents, self._folder(), said)
            result = writer.write({key: value for key, value in kept.items() if key != "id"})
            if id in self._removed:
                return None
            if result is None:
                so_far = {key: value for key, value in writer.kept.items() if key not in ("id", "state")}
                store.update(id, **so_far, state=digest.STOPPED,
                             took_s=round(float(kept.get("took_s") or 0) + self._clock() - began, 1))
                print(f"[digest] The summary report {id} gives way; it goes on when it may")
                bus.emit("digest.end", id=id, state=digest.STOPPED)
                return None
            took = round(self._clock() - began, 1)
            result.update(made=self._now().isoformat(timespec="minutes"), took_s=round(float(kept.get("took_s") or 0) + took, 1),
                          at_work_s=round(at_work, 1), title=f"What your documents say, {self._now():%-d %B}")
            result.pop("id", None)
            store.update(id, **result)
            if result["state"] == digest.READY:
                print(f"[digest] The summary report {id} is ready: {len(result.get('findings') or [])} finding(s), "
                      f"{result.get('left_out', 0)} sentence(s) left out for a figure, in {took:.0f} s")
                bus.emit("digest.ready", id=id)
            else:
                print(f"[digest] The summary report {id} could not be finished: {result.get('why')}")
            bus.emit("digest.end", id=id, state=result["state"])
            return id
        finally:
            self.writing = None
            if self._after is not None:
                self._after()

    def _in_hours_or_asked(self, kept: dict) -> bool:
        """Whether it may go on: he asked for it now, or it is on and in his hours."""
        if kept.get("asked_now"):
            return True
        return bool(self._settings.get("digest_on", False)) and digest.in_hours(
            self._now().hour, self._settings.get("digest_from", digest.FROM_HOUR), self._settings.get("digest_to", digest.TO_HOUR))


def _engine():
    from llm.engine import llm_engine
    return llm_engine


def _reading() -> bool:
    from llm.reads import reader
    return bool(reader.reading or reader.waiting())


# The app's own: started with the app (aura.py).
digester = Digester(lambda *asked, **how: _engine().chat_direct(*asked, **how),
                    loaded=lambda: _engine().loaded, reading=_reading,
                    after=lambda: _engine().instructions_again(),
                    ends=lambda: state.shutdown_requested, listens=False)
