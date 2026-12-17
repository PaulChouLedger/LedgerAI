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

from rag import index as index_module, ingest as ingest_module, search as search_module, where   # noqa: E402
from rag.index import Index, index_file, listing, reading_file                                    # noqa: E402
from rag.ingest import HowFar, Ingest                                                     # noqa: E402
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
        embedded = index_module.as_embedded(passage["file"], passage["heading"], passage["text"])
        assert np.allclose(vector, words_vector([embedded])[0]), "each passage keeps its own vector"


def test_a_file_changed_without_changing_its_size_is_read_again(data, embedder):
    ingest = Ingest(data)
    path = put(data, "notes.txt", "The code is 2749.\n")
    ingest.sync(settled_only=False)
    path.write_text("The code is 3581.\n")
    later = time.time() + 5
    os.utime(path, (later, later))
    assert listing(data) == [{"name": "notes.txt"}], "not read yet as it is now"
    ingest.sync(settled_only=False)
    assert indexed(data) == {"notes.txt": ["The code is 3581."]}


def test_a_file_replaced_by_one_with_the_same_time_is_read_again(data, embedder):
    """A file copied with its times kept, over one that happened to have the same."""
    ingest = Ingest(data)
    path = put(data, "notes.txt", "The code is 2749.\n")
    ingest.sync(settled_only=False)
    times = path.stat()
    path.write_text("The code is 3581. The box is by the front door.\n")
    os.utime(path, ns=(times.st_atime_ns, times.st_mtime_ns))
    ingest.sync(settled_only=False)
    assert indexed(data) == {"notes.txt": ["The code is 3581. The box is by the front door."]}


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
    put(data, "letter.docx", "not a Word file")
    put(data, "notes.txt", PLUMBER)
    ingest.sync(settled_only=False)
    out = capsys.readouterr().out.splitlines()
    assert "[ingest] Cannot use scan.md: there is no text in it" in out
    assert "[ingest] Cannot use photo.jpg: .jpg is not a kind of file that is read" in out
    # what the library said of a damaged file is in the log, and is not what the user is told
    assert [line for line in out if "letter.docx" in line] == [
        "[ingest] Cannot use letter.docx: it is damaged, or is not a .docx file "
        f"(PackageNotFoundError: Package not found at '{data / 'input' / 'letter.docx'}')"]
    assert ingest.unreadable() == {"scan.md": "there is no text in it",
                                   "photo.jpg": ".jpg is not a kind of file that is read",
                                   "letter.docx": "it is damaged, or is not a .docx file"}
    assert set(indexed(data)) == {"notes.txt"}

    assert ingest.sync() is False and ingest.sync() is False
    assert capsys.readouterr().out == "", "not tried again, not said again"
    assert Ingest(data).unreadable().keys() == {"scan.md", "photo.jpg", "letter.docx"}, "nor after a restart"

    path.write_text("# Scan\n\nNow it has words.\n")
    ingest.sync()
    ingest.sync()
    assert indexed(data)["scan.md"] == ["Now it has words."]
    assert ingest.unreadable().keys() == {"photo.jpg", "letter.docx"}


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
        "file": "car_insurance-2026.md", "heading": "Deductibles", "text": "You pay the first 500 dollars.",
        "parts": [[0, None, 1, 1]]}


def test_what_the_search_finds_says_where_it_stands_in_its_document(data, embedder):
    """The page, the paragraph and the sentence go from the reader through the index to what is found."""
    put(data, "notes.txt", "Alarm\n\nThe burglar alarm is by the front door. The code is 2749.\n\n"
                           "It is tested on the first Monday of the month.\n")
    Ingest(data).sync(settled_only=False)
    [found] = Search(data).find("alarm code", most=1, least_score=0.1)
    assert found.parts == ((0, None, 1, 1), (58, None, 2, 1))
    assert [(sentence.page, sentence.paragraph, sentence.sentence, sentence.text) for sentence in where.sentences(found)] == [
        (None, 1, 1, "The burglar alarm is by the front door."), (None, 1, 2, "The code is 2749."),
        (None, 2, 1, "It is tested on the first Monday of the month.")]
    assert {sentence.file for sentence in where.sentences(found)} == {"notes.txt"}


def test_a_passage_of_an_index_that_does_not_say_where_it_stands_is_still_found(data, embedder):
    index = Index()
    index.add("old.txt", [{"heading": "", "text": "The code is 2749."}], words_vector(["The code is 2749."]))
    index.save(index_file(data))
    [found] = Search(data).find("code", most=1, least_score=0.1)
    assert found.parts == () and where.sentences(found) == [] and where.span(found) == ""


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
    assert about["files"]["notes.txt"].keys() == {"size", "mtime_ns", "facts"} and about["files"]["notes.txt"]["facts"] == {}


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


@pytest.mark.parametrize("gone_at_look", [1, 2])
def test_a_file_that_goes_while_the_folder_is_listed_is_left_out(data, monkeypatch, gone_at_look):
    """A document can be removed at any moment. Asked whether it was a file and then how large, one
    that went between the two ended the ingest's process (1,070 of 40,174 looks, with a file made and
    deleted as fast as a Mac can)."""
    (data / "input" / "kept.txt").write_text("The plumber is Dev Okafor.")
    (data / "input" / "going.txt").write_text("Old notes.")
    (data / "input" / "a folder").mkdir()
    looks, stat = [], Path.stat

    def stat_of(path, *args, **kwargs):
        if path.name == "going.txt":
            looks.append(path)
            if len(looks) >= gone_at_look:
                raise FileNotFoundError(2, "No such file or directory", str(path))
        return stat(path, *args, **kwargs)

    monkeypatch.setattr(Path, "stat", stat_of)
    found = index_module.input_files(data)
    assert looks, "the file was looked at"
    assert "kept.txt" in found and "a folder" not in found
    assert "going.txt" not in found or gone_at_look > len(looks), "listed only if it was there at every look"
    kept = found["kept.txt"]
    monkeypatch.undo()
    about = (data / "input" / "kept.txt").stat()
    assert kept == {"size": about.st_size, "mtime_ns": about.st_mtime_ns}


def test_the_listing_says_what_became_of_each_file(data, embedder):
    ingest = Ingest(data)
    assert listing(data) == []
    put(data, "notes.txt", PLUMBER + "\n" + ALARM)
    put(data, "scan.pdf", "not a PDF")
    put(data, "alarm.txt", ALARM)
    (data / "input" / ".upload-part").write_text("half a file")
    (data / "input" / "folder").mkdir()
    assert listing(data) == [{"name": "alarm.txt"}, {"name": "notes.txt"}, {"name": "scan.pdf"}]
    ingest.sync(settled_only=False)
    found = listing(data)
    assert found[:2] == [{"name": "alarm.txt", "passages": 1}, {"name": "notes.txt", "passages": 2}]
    assert found[2].keys() == {"name", "error"} and found[2]["error"]

    time.sleep(0.01)
    put(data, "alarm.txt", ALARM + "\nIt is tested in May.\n")         # changed: what is in the index is the old file's
    assert listing(data)[0] == {"name": "alarm.txt"}
    (data / "input" / "notes.txt").unlink()
    assert [file["name"] for file in listing(data)] == ["alarm.txt", "scan.pdf"]


# --- how far a file is while it is read --------------------------------------------

LONG = "\n\n".join(f"Room {number}\n\nThe radiator in room {number} was bled in March and holds its heat." for number in range(1, 41))


@pytest.fixture
def at_each_lot(embedder, monkeypatch):
    """What the listing says each time the embedding model is given passages, and how many it was given."""
    seen = []
    monkeypatch.setattr(ingest_module, "NOTED_EVERY_S", 0.0)

    class Watched(embedder):
        def __call__(self, texts: list) -> np.ndarray:
            seen.append((len(texts), listing(self.data)))
            return super().__call__(texts)

    monkeypatch.setattr(ingest_module, "Embedder", Watched)
    return Watched, seen


def test_the_listing_says_how_far_a_file_is_while_it_is_read(data, at_each_lot):
    """The user at the upload page, 15 December: the bars "should be progressive as ingestion progress is
    made and filled once ingestion is complete"."""
    watched, seen = at_each_lot
    watched.data = data
    put(data, "heating.txt", LONG)
    put(data, "alarm.txt", ALARM)
    ingest = Ingest(data)
    ingest.sync(settled_only=False)
    of_heating = [found for _given, found in seen if found[0] == {"name": "alarm.txt", "passages": 1}]
    passages = len(indexed(data)["heating.txt"])
    assert passages == 40 and [given for given, _found in seen] == [1] + [ingest_module.EMBEDDED_AT_ONCE] * 5
    assert all(found[1].keys() == {"name", "progress"} for found in of_heating)
    assert [found[1]["progress"] for found in of_heating] == [0.0, 0.2, 0.4, 0.6, 0.8], "as much as is embedded"
    assert seen[0][1] == [{"name": "alarm.txt", "progress": 0.0}, {"name": "heating.txt"}], "a file not begun says nothing"
    assert listing(data) == [{"name": "alarm.txt", "passages": 1}, {"name": "heating.txt", "passages": 40}]
    assert not reading_file(data).exists(), "the note is gone when the file is in the index"
    assert [path.name for path in index_file(data).parent.iterdir()] == ["index.npz"]


def test_a_pdf_says_how_far_it_is_from_its_first_page_on(data, at_each_lot, monkeypatch):
    """Its pages are read before anything is embedded: by then the listing has more than nought."""
    pymupdf = pytest.importorskip("pymupdf")
    watched, seen = at_each_lot
    watched.data = data
    with pymupdf.open() as document:
        for number in range(1, 4):
            document.new_page(width=300, height=200).insert_text((30, 40), f"The meter in flat {number} was read in May.", fontsize=10)
        document.save(data / "input" / "meters.pdf")
    pages = []
    page = HowFar.page
    monkeypatch.setattr(HowFar, "page", lambda self, *about: (pages.append(about), page(self, *about))[1])
    Ingest(data).sync(settled_only=False)
    assert pages == [(1, 3, False), (2, 3, False), (3, 3, False)]
    [(_given, [entry])] = seen
    assert entry == {"name": "meters.pdf", "progress": round(1.5 / (1.5 + 12), 3)}, "three pages read, and four passages a page expected"
    assert listing(data) == [{"name": "meters.pdf", "passages": 1}]


def test_the_passages_embedded_a_lot_at_a_time_are_in_the_index_as_they_stand_in_the_file(data, embedder):
    put(data, "heating.txt", LONG)
    Ingest(data).sync(settled_only=False)
    held = Index.load(index_file(data))
    assert [passage["text"] for passage in held.passages] == [
        f"The radiator in room {number} was bled in March and holds its heat." for number in range(1, 41)]
    assert np.allclose(held.vectors, words_vector(embedder.texts[-40:])), "each with its own vector"


def how_far(tmp_path, monkeypatch, every=0.0) -> tuple:
    monkeypatch.setattr(ingest_module, "NOTED_EVERY_S", every)
    file = tmp_path / "embeddings" / "reading.json"
    return HowFar(file, "policy.pdf", {"size": 7, "mtime_ns": 9}), lambda: json.loads(file.read_text())["progress"]


def test_the_note_names_the_file_as_it_was_when_its_reading_began(tmp_path, monkeypatch):
    how_far(tmp_path, monkeypatch)
    assert json.loads((tmp_path / "embeddings" / "reading.json").read_text()) == {
        "name": "policy.pdf", "size": 7, "mtime_ns": 9, "progress": 0.0}


def test_a_page_that_is_a_picture_is_more_of_the_work_than_one_that_is_not(tmp_path, monkeypatch):
    """Ten pages, and four passages a page are expected of them. Read as text, the pages are a small
    part of the work and the passages nearly all of it; as pictures, the other way about."""
    text, noted = how_far(tmp_path, monkeypatch)
    for page in range(1, 11):
        text.page(page, 10, False)
    after_the_pages = noted()
    assert after_the_pages == round(10 * ingest_module.A_PAGE_AS_PASSAGES / (10 * ingest_module.A_PAGE_AS_PASSAGES + 40), 3) < 0.2
    text.embedded(20, 40)
    assert after_the_pages < noted() < 0.99
    scan, noted = how_far(tmp_path, monkeypatch)
    for page in range(1, 11):
        scan.page(page, 10, True)
        assert noted() == round(page * 15 / (10 * 15 + 40), 3)
    assert noted() > 0.75


def test_how_far_it_is_never_goes_back_and_is_never_whole(tmp_path, monkeypatch):
    """Four pages that are pictures, of which four passages each were expected, and there are three
    times as many: the figure stands until the passages have caught up with it."""
    one, noted = how_far(tmp_path, monkeypatch)
    said = []
    for page in range(1, 5):
        one.page(page, 4, True)
        said.append(noted())
    for done in range(8, 49, 8):
        one.embedded(done, 48)
        said.append(noted())
    assert said == sorted(said) and said[3] == said[4] == said[6] < said[7] < said[8], "it stood still, and went on"
    assert said[-1] == ingest_module.NOT_YET == 0.99, "whole is when the index has it"


def test_the_note_is_written_no_more_often_than_it_is_read(tmp_path, monkeypatch):
    one, noted = how_far(tmp_path, monkeypatch, every=3600)
    for page in range(1, 101):
        one.page(page, 100, False)
    assert noted() == 0.0
    monkeypatch.setattr(ingest_module, "NOTED_EVERY_S", 0.0)
    one.page(100, 100, False)
    assert noted() > 0.0


def test_a_note_that_cannot_be_written_does_not_stop_the_reading(data, embedder):
    (data / "embeddings").mkdir()
    reading_file(data).mkdir()                          # a folder where the note goes
    put(data, "alarm.txt", ALARM)
    Ingest(data).sync(settled_only=False)
    assert listing(data) == [{"name": "alarm.txt", "passages": 1}]


@pytest.mark.parametrize("note", [
    '{"name": "other.txt", "size": SIZE, "mtime_ns": TIME, "progress": 0.5}',       # of another file
    '{"name": "alarm.txt", "size": 1, "mtime_ns": TIME, "progress": 0.5}',          # of the file before it changed
    '{"name": "alarm.txt", "size": SIZE, "mtime_ns": TIME}', '{"name": "alarm.txt", "size": SIZE, "mtime_ns": TIME, "progress": "half"}',
    '{"name": "alarm.txt", "size": SIZE, "mtime_ns": TIME, "progress": -0.1}', '{"name": "alarm.txt", "size": SIZE, "mtime_ns": TIME, "progress": 1.5}',
    '{"name": "alarm.txt", "size": SIZE, "mtime_ns": TIME, "progress": true}', '{"name": "alarm.txt", "progress": 0.5}',
    '{"name": "alarm.t', '[]', ''])
def test_a_note_that_is_not_of_the_file_as_it_is_or_says_nothing_usable_is_not_passed_on(data, note):
    path = put(data, "alarm.txt", ALARM)
    reading_file(data).parent.mkdir()
    about = path.stat()
    good = '{"name": "alarm.txt", "size": SIZE, "mtime_ns": TIME, "progress": 0.5}'
    for text, expected in ((good, [{"name": "alarm.txt", "progress": 0.5}]), (note, [{"name": "alarm.txt"}])):
        reading_file(data).write_text(text.replace("SIZE", str(about.st_size)).replace("TIME", str(about.st_mtime_ns)))
        assert listing(data) == expected


def test_a_note_left_by_an_ingest_that_was_ended_is_taken_away_when_the_next_starts(data, embedder):
    path = put(data, "alarm.txt", ALARM)
    reading_file(data).parent.mkdir()
    reading_file(data).write_text(json.dumps({"name": "alarm.txt", "size": path.stat().st_size,
                                              "mtime_ns": path.stat().st_mtime_ns, "progress": 0.5}))
    Ingest(data)
    assert listing(data) == [{"name": "alarm.txt"}] and not reading_file(data).exists()


def test_the_note_is_gone_when_nothing_could_be_made_of_the_file(data, embedder):
    put(data, "scan.pdf", "not a PDF")
    Ingest(data).sync(settled_only=False)
    assert listing(data)[0].keys() == {"name", "error"} and not reading_file(data).exists()


class Service:
    """The ingest as the unit runs it, by the path of its file, in a copy of
    the repo with a stand-in for the sentence-transformers package that says
    when it is imported and when the model is loaded. `settings` gives
    constants of ingest.py other values, as "NAME = value" lines. With
    `reads_the_index_for_s` it takes that long over the index file at its
    start, as it does over a large one."""

    def __init__(self, tmp_path: Path, settings: dict = {}, reads_the_index_for_s: float = 0.0) -> None:
        rag = tmp_path / "repo" / "aura" / "rag"
        rag.mkdir(parents=True)
        for file in (REPO / "aura" / "rag").glob("*.py"):
            text = file.read_text()
            if file.name == "ingest.py":
                for name, value in settings.items():
                    text, replaced = re.subn(rf"^{name} = .*$", f"{name} = {value}", text, flags=re.M)
                    assert replaced == 1, name
            if file.name == "index.py" and reads_the_index_for_s:
                text += textwrap.dedent(f"""
                    _load = Index.load.__func__
                    def _slowly(cls, path):
                        import time
                        time.sleep({reads_the_index_for_s})
                        return _load(cls, path)
                    Index.load = classmethod(_slowly)
                """)
            (rag / file.name).write_text(text)
        stand_ins = tmp_path / "stand_ins"
        stand_ins.mkdir()
        (stand_ins / "sentence_transformers.py").write_text(textwrap.dedent("""
            import numpy
            print("stand-in package imported", flush=True)
            class SentenceTransformer:
                def __init__(self, name, **how):
                    print(f"stand-in model {name} {sorted(how.items())}", flush=True)
                def encode(self, texts, **how):
                    return numpy.ones((len(texts), 4), numpy.float32) / 2
        """))
        self.data = tmp_path / "repo" / "data"
        self.log = tmp_path / "service.log"
        with open(self.log, "w") as log:
            self.process = subprocess.Popen(
                [sys.executable, "-u", str(rag / "ingest.py")], cwd="/", stdout=log, stderr=subprocess.STDOUT,
                env={**os.environ, "PYTHONPATH": str(stand_ins), "PYTHONDONTWRITEBYTECODE": "1"})
        self.until(lambda: (self.data / "input").is_dir())

    def lines(self) -> list:
        return self.log.read_text().splitlines()

    def until(self, happened) -> None:
        deadline = time.time() + 30
        while not happened():
            assert time.time() < deadline and self.process.poll() is None, "\n".join(self.lines())
            time.sleep(0.05)

    def stop(self) -> int:
        self.process.send_signal(signal.SIGTERM)
        return self.process.wait(timeout=15)


@pytest.fixture
def service(tmp_path, request):
    service = Service(tmp_path, getattr(request, "param", {}))
    yield service
    service.process.kill()


LOADED = f"stand-in model {index_module.EMBEDDING_MODEL} [('device', 'cpu'), ('local_files_only', True)]"


def test_the_service_indexes_what_arrives_until_it_is_told_to_stop(service):
    """The unit runs the file by its path: it finds the app and the data folder from where it is."""
    put(service.data, "notes.txt", PLUMBER)
    service.until(lambda: index_file(service.data).exists())
    assert indexed(service.data) == {"notes.txt": ["The plumber is Dev Okafor, 555 0177."]}
    assert service.stop() == 0
    lines = service.lines()
    assert lines[0] == f"[ingest] Watching {service.data / 'input'}" and lines[-1] == "[ingest] Stopped"
    assert any(line.startswith("[ingest] Indexed notes.txt: 1 passages in ") for line in lines)
    assert LOADED in lines
    assert not any("Starting again" in line for line in lines), "the model is kept for a minute"


def test_the_service_can_be_stopped_as_soon_as_it_says_it_is_watching(tmp_path):
    """The line is what tells whoever started it that it is there. Stopped
    between that line and the moment it had arranged to be told to stop, it
    was ended by the signal: no "[ingest] Stopped", and -15 for the test
    that stops it at its third "Watching" (once, in the container)."""
    service = Service(tmp_path, reads_the_index_for_s=0.5)
    try:
        service.until(lambda: service.lines() == [f"[ingest] Watching {service.data / 'input'}"])
        assert service.stop() == 0, "it ended by itself, not by the signal"
        assert service.lines()[-1] == "[ingest] Stopped"
    finally:
        service.process.kill()


AGAIN = "[ingest] Starting again without the embedding model, to give its memory back"


@pytest.mark.parametrize("service", [{"POLL_S": 0.1, "MODEL_KEPT_S": 0.5}], indirect=True)
def test_the_service_gives_the_embedding_model_up_when_it_has_not_been_used_for_a_while(service):
    """It starts again as the same process, so the memory the model took is
    the system's again, and systemd sees no restart."""
    time.sleep(1)
    assert service.lines() == [f"[ingest] Watching {service.data / 'input'}"], \
        "nothing was embedded: there is nothing to give up"

    put(service.data, "notes.txt", PLUMBER)
    service.until(lambda: AGAIN in service.lines())
    service.until(lambda: service.lines()[-1] != AGAIN)
    lines = service.lines()
    began = lines.index(AGAIN)
    assert LOADED in lines[:began]
    assert lines[began + 1:] == [f"[ingest] Watching {service.data / 'input'}"], \
        "it began again from the top, as the same process, and has not imported the model's package"
    assert indexed(service.data) == {"notes.txt": ["The plumber is Dev Okafor, 555 0177."]}

    put(service.data, "alarm.txt", ALARM)       # the next document: the model is loaded for it
    service.until(lambda: "alarm.txt" in indexed(service.data))
    assert service.lines()[began + 2:began + 4] == ["stand-in package imported", LOADED]
    assert set(indexed(service.data)) == {"notes.txt", "alarm.txt"}, "what was indexed before is still there"
    service.until(lambda: service.lines().count(f"[ingest] Watching {service.data / 'input'}") == 3)
    assert service.lines().count(AGAIN) == 2
    assert service.stop() == 0 and service.lines()[-1] == "[ingest] Stopped"


@pytest.mark.parametrize("service", [{"POLL_S": 0.1, "MODEL_KEPT_S": 1.5}], indirect=True)
def test_documents_that_arrive_one_after_the_other_share_one_load_of_the_model(service):
    for number in range(6):                     # over about two seconds, each within the time the model is kept
        put(service.data, f"notes{number}.txt", PLUMBER)
        service.until(lambda: f"notes{number}.txt" in indexed(service.data))
        time.sleep(0.2)
    lines = service.lines()
    assert lines.count(LOADED) == 1 and AGAIN not in lines
    service.until(lambda: AGAIN in service.lines())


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
    assert Search(data).by_words("plumber", most=3, within=0.8) == []
    assert Search(data).has_of_its_words("plumber") == 0.0
    assert Search(data).rare_words_together("plumber", 0.02, 3) == 0
    assert Search(data).all_of("household_notes.txt", "plumber", 8) == []
    assert Search(data).how_many_of("household_notes.txt") == 0


def test_all_of_a_short_document_is_given_in_its_order_with_how_close_each_passage_is(data, embedder):
    """For what asks for the whole of something (llm/engine.py, WHOLE): the passages that score best are
    a part of it."""
    put(data, "household_notes.txt", HOUSE)
    put(data, "other.txt", "Garden\n\nThe burglar alarm of the shed has the code 1188.\n")
    Ingest(data).sync(settled_only=False)
    search = Search(data)
    whole = search.all_of("household_notes.txt", "what is the code of the burglar alarm", 3)
    assert [passage.heading for passage in whole] == ["Tradespeople", "Alarm", "Paint"]
    assert whole[1].score > whole[0].score and whole[1].score > whole[2].score
    assert whole[1] == search.find("what is the code of the burglar alarm", most=1, least_score=0.0)[0]
    assert search.how_many_of("household_notes.txt") == 3 and search.how_many_of("other.txt") == 1
    # a document with more passages than that is not given, nor one that is not there
    assert search.all_of("household_notes.txt", "what is the code of the burglar alarm", 2) == []
    assert search.all_of("nothing.txt", "alarm", 8) == [] and search.how_many_of("nothing.txt") == 0
    # what says what the documents are (rag/about.py) is no passage of a document
    assert all(passage.file == "household_notes.txt" for passage in whole)


def test_the_search_says_how_much_of_a_question_the_documents_have_in_one_passage(data, embedder):
    """The embedding model finds a nearest passage for anything that is said. By this the engine tells
    that what was found is only that (`WEAK_WITH` in llm/engine.py)."""
    put(data, "household_notes.txt", HOUSE)
    Ingest(data).sync(settled_only=False)
    search = Search(data)
    assert search.has_of_its_words("what is the code of the burglar alarm") == pytest.approx(1.0)
    assert search.has_of_its_words("Who is the plumber?") == pytest.approx(1.0)
    assert 0 < search.has_of_its_words("What is the code of the safe at the bank?") < 1, "the code, and no safe or bank"
    assert search.has_of_its_words("Thank you.") == 0.0
    assert search.has_of_its_words("Who is it?") == 0.0, "no word that says something"



def test_the_search_says_how_many_rare_words_of_a_question_stand_in_one_passage(data, embedder):
    """By this the engine tells that a question the embedding model is not sure of is asked about one
    passage all the same (`RARE_TOGETHER` in llm/engine.py)."""
    put(data, "household_notes.txt", HOUSE)
    Ingest(data).sync(settled_only=False)
    search = Search(data)
    assert search.rare_words_together("what is the code of the burglar alarm", 0.02, 3) >= 2
    assert search.rare_words_together("How many days are in a year?", 0.02, 3) == 0
    assert search.rare_words_together("Thank you.", 0.02, 3) == 0


# Each under a heading of its own, so each is a passage.
FOUNDERS = ("Ann Reed\n\nShe is a leader in finance. As Co-Founder and finance chief of Northwind, she sets its budget.\n\n"
            "Ben Ortiz\n\nHe has built bridges for twenty years. As Co-Founder and engineer of Northwind, he builds its boilers.\n\n"
            "Cara Lund\n\nShe is a lawyer of note. She advises Northwind as its counsel.\n\n"
            "Paint\n\nThe living room walls are Slate Mist.\n")


def test_passages_are_also_found_by_the_questions_words_in_one_of_their_sentences(data, embedder):
    """Those that have them as well as the best one, however many of them `most` allows, and no others."""
    put(data, "northwind.txt", FOUNDERS)
    Ingest(data).sync(settled_only=False)
    search = Search(data)
    question = "Who are the co-founders of Northwind?"
    found = search.by_words(question, most=4, within=0.8)
    assert sorted(passage.heading for passage in found) == ["Ann Reed", "Ben Ortiz"], \
        "the two that say Co-Founder; not the one that has the company's name alone"
    assert all(passage.file == "northwind.txt" and passage.parts for passage in found)
    assert len(search.by_words(question, most=1, within=0.8)) == 1
    assert sorted(passage.heading for passage in search.by_words(question, most=4, within=0.1)) == \
        ["Ann Reed", "Ben Ortiz", "Cara Lund"], "with less asked of them, the lawyer's too"
    assert search.by_words("Who is it?", most=4, within=0.8) == [], "a question without a word to look up by"
    assert search.by_words("Where is the zebra?", most=4, within=0.8) == [], "words no passage has"


def test_what_is_found_by_words_has_the_embedding_models_score(data, embedder):
    """As what is found by meaning has: the log of a board says how close each passage was."""
    put(data, "northwind.txt", FOUNDERS)
    Ingest(data).sync(settled_only=False)
    search = Search(data)
    question = "Which co-founder has built bridges and builds boilers for twenty years?"
    by_meaning = {passage.heading: passage.score for passage in search.find(question, most=9, least_score=0.0)}
    found = search.by_words(question, most=4, within=0.0)
    assert [passage.heading for passage in found] == ["Ben Ortiz", "Ann Reed"], "not those that have none of its words"
    assert [passage.score for passage in found] == [by_meaning[passage.heading] for passage in found]


def test_of_two_passages_that_have_the_words_alike_the_one_closer_in_meaning_comes_first(data, embedder, monkeypatch):
    put(data, "northwind.txt", FOUNDERS)
    Ingest(data).sync(settled_only=False)
    search = Search(data)
    search.find("anything", most=1, least_score=0.0)                                    # the index is read
    monkeypatch.setattr(search._words, "scores", lambda question: np.array([1.0, 1.0, 0.0, 0.0], np.float32))
    by_meaning = [passage.heading for passage in search.find("bridges boilers twenty years", most=2, least_score=0.0)]
    assert by_meaning[0] == "Ben Ortiz"
    assert [passage.heading for passage in search.by_words("bridges boilers twenty years", most=4, within=0.8)] == \
        ["Ben Ortiz", "Ann Reed"]


def test_a_question_asked_for_by_meaning_and_then_by_words_is_embedded_once(data, embedder):
    put(data, "northwind.txt", FOUNDERS)
    Ingest(data).sync(settled_only=False)
    search = Search(data)
    search.find("anything", most=1, least_score=0.0)                                    # the index is read
    embedder.texts.clear()
    search.find("Who are the co-founders?", most=2, least_score=0.0)
    search.by_words("Who are the co-founders?", most=4, within=0.8)
    assert embedder.texts == ["Who are the co-founders?"]
    search.by_words("Who is the lawyer?", most=4, within=0.8)
    assert embedder.texts == ["Who are the co-founders?", "Who is the lawyer?"]


def test_a_question_asked_alone_and_with_those_before_it_is_embedded_once_each(data, embedder):
    """A follow-up is searched for by meaning and by words, on its own and with the questions before it:
    the scores of the last four texts are kept."""
    put(data, "northwind.txt", FOUNDERS)
    Ingest(data).sync(settled_only=False)
    search = Search(data)
    search.find("anything", most=1, least_score=0.0)                                    # the index is read
    embedder.texts.clear()
    alone, together = "And what does each do?", "Who are the co-founders? And what does each do?"
    for text in (alone, together, together, alone):
        search.find(text, most=2, least_score=0.0)
        search.by_words(text, most=4, within=0.8)
    assert embedder.texts == [alone, together]
    for text in ("one", "two", "three", "four"):
        search.find(text, most=1, least_score=0.0)
    search.find(alone, most=1, least_score=0.0)
    assert embedder.texts[-1] == alone, "no more than four are kept"


TEAM = ("The team\n\nAnn Reed is an engineer. She runs Northwind.\n\n"
        "Ben Ortiz is a builder of bridges. " + " ".join(f"He built the bridge at mile {mile} in a year." for mile in range(1, 31))
        + "\n\nCara Lund is a lawyer of note.\n\n"
        "Paint\n\nThe living room walls are Slate Mist.\n")


def test_the_search_says_how_each_paragraph_under_a_heading_begins(data, embedder):
    """In the document's order, each once: a long paragraph is in several passages."""
    put(data, "northwind.txt", TEAM)
    Ingest(data).sync(settled_only=False)
    search = Search(data)
    assert len([text for text in indexed(data)["northwind.txt"] if "bridge at mile" in text]) > 1, "the long paragraph is cut"
    assert search.begins("northwind.txt", "The team") == [
        (None, 1, "Ann Reed is an engineer."), (None, 2, "Ben Ortiz is a builder of bridges."), (None, 3, "Cara Lund is a lawyer of note.")]
    assert search.begins("northwind.txt", "Paint") == [(None, 4, "The living room walls are Slate Mist.")]
    assert search.begins("northwind.txt", "Wallpaper") == [] and search.begins("other.txt", "The team") == []


def test_a_paragraph_begins_with_its_whole_first_sentence_where_a_passage_has_it(data, embedder):
    """A later piece of a long paragraph begins with the start of its first sentence, cut short: the
    whole sentence is taken from the piece that has it, in whichever order the index has them."""
    long = "Dan Moss, who " + ", who ".join(f"kept the books of {year}" for year in range(1990, 2002)) + ", keeps the books."
    index = Index()
    passages = [{"heading": "The team", "text": long[:117] + "... He is thorough.", "parts": [[0, 2, 1, 1], [121, 2, 1, 3]]},
                {"heading": "The team", "text": long + " He joined in 1990.", "parts": [[0, 2, 1, 1]]},
                {"heading": "The team", "text": "Eve Hale sells.", "parts": [[0, 1, 4, 1]]}]
    index.add("northwind.pdf", passages, words_vector([passage["text"] for passage in passages]))
    index.save(index_file(data))
    assert Search(data).begins("northwind.pdf", "The team") == [(1, 4, "Eve Hale sells."), (2, 1, long)]


def test_a_document_is_found_by_its_words_from_the_moment_it_is_indexed_and_not_once_it_is_deleted(data, embedder):
    search = Search(data)
    ingest = Ingest(data)
    assert search.by_words("Who is the lawyer?", most=4, within=0.8) == []
    path = put(data, "northwind.txt", FOUNDERS)
    ingest.sync(settled_only=False)
    assert [passage.heading for passage in search.by_words("Who is the lawyer?", most=4, within=0.8)] == ["Cara Lund"]
    path.unlink()
    ingest.sync(settled_only=False)
    assert search.by_words("Who is the lawyer?", most=4, within=0.8) == []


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


def test_made_ready_the_search_has_read_the_index_and_run_the_model_before_anything_is_asked(data, embedder, monkeypatch):
    """The app does so as it loads the search (llm/engine.py): on the Orin NX the first search after a start
    took 0.8 to 1.6 s, the others 0.01 to 0.15 s."""
    reads = []
    load = Index.load.__func__
    monkeypatch.setattr(Index, "load", classmethod(lambda cls, path: reads.append(path) or load(cls, path)))
    put(data, "household_notes.txt", HOUSE)
    Ingest(data).sync(settled_only=False)
    reads.clear()

    search = Search(data)
    assert search.ready() == len(search._passages) > 0 and len(reads) == 1
    assert [passage.heading for passage in search.find("plumber", most=1, least_score=0.1)] == ["Tradespeople"]
    assert len(reads) == 1, "the first question does not read it again"
    assert Search(data / "nothing here yet").ready() == 0


def test_an_index_made_with_another_model_is_not_searched(data, embedder, monkeypatch, capsys):
    put(data, "household_notes.txt", HOUSE)
    Ingest(data).sync(settled_only=False)
    monkeypatch.setattr(index_module, "EMBEDDING_MODEL", "another/model")
    assert Search(data).find("the plumber", most=3, least_score=0.0) == []
    assert "index.npz was made with" in capsys.readouterr().out


# --- what the documents are (rag/about.py) ---------------------------------------------

MANUAL = "".join(f"{word.capitalize()} valve\n\nThe {word} valve is opened with the {word} key.\n\n"
                 for word in "red blue green grey black white brown pink amber olive teal plum".split())


def test_the_search_finds_a_passage_that_lists_the_documents(data, embedder):
    put(data, "notes.txt", PLUMBER)
    put(data, "alarm.txt", ALARM)
    Ingest(data).sync(settled_only=False)
    search = Search(data)
    found = search.find("Which documents do I have on this device?", most=1, least_score=0.0)[0]
    assert (found.file, found.heading) == ("my documents", "The list of my documents")
    assert found.text == "I have 2 documents on this device.\nalarm.txt: Alarm\nnotes.txt: Tradespeople"
    assert found.parts == (), "it stands nowhere in a document"
    assert "my documents" not in indexed(data), "the index file has the documents' passages and no others"


def test_the_search_finds_a_passage_about_a_long_document_and_none_about_a_short_one(data, embedder):
    put(data, "manual.txt", MANUAL)
    put(data, "notes.txt", PLUMBER)
    Ingest(data).sync(settled_only=False)
    assert len(indexed(data)["manual.txt"]) == 12
    search = Search(data)
    about = [found for found in search.find("What is the manual about?", most=99, least_score=0.0)
             if found.heading == "About this document"]
    assert [found.file for found in about] == ["manual.txt"]
    assert about[0].text.startswith("manual.txt is one of my documents: a text file.\nIt begins: Red valve. The red valve")
    assert "Its headings: Red valve; Blue valve; " in about[0].text and about[0].text.endswith("; Plum valve.")


def test_what_is_written_about_the_documents_is_in_step_with_the_index(data, embedder):
    search, ingest = Search(data), Ingest(data)
    assert search.find("Which documents do I have?", most=9, least_score=0.0) == [], "none: no list of nothing"
    path = put(data, "notes.txt", PLUMBER)
    ingest.sync(settled_only=False)
    assert "I have one document on this device.\nnotes.txt: Tradespeople" in \
        [found.text for found in search.find("Which documents do I have?", most=9, least_score=0.0)]
    put(data, "alarm.txt", ALARM)
    path.unlink()
    ingest.sync(settled_only=False)
    assert "I have one document on this device.\nalarm.txt: Alarm" in \
        [found.text for found in search.find("Which documents do I have?", most=9, least_score=0.0)]


def test_what_is_written_about_the_documents_is_not_found_by_its_words(data, embedder):
    put(data, "manual.txt", MANUAL)
    Ingest(data).sync(settled_only=False)
    search = Search(data)
    for question in ("Which documents do I have on this device?", "What are the headings of the manual, a text file?"):
        assert all(found.parts for found in search.by_words(question, most=9, within=0.0)), question


# --- what is counted of a document as a whole ------------------------------------------------------

def a_conversation(messages: int = 4) -> str:
    """A conversation as a messenger exports it, a web page; made up."""
    lines = ['<html><head><meta charset="utf-8"><title>Exported Data</title></head><body><div class="page_wrap">',
             '<div class="page_header chat_header"><div class="content bubble"><div class="body">',
             '<div class="name bold">Tobias Renner</div></div></div></div><div class="page_body chat_page"><div class="history">']
    for number in range(messages):
        who = ("Tobias Renner", "Mara Lind")[number % 2]
        lines.append(f'<div class="message default clearfix" id="message{number}"><div class="body">'
                     f'<div class="pull_right date details" title="{14 + number % 3} June 2025, 18:{number % 60:02d}:00">18:{number % 60:02d}</div>'
                     f'<div class="from_name">{who}</div><div class="text">The boat needs paint, coat {number}.</div></div></div>')
    return "\n".join(lines) + "\n</div></div></div></body></html>\n"


def test_the_ingest_keeps_what_is_counted_of_a_conversation_and_nothing_of_any_other_file(data, embedder, capsys):
    put(data, "messages.html", a_conversation(5))
    put(data, "notes.txt", PLUMBER)
    Ingest(data).sync(settled_only=False)
    files = Index.load(index_file(data)).files
    assert files["notes.txt"]["facts"] == {}
    assert files["messages.html"]["facts"] == {
        "kind": "conversation", "title": "Tobias Renner", "messages": 5, "by": [["Tobias Renner", 3], ["Mara Lind", 2]],
        "first": "2025-06-14", "last": "2025-06-16", "months": [["2025-06", 5]]}
    said = capsys.readouterr().out
    assert "[ingest] Indexed messages.html: 1 passages in " in said and "s; a conversation of 5 messages\n" in said
    # the log has how many, and nothing a message says or whose it is
    assert "Tobias" not in said and "paint" not in said


def test_a_file_nothing_could_be_made_of_has_nothing_counted(data, embedder):
    put(data, "empty.txt", "")
    ingest = Ingest(data)
    ingest.sync(settled_only=False)
    assert "facts" not in Index.load(index_file(data)).files["empty.txt"] and list(ingest.unreadable()) == ["empty.txt"]
    assert ingest.sync(settled_only=False) is False


def as_it_was_read_before(data: Path) -> None:
    """The index as an ingest that counted nothing left it: no file has "facts"."""
    index = Index.load(index_file(data))
    for about in index.files.values():
        about.pop("facts", None)
    index.save(index_file(data))


def test_a_conversation_that_was_read_before_anything_was_counted_is_read_again_once(data, embedder, monkeypatch, capsys):
    """A board has the user's documents in its index when it gets this code, and the index's other
    files are not read again for it: their passages are as they would be."""
    put(data, "messages.html", a_conversation(5))
    put(data, "notes.txt", PLUMBER)
    put(data, "empty.txt", "")
    Ingest(data).sync(settled_only=False)
    as_it_was_read_before(data)
    capsys.readouterr()
    embedder.texts.clear()

    ingest = Ingest(data)
    assert ingest.sync() is True            # (at its first look, with nothing seen before: the file is as the index has it)
    said = capsys.readouterr().out
    assert "[ingest] messages.html is a conversation, and is read again as one" in said
    assert "Indexed notes.txt" not in said and "empty.txt" not in said
    assert all(text.startswith("messages") for text in embedder.texts) and embedder.texts
    files = Index.load(index_file(data)).files
    assert files["messages.html"]["facts"]["messages"] == 5 and files["notes.txt"]["facts"] == {}
    assert indexed(data).keys() == {"messages.html", "notes.txt"}

    embedder.texts.clear()
    assert ingest.sync() is False and Ingest(data).sync() is False
    assert embedder.texts == [] and "[ingest]" not in capsys.readouterr().out


def test_of_files_read_before_that_are_no_conversation_it_is_noted_once_that_nothing_is_counted(data, embedder, capsys):
    put(data, "notes.txt", PLUMBER)
    put(data, "alarm.txt", ALARM)
    Ingest(data).sync(settled_only=False)
    as_it_was_read_before(data)
    before = Index.load(index_file(data))
    capsys.readouterr()
    embedder.texts.clear()
    written = os.stat(index_file(data)).st_ino              # (a file written anew is another file; its time may be the same)

    assert Ingest(data).sync() is False                     # nothing of the index's passages changed
    after = Index.load(index_file(data))
    assert {name: about["facts"] for name, about in after.files.items()} == {"notes.txt": {}, "alarm.txt": {}}
    assert after.passages == before.passages and np.array_equal(after.vectors, before.vectors)
    assert embedder.texts == [] and capsys.readouterr().out == ""
    assert os.stat(index_file(data)).st_ino != written
    # ... and at the next look nothing is written at all
    written = os.stat(index_file(data)).st_ino
    assert Ingest(data).sync() is False and os.stat(index_file(data)).st_ino == written


def test_the_search_says_what_was_counted_of_a_document_and_writes_it_about_the_conversation(data, embedder):
    put(data, "messages.html", a_conversation(5))
    put(data, "notes.txt", PLUMBER)
    Ingest(data).sync(settled_only=False)
    search = Search(data)
    assert search.facts_of("messages.html")["messages"] == 5
    assert search.facts_of("notes.txt") == {} and search.facts_of("no such file") == {}
    # one passage of it, and still a passage about it: what is counted of it stands nowhere else
    assert search.how_many_of("messages.html") == 1
    found = {(passage.file, passage.heading): passage.text for passage in search.find("how many messages", 10, 0.0)}
    assert found[("messages.html", "About this document")].splitlines()[:2] == [
        'messages.html is one of my documents: a conversation named "Tobias Renner" of 5 messages, from 14 June 2025 to '
        '16 June 2025: 3 from Tobias Renner and 2 from Mara Lind.',
        "Messages in each month: June 2025: 5."]
    assert ('messages.html: a conversation named "Tobias Renner" of 5 messages, from 14 June 2025 to 16 June 2025\n'
            in found[("my documents", "The list of my documents")] + "\n")


def test_what_was_counted_is_forgotten_with_the_document(data, embedder):
    file = put(data, "messages.html", a_conversation(5))
    ingest = Ingest(data)
    ingest.sync(settled_only=False)
    search = Search(data)
    assert search.facts_of("messages.html")
    file.unlink()
    ingest.sync(settled_only=False)
    assert search.facts_of("messages.html") == {}


def test_the_search_says_what_a_document_is_about_once_its_map_is_written_and_no_longer_when_the_file_changes(data, embedder, capsys):
    """The map (rag/maps.py) is written minutes after the index, by the app (llm/reads.py): the search
    reads it when it is there, without the index having changed."""
    from rag import maps
    handbook = put(data, "handbook.txt", "".join(f"Chapter {n}\n\nRule {n} of the club is about thing{n}.\n\n" for n in range(1, 15)))
    put(data, "notes.txt", PLUMBER)
    ingest = Ingest(data)
    ingest.sync(settled_only=False)
    search = Search(data)

    def about_it() -> str:
        return next(passage["text"] for passage in search._current()
                    if (passage["file"], passage["heading"]) == ("handbook.txt", "About this document"))
    assert search.map_of("handbook.txt") == {} and "What it is about" not in about_it()
    assert search.in_short("handbook.txt", 6000) is None
    assert "with a map" not in capsys.readouterr().out

    index = Index.load(index_file(data))
    made = maps.new("handbook.txt", index.files["handbook.txt"], [p for p in index.passages if p["file"] == "handbook.txt"])
    made["parts"][0]["about"] = "The first rules."
    maps.save(data, made)
    assert search.map_of("handbook.txt") == {}, "half made, it is not used"
    assert search.in_short("handbook.txt", 6000) is None
    made["whole"], made["section"] = "The rules of a sailing club, fourteen of them.", "papers"
    maps.save(data, made)
    assert search.map_of("handbook.txt")["section"] == "papers" and search.map_of("notes.txt") == {}
    assert about_it().splitlines()[1] == "What it is about: The rules of a sailing club, fourteen of them."
    assert "[search] The index has 15 passages of 2 documents, 1 of them with a map" in capsys.readouterr().out
    # ... and it is found by what the document is about, in words the document does not have.
    assert any(found.heading == "About this document" for found in search.find("sailing club", 3, 0.0))
    # The whole of it in short is what the map has, as something found; it is asked for, and not found.
    in_short = search.in_short("handbook.txt", 6000, "Summarize the handbook.", 0.7)
    assert (in_short.file, in_short.heading, in_short.score, in_short.parts) == \
        ("handbook.txt", "what it says from its beginning to its end, part by part", 0.7, ())
    assert in_short.text.splitlines()[:2] == ["What it is about: The rules of a sailing club, fourteen of them.",
                                              f"{made['parts'][0]['called']}: The first rules."]
    assert search.in_short("notes.txt", 6000) is None
    # The list of the documents is to be had whatever is asked, with how close it is to that.
    their_list = search.their_list("What is rule 9 of the handbook?")
    assert (their_list.file, their_list.heading) == ("my documents", "The list of my documents")
    assert their_list.text.splitlines()[0] == "I have 2 documents on this device."
    assert their_list.score == pytest.approx(next(found.score for found in search.find("What is rule 9 of the handbook?", 50, -1.0)
                                                  if found.heading == their_list.heading))
    assert not any(found.heading == in_short.heading for found in search.find("Summarize the handbook.", 50, 0.0))

    handbook.write_text(handbook.read_text() + "Chapter 15\n\nRule 15 is new.\n")
    ingest.sync(settled_only=False)
    assert search.map_of("handbook.txt") == {} and "What it is about" not in about_it()
    assert search.in_short("handbook.txt", 6000) is None
