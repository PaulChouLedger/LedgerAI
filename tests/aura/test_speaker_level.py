"""How loud the speech is made (_normalize_audio in aura/speech/speaker.py)."""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[2]
RATE = 22050


@pytest.fixture
def speaker(monkeypatch):
    monkeypatch.syspath_prepend(str(REPO / "aura"))
    for name in [name for name in sys.modules if name.split(".")[0] in ("core", "speech")]:
        monkeypatch.delitem(sys.modules, name)
    from speech import speaker
    return speaker


def a_sentence(seconds: float = 2.0) -> np.ndarray:
    """A voice-like sound: a 200 Hz tone with overtones that swells and falls
    four times a second, so its loudest moments are several times its
    average, as in speech."""
    t = np.arange(int(RATE * seconds)) / RATE
    tone = np.sin(2 * np.pi * 200 * t) + 0.5 * np.sin(2 * np.pi * 400 * t + 1.0) + 0.3 * np.sin(2 * np.pi * 1400 * t)
    return (tone * np.sin(2 * np.pi * 2 * t) ** 40 * 0.1).astype(np.float32)


def test_no_sample_of_the_speech_is_louder_than_the_loudspeaker_takes(speaker):
    sentence = a_sentence()
    gain = speaker._TARGET_RMS / float(np.sqrt(np.mean(sentence ** 2))) * speaker.TTS_GAIN
    assert float(np.abs(sentence * gain).max()) > 1.5, "the sentence has to be one that does not fit as it is"
    spoken = speaker._normalize_audio(sentence)
    assert 0.8 < float(np.abs(spoken).max()) <= speaker._PEAK + 1e-6


def test_the_loud_moments_are_turned_down_not_cut_off(speaker):
    """Cut off at full scale, samples in a row sit at exactly the same level.
    Turned down, the wave keeps its shape."""
    spoken = speaker._normalize_audio(a_sentence())
    at_the_top = np.abs(spoken) >= float(np.abs(spoken).max()) - 1e-4
    assert not (at_the_top[1:] & at_the_top[:-1]).any(), "two samples in a row at the top is a flat top"
    cut_off = np.clip(spoken * 2, -1.0, 1.0)
    flat = np.abs(cut_off) >= 1.0
    assert (flat[1:] & flat[:-1]).any(), "this is how the test sees a flat top"


def test_the_quiet_parts_keep_the_level_they_were_given(speaker):
    sentence = a_sentence()
    spoken = speaker._normalize_audio(sentence)
    gain = speaker._TARGET_RMS / float(np.sqrt(np.mean(sentence ** 2))) * speaker.TTS_GAIN
    quiet = np.abs(sentence * gain) < 0.3
    far_from_loud = np.convolve((~quiet).astype(float), np.ones(int(RATE * 0.05)), "same") == 0
    assert far_from_loud.sum() > RATE * 0.2
    assert np.allclose(spoken[far_from_loud], (sentence * gain)[far_from_loud], atol=1e-6)


def test_speech_that_fits_is_not_changed(speaker, monkeypatch):
    monkeypatch.setattr(speaker, "TTS_GAIN", 1.0)
    sentence = a_sentence()
    gain = speaker._TARGET_RMS / float(np.sqrt(np.mean(sentence ** 2)))
    assert np.array_equal(speaker._normalize_audio(sentence), sentence * gain)


def test_silence_and_nothing_are_left_alone(speaker):
    assert speaker._normalize_audio(np.zeros(0, dtype=np.float32)).size == 0
    assert not speaker._normalize_audio(np.zeros(100, dtype=np.float32)).any()


def test_a_sound_shorter_than_one_block_fits_too(speaker):
    click = np.array([0.0, 0.5, -1.0, 0.2], dtype=np.float32)
    assert float(np.abs(speaker._normalize_audio(click)).max()) <= speaker._PEAK + 1e-6
