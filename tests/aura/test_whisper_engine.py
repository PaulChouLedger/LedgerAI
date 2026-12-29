"""What the app asks of Whisper for each recording (aura/speech/whisper_engine.py).

The engine is run for real with a stand-in for the faster-whisper library,
which notes how it was called, and how much sound its encoder would have been
given, and answers with the segments the test gives it.
"""

import importlib
import sys
import types
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[2]


FRAMES_A_SECOND = 100       # of the picture of the sound that Whisper's encoder is given


def pad_or_trim(array, length=3000, *, axis=-1):
    """As faster_whisper.audio has it: `array` filled up with silence, or cut, to `length` frames."""
    if array.shape[axis] > length:
        array = array.take(indices=range(length), axis=axis)
    if array.shape[axis] < length:
        widths = [(0, 0)] * array.ndim
        widths[axis] = (0, length - array.shape[axis])
        array = np.pad(array, widths)
    return array


class Model:
    """Stands in for faster_whisper.WhisperModel. Like it, it cuts a recording
    into pieces of `chunk_length` seconds (30 unless it is told) and gives its
    encoder each piece as `pad_or_trim` of its own transcribe module returns
    it, when the segments are read and not before."""

    def __init__(self, name, **settings):
        self.name, self.settings, self.asked, self.segments = name, settings, [], []
        self.encoded = []           # the seconds of sound the encoder was given, each time

    def transcribe(self, audio, **options):
        self.asked.append(options)

        def segments():
            piece = (options.get("chunk_length") or 30) * FRAMES_A_SECOND
            frames = np.zeros((80, len(audio) * FRAMES_A_SECOND // 16000))
            for start in range(0, frames.shape[-1], piece):
                given = sys.modules["faster_whisper.transcribe"].pad_or_trim(frames[:, start:start + piece])
                self.encoded.append(given.shape[-1] / FRAMES_A_SECOND)
            yield from self.segments

        return segments(), None


def faster_whisper(transcribe_pads=True):
    """The library's modules as the engine imports them."""
    package = types.ModuleType("faster_whisper")
    package.WhisperModel = Model
    package.audio = types.ModuleType("faster_whisper.audio")
    package.audio.pad_or_trim = pad_or_trim
    package.transcribe = types.ModuleType("faster_whisper.transcribe")
    if transcribe_pads:
        package.transcribe.pad_or_trim = pad_or_trim       # `from faster_whisper.audio import pad_or_trim`
    return {"faster_whisper": package, "faster_whisper.audio": package.audio,
            "faster_whisper.transcribe": package.transcribe}


def segment(text, log_prob, no_speech):
    return types.SimpleNamespace(text=text, avg_logprob=log_prob, no_speech_prob=no_speech)


@pytest.fixture
def load(monkeypatch):
    """Loads the app's Whisper engine with the stand-in library, or with the one it is given."""
    monkeypatch.syspath_prepend(str(REPO / "aura"))

    def load(library=None):
        for name, module in (library or faster_whisper()).items():
            monkeypatch.setitem(sys.modules, name, module)
        monkeypatch.delitem(sys.modules, "speech.whisper_engine", raising=False)
        module = importlib.import_module("speech.whisper_engine")
        engine = module.WhisperEngine()
        assert engine.load()
        assert engine._model.name == module.MODEL_NAME
        return engine

    yield load
    sys.modules.pop("speech.whisper_engine", None)


@pytest.fixture
def engine(load):
    """The app's Whisper engine, loaded with the stand-in model."""
    return load()


def test_whisper_is_loaded_on_the_gpu_in_the_precision_measured_fastest_there(engine):
    """float16: the same transcripts as int8 on the board, sooner (the numbers are beside COMPUTE_TYPE)."""
    assert engine._model.settings["device"] == "cuda"
    assert engine._model.settings["compute_type"] == "float16"


def test_the_encoder_is_given_24_seconds_however_short_the_recording(engine):
    """Left alone faster-whisper gives it 30, and the encoder takes most of a transcription's time
    (the numbers are beside ENCODER_WINDOW_S)."""
    for seconds in (1, 3, 15.5):
        engine.transcribe(np.zeros(int(16000 * seconds), np.float32))
    assert engine._model.encoded == [24, 24, 24]


def test_a_recording_longer_than_the_encoder_is_given_is_transcribed_in_pieces(engine):
    """Nothing of it is left out: faster-whisper is told to cut where the encoder's window ends."""
    engine.transcribe(np.zeros(16000 * 40, np.float32))
    assert engine._model.asked[-1]["chunk_length"] == 24
    assert engine._model.encoded == [24, 24]


def test_a_faster_whisper_that_fills_a_recording_another_way_is_left_at_30_seconds(load, capsys):
    """The 24 s are had by replacing a function of the library. Where a later version has no such
    function, Whisper runs as that version runs it, and the log says so."""
    engine = load(faster_whisper(transcribe_pads=False))
    assert "the encoder is given 30 s, not 24" in capsys.readouterr().out
    engine._model.transcribe = lambda audio, **options: (engine._model.asked.append(options) or iter([]), None)
    engine.transcribe(np.zeros(16000 * 3, np.float32))
    assert engine._model.asked[-1]["chunk_length"] == 30


def test_whisper_is_given_the_recording_and_no_words_to_expect(engine):
    """No sentence before the transcript: one came back as the transcript of a noise, and hid how
    unsure Whisper is. (The names of his documents are words to know, below.)"""
    engine._model.segments = [segment(" Yes.", -0.4, 0.02)]
    assert engine.transcribe(np.zeros(16000, np.float32)) == ("Yes.", -0.4, 0.02)
    [options] = engine._model.asked
    assert options.get("initial_prompt") is None
    assert options["language"] == "en"
    assert options["condition_on_previous_text"] is False


def test_a_long_recording_comes_back_as_one_text_with_the_average_of_its_scores(engine):
    engine._model.segments = [segment(" What day is it,", -0.2, 0.0), segment(" and who is the plumber?", -0.4, 0.1)]
    text, log_prob, no_speech = engine.transcribe(np.zeros(16000 * 20, np.float32))
    assert text == "What day is it, and who is the plumber?"
    assert (round(log_prob, 3), round(no_speech, 3)) == (-0.3, 0.05)


def test_a_recording_whisper_finds_nothing_in_is_reported_as_no_speech(engine):
    assert engine.transcribe(np.zeros(16000, np.float32)) == ("", -1.0, 1.0)


# --- The names of his documents ---------------------------------------------------------------

class Decoding(Model):
    """A stand-in that decodes as faster-whisper 1.2 does: each piece goes through its own
    `generate_with_fallback` with the words before the transcript, and the piece is given the
    no-speech score of what that returns. The decoder (`self.model.generate`) scores a start with
    words before it as sure speech (0.0), and one without them as `self.no_speech`."""

    def __init__(self, name, **settings):
        super().__init__(name, **settings)
        self.no_speech, self.decoded = 0.3, []
        self.model = types.SimpleNamespace(generate=self._generate)

    def _generate(self, encoder_output, prompts, **options):
        self.decoded.append((prompts[0], options))
        return [types.SimpleNamespace(no_speech_prob=0.0 if prompts[0][0] == "<prev>" else self.no_speech)]

    def generate_with_fallback(self, encoder_output, prompt, tokenizer, options):
        return self.model.generate(encoder_output, [prompt], max_length=448)[0], -0.2, 0.0, 1.0

    def transcribe(self, audio, **options):
        self.asked.append(options)
        hot = options.get("hotwords")
        tokenizer = types.SimpleNamespace(sot_sequence=["<sot>", "<en>", "<transcribe>"], no_timestamps="<nots>")
        prompt = [*(["<prev>", hot] if hot else []), *tokenizer.sot_sequence]
        result, *_ = self.generate_with_fallback("encoded", prompt, tokenizer,
                                                 types.SimpleNamespace(hotwords=hot, without_timestamps=False))
        return iter([segment(" Kettlebridge.", -0.2, result.no_speech_prob)]), None


@pytest.fixture
def documents(tmp_path, monkeypatch):
    """The data folder the app is given, with the ingest's database in it; `add(name, mtime)` puts a
    document there that can be asked about."""
    monkeypatch.syspath_prepend(str(REPO / "aura"))
    from core import config
    from ingest import store
    from ingest.records import READY
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)

    def add(name, mtime_ns=1, ready=True):
        db = store.Store(tmp_path)
        document = store.documents.add(db, name, name.encode().hex().ljust(64, "0")[:64], 10, mtime_ns)
        if ready:
            store.documents.note(db, document.id, state=READY)
        db.close()

    return add


def given_the_names(engine):
    """As aura.py gives them."""
    from core import config
    from llm.library import names_of_documents
    engine.names_from(lambda most: names_of_documents(config.DATA_DIR, most))
    return engine


@pytest.fixture
def named(load):
    library = faster_whisper()
    library["faster_whisper"].WhisperModel = Decoding
    return given_the_names(load(library))


@pytest.mark.parametrize("wires", ["aura/aura.py", "tools/simulate/simulate.py"])
def test_the_app_and_the_simulation_give_whisper_the_names(wires):
    assert "whisper_engine.names_from(lambda most: names_of_documents(config.DATA_DIR, most))" in (REPO / wires).read_text()


def test_whisper_is_given_the_names_of_his_documents_as_words_to_know(named, documents):
    """A name of a document's was written as the possessive and two lower-case words five times of
    eleven on the puck; with the names of its documents given, never (the numbers are beside
    NAMES_GIVEN)."""
    documents("Kettlebridge-Lease-Notes.pdf", mtime_ns=1)
    documents("Money/Harbour_Boat_Costs.xlsx", mtime_ns=2)
    named.transcribe(np.zeros(16000, np.float32))
    assert named._model.asked[-1]["hotwords"] == "Harbour Boat Costs, Kettlebridge Lease Notes"
    assert named._model.asked[-1].get("initial_prompt") is None


def test_the_no_speech_score_is_the_one_whisper_gives_without_the_names(named, documents):
    """Given words before the transcript, Whisper scores a door slam as sure speech (0.00). One step
    of the decoder more, from the start alone, on the same pass of the encoder, gives the score it
    gives with no names, which is what the app and faster-whisper decide by."""
    documents("notes.txt")
    named._model.no_speech = 0.42
    assert named.transcribe(np.zeros(16000, np.float32))[2] == 0.42
    prompt, options = named._model.decoded[-1]
    assert prompt == ["<sot>", "<en>", "<transcribe>"]
    assert options["max_length"] == len(prompt) + 1 and options["return_no_speech_prob"] is True


def test_a_device_with_no_documents_gives_whisper_no_names(named, documents, tmp_path):
    named.transcribe(np.zeros(16000, np.float32))
    assert named._model.asked[-1]["hotwords"] is None, "no database yet"
    documents("being_read.pdf", ready=False)
    named.transcribe(np.zeros(16000, np.float32))
    assert named._model.asked[-1]["hotwords"] is None, "nothing that can be asked about"
    assert len(named._model.decoded) == 2, "and no step of the decoder more"


def test_the_names_are_read_again_when_the_documents_change(named, documents, capsys):
    documents("a.pdf", mtime_ns=1)
    named.transcribe(np.zeros(16000, np.float32))
    named.transcribe(np.zeros(16000, np.float32))
    assert capsys.readouterr().out.count("Whisper is given the names of 1 documents") == 1
    documents("b.pdf", mtime_ns=2)
    named.transcribe(np.zeros(16000, np.float32))
    assert named._model.asked[-1]["hotwords"] == "b, a"
    assert "Whisper is given the names of 2 documents (4 characters)" in capsys.readouterr().out


def test_names_that_do_not_fit_are_left_out_whole(named, documents, monkeypatch):
    monkeypatch.setattr(sys.modules["speech.whisper_engine"], "NAMES_GIVEN", 30)
    documents("a_long_name_of_a_document_indeed.pdf", mtime_ns=3)
    documents("Lease.pdf", mtime_ns=2)
    documents("folder/Lease.pdf", mtime_ns=1)
    named.transcribe(np.zeros(16000, np.float32))
    assert named._model.asked[-1]["hotwords"] == "Lease"


def test_names_that_cannot_be_read_leave_whisper_as_it_was(named, documents, monkeypatch, capsys):
    from ingest import api
    documents("notes.txt")
    monkeypatch.setattr(api, "generation_of", lambda data_dir: 1 / 0)
    for _ in range(2):
        assert named.transcribe(np.zeros(16000, np.float32))[0] == "Kettlebridge."
    assert named._model.asked[-1]["hotwords"] is None
    assert capsys.readouterr().out.count("could not be read, and Whisper is given none") == 1


def test_a_faster_whisper_that_decodes_another_way_gives_whisper_no_names(load, documents, capsys):
    """The score without the names is had through a method of the library; without it the names
    are not given, since its no-speech score would then be worth nothing."""
    documents("notes.txt")
    engine = given_the_names(load())
    assert "Whisper is given no names" in capsys.readouterr().out
    engine.transcribe(np.zeros(16000, np.float32))
    assert engine._model.asked[-1]["hotwords"] is None
