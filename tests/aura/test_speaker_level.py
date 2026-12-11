"""How loud the speech is made (_normalize_audio, _hold_the_peaks and _PeakHolder in
aura/speech/speaker.py)."""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[2]
RATE = 24000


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
    return (tone * (0.05 + np.sin(2 * np.pi * 2 * t) ** 40) * 0.1).astype(np.float32)


def level_of(sentence: np.ndarray) -> float:
    return float(np.sqrt(np.mean(sentence ** 2)))


def test_no_sample_of_the_speech_is_louder_than_the_loudspeaker_takes(speaker):
    sentence = a_sentence()
    gain = speaker._TARGET_RMS / level_of(sentence) * speaker.TTS_GAIN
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
    gain = speaker._TARGET_RMS / level_of(sentence) * speaker.TTS_GAIN
    quiet = np.abs(sentence * gain) < 0.3
    far_from_loud = np.convolve((~quiet).astype(float), np.ones(int(RATE * 0.05)), "same") == 0
    assert far_from_loud.sum() > RATE * 0.2
    assert np.allclose(spoken[far_from_loud], (sentence * gain)[far_from_loud], atol=1e-6)


def test_speech_that_fits_is_not_changed(speaker, monkeypatch):
    monkeypatch.setattr(speaker, "TTS_GAIN", 1.0)
    sentence = a_sentence()
    gain = speaker._TARGET_RMS / level_of(sentence)
    assert np.array_equal(speaker._normalize_audio(sentence), sentence * gain)


def test_silence_and_nothing_are_left_alone(speaker):
    assert speaker._normalize_audio(np.zeros(0, dtype=np.float32)).size == 0
    assert not speaker._normalize_audio(np.zeros(100, dtype=np.float32)).any()


def test_a_sound_shorter_than_one_block_fits_too(speaker):
    click = np.array([0.0, 0.5, -1.0, 0.2], dtype=np.float32)
    assert float(np.abs(speaker._normalize_audio(click)).max()) <= speaker._PEAK + 1e-6


# --- The quiet around the speech -------------------------------------------------------

def test_the_quiet_before_and_after_the_speech_does_not_count_towards_its_level(speaker):
    """The voice begins a sentence with up to 0.9 s of quiet and ends it with
    up to 0.6 s. Counted in, a word would be made twice as loud as a sentence."""
    sentence = a_sentence(0.5)
    quiet = lambda seconds: (np.random.default_rng(1).standard_normal(int(RATE * seconds)) * 0.00007).astype(np.float32)
    with_quiet = np.concatenate([quiet(0.9), sentence, quiet(0.6)])
    assert speaker._level(with_quiet) == pytest.approx(level_of(sentence), rel=0.01)
    assert level_of(with_quiet) < 0.6 * level_of(sentence), "the quiet has to be most of it"
    spoken = speaker._normalize_audio(with_quiet)[int(RATE * 0.9):][:sentence.size]
    assert np.allclose(spoken, speaker._normalize_audio(sentence), atol=1e-4)


# --- A sound that comes in pieces --------------------------------------------------------

@pytest.mark.parametrize("piece", [1, 37, 120, 1920, 5000, 100000])
def test_held_piece_by_piece_the_peaks_are_held_as_in_the_whole(speaker, piece):
    """A sentence is played while the rest of it is still being made, so its
    loudest moments are held as the pieces come. Nothing is heard of where one
    piece ends and the next begins."""
    sentence = a_sentence(1.203) * 12
    assert float(np.abs(sentence).max()) > 1.5
    holder = speaker._PeakHolder()
    given = [holder.take(sentence[at:at + piece]) for at in range(0, sentence.size, piece)] + [holder.rest()]
    assert np.allclose(np.concatenate(given), speaker._hold_the_peaks(sentence), atol=1e-6)


def test_a_piece_is_given_on_as_soon_as_what_follows_cannot_change_it(speaker):
    """Kept back longer, the first sound would come that much later."""
    holder, sentence = speaker._PeakHolder(), a_sentence() * 12
    given = holder.take(sentence[:1920])
    assert 1920 - given.size <= int(RATE * 0.02), "no more than 20 ms are kept back"
    assert given.size + holder.take(sentence[1920:3840]).size + holder.rest().size == 3840


def test_pieces_of_nothing_are_nothing(speaker):
    holder = speaker._PeakHolder()
    assert holder.take(np.zeros(0, dtype=np.float32)).size == 0 and holder.rest().size == 0
