"""
rag.search -- Finds the passages of the user's documents that a question is about.

    search = Search(DATA_DIR)                       # loads the embedding model
    search.find("Who is the plumber?", 3, 0.5)      # the best three passages, best first

The index is the ingest's (rag/ingest.py, another process). It is read
again whenever its file has changed, so a document is found from the moment
the ingest has indexed it, and no longer found once it is deleted.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import numpy as np

from rag.index import Embedder, Index, index_file


@dataclass(frozen=True)
class Found:
    file: str           # the name of the file the passage is from
    heading: str        # the heading it stands under; "" when there is none
    text: str
    score: float        # how close the passage is to the question, 1 at most


class Search:
    def __init__(self, data_dir: Path) -> None:
        self._embed = Embedder()
        self._file = index_file(data_dir)
        self._index = Index()
        self._read_as: Optional[tuple] = None       # what the index file was like when it was read

    def _current(self) -> Index:
        """The index as it is on disk now."""
        try:
            about = os.stat(self._file)
            now = (about.st_ino, about.st_size, about.st_mtime_ns)
        except FileNotFoundError:
            now = None
        if now != self._read_as:
            self._index = Index.load(self._file)
            self._read_as = now
            print(f"[search] The index has {len(self._index.passages)} passages "
                  f"of {len({passage['file'] for passage in self._index.passages})} documents")
        return self._index

    def find(self, question: str, most: int, least_score: float) -> list[Found]:
        """The `most` passages closest to `question`, closest first, leaving
        out those that score under `least_score`."""
        index = self._current()
        if not index.passages:
            return []
        scores = index.vectors @ self._embed([question])[0]
        best = np.argsort(-scores)[:most]
        return [Found(score=float(scores[number]), **index.passages[number])
                for number in best if scores[number] >= least_score]
