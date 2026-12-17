"""
rag.search -- Finds the passages of the user's documents that a question is about.

    search = Search(DATA_DIR)                       # loads the embedding model
    search.find("Who is the plumber?", 3, 0.5)      # the best three passages, best first
    search.by_words("Who is the plumber?", 4, 0.8)  # those with the question's words in one sentence
    search.begins("notes.txt", "Tradespeople")      # how each paragraph under that heading begins

The index is the ingest's (rag/ingest.py, another process). It is read
again whenever its file has changed, so a document is found from the moment
the ingest has indexed it, and no longer found once it is deleted.

Besides the passages of the documents it finds those that say what the
documents are: one that lists them, and one about each long document
(rag/about.py), which it writes itself each time it reads the index.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import numpy as np

from rag import about, maps, where
from rag.index import Embedder, Index, as_embedded, index_file
from rag.words import Words


@dataclass(frozen=True)
class Found:
    file: str           # the name of the file the passage is from
    heading: str        # the heading it stands under; "" when there is none
    text: str
    score: float        # how close the passage is to the question, 1 at most
    # Where its text stands in the document: (where in `text` it begins, page, paragraph, sentence) of
    # each paragraph in it or part of one, as rag/documents.py counts them. rag/where.py reads it.
    parts: tuple = field(default=(), compare=False)


class Search:
    def __init__(self, data_dir: Path) -> None:
        self._embed = Embedder()
        self._file = index_file(data_dir)
        self._data_dir = Path(data_dir)
        self._read_as: Optional[tuple] = None       # what the index file was like when it was read
        # The passages of that index, and after them those that say what the documents are (rag/about.py);
        # the vector of each; and the index's own by their words (rag/words.py).
        self._passages: list = []
        self._own = 0                               # how many of them are the documents' own, which come first
        self._vectors = np.zeros((0, 0), np.float32)
        self._words = Words([])
        self._under: dict = {}                      # (file, heading) -> the index's passages that stand under it
        self._scored: dict = {}                     # the last questions, and the embedding model's scores for each
        self._facts: dict = {}                      # file -> what the ingest counted of it as a whole, where it did
        self._maps: dict = {}                       # file -> its map, where it has one that is written (rag/maps.py)

    def _current(self) -> list:
        """The passages there are to find, with the index as it is on disk now."""
        try:
            stat = os.stat(self._file)
            now = (stat.st_ino, stat.st_size, stat.st_mtime_ns)
        except FileNotFoundError:
            now = None
        # ... and the documents' maps as they are: one that is written changes what is said of its
        # document (rag/about.py).
        now = now and (*now, maps.as_they_are(self._data_dir))
        if now != self._read_as:
            index = Index.load(self._file)
            self._read_as = now
            self._words = Words(index.passages)
            self._scored = {}
            self._under = {}
            for passage in index.passages:
                self._under.setdefault((passage["file"], passage["heading"]), []).append(passage)
            self._maps = maps.made(self._data_dir, index.files, index.passages)
            more = about.passages(index.passages, index.files, self._maps)
            self._facts = {name: of_it["facts"] for name, of_it in index.files.items() if of_it.get("facts")}
            self._passages = index.passages + more
            self._own = len(index.passages)
            self._vectors = np.vstack([index.vectors, self._embed(
                [as_embedded(passage["file"], passage["heading"], passage["text"]) for passage in more])]) \
                if more else index.vectors
            print(f"[search] The index has {len(index.passages)} passages "
                  f"of {len({passage['file'] for passage in index.passages})} documents"
                  + (f", {len(self._maps)} of them with a map" if self._maps else ""))
        return self._passages

    def ready(self) -> int:
        """Read the index as it is now and run the embedding model once, and say how many passages
        there are to find. The first search after a start did both while the user waited: 0.8 to
        1.6 s on the Orin NX where every search after it took 0.01 to 0.15 s (15 and 16 December,
        an index of 136 and of 389 passages)."""
        passages = self._current()
        self._embed(["Hello."])
        return len(passages)

    def facts_of(self, file: str) -> dict:
        """What the ingest counted of `file` as a whole (rag/documents.facts): of a conversation, how
        many messages it has, whose, and from when to when. {} of a document nothing is counted of."""
        self._current()
        return self._facts.get(file, {})

    def map_of(self, file: str) -> dict:
        """The map of the document `file` (rag/maps.py): its parts, what each is about, what the
        whole is about and where it is filed; {} of a document that has none that is written."""
        self._current()
        return self._maps.get(file, {})

    def in_short(self, file: str, chars: int, said: str = "", score: float = 0.0) -> Optional[Found]:
        """The whole of the document `file` in short, from its map (`about.in_short`), as something
        found: what it is about and the notes on each of its parts, in its order, in `chars`
        characters or about that. None of a document that has no map that is written. It is not
        found by `find`: whoever asks for the whole of a document asks for this."""
        its_map = self.map_of(file)
        if not its_map:
            return None
        return Found(file=file, heading=about.WHOLE_HEADING, text=about.in_short(its_map, chars, said), score=score)

    def their_list(self, question: str) -> Optional[Found]:
        """The list of the documents (rag/about.py) as something found, with how close it is to
        `question`; None on a device that has no document. For what asks of all of them: whether
        `find` has the list among its nearest depends on what else there is on the device."""
        passages = self._current()
        for number in range(self._own, len(passages)):
            if passages[number]["heading"] == about.LIST_HEADING:
                return self._found(number, self._scores(question))
        return None

    def find(self, question: str, most: int, least_score: float) -> list[Found]:
        """The `most` passages closest to `question`, closest first, leaving
        out those that score under `least_score`."""
        if not self._current():
            return []
        scores = self._scores(question)
        return [self._found(number, scores) for number in np.argsort(-scores)[:most] if scores[number] >= least_score]

    def by_words(self, question: str, most: int, within: float) -> list[Found]:
        """The passages that have the words of `question` in one sentence (rag/words.py), the one with
        most of them first: `most` at the most, and only those that score `within` of the best one or
        more, so one passage when one stands out and several when several say it alike (each founder
        under "Co-Founder and ..." in a biography of his own). Of two that score the same, the one
        closer to the question for the embedding model comes first. Each has that model's score, as
        those of `find` have. They are passages of the documents: what rag/about.py writes is not
        looked up by its words."""
        if not self._current():
            return []
        by_words = self._words.scores(question)
        best = float(by_words.max())
        if best <= 0:
            return []
        scores = self._scores(question)
        return [self._found(number, scores) for number in np.lexsort((-scores[:len(by_words)], -by_words))[:most]
                if by_words[number] > 0 and by_words[number] >= within * best]

    def has_of_its_words(self, question: str) -> float:
        """How much of what `question` is asked with the documents have in one passage, at the most
        (`Words.share` in rag/words.py): 0 when no passage has a word of it that says something, 1
        when one has them all. The embedding model finds a nearest passage for anything that is
        said, "Thank you." included; this is how the engine tells that what it found is only that."""
        if not self._current():
            return 0.0
        share = self._words.share(question)
        return float(share.max()) if len(share) else 0.0

    def rare_words_together(self, question: str, in_at_most: float, least: int) -> int:
        """How many words of `question` that few passages have stand in one passage, at the most
        (`Words.rare_together` in rag/words.py): a word is one that few have when `in_at_most` of
        the passages or fewer have it, and `least` passages are always few."""
        if not self._current():
            return 0
        return self._words.rare_together(question, in_at_most, least)

    def begins(self, file: str, heading: str) -> list[tuple]:
        """How each paragraph under `heading` of `file` begins: (page, paragraph, its first sentence),
        in the document's order; nothing for a heading the index does not have. A later piece of a
        long paragraph has only the start of that sentence, ending in "...": the whole of it is taken
        where another passage has it. The engine tells a question that asks for all of something how
        the paragraphs begin of which it was given nothing (`_as_the_others_begin` in llm/engine.py)."""
        self._current()
        first: dict = {}
        for passage in self._under.get((file, heading), ()):
            found = Found(score=0.0, **{**passage, "parts": tuple(map(tuple, passage.get("parts", ())))})
            for sentence in where.sentences(found):
                if sentence.sentence == 1:
                    place = (sentence.page, sentence.paragraph)
                    if len(sentence.text.removesuffix("...")) > len(first.get(place, "").removesuffix("...")):
                        first[place] = sentence.text
        return [(page, paragraph, text) for (page, paragraph), text
                in sorted(first.items(), key=lambda one: (one[0][0] or 0, one[0][1]))]

    def _scores(self, question: str) -> np.ndarray:
        """How close each passage is to `question` for the embedding model. The last few are kept: a
        question is asked for by meaning and then by words, alone and with those before it, and the
        model is run once for each."""
        if question not in self._scored:
            while len(self._scored) >= 4:
                del self._scored[next(iter(self._scored))]
            self._scored[question] = self._vectors @ self._embed([question])[0]
        return self._scored[question]

    def all_of(self, file: str, question: str, at_most: int) -> list[Found]:
        """Every passage of the document `file`, in the document's order, each with how close it is
        to `question`; nothing when it has more than `at_most`, or none. For a question that asks for
        the whole of something that one short document has (llm/engine.py, WHOLE)."""
        self._current()
        numbers = [number for number, passage in enumerate(self._passages[:self._own]) if passage["file"] == file]
        if not numbers or len(numbers) > at_most:
            return []
        scores = self._scores(question)
        return [self._found(number, scores) for number in numbers]

    def how_many_of(self, file: str) -> int:
        """How many passages the document `file` is in."""
        self._current()
        return sum(1 for passage in self._passages[:self._own] if passage["file"] == file)

    def _found(self, number: int, scores: np.ndarray) -> Found:
        passage = self._passages[number]
        return Found(score=float(scores[number]), **{**passage, "parts": tuple(map(tuple, passage.get("parts", ())))})

    def said_in(self, answer: str, found: list[Found], question: str = "") -> list:
        """The sentences of the passages in `found` that `answer`, given to
        `question`, most likely rests on, likeliest first: rag/where.py."""
        return where.said_in(answer, found, self._embed, question)
