"""The speech as the loudspeaker is given it (_ForTheLoudspeaker, _hold_the_peaks and
_PeakHolder in aura/speech/speaker.py): without what the loudspeaker does not give, its
loud moments turned down, its quiet ones quieter, and no sample over full scale."""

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


def a_tone(hz: float, level: float, seconds: float = 1.0) -> np.ndarray:
    """A steady tone whose level (RMS) is `level`."""
    return (level * np.sqrt(2) * np.sin(2 * np.pi * hz * np.arange(int(RATE * seconds)) / RATE)).astype(np.float32)


def level_of(sound: np.ndarray) -> float:
    return float(np.sqrt(np.mean(sound ** 2)))


def db(ratio: float) -> float:
    return 20 * float(np.log10(ratio))


def over_the_voice(speaker, decibels: float) -> float:
    """The level that lies `decibels` over the one the voice's sentences come at."""
    return speaker.VOICE_LEVEL * 10 ** (decibels / 20)


def loudness_given(speaker) -> float:
    return speaker._TARGET_RMS / speaker.VOICE_LEVEL * speaker.TTS_GAIN


def middle(sound: np.ndarray) -> np.ndarray:
    """A steady sound without its beginning and its end."""
    return sound[int(RATE * 0.2):-int(RATE * 0.2)]


# --- What the loudspeaker does not give ------------------------------------------------

@pytest.mark.parametrize("hz, lost_db", [(125, 31), (160, 19), (200, 10.4), (230, 5.8), (315, 0.6), (400, 0), (1000, 0), (6000, 0)])
def test_what_the_loudspeaker_does_not_give_is_left_out_and_the_rest_is_left_as_it_is(speaker, hz, lost_db):
    """The loudspeaker gives 27 dB less at 160 Hz than at 1000 Hz. The voice's pitch lies there, and
    left in it decides how loud a sentence is taken to be."""
    tone = a_tone(hz, 0.02)
    assert db(level_of(middle(tone)) / level_of(middle(speaker._filtered(tone)))) == pytest.approx(lost_db, abs=0.6)


def test_the_filter_moves_nothing_in_time(speaker):
    """A sound a fraction of a second late against the others would be heard at the start of a sentence."""
    click = np.zeros(2000, dtype=np.float32)
    click[1000] = 1.0
    assert int(np.abs(speaker._filtered(click)).argmax()) == 1000
    made = speaker._ForTheLoudspeaker()
    whole = np.concatenate([made.take(click), made.rest()])
    assert whole.size == click.size and int(np.abs(whole).argmax()) == 1000


# --- Loud moments and quiet ones ---------------------------------------------------------

@pytest.mark.parametrize("over_db, down_db", [(-20, 0), (-6, 0), (-3, 0), (0, 1.5), (3, 3), (9, 6), (17, 10)])
def test_what_is_louder_than_the_voice_usually_is_is_turned_down_by_half_of_what_it_is_over(speaker, over_db, down_db):
    """The voice's loudness moves more within a sentence than a person's does: heard on the puck,
    a sentence began softly and grew too loud."""
    tone = a_tone(1000, over_the_voice(speaker, over_db))
    played = speaker._for_the_loudspeaker(tone)
    assert db(level_of(middle(tone)) * loudness_given(speaker) / level_of(middle(played))) == pytest.approx(down_db, abs=0.1)


def test_a_loud_moment_is_turned_down_from_before_it_begins_and_the_loudness_comes_back_slowly_after_it(speaker):
    """Turned down only once it had begun, its first hundredth of a second would be heard at full
    loudness: a click. Let up at once after it, the loudness would be heard to pump."""
    quiet, loud = a_tone(1000, over_the_voice(speaker, -10), 0.5), a_tone(1000, over_the_voice(speaker, 9), 0.2)
    sound = np.concatenate([quiet, loud, quiet])
    played = speaker._for_the_loudspeaker(sound)
    gain_db = lambda at_s: db(level_of(played[int(RATE * at_s):][:120]) / level_of(sound[int(RATE * at_s):][:120]) / loudness_given(speaker))
    assert gain_db(0.3) == pytest.approx(0, abs=0.1), "far from the loud moment nothing is changed"
    assert gain_db(0.47) == pytest.approx(0, abs=0.1), "25 ms before it nothing is changed yet"
    assert gain_db(0.485) == pytest.approx(-6, abs=0.1), "15 ms before it, it is turned down as far as the loud moment is"
    assert gain_db(0.6) == pytest.approx(-6, abs=0.1)
    after = [gain_db(0.7 + seconds) for seconds in (0.02, 0.05, 0.08)]
    assert after == pytest.approx([-6 + speaker.EVEN_BACK_DB_S / 2 * seconds for seconds in (0.025, 0.055, 0.085)], abs=0.5), \
        "it comes back at half of 60 dB a second, since half of what is over is taken off"
    assert gain_db(0.95) == pytest.approx(0, abs=0.1)


@pytest.mark.parametrize("under_db, more_db", [(-20, 0), (-23, 0), (-30, 7), (-40, 17), (-47, 24), (-60, 24)])
def test_the_quiet_between_words_and_after_the_last_is_made_quieter(speaker, under_db, more_db):
    """What the voice gives there is a breath of noise, heard on the puck as a hiss after a sentence."""
    noise = np.random.default_rng(3).standard_normal(RATE).astype(np.float32)
    noise *= over_the_voice(speaker, under_db) / level_of(speaker._filtered(noise))
    played = speaker._for_the_loudspeaker(noise)
    assert db(level_of(middle(speaker._filtered(noise))) * loudness_given(speaker) / level_of(middle(played))) == pytest.approx(more_db, abs=1.0)


def test_silence_stays_silence_and_nothing_is_nothing(speaker):
    assert speaker._for_the_loudspeaker(np.zeros(0, dtype=np.float32)).size == 0
    silence = speaker._for_the_loudspeaker(np.zeros(1000, dtype=np.float32))
    assert silence.size == 1000 and not silence.any()


@pytest.mark.parametrize("samples", [1, 4, 100, 239, 240, 301, 1000])
def test_a_sound_of_any_length_comes_out_as_long_as_it_went_in(speaker, samples):
    assert speaker._for_the_loudspeaker(a_sentence()[:samples]).size == samples


# --- A sound that comes in pieces --------------------------------------------------------

@pytest.mark.parametrize("piece", [1, 37, 120, 1920, 5000, 100000])
def test_made_piece_by_piece_the_sound_is_what_is_made_of_the_whole(speaker, piece):
    """A sentence is played while the rest of it is still being made. Nothing is heard of where
    one piece ends and the next begins."""
    sentence = a_sentence(1.203) * 8
    made, peaks = speaker._ForTheLoudspeaker(), speaker._PeakHolder()
    given = [peaks.take(made.take(sentence[at:at + piece])) for at in range(0, sentence.size, piece)]
    given += [peaks.take(made.rest()), peaks.rest()]
    whole = speaker._for_the_loudspeaker(sentence)
    assert float(np.abs(whole).max()) > 0.9, "the sentence has to be one whose loudest moments are held"
    assert np.allclose(np.concatenate(given), whole, atol=1e-6)


def test_a_text_made_whole_is_brought_to_the_voices_level_first(speaker):
    """`scale` is what brings a short text, which the voice says at any level, to the level of its sentences."""
    quiet = a_sentence() * 0.1
    assert np.allclose(speaker._for_the_loudspeaker(quiet, scale=10.0), speaker._for_the_loudspeaker(a_sentence()), atol=1e-5)


def test_a_piece_is_given_on_as_soon_as_what_follows_cannot_change_it(speaker):
    """Kept back longer, the first sound would come that much later."""
    made, sentence = speaker._ForTheLoudspeaker(), a_sentence()
    given = made.take(sentence[:1920])
    assert 0 < 1920 - given.size <= int(RATE * 0.045), "no more than 45 ms are kept back"
    assert given.size + made.take(sentence[1920:3840]).size + made.rest().size == 3840


# --- No sample over full scale -----------------------------------------------------------

def too_loud() -> np.ndarray:
    """A sentence whose loudest moments are over full scale."""
    return a_sentence() * 12


def test_no_sample_of_the_speech_is_louder_than_the_loudspeaker_takes(speaker):
    assert float(np.abs(too_loud()).max()) > 1.5, "the sentence has to be one that does not fit as it is"
    assert 0.8 < float(np.abs(speaker._hold_the_peaks(too_loud())).max()) <= speaker._PEAK + 1e-6


def test_the_loud_moments_are_turned_down_not_cut_off(speaker):
    """Cut off at full scale, samples in a row sit at exactly the same level.
    Turned down, the wave keeps its shape."""
    spoken = speaker._hold_the_peaks(too_loud())
    at_the_top = np.abs(spoken) >= float(np.abs(spoken).max()) - 1e-4
    assert not (at_the_top[1:] & at_the_top[:-1]).any(), "two samples in a row at the top is a flat top"
    cut_off = np.clip(spoken * 2, -1.0, 1.0)
    flat = np.abs(cut_off) >= 1.0
    assert (flat[1:] & flat[:-1]).any(), "this is how the test sees a flat top"


def test_the_quiet_parts_keep_the_level_they_were_given(speaker):
    sentence = too_loud()
    spoken = speaker._hold_the_peaks(sentence)
    quiet = np.abs(sentence) < 0.3
    far_from_loud = np.convolve((~quiet).astype(float), np.ones(int(RATE * 0.05)), "same") == 0
    assert far_from_loud.sum() > RATE * 0.2
    assert np.allclose(spoken[far_from_loud], sentence[far_from_loud], atol=1e-6)


def test_speech_that_fits_is_not_changed(speaker):
    sentence = a_sentence()
    assert np.array_equal(speaker._hold_the_peaks(sentence), sentence)


def test_a_sound_shorter_than_one_block_fits_too(speaker):
    click = np.array([0.0, 0.5, -2.0, 0.2], dtype=np.float32)
    assert float(np.abs(speaker._hold_the_peaks(click)).max()) <= speaker._PEAK + 1e-6


@pytest.mark.parametrize("piece", [1, 37, 120, 1920, 5000, 100000])
def test_held_piece_by_piece_the_peaks_are_held_as_in_the_whole(speaker, piece):
    sentence = too_loud()[:int(RATE * 1.203)]
    holder = speaker._PeakHolder()
    given = [holder.take(sentence[at:at + piece]) for at in range(0, sentence.size, piece)] + [holder.rest()]
    assert np.allclose(np.concatenate(given), speaker._hold_the_peaks(sentence), atol=1e-6)


def test_held_peaks_are_given_on_as_soon_as_what_follows_cannot_change_them(speaker):
    holder, sentence = speaker._PeakHolder(), too_loud()
    given = holder.take(sentence[:1920])
    assert 1920 - given.size <= int(RATE * 0.02), "no more than 20 ms are kept back"
    assert given.size + holder.take(sentence[1920:3840]).size + holder.rest().size == 3840


def test_pieces_of_nothing_are_nothing(speaker):
    holder = speaker._PeakHolder()
    assert holder.take(np.zeros(0, dtype=np.float32)).size == 0 and holder.rest().size == 0
    made = speaker._ForTheLoudspeaker()
    assert made.take(np.zeros(0, dtype=np.float32)).size == 0 and made.rest().size == 0


# --- The level of a sound ------------------------------------------------------------------

def test_the_quiet_before_and_after_the_speech_does_not_count_towards_its_level(speaker):
    """The voice begins a sentence with up to 0.9 s of quiet and ends it with
    up to 0.6 s. Counted in, a word would be made twice as loud as a sentence."""
    sentence = a_sentence(0.5)
    quiet = lambda seconds: (np.random.default_rng(1).standard_normal(int(RATE * seconds)) * 0.00007).astype(np.float32)
    with_quiet = np.concatenate([quiet(0.9), sentence, quiet(0.6)])
    assert speaker._level(with_quiet) == pytest.approx(level_of(sentence), rel=0.01)
    assert level_of(with_quiet) < 0.6 * level_of(sentence), "the quiet has to be most of it"
