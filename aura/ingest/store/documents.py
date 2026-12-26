"""
ingest.store.documents -- The files the ingest knows of, and what it has made of each as a whole.
"""

from __future__ import annotations

import json
from typing import Optional

from ingest.records import NEW, Document
from ingest.store.base import Store, changed

_COLUMNS = "id, name, sha256, size, mtime_ns, state, error, kind, kind_sure, counted, progress, pages, pictures"
# What `note` may set of a document.
_NOTED = {"state", "error", "kind", "kind_sure", "counted", "progress", "pages", "pictures"}


def _document(row: tuple) -> Document:
    return Document(*row[:9], json.loads(row[9]), *row[10:])


def every(db: Store) -> list[Document]:
    """Every document, in the order of their names."""
    return [_document(row) for row in db.read(f"select {_COLUMNS} from documents order by name")]


def named(db: Store, name: str) -> Optional[Document]:
    """The document made of the file `name`; None when there is none."""
    rows = db.read(f"select {_COLUMNS} from documents where name = ?", (name,))
    return _document(rows[0]) if rows else None


def numbered(db: Store, document_id: int) -> Optional[Document]:
    """The document with this number; None when it is gone."""
    rows = db.read(f"select {_COLUMNS} from documents where id = ?", (document_id,))
    return _document(rows[0]) if rows else None


def add(db: Store, name: str, sha256: str, size: int, mtime_ns: int) -> Document:
    """The file `name` has arrived, or is another than it was: everything that was made of it
    before is gone, and its work begins again. It keeps its number, since it is the same
    document to whoever spoke of it."""
    with db.writing() as at:
        known = at.execute("select id from documents where name = ?", (name,)).fetchone()
        if known:
            _unmake(at, known[0])
            at.execute("update documents set sha256 = ?, size = ?, mtime_ns = ?, state = ?, error = '', kind = '', "
                       "kind_sure = 0, counted = '{}', progress = 0, pages = 0, pictures = 0 where id = ?", (sha256, size, mtime_ns, NEW, known[0]))
        else:
            at.execute("insert into documents (name, sha256, size, mtime_ns, state) values (?, ?, ?, ?, ?)",
                       (name, sha256, size, mtime_ns, NEW))
        changed(at)
    return named(db, name)


def same_bytes(db: Store, document_id: int, size: int, mtime_ns: int) -> None:
    """The file was written again with what it had: only when it was written is new."""
    with db.writing() as at:
        at.execute("update documents set size = ?, mtime_ns = ? where id = ?", (size, mtime_ns, document_id))


def moved(db: Store, document_id: int, name: str, size: int, mtime_ns: int) -> None:
    """The document's file is now `name`, with the same bytes: moved to another folder or renamed.
    Everything that was made of it stays with it, and nothing is done again."""
    with db.writing() as at:
        at.execute("update documents set name = ?, size = ?, mtime_ns = ? where id = ?", (name, size, mtime_ns, document_id))
        changed(at)


def forget(db: Store, name: str) -> bool:
    """The file `name` is gone: the document and everything made of it. Whether there was one."""
    with db.writing() as at:
        known = at.execute("select id from documents where name = ?", (name,)).fetchone()
        if not known:
            return False
        _unmake(at, known[0])
        at.execute("delete from documents where id = ?", (known[0],))
        changed(at)
    return True


def note(db: Store, document_id: int, **what) -> None:
    """Set of a document its `state`, `error`, `kind`, `kind_sure`, `counted`, `progress`, `pages`
    or `pictures`."""
    unknown = set(what) - _NOTED
    if unknown:
        raise ValueError(f"not something that is noted of a document: {sorted(unknown)}")
    if "counted" in what:
        what["counted"] = json.dumps(what["counted"])
    with db.writing() as at:
        at.execute(f"update documents set {', '.join(f'{key} = ?' for key in what)} where id = ?",
                   (*what.values(), document_id))
        if "state" in what:
            changed(at)


def _unmake(at, document_id: int) -> None:
    """Remove everything that was made of a document: its passages with their words and what
    stands in them, and its jobs."""
    without_words(at, document_id)
    at.execute("delete from passages where document = ?", (document_id,))      # and their spans with them
    at.execute("delete from jobs where document = ?", (document_id,))


def without_words(at, document_id: int) -> None:
    """Remove a document's passages from the search by words (inside a write)."""
    its = "(select id from passages where document = ?)"
    at.execute(f"delete from sentences_fts where passage in {its}", (document_id,))
    at.execute(f"delete from passages_fts where rowid in {its}", (document_id,))
