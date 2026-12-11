"""What the app asks of Whisper for each recording (aura/speech/whisper_engine.py).

The engine is run for real with a stand-in for the faster-whisper library,
which notes how it was called and answers with the segments the test gives it.
"""

import importlib
import sys
import types
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[2]


class Model:
    """Stands in for faster_whisper.WhisperModel."""

    def __init__(self, name, **settings):
        self.name, self.settings, self.asked, self.segments = name, settings, [], []

    def transcribe(self, audio, **options):
        self.asked.append(options)
        return iter(self.segments), None


def segment(text, log_prob, no_speech):
    return types.SimpleNamespace(text=text, avg_logprob=log_prob, no_speech_prob=no_speech)


@pytest.fixture
def engine(monkeypatch):
    """The app's Whisper engine, loaded with the stand-in model."""
    monkeypatch.syspath_prepend(str(REPO / "aura"))
    monkeypatch.setitem(sys.modules, "faster_whisper", types.SimpleNamespace(WhisperModel=Model))
    monkeypatch.delitem(sys.modules, "speech.whisper_engine", raising=False)
    module = importlib.import_module("speech.whisper_engine")
    engine = module.WhisperEngine()
    assert engine.load()
    assert engine._model.name == module.MODEL_NAME
    yield engine
    sys.modules.pop("speech.whisper_engine", None)


def test_whisper_is_loaded_on_the_gpu_in_the_precision_measured_fastest_there(engine):
    """float16: the same transcripts as int8 on the board, sooner (the numbers are beside COMPUTE_TYPE)."""
    assert engine._model.settings["device"] == "cuda"
    assert engine._model.settings["compute_type"] == "float16"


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
