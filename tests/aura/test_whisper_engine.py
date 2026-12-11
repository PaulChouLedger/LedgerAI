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
    """A prompt comes back as the transcript of a noise, and hides how unsure Whisper is."""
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
