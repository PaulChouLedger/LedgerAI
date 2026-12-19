"""
ingest.words -- A question's words, and a passage's, as the search by words is given them.

The search by words is SQLite's (FTS5): it holds a word to its stem, so
"policies" finds "policy" and "agreed" finds "agree", and counts a word for
more the fewer sentences have it. What it is not told by itself is here:

- which words say something: "the", "who" and "is" are in every sentence.
  A question is not looked up by them, and a sentence is not as long as it
  is with them;
- a name written as one word is looked up by its parts too ("NorthGate" is
  found for "North Gate"), and two words of the question also as one;
- a question's verb also finds the one who does it, and the other way:
  "Who founded it?" is asked of a document that says "Founder" of somebody.

Nothing here knows a document: there is no list of names in it.
"""

from __future__ import annotations

import re

from ingest import chunk, config
from ingest.records import Cut, Indexed

# Words that say nothing of what a question is about.
COMMON = frozenset("""a an and are as at be been but by can could did do does for from had has have he her his how i if in
into is it its me my of on or our she so than that the their them then there these they this to us was we were what when
where which who whom whose why will with would you your about tell know any all each one""".split())

_WORD = re.compile(r"[^\W_]+")
# The parts of a name written as one word: "NorthGate" is "North" and "Gate", "ERC20" is "ERC" and
# "20". Told by the word's shape: A for a capital, 0 for a digit, a for any other letter.
_PART = re.compile(r"A+(?!a)|A?a+|0+")
_VERB_ENDINGS = ("ing", "ed", "es", "s", "e")


def asked(question: str) -> list[str]:
    """The words of `question` that it is looked up by, each once, in its order; a name written
    as one word is followed by its parts."""
    found: list[str] = []
    for word in _WORD.findall(question):
        its = _parts_of(word)
        for one in [word, *its] if len(its) > 1 else [word]:
            one = one.lower()
            if one not in COMMON and (len(one) > 1 or one.isdigit()) and one not in found:
                found.append(one)
    return found


def as_one(words: list[str]) -> list[str]:
    """Each two words that follow one another, as one: a name said as two words ("north gate")
    is looked up as it may be written ("northgate")."""
    return [first + second for first, second in zip(words, words[1:])]


def doers(word: str) -> list[str]:
    """The one who does it for what is done, and what is done for the one who does it, as words
    the search can take to their stems: "founder" for "founded", "founded" for "founder",
    "adviser" and "advisor" for "advise". Some of what this gives is no word, and finds nothing."""
    if word.endswith(("ers", "ors")):
        word = word[:-1]                        # "founders" as "founder"
    if word.endswith(("er", "or")):
        return [word[:-2] + "ed"] if len(word) - 2 >= config.DOER_FROM_LETTERS else []
    base = next((word[:-len(ending)] for ending in _VERB_ENDINGS
                 if word.endswith(ending) and len(word) - len(ending) >= config.DOER_FROM_LETTERS), word)
    return [base + "er", base + "or"] if len(base) >= config.DOER_FROM_LETTERS else []


def _parts_of(word: str) -> list[str]:
    """The parts `word` is written in; the word itself when it is written in one."""
    shape = "".join("A" if letter.isupper() else "0" if letter.isdigit() else "a" for letter in word)
    return [word[part.start():part.end()] for part in _PART.finditer(shape)]


def match(words: list[str]) -> str:
    """`words` as the full-text search reads them: a sentence that has any of them fits."""
    return " OR ".join(f'"{word}"' for word in words if _WORD.fullmatch(word))


def parts(text: str) -> str:
    """The parts of the names in `text` that are written as one word, to be looked up by beside
    the text itself; "" when it has none."""
    found: list[str] = []
    for word in _WORD.findall(text):
        its = _parts_of(word)
        if len(its) > 1:
            found += [part for part in its if len(part) > 1 or part.isdigit()]
    return " ".join(found)


def _with_parts(text: str) -> str:
    more = parts(text)
    return f"{text} {more}" if more else text


def indexed(cut: Cut) -> Indexed:
    """What the passage `cut` is looked up by: its heading and each of its sentences by the words
    in them that say something, and its text whole, each with the parts of its names. A later
    piece of a long paragraph begins with the paragraph's first sentence again, cut short and
    ending in "...": that one is another passage's sentence, and is not looked up here."""
    sentences = [said for line in cut.text.split("\n") for said in chunk.sentences(line)
                 if said and not said.endswith("...")]
    return Indexed(_what_it_says(cut.heading), _with_parts(cut.text),
                   tuple(one for one in map(_what_it_says, sentences) if one))


def _what_it_says(said: str) -> str:
    """The words of the sentence `said` that say something, and the parts of its names. The
    search counts a sentence that has a question's word for less the longer the sentence is,
    and a sentence is as long as what it says: with "the" and "is" counted, a line of a
    conversation ("Mara: Is that the one we saw?") was a long sentence and one of a table a
    short one, and of a hundred lines that have a word a dozen fitted nearly as well as the
    best where two had."""
    return " ".join(word for word in _WORD.findall(_with_parts(said))
                    if word.lower() not in COMMON and (len(word) > 1 or word.isdigit()))
