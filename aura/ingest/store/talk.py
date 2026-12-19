"""
ingest.store.talk -- The conversations that were put away: each exchange word for word.

A conversation that has ended is a row of `threads`, and each thing asked in
it with its answer a row of `turns`, in the same file as the documents and
by the same rules: what a turn was given of the documents is kept by the
passages' numbers and never by their text, and a turn's vector is made by
the embedding model the passages' are made by (memory/keep.py).

They are not made of a file, so nothing makes them again: the tables are
not dropped when the file's other tables are made anew (base.py), and they
go when the user has her forget them, or with the file at the reset.
"""

from __future__ import annotations

import json

import numpy as np

from ingest.records import Exchange
from ingest.store.base import Store

_COLUMNS = "id, thread, at, said, answered, given"


def _exchange(row: tuple) -> Exchange:
    return Exchange(at=row[2], said=row[3], answered=row[4], given=tuple(json.loads(row[5])), id=row[0], thread=row[1])


def put(db: Store, title: str, exchanges: list[Exchange]) -> int:
    """A conversation that has ended, with its exchanges in their order. The thread's number."""
    with db.writing() as at:
        thread = at.execute("insert into threads (began, last_turn, title) values (?, ?, ?)",
                            (exchanges[0].at, exchanges[-1].at, title)).lastrowid
        at.executemany("insert into turns (thread, at, said, answered, given) values (?, ?, ?, ?, ?)",
                       [(thread, one.at, one.said, one.answered, json.dumps(list(one.given))) for one in exchanges])
    return thread


def how_many(db: Store) -> tuple[int, int]:
    """(How many conversations are put away, how many exchanges they have)."""
    return db.read("select count(*) from threads")[0][0], db.read("select count(*) from turns")[0][0]


def without_vector(db: Store) -> list[Exchange]:
    """The exchanges that have no vector yet, oldest first."""
    return [_exchange(row) for row in db.read(f"select {_COLUMNS} from turns where vector is null order by id")]


def put_vectors(db: Store, vectors: dict) -> None:
    """exchange -> its vector."""
    with db.writing() as at:
        at.executemany("update turns set vector = ? where id = ?",
                       [(np.asarray(vector, np.float32).tobytes(), turn) for turn, vector in vectors.items()])


def vectors(db: Store) -> tuple[list[int], np.ndarray]:
    """The exchanges that have a vector, oldest first, and the vector of each as a row."""
    rows = db.read("select id, vector from turns where vector is not null order by id")
    if not rows:
        return [], np.zeros((0, 0), np.float32)
    return [row[0] for row in rows], np.vstack([np.frombuffer(row[1], np.float32) for row in rows])


def by_id(db: Store, turns: list[int]) -> list[Exchange]:
    """The exchanges with these numbers, in the order asked; one that is gone is left out."""
    turns = list(turns)
    found = {row[0]: _exchange(row) for row in db.read(
        f"select {_COLUMNS} from turns where id in ({', '.join('?' * len(turns))})", tuple(turns))} if turns else {}
    return [found[turn] for turn in turns if turn in found]


def last(db: Store, most: int) -> list[Exchange]:
    """The last `most` exchanges of the conversation that was put away last, in their order."""
    rows = db.read(f"select {_COLUMNS} from turns where thread = (select max(id) from threads) order by id desc limit ?", (most,))
    return [_exchange(row) for row in reversed(rows)]


def forget(db: Store, turns: list[int]) -> int:
    """These exchanges are forgotten, and a conversation that has none left with them. How many went."""
    turns = list(turns)
    if not turns:
        return 0
    with db.writing() as at:
        gone = at.execute(f"delete from turns where id in ({', '.join('?' * len(turns))})", tuple(turns)).rowcount
        at.execute("delete from threads where id not in (select thread from turns)")
    return gone


def forget_all(db: Store) -> int:
    """Every conversation is forgotten. How many exchanges went."""
    with db.writing() as at:
        gone = at.execute("delete from turns").rowcount
        at.execute("delete from threads")
    return gone


def every(db: Store) -> list[Exchange]:
    """Every exchange that is put away, oldest first."""
    return [_exchange(row) for row in db.read(f"select {_COLUMNS} from turns order by id")]
