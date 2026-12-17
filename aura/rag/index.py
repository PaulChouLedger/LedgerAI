"""
rag.index -- The index of the user's documents, and the model that makes it.

The index is one file, data/embeddings/index.npz. It holds every passage of
every document with its vector (what the embedding model makes of the
passage, 384 numbers), and for each file in data/input/ the size and time it
had when it was read. The ingest (rag/ingest.py) writes it; the search
(rag/search.py) reads it.

It is written whole to a temporary file and moved into place, so a reader
finds either the index as it was or the index as it is now, never half of
one.

The search is a comparison of the question's vector with every passage's.
That is one matrix product, a few milliseconds for tens of thousands of
passages, so there is no search library.
"""

from __future__ import annotations

import json
import os
import re
import stat
import tempfile
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from rag import maps

# The embedding model, a sentence-transformers name. setup/install_board.sh
# downloads the model of the same name; a test keeps the two in step. It runs
# on the CPU and reads English.
EMBEDDING_MODEL = "BAAI/bge-small-en-v1.5"

# Changed when passages are cut or embedded differently, or more is kept
# of each, so that an index made the old way is made again. 2: each passage
# says where its words stand in the document (the page, the paragraph and
# the sentence; "parts" below), a list in a PDF is read item by item, and a
# long paragraph is cut where a sentence ends. 3: in a PDF a word that goes
# on over the end of a line keeps its hyphen when it is the word's own
# ("long-term", "Co-Founder", which were read "longterm" and "Co- Founder").
MADE_THE_WAY = 3


def index_file(data_dir: Path) -> Path:
    return Path(data_dir) / "embeddings" / "index.npz"


def reading_file(data_dir: Path) -> Path:
    """Where the ingest notes how far it is with the file it is reading
    (rag/ingest.py, "How far a file is"): the ingest is a process of its
    own, and whoever lists the documents is in the app's."""
    return Path(data_dir) / "embeddings" / "reading.json"


def being_read(data_dir: Path) -> dict:
    """The ingest's note of the file it is reading: {"name", "size",
    "mtime_ns", "progress"}, or {} when it is reading none, the note cannot
    be read or it says nothing that can be used."""
    try:
        note = json.loads(reading_file(data_dir).read_text(encoding="utf-8"))
        progress = note["progress"]
        if (isinstance(note["name"], str) and isinstance(progress, (int, float)) and not isinstance(progress, bool)
                and 0 <= progress <= 1):
            return note
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return {}


def input_dir(data_dir: Path) -> Path:
    """Where the user's files arrive (the upload page puts them here)."""
    return Path(data_dir) / "input"


def input_files(data_dir: Path) -> dict:
    """The user's files as they are now: name -> {"size", "mtime_ns"}."""
    found = {}
    for entry in input_dir(data_dir).iterdir():
        if entry.name.startswith("."):
            continue
        # One look at each: a document can be removed (the upload page, the
        # screen's files page) between the folder being listed and the file
        # being looked at, or between two looks at it. Asked whether it was a
        # file and then how large, a file that went in between ended the
        # ingest's process.
        try:
            about = entry.stat()
        except FileNotFoundError:
            continue
        if stat.S_ISREG(about.st_mode):
            found[entry.name] = {"size": about.st_size, "mtime_ns": about.st_mtime_ns}
    return found


def listing(data_dir: Path) -> list[dict]:
    """Every one of the user's files with what the ingest made of it, in the
    order of their names, for the upload page to show:

        {"name": "notes.txt", "passages": 12}       it can be asked about
        {"name": "locked.pdf", "error": "..."}      nothing could be made of it, and why
        {"name": "policy.pdf"}                      the ingest has not read it yet, as it is now
        {"name": "policy.pdf", "progress": 0.4}     the ingest is reading it, and how far it is: from 0
                                                    to under 1, never smaller than it was for the file as
                                                    it is now (rag/ingest.py, "How far a file is")
        {"name": "paper.pdf", "passages": 61,       it is in the index, and the app is reading it through
         "read_through": 0.25, "ready_in_s": 140}   or is going to, for its map (rag/maps.py, llm/reads.py):
                                                    how far that is, from 0 to 1, and in how many seconds
                                                    from now it will be done (None while she reads it asleep,
                                                    after she was told to stop: she is woken, and it waits).
                                                    While the two are there she answers nothing, unless
                                                    "ready_in_s" is None.
    """
    index = Index.load(index_file(data_dir))
    passages = Counter(passage["file"] for passage in index.passages)
    reading = being_read(data_dir)
    through = maps.noted(data_dir)
    found = []
    for name, about in sorted(input_files(data_dir).items()):
        if not index.holds(name, about):
            # The note is of the file as it was when its reading began: one that has changed since
            # is another file, not begun.
            now = reading.get("name") == name and all(reading.get(key) == about[key] for key in about)
            found.append({"name": name, "progress": reading["progress"]} if now else {"name": name})
        elif "error" in index.files[name]:
            found.append({"name": name, "error": index.files[name]["error"]})
        else:
            found.append({"name": name, "passages": passages[name],
                          **({key: through[name].get(key) for key in ("read_through", "ready_in_s")}
                             if name in through else {})})
    return found


class Embedder:
    """The embedding model. Loaded from the files the install downloaded;
    nothing is fetched."""

    def __init__(self) -> None:
        from sentence_transformers import SentenceTransformer
        self._model = SentenceTransformer(EMBEDDING_MODEL, device="cpu", local_files_only=True)

    def __call__(self, texts: list[str]) -> np.ndarray:
        """One vector of length 1 for each text."""
        return np.asarray(self._model.encode(texts, normalize_embeddings=True, show_progress_bar=False),
                          dtype=np.float32)


def as_embedded(file: str, heading: str, text: str) -> str:
    """A passage as the embedding model is given it: under the name of its
    file and its heading. "The deductible is 500 dollars" is found for the
    car insurance because it says "car insurance" above it. Measured: with
    neither, the right passage was among the first three for 107 of 122
    questions; with both, for 117."""
    title = re.sub(r"[_\-.]+", " ", Path(file).stem).strip()
    return f"{title}: {heading}\n{text}" if heading else f"{title}\n{text}"


@dataclass
class Index:
    # name of each file in the input folder -> {"size", "mtime_ns"} as it was
    # when read, and "error" if nothing could be made of it, or "facts": what
    # the code counted of it as a whole (documents.facts; {} of most)
    files: dict = field(default_factory=dict)
    # {"file", "heading", "text", "parts"} of each passage, in the order of
    # `vectors`; "parts" is where its text stands in the document
    # (documents.Passage.parts)
    passages: list = field(default_factory=list)
    vectors: np.ndarray = field(default_factory=lambda: np.zeros((0, 0), np.float32))

    @classmethod
    def load(cls, path: Path) -> "Index":
        """The index at `path`; an empty one if there is none yet or it was
        made another way (by another embedding model, say)."""
        try:
            with np.load(path) as stored:
                about = json.loads(str(stored["about"]))
                vectors = stored["vectors"]
        except FileNotFoundError:
            return cls()
        if about["made"] != _made():
            print(f"[index] {path.name} was made with {about['made']}, not {_made()}; it is not used")
            return cls()
        return cls(about["files"], about["passages"], vectors)

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        about = json.dumps({"made": _made(), "files": self.files, "passages": self.passages})
        handle, temporary = tempfile.mkstemp(prefix=".index-", suffix=".npz", dir=path.parent)
        try:
            with os.fdopen(handle, "wb") as file:
                np.savez(file, vectors=self.vectors, about=np.array(about))
            os.replace(temporary, path)
        except BaseException:
            os.unlink(temporary)
            raise

    def holds(self, file: str, about: dict) -> bool:
        """Whether `file` was read as it is now; `about` is its size and time."""
        known = self.files.get(file)
        return known is not None and (known["size"], known["mtime_ns"]) == (about["size"], about["mtime_ns"])

    def without(self, file: str) -> None:
        """Forget `file` and its passages."""
        keep = [number for number, passage in enumerate(self.passages) if passage["file"] != file]
        if len(keep) != len(self.passages):
            self.vectors = self.vectors[keep]
            self.passages = [self.passages[number] for number in keep]
        self.files.pop(file, None)

    def add(self, file: str, passages: list, vectors: np.ndarray) -> None:
        """Add the passages of `file`, each a {"heading", "text", "parts"}, and their vectors."""
        self.passages += [{"file": file, **passage} for passage in passages]
        self.vectors = vectors if not self.vectors.size else np.vstack([self.vectors, vectors])


def _made() -> dict:
    return {"model": EMBEDDING_MODEL, "way": MADE_THE_WAY}
