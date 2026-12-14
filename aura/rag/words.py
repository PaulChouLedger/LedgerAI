"""
rag.words -- Finds the passages that have the question's own words in one sentence.

    words = Words(index.passages)
    words.scores("Who are the co-founders?")     # for each passage, how well its best sentence has them

The embedding model (rag/index.py) scores a passage by what all of it is
about. In one long document about one thing that tells little: of a paper's
21 passages about its founders and advisors, sixteen scored 0.72 to 0.78 for
"Who are the co-founders of Ledger AI?", and the one that says "As Co-Founder
and Chief Financial Officer of LedgerAI, he..." was the 22nd of the paper's
131 (the film of 14 December: she named two of the four and said of the
third that he was not listed as one). By the question's words that passage is
the second.

So a passage is also scored by its sentences: each against the question's
words (BM25), and the passage by its best one. The heading it stands under
counts as one of its sentences. What is looked up is a word in small
letters, without the endings of a plural or a verb; a name written as one
word is looked up by its parts too ("LedgerAI" is found for "Ledger AI"),
and two words of the question also as one. Words that every sentence has
("the", "who", "is") are left out.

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


def _without_its_ending(word: str) -> str:
    """ "founders" and "founder", "policies" and "policy" are one word to look up by."""
    for ending, instead in _ENDINGS:
        if word.endswith(ending) and len(word) - len(ending) >= 3 and not (ending == "s" and word.endswith("ss")):
            return word[:len(word) - len(ending)] + instead
    return word


def words_of(text: str) -> list[str]:
    """The words of `text` that a sentence is looked up by."""
    found = []
    for word in _WORD.findall(text):
        parts = _PART.findall(word)
        for one in ({word.lower(), *(part.lower() for part in parts)} if len(parts) > 1 else {word.lower()}):
            if one not in _COMMON and (len(one) > 1 or one.isdigit()):
                found.append(_without_its_ending(one))
    return found


class Words:
    """The sentences of the passages, by their words."""

    def __init__(self, passages: list) -> None:
        """`passages` are the index's: {"heading", "text", ...} each."""
        self._passages = len(passages)
        self._of: list[int] = []                    # the passage each sentence is of
        lengths: list[int] = []
        self._having: dict[str, dict[int, int]] = {}    # word -> {sentence: how often it has it}
        for number, passage in enumerate(passages):
            for said in self._sentences(passage):
                found = words_of(said)
                if not found:
                    continue
                sentence = len(self._of)
                self._of.append(number)
                lengths.append(len(found))
                for word in found:
                    having = self._having.setdefault(word, {})
                    having[sentence] = having.get(sentence, 0) + 1
        self._lengths = np.asarray(lengths, dtype=np.float32)
        self._mean = float(self._lengths.mean()) if lengths else 1.0
        self._owner = np.asarray(self._of, dtype=np.int64)

    @staticmethod
    def _sentences(passage: dict) -> list[str]:
        """The heading, and every sentence of the text. A later piece of a long paragraph begins with the
        paragraph's first sentence again, cut short and ending in "...": that one is another passage's."""
        found = [passage["heading"]] if passage.get("heading") else []
        for line in passage["text"].split("\n"):
            found += [said for said in sentences(line) if said and not said.endswith("...")]
        return found

    def scores(self, question: str) -> np.ndarray:
        """For each passage, the score of its best sentence for the words of `question`; 0 for a passage
        that has none of them."""
        best = np.zeros(self._passages, dtype=np.float32)
        asked = words_of(question)
        # a name said as two words ("Ledger AI") is looked up as one as well
        asked += [first + second for first, second in zip(asked, asked[1:])]
        if not asked or not len(self._of):
            return best
        scores = np.zeros(len(self._of), dtype=np.float32)
        for word in set(asked):
            having = self._having.get(word)
            if not having:
                continue
            rare = math.log(1 + (len(self._of) - len(having) + 0.5) / (len(having) + 0.5))
            for sentence, count in having.items():
                scores[sentence] += rare * count * (K1 + 1) / (
                    count + K1 * (1 - B + B * self._lengths[sentence] / self._mean))
        np.maximum.at(best, self._owner, scores)
        return best
