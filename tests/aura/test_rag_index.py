"""Tests for the index of the user's documents: the ingest that writes it
(aura/rag/ingest.py, aura/rag/index.py) and the search that reads it
(aura/rag/search.py).

The ingest and the search run for real, on real files in a temporary data
folder. What is stood in for is the embedding model: here a text's vector
says which words it has, so two texts are close when they share words. That
is enough to show which passages are in the index and that the closest come
first; how well the real model finds the passage a question is about is
measured with tools/simulate/ask.py, not here.

Run:  .venv/bin/python -m pytest tests/aura/test_rag_index.py -q
"""

import json
import os
import re
import signal
import subprocess
import sys
import textwrap
import time
import types
import zlib
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "aura"))

from rag import index as index_module, ingest as ingest_module, search as search_module   # noqa: E402
from rag.index import Index, index_file                                                   # noqa: E402
from rag.ingest import Ingest                                                             # noqa: E402
from rag.search import Found, Search                                                      # noqa: E402


def words_vector(texts: list) -> np.ndarray:
    vectors = np.zeros((len(texts), 256), np.float32)
    for row, text in enumerate(texts):
        for word in re.findall(r"[a-z0-9]+", text.lower()):
            vectors[row, zlib.crc32(word.encode()) % 256] += 1
    return vectors / np.maximum(np.linalg.norm(vectors, axis=1, keepdims=True), 1e-9)


@pytest.fixture
def embedder(monkeypatch):
    """The stand-in embedding model, in place of the real one for the ingest
    and the search. `loaded` counts how often it was loaded, `texts` is
    everything it was given."""
    class Words:
        loaded = 0
        texts: list = []

        def __init__(self) -> None:
            Words.loaded += 1

        def __call__(self, texts: list) -> np.ndarray:
            Words.texts += texts
            return words_vector(texts)

    monkeypatch.setattr(ingest_module, "Embedder", Words)
    monkeypatch.setattr(search_module, "Embedder", Words)
    return Words


@pytest.fixture
def data(tmp_path) -> Path:
    (tmp_path / "input").mkdir()
    return tmp_path


def put(data: Path, name: str, text: str) -> Path:
    path = data / "input" / name
    path.write_text(text)
    return path


def indexed(data: Path) -> dict:
    """What the index on disk holds: file -> the texts of its passages."""
    held: dict = {}
    for passage in Index.load(index_file(data)).passages:
        held.setdefault(passage["file"], []).append(passage["text"])
    return held


PLUMBER = "Tradespeople\n\nThe plumber is Dev Okafor, 555 0177.\n"
ALARM = "Alarm\n\nThe burglar alarm is by the front door. The code is 2749.\n"


# --- the ingest ------------------------------------------------------------------

def test_a_new_file_is_indexed_once_it_has_stayed_the_same_from_one_look_to_the_next(data, embedder, capsys):
    ingest = Ingest(data)
    put(data, "notes.txt", PLUMBER)
    assert ingest.sync() is False and not index_file(data).exists(), "seen once: it may still be arriving"
    assert ingest.sync() is True
    assert indexed(data) == {"notes.txt": ["The plumber is Dev Okafor, 555 0177."]}
    assert ingest.sync() is False, "nothing changed"
    said, summed = capsys.readouterr().out.splitlines()
    # with the time it took: on the board that is how long a document takes
    assert re.fullmatch(r"\[ingest\] Indexed notes\.txt: 1 passages in \d+\.\d s", said)
    assert summed == "[ingest] The index has 1 passages of 1 documents"


def test_a_file_still_being_written_is_left_until_it_is_whole(data, embedder):
    ingest = Ingest(data)
    path = put(data, "notes.txt", "Tradespeople\n\nThe plumber is")
    ingest.sync()
    path.write_text(PLUMBER)                    # more of it has arrived
    assert ingest.sync() is False and indexed(data) == {}
    assert ingest.sync() is True
    assert indexed(data) == {"notes.txt": ["The plumber is Dev Okafor, 555 0177."]}


def test_without_waiting_every_file_is_read_as_it_is(data, embedder):
    put(data, "notes.txt", PLUMBER)
    put(data, "alarm.txt", ALARM)
    ingest = Ingest(data)
    assert ingest.sync(settled_only=False) is True
    assert set(indexed(data)) == {"notes.txt", "alarm.txt"} and ingest.passages() == 2


def test_a_changed_file_is_read_again_and_what_it_said_before_is_gone(data, embedder):
    ingest = Ingest(data)
    path = put(data, "notes.txt", PLUMBER)
    put(data, "alarm.txt", ALARM)
    ingest.sync(settled_only=False)
    path.write_text("Tradespeople\n\nThe plumber is Ines Park, 555 0101.\n\nThe electrician is Marta.\n")
    ingest.sync()
    assert ingest.sync() is True
    assert indexed(data) == {"alarm.txt": ["The burglar alarm is by the front door. The code is 2749."],
                             "notes.txt": ["The plumber is Ines Park, 555 0101.\nThe electrician is Marta."]}
    stored = Index.load(index_file(data))
    assert len(stored.passages) == len(stored.vectors) == 2
    for passage, vector in zip(stored.passages, stored.vectors):
        assert np.allclose(vector, words_vector([index_module.as_embedded(**passage)])[0]), "each passage keeps its own vector"


def test_a_deleted_file_is_forgotten_with_its_passages(data, embedder, capsys):
    ingest = Ingest(data)
    path = put(data, "notes.txt", PLUMBER)
    put(data, "alarm.txt", ALARM)
    ingest.sync(settled_only=False)
    capsys.readouterr()
    path.unlink()
    assert ingest.sync() is True, "at the first look: there is nothing to wait for"
    assert set(indexed(data)) == {"alarm.txt"} and ingest.passages() == 1
    assert capsys.readouterr().out.splitlines() == ["[ingest] Forgot notes.txt",
                                                    "[ingest] The index has 1 passages of 1 documents"]
    assert "notes.txt" not in Index.load(index_file(data)).files


def test_a_file_deleted_while_the_ingest_was_not_running_is_forgotten_when_it_starts(data, embedder):
    Ingest(data).sync(settled_only=False)
    path = put(data, "notes.txt", PLUMBER)
    Ingest(data).sync(settled_only=False)
    path.unlink()
    Ingest(data).sync()
    assert indexed(data) == {}


def test_a_file_nothing_can_be_made_of_is_said_once_and_tried_again_when_it_changes(data, embedder, capsys):
    ingest = Ingest(data)
    path = put(data, "scan.md", "\n\n")
    put(data, "photo.jpg", "not a document")
    put(data, "notes.txt", PLUMBER)
    ingest.sync(settled_only=False)
    out = capsys.readouterr().out
    assert "[ingest] Cannot use scan.md: there is no text in it" in out
    assert "[ingest] Cannot use photo.jpg: .jpg is not a kind of file that is read" in out
    assert ingest.unreadable() == {"scan.md": "there is no text in it",
                                   "photo.jpg": ".jpg is not a kind of file that is read"}
    assert set(indexed(data)) == {"notes.txt"}

    assert ingest.sync() is False and ingest.sync() is False
    assert capsys.readouterr().out == "", "not tried again, not said again"
    assert Ingest(data).unreadable().keys() == {"scan.md", "photo.jpg"}, "nor after a restart"

    path.write_text("# Scan\n\nNow it has words.\n")
    ingest.sync()
    ingest.sync()
    assert indexed(data)["scan.md"] == ["Now it has words."] and ingest.unreadable().keys() == {"photo.jpg"}


def test_hidden_files_and_folders_are_not_documents(data, embedder):
    put(data, ".DS_Store", "x")
    put(data, "._notes.txt", PLUMBER)
    (data / "input" / "folder").mkdir()
    (data / "input" / "folder" / "inside.txt").write_text(PLUMBER)
    ingest = Ingest(data)
    assert ingest.sync(settled_only=False) is False
    assert ingest.unreadable() == {} and not index_file(data).exists()


def test_a_file_moved_into_the_folder_is_indexed(data, embedder):
    """The upload page writes a file elsewhere and moves it in when it is whole."""
    ingest = Ingest(data)
    ingest.sync()
    elsewhere = data / "upload-1234.part"
    elsewhere.write_text(PLUMBER)
    past = time.time() - 3600
    os.utime(elsewhere, (past, past))           # a move keeps the time the file was written
    os.replace(elsewhere, data / "input" / "notes.txt")
    ingest.sync()
    ingest.sync()
    assert set(indexed(data)) == {"notes.txt"}


def test_only_what_changed_is_embedded_and_the_model_is_loaded_only_for_that(data, embedder):
    ingest = Ingest(data)
    ingest.sync()
    assert embedder.loaded == 0, "nothing to embed: the model is not loaded"
    put(data, "notes.txt", PLUMBER)
    ingest.sync(settled_only=False)
    assert embedder.loaded == 1 and len(embedder.texts) == 1

    put(data, "alarm.txt", ALARM)
    ingest.sync(settled_only=False)
    assert embedder.loaded == 1 and len(embedder.texts) == 2, "notes.txt was not embedded again"

    again = Ingest(data)                        # the service restarts
    again.sync(settled_only=False)
    again.sync()
    assert embedder.loaded == 1 and len(embedder.texts) == 2, "what is in the index is not embedded again"
    assert set(indexed(data)) == {"notes.txt", "alarm.txt"}


def test_a_passage_is_embedded_under_the_name_of_its_file_and_its_heading(data, embedder):
    put(data, "car_insurance-2026.md", "# Deductibles\n\nYou pay the first 500 dollars.\n")
    put(data, "notes.txt", "The code is 2749.\n")
    Ingest(data).sync(settled_only=False)
    assert sorted(embedder.texts) == ["car insurance 2026: Deductibles\nYou pay the first 500 dollars.",
                                      "notes\nThe code is 2749."]
    assert indexed(data)["car_insurance-2026.md"] == ["You pay the first 500 dollars."], "the passage itself is kept as it is"
    assert Index.load(index_file(data)).passages[0] == {
        "file": "car_insurance-2026.md", "heading": "Deductibles", "text": "You pay the first 500 dollars."}


def test_the_index_is_one_file_replaced_whole(data, embedder, monkeypatch):
    ingest = Ingest(data)
    put(data, "notes.txt", PLUMBER)
    ingest.sync(settled_only=False)
    folder = index_file(data).parent
    assert [path.name for path in folder.iterdir()] == ["index.npz"]
    before = index_file(data).read_bytes()

    def fails(*_args, **_kwargs):
        raise OSError("No space left on device")
    monkeypatch.setattr(index_module.np, "savez", fails)
    put(data, "alarm.txt", ALARM)
    with pytest.raises(OSError):
        ingest.sync(settled_only=False)
    assert [path.name for path in folder.iterdir()] == ["index.npz"], "nothing half-written is left"
    assert index_file(data).read_bytes() == before, "the index is as it was"


def test_the_index_file_holds_no_code(data, embedder):
    put(data, "notes.txt", PLUMBER)
    Ingest(data).sync(settled_only=False)
    with np.load(index_file(data), allow_pickle=False) as stored:
        assert sorted(stored.files) == ["about", "vectors"]
        about = json.loads(str(stored["about"]))
        assert stored["vectors"].dtype == np.float32 and stored["vectors"].shape == (1, 256)
    assert about["made"] == {"model": index_module.EMBEDDING_MODEL, "way": index_module.MADE_THE_WAY}
    assert about["files"]["notes.txt"].keys() == {"size", "mtime_ns"}


def test_an_index_made_with_another_model_is_made_again(data, embedder, monkeypatch, capsys):
    put(data, "notes.txt", PLUMBER)
    Ingest(data).sync(settled_only=False)
    assert len(embedder.texts) == 1
    monkeypatch.setattr(index_module, "EMBEDDING_MODEL", "another/model")
    capsys.readouterr()
    ingest = Ingest(data)
    assert "index.npz was made with" in capsys.readouterr().out
    ingest.sync(settled_only=False)
    assert len(embedder.texts) == 2 and set(indexed(data)) == {"notes.txt"}


def test_the_embedding_model_is_loaded_from_the_board_and_never_fetched(monkeypatch):
    loaded = []

    class SentenceTransformer:
        def __init__(self, name, **how):
            loaded.append((name, how))

        def encode(self, texts, **how):
            loaded.append(how)
            return [[0.6, 0.8]] * len(texts)

    monkeypatch.setitem(sys.modules, "sentence_transformers", types.SimpleNamespace(SentenceTransformer=SentenceTransformer))
    vectors = index_module.Embedder()(["one", "two"])
    assert loaded == [(index_module.EMBEDDING_MODEL, {"device": "cpu", "local_files_only": True}),
                      {"normalize_embeddings": True, "show_progress_bar": False}]
    assert vectors.dtype == np.float32 and vectors.shape == (2, 2)


def test_the_service_indexes_what_arrives_until_it_is_told_to_stop(tmp_path):
    """The unit runs the file by its path: it finds the app and the data folder from where it is."""
    rag = tmp_path / "repo" / "aura" / "rag"
    rag.mkdir(parents=True)
    for file in (REPO / "aura" / "rag").glob("*.py"):
        (rag / file.name).write_text(file.read_text())
    stand_ins = tmp_path / "stand_ins"
    stand_ins.mkdir()
    (stand_ins / "sentence_transformers.py").write_text(textwrap.dedent("""
        import numpy
        class SentenceTransformer:
            def __init__(self, name, **how):
                print(f"stand-in model {name} {sorted(how.items())}", flush=True)
            def encode(self, texts, **how):
                return numpy.ones((len(texts), 4), numpy.float32) / 2
    """))
    service = subprocess.Popen([sys.executable, "-u", str(rag / "ingest.py")], cwd="/", text=True,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               env={**os.environ, "PYTHONPATH": str(stand_ins), "PYTHONDONTWRITEBYTECODE": "1"})
    try:
        data = tmp_path / "repo" / "data"
        deadline = time.time() + 30
        while not (data / "input").is_dir():
            assert time.time() < deadline and service.poll() is None
            time.sleep(0.05)
        put(data, "notes.txt", PLUMBER)
        while not index_file(data).exists():
            assert time.time() < deadline and service.poll() is None
            time.sleep(0.05)
        assert indexed(data) == {"notes.txt": ["The plumber is Dev Okafor, 555 0177."]}
        service.send_signal(signal.SIGTERM)
        out, _ = service.communicate(timeout=15)
    finally:
        service.kill()
    assert service.returncode == 0
    lines = out.splitlines()
    assert lines[0] == f"[ingest] Watching {data / 'input'}" and lines[-1] == "[ingest] Stopped"
    assert any(line.startswith("[ingest] Indexed notes.txt: 1 passages in ") for line in lines)
    assert f"stand-in model {index_module.EMBEDDING_MODEL} [('device', 'cpu'), ('local_files_only', True)]" in lines


# --- the search ------------------------------------------------------------------

HOUSE = ("Tradespeople\n\nThe plumber is Dev Okafor, 555 0177.\n\n"
         "Alarm\n\nThe burglar alarm is by the front door. The code is 2749.\n\n"
         "Paint\n\nThe living room walls are Slate Mist. The front door is Deep Juniper.\n")


def test_the_closest_passages_come_first_with_where_they_are_from(data, embedder):
    put(data, "household_notes.txt", HOUSE)
    Ingest(data).sync(settled_only=False)
    found = Search(data).find("what is the code of the burglar alarm", most=2, least_score=0.0)
    assert [passage.heading for passage in found] == ["Alarm", "Paint"]
    assert found[0] == Found("household_notes.txt", "Alarm", "The burglar alarm is by the front door. The code is 2749.",
                             found[0].score)
    assert 0.5 < found[0].score <= 1.0 and found[0].score > found[1].score > 0


def test_no_more_passages_than_asked_for_and_none_under_the_score(data, embedder):
    put(data, "household_notes.txt", HOUSE)
    Ingest(data).sync(settled_only=False)
    search = Search(data)
    question = "what is the code of the burglar alarm"
    assert len(search.find(question, most=3, least_score=0.0)) == 3
    assert len(search.find(question, most=1, least_score=0.0)) == 1
    best = search.find(question, most=3, least_score=0.0)[0].score
    assert [passage.heading for passage in search.find(question, most=3, least_score=best)] == ["Alarm"], \
        "a passage that scores exactly the least is kept"
    assert search.find(question, most=3, least_score=best + 0.01) == []
    assert search.find("zebra", most=3, least_score=0.1) == []


def test_before_there_is_an_index_nothing_is_found(data, embedder):
    assert Search(data).find("plumber", most=3, least_score=0.0) == []


def test_a_document_is_found_from_the_moment_it_is_indexed_and_not_once_it_is_deleted(data, embedder):
    search = Search(data)                       # the app is running before any document arrives
    ingest = Ingest(data)
    assert search.find("plumber", most=3, least_score=0.1) == []

    path = put(data, "household_notes.txt", HOUSE)
    ingest.sync(settled_only=False)
    assert [passage.heading for passage in search.find("plumber", most=1, least_score=0.1)] == ["Tradespeople"]

    put(data, "garden.txt", "Lawn\n\nThe plumber fixed the outside tap by the lawn.\n")
    ingest.sync(settled_only=False)
    assert {passage.file for passage in search.find("plumber", most=3, least_score=0.1)} == {"household_notes.txt", "garden.txt"}

    path.unlink()
    ingest.sync()
    assert {passage.file for passage in search.find("plumber", most=3, least_score=0.1)} == {"garden.txt"}


def test_the_index_is_read_again_only_when_it_has_changed(data, embedder, monkeypatch, capsys):
    reads = []
    load = Index.load.__func__
    monkeypatch.setattr(Index, "load", classmethod(lambda cls, path: reads.append(path) or load(cls, path)))
    put(data, "household_notes.txt", HOUSE)
    ingest = Ingest(data)
    ingest.sync(settled_only=False)
    reads.clear()

    search = Search(data)
    for _ in range(3):
        search.find("the plumber", most=1, least_score=0.0)
    assert len(reads) == 1
    put(data, "garden.txt", "Lawn\n\nMow it weekly.\n")
    ingest.sync(settled_only=False)
    for _ in range(3):
        search.find("the plumber", most=1, least_score=0.0)
    assert len(reads) == 2
    assert [line for line in capsys.readouterr().out.splitlines() if line.startswith("[search]")] == [
        "[search] The index has 3 passages of 1 documents", "[search] The index has 4 passages of 2 documents"]


def test_an_index_made_with_another_model_is_not_searched(data, embedder, monkeypatch, capsys):
    put(data, "household_notes.txt", HOUSE)
    Ingest(data).sync(settled_only=False)
    monkeypatch.setattr(index_module, "EMBEDDING_MODEL", "another/model")
    assert Search(data).find("the plumber", most=3, least_score=0.0) == []
    assert "index.npz was made with" in capsys.readouterr().out
