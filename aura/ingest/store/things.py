"""
ingest.store.things -- The names the documents have, where each stands, and which are one thing.
"""

from __future__ import annotations

import json
import re

from ingest.entities import Link, Thing
from ingest.names import words_of
from ingest.records import READY
from ingest.store.base import Store


def put(db: Store, document_id: int, named: dict) -> int:
    """passage -> the Names in it (names.py), for the passages of one document, in place of what
    was noted of that document's. How many names stand in it."""
    with db.writing() as at:
        at.execute("delete from mentions where passage in (select id from passages where document = ?)", (document_id,))
        known = {row[0]: row[1] for row in at.execute("select words, id from things")}
        many = 0
        for passage_id, its in named.items():
            for name in its:
                words = json.dumps(words_of(name.as_written))
                if words not in known:
                    known[words] = at.execute("insert into things (words, name, kind) values (?, ?, ?)",
                                              (words, name.as_written, name.kind)).lastrowid
                at.execute("insert into mentions values (?, ?, ?, ?)", (known[words], passage_id, name.as_written, name.at))
                many += 1
        at.execute("delete from things where id not in (select thing from mentions)")
    return many


def every(db: Store, found_only: bool = False) -> list[Thing]:
    """The things there are, in the order of their numbers, each with the documents that have it;
    `found_only`: those of the documents that can be asked about, and their documents among those."""
    rows = db.read("select t.id, t.name, t.kind, p.document from things t join mentions m on m.thing = t.id "
                   "join passages p on p.id = m.passage join documents d on d.id = p.document "
                   + ("where d.state = ? " if found_only else "") + "group by t.id, p.document order by t.id",
                   (READY,) if found_only else ())
    found: dict = {}
    for thing, name, kind, document in rows:
        found.setdefault(thing, (name, kind, set()))[2].add(document)
    return [Thing(thing, name, kind, frozenset(documents)) for thing, (name, kind, documents) in found.items()]


def put_links(db: Store, links: list[Link]) -> None:
    """The links among the things, in place of those there were."""
    with db.writing() as at:
        at.execute("delete from links")
        at.executemany("insert into links values (?, ?, ?, ?, ?)", [tuple(link) for link in links])


def links(db: Store) -> list[Link]:
    return [Link(*row) for row in db.read("select thing_a, thing_b, relation, sure, why from links order by thing_a, thing_b")]


def mentioned(db: Store, things: list[int]) -> dict:
    """thing -> the passages that have it, of the documents that can be asked about, in the
    order of the files' names and of each file; each passage once."""
    found: dict = {}
    for first in range(0, len(things), 500):
        some = things[first:first + 500]
        for thing, passage in db.read(
                "select m.thing, p.id from mentions m join passages p on p.id = m.passage join documents d on d.id = p.document "
                f"where d.state = ? and m.thing in ({', '.join('?' * len(some))}) group by m.thing, p.id order by d.name, p.ord",
                (READY, *some)):
            found.setdefault(thing, []).append(passage)
    return found


def written_in(db: Store, passages: list[int], things: list[int]) -> dict:
    """thing -> how it is written in `passages`, each way once, in the order it is met."""
    if not passages or not things:
        return {}
    found: dict = {}
    for thing, written in db.read(
            f"select thing, as_written from mentions where passage in ({', '.join('?' * len(passages))}) "
            f"and thing in ({', '.join('?' * len(things))}) order by passage, at", (*passages, *things)):
        if written not in found.setdefault(thing, []):
            found[thing].append(written)
    return found


def whose(db: Store, told_by: list[tuple], passages: list[int]) -> list[str]:
    """The files of the documents that are a thing's own, in the order of their names: the thing
    is told by any of the names `told_by` (each the words of one, names.words_of), and a
    document is its own when one of those names stands in its first passage or all the words
    of one are in its file's name or its first heading. Where no document is, the files that
    `passages`, which have the thing, are of."""
    firsts = db.read("select d.id, d.name, p.heading, p.id from documents d join passages p on p.document = d.id and p.ord = 0 "
                     "where d.state = ? order by d.name", (READY,))
    written = {json.dumps(words) for words in told_by}
    in_first = {row[0] for row in db.read(
        "select p.document from mentions m join things t on t.id = m.thing join passages p on p.id = m.passage "
        f"where p.ord = 0 and t.words in ({', '.join('?' * len(written))})", tuple(sorted(written)))} if written else set()
    whole = [set(words) for words in told_by if words and not any(word.endswith(".") or "@" in word for word in words)]
    own = []
    for document, name, heading, _first in firsts:
        title = set(re.findall(r"[a-z]+", f"{name.rsplit('.', 1)[0]} {heading}".lower()))
        if document in in_first or any(words <= title for words in whole):
            own.append(name)
    if own or not passages:
        return own
    return [row[0] for row in db.read(
        "select distinct d.name from passages p join documents d on d.id = p.document "
        f"where d.state = ? and p.id in ({', '.join('?' * len(passages))}) order by d.name", (READY, *passages))]
