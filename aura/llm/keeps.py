"""
llm.keeps -- When a conversation has ended, she keeps what the user told her of himself.

The user, 15 December: she keeps by herself from the first day, not only at
"Remember that ...". So what he said in a conversation waits here, in
memory and nowhere else, until the conversation has ended: KEPT_AFTER_S
with nothing more said, or she is put to sleep, shut down or restarted.
Then the model (the 4B the answers come from) is asked, at rest:

1. Which of his sentences state a lasting thing of his own life (PICKS).
   It is shown his sentences only, never what she said, and it answers
   with their numbers: it cannot keep what was not said, and what it picks
   is kept only if it speaks of him or to her by its words
   (SPEAKS_OF_HIM_OR_TO_HER, below). Of 94 things said
   in 30 made-up conversations, 25 of the 27 that were to be kept were,
   and none of the 67 that were not (tools/simulate/told, the Mac, 15
   December; 21 before what he adds to a thing was kept by its words).
   What he adds to one of them, speaking of the same person ("His number
   is 555 0177.") or going on ("So don't wake me before noon."), is kept
   too, by its words (below): the model often leaves the second of two.
2. For each one picked: the same in the third person, which section it
   belongs in (llm/told.py), whether it is a limit, three questions he
   might ask that it answers, whose words a question finds it by, and
   whether it will still be so next month (FILES): what will not is not
   kept after all. Picked among two other things said, "I don't care what
   you think. I'm doing it anyway." was kept as a limit, and "Is my car
   insurance too expensive?" was then answered "You're making the
   decision anyway, and that's what matters." His own words are kept beside the line, and a line that
   is not his sentence turned round (it speaks as him, or has lost a name
   or a number) is not used: the model is then given his words as his
   words.
3. For a limit: what it rules out, in single words (RULES_OUT), by which
   what he says later finds it.

Nothing is kept of a conversation that is still going on when the power
goes. Nothing of what was said or kept is written to the log: only how
many, and into which sections.

Zero Qt imports.
"""

from __future__ import annotations

import re
import threading
import time
from typing import Callable, Optional

from llm import told as told_of
from llm.words import words_of
from llm.told import SECTIONS, OTHER, Told

# How long after the last thing said the conversation counts as over, for
# the keeping. The client forgets a conversation's turns after five minutes;
# what was said is kept sooner, so that it is there when he asks.
KEPT_AFTER_S = 45.0
LOOKS_EVERY_S = 1.0
# More than this of one conversation is not looked at in one go: the oldest
# are looked at first, and the rest at the next.
AT_ONCE = 20
# What is not looked at at all: a single word, and anything this long.
FEWEST_WORDS = 2
MOST_CHARS = 300

WHAT_LASTS = ("a lasting fact about themselves or their own life: who they are, the people, animals and things in "
              "their life, what they do as a rule, what they like, cannot have or do not eat, and how they want to be "
              "spoken to or treated")
WHAT_DOES_NOT = ("questions, requests for something to be done now, small talk, how they feel or what they are doing "
                 "today, plans that are not settled, wishes, things put as \"if\", statements about the world or about "
                 "something that is not theirs, and what they think of something the assistant just said, in agreement "
                 "or against it")
PICKS = (f"Below is what a person said to their voice assistant in one conversation, one numbered line each. Pick the "
         f"lines in which the person states {WHAT_LASTS}. Do not pick {WHAT_DOES_NOT}. Answer with the numbers of the "
         "lines you pick, separated by commas, or with the word none. Say nothing else.")
FILES = ("Below is something a person said about themselves to their voice assistant. Answer in exactly five lines "
         "and nothing else.\n"
         "Line 1: the same in the third person, about \"the user\": write \"the user\" and \"the user's\", and "
         "\"they\" and \"their\" after that, never \"I\", \"my\", \"we\", \"our\", \"he\" or \"she\" for the person. "
         "Where the person speaks to the assistant (\"you\", \"your\", or an order such as \"call me ...\"), "
         "write \"the assistant\". Keep every fact, name and number exactly, add nothing, and say it once.\n"
         "Line 2: \"section:\" and one of these words: "
         + "; ".join(f"{key} ({holds})" for key, _name, holds in SECTIONS) + ".\n"
         "Line 3: \"limit:\" and yes if it says what the person cannot have, must not do, does not eat or drink, or "
         "does not want done to them, or how the assistant is to speak to them or treat them; otherwise no.\n"
         "Line 4: \"asked:\" and three short questions the person might ask the assistant later that this answers, "
         "each in other words than the sentence and than each other.\n"
         "Line 5: \"lasting:\" and yes if this will still be so next month, whatever today's conversation is about; no "
         "if it is about what is happening or being talked about right now.")
FILED = [
    ("I get up at five on weekdays.",
     "The user gets up at five on weekdays.\nsection: work\nlimit: no\n"
     "asked: What time do I wake up? When does my day start? How early do I rise in the morning?\n"
     "lasting: yes"),
    ("I'm allergic to peanuts.",
     "The user is allergic to peanuts.\nsection: health\nlimit: yes\n"
     "asked: Do I have any allergies? Can I eat nuts? Is there a food I must avoid?\n"
     "lasting: yes"),
    ("My brother lives in Leeds. He has two dogs.",
     "The user's brother lives in Leeds. He has two dogs.\nsection: people\nlimit: no\n"
     "asked: Where is my brother's home? Do I have any siblings? Who in my family keeps pets?\n"
     "lasting: yes"),
    ("Don't ring me before ten.",
     "The user does not want to be rung before ten.\nsection: wishes\nlimit: yes\n"
     "asked: When may you call me? How early can the phone go? What did I ask of you about mornings?\n"
     "lasting: yes"),
    ("Speak slowly, please.",
     "The user wants the assistant to speak slowly.\nsection: wishes\nlimit: yes\n"
     "asked: How should you talk to me? What did I ask about your voice? How fast may you speak?\n"
     "lasting: yes"),
    ("I don't want your advice. I'll go anyway.",
     "The user does not want the assistant's advice. They will go anyway.\nsection: other\nlimit: no\n"
     "asked: Did I ask for advice? Am I going? What did I decide?\n"
     "lasting: no"),
    ("I was born in Lyon.",
     "The user was born in Lyon.\nsection: me\nlimit: no\n"
     "asked: Where am I from? What is my birthplace? Which city is my hometown?\n"
     "lasting: yes"),
]
# For a limit the model is asked one thing more: what it rules out, in single words, the thing itself
# first. What he says later finds the limit by these and by nothing else ("bacon", for a man who eats no
# pork), so that it is given with what touches it and not with every plan (llm/told.py). The 4B wrote
# for "I don't eat pork.": pork, ham, bacon, sausage, pepperoni, salami, pork belly, ribs, ham steak,
# cured meat. Its lists have words that are no thing ("morning", of coffee after two), which NO_THING
# takes out, and two words where one was asked for, which are left out; and for something that rules
# nothing out ("And keep your answers short.") it wrote one of the examples again, which is thrown away.
RULES_OUT = ("Below is something a person told their voice assistant they cannot have, do not do or do not want. Answer "
             "with ten single words, separated by commas, and nothing else: first the word for the thing itself, then "
             "words for particular things that it rules out, which the person might ask for or speak of without "
             "thinking of it. No words for what is still allowed, and no words for times or places.")
RULED_OUT = [
    ("I'm allergic to peanuts.", "peanut, peanuts, groundnut, satay, brittle, praline, nougat, snickers, nuts, nutty"),
    ("Don't ring me before ten.", "ring, call, phone, telephone, wake, alarm, buzz, dial, rouse, ringing"),
    ("I don't drink alcohol.", "alcohol, beer, wine, whisky, vodka, gin, rum, cocktail, champagne, cider"),
    ("I don't fly.", "fly, flight, plane, airline, airport, flying, aeroplane, jet, airfare, boarding"),
]
RULES_OUT_TOKENS = 45
RULED_OUT_AT_MOST = 12
NO_THING = re.compile(r"^(morning|afternoon|evening|night|nighttime|noon|midnight|day|daily|today|tomorrow|tonight|time|"
                      r"week|weekend|hour|early|late|before|after|now|thing|things|something|anything|name)$", re.IGNORECASE)
PICK_TOKENS = 24
FILE_TOKENS = 120

# A sentence that speaks of somebody without naming them ("His number is 555 0177.", "I walk him before
# work.") says whom only with what he said of them before it: it is kept with that, as one thing, when
# that was said just before it or with one thing said between them, and else not at all (the model made
# "She likes horses.", said of a daughter, into "The user likes horses."). "It" is not such a word: "It is
# raining today."
OF_SOMEBODY = re.compile(r"\b(he|him|his|she|her|hers|they|them|their|theirs)\b", re.IGNORECASE)
LEANS_OVER = 2
OF_HIS = re.compile(r"\b(my|our|we)\b", re.IGNORECASE)             # what such a sentence can lean on
# A sentence that goes on from the one before it ("So don't wake me before noon.", "And keep your answers
# short.") is kept when that one is, as a thing of its own.

# A thing is kept only if it speaks of him ("I", "my", "we", "our") or to her ("you", "your"): by
# itself, or with the sentence it was kept with. The Orin NX, 15 December: a quiet recording that
# Whisper wrote as two words nobody had said, a place's name, was picked, filed as where the user
# lives, and listed on the screen under "About me"; on the Mac the 4B kept it three times of three,
# after a question and alone. The model is shown his sentences and never hers, so words that say
# nothing of anybody ("Las Vegas.", "The blue one.") have no meaning it could keep, whatever it makes of
# them. Of the set's 27 things to be kept all that were kept have such a word (tools/simulate/told).
# What it costs: something of his that he says of a thing and not of himself ("The spare key is under
# the flowerpot.") and an order to her with no "me" or "your" in it ("Speak slowly, please.") are not
# kept. None: whatever the model picks is filed, as until 15 December.
SPEAKS_OF_HIM_OR_TO_HER = re.compile(r"\b(i|me|my|mine|myself|we|us|our|ours|ourselves|you|your|yours)\b", re.IGNORECASE)
GOES_ON = re.compile(r"^\W*(and|so|also)\b", re.IGNORECASE)
_SENTENCES = re.compile(r"(?<=[.!?])\s+")
_SPEAKS_AS_HIM = re.compile(r"\b(i|i'm|i've|my|me|mine|we|our|ours)\b", re.IGNORECASE)


def as_things(said: list, picked: set) -> list:
    """The things to keep of what was `said`, each the numbers (from 1) of
    the sentences it is made of: those the model `picked`, and what he
    added to one of them."""
    def asked(number: int) -> bool:
        return said[number - 1].rstrip().endswith("?")

    things: list = []
    for number in range(1, len(said) + 1):
        text = said[number - 1]
        last = max(max(thing) for thing in things) if things else None
        near = last is not None and number - last <= LEANS_OVER
        if number in picked:
            if not OF_SOMEBODY.search(text):
                things.append([number])
            elif near:
                things[-1].append(number)       # of whom the thing kept before it speaks
            else:
                # ... or of whom he spoke just before it, though the model did not pick that
                before = next((earlier for earlier in range(number - 1, max(number - 1 - LEANS_OVER, 0), -1)
                               if not asked(earlier) and OF_HIS.search(said[earlier - 1])), None)
                if before is not None:
                    things.append([before, number])
        elif last is not None and number == last + 1 and not asked(number):
            if OF_SOMEBODY.search(text):
                things[-1].append(number)
            elif GOES_ON.match(text):
                things.append([number])
    return things


def as_filed(said: str, answer: str) -> dict:
    """What the model's five lines say of `said`: the line the model is to
    be given, the section, whether it is a limit, the questions he might
    ask of it, whose words a question finds it by, and whether it lasts
    (what does not is not kept after all). What cannot
    be read of them is left as if it had not been said: his words as his
    words, the last section, no limit, no words."""
    lines = [line.strip() for line in answer.strip().splitlines() if line.strip()]
    # As many sentences as he said, and no more: the model wrote "The user is Mara. The user's name is
    # Mara. They are Mara." of one.
    line = " ".join(_SENTENCES.split(lines[0])[:len(_SENTENCES.split(said.strip()))]) if lines else ""
    kept = {name: "" for name in ("section", "limit", "asked", "lasting")}
    for one in lines[1:]:
        name, _, value = one.partition(":")
        if name.strip().lower() in kept:
            kept[name.strip().lower()] = value.strip()
    if not _is_his(said, line):
        line = f'The user said: "{said.strip()}"'
    section = kept["section"].split()[0].strip(".,;").lower() if kept["section"] else OTHER
    return {"line": line,
            "section": section if section in {key for key, _n, _h in SECTIONS} else OTHER,
            "limit": kept["limit"].lower().startswith("yes"),
            "words": [f"{question.strip()}?" for question in kept["asked"].split("?") if question.strip()][:4],
            "lasting": not kept["lasting"].lower().startswith("no")}


def as_ruled_out(said: str, answer: str) -> list:
    """The single words of the model's list of what the limit `said` rules
    out, or none when the list is one of the examples again: it begins as
    one of them does, with a word that he did not say."""
    words = [word.strip(" .*\"'").lower() for word in answer.replace("\n", ",").split(",")]
    words = list(dict.fromkeys(word for word in words if re.fullmatch(r"[a-z][a-z'-]+", word) and not NO_THING.match(word)))
    if words and any(words[0] == example.split(", ")[0] for _said, example in RULED_OUT) \
            and not set(words_of(words[0])) & set(words_of(said)):
        return []
    return words[:RULED_OUT_AT_MOST]


def _is_his(said: str, line: str) -> bool:
    """Whether `line` is his sentence put in the third person and no more
    than can be told by its words: it speaks of the user and not as him,
    and has every number and every name of his."""
    if not line or "user" not in line.lower() or _SPEAKS_AS_HIM.search(line) or len(line) > 2 * len(said) + 40:
        return False
    low = line.lower()
    numbers = re.findall(r"\d+", said)
    names = [name for name in re.findall(r"(?<![.!?]\s)(?<!^)\b[A-Z][a-z]+", said)]
    return all(number in low for number in numbers) and all(name.lower() in low for name in names)


class Keeper:
    """Holds what the user said until the conversation has ended, and then
    has the model pick and file what is to be kept."""

    def __init__(self, ask: Callable[..., str], told: Optional[Told] = None,
                 busy: Optional[Callable[[], bool]] = None, clock: Callable[[], float] = time.monotonic,
                 after: Optional[Callable[[], None]] = None) -> None:
        """`ask(system, user, max_tokens=..., temperature=..., examples=...,
        again=False, until=...)` is the engine's `chat_direct`. `busy` says whether an
        answer is being worked out or said: nothing is kept meanwhile.
        `after` is called when a keeping has asked the model something and is
        over: the engine then reads its instructions again, once, so the next
        question does not wait for them."""
        self._ask = ask
        self._after = after
        self._told = told if told is not None else told_of.told
        self._busy = busy or (lambda: False)
        self._clock = clock
        self._lock = threading.Lock()
        self._said: list = []                   # what he said in the conversation that is going on
        self._last = 0.0
        self._working = threading.Lock()        # one keeping at a time
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self.kept: list = []                    # the things kept by the last keeping (for the simulation)

    def stop(self) -> None:
        self._stop.set()

    @property
    def looking(self) -> bool:
        """Whether a keeping is going on: it has the model, or is about to ask it something."""
        return self._working.locked()

    def heard(self, text: str) -> None:
        """He said this to her, and it was given to the model to answer."""
        text = " ".join(str(text).split())
        with self._lock:
            self._last = self._clock()          # the conversation goes on, whatever it was
            if not told_of.is_on() or len(text.split()) < FEWEST_WORDS or len(text) > MOST_CHARS:
                return
            self._said.append(text)
            # Something waits to be looked at: a thread looks every second whether the conversation
            # has ended, and is gone when nothing waits.
            if self._thread is None and not self._stop.is_set():
                self._thread = threading.Thread(target=self._watch, daemon=True, name="keeps")
                self._thread.start()

    def forget(self, what: str) -> list:
        """He had her forget `what`: what he said of it in the conversation
        that is going on is not kept when it ends. Returns those sentences."""
        asked = set(words_of(what))
        with self._lock:
            gone = [text for text in self._said if asked and 2 * len(asked & set(words_of(text))) >= len(asked)]
            self._said = [text for text in self._said if text not in gone]
        return gone

    def forget_all(self) -> int:
        """He had her forget everything (the screen's Memory page): what he said in the conversation
        that is going on is not kept when it ends either. How many sentences that was."""
        with self._lock:
            gone, self._said = len(self._said), []
        return gone

    def _watch(self) -> None:
        while not self._stop.wait(LOOKS_EVERY_S):
            with self._lock:
                if not self._said:
                    break
                due = self._clock() - self._last >= KEPT_AFTER_S
            if due and not self._busy():
                self.over()
        with self._lock:
            self._thread = None

    def over(self) -> list:
        """The conversation has ended: keep what is to be kept of it, now.
        Returns the things kept. Whatever goes wrong, nothing is kept and
        nothing is said of it but in the log."""
        with self._working:
            with self._lock:
                said, self._said = self._said[:AT_ONCE], self._said[AT_ONCE:]
            self.kept = []
            if not said or not told_of.is_on():
                return []
            began = time.monotonic()
            try:
                self.kept = self._keep(said)
            except Exception as error:      # the model's answer, the disk: he is not to hear of it mid-conversation
                print(f"[keeps] Nothing was kept of {len(said)} thing(s) said: {type(error).__name__}: {error}")
                return []
            finally:
                if self._after is not None:
                    self._after()
            each = ", ".join(f"{key} {count}" for key, _n, _h in SECTIONS
                             if (count := sum(thing.section == key for thing in self.kept)))
            print(f"[keeps] Of {len(said)} thing(s) said in the conversation, {len(self.kept)} kept"
                  + (f" ({each}; {sum(thing.limit for thing in self.kept)} of them limits)" if self.kept else "")
                  + f", in {time.monotonic() - began:.1f} s")
            return self.kept

    def _keep(self, said: list) -> list:
        fresh = [text for text in dict.fromkeys(said) if not self._told.has(text)]
        if not fresh:
            return []
        numbered = "\n".join(f"{number}. {text}" for number, text in enumerate(fresh, 1))
        answer = self._asked(PICKS, numbered, PICK_TOKENS)
        if answer is None:
            with self._lock:
                self._said = fresh + self._said
            return []
        picked = {int(number) for number in re.findall(r"\d+", answer)} & set(range(1, len(fresh) + 1))
        things = [[fresh[number - 1] for number in numbers] for numbers in as_things(fresh, picked)]
        if SPEAKS_OF_HIM_OR_TO_HER is not None:
            of_him = [sentences for sentences in things if SPEAKS_OF_HIM_OR_TO_HER.search(" ".join(sentences))]
            if len(of_him) < len(things):
                print(f"[keeps] {len(things) - len(of_him)} thing(s) the model picked say nothing of the user or to her "
                      "by their words, and are not kept")
            things = of_him
        kept = []
        for at, sentences in enumerate(things):
            text = " ".join(sentences)
            answer = self._asked(FILES, text, FILE_TOKENS, FILED)
            filed = as_filed(text, answer) if answer is not None else None
            if filed and filed["lasting"] and filed["limit"]:
                answer = self._asked(RULES_OUT, text, RULES_OUT_TOKENS, RULED_OUT)
                filed["also"] = as_ruled_out(text, answer or "")
            if answer is None:
                # A question has come: it has the model, and the rest waits for the next keeping.
                with self._lock:
                    self._said = [text for later in things[at:] for text in later] + self._said
                break
            if not filed.pop("lasting"):
                continue        # picked, and on a second look of the day and not of him
            thing = self._told.add(text, **filed)
            if thing is not None:
                kept.append(thing)
        return kept

    def _asked(self, system: str, user: str, tokens: int, examples=()) -> Optional[str]:
        """The model's answer, or None when a question came before it or
        while it was written: the model is given up as its next token is
        written, and what it wrote till then is not used."""
        if self._busy():
            return None
        answer = self._ask(system, user, max_tokens=tokens, temperature=0.0, again=False, examples=examples,
                           until=self._busy)
        return None if self._busy() else answer
