"""Tests for the process that takes the user's files in (aura/ingest/run.py).

`Ingest` runs here with a stand-in for the embedding model. The process itself is run as the
unit runs it, by the path of its file, in a copy of the package with a stand-in for the
sentence-transformers package that says when the model is loaded.

Run:  .venv/bin/python -m pytest tests/aura/test_ingest_run.py -q
"""

import os
import re
import shutil
import signal
import sqlite3
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

from ingest_stand_ins import REPO, Words, put

from ingest import config, run, store               # noqa: E402
from ingest.records import ERROR, NEW, READY        # noqa: E402

PLUMBER = "The plumber is Gareth Pike, 555 0177."


def states(db) -> dict:
    return {document.name: document.state for document in store.documents.every(db)}


# --- In step with the folder ------------------------------------------------------------------

def test_it_makes_the_folder_the_files_are_put_in(tmp_path):
    ingest = run.Ingest(tmp_path / "data", Words())
    assert run.input_dir(tmp_path / "data") == tmp_path / "data" / "input" and (tmp_path / "data" / "input").is_dir()
    ingest.close()


def test_a_file_is_taken_at_the_second_look_that_finds_it_as_it_was(tmp_path):
    """One that is still being written is left until it is whole."""
    ingest = run.Ingest(tmp_path, Words())
    ingest.look()
    put(tmp_path, "notes.txt", "The plumber is")
    ingest.look()
    assert states(ingest.db) == {}
    put(tmp_path, "notes.txt", PLUMBER)
    ingest.look()
    assert states(ingest.db) == {}, "it changed since the look before"
    ingest.look()
    assert states(ingest.db) == {"notes.txt": NEW}
    assert ingest.work() is True and states(ingest.db) == {"notes.txt": READY}
    assert ingest.work() is False
    ingest.close()


def test_at_once_takes_every_file_that_is_there_whole(tmp_path):
    put(tmp_path, "notes.txt", PLUMBER)
    put(tmp_path, "empty.txt", "")
    ingest = run.Ingest(tmp_path, Words())
    ingest.sync()
    assert states(ingest.db) == {"empty.txt": ERROR, "notes.txt": READY}
    assert store.documents.named(ingest.db, "empty.txt").error == "there is no text in it"
    ingest.close()


def test_a_file_in_a_folder_is_read_and_moved_it_is_not_read_again(tmp_path):
    (tmp_path / "input" / "Home" / "Repairs").mkdir(parents=True)
    put(tmp_path, "Home/Repairs/notes.txt", PLUMBER)
    ingest = run.Ingest(tmp_path, Words())
    ingest.sync()
    assert states(ingest.db) == {"Home/Repairs/notes.txt": READY}
    document = store.documents.named(ingest.db, "Home/Repairs/notes.txt")
    passages = [passage.id for passage in store.passages.of(ingest.db, document.id)]
    os.rename(tmp_path / "input" / "Home", tmp_path / "input" / "House")
    ingest.sync()
    assert states(ingest.db) == {"House/Repairs/notes.txt": READY}
    moved = store.documents.named(ingest.db, "House/Repairs/notes.txt")
    assert moved.id == document.id and [passage.id for passage in store.passages.of(ingest.db, moved.id)] == passages
    assert ingest.work() is False
    ingest.close()


def test_a_file_that_is_removed_is_forgotten_and_one_that_changes_is_read_again(tmp_path):
    put(tmp_path, "notes.txt", PLUMBER)
    put(tmp_path, "garden.txt", "The gardener is Wim Okoro.")
    ingest = run.Ingest(tmp_path, Words())
    ingest.sync()
    (tmp_path / "input" / "garden.txt").unlink()
    put(tmp_path, "notes.txt", "The plumber is Dev Okafor now, and the roofer is Halden.")
    ingest.sync()
    assert states(ingest.db) == {"notes.txt": READY}
    document = store.documents.named(ingest.db, "notes.txt")
    assert [passage.text for passage in store.passages.of(ingest.db, document.id)] == [
        "The plumber is Dev Okafor now, and the roofer is Halden."]
    assert ingest.db.read("select count(*) from passages") == [(1,)]
    ingest.close()


def test_work_is_left_off_when_it_is_told_to(tmp_path):
    """Between two jobs: the process looks at the folder again, and ends when it is told to."""
    for number in range(3):
        put(tmp_path, f"notes{number}.txt", PLUMBER)
    ingest = run.Ingest(tmp_path, Words())
    ingest.look(), ingest.look()
    asked = iter([False, False, True])
    assert ingest.work(lambda: next(asked)) is True
    done = ingest.db.read("select count(*) from jobs where state = 'done'")[0][0]
    assert done == 2
    ingest.close()


def test_a_job_the_process_before_left_in_the_middle_is_done_again(tmp_path, capsys):
    put(tmp_path, "notes.txt", PLUMBER)
    first = run.Ingest(tmp_path, Words())
    first.look(), first.look()
    with first.db.writing() as at:
        at.execute("update jobs set state = 'running' where stage = 'parse'")       # as a process that ended left it
    first.close()
    second = run.Ingest(tmp_path, Words())
    assert "parse did not end well (the process ended), try 1 of 3" in capsys.readouterr().out
    second.sync()
    assert states(second.db) == {"notes.txt": READY}
    second.close()


def test_the_embedding_model_is_not_made_for_a_folder_with_nothing_new(tmp_path, monkeypatch):
    """A process that is given no document to embed never holds the model."""
    made = []
    monkeypatch.setattr(run, "Embedder", lambda: made.append(1) or Words())
    ingest = run.Ingest(tmp_path)
    ingest.sync()
    assert made == [1] and ingest.embedder.texts == [] and ingest.embedder.used_at is None
    ingest.close()


def test_the_data_folder_is_found_from_where_the_file_is():
    """The unit runs the file by its path, with no word of where the data is."""
    assert run.DATA_DIR == REPO / "data"


def test_nothing_of_a_document_is_printed(tmp_path, capsys):
    put(tmp_path, "pike_the_plumber.txt", PLUMBER)
    put(tmp_path, "odd.xyz", PLUMBER)
    ingest = run.Ingest(tmp_path, Words())
    ingest.sync()
    (tmp_path / "input" / "pike_the_plumber.txt").unlink()
    ingest.sync()
    ingest.close()
    printed = capsys.readouterr().out
    assert printed.count("[ingest] Document ") == printed.count("\n") >= 5
    for word in ("pike", "plumber", "Gareth", "555", "odd", "xyz"):
        assert word not in printed, printed


# --- The process ------------------------------------------------------------------------------

class Service:
    """The ingest as the unit runs it, in a copy of the package. `settings` gives constants of
    config.py other values."""

    def __init__(self, tmp_path: Path, settings: dict = {}) -> None:
        package = tmp_path / "repo" / "aura" / "ingest"
        shutil.copytree(REPO / "aura" / "ingest", package, ignore=shutil.ignore_patterns("__pycache__"))
        text = (package / "config.py").read_text()
        for name, value in settings.items():
            text, replaced = re.subn(rf"^{name} = .*$", f"{name} = {value}", text, flags=re.M)
            assert replaced == 1, name
        (package / "config.py").write_text(text)
        stand_ins = tmp_path / "stand_ins"
        stand_ins.mkdir()
        (stand_ins / "sentence_transformers.py").write_text(textwrap.dedent("""
            import pathlib
            import queue
            from queue import Queue                     # as torch does, which the real one imports
            import numpy
            (pathlib.Path(__file__).parent / "queue_was").write_text(queue.__file__)
            class SentenceTransformer:
                def __init__(self, name, **how):
                    print(f"stand-in model {name} {sorted(how.items())}", flush=True)
                def encode(self, texts, **how):
                    return numpy.ones((len(texts), 4), numpy.float32) / 2
        """))
        self.queue_was = stand_ins / "queue_was"
        self.data = tmp_path / "repo" / "data"
        self.log = tmp_path / "service.log"
        with open(self.log, "w") as log:
            self.process = subprocess.Popen(
                [sys.executable, "-u", str(package / "run.py")], cwd="/", stdout=log, stderr=subprocess.STDOUT,
                env={**os.environ, "PYTHONPATH": str(stand_ins), "PYTHONDONTWRITEBYTECODE": "1"})
        self.watching = f"[ingest] Watching {self.data / 'input'}"
        self.until(lambda: (self.data / "input").is_dir())

    def lines(self) -> list:
        return self.log.read_text().splitlines()

    def until(self, happened) -> None:
        deadline = time.monotonic() + 30
        while not happened():
            assert time.monotonic() < deadline and self.process.poll() is None, "\n".join(self.lines())
            time.sleep(0.05)

    def ready(self) -> set:
        """The documents that can be asked about, read as another process reads them."""
        try:
            with sqlite3.connect(f"file:{store.database(self.data)}?mode=ro", uri=True) as at:
                return {name for name, in at.execute("select name from documents where state = 'ready'")}
        except sqlite3.OperationalError:
            return set()

    def stop(self) -> int:
        self.process.send_signal(signal.SIGTERM)
        return self.process.wait(timeout=15)


@pytest.fixture
def service(tmp_path, request):
    service = Service(tmp_path, getattr(request, "param", {"POLL_S": 0.1}))
    yield service
    service.process.kill()
    service.process.wait()


LOADED = f"stand-in model {config.EMBEDDING_MODEL} [('device', 'cpu'), ('local_files_only', True)]"
AGAIN = "[ingest] Starting again without the embedding model, to give its memory back"


def test_the_process_takes_in_what_arrives_until_it_is_told_to_stop(service):
    put(service.data, "notes.txt", PLUMBER)
    service.until(lambda: service.ready() == {"notes.txt"})
    assert service.stop() == 0
    lines = service.lines()
    assert lines[0] == service.watching and lines[-1] == "[ingest] Stopped"
    assert lines[1] == "[ingest] Document 1 has arrived: 37 bytes"
    assert lines[2].startswith("[ingest] Document 1 is read: 1 passages, in ")
    assert lines[3:5] == [LOADED, "[ingest] Document 1 can be asked about"]
    assert AGAIN not in lines, "the model is kept for a minute"


def test_started_as_the_unit_starts_it_the_standard_librarys_queue_is_not_hidden_by_the_packages(service):
    """Started as a script, Python puts the script's folder ahead of the standard library, and
    ingest/queue.py was then the "queue" torch imports: on the Orin NX on 20 December every embed
    ended in ImportError, and no document could be asked about."""
    put(service.data, "notes.txt", PLUMBER)
    service.until(lambda: service.ready() == {"notes.txt"})
    import queue
    assert service.queue_was.read_text() == queue.__file__
    assert "ingest" not in Path(service.queue_was.read_text()).parts


def test_the_process_can_be_stopped_as_soon_as_it_says_it_is_watching(tmp_path):
    """The line is what tells whoever started it that it is there: it has arranged to be told
    to stop before it says so."""
    service = Service(tmp_path)
    try:
        service.until(lambda: service.lines()[:1] == [service.watching])
        assert service.stop() == 0, "it ended by itself, not by the signal"
        assert service.lines()[-1] == "[ingest] Stopped"
    finally:
        service.process.kill()


def test_it_stops_within_a_moment_though_it_looks_only_now_and_then(tmp_path):
    service = Service(tmp_path, {"POLL_S": 20.0})
    try:
        service.until(lambda: service.lines()[:1] == [service.watching])
        time.sleep(0.5)                                 # it is in its wait between two looks
        began = time.monotonic()
        assert service.stop() == 0 and time.monotonic() - began < 3
        assert service.lines()[-1] == "[ingest] Stopped"
    finally:
        service.process.kill()


@pytest.mark.parametrize("service", [{"POLL_S": 0.1, "MODEL_KEPT_S": 0.5}], indirect=True)
def test_the_process_gives_the_embedding_model_up_when_it_has_not_been_used_for_a_while(service):
    """It starts again as the same process, so the memory the model took is the system's again,
    and systemd sees no restart."""
    time.sleep(1)
    assert service.lines() == [service.watching], "nothing was embedded: there is nothing to give up"
    pid = service.process.pid
    put(service.data, "notes.txt", PLUMBER)
    service.until(lambda: AGAIN in service.lines())
    service.until(lambda: service.lines().count(service.watching) == 2)
    assert service.process.poll() is None and service.process.pid == pid
    assert service.ready() == {"notes.txt"}, "what it made is there for the one that follows"

    time.sleep(1)
    assert service.lines().count(AGAIN) == 1 and service.lines().count(LOADED) == 1, "nothing was loaded again"
    put(service.data, "garden.txt", "The gardener is Wim Okoro.")
    service.until(lambda: service.lines().count(service.watching) == 3)
    assert service.ready() == {"garden.txt", "notes.txt"} and service.lines().count(LOADED) == 2
    assert service.stop() == 0 and service.lines()[-1] == "[ingest] Stopped"


@pytest.mark.parametrize("service", [{"POLL_S": 0.1, "MODEL_KEPT_S": 1.5}], indirect=True)
def test_documents_that_arrive_one_after_the_other_share_one_load_of_the_model(service):
    for number in range(5):                     # over about two seconds, each within the time the model is kept
        put(service.data, f"notes{number}.txt", f"{PLUMBER} Note {number}.")
        service.until(lambda: f"notes{number}.txt" in service.ready())
        time.sleep(0.2)
    lines = service.lines()
    assert lines.count(LOADED) == 1 and AGAIN not in lines
    service.until(lambda: AGAIN in service.lines())


def test_a_process_that_is_killed_in_the_middle_leaves_a_store_the_next_one_goes_on_from(tmp_path):
    service = Service(tmp_path, {"POLL_S": 0.1})
    try:
        put(service.data, "notes.txt", PLUMBER)
        service.until(lambda: service.ready() == {"notes.txt"})
        put(service.data, "garden.txt", "The gardener is Wim Okoro.")
        service.process.kill()
        service.process.wait()
    finally:
        service.process.kill()
    ingest = run.Ingest(service.data, Words())
    ingest.sync()
    assert states(ingest.db) == {"garden.txt": READY, "notes.txt": READY}
    ingest.close()
