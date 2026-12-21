"""
ingest.search -- Finds the passages a question is about: by what they mean, and by their words.

    search = Search(db, embedder)
    search.by_meaning("Who is the plumber?", 3, 0.5)    # the nearest three for the embedding model, nearest first
    search.by_words("Who is the plumber?", 4, 0.8)      # those that have the question's words in one sentence
    search.share("Who is the plumber?")                 # how much of what it is asked with one passage has
    search.rare_together("Who is the plumber?", 0.02, 3)

The two ways find different things. The embedding model scores a passage
by what all of it is about: in one long document about one thing most
passages score alike, and the one that says of somebody, in one sentence,
what was asked is far down. By the question's words that passage is first.
So the words are looked up a sentence at a time (SQLite's full-text search,
BM25), a passage by its best sentence, with its heading's score added: what
a sentence says of somebody and what the heading says they all are count
together.

Only what can be asked about is found: the passages of the documents whose
work is done as far as their vectors. The vectors are held in memory and
read again when what can be found has changed (the store's generation).
"""

from __future__ import annotations

import math
from collections import Counter
from typing import Callable, Optional

import numpy as np

from ingest import config, store, words
from ingest.records import Found
from ingest.store import Store


class Search:
    def __init__(self, db: Store, embed: Callable) -> None:
        self._db, self._embed = db, embed
        self._as_of: Optional[int] = None       # the store's generation when the vectors were read
        self._ids: list[int] = []               # the passages that can be found
        self._row: dict = {}                    # passage -> its row of the vectors
        self._vectors = np.zeros((0, 0), np.float32)
        self._names: dict = {}                  # document -> its file's name
        self._near: dict = {}                   # the last questions, and the embedding model's scores for each
        self._asked: dict = {}                  # ... and the vector of each

    def _current(self) -> int:
        """Read what can be found, if it has changed. How many passages there are."""
        generation = self._db.generation()
        if generation != self._as_of:
            self._ids, self._vectors = store.passages.vectors(self._db)
            self._row = {passage: row for row, passage in enumerate(self._ids)}
            self._names = {document.id: document.name for document in store.documents.every(self._db)}
            self._near = {}
            self._as_of = generation
        return len(self._ids)

    def how_many(self) -> int:
        """How many passages there are to find."""
        return self._current()

    def near(self, question: str) -> np.ndarray:
        """How close each passage that can be found is to `question` for the embedding model,
        in the order of `ids()`."""
        self._current()
        if question not in self._near:
            asked = self.vector(question)
            while len(self._near) >= config.QUESTIONS_KEPT:
                del self._near[next(iter(self._near))]
            self._near[question] = self._vectors @ asked if len(self._ids) else np.zeros(0, np.float32)
        return self._near[question]

    def vector(self, question: str) -> np.ndarray:
        """The embedding model's vector of `question`. The model is run once for a question,
        whatever is asked of it after."""
        if question not in self._asked:
            while len(self._asked) >= config.QUESTIONS_KEPT:
                del self._asked[next(iter(self._asked))]
            self._asked[question] = self._embed([question])[0]
        return self._asked[question]

    def scored(self, question: str, passages: list[int]) -> list[Found]:
        """The passages with these numbers, in this order, each with how close it is to `question`;
        one that cannot be found is left out."""
        self._current()
        near = self.near(question)
        return self.found([(passage, float(near[self._row[passage]])) for passage in passages if passage in self._row])

    def ids(self) -> list[int]:
        """The passages that can be found, in the order of their documents' names and of each in its own."""
        self._current()
        return list(self._ids)

    def by_meaning(self, question: str, most: int, least: float) -> list[Found]:
        """The `most` passages closest to `question`, closest first, without those under `least`."""
        if not self._current():
            return []
        near = self.near(question)
        return self.found([(self._ids[row], float(near[row])) for row in np.argsort(-near, kind="stable")[:most]
                           if near[row] >= least])

    def within(self, question: str, files: tuple, most: int, outside: bool = False) -> list[Found]:
        """The `most` passages closest to `question` among those of the documents `files` (their
        files' names), closest first; with `outside`, among those of every other document.
        Nothing when the documents are no passage, or every passage there is: then nothing is
        told apart."""
        if not self._current():
            return []
        theirs = set(store.passages.of_files(self._db, files)) & set(self._row)
        if not theirs or len(theirs) == len(self._ids):
            return []
        near = self.near(question)
        rows = [row for row in np.argsort(-near, kind="stable") if (self._ids[row] in theirs) != outside][:most]
        return self.found([(self._ids[row], float(near[row])) for row in rows])

    def by_words(self, question: str, most: int, within: float, files: tuple = ()) -> list[Found]:
        """The passages that have the words of `question` in one sentence, the one with most of
        them first: `most` at the most, and only those that fit `within` of the best one or
        more, so one passage when one stands out and several when several say it alike. Of two
        that fit the same, the one closer to the question for the embedding model comes first.
        Each has that model's score, as those of `by_meaning` have. With `files`, of those
        documents' passages alone, the best of them included."""
        if not self._current():
            return []
        fit = self._fit(question)
        if files:
            theirs = set(store.passages.of_files(self._db, tuple(files)))
            fit = {passage: how_well for passage, how_well in fit.items() if passage in theirs}
        best = max(fit.values(), default=0.0)
        if best <= 0:
            return []
        near = self.near(question)
        order = sorted(fit, key=lambda passage: (-fit[passage], -near[self._row[passage]], self._row[passage]))
        return self.found([(passage, float(near[self._row[passage]])) for passage in order[:most]
                           if fit[passage] >= within * best])

    def _fit(self, question: str) -> dict:
        """passage -> how well its best sentence has the words of `question`, with its heading's
        fit added; only of the passages that have one of them. The one who does it counts for
        what is done, and the other way, for DOER_COUNTS of a word the question has itself, in a
        sentence that has not that word itself."""
        asked = words.asked(question)
        asked += [one for one in words.as_one(asked) if one not in asked]
        sentences: dict = {}                    # sentence -> [its passage, whether it is the heading, its fit]

        def count(match: str, for_this_much: float) -> None:
            for sentence, passage, heading, how_well in store.passages.by_sentence(self._db, match) if match else ():
                if passage in self._row:
                    sentences.setdefault(sentence, [passage, heading, 0.0])[2] += for_this_much * how_well

        count(words.match(asked), 1.0)
        for word in asked:
            others = [other for other in words.doers(word) if other not in asked]
            if others and config.DOER_COUNTS:
                count(f"({words.match(others)}) NOT {words.match([word])}", config.DOER_COUNTS)
        best: dict = {}
        above: dict = {}
        for passage, heading, how_well in sentences.values():
            into = above if heading else best
            into[passage] = max(into.get(passage, 0.0), how_well)
        return {passage: best.get(passage, 0.0) + above.get(passage, 0.0) for passage in {*best, *above}}

    def _having(self, question: str) -> tuple:
        """For each word `question` is looked up by, the passages that have it, heading and text
        together, or have the one who does it for what is done: (the sets, how many passages)."""
        having = []
        for word in dict.fromkeys(words.asked(question)):
            looked_up = words.match([word, *words.doers(word)])
            having.append({passage for passage in store.passages.having(self._db, looked_up) if passage in self._row}
                          if looked_up else set())
        return having, len(self._ids)

    def share(self, question: str) -> float:
        """How much of what `question` is asked with the documents have in one passage, at the
        most: the question's words a passage has, each counted by how rare it is among the
        passages, as a share of all the question's words counted so. 0 when no passage has a
        word of it that says something, 1 when one has them all. A word no passage has is the
        rarest there can be, so "capital" alone is little of "What is the capital of Australia?"
        on a device with a paper about money."""
        if not self._current():
            return 0.0
        having, passages = self._having(question)
        whole, share = 0.0, Counter()
        for has in having:
            rare = math.log(1 + (passages - len(has) + 0.5) / (len(has) + 0.5))
            whole += rare
            for passage in has:
                share[passage] += rare
        return max(share.values(), default=0.0) / whole if whole else 0.0

    def rare_together(self, question: str, in_at_most: float, least: int) -> int:
        """How many of the words of `question` that few passages have stand in one passage, at
        the most: a word is one that few have when `in_at_most` of the passages or fewer have
        it (a share of them), and `least` passages are always few."""
        if not self._current():
            return 0
        having, passages = self._having(question)
        few = max(least, int(in_at_most * passages))
        has: Counter = Counter()
        for some in having:
            if 0 < len(some) <= few:
                has.update(some)
        return max(has.values(), default=0)

    def found(self, scored: list) -> list[Found]:
        """(passage, score) each as something found, in that order; a passage that is gone is left out."""
        by_id = {passage.id: passage for passage in store.passages.by_id(self._db, [passage for passage, _ in scored])}
        return [Found(self._names.get(by_id[passage].document, ""), by_id[passage].heading, by_id[passage].text, score,
                      by_id[passage].parts, passage)
                for passage, score in scored if passage in by_id]
