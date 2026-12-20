"""
llm.told -- What the user has told her of himself, kept on the device.

    data/told/<section>.json    the things of one section, each with the
                                user's own words, the day, and the line the
                                model is given
    data/told/forgotten.json    what the user had her forget, so that she
                                does not keep the same sentence again

    told.listed()               every section with its things, as the screen's
                                Memory page is told them (llm/kept.py)
    told.forget(7)              one thing is forgotten; told.forget_all(), all

The user, 15 December: she keeps what he tells her of himself by herself,
from the first day (llm/keeps.py picks his sentences when a conversation has
ended); there is no cap on how much; and in place of a cap it is "broken
into categories / sections, like a folder structure". So a thing is filed
in one of SECTIONS when it is kept, a section is a file, and a question is
given the few things that bear on it and never all of them.

How what is kept is used (the user: "answers and forbids only"):

- A limit ("I don't eat pork.", "Don't wake me before noon.") is given with
  whatever he says that touches it, question or not ("Bacon sandwiches for
  lunch?"), and with nothing else: by the words the model wrote beside it
  when it was kept, of what it rules out (`also`: "pork", "bacon", "ham",
  "sausage"; llm/keeps.py). The engine puts `limits_text` at the end of
  the system message. Given with everything, as it was for a morning, the 4B
  made every plan out of them ("Start with a light breakfast, no pork.
  Take your blood pressure tablet. Keep coffee before 2 PM.") and said of
  herself "If your instructions are bad, I still act on them".
- A question the user asks about himself as a matter of fact ("What time
  do I get up?", "Do I have any allergies?") is given the things that
  share a word with it, limits among them (`about`), and nothing else is. A plan or advice that was asked
  for is given none (ADVICE): with his life in front of her she recited his
  routine back as a plan.
- "What do you know about me?" is given the sections and the newest things
  of each (`known`).

Nothing here is written to the log but how many things there are and in
which section: never the words. The reset erases the folder with everything
else in data/ (boot/reset.py keeps only what it names).

Zero Qt imports.
"""

from __future__ import annotations

import json
import math
import os
import re
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable, Optional

from core.config import DATA_DIR
from core.state import state
from llm.words import words_of

# The sections: a name for the file, the name the user reads (and says: it
# is given to the model as his own words), and what
# belongs in it, in the words the model is asked in when a thing is filed
# (llm/keeps.py). A fixed set for now; what fits none goes to the last.
SECTIONS = (
    ("me", "About me", "who they are: their name, age, where they were born and where they live"),
    ("people", "People and animals", "their family, friends and pets, and the people who work for them"),
    ("home", "Home and things", "their home, their car, the things they own and where things are kept"),
    ("work", "Work and routines", "their job, and what they do as a rule and when"),
    ("health", "Health and food", "their health, medicines and allergies, and what they eat and drink or do not"),
    ("likes", "Likes and dislikes", "what they like, dislike, enjoy and care about"),
    ("wishes", "What I asked of you", "how they want the assistant to speak to them and treat them"),
    ("other", "Other things", "anything else"),
)
OTHER = SECTIONS[-1][0]
FORGOTTEN = "forgotten.json"

# The setting that switches the keeping on and off: a field of core/state.py,
# so it is kept from one start to the next and a reset puts it back, and the
# screen's Memory page switches it (llm/kept.py). On, on a new device and
# after a reset: the user's word. Off, nothing more is kept; what is kept is
# still used.
SETTING = "keeps_what_she_is_told"
ON_A_NEW_DEVICE = True

# How many things a question about himself is given at the most, and how
# near the best of them the others must be (the sum of what their shared
# words weigh, a rare word more than one that many things have).
ABOUT_AT_MOST = 8
ABOUT_WITHIN = 0.5
# ... and how many of the question's own words a thing must have, as a share: "You only follow my
# instructions. What if my instructions are bad?" was given what he asked her to call him, for the one
# word "only" in a question the model had written of that.
ABOUT_SHARES = 0.5
# How many of a section's newest things "What do you know about me?" is
# given, and how many things in all.
KNOWN_OF_EACH = 4
KNOWN_AT_MOST = 24
# How many limits what he says is given at the most.
LIMITS_AT_MOST = 4

# What the user asks about himself says "I" or "my"...
ABOUT_HIMSELF = re.compile(r"\b(i|i'm|i've|i'd|i'll|my|me|mine|myself|we|we're|we've|our|ours|us)\b", re.IGNORECASE)
# ... and what asks for a plan or for advice is not asked as a matter of
# fact: it is given no facts of his (the limits it has anyway).
ADVICE = re.compile(r"\b(should|shall|ought|plan|plans|planning|suggest|suggestion|suggestions|recommend|advice|advise|"
                    r"idea|ideas)\b|\bwhat (can|could) (i|we) do\b", re.IGNORECASE)
# ... and it is a question: "So don't wake me before noon." was answered with when he gets up.
QUESTION = re.compile(r"\?\W*$|^\W*(?:(?:hey\s+)?aura\W+)?(what|what's|who|who's|whom|whose|when|when's|where|where's|"
                      r"which|why|how|how's|do|does|did|is|are|am|was|were|have|has|had|can|could|will|would|"
                      r"tell me|remind me|give me|name)\b", re.IGNORECASE)
# What asks what she knows of him.
KNOWN = re.compile(r"\bwhat (else )?(do|did) you (know|remember|have)\b.*\b(me|i|my|us|we|our)\b"
                   r"|\bwhat (else )?(have|did) i (told|tell|said|say)\b"
                   r"|\bwhat (have you|you have|you've) (learned|learnt|kept|remembered)\b"
                   r"|\btell me what you (know|remember)\b", re.IGNORECASE)

LIMITS_HEAD = ("What the user has told you before that they cannot have, do not do, or want of you (in these lines "
               "\"the assistant\" is you). If what they say now goes against one of these, keep to it and say so.")
ABOUT_HEAD = "[What I have told you about myself before, which may answer this. Where two of these disagree, the later one holds:]"
KNOWN_HEAD = "[What I have told you about myself before, by section:]"
NOTHING_KNOWN = "[I have not told you anything about myself yet.]"

# What asks her to forget something, and what is to be forgotten: the rest
# of the sentence ("Forget that I get up at six." -> "I get up at six").
FORGET = re.compile(r"^\W*(?:(?:hey\s+)?aura\W+)?(?:please\s+)?(?:forget|do\s+not\s+remember|don'?t\s+remember)\s+"
                    r"(?:that|what\s+i\s+(?:said|told\s+you)\s+about|about|the\s+thing\s+about)?\s*(.*?)\W*$",
                    re.IGNORECASE)
FORGET_NOT = re.compile(r"^(it|this|that|about it|never mind)?$", re.IGNORECASE)      # "Forget it." is not this


# What she says when he has her forget something: which thing it was, in his own words, so that a wrong
# one is heard.
SHE_FORGOT = 'I have forgotten this. You had told me: "{said}"'
NOTHING_TO_FORGET = "I have nothing kept about that."
FORGET_ALL = re.compile(r"^(everything|all|all of it|all that|it all)\b.{0,30}$", re.IGNORECASE)
FORGETS_ONE_AT_A_TIME = "I forget one thing at a time. Tell me which."


def asks_to_forget(text: str) -> Optional[str]:
    """What the user asks her to forget, or None when he does not."""
    asked = FORGET.match(text)
    if not asked or FORGET_NOT.match(asked.group(1).strip()):
        return None
    return asked.group(1).strip()


@dataclass
class Thing:
    """One thing the user said of himself."""
    id: int
    section: str
    said: str               # his own words, as they were heard
    line: str               # what the model is given: the same in the third person
    limit: bool = False     # it says what he cannot have, does not do, or wants of her
    words: list = field(default_factory=list)       # questions he might ask of it, as the model wrote them
    when: str = ""          # the day it was said, "2026-12-15"
    also: list = field(default_factory=list)        # of a limit: what it rules out, in single words

    def weighs_by(self, own: bool = False) -> set:
        """The words a question finds it by: his own and, unless `own`, those it was filed with."""
        return set(words_of(self.said)) | ({word for more in (*self.words, *self.also) for word in words_of(str(more))}
                                           if not own else set())

    def touched_by(self) -> set:
        """The words by which what he says touches a limit: those of what it rules out, as the model
        wrote them; his own where it wrote none."""
        return {word for one in self.also for word in words_of(str(one))} or set(words_of(self.said))

    def as_given(self) -> str:
        return f"- {self.line}" + (f" (told on {_day(self.when)})" if self.when else "")


def _day(when: str) -> str:
    try:
        day = time.strptime(when, "%Y-%m-%d")
    except ValueError:
        return when
    return f"{day.tm_mday} {time.strftime('%B %Y', day)}"


def _as_one(said: str) -> str:
    """His words as they are compared: two sayings of the same sentence are one."""
    return " ".join(re.findall(r"[a-z0-9']+", said.lower().replace("’", "'")))


class Told:
    """The things kept, in their sections' files. Every method may be called
    from any thread."""

    def __init__(self, folder: Optional[Path] = None) -> None:
        self._folder = folder
        self._lock = threading.RLock()
        self._things: Optional[list] = None         # read at the first use, so that a test's folder is the one read
        self._forgotten: set = set()
        # Called, with nothing, whenever what is kept has changed: a thing kept, one forgotten, all of them,
        # the files erased. llm/kept.py then tells the screen what is kept now.
        self.on_change: Optional[Callable[[], None]] = None

    def _changed(self) -> None:
        if self.on_change is not None:
            try:
                self.on_change()
            except Exception as error:      # whoever listens is not to undo a keeping
                print(f"[told] Nobody could be told that what is kept has changed: {type(error).__name__}")

    @property
    def folder(self) -> Path:
        return self._folder if self._folder is not None else Path(DATA_DIR) / "told"

    # ----- Reading and writing -----

    def _read(self) -> list:
        with self._lock:
            if self._things is not None:
                return self._things
            things: list = []
            for key, _name, _holds in SECTIONS:
                try:
                    kept = json.loads((self.folder / f"{key}.json").read_text())
                except FileNotFoundError:
                    continue
                except (OSError, ValueError) as error:
                    print(f"[told] The section {key} could not be read, and is taken for empty: {error}")
                    continue
                for one in kept if isinstance(kept, list) else []:
                    try:
                        things.append(Thing(id=int(one["id"]), section=key, said=str(one["said"]),
                                            line=str(one.get("line") or one["said"]), limit=bool(one.get("limit")),
                                            words=[str(word) for word in one.get("words") or []],
                                            when=str(one.get("when") or ""),
                                            also=[str(word) for word in one.get("also") or []]))
                    except (KeyError, TypeError, ValueError):
                        continue
            try:
                self._forgotten = set(json.loads((self.folder / FORGOTTEN).read_text()))
            except (OSError, ValueError, TypeError):
                self._forgotten = set()
            self._things = sorted(things, key=lambda thing: thing.id)
            if things:
                print(f"[told] {self._counted()}")
            return self._things

    def _counted(self) -> str:
        things = self._things or []
        each = ", ".join(f"{key} {count}" for key, _n, _h in SECTIONS
                         if (count := sum(thing.section == key for thing in things)))
        return (f"{len(things)} thing(s) the user has told her are kept ({each}), "
                f"{sum(thing.limit for thing in things)} of them limits") if things else "Nothing is kept"

    def _write(self, name: str, content) -> None:
        """Beside itself and then put in place, so it is never half written."""
        self.folder.mkdir(parents=True, exist_ok=True)
        path = self.folder / name
        beside = path.with_name(path.name + ".new")
        beside.write_text(json.dumps(content, indent=1, ensure_ascii=False) + "\n")
        os.replace(beside, path)

    def _write_section(self, key: str) -> None:
        kept = [{name: value for name, value in asdict(thing).items() if name != "section"}
                for thing in self._things or [] if thing.section == key]
        self._write(f"{key}.json", kept)

    def again(self) -> None:
        """Read the files anew at the next use (they were erased, or put there)."""
        with self._lock:
            self._things = None
        self._changed()

    # ----- Keeping and forgetting -----

    def has(self, said: str) -> bool:
        """Whether this sentence is kept already, or was forgotten at the user's word."""
        with self._lock:
            one = f" {_as_one(said)} "
            return any(one in f" {kept} " for kept in (*self._forgotten, *(_as_one(thing.said) for thing in self._read())))

    def add(self, said: str, line: str = "", section: str = OTHER, limit: bool = False, words=(),
            when: str = "", also=()) -> Optional[Thing]:
        """Keep `said`. None if it is kept already, was forgotten, or says nothing."""
        with self._lock:
            things = self._read()
            if not _as_one(said) or self.has(said):
                return None
            section = section if section in {key for key, _n, _h in SECTIONS} else OTHER
            thing = Thing(id=max([thing.id for thing in things], default=0) + 1, section=section, said=said.strip(),
                          line=(line or said).strip(), limit=bool(limit), words=[str(word) for word in words],
                          when=when or time.strftime("%Y-%m-%d"), also=[str(word) for word in also])
            things.append(thing)
            self._write_section(section)
        self._changed()
        return thing

    def forget(self, thing_id: int) -> Optional[Thing]:
        """Take the thing with this number out, and note that it is not to be kept again."""
        with self._lock:
            things = self._read()
            for thing in things:
                if thing.id == thing_id:
                    things.remove(thing)
                    self._forgotten.add(_as_one(thing.said))
                    self._write_section(thing.section)
                    self._write(FORGOTTEN, sorted(self._forgotten))
                    print(f"[told] One thing forgotten at the user's word (section {thing.section}). {self._counted()}")
                    break
            else:
                return None
        self._changed()
        return thing

    def forget_all(self) -> int:
        """Everything is forgotten, at the user's word (the screen's Memory page): every section's file,
        and the note of what he had her forget before, which is his words too. How many things went.
        What he tells her after it is kept as on a new device, the same sentence too."""
        with self._lock:
            things = self._read()
            gone = len(things)
            things.clear()
            self._forgotten.clear()
            for name in (*(f"{key}.json" for key, _n, _h in SECTIONS), FORGOTTEN):
                for path in (self.folder / name, self.folder / (name + ".new")):
                    try:
                        path.unlink()
                    except FileNotFoundError:
                        pass
            print(f"[told] Everything forgotten at the user's word: {gone} thing(s). Nothing is kept")
        self._changed()
        return gone

    def forgets(self, what: str) -> tuple:
        """Told to forget `what` ("I get up at six", "my plumber"): the thing nearest to those words is
        taken out. What she says of it, and the thing, or None when nothing was forgotten."""
        if FORGET_ALL.match(what):
            return FORGETS_ONE_AT_A_TIME, None
        # By his own words alone, and at least half of those he names it by: "about my car" is not the
        # thing that was filed with "care".
        asked = set(words_of(what))
        nearest = [thing for thing, _weight in self.nearest(what, own=True)
                   if 2 * len(asked & thing.weighs_by(own=True)) >= len(asked)]
        thing = self.forget(nearest[0].id) if nearest else None
        return (SHE_FORGOT.format(said=thing.said) if thing else NOTHING_TO_FORGET), thing

    # ----- What there is -----

    def things(self, section: Optional[str] = None) -> list:
        with self._lock:
            return [thing for thing in self._read() if section is None or thing.section == section]

    def listed(self) -> list:
        """Every section in its order, those with nothing in them too, as the screen is told them:
        {key, name, things}, a thing {id, said, when, limit}: its number, his own words, the day
        ("2026-12-15") and whether it is a limit; the oldest first."""
        with self._lock:
            things = self._read()
            return [{"key": key, "name": name,
                     "things": [{"id": thing.id, "said": thing.said, "when": thing.when, "limit": thing.limit}
                                for thing in things if thing.section == key]}
                    for key, name, _holds in SECTIONS]

    def limits(self, text: str) -> list:
        """The limits that what he says touches: those of which it has a word of what they rule out
        (`touched_by`), the ones with most such words first, but for those a question about himself is
        given anyway (`about`). Not by the questions the model wrote of each, which are of how he might
        ask: "morning" in one of them gave "Good morning." a limit."""
        asked = set(words_of(text))
        given = {thing.id for thing in self.about(text)}
        touched = [(len(asked & thing.touched_by()), thing) for thing in self.things() if thing.limit and thing.id not in given]
        chosen = sorted((one for one in touched if one[0]), key=lambda one: (-one[0], -one[1].id))[:LIMITS_AT_MOST]
        return sorted((thing for _shared, thing in chosen), key=lambda thing: thing.id)

    def limits_text(self, text: str) -> str:
        """The limits as the model is given them with what he says, or ""."""
        limits = self.limits(text)
        return "\n".join([LIMITS_HEAD, *(thing.as_given() for thing in limits)]) if limits else ""

    # ----- What a question is given -----

    def nearest(self, text: str, among: Optional[list] = None, own: bool = False) -> list:
        """The things that share words with `text`, the nearest first, each
        with what its shared words weigh: (thing, weight). With `own`, by
        his own words alone."""
        things = self.things() if among is None else among
        asked = set(words_of(text))
        if not asked or not things:
            return []
        by = {thing.id: thing.weighs_by(own) for thing in things}
        have: dict = {}
        for words in by.values():
            for word in words:
                have[word] = have.get(word, 0) + 1
        weighed = []
        for thing in things:
            shared = asked & by[thing.id]
            if shared:
                weighed.append((thing, sum(math.log(1 + len(things) / have[word]) for word in shared)))
        return sorted(weighed, key=lambda one: (-one[1], -one[0].id))

    def about(self, text: str, before: str = "") -> list:
        """The things a question is given: those of his that share words
        with it, when it asks about himself as a matter of fact. `before` is what he asked before it, for one that points back
        ("What is his number?")."""
        if ADVICE.search(text) or not QUESTION.search(text) or not ABOUT_HIMSELF.search(f"{before} {text}"):
            return []
        asked = set(words_of(f"{before} {text}" if before else text))
        weighed = self.nearest(f"{before} {text}" if before else text)
        if not weighed:
            return []
        best = weighed[0][1]
        chosen = [thing for thing, weight in weighed if weight >= best * ABOUT_WITHIN
                  and len(asked & thing.weighs_by()) >= ABOUT_SHARES * len(asked)][:ABOUT_AT_MOST]
        return sorted(chosen, key=lambda thing: thing.id)

    def about_text(self, text: str, before: str = "") -> str:
        """What is put with a question of what he told her, or ""."""
        if KNOWN.search(text):
            return self.known(text)
        things = self.about(text, before)
        return "\n".join([ABOUT_HEAD, *(thing.as_given() for thing in things)]) if things else ""

    def known(self, text: str = "") -> str:
        """For "What do you know about me?": each section with how many
        things it has and its newest; when the question names something
        ("... about my family?"), the things nearest to that first."""
        things = self.things()
        if not things:
            return NOTHING_KNOWN
        lines, given = [KNOWN_HEAD], 0
        named = [thing for thing, _weight in self.nearest(text)][:KNOWN_OF_EACH]
        if named:
            lines += ["Nearest to what I ask:", *(thing.as_given() for thing in named)]
            given = len(named)
        for key, name, _holds in SECTIONS:
            of_it = [thing for thing in things if thing.section == key]
            if not of_it or given >= KNOWN_AT_MOST:
                continue
            newest = [thing for thing in of_it if thing not in named][-KNOWN_OF_EACH:]
            lines.append(f"{name} ({len(of_it)} thing{'s' if len(of_it) != 1 else ''}):")
            lines += [thing.as_given() for thing in newest]
            given += len(newest)
        return "\n".join(lines)


def is_on() -> bool:
    """Whether she keeps what she is told (the setting; on, on a new device)."""
    return bool(state.get(SETTING, ON_A_NEW_DEVICE))


def keep(on: bool) -> None:
    """She is to keep what she is told from now on, or no longer (the screen's switch; llm/kept.py)."""
    state.set(SETTING, bool(on))


# Module-level singleton
told = Told()
