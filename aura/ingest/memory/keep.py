"""
ingest.memory.keep -- A conversation that has ended is put away, each exchange word for word.

    keep.put_away(db, exchanges)        # what was asked and answered, in its order: kept, and how many
    keep.embed(db, embedder)            # the exchanges that have no vector yet are given one
    keep.forget(db, "the boat")         # what speaks of that is forgotten; keep.forget_all(db): everything

An exchange is what the user said and what she answered, when, and the
numbers of the passages she was given for it: never their text, so what a
document says is read from the document whenever it is asked about again
(memory/recall.py). One that was not answered is not kept.

Putting away writes and no more, so whoever answers does not wait for it;
the vectors, by which an exchange is found again as a passage is, are made
after, by the same embedding model (`embed`), of what was asked and what
was answered together.

The thread's title is the first thing asked, cut to TITLE_CHARS. Not done:
the title and two lines written by the model in one narrow call, and the
exchange's dates and names noted as a document's are (the design, 18
December); an exchange is found by its meaning and by nothing else.

Nothing of what was said is printed: counts only.
"""

from __future__ import annotations

from typing import Callable

from ingest import config, store, words
from ingest.records import Exchange
from ingest.store import Store


def put_away(db: Store, exchanges: list[Exchange]) -> int:
    """The conversation `exchanges` were said in has ended. How many of them were kept."""
    kept = [one for one in exchanges if one.said.strip() and one.answered.strip()]
    if not kept:
        return 0
    title = " ".join(kept[0].said.split())
    store.talk.put(db, title if len(title) <= config.TITLE_CHARS else title[:config.TITLE_CHARS - 3].rstrip() + "...", kept)
    return len(kept)


def as_embedded(exchange: Exchange) -> str:
    """What an exchange is found by: what was asked, and what was answered."""
    return f"{exchange.said}\n{exchange.answered}"


def embed(db: Store, embedder: Callable) -> int:
    """Give every exchange that has none its vector. How many that was."""
    waiting = store.talk.without_vector(db)
    for first in range(0, len(waiting), config.TALK_EMBEDDED_AT_ONCE):
        some = waiting[first:first + config.TALK_EMBEDDED_AT_ONCE]
        store.talk.put_vectors(db, dict(zip((one.id for one in some), embedder([as_embedded(one) for one in some]))))
    return len(waiting)


def forget(db: Store, what: str) -> int:
    """The exchanges that speak of `what` are forgotten: those that have half or more of its
    words that say something. How many went."""
    asked = set(words.asked(what))
    gone = [one.id for one in store.talk.every(db)
            if asked and 2 * len(asked & set(words.asked(as_embedded(one)))) >= len(asked)]
    return store.talk.forget(db, gone)


def forget_all(db: Store) -> int:
    """Every conversation is forgotten. How many exchanges went."""
    return store.talk.forget_all(db)
