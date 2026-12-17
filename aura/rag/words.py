"""
rag.words -- Finds the passages that have the question's own words in one sentence.

    words = Words(index.passages)
    words.scores("Who are the co-founders?")     # for each passage, how well its best sentence has them

The embedding model (rag/index.py) scores a passage by what all of it is
about. In one long document about one thing that tells little: of a paper's
21 passages about its founders and advisors, sixteen scored 0.72 to 0.78 for
"Who are the co-founders of Ledger AI?", and the one that says of a third
man, in a sentence of his biography, that he is one was the 22nd of the paper's
131 (the film of 14 December: she named two of the four and said of the
third that he was not listed as one). By the question's words that passage is
the second.

So a passage is also scored by its sentences: each against the question's
words (BM25), and the passage by its best one, and by the heading it stands
under, whose score is added to that sentence's: what a sentence says of
somebody and what the heading says they all are count together. What is
looked up is a word in small letters, without the endings of a plural or a
verb; a name written as one word is looked up by its parts too ("LedgerAI"
is found for "Ledger AI"), and two words of the question also as one. Words
that every sentence has ("the", "who", "is") are left out.

A question's verb also finds the one who does it, and the other way, for
half as much (DOER_COUNTS): "Who founded it?" and "Who co-founded it?" are
asked of a document that says "Co-Founder" of each of them and "founded"
only of a company one of them had before. Only the question's words are
looked up so; the sentences are kept by the words they have.

No model and nothing but the standard library and numpy. rag/search.py keeps
one of these beside the index and makes it again when the index changes.
"""

from __future__ import annotations

import math
import re

import numpy as np

from rag.documents import sentences

# How much a word that is in a sentence several times counts for more (K1), and how much a long sentence
# counts for less (B). The usual values.
K1 = 1.2
B = 0.75

_COMMON = frozenset("""a an and are as at be been but by can could did do does for from had has have he her his how i if in
into is it its me my of on or our she so than that the their them then there these they this to us was we were what when
where which who whom whose why will with would you your about tell know any all each one""".split())

_WORD = re.compile(r"[A-Za-z0-9$]+")
# The parts of a name written as one word: "LedgerAI" is "Ledger" and "AI", "ERC20" is "ERC" and "20"
_PART = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+|\$")
_ENDINGS = (("ies", "y"), ("sses", "ss"), ("ing", ""), ("ed", ""), ("es", ""), ("s", ""))

# A word is looked up without its last "e" as well as without its ending, so that "agree" finds
# "agreed" and "include" finds "including" (since 14 December: "What did I agree to do?" had no word
# in common with the minutes that say what "was agreed"). False: as before.
FINAL_E_OFF = True

# How much a word of a sentence counts when the question has it as the one who does it, or as what is
# done ("founder" for "founded"), where a word the question has itself counts 1. 0: not looked up so.
DOER_COUNTS = 0.5
DOER_FROM_LETTERS = 4       # "found" and longer; "use" and "user", "own" and "owner" are not tried


def _as_done(word: str) -> list[str]:
    """The one who does it for what is done, and what is done for the one who does it, as the words
    are kept here (without a verb's ending): "founder" for "found", "found" for "founder", "advisor"
    and "adviser" for "advis", "drive" and "driv" for "driver"."""
    for ending in ("er", "or"):
        if word.endswith(ending) and len(word) - len(ending) >= DOER_FROM_LETTERS:
            return [word[:-2], word[:-1]] if ending == "er" else [word[:-2]]
    return [word + "er", word + "or", word + "r"] if len(word) >= DOER_FROM_LETTERS else []


def _without_its_ending(word: str) -> str:
    """ "founders" and "founder", "policies" and "policy", "agreed" and "agree" are one word to look
    up by."""
    for ending, instead in _ENDINGS:
        if word.endswith(ending) and len(word) - len(ending) >= 3 and not (ending == "s" and word.endswith("ss")):
            return word[:len(word) - len(ending)] + instead
    return word[:-1] if FINAL_E_OFF and word.endswith("e") and len(word) > 3 else word


def words_of(text: str) -> list[str]:
    """The words of `text` that a sentence is looked up by."""
    found = []
    for word in _WORD.findall(text):
        parts = _PART.findall(word)
        for one in ({word.lower(), *(part.lower() for part in parts)} if len(parts) > 1 else {word.lower()}):
            if one not in _COMMON and (len(one) > 1 or one.isdigit()):
                one = _without_its_ending(one)
                if one not in _COMMON:              # "whats" is "what"
                    found.append(one)
    return found


class Words:
    """The sentences of the passages, by their words."""

    def __init__(self, passages: list) -> None:
        """`passages` are the index's: {"heading", "text", ...} each."""
        self._passages = len(passages)
        self._of: list[int] = []                    # the passage each sentence is of
        heading: list[bool] = []                    # whether the sentence is its passage's heading
        lengths: list[int] = []
        self._having: dict[str, dict[int, int]] = {}    # word -> {sentence: how often it has it}
        for number, passage in enumerate(passages):
            for place, said in enumerate(self._sentences(passage)):
                found = words_of(said)
                if not found:
                    continue
                sentence = len(self._of)
                self._of.append(number)
                heading.append(place == 0 and bool(passage.get("heading")))
                lengths.append(len(found))
                for word in found:
                    having = self._having.setdefault(word, {})
                    having[sentence] = having.get(sentence, 0) + 1
        self._lengths = np.asarray(lengths, dtype=np.float32)
        self._mean = float(self._lengths.mean()) if lengths else 1.0
        self._owner = np.asarray(self._of, dtype=np.int64)
        self._heading = np.asarray(heading, dtype=bool)

    @staticmethod
    def _sentences(passage: dict) -> list[str]:
        """The heading, and every sentence of the text. A later piece of a long paragraph begins with the
        paragraph's first sentence again, cut short and ending in "...": that one is another passage's."""
        found = [passage["heading"]] if passage.get("heading") else []
        for line in passage["text"].split("\n"):
            found += [said for said in sentences(line) if said and not said.endswith("...")]
        return found

    def share(self, question: str) -> np.ndarray:
        """For each passage, how much of what `question` is asked with the passage has, heading and
        text together: the question's words it has, each counted by how rare it is among the
        passages, as a share of all the question's words counted so. A word no passage has is the
        rarest there can be, so "capital" alone is little of "What is the capital of Australia?" in
        a paper about money. The one who does it counts for what is done, and the other way."""
        share = np.zeros(self._passages, dtype=np.float32)
        asked = set(words_of(question))
        if not asked or not len(self._of):
            return share
        whole = 0.0
        for word in asked:
            having: set = set()
            for way in (word, *_as_done(word)):
                having.update(self._owner[list(self._having.get(way, ()))].tolist())
            rare = math.log(1 + (self._passages - len(having) + 0.5) / (len(having) + 0.5))
            whole += rare
            share[list(having)] += rare
        return share / whole if whole else share

    def rare_together(self, question: str, in_at_most: float, least: int) -> int:
        """How many of the rare words of `question` one passage has, at the most: a word is rare when
        `in_at_most` of the passages or fewer have it (a share of them; and `least` passages always
        count as few). "How much is the television licence?" has "television" and "licence" in one
        passage of a household's 250 and in a handful of them each: it is asked about that passage,
        whatever the embedding model makes of it. "How many days are in a year?" has no word that
        few passages have. The one who does it counts for what is done, as in `share`."""
        asked = set(words_of(question))
        if not asked or not len(self._of):
            return 0
        few = max(least, int(in_at_most * self._passages))
        has = np.zeros(self._passages, dtype=np.int32)
        for word in asked:
            having: set = set()
            for way in (word, *_as_done(word)):
                having.update(self._owner[list(self._having.get(way, ()))].tolist())
            if 0 < len(having) <= few:
                has[list(having)] += 1
        return int(has.max())

    def scores(self, question: str) -> np.ndarray:
        """For each passage, the score of its best sentence for the words of `question`, and of its
        heading added to it; 0 for a passage that has none of them."""
        best = np.zeros(self._passages, dtype=np.float32)
        asked = words_of(question)
        # a name said as two words ("Ledger AI") is looked up as one as well
        asked += [first + second for first, second in zip(asked, asked[1:])]
        if not asked or not len(self._of):
            return best
        scores = np.zeros(len(self._of), dtype=np.float32)
        counts = {word: 1.0 for word in asked}
        if DOER_COUNTS:
            for word in asked:
                for other in _as_done(word):
                    counts.setdefault(other, DOER_COUNTS)       # a word the question has itself counts whole
        for word, for_this_much in counts.items():
            having = self._having.get(word)
            if not having:
                continue
            rare = for_this_much * math.log(1 + (len(self._of) - len(having) + 0.5) / (len(having) + 0.5))
            for sentence, count in having.items():
                scores[sentence] += rare * count * (K1 + 1) / (
                    count + K1 * (1 - B + B * self._lengths[sentence] / self._mean))
        above = np.zeros(self._passages, dtype=np.float32)
        np.maximum.at(best, self._owner[~self._heading], scores[~self._heading])
        np.maximum.at(above, self._owner[self._heading], scores[self._heading])
        return best + above
