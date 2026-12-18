"""What the tests of the new ingest (aura/ingest/) share: a stand-in for the embedding model, and
a data folder with files in it."""

import re
import sys
import zlib
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "aura"))


class Words:
    """A stand-in for the embedding model: two texts are as close as the words they share. `texts`
    is everything it was given, a list a call."""

    def __init__(self) -> None:
        self.texts: list = []
        self.used_at = None

    def __call__(self, texts: list) -> np.ndarray:
        self.texts.append(list(texts))
        vectors = np.zeros((len(texts), 256), np.float32)
        for row, text in enumerate(texts):
            for word in re.findall(r"[a-z0-9]+", text.lower()):
                vectors[row, zlib.crc32(word.encode()) % 256] += 1
        return vectors / np.maximum(np.linalg.norm(vectors, axis=1, keepdims=True), 1e-9)


def put(data: Path, name: str, text: str) -> Path:
    """A file of the user's, as the upload page leaves it."""
    folder = data / "input"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(text, encoding="utf-8")
    return folder / name
