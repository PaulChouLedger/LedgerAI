"""
ingest.embed -- The embedding model: a vector for each passage, and for each question.

    embedder = embed.Embedder()                 # loads nothing yet
    embedder(["Who is the plumber?"])           # the model is loaded at its first use; a row a text

A passage is embedded under the name of its file and its heading
(`as_embedded`), so "The deductible is 500 dollars" is found for the car
insurance. The model is loaded from the files the install downloaded;
nothing is fetched.
"""

from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Optional

import numpy as np

from ingest import config


class Embedder:
    """The embedding model, loaded when it is first used. A process that is given no document
    to embed, and no question, never holds it."""

    def __init__(self) -> None:
        self._model = None
        self._words: Optional[frozenset] = None
        self.used_at: Optional[float] = None        # when it was last used, on the clock nothing sets; None: not loaded

    def __call__(self, texts: list[str]) -> np.ndarray:
        """One vector of length 1 for each text."""
        if self._model is None:
            from sentence_transformers import SentenceTransformer
            self._model = SentenceTransformer(config.EMBEDDING_MODEL, device="cpu", local_files_only=True)
        vectors = np.asarray(self._model.encode(texts, normalize_embeddings=True, show_progress_bar=False),
                             dtype=np.float32)
        self.used_at = time.monotonic()
        return vectors

    def is_a_word(self, word: str) -> bool:
        """Whether `word` is whole among the model's own words (its tokenizer's), as the language's
        everyday words and the world's well-known names are ("spain", "romeo") and a surname or a
        firm's made-up name mostly is not. Loads the model, which the search is about to use."""
        if self._words is None:
            self([""])
            self._words = frozenset(word for word in self._model.tokenizer.get_vocab() if word.isalpha())
        return word.lower() in self._words


def as_embedded(file: str, heading: str, text: str) -> str:
    """A passage as the embedding model is given it: under the name of its file and its heading."""
    title = re.sub(r"[_\-.]+", " ", Path(file).stem).strip()
    return f"{title}: {heading}\n{text}" if heading else f"{title}\n{text}"
