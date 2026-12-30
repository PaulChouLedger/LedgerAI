"""Tests for the ingest's queue (aura/ingest/queue.py): which files there are, and which stage
of which is done next.

The queue and the database run for real, on files in a temporary data
folder. The stages are made up here: one that notes that it was called, one
that falls over, one that says nothing can be made of the file.

Run:  .venv/bin/python -m pytest tests/aura/test_ingest_queue.py -q
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "aura"))

from ingest import config, queue, store                                                         # noqa: E402
from ingest.records import DONE, ERROR, FAILED, NEW, READY, RUNNING, WAITING, Cut, Job, Unreadable   # noqa: E402

STAGES = (("parse", "1"), ("embed", "1"))


@pytest.fixture
def db(tmp_path):
    held = store.Store(tmp_path)
    yield held
    held.close()


@pytest.fixture
def folder(tmp_path):
    made = tmp_path / "input"
    made.mkdir()
    return made


def looked(db, folder):
    """Two looks: a file is taken when it is as it was at the look before."""
    return queue.look(db, folder, queue.look(db, folder, {}))


def states(db):
    return {(store.documents.numbered(db, job.document).name, job.stage): job.state for job in store.jobs.of(db)}


class Stages:
    """Stages that note which document each was called for."""

    def __init__(self):
        self.called = []

    def __getitem__(self, stage):
        return lambda db, document: self.called.append((stage, document.name))

    def __iter__(self):
        return iter(("parse", "embed"))


# --- The folder -------------------------------------------------------------------------------

def test_a_file_is_taken_once_it_has_stayed_the_same_from_one_look_to_the_next(db, folder):
    (folder / "notes.txt").write_text("The plumber is Gareth Pike.")
    seen = queue.look(db, folder, {})
    assert store.documents.every(db) == [], "it may still be being written"
    (folder / "notes.txt").write_text("The plumber is Gareth Pike. His number is 555 0177.")
    seen = queue.look(db, folder, seen)
    assert store.documents.every(db) == [], "it changed since the look before"
    queue.look(db, folder, seen)
    [document] = store.documents.every(db)
    about = os.stat(folder / "notes.txt")
    assert (document.name, document.size, document.mtime_ns, document.state) == ("notes.txt", about.st_size, about.st_mtime_ns, NEW)
    assert len(document.sha256) == 64


def test_with_nothing_said_of_the_look_before_every_file_is_taken_as_it_is(db, folder):
    """For whoever knows the files are whole: the simulation indexes a scenario so."""
    (folder / "notes.txt").write_text("The plumber is Gareth Pike.")
    queue.look(db, folder)
    assert [document.name for document in store.documents.every(db)] == ["notes.txt"]


def test_only_the_users_files_are_taken(db, folder):
    (folder / "notes.txt").write_text("one")
    (folder / ".hidden").write_text("the upload page's own, while a file arrives")
    (folder / "a_folder").mkdir()
    looked(db, folder)
    assert [document.name for document in store.documents.every(db)] == ["notes.txt"]


def test_a_file_that_is_gone_is_forgotten_with_what_was_made_of_it(db, folder, capsys):
    (folder / "notes.txt").write_text("one")
    (folder / "other.txt").write_text("two")
    seen = looked(db, folder)
    document = store.documents.named(db, "notes.txt")
    store.passages.put(db, document.id, [Cut("", "one")])
    (folder / "notes.txt").unlink()
    queue.look(db, folder, seen)
    assert [one.name for one in store.documents.every(db)] == ["other.txt"]
    assert db.read("select count(*) from passages") == [(0,)]
    assert f"[ingest] Document {document.id} is gone" in capsys.readouterr().out


def test_a_file_that_is_another_than_it_was_begins_again(db, folder):
    (folder / "notes.txt").write_text("one")
    seen = looked(db, folder)
    document = store.documents.named(db, "notes.txt")
    queue.plan(db, STAGES)
    stages = Stages()
    while queue.work(db, stages, STAGES):
        pass
    assert store.documents.named(db, "notes.txt").state == READY
    (folder / "notes.txt").write_text("one, and more")
    seen = queue.look(db, folder, seen)
    assert store.documents.named(db, "notes.txt").sha256 == document.sha256, "not until it has stayed the same"
    queue.look(db, folder, seen)
    again = store.documents.named(db, "notes.txt")
    assert again.id == document.id and again.sha256 != document.sha256 and again.state == NEW
    assert store.jobs.of(db) == []
    queue.plan(db, STAGES)
    assert set(states(db).values()) == {WAITING}


def test_a_file_written_again_with_what_it_had_is_not_read_again(db, folder):
    (folder / "notes.txt").write_text("one")
    seen = looked(db, folder)
    queue.plan(db, STAGES)
    while queue.work(db, Stages(), STAGES):
        pass
    before = db.generation()
    os.utime(folder / "notes.txt", ns=(5_000_000_000, 5_000_000_000))
    queue.look(db, folder, queue.look(db, folder, seen))
    document = store.documents.named(db, "notes.txt")
    assert (document.mtime_ns, document.state) == (5_000_000_000, READY)
    assert set(states(db).values()) == {DONE}
    assert db.generation() == before


def test_a_file_that_goes_between_the_listing_and_the_look_is_not_an_error(db, folder, monkeypatch):
    (folder / "notes.txt").write_text("one")
    seen = queue.look(db, folder, {})
    real = queue._sha256
    monkeypatch.setattr(queue, "_sha256", lambda path, about: (path.unlink(), real(path, about))[1])
    queue.look(db, folder, seen)
    assert store.documents.every(db) == []


# --- Folders, and a document moved ------------------------------------------------------------

def test_the_files_in_every_folder_are_taken_each_named_by_its_path(db, folder):
    """The user, 26 December: documents are filed in folders, in folders with no fixed depth."""
    (folder / "Business" / "Tax").mkdir(parents=True)
    (folder / "notes.txt").write_text("one")
    (folder / "Business" / "lease.txt").write_text("two")
    (folder / "Business" / "Tax" / "return.txt").write_text("three")
    (folder / "Business" / ".part").write_text("not his")
    (folder / ".hidden").mkdir()
    (folder / ".hidden" / "notes.txt").write_text("not his either")
    looked(db, folder)
    assert [document.name for document in store.documents.every(db)] == ["Business/Tax/return.txt", "Business/lease.txt", "notes.txt"]


def done(db, folder):
    seen = looked(db, folder)
    queue.plan(db, STAGES)
    stages = Stages()
    while queue.work(db, stages, STAGES):
        pass
    return seen, stages


def test_a_document_moved_to_another_folder_keeps_all_that_was_made_of_it(db, folder, capsys):
    """Reading a long document through took the Orin NX fourteen minutes: a move is not a new document."""
    (folder / "lease.txt").write_text("The lease ends in May.")
    seen, stages = done(db, folder)
    document = store.documents.named(db, "lease.txt")
    store.passages.put(db, document.id, [Cut("", "The lease ends in May.")])
    (folder / "Home").mkdir()
    os.rename(folder / "lease.txt", folder / "Home" / "lease.txt")
    seen = queue.look(db, folder, seen)
    assert store.documents.named(db, "lease.txt") is not None, "not forgotten while the file it may be is not taken"
    queue.look(db, folder, seen)
    moved = store.documents.named(db, "Home/lease.txt")
    assert (moved.id, moved.sha256, moved.state) == (document.id, document.sha256, READY)
    assert store.documents.named(db, "lease.txt") is None
    assert db.read("select count(*) from passages") == [(1,)]
    queue.plan(db, STAGES)
    assert set(states(db).values()) == {DONE}
    assert queue.work(db, stages, STAGES) is None, "nothing is done again"
    out = capsys.readouterr().out
    assert f"Document {document.id} was moved or renamed" in out and "is gone" not in out and "Home" not in out


def test_a_folder_renamed_keeps_every_document_in_it(db, folder):
    (folder / "Business").mkdir()
    (folder / "Business" / "a.txt").write_text("one")
    (folder / "Business" / "b.txt").write_text("two two")
    seen, stages = done(db, folder)
    before = {document.name: document.id for document in store.documents.every(db)}
    os.rename(folder / "Business", folder / "Work")
    queue.look(db, folder, queue.look(db, folder, seen))
    assert {document.name: document.id for document in store.documents.every(db)} == \
        {"Work/a.txt": before["Business/a.txt"], "Work/b.txt": before["Business/b.txt"]}
    queue.plan(db, STAGES)
    assert queue.work(db, stages, STAGES) is None


def test_a_file_gone_and_another_of_its_size_come_is_not_taken_for_it(db, folder):
    (folder / "notes.txt").write_text("one")
    seen, _stages = done(db, folder)
    gone = store.documents.named(db, "notes.txt")
    (folder / "notes.txt").unlink()
    (folder / "other.txt").write_text("two")
    queue.look(db, folder, queue.look(db, folder, seen))
    [come] = store.documents.every(db)
    assert come.name == "other.txt" and come.id != gone.id and come.state == NEW


# --- The jobs ---------------------------------------------------------------------------------

def test_every_document_gets_a_job_for_every_stage_once(db, folder):
    (folder / "notes.txt").write_text("one")
    (folder / "other.txt").write_text("two")
    looked(db, folder)
    queue.plan(db, STAGES)
    assert states(db) == {(name, stage): WAITING for name in ("notes.txt", "other.txt") for stage in ("parse", "embed")}
    store.jobs.put(db, Job(store.documents.named(db, "notes.txt").id, "parse", "1", DONE, 0))
    queue.plan(db, STAGES)
    assert states(db)[("notes.txt", "parse")] == DONE, "a job that is noted is left as it is"


def test_the_stages_of_a_document_are_done_in_their_order_and_the_documents_by_name(db, folder):
    for name in ("b.txt", "a.txt"):
        (folder / name).write_text(name)
    looked(db, folder)
    queue.plan(db, STAGES)
    stages = Stages()
    done = []
    while (job := queue.work(db, stages, STAGES)):
        done.append(job.stage)
    assert stages.called == [("parse", "a.txt"), ("embed", "a.txt"), ("parse", "b.txt"), ("embed", "b.txt")]
    assert done == ["parse", "embed", "parse", "embed"]
    assert set(states(db).values()) == {DONE}
    assert queue.work(db, stages, STAGES) is None


def test_the_next_job_asks_the_store_as_often_with_many_documents_done_as_with_none(db, folder, monkeypatch):
    """With thousands of documents dropped, nearly all are done while the last are worked on: the next
    job is found among those that are not, and every document's jobs are not read for it (a drop of
    5,000 took 1,074 s on the Mac, most of it here, when they were)."""
    for number in range(60):
        (folder / f"done_{number:02d}.txt").write_text(str(number))
    done(db, folder)
    (folder / "zz_new.txt").write_text("new")
    (folder / "aa_failed.txt").write_text("failed")
    looked(db, folder)
    queue.plan(db, STAGES)
    store.documents.note(db, store.documents.named(db, "aa_failed.txt").id, state=ERROR)
    reads = []
    real = db.read
    monkeypatch.setattr(db, "read", lambda *asked: reads.append(asked) or real(*asked))
    job = queue.next_job(db, {"parse", "embed"}, STAGES)
    assert len(reads) <= 2, "one question for the documents that are not done, one for the jobs of the first"
    assert (store.documents.numbered(db, job.document).name, job.stage) == ("zz_new.txt", "parse")


def test_a_document_can_be_asked_about_when_the_stage_that_makes_it_found_is_done(db, folder, capsys):
    (folder / "notes.txt").write_text("one")
    looked(db, folder)
    queue.plan(db, STAGES)
    assert config.FOUND_FROM == "embed"
    queue.work(db, Stages(), STAGES)
    assert store.documents.named(db, "notes.txt").state == NEW
    before = db.generation()
    queue.work(db, Stages(), STAGES)
    document = store.documents.named(db, "notes.txt")
    assert (document.state, document.progress) == (READY, 1.0)
    assert db.generation() != before
    assert f"[ingest] Document {document.id} can be asked about" in capsys.readouterr().out


def test_a_process_does_only_the_stages_it_is_given(db, folder):
    """The ingest's own process does the stages that need no model, and the app those that do."""
    (folder / "notes.txt").write_text("one")
    looked(db, folder)
    queue.plan(db, STAGES)
    called = []
    only_embed = {"embed": lambda db, document: called.append("embed")}
    assert queue.work(db, only_embed, STAGES) is None, "the stage before it is not done"
    queue.work(db, {"parse": lambda db, document: None}, STAGES)
    assert queue.work(db, only_embed, STAGES).stage == "embed"
    assert called == ["embed"]


def test_a_stage_that_has_done_a_part_is_called_again(db, folder):
    """A long file's vectors are made a lot at a time, and the folder is looked at in between."""
    (folder / "notes.txt").write_text("one")
    looked(db, folder)
    queue.plan(db, STAGES)
    parts = []

    def embed(db, document):
        parts.append(len(parts))
        return len(parts) == 3          # False twice: not whole yet

    stages = {"parse": lambda db, document: None, "embed": embed}
    queue.work(db, stages, STAGES)
    for _ in range(2):
        assert queue.work(db, stages, STAGES).stage == "embed"
        assert states(db)[("notes.txt", "embed")] == WAITING
        assert store.documents.named(db, "notes.txt").state == NEW
    queue.work(db, stages, STAGES)
    assert states(db)[("notes.txt", "embed")] == DONE
    assert store.jobs.of(db)[0].tries == 0, "a part done is no failure"


def test_a_workbook_reader_change_only_requeues_workbooks_once(db, folder, monkeypatch):
    for name in ("records.XLSX", "other.pdf"):
        (folder / name).write_text("test")
    looked(db, folder)
    stages = {stage: lambda db, doc: None for stage, _ in config.STAGES}
    monkeypatch.setattr(config, "SHEET_LAYOUT", "", raising=False)
    queue.plan(db)
    while queue.work(db, stages):
        pass
    monkeypatch.setattr(config, "SHEET_LAYOUT", "1")
    queue.plan(db)
    for stage in stages:
        assert states(db)[("records.XLSX", stage)] == WAITING
        assert states(db)[("other.pdf", stage)] == DONE
    assert store.documents.named(db, "other.pdf").state == READY
    assert store.documents.named(db, "records.XLSX").state == NEW
    while queue.work(db, stages):
        pass
    queue.plan(db)
    assert set(states(db).values()) == {DONE}


def test_a_stage_made_another_way_is_done_again_and_those_after_it(db, folder):
    (folder / "notes.txt").write_text("one")
    looked(db, folder)
    queue.plan(db, STAGES)
    while queue.work(db, Stages(), STAGES):
        pass
    queue.plan(db, (("parse", "1"), ("embed", "2")))
    assert states(db) == {("notes.txt", "parse"): DONE, ("notes.txt", "embed"): WAITING}
    assert store.documents.named(db, "notes.txt").state == NEW, "it cannot be asked about until it is made again"
    queue.plan(db, (("parse", "2"), ("embed", "2")))
    assert set(states(db).values()) == {WAITING}
    assert {job.version for job in store.jobs.of(db)} == {"2"}


def test_a_stage_after_the_one_that_makes_it_found_is_done_again_while_the_document_is_asked_about(db, folder):
    """A puck that gets a new stage by an update, or one made another way, has its documents as they
    were while the stage is done for each: only a stage up to config.FOUND_FROM takes them away."""
    (folder / "notes.txt").write_text("one")
    looked(db, folder)
    queue.plan(db, STAGES)
    while queue.work(db, Stages(), STAGES):
        pass
    assert config.FOUND_FROM == "embed" and store.documents.named(db, "notes.txt").state == READY
    later = (*STAGES, ("dates", "1"))
    queue.plan(db, later)
    assert states(db)[("notes.txt", "dates")] == WAITING and states(db)[("notes.txt", "embed")] == DONE
    assert store.documents.named(db, "notes.txt").state == READY, "it is asked about meanwhile"
    both = Stages()
    assert queue.work(db, {**{stage: both[stage] for stage in both}, "dates": both["dates"]}, later).stage == "dates"
    assert both.called == [("dates", "notes.txt")] and store.documents.named(db, "notes.txt").state == READY
    queue.plan(db, (*STAGES, ("dates", "2")))
    assert states(db)[("notes.txt", "dates")] == WAITING and store.documents.named(db, "notes.txt").state == READY
    queue.plan(db, (("parse", "1"), ("embed", "2"), ("dates", "2")))
    assert store.documents.named(db, "notes.txt").state == NEW, "the stage that makes it found is another matter"


def test_a_file_nothing_could_be_made_of_stays_so_when_a_later_stage_is_new(db, folder):
    (folder / "notes.txt").write_text("one")
    looked(db, folder)
    queue.plan(db, STAGES)
    queue.work(db, {"parse": unreadable, "embed": unreadable}, STAGES)
    assert store.documents.named(db, "notes.txt").state == ERROR
    queue.plan(db, (*STAGES, ("dates", "1")))
    assert store.documents.named(db, "notes.txt").state == ERROR
    assert queue.work(db, {"parse": unreadable, "embed": unreadable, "dates": unreadable}, (*STAGES, ("dates", "1"))) is None


# --- What goes wrong --------------------------------------------------------------------------

def unreadable(db, document):
    raise Unreadable("it wants a password")


def falls_over(db, document):
    raise ValueError("The plumber is Gareth Pike")      # a library's message may quote the document


def test_a_file_nothing_can_be_made_of_says_why_and_is_not_tried_again(db, folder, capsys):
    (folder / "locked.pdf").write_text("one")
    (folder / "notes.txt").write_text("two")
    seen = looked(db, folder)
    queue.plan(db, STAGES)
    stages = {"parse": lambda db, document: unreadable(db, document) if document.name == "locked.pdf" else None,
              "embed": lambda db, document: None}
    while queue.work(db, stages, STAGES):
        pass
    locked = store.documents.named(db, "locked.pdf")
    assert (locked.state, locked.error) == (ERROR, "it wants a password")
    assert states(db)[("locked.pdf", "parse")] == DONE, "the stage gave its answer"
    assert states(db)[("locked.pdf", "embed")] == WAITING
    assert store.documents.named(db, "notes.txt").state == READY, "the others are not held up by it"
    # Not at the next look, and not at a start of the process ...
    queue.look(db, folder, seen)
    queue.plan(db, STAGES)
    queue.recover(db, {"parse", "embed"})
    assert queue.work(db, stages, STAGES) is None
    # ... but when the stage is made another way.
    queue.plan(db, (("parse", "2"), ("embed", "1")))
    assert store.documents.named(db, "locked.pdf").state == NEW
    out = capsys.readouterr().out
    assert f"[ingest] Document {locked.id}: nothing can be made of it" in out
    assert "locked" not in out and "password" not in out


def test_a_stage_that_falls_over_is_tried_again_and_then_given_up(db, folder, capsys):
    (folder / "notes.txt").write_text("one")
    seen = looked(db, folder)
    queue.plan(db, STAGES)
    stages = {"parse": falls_over, "embed": lambda db, document: None}
    for tries in range(1, config.MOST_TRIES):
        queue.work(db, stages, STAGES)
        [job] = [job for job in store.jobs.of(db) if job.stage == "parse"]
        assert (job.state, job.tries, job.why) == (WAITING, tries, "ValueError")
        assert store.documents.named(db, "notes.txt").state == NEW
    queue.work(db, stages, STAGES)
    [job] = [job for job in store.jobs.of(db) if job.stage == "parse"]
    assert (job.state, job.tries) == (FAILED, config.MOST_TRIES)
    document = store.documents.named(db, "notes.txt")
    assert (document.state, document.error) == (ERROR, queue.GIVEN_UP)
    assert queue.work(db, stages, STAGES) is None
    queue.plan(db, STAGES)
    assert queue.work(db, stages, STAGES) is None, "not until the file changes or the stage is made another way"
    out = capsys.readouterr().out
    assert f"[ingest] Document {document.id}: parse did not end well (ValueError), try 3 of 3; given up" in out
    # Nothing of the document is in the log: not its name, and not the error's words.
    assert "notes" not in out and "plumber" not in out and "Gareth" not in out
    # A file that changes is tried anew.
    (folder / "notes.txt").write_text("one, mended")
    queue.look(db, folder, queue.look(db, folder, seen))
    queue.plan(db, STAGES)
    assert queue.work(db, {"parse": lambda db, document: None}, STAGES).tries == 0


def test_a_job_a_process_left_in_the_middle_is_done_again_at_the_next_start(db, folder):
    (folder / "notes.txt").write_text("one")
    looked(db, folder)
    queue.plan(db, STAGES)
    document = store.documents.named(db, "notes.txt")
    store.jobs.put(db, Job(document.id, "parse", "1", RUNNING, 0))
    assert queue.work(db, Stages(), STAGES) is None, "nobody takes a job that is being done"
    queue.recover(db, {"embed"})
    assert states(db)[("notes.txt", "parse")] == RUNNING, "it is another process's stage, which may be at it"
    queue.recover(db, {"parse", "embed"})
    [job] = [job for job in store.jobs.of(db) if job.stage == "parse"]
    assert (job.state, job.tries, job.why) == (WAITING, 1, "the process ended")
    assert queue.work(db, Stages(), STAGES).stage == "parse"


def test_a_file_that_ends_the_process_every_time_is_given_up(tmp_path, db, folder):
    """A stage that takes the process with it (a library that ends it, memory that runs out)
    must not do so for ever: each start counts, and the third gives the file up."""
    (folder / "notes.txt").write_text("one")
    (folder / "other.txt").write_text("two")
    looked(db, folder)
    queue.plan(db, STAGES)
    process = ("import os, sys; sys.path.insert(0, sys.argv[1])\n"
               "from pathlib import Path\n"
               "from ingest import queue, store\n"
               "db = store.Store(Path(sys.argv[2]))\n"
               "queue.recover(db, {'parse', 'embed'})\n"
               "def parse(db, document):\n"
               "    if document.name == 'notes.txt':\n"
               "        os._exit(9)\n"
               "while queue.work(db, {'parse': parse, 'embed': lambda db, document: None}):\n"
               "    pass\n")
    codes = [subprocess.run([sys.executable, "-c", process, str(REPO / "aura"), str(tmp_path)]).returncode
             for _ in range(config.MOST_TRIES + 1)]
    assert codes == [9] * config.MOST_TRIES + [0]
    document = store.documents.named(db, "notes.txt")
    assert (document.state, document.error) == (ERROR, queue.GIVEN_UP)
    assert store.documents.named(db, "other.txt").state == READY


def test_work_on_a_file_that_went_or_changed_meanwhile_is_not_noted(db, folder):
    (folder / "notes.txt").write_text("one")
    (folder / "other.txt").write_text("two")
    looked(db, folder)
    queue.plan(db, STAGES)

    def parse(db, document):
        if document.name == "notes.txt":
            store.documents.forget(db, "notes.txt")                     # the user removed it
        else:
            store.documents.add(db, "other.txt", "c" * 64, 9, 9)        # the user sent another
            raise ValueError("of the file as it was")

    assert queue.work(db, {"parse": parse}, STAGES).stage == "parse"
    assert store.documents.named(db, "notes.txt") is None
    queue.work(db, {"parse": parse}, STAGES)
    assert store.jobs.of(db) == [], "the new file's work is planned anew, with no failure counted against it"
    assert store.documents.named(db, "other.txt").state == NEW
