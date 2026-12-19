"""
ingest.stages -- What each stage makes of a document.

    do = stages.of(folder, embedder)        # {"parse": ..., "embed": ...}, for queue.work

`read` (the stage "parse") reads the file, cuts it into passages, notes what
stands in them as written and what each is looked up by, and keeps them in
place of those the document had: done again, it gives the same. `embed`
gives the passages their vectors, a few at a time: it returns False while
some are left, and the queue calls it again, so whatever is more pressing
can be done between two lots, and a process that ends has lost one lot.
`dates` works out which day each date is, and `named` which names stand in
it and which of all the names are one thing; the document is asked about
meanwhile.

How far a document is (its `progress`, 0 to under 1) is a share of its work
counted in passages (config.A_PAGE_AS_PASSAGES). While the pages are read
the passages to come are a guess, so the figure may stand still when the
pages are done; it never goes back. A file without pages is read in a
moment, and the vectors are all of its wait.

What is printed names a document by its number and says counts.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Callable, Optional

from ingest import chunk, config, days, entities, extract, names, parse, store, words
from ingest.embed import as_embedded
from ingest.records import Cut, Document
from ingest.store import Store


def of(folder: Path, embedder: Callable) -> dict:
    """The stages as queue.work wants them, for the files in `folder`."""
    return {"parse": lambda db, document: read(db, document, Path(folder)),
            "embed": lambda db, document: embed(db, document, embedder),
            "dates": dates,
            "names": named}


def read(db: Store, document: Document, folder: Path) -> None:
    """Read the document's file and keep its passages. Raises Unreadable when nothing can be
    made of it."""
    began = time.monotonic()
    pages = _Pages(db, document.id)
    parsed = parse.read(folder / document.name, pages.read)
    cuts = extract.marked(chunk.cut(parsed.blocks))
    store.passages.put(db, document.id, cuts, [words.indexed(cut) for cut in cuts])
    store.documents.note(db, document.id, counted=parsed.counted, pages=pages.many, pictures=parsed.pictures)
    _so_far(db, document.id, _read_as_passages(pages.many, parsed.pictures), 0, len(cuts))
    print(f"[ingest] Document {document.id} is read: {len(cuts)} passages"
          + (f" of {pages.many} pages" if pages.many else "")
          + (f", {parsed.pictures} of them pictures" if parsed.pictures else "")
          + f", in {time.monotonic() - began:.1f} s")


def embed(db: Store, document: Document, embedder: Callable) -> bool:
    """Give the next few of the document's passages their vectors. Whether all have one now."""
    left = store.passages.without_vector(db, document.id)
    lot = left[:config.EMBEDDED_AT_ONCE]
    if lot:
        vectors = embedder([as_embedded(document.name, passage.heading, passage.text) for passage in lot])
        store.passages.put_vectors(db, {passage.id: vector for passage, vector in zip(lot, vectors)})
        whole = store.passages.how_many(db).get(document.id, 0)
        _so_far(db, document.id, _read_as_passages(document.pages, document.pictures), whole - len(left) + len(lot), whole)
    return len(left) <= len(lot)


def dates(db: Store, document: Document) -> None:
    """Work out which day each date in the document is, from the document itself (days.py), and
    note it of the spans the passages have. Done again, it gives the same."""
    passages = store.passages.of(db, document.id)
    spans = store.passages.spans_of(db, [passage.id for passage in passages])
    done = days.worked_out([Cut(passage.heading, passage.text, spans=tuple(spans.get(passage.id, ()))) for passage in passages])
    store.passages.put_days(db, {passage.id: cut.spans for passage, cut in zip(passages, done) if cut.spans})
    written = [span for cut in done for span in cut.spans if span.type == extract.DATE]
    print(f"[ingest] Document {document.id}: the day of {sum(span.from_day is not None for span in written)} "
          f"of its {len(written)} dates is worked out")


def named(db: Store, document: Document) -> None:
    """Note which names stand in the document's passages (names.py), and make anew which of all
    the names there are are one thing (entities.py). Done again, it gives the same."""
    passages = store.passages.of(db, document.id)
    spans = store.passages.spans_of(db, [passage.id for passage in passages])
    found = names.of([Cut(passage.heading, passage.text, spans=tuple(spans.get(passage.id, ()))) for passage in passages])
    many = store.things.put(db, document.id, {passage.id: its for passage, its in zip(passages, found) if its})
    things = store.things.every(db)
    linked = entities.links(things)
    store.things.put_links(db, linked)
    print(f"[ingest] Document {document.id}: {many} names stand in it; of the {len(things)} things there are, "
          f"{len(linked)} pair(s) are or may be one")


def _read_as_passages(pages: int, pictures: int) -> float:
    """What reading the pages was worth, in passages embedded."""
    return config.A_PAGE_AS_PASSAGES * (pages - pictures) + config.A_SCANNED_PAGE_AS_PASSAGES * pictures


def _so_far(db: Store, document_id: int, read: float, embedded: int, passages: float) -> None:
    """Note how far the document is: its pages are worth `read`, and `embedded` of `passages`
    have their vectors. Never less than was said, and never that it is whole."""
    now = store.documents.numbered(db, document_id)
    if now is not None and read + passages > 0:
        how_far = round(min(max((read + embedded) / (read + passages), now.progress), config.NOT_YET), 3)
        if how_far != now.progress:
            store.documents.note(db, document_id, progress=how_far)


class _Pages:
    """The pages of one file as they are read: how many there are, and how far that is."""

    def __init__(self, db: Store, document_id: int) -> None:
        self._db, self._document = db, document_id
        self.many = 0                           # how many pages the file has; 0 until one is read, and of a file without
        self._worth = 0.0                       # what the pages read so far were worth, in passages
        self._noted: Optional[float] = None     # when it was last noted how far the file is

    def read(self, read: int, pages: int, scan: bool) -> None:
        """The `read`-th of `pages` is read; `scan`: it was a picture."""
        self.many = pages
        self._worth += config.A_SCANNED_PAGE_AS_PASSAGES if scan else config.A_PAGE_AS_PASSAGES
        now = time.monotonic()
        if self._noted is None or now - self._noted >= config.NOTED_EVERY_S:
            self._noted = now
            to_read = self._worth * pages / max(read, 1)        # the pages to come, taken to be as those so far
            _so_far(self._db, self._document, self._worth, 0, to_read - self._worth + pages * config.PASSAGES_A_PAGE)
