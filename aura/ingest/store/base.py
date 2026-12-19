"""
ingest.store.base -- The database's file, its tables, and a write that is whole or not at all.

One SQLite file, data/embeddings/ingest.db. Two processes use it, the
ingest's own and the app, so it is in WAL mode: one writes while the other
reads, and a reader finds what was there before a write or after it, never
half of one.

The reset erases data/embeddings/ while both processes run. A Store looks
at the file before each use and opens it anew when it is gone or another:
the new one is empty, as the reset meant.
"""

from __future__ import annotations

import os
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from ingest import config

# Every table but `meta`, in an order in which they can be dropped.
TABLES = ("links", "mentions", "things", "jobs", "spans", "sentences_fts", "passages_fts", "passages", "documents")

SCHEMA = (
    """create table documents (
        id integer primary key autoincrement,
        name text not null unique,
        sha256 text not null,
        size integer not null,
        mtime_ns integer not null,
        state text not null,
        error text not null default '',
        kind text not null default '',
        kind_sure real not null default 0,
        counted text not null default '{}',
        pages integer not null default 0,
        pictures integer not null default 0,
        progress real not null default 0)""",
    # `id` is never given twice (autoincrement): what a conversation was given is kept by these
    # numbers, and a number must not come to mean another passage.
    """create table passages (
        id integer primary key autoincrement,
        document integer not null references documents(id) on delete cascade,
        ord integer not null,
        heading text not null,
        text text not null,
        page integer,
        paragraph integer,
        parts text not null default '[]',
        vector blob)""",
    "create index passages_of on passages(document, ord)",
    # The passages' words, for the search by words; a row has its passage's id. Words are held to
    # their stems ("walks" finds "walk") and letters to their plain form ("cafe" finds "café").
    """create virtual table passages_fts using fts5(
        heading, text, tokenize = "porter unicode61 remove_diacritics 2")""",
    # And their sentences' words, a row a sentence, for which passage says the question's words
    # in one sentence; a passage's heading is a row of its own.
    """create virtual table sentences_fts using fts5(
        said, passage unindexed, heading unindexed, tokenize = "porter unicode61 remove_diacritics 2")""",
    """create table spans (
        passage integer not null references passages(id) on delete cascade,
        type text not null,
        as_written text not null,
        at integer not null,
        from_day text,
        to_day text,
        sure real not null default 1)""",
    "create index spans_of on spans(passage)",
    """create table jobs (
        document integer not null references documents(id) on delete cascade,
        stage text not null,
        version text not null,
        state text not null,
        tries integer not null default 0,
        why text not null default '',
        updated real not null,
        primary key (document, stage))""",
)

# The tables that came after the others, by the schema they came with. A file of the schema before
# is given them and keeps what it has: the documents are not read again for a table they do not fill.
ADDED = {3: (
    # A name as the documents write it; `words` is what it is told by (names.words_of), so
    # "Hester Lindqvist's" is "Hester Lindqvist".
    """create table if not exists things (
        id integer primary key autoincrement,
        words text not null unique,
        name text not null,
        kind text not null default '')""",
    """create table if not exists mentions (
        thing integer not null references things(id) on delete cascade,
        passage integer not null references passages(id) on delete cascade,
        as_written text not null,
        at integer not null)""",
    "create index if not exists mentions_of on mentions(thing)",
    "create index if not exists mentions_in on mentions(passage)",
    # Two things that are one, or may be: a row, taken back by deleting it (entities.py).
    """create table if not exists links (
        thing_a integer not null references things(id) on delete cascade,
        thing_b integer not null references things(id) on delete cascade,
        relation text not null,
        sure real not null,
        why text not null,
        primary key (thing_a, thing_b))""",
), 4: (
    # The conversations that have ended (talk.py). They are made of no file, so they are not in
    # TABLES: made anew, the file keeps them.
    """create table if not exists threads (
        id integer primary key autoincrement,
        began text not null,
        last_turn text not null,
        title text not null default '')""",
    # `given`: the numbers of the passages she was given for it, as JSON; never their text.
    """create table if not exists turns (
        id integer primary key autoincrement,
        thread integer not null references threads(id) on delete cascade,
        at text not null,
        said text not null,
        answered text not null,
        given text not null default '[]',
        vector blob)""",
    "create index if not exists turns_of on turns(thread)",
)}


def database(data_dir: Path) -> Path:
    return Path(data_dir) / "embeddings" / config.DATABASE


class Store:
    """The database in `data_dir`. One may be shared by the threads of a process: each has a
    connection of its own."""

    def __init__(self, data_dir: Path) -> None:
        self.path = database(data_dir)
        self._local = threading.local()

    def _held(self) -> sqlite3.Connection:
        """This thread's connection to the file as it is now."""
        held = getattr(self._local, "held", None)       # (the connection, the file it is to)
        if held and getattr(self._local, "depth", 0):
            return held[0]                              # in the middle of a write: it goes on where it began
        if held and held[1] == _which(self.path):
            return held[0]
        if held:
            held[0].close()                             # the file it was to is gone
        self.path.parent.mkdir(parents=True, exist_ok=True)
        at = sqlite3.connect(self.path, timeout=config.BUSY_S, isolation_level=None)
        at.execute("pragma journal_mode = wal")
        at.execute("pragma synchronous = normal")
        at.execute("pragma foreign_keys = on")
        _make(at)
        self._local.held = (at, _which(self.path))
        return at

    def read(self, sql: str, values: tuple = ()) -> list:
        """The rows `sql` finds."""
        return self._held().execute(sql, values).fetchall()

    @contextmanager
    def writing(self) -> Iterator[sqlite3.Connection]:
        """A write that is whole or not at all: everything done on the connection this gives is
        kept when the block ends, and nothing of it when the block raises. One inside another is
        part of the outer one."""
        at = self._held()
        depth = getattr(self._local, "depth", 0)
        if not depth:
            at.execute("begin immediate")
        self._local.depth = depth + 1
        try:
            yield at
        except BaseException:
            self._local.depth = depth
            if not depth:
                at.execute("rollback")
            raise
        self._local.depth = depth
        if not depth:
            at.execute("commit")

    def generation(self) -> int:
        """A number that is another whenever what can be found has changed: a document can now
        be asked about, or no longer. Whoever holds the passages in memory reads them again
        when it is."""
        return int(self.read("select value from meta where key = 'generation'")[0][0])

    def close(self) -> None:
        """Give up this thread's connection."""
        held = getattr(self._local, "held", None)
        if held:
            held[0].close()
            self._local.held = None


def changed(at: sqlite3.Connection) -> None:
    """What can be found has changed (inside a write)."""
    at.execute("update meta set value = value + 1 where key = 'generation'")


# The schemas a file can be brought on from by adding tables: every one since the last that changed a table.
_STEPS_FROM = range(min(ADDED) - 1, config.SCHEMA)


def _which(path: Path):
    """Which file is at `path`: another when it was removed and made again. None when there is none."""
    try:
        about = os.stat(path)
    except FileNotFoundError:
        return None
    return (about.st_dev, about.st_ino)


def _is_made(at: sqlite3.Connection) -> bool:
    """Whether the file has the tables as this code makes them."""
    try:
        made = at.execute("select value from meta where key = 'schema'").fetchone()
    except sqlite3.OperationalError:            # it has no tables at all
        return False
    return made is not None and made[0] == str(config.SCHEMA)


def _make(at: sqlite3.Connection) -> None:
    """The tables, in a file that has none; in one that was made another way, the tables anew.
    A file that has them is only read: whoever opens it to read (the app's threads, one for
    each time the upload page asks) does not wait for the one who is writing."""
    if _is_made(at):
        return
    at.execute("begin immediate")
    try:
        at.execute("create table if not exists meta (key text primary key, value text not null)")
        made = at.execute("select value from meta where key = 'schema'").fetchone()
        if made is not None and made[0].isdigit() and int(made[0]) in _STEPS_FROM:
            for schema in range(int(made[0]) + 1, config.SCHEMA + 1):          # what it lacks, and nothing dropped
                for statement in ADDED[schema]:
                    at.execute(statement)
            at.execute("insert or replace into meta values ('schema', ?)", (str(config.SCHEMA),))
        elif made is None or made[0] != str(config.SCHEMA):
            for table in TABLES:
                at.execute(f"drop table if exists {table}")
            for statement in [*SCHEMA, *(statement for schema in sorted(ADDED) for statement in ADDED[schema])]:
                at.execute(statement)
            # the passages are numbered from the start again: what a conversation was given is none of them
            at.execute("update turns set given = '[]'")
            at.execute("insert or replace into meta values ('schema', ?)", (str(config.SCHEMA),))
            # Not begun again at 0: whoever read the old tables at some number must not find
            # the new ones at the same.
            at.execute("insert into meta values ('generation', 0) on conflict(key) do update set value = value + 1")
    except BaseException:
        at.execute("rollback")
        raise
    at.execute("commit")
