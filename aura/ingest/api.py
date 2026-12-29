"""
ingest.api -- What the chat side asks of the user's documents. The one module of the ingest it imports.

    documents = api.Documents(DATA_DIR)
    documents.by_meaning("Who is the plumber?", 6, 0.5)     # the search (search.py), each passage a Found
    documents.by_words("Who is the plumber?", 4, 0.8)
    documents.days(found)                                   # which day each date in those passages is, where it does not say
    documents.named("What does Maggie want?")               # the things of the documents it names, as written or a sound off
    documents.put_away(exchanges)                           # a conversation that has ended is kept, word for word
    documents.recalled("What did I ask about the boat?", 3, 0.6)    # the exchanges of earlier ones closest to a question
    documents.every()                                       # every passage that can be asked about, in order
    documents.files()                                       # name -> its size, when it was written, what was counted of it
    api.listing(DATA_DIR)                                   # every file of the user's, and what became of it
    api.names_of_documents(DATA_DIR, 400)                   # their names as words, for Whisper to know them by

The search holds the vectors in memory and is one thread's: the thread that
answers. What only reads the database (`every`, `files`, `settled`,
`listing`, `generation_of`, `names_of_documents`) may be asked from any thread.

`where` is where.py: a passage's sentences and where each stands. `matters` is
matters.py: what a document treats, heading by heading. `Thread` and
`rests_on` are memory/thread.py: what a conversation is about.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Callable, Optional

import numpy as np

from datetime import date

from ingest import config, dates, matters, named, queue, store, where   # noqa: F401  (`where` and `matters` are for the chat side)
from ingest.memory import keep, recall
from ingest.embed import Embedder, as_embedded  # noqa: F401  (and so is `as_embedded`)
from ingest.memory.thread import Thread, rests_on  # noqa: F401  (what a conversation is about)
from ingest.records import DONE, ERROR, NEW, READY, RUNNING, Exchange, Found  # noqa: F401  (`Exchange` is for the chat side)
from ingest.search import Search
from ingest.store import Store, database


def input_dir(data_dir: Path) -> Path:
    """Where the user's files are."""
    return queue.input_dir(data_dir)


def database(data_dir: Path) -> Path:
    """The file everything made of them is kept in."""
    return store.database(data_dir)


class Documents:
    """The user's documents as they can be asked about, in the data folder `data_dir`."""

    def __init__(self, data_dir: Path, embedder: Optional[Callable] = None) -> None:
        self._data_dir = Path(data_dir)
        self._db = Store(data_dir)
        self.embed = embedder if embedder is not None else Embedder()
        self._search = Search(self._db, self.embed)

    # ----- The names (named.py; any thread's) -----

    def named(self, question: str) -> list:
        """The things of the documents that `question` names, as they write them or a sound off:
        each a Named, with the other names the documents have for what is or may be the same
        thing and the passages that have it under any of them (named.py)."""
        return named.in_question(self._db, question, getattr(self.embed, "is_a_word", None))

    def as_written(self, question: str, earlier: Optional[list] = None) -> str:
        """`question` with what was heard a sound off of the documents' own words written as they write
        them: two words heard for one of a name or a file's name, a month, and a word one sound off
        one the documents or the conversation already have (named.py)."""
        return named.as_written(self._db, question, getattr(self.embed, "is_a_word", None), earlier)

    def written_as(self, found: list[Found], asked_for: list) -> list[tuple]:
        """How the passages `found` write what `asked_for` (Nameds) names under another name:
        (as written, the name that was asked for, whether the two are one thing for sure enough
        to be said so; otherwise they may be)."""
        given = [passage.id for passage in found if passage.id]
        return [(written, name, sure >= config.SAID_SAME_FROM) for written, name, sure in named.written_as(self._db, given, asked_for)]

    # ----- The conversations that have ended (memory/keep.py, memory/recall.py; any thread's) -----

    def put_away(self, exchanges: list[Exchange]) -> int:
        """A conversation has ended: its exchanges are kept, word for word. How many were."""
        return keep.put_away(self._db, exchanges)

    def embed_talk(self) -> int:
        """The exchanges that were put away since are given their vectors. How many that was."""
        return keep.embed(self._db, self.embed)

    def recalled(self, question: str, most: int, least: float, apart: bool = False) -> list[tuple]:
        """The exchanges of earlier conversations closest to `question`: (the exchange, how
        close), closest first, none under `least`; with `apart`, only of those that were
        answered with nothing of the documents."""
        return recall.nearest(self._db, self._search.vector(question), most, least, apart)

    def last_said(self, most: int) -> list[Exchange]:
        """The last `most` exchanges of the conversation that ended last."""
        return recall.last(self._db, most)

    def forget_talk(self, what: Optional[str] = None) -> int:
        """The exchanges that speak of `what` are forgotten, or every one. How many went."""
        return keep.forget_all(self._db) if what is None else keep.forget(self._db, what)

    # ----- The search (one thread's) -----

    def numbered(self, question: str, passages: list[int]) -> list[Found]:
        """The passages with these numbers that can be asked about, in the order asked, each
        with how close it is to `question`."""
        return self._search.scored(question, list(passages))

    def by_meaning(self, question: str, most: int, least: float) -> list[Found]:
        return self._search.by_meaning(question, most, least)

    def by_words(self, question: str, most: int, within: float, files: tuple = ()) -> list[Found]:
        return self._search.by_words(question, most, within, files)

    def within(self, question: str, files: tuple, most: int, outside: bool = False) -> list[Found]:
        """The `most` passages closest to `question` among those of the documents `files`, or,
        with `outside`, among those of every other document (a Named's `files` are a thing's
        own)."""
        return self._search.within(question, tuple(files), most, outside)

    def share(self, question: str) -> float:
        return self._search.share(question)

    def rare_together(self, question: str, in_at_most: float, least: int) -> int:
        return self._search.rare_together(question, in_at_most, least)

    def vector(self, question: str) -> np.ndarray:
        """The embedding model's vector of `question`, for what is scored beside the passages."""
        return self._search.vector(question)

    def scored(self, question: str, passages: list[Found]) -> list[Found]:
        """`passages` again, in their order, each with how close it is to `question`."""
        return self._search.scored(question, [passage.id for passage in passages])

    def days(self, found: list[Found]) -> list[tuple]:
        """Which day each date in `found` is that does not say so itself, as the ingest worked
        it out from the document (days.py): (the file, the date as written, the day in words),
        in the passages' order, config.DAYS_SAID at the most. Those said from another day
        ("Friday of next week") and those in figures that could be read two ways ("03/04/2026"),
        when it is sure enough (config.DAY_SAID_FROM); not "today", which the document's own
        date says; and not one that is written the same in two places of a file and is two days."""
        spans = store.passages.spans_of(self._db, [passage.id for passage in found if passage.id])
        told: dict = {}                         # (file, as written) -> the days it is, in the passages' order
        for passage in found:
            for span in spans.get(passage.id, ()):
                figures = dates.in_figures(span.as_written)
                either_way = figures is not None and figures[0] != figures[1] and max(figures[:2]) <= 12
                if (span.type == "date" and span.from_day and span.sure >= config.DAY_SAID_FROM
                        and (either_way or dates.is_counted(span.as_written))
                        and span.as_written.lower() not in ("today", "tonight")):
                    days = told.setdefault((passage.file, " ".join(span.as_written.split())), [])
                    if (span.from_day, span.to_day) not in days:
                        days.append((span.from_day, span.to_day))
        return [(file, written, dates.said(date.fromisoformat(days[0][0]), date.fromisoformat(days[0][1])))
                for (file, written), days in told.items() if len(days) == 1][:config.DAYS_SAID]

    # ----- What there is (any thread's) -----

    def generation(self) -> int:
        """Another number whenever what can be asked about has changed."""
        return self._db.generation()

    def every(self) -> list[Found]:
        """Every passage that can be asked about, in the order of the files' names and of each
        file, with a score of 0."""
        names = {document.id: document.name for document in store.documents.every(self._db) if document.state == READY}
        found = []
        for document_id, name in sorted(names.items(), key=lambda one: one[1]):
            found += [Found(name, passage.heading, passage.text, 0.0, passage.parts, passage.id)
                      for passage in store.passages.of(self._db, document_id)]
        return found

    def document(self, name: str) -> list[Found]:
        """The passages of the file `name`, in its order; none of one that cannot be asked about."""
        known = store.documents.named(self._db, name)
        if known is None or known.state != READY:
            return []
        return [Found(name, passage.heading, passage.text, 0.0, passage.parts, passage.id)
                for passage in store.passages.of(self._db, known.id)]

    def files(self) -> dict:
        """The files that can be asked about: name -> {"size", "mtime_ns", "counted"}, the last
        being what the code counted of the file as a whole ({} of most)."""
        return {document.name: {"size": document.size, "mtime_ns": document.mtime_ns, "counted": document.counted}
                for document in store.documents.every(self._db) if document.state == READY}

    def unreadable(self) -> dict:
        """The files nothing could be made of: name -> why."""
        return {document.name: document.error for document in store.documents.every(self._db) if document.state == ERROR}

    def settled(self) -> bool:
        """Whether every file of the user's is taken as it is now and the work on it is over."""
        return settled(self._data_dir, self._db)

    def listing(self) -> list[dict]:
        return listing(self._data_dir, self._db)

    def close(self) -> None:
        self._db.close()


_stores: dict = {}


def _store(data_dir: Path) -> Store:
    """The database of `data_dir`, one for the process: each thread has a connection of its own in it."""
    return _stores.setdefault(Path(data_dir), Store(data_dir))


def _files(data_dir: Path) -> dict:
    try:
        return queue.files_in(input_dir(data_dir))
    except FileNotFoundError:
        return {}


def settled(data_dir: Path, db: Optional[Store] = None) -> bool:
    """Whether every file of the user's is taken as it is now and the work on it is over."""
    db = db if db is not None else _store(data_dir)
    known = {document.name: document for document in store.documents.every(db)}
    return all(name in known and (known[name].size, known[name].mtime_ns) == about and known[name].state != NEW
               for name, about in _files(data_dir).items())


def listing(data_dir: Path, db: Optional[Store] = None) -> list[dict]:
    """Every one of the user's files with what was made of it, in the order of their names, for
    the upload page to show:

        {"name": "notes.txt", "passages": 12}       it can be asked about
        {"name": "locked.pdf", "error": "..."}      nothing could be made of it, and why
        {"name": "policy.pdf"}                      it is not begun, as it is now
        {"name": "policy.pdf", "progress": 0.4}     it is being read, and how far that is: from 0 to
                                                    under 1, never smaller than it was for the file as
                                                    it is now (stages.py)

    It only reads: where the ingest has no database yet (a new device, or just after a reset,
    before its process has looked again) each file has its name alone, and nothing is made.
    """
    if db is None and not database(data_dir).exists():
        return [{"name": name} for name in sorted(_files(data_dir))]
    db = db if db is not None else _store(data_dir)
    known = {document.name: document for document in store.documents.every(db)}
    passages = store.passages.how_many(db)
    begun = {job.document for job in store.jobs.of(db) if job.state in (RUNNING, DONE)}
    found = []
    for name, about in sorted(_files(data_dir).items()):
        document = known.get(name)
        if document is None or (document.size, document.mtime_ns) != about:
            found.append({"name": name})
        elif document.state == ERROR:
            found.append({"name": name, "error": document.error})
        elif document.state == READY:
            found.append({"name": name, "passages": passages.get(document.id, 0)})
        else:
            found.append({"name": name, "progress": document.progress} if document.id in begun else {"name": name})
    return found


def generation_of(data_dir: Path) -> Optional[int]:
    """`Documents.generation` without the search: None where the ingest has no database yet."""
    return _store(data_dir).generation() if database(data_dir).exists() else None


def names_of_documents(data_dir: Path, most: int) -> str:
    """The names of the documents that can be asked about, as words ("Kettlebridge_Lease-Notes.pdf" in any
    folder is "Kettlebridge Lease Notes"), the last changed first, as many whole names as fit in `most`
    characters, ", " between them; "" where the ingest has no database yet. It only reads."""
    if not database(data_dir).exists():
        return ""
    ready = sorted((document for document in store.documents.every(_store(data_dir)) if document.state == READY),
                   key=lambda document: -document.mtime_ns)
    given: list[str] = []
    for document in ready:
        name = " ".join(re.sub(r"[_\-]+", " ", Path(document.name.rsplit("/", 1)[-1]).stem).split())
        if name and name not in given and len(", ".join([*given, name])) <= most:
            given.append(name)
    return ", ".join(given)
