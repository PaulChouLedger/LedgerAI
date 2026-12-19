"""
ingest.memory.recall -- What a question is given of earlier conversations.

    recall.nearest(db, vector, most=3, least=0.6)       # the exchanges closest to a question, closest first
    recall.nearest(db, vector, 3, 0.8, apart=True)      # ... of those that were answered with nothing of the documents
    recall.last(db, 3)                                  # the last exchanges of the conversation before this one

An exchange that was put away (memory/keep.py) is found as a passage is: by
how close the embedding model has it to the question. What is found is the
exchange as it was said, with the numbers of the passages it was given
then: whoever answers reads those passages again and takes a figure from
them, never from the answer of that day (aura/llm/engine.py).

Only exchanges that have their vector are found (`keep.embed` makes them).
Nothing is printed here, and nothing of what was said is anywhere but in
what this returns.
"""

from __future__ import annotations

import numpy as np

from ingest import store
from ingest.records import Exchange
from ingest.store import Store


def nearest(db: Store, vector: np.ndarray, most: int, least: float, apart: bool = False) -> list[tuple]:
    """The `most` exchanges closest to the question whose vector is `vector`, closest first,
    each with how close it is: (the exchange, its score); none under `least`. With `apart`,
    only of those that were answered with nothing of the documents: what the documents have is
    read from them."""
    turns, vectors = store.talk.vectors(db)
    if not turns:
        return []
    near = vectors @ np.asarray(vector, np.float32)
    order = [row for row in np.argsort(-near, kind="stable") if near[row] >= least]
    found: list[tuple] = []
    for exchange in store.talk.by_id(db, [turns[row] for row in order]):
        if not (apart and exchange.given):
            found.append((exchange, float(near[turns.index(exchange.id)])))
        if len(found) == most:
            break
    return found


def last(db: Store, most: int) -> list[Exchange]:
    """The last `most` exchanges of the conversation that was put away last, in their order."""
    return store.talk.last(db, most)
