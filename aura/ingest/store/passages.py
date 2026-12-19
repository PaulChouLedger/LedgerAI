"""
ingest.store.passages -- The passages of the documents: their text, their words, their vectors.
"""

from __future__ import annotations

import json

import numpy as np

from ingest.records import READY, Cut, Indexed, Passage, Span
from ingest.store.base import Store
from ingest.store.documents import without_words

_COLUMNS = "id, document, ord, heading, text, parts"


def _passage(row: tuple) -> Passage:
    return Passage(*row[:5], tuple(tuple(part) for part in json.loads(row[5])))


def put(db: Store, document_id: int, cuts: list[Cut], words: list[Indexed] = ()) -> int:
    """The passages of a document, in its order, in place of those it had. How many. `words` has
    for each what it is looked up by; without it, a passage is looked up by its heading and its
    text as they are, and not by its sentences."""
    with db.writing() as at:
        without_words(at, document_id)
        at.execute("delete from passages where document = ?", (document_id,))
        for order, cut in enumerate(cuts):
            by = words[order] if words else Indexed(cut.heading, cut.text)
            page, paragraph = (cut.parts[0][1], cut.parts[0][2]) if cut.parts else (None, None)
            passage_id = at.execute(
                "insert into passages (document, ord, heading, text, page, paragraph, parts) values (?, ?, ?, ?, ?, ?, ?)",
                (document_id, order, cut.heading, cut.text, page, paragraph, json.dumps(cut.parts))).lastrowid
            at.execute("insert into passages_fts (rowid, heading, text) values (?, ?, ?)", (passage_id, by.heading, by.text))
            at.executemany("insert into sentences_fts (said, passage, heading) values (?, ?, ?)",
                           [(by.heading, passage_id, 1)] * bool(by.heading.strip())
                           + [(said, passage_id, 0) for said in by.sentences])
            at.executemany("insert into spans values (?, ?, ?, ?, ?, ?, ?)",
                           [(passage_id, span.type, span.as_written, span.at, span.from_day, span.to_day, span.sure)
                            for span in cut.spans])
    return len(cuts)


def of(db: Store, document_id: int) -> list[Passage]:
    """A document's passages, in its order."""
    return [_passage(row) for row in db.read(f"select {_COLUMNS} from passages where document = ? order by ord", (document_id,))]


def by_id(db: Store, passage_ids: list[int]) -> list[Passage]:
    """The passages with these numbers, in the order asked; one that is gone is left out."""
    found = {}
    for first in range(0, len(passage_ids), 500):
        some = passage_ids[first:first + 500]
        for row in db.read(f"select {_COLUMNS} from passages where id in ({', '.join('?' * len(some))})", tuple(some)):
            found[row[0]] = _passage(row)
    return [found[passage_id] for passage_id in passage_ids if passage_id in found]


def how_many(db: Store) -> dict:
    """document -> how many passages it is in."""
    return dict(db.read("select document, count(*) from passages group by document"))


def without_vector(db: Store, document_id: int) -> list[Passage]:
    """The passages of a document that have no vector yet, in its order."""
    return [_passage(row) for row in db.read(
        f"select {_COLUMNS} from passages where document = ? and vector is null order by ord", (document_id,))]


def put_vectors(db: Store, vectors: dict) -> None:
    """passage -> its vector."""
    with db.writing() as at:
        at.executemany("update passages set vector = ? where id = ?",
                       [(np.asarray(vector, np.float32).tobytes(), passage_id) for passage_id, vector in vectors.items()])


def vectors(db: Store) -> tuple[list[int], np.ndarray]:
    """The passages that can be found, and the vector of each as a row: those of the documents
    that can be asked about."""
    rows = db.read("select p.id, p.vector from passages p join documents d on d.id = p.document "
                   "where d.state = ? and p.vector is not null order by d.name, p.ord", (READY,))
    if not rows:
        return [], np.zeros((0, 0), np.float32)
    return [row[0] for row in rows], np.vstack([np.frombuffer(row[1], np.float32) for row in rows])


def of_files(db: Store, files: list[str]) -> list[int]:
    """The passages that can be found of the documents with these files' names."""
    files = list(files)
    return [row[0] for row in db.read(
        "select p.id from passages p join documents d on d.id = p.document "
        f"where d.state = ? and d.name in ({', '.join('?' * len(files))})", (READY, *files))] if files else []


_FOUND = "join passages p on p.id = {} join documents d on d.id = p.document where {} match ? and d.state = ?"


def having(db: Store, match: str) -> list[int]:
    """The passages that can be found whose words, heading and text together, fit `match`, which
    is written as SQLite's full-text search reads it."""
    return [row[0] for row in db.read(
        "select passages_fts.rowid from passages_fts " + _FOUND.format("passages_fts.rowid", "passages_fts"), (match, READY))]


def by_sentence(db: Store, match: str) -> list[tuple[int, int, bool, float]]:
    """The sentences of the passages that can be found whose words fit `match`: (the sentence's
    own number, its passage, whether it is the passage's heading, how well it fits). How well
    is SQLite's own figure (BM25) turned round, so more is better: a word counts for more the
    fewer sentences have it, and in a long sentence for less."""
    return [(row[0], row[1], bool(row[2]), -row[3]) for row in db.read(
        "select sentences_fts.rowid, sentences_fts.passage, sentences_fts.heading, bm25(sentences_fts) from sentences_fts "
        + _FOUND.format("sentences_fts.passage", "sentences_fts"), (match, READY))]


def put_days(db: Store, spans: dict) -> None:
    """passage -> its spans with the days of each date worked out: noted of the spans it has."""
    with db.writing() as at:
        at.executemany("update spans set from_day = ?, to_day = ?, sure = ? where passage = ? and at = ? and type = ?",
                       [(span.from_day, span.to_day, span.sure, passage_id, span.at, span.type)
                        for passage_id, its in spans.items() for span in its])


def spans_of(db: Store, passage_ids: list[int]) -> dict:
    """passage -> what stands in it as written, in its order; only of those that have something."""
    found: dict = {}
    for first in range(0, len(passage_ids), 500):
        some = passage_ids[first:first + 500]
        for row in db.read("select passage, type, as_written, at, from_day, to_day, sure from spans "
                           f"where passage in ({', '.join('?' * len(some))}) order by passage, at", tuple(some)):
            found.setdefault(row[0], []).append(Span(*row[1:]))
    return found
