"""
ingest.queue -- What is to be done next, and going on where a process that ended left off.

    seen = queue.look(db, folder, seen)     # the documents made to match the folder
    queue.plan(db)                          # a job for every stage of every document
    queue.work(db, {"parse": ..., "embed": ...})    # the next job that can be done, done

A job is one stage of one document. A stage is done for a file as it is
(its bytes) and for the way the stage is made (config.STAGES): a file that
changes begins again, and so does every file, from a stage whose way has
changed. A stage is begun only when those before it are done.

A process that ended in the middle of a job left it noted as being done.
`recover`, at a process's start, makes it one to be done again, and counts
it: a file that ends the process every time is given up at the third.

What is printed names a document by its number. Not its name, and not a
word of an error's message, which may quote the document.
"""

from __future__ import annotations

import hashlib
import os
import stat
from pathlib import Path
from typing import Callable, Optional

from ingest import config, store
from ingest.records import DONE, ERROR, FAILED, NEW, READY, RUNNING, WAITING, Document, Job, Unreadable
from ingest.store import Store

# What the user is told of a file a stage gave up on.
GIVEN_UP = "it could not be read"


def input_dir(data_dir: Path) -> Path:
    """Where the user's files are, in the data folder `data_dir`."""
    return Path(data_dir) / "input"


def files_in(folder: Path) -> dict:
    """The user's files as they are now, in every folder of `folder` and the folders in those:
    name -> (size, when it was written). A file's name is its path in `folder`
    ("Business/Tax/return.pdf"). What begins with a dot, file or folder, is not the user's."""
    found = {}
    folders = [Path(folder)]
    while folders:
        at = folders.pop()
        try:
            entries = list(os.scandir(at))
        except (FileNotFoundError, NotADirectoryError):
            if at == Path(folder):
                raise
            continue                                    # a folder removed between the listing and the look
        for entry in entries:
            if entry.name.startswith("."):
                continue
            try:                # one look at each: a file can be removed between the listing and the look
                about = entry.stat()
                within = entry.is_dir(follow_symlinks=False)        # (a link to a folder is not walked)
            except FileNotFoundError:
                continue
            if within:
                folders.append(Path(entry.path))
            elif stat.S_ISREG(about.st_mode):
                found[Path(entry.path).relative_to(folder).as_posix()] = (about.st_size, about.st_mtime_ns)
    return found


def look(db: Store, folder: Path, seen: Optional[dict] = None) -> dict:
    """Make the documents match the files in `folder`: one that is gone is forgotten with all
    that was made of it, one that is new or is another than it was begins its work. Returns the
    folder as it is, to be given as `seen` at the next look: with it, a file is taken only when
    it is as it was then, so one that is still being written is left until it is whole."""
    now = files_in(folder)
    gone = [document for document in store.documents.every(db) if document.name not in now]
    for name, about in sorted(now.items()):
        known = store.documents.named(db, name)
        if known and (known.size, known.mtime_ns) == about:
            continue
        if seen is not None and seen.get(name) != about:
            continue                                        # new or still changing: at the next look
        sha256 = _sha256(Path(folder) / name, about)
        if sha256 is None:
            continue                                        # it changed or went while it was read
        if known and known.sha256 == sha256:
            store.documents.same_bytes(db, known.id, *about)        # written again with what it had
            continue
        moved = next((document for document in gone if document.sha256 == sha256), None) if not known else None
        if moved:
            gone.remove(moved)
            store.documents.moved(db, moved.id, name, *about)
            print(f"[ingest] Document {moved.id} was moved or renamed: what was made of it goes with it")
            continue
        document = store.documents.add(db, name, sha256, *about)
        print(f"[ingest] Document {document.id} {'is another than it was' if known else 'has arrived'}: {about[0]} bytes")
    # A document whose file is gone is forgotten; not while a file of its size that is not taken yet may be
    # it, moved: that is taken at the next look, and what was made of the document goes with it.
    waiting = {about[0] for name, about in now.items() if store.documents.named(db, name) is None}
    for document in gone:
        if document.size in waiting:
            continue
        store.documents.forget(db, document.name)
        print(f"[ingest] Document {document.id} is gone, and what was made of it")
    return now


def plan(db: Store, stages: tuple = config.STAGES) -> None:
    """See that every document has a job for every stage, made the way the stage is made now.
    A stage that was done another way is to be done again, and those after it. A document is
    as one that has just arrived when that is a stage it must have passed to be asked about
    (config.FOUND_FROM); one whose later stage is done again is asked about meanwhile, and one
    nothing could be made of stays so."""
    for document in store.documents.every(db):
        noted = {job.stage: job for job in store.jobs.of(db, document.id)}
        again = anew = False
        found = True                            # whether the stage is one it must pass to be asked about
        with db.writing():
            for stage, version in stages:
                if stage == "parse" and config.SHEET_LAYOUT and document.name.lower().endswith(".xlsx"):
                    version += ":sheet:" + config.SHEET_LAYOUT
                if stage == "parse" and config.WORD_LAYOUT and document.name.lower().endswith(".docx"):
                    version += ":word:" + config.WORD_LAYOUT
                if again or stage not in noted or noted[stage].version != version:
                    store.jobs.put(db, Job(document.id, stage, version, WAITING, 0))
                    again, anew = True, anew or found
                found = found and stage != config.FOUND_FROM
            if anew and document.state != NEW:
                store.documents.note(db, document.id, state=NEW, error="", progress=0.0)


def recover(db: Store, mine: set) -> None:
    """At a process's start: the jobs of the stages in `mine` that are noted as being done were
    left so by a process that ended. Each is to be done again, or given up when that was its
    last try."""
    for job in store.jobs.of(db):
        if job.state == RUNNING and job.stage in mine:
            _did_not_end_well(db, job, "the process ended")


def next_job(db: Store, mine: set, stages: tuple = config.STAGES) -> Optional[Job]:
    """The next job of a stage in `mine` that can be done: one that is to be done, of a document
    nothing has failed for, whose stages before it are done. Documents in the order of their
    names, and of each its earliest stage."""
    order = [stage for stage, _ in stages]
    for document_id in store.jobs.unfinished(db, DONE, ERROR):
        noted = {job.stage: job for job in store.jobs.of(db, document_id)}
        for stage in order:
            job = noted.get(stage)
            if job is None or job.state != DONE:
                if job is not None and job.state == WAITING and stage in mine:
                    return job
                break
    return None


def work(db: Store, do: dict, stages: tuple = config.STAGES) -> Optional[Job]:
    """Do the next job that can be done, with `do[stage](db, document)`, and say which it was;
    None when there is none. A stage that returns False has done a part and is called again;
    one that raises Unreadable has given its answer, that nothing can be made of the file; one
    that raises anything else is tried again, MOST_TRIES times in all."""
    job = next_job(db, set(do), stages)
    if job is None:
        return None
    document = store.documents.numbered(db, job.document)
    store.jobs.put(db, Job(job.document, job.stage, job.version, RUNNING, job.tries))
    try:
        whole = do[job.stage](db, document) is not False
    except Unreadable as reason:
        with db.writing():
            if _as_it_was(db, document):
                store.jobs.put(db, Job(job.document, job.stage, job.version, DONE, job.tries))
                store.documents.note(db, document.id, state=ERROR, error=str(reason))
        print(f"[ingest] Document {document.id}: nothing can be made of it")
    except Exception as error:
        with db.writing():
            if _as_it_was(db, document):
                _did_not_end_well(db, job, type(error).__name__)
    else:
        with db.writing():
            if _as_it_was(db, document):
                store.jobs.put(db, Job(job.document, job.stage, job.version, DONE if whole else WAITING, job.tries))
                if whole and job.stage == config.FOUND_FROM:
                    store.documents.note(db, document.id, state=READY, progress=1.0)
                    print(f"[ingest] Document {document.id} can be asked about")
    return job


def _as_it_was(db: Store, document: Document) -> bool:
    """Whether the document is still there and of the same bytes: one that went or changed while
    a stage worked on it has nothing noted of that work."""
    now = store.documents.numbered(db, document.id)
    return now is not None and now.sha256 == document.sha256


def _did_not_end_well(db: Store, job: Job, why: str) -> None:
    tries = job.tries + 1
    given_up = tries >= config.MOST_TRIES
    with db.writing():
        store.jobs.put(db, Job(job.document, job.stage, job.version, FAILED if given_up else WAITING, tries, why))
        if given_up:
            store.documents.note(db, job.document, state=ERROR, error=GIVEN_UP)
    print(f"[ingest] Document {job.document}: {job.stage} did not end well ({why}), try {tries} of {config.MOST_TRIES}"
          + ("; given up" if given_up else ""))


def _sha256(path: Path, about: tuple) -> Optional[str]:
    """What the file's bytes come to; None when it is not as `about` says once it is read."""
    digest = hashlib.sha256()
    try:
        with open(path, "rb") as file:
            for block in iter(lambda: file.read(1 << 20), b""):
                digest.update(block)
        after = os.stat(path)
    except OSError:
        return None
    return digest.hexdigest() if (after.st_size, after.st_mtime_ns) == about else None
