"""From a text to the loudspeaker (aura/speech/speaker.py).

The speaker is run for real, its two threads included. The stand-ins are the
voice (a tone as long as the text, given piece by piece at a pace the test
chooses, in place of the voice's program) and the loudspeaker: the
simulation's `aplay`, which takes as long as the sound lasts and keeps what
it played and when. tests/aura/test_voice.py has the voice's program.
"""

from __future__ import annotations

import json
import os
import random
import re
import stat
import sys
import time
import wave
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[2]
STAND_INS = REPO / "tools" / "simulate" / "bin"
RATE = 24000
CHARACTER_S = 0.02                  # the stand-in voice takes this long over each character
PIECE_S = 0.08                      # and gives its sound in pieces this long, as the voice's program does
VOICE_AT = 0.03                     # how loud the stand-in voice is: its tone goes this high, of full scale


def tone(text: str, at: float = VOICE_AT) -> np.ndarray:
    """The stand-in voice's sound. At 660 Hz the loudspeaker gives all of it, and at VOICE_AT it is
    4 dB under the level the voice's sentences come at, so none of it is turned down as too loud."""
    t = np.arange(int(RATE * CHARACTER_S * len(text))) / RATE
    return (at * np.sin(2 * np.pi * 660 * t)).astype(np.float32)


def loudness_given(module) -> float:
    """What a sentence of the voice is multiplied by on its way to the loudspeaker."""
    return module._TARGET_RMS / module.VOICE_LEVEL * module.TTS_GAIN


def of_a_steady_tone_at_the_voices_level(module) -> float:
    """How loud a short text is played when its sound is a steady tone. It is brought to the level
    the voice's sentences come at, which is 3 dB over where loud moments begin to be turned down
    (EVEN_OVER_DB), and loses half of that."""
    turned_down = -module.EVEN_OVER_DB * (1 - 1 / module.EVEN_RATIO)
    return module._TARGET_RMS * module.TTS_GAIN * 10 ** (-turned_down / 20)


class App:
    """The speaker with what the test needs to see of it."""

    def __init__(self, module, folder: Path):
        self.module, self.folder = module, folder
        self.making_s = 0.0                             # how long the voice takes before the first piece of a sentence
        self.pace = 0.0                                 # and over each second of its sound after that
        self.voice_at = VOICE_AT                        # how loud the voice is
        self.quiet_before_s = 0.0                       # the quiet the voice begins a sentence with
        self.quiet_after_s = 0.0                        # and the quiet it ends one with
        self.dies_away_s = 0.0                          # its last sound falls to nothing over this long, as a word that is whole does
        self.fails_on = None                            # a text the voice cannot make
        self.breaks_off_after_s = None                  # the voice gives this much of a sentence and fails
        self.stops_for = {}                             # {seconds of sound: seconds}: having given so much, it gives nothing for so long
        self.made: list[str] = []
        self.given_up: list[str] = []                   # texts the voice was told to make no more of
        self.events: list[tuple[float, str]] = []
        self.levels: list[float] = []
        self.levels_at: list[float] = []
        from core.bus import bus
        from core.state import state
        self.bus, self.state = bus, state
        for name in ("tts.started", "tts.finished"):
            bus.on(name, lambda _name=name, **_kw: self.events.append((time.time(), _name)))
        self.sentences: list[tuple[float, str]] = []    # what the screen is told she is saying, and when
        bus.on("tts.sentence", lambda text="", **_kw: self.sentences.append((time.time(), text)))
        bus.on("tts.amplitude", lambda level=0.0, **_kw: (self.levels.append(level), self.levels_at.append(time.time())))
        self.speaker = module.Speaker()
        self.speaker.start()
        self.volume = None

    def the_user_sets_the_volume(self, level: int) -> None:
        """As the screen says it when the volume is moved (speech/volume.py)."""
        if self.volume is None:
            from speech.volume import Volume
            self.volume = Volume()
        self.bus.emit("volume.set", level=level)

    def start(self) -> None:
        """Stands in for starting the voice's program."""

    def sound_of(self, text: str):
        """Stands in for the voice: a tone as long as the text, piece by piece."""
        self.made.append(text)
        time.sleep(self.making_s)
        if text == self.fails_on:
            raise RuntimeError("the voice model is gone")
        said = tone(text, self.voice_at)
        if self.dies_away_s:
            dying = min(said.size, int(RATE * self.dies_away_s))
            said[-dying:] *= np.logspace(0.0, -3.5, dying, dtype=np.float32)       # to 70 dB under where it was
        sound = np.concatenate([np.zeros(int(RATE * self.quiet_before_s), dtype=np.float32), said,
                                np.zeros(int(RATE * self.quiet_after_s), dtype=np.float32)])
        piece = int(RATE * PIECE_S)
        try:
            for at in range(0, sound.size, piece):
                if self.breaks_off_after_s is not None and at >= RATE * self.breaks_off_after_s:
                    raise RuntimeError("the voice's program has ended")
                time.sleep(self.pace * PIECE_S + sum(wait for after, wait in self.stops_for.items()
                                                     if at <= RATE * after < at + piece))
                yield sound[at:at + piece]
        except GeneratorExit:
            self.given_up.append(text)
            raise

    def sounds(self) -> list[dict]:
        """What the loudspeaker played, in order: when each sound began, how
        long it is, and its samples (of full scale, channel beside channel)."""
        played = []
        for about in self.folder.glob("*.json"):
            sound = json.loads(about.read_text())
            pcm = about.with_suffix(".pcm").read_bytes()
            sound["seconds"] = len(pcm) / (sound["rate"] * sound["channels"] * 2)
            sound["samples"] = np.frombuffer(pcm[:len(pcm) - len(pcm) % 2], dtype=np.int16) / 32767
            played.append(sound)
        return sorted(played, key=lambda sound: sound["started"])

    def names(self) -> list[str]:
        return [name for _, name in self.events]

    def wait(self, limit: float = 15.0) -> None:
        """Until everything asked for has been said."""
        began = time.time()
        while self.speaker.is_playing():
            assert time.time() - began < limit, "the speaker did not finish"
            time.sleep(0.01)

    def wait_for_sound(self, count: int = 1, limit: float = 5.0) -> None:
        began = time.time()
        while len(self.sounds()) < count:
            assert time.time() - began < limit, "no sound was played"
            time.sleep(0.01)


def seconds_of(sentence: str, module) -> float:
    """How long the sound of a sentence is: the voice's tone and the
    silence the speaker ends it with."""
    return (int(RATE * CHARACTER_S * len(sentence)) + int(RATE * module.END_SILENCE_S)) / RATE


@pytest.fixture
def app(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(REPO / "aura"))
    for name in [name for name in sys.modules if name.split(".")[0] in ("core", "speech")]:
        monkeypatch.delitem(sys.modules, name)
    played = tmp_path / "played"
    played.mkdir()
    monkeypatch.setenv("PATH", f"{STAND_INS}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("AURA_SIM_PLAYED", str(played))
    import core.config
    monkeypatch.setattr(core.config, "SETTINGS_FILE", tmp_path / "app_settings.json")   # this test's settings, not the repo's
    from speech import speaker as module
    monkeypatch.setattr(module, "_diag_said", lambda *_args: None)         # it writes to /tmp
    app = App(module, played)
    app.state.volume = 100                                                 # as loud as she is made, until a test sets another
    monkeypatch.setattr(module, "voice", app)
    yield app
    threads = list(app.speaker._threads)
    app.speaker.stop()
    for thread in threads:
        thread.join(timeout=5.0)


def recording(path: Path, seconds: float = 0.4, rate: int = RATE, channels: int = 1) -> str:
    """A WAV file with a tone in it; with two channels, the second is half as high as the first."""
    samples = (0.3 * np.sin(2 * np.pi * 330 * np.arange(int(rate * seconds)) / rate) * 32767).astype(np.int16)
    if channels == 2:
        samples = np.stack([samples, samples // 2], axis=1).reshape(-1)
    with wave.open(str(path), "wb") as file:
        file.setnchannels(channels), file.setsampwidth(2), file.setframerate(rate)
        file.writeframes(samples.tobytes())
    return str(path)


def in_the_file(path: str) -> np.ndarray:
    """A recording's samples as they are in its file, of full scale."""
    with wave.open(path) as file:
        return np.frombuffer(file.readframes(file.getnframes()), dtype=np.int16) / 32767


def another_aplay(folder: Path, script: str) -> str:
    """A folder to put first on PATH, with an `aplay` that does what `script` says."""
    folder.mkdir()
    program = folder / "aplay"
    program.write_text(f"#!/bin/sh\n{script}\n")
    program.chmod(program.stat().st_mode | stat.S_IEXEC)
    return f"{folder}{os.pathsep}{os.environ['PATH']}"


# --- One thing after another ---------------------------------------------------

def test_what_is_asked_for_is_said_in_order_each_as_one_sound(app):
    sentences = ["The first.", "A second sentence that is longer.", "Third."]
    for sentence in sentences:
        app.speaker.enqueue(sentence)
    app.wait()
    assert app.made == sentences
    assert [sound["seconds"] for sound in app.sounds()] == [seconds_of(sentence, app.module) for sentence in sentences]
    assert all(sound["file"] is None and (sound["rate"], sound["channels"]) == (RATE, 1) for sound in app.sounds())


def test_a_sentence_of_the_reply_on_the_bus_is_said(app):
    app.bus.emit("llm.sentence", text="The plumber is Dev Okafor.")
    app.wait()
    assert app.made == ["The plumber is Dev Okafor."] and len(app.sounds()) == 1


# --- A text of several sentences -----------------------------------------------
# Given two sentences at once the voice now and then never comes out of the pause between them: a noise
# that swells where the second should be, until its program stops it (the Orin NX, 15 December: her
# welcome, and her second ask while she learned a voice). Given a sentence at a time it did not, in 720.

TWO = "That was good. Now tell me what you would do with a week off."


def test_a_text_of_several_sentences_is_given_to_the_voice_a_sentence_at_a_time_and_is_one_sound(app):
    app.speaker.enqueue(TWO)
    app.wait()
    assert app.made == ["That was good.", "Now tell me what you would do with a week off."]
    [sound] = app.sounds()
    assert sound["seconds"] == pytest.approx(sum(seconds_of(sentence, app.module) for sentence in app.made), abs=0.005), \
        "each as a sentence said on its own is, with the silence it ends with"
    assert app.names() == ["tts.started", "tts.finished"], "she speaks once"
    assert [said for _, said in app.sentences] == [TWO], "and the screen is told the text whole, once"


def test_each_of_its_sentences_is_as_loud_as_one_said_alone(app):
    app.speaker.enqueue(TWO)
    app.speaker.enqueue("That was good.")
    app.wait()
    both, alone = app.sounds()
    first = both["samples"][:alone["samples"].size]
    assert np.sqrt(np.mean(first ** 2)) == pytest.approx(np.sqrt(np.mean(alone["samples"] ** 2)), rel=0.02)


@pytest.mark.parametrize("text, sentences", [
    ("The plumber is Dev Okafor.", ["The plumber is Dev Okafor."]),
    ("Hey, I'm Aura. Give me a moment to set things up, and then we can get to work.",
     ["Hey, I'm Aura.", "Give me a moment to set things up, and then we can get to work."]),
    # ... a sentence of two words or fewer is the next one's beginning: alone, the voice said "Hello, Sam."
    # with the name twice in 8 of 12 takes
    ("Hi, Elena. I'm here. What's up?", ["Hi, Elena, I'm here.", "What's up?"]),
    ("Hello, Sam. What's on your mind?", ["Hello, Sam, What's on your mind?"]),
    ("Okay. Let me check the lease.", ["Okay, Let me check the lease."]),
    ("Shutting down in ten seconds. Tap the screen to cancel.", ["Shutting down in ten seconds.", "Tap the screen to cancel."]),
    ("Wait... What? No!", ["Wait...", "What?", "No!"]),
    ('She said "Stop." Then she left.', ['She said "Stop."', "Then she left."]),
    # ... and where a full stop ends nothing, the voice is given no pause to make
    ("Your dentist is Dr. Patel. Her office is on St. Mary's Road.",
     ["Your dentist is Doctor Patel.", "Her office is on St. Mary's Road."]),
    ("It is by J. K. Rowling. She wrote it long ago.", ["It is by J. K. Rowling.", "She wrote it long ago."]),
    ("It is in the U.S. Army shop.", ["It is in the U.S. Army shop."]),
    ("It costs 7.25 dollars. no more.", ["It costs seven point two five dollars. no more."]),
    ("Let me check the lease,", ["Let me check the lease,"]),
    ("Okay.", ["Okay."]),
])
def test_where_a_text_is_cut_into_sentences(app, text, sentences):
    assert app.module._sentences(app.module.spoken(text)) == sentences
    words = lambda said: re.sub(r"[^\w' ]", "", said).split()
    assert words(" ".join(app.module._sentences(app.module.spoken(text)))) == words(app.module.spoken(text)), \
        "nothing of it is lost"


def test_stopped_in_its_first_sentence_the_second_is_not_made(app):
    app.pace = 1.0                              # the voice makes a sentence as fast as it is said
    app.speaker.enqueue(LONG + " And this one is never made.")
    app.wait_for_sound()
    time.sleep(0.3)
    app.speaker.interrupt()
    time.sleep(0.6)
    assert app.made == [LONG] and app.given_up == [LONG] and not app.speaker.is_playing()


def test_a_second_sentence_the_voice_cannot_make_is_in_the_log_and_the_first_is_said(app, capsys):
    app.fails_on = "This one the voice cannot make."
    app.speaker.enqueue("The first of them is said. This one the voice cannot make.")
    app.speaker.enqueue("And she goes on.")
    app.wait()
    assert "[speaker] The voice broke off after 0.7 s of 'The first of them is said. This one the voice cannot make.'" \
        in capsys.readouterr().out
    assert [sound["seconds"] for sound in app.sounds()] == [seconds_of("The first of them is said.", app.module),
                                                            seconds_of("And she goes on.", app.module)]


@pytest.mark.times_a_sound
def test_the_next_sentence_is_made_while_the_one_before_is_played(app):
    """Made only when the one before had ended, each sentence would begin
    half a second and more after the last."""
    app.making_s = 0.5
    sentences = ["This is the first sentence.", "This is the second sentence.", "This is the third sentence."]
    for sentence in sentences:
        app.speaker.enqueue(sentence)
    app.wait()
    first, second, third = app.sounds()
    for before, after in ((first, second), (second, third)):
        between = after["started"] - (before["started"] + before["seconds"])
        assert -0.05 < between < 0.35, f"{between:.2f} s between two sentences"


def played_samples(app) -> np.ndarray:
    [sound] = app.folder.glob("*.pcm")
    return np.frombuffer(sound.read_bytes(), dtype=np.int16) / 32767


def loudness_of(samples: np.ndarray) -> float:
    """Of a tone: its level where it has faded in."""
    return float(np.sqrt(np.mean(samples[int(RATE * 0.05):] ** 2)))


def test_the_voice_is_given_a_sentence_whole_and_what_follows_it_is_silence(app):
    """Given a sentence in pieces, cut at its commas, the voice began again
    at each; and the pauses were noise, heard as a hiss after every phrase."""
    sentence = "One, two; three: four \u2014 five?"
    app.speaker.enqueue(sentence)
    app.wait()
    assert app.made == [sentence]
    samples, said = played_samples(app), tone(sentence).size
    assert samples.size == said + int(RATE * app.module.END_SILENCE_S)
    assert samples[:said].any() and not samples[said:].any()


# --- A long first sentence comes in two parts ---------------------------------------------

FIRST_PART = "The plumber is Dev Okafor of Mill Lane,"
THE_REST = "whose number is on the door of the fridge."


def test_after_the_first_part_of_a_sentence_comes_a_commas_pause_and_after_a_sentence_all_of_the_voices_quiet(app):
    """The voice ends whatever it is given with half a second of quiet. Played whole after a first part,
    it would be a pause of 0.65 s in the middle of a sentence."""
    app.quiet_after_s = 0.5
    for text in (FIRST_PART, THE_REST):
        app.speaker.enqueue(text)
    app.wait()
    assert app.made == [FIRST_PART, THE_REST], "the part is given to the voice with its comma, and no full stop"
    part, rest = (np.frombuffer(sound.read_bytes(), dtype=np.int16) / 32767 for sound in sorted(app.folder.glob("*.pcm")))
    pause = (part.size - tone(FIRST_PART).size) / RATE
    assert pause == pytest.approx(app.module.PART_QUIET_S + app.module.END_SILENCE_S, abs=0.011) and 0.2 <= pause <= 0.3
    said = tone(FIRST_PART).size
    assert np.abs(part[:said]).max() > 0.1 and np.abs(part[said + int(RATE * 0.03):]).max() < 0.001, "and it is quiet"
    assert rest.size == tone(THE_REST).size + int(RATE * (0.5 + app.module.END_SILENCE_S)), "a sentence ends as before"


def test_the_first_part_of_a_short_answer_is_said_like_that_too(app):
    """A text under WHOLE_UNDER characters is made whole before it is played."""
    part = "As of last March,"
    assert len(part) < app.module.WHOLE_UNDER
    app.quiet_after_s = 0.5
    app.speaker.enqueue(part)
    app.wait()
    assert app.made == [part]
    assert played_samples(app).size == pytest.approx(tone(part).size + RATE * (app.module.PART_QUIET_S + app.module.END_SILENCE_S), abs=RATE * 0.011)


def test_a_pause_in_the_middle_of_a_first_part_is_played_whole_and_as_it_comes(app):
    """Only the quiet at the end is left out, and which quiet that is, is known when the voice has finished."""
    module = app.module
    word, pause, end = tone("Yes, on Tuesday"), np.zeros(int(RATE * 0.32), dtype=np.float32), np.zeros(int(RATE * 0.56), dtype=np.float32)
    whole = np.concatenate([word, pause, word, end])
    piece, given = int(RATE * PIECE_S), []

    def voice():
        for at in range(0, whole.size, piece):
            yield whole[at:at + piece]
            given.append((at + piece, sum(part.size for part in out)))

    out = []
    for part in module._to_its_last_sound(voice()):
        out.append(part)
    kept = word.size + pause.size + word.size + int(RATE * module.PART_QUIET_S)
    assert np.array_equal(np.concatenate(out), whole[:kept])
    in_the_pause = [(came, went) for came, went in given if word.size + int(RATE * module.PART_QUIET_S) <= came <= word.size + pause.size]
    assert in_the_pause and all(went == word.size + int(RATE * module.PART_QUIET_S) for _, went in in_the_pause[:-1]), \
        "of a quiet that may be the end, a comma's pause is given at once and the rest held back"
    before_the_end = word.size + pause.size + word.size
    assert all(came - went < pause.size for came, went in given if came <= before_the_end), "and no sound is held back"


def test_the_voice_is_told_to_make_no_more_of_a_first_part_she_was_stopped_in(app):
    part = SOME_SECONDS[:-1] + ","
    app.pace = 1.0
    app.speaker.enqueue(part)
    app.wait_for_sound()
    time.sleep(0.3)
    app.speaker.interrupt()
    time.sleep(0.4)
    assert app.given_up == [part]


def test_the_screen_is_told_a_sentence_said_in_two_parts_as_far_as_she_has_come_in_it(app):
    """Each thing it is told takes the place of the one before in her bubble: told the rest alone,
    it would show a sentence without its beginning."""
    app.making_s = 0.2
    for text in (FIRST_PART, THE_REST, "He comes on Tuesday."):
        app.speaker.enqueue(text)
    app.wait()
    assert [text for _, text in app.sentences] == [FIRST_PART, f"{FIRST_PART} {THE_REST}", "He comes on Tuesday."]
    first, second, _ = app.sounds()
    assert abs(app.sentences[1][0] - second["started"]) < 0.25, "the whole sentence when the rest of it begins to sound"


@pytest.mark.parametrize("what_ends_it", ["she is stopped", "the next reply begins"])
def test_a_first_part_whose_sentence_never_came_is_not_the_beginning_of_the_next_answer(app, what_ends_it):
    """A reply that is cancelled, or cut at its length, leaves a first part with no rest."""
    app.speaker.enqueue(FIRST_PART)
    app.wait()
    if what_ends_it == "she is stopped":
        app.speaker.interrupt()
    else:
        app.bus.emit("llm.started", text="And the electrician?")
    app.speaker.enqueue("The electrician is Marta Lind.")
    app.wait()
    assert [text for _, text in app.sentences] == [FIRST_PART, "The electrician is Marta Lind."]


# --- The sound is played as the voice makes it -----------------------------------------

SOME_SECONDS = "This sentence takes the voice a good while to make, all of four seconds, as the long ones do on the board."


@pytest.mark.times_a_sound
def test_a_sentence_begins_to_sound_while_the_rest_of_it_is_still_being_made(app):
    """Made whole first, a sentence of four seconds that takes two to make
    would begin two seconds after it was asked for."""
    app.pace = 0.5
    asked = time.time()
    app.speaker.enqueue(SOME_SECONDS)
    app.wait()
    [sound] = app.sounds()
    assert sound["started"] - asked < 0.5, "the sound waited for the whole sentence"
    assert sound["seconds"] == seconds_of(SOME_SECONDS, app.module), "and all of it was played"
    assert time.time() - asked < sound["seconds"] + 1.0


@pytest.mark.times_a_sound
def test_a_sentence_whose_sound_comes_in_lumps_is_played_without_a_break(app, capsys):
    """The voice's program gives a little sound, nothing for half a second,
    and then a second or two at once. Played from the first lump, the
    loudspeaker would run out before the second came."""
    app.stops_for = {0.24: 0.5, 1.2: 0.6}
    asked = time.time()
    app.speaker.enqueue(SOME_SECONDS)
    app.wait()
    [sound] = app.sounds()
    took = time.time() - sound["started"]
    assert 0.4 < sound["started"] - asked < 0.8, "it waits for the lead, and no longer"
    assert sound["seconds"] == seconds_of(SOME_SECONDS, app.module)
    assert took < sound["seconds"] + 0.15, f"the loudspeaker waited for sound: {took - sound['seconds']:.2f} s"
    assert "fell behind" not in capsys.readouterr().out


def test_a_sentence_that_comes_all_at_once_does_not_wait(app):
    asked = time.time()
    app.speaker.enqueue(SOME_SECONDS)                   # pace 0: the voice gives it as fast as it can be read
    app.wait()
    [sound] = app.sounds()
    assert sound["started"] - asked < 0.3


def test_she_can_be_stopped_while_a_sentence_waits_for_its_lead(app):
    app.stops_for = {0.08: 5.0}
    app.speaker.enqueue(SOME_SECONDS)
    time.sleep(0.3)
    app.speaker.interrupt()
    time.sleep(0.3)
    assert not app.speaker.is_playing() and app.sounds() == []
    app.stops_for = {}
    app.speaker.enqueue("And she says what is asked next.")
    app.wait()
    assert len(app.sounds()) == 1


def test_the_sound_played_piece_by_piece_is_the_sound_of_the_whole(app):
    sentence = "Every piece of it follows the one before with nothing left out and nothing said twice."
    app.voice_at = 1.0                          # loud enough to be turned down, and for its loudest moments to be held
    app.pace = 0.2
    app.speaker.enqueue(sentence)
    app.wait()
    whole = app.module._for_the_loudspeaker(tone(sentence, 1.0))
    faded_in = int(RATE * 0.1)                  # the speaker fades the voice's first 30 ms in, which the whole here is not
    assert float(np.abs(tone(sentence, 1.0)).max() * loudness_given(app.module)) > 5.0, "it has to be turned down a good deal"
    assert 0.9 < float(np.abs(played_samples(app)).max()) <= app.module._PEAK + 1e-3
    assert np.allclose(played_samples(app)[faded_in:whole.size], whole[faded_in:], atol=2e-4)


def test_the_quiet_the_voice_begins_a_sentence_with_is_not_played(app):
    """The voice's program begins every sentence with 0.3 to 0.9 s of quiet:
    played, it would be that much more wait before the first word."""
    app.quiet_before_s = 0.5
    for sentence in ("A sentence that the voice begins late, as it does every one.", "Yes."):
        app.speaker.enqueue(sentence)
    app.wait()
    for sound, sentence in zip(sorted(app.folder.glob("*.pcm")), app.made):
        samples = np.frombuffer(sound.read_bytes(), dtype=np.int16) / 32767
        lead = samples.size - tone(sentence).size - int(RATE * app.module.END_SILENCE_S)
        assert 0 <= lead <= app.module._LEAD_IN, f"{lead / RATE:.2f} s of quiet before the voice"
        assert np.abs(samples[lead + int(RATE * 0.02):lead + int(RATE * 0.1)]).max() > 0.1, "the voice's first sound is there"


def test_a_voice_slower_than_the_loudspeaker_is_in_the_log(app, capsys):
    app.pace = 1.6
    app.speaker.enqueue("This one the voice makes more slowly than it is played, and it goes on for a good while after the loudspeaker has caught up with it.")
    app.wait()
    [line] = [line for line in capsys.readouterr().out.splitlines() if line.startswith("[speaker] Said")]
    assert "the voice fell behind, and the loudspeaker had nothing to play for" in line
    assert float(re.search(r"play for (\d+\.\d+) s", line).group(1)) > 0.3


@pytest.mark.times_a_sound
def test_a_voice_that_keeps_ahead_of_the_loudspeaker_is_not_said_to_fall_behind(app, capsys):
    app.pace = 0.25
    app.speaker.enqueue("This one the voice makes four times as fast as it is played.")
    app.wait()
    [line] = [line for line in capsys.readouterr().out.splitlines() if line.startswith("[speaker] Said")]
    assert "fell behind" not in line


def test_a_sentence_the_voice_stops_in_the_middle_of_a_sound_is_in_the_log(app, capsys):
    """The voice's program ends a sentence with 0.2 s of nothing, a moment after its model says the
    sentence is over. "... of LedgerAI." was over too soon for it: the user heard "LedgerA". Nobody at
    the log can hear her, so the log says when a sentence is loud right up to the nothing."""
    app.state.active_user_name = "Maria Lopez"
    app.quiet_after_s = 0.2
    app.speaker.enqueue("The invoice was sent to Maria Lopez by LedgerAI.")
    app.wait()
    [line] = [line for line in capsys.readouterr().out.splitlines() if "stopped in the middle of a sound" in line]
    assert 'was sent to <name> by LedgerAI."' in line and "Maria" not in line
    assert "were 4 dB under its level" in line          # the stand-in's tone, which is 4 dB under the voice's sentences


def test_a_sentence_whose_last_sound_dies_away_has_no_such_line(app, capsys):
    app.quiet_after_s, app.dies_away_s = 0.2, 0.25
    app.speaker.enqueue("The invoice was sent to Maria Lopez by the company.")
    app.wait()
    said = capsys.readouterr().out
    assert "[speaker] Said" in said and "stopped in the middle of a sound" not in said


def test_the_sound_is_what_it_was_whether_or_not_its_end_is_looked_at(app):
    """Looking at the end changes nothing of what is played, and a sentence that is stopped still
    tells the voice to make no more of it."""
    app.pace = 1.0
    app.speaker.enqueue("A sentence that is stopped before the voice has made the whole of it, which takes a while.")
    app.wait_for_sound()
    app.speaker.interrupt()
    began = time.time()
    while not app.given_up:
        assert time.time() - began < 5.0, "the voice was not told to make no more of it"
        time.sleep(0.01)


def test_when_the_voice_breaks_off_what_it_made_is_played_and_the_rest_is_said(app, capsys):
    app.breaks_off_after_s = 0.4
    app.speaker.enqueue("The voice gives the beginning of this one and then no more of it.")
    app.wait()
    app.breaks_off_after_s = None
    app.speaker.enqueue("And this one whole, a good while after.")
    app.wait()
    first, second = app.sounds()
    assert 0.3 < first["seconds"] < 0.5 and second["seconds"] == seconds_of("And this one whole, a good while after.", app.module)
    assert app.names() == ["tts.started", "tts.finished"] * 2
    assert "[speaker] The voice broke off after 0.4 s of 'The voice gives the beginning" in capsys.readouterr().out


def test_the_voice_is_told_to_make_no_more_of_a_sentence_she_was_stopped_in(app):
    app.pace = 1.0
    app.speaker.enqueue(SOME_SECONDS)
    app.wait_for_sound()
    time.sleep(0.3)
    app.speaker.interrupt()
    time.sleep(0.4)
    assert app.given_up == [SOME_SECONDS]


# --- How loud ---------------------------------------------------------------------------

def test_a_sentence_is_played_at_the_voices_level_times_what_speech_is_given(app):
    """Its loudness cannot be set from the whole of it: it is playing before
    the whole has been made. The voice says its sentences at one level
    (VOICE_LEVEL), which is brought to the loudness speech is given.
    tests/aura/test_speaker_level.py has what happens to its loud moments and its quiet ones."""
    sentence = "A sentence to be heard across the room."
    app.speaker.enqueue(sentence)
    app.wait()
    samples, said = played_samples(app), tone(sentence).size
    assert loudness_of(samples[:said]) == pytest.approx(VOICE_AT / np.sqrt(2) * loudness_given(app.module), rel=0.01)


@pytest.mark.parametrize("voice_at", [0.02, 0.1, 0.4])
def test_a_word_or_two_is_brought_to_the_loudness_speech_is_given_however_the_voice_said_it(app, voice_at):
    """The voice says "Okay." far more quietly than a sentence, and "Hello!"
    far louder. A text that short is made whole, which takes a moment, and
    its loudness set from the whole of it."""
    app.voice_at = voice_at
    app.speaker.enqueue("Yes, of course.")
    app.wait()
    # (within a twentieth: the tone is so short that its fading in counts)
    assert loudness_of(played_samples(app)[:tone("Yes, of course.").size]) == pytest.approx(of_a_steady_tone_at_the_voices_level(app.module), rel=0.05)


def test_the_quiet_around_a_word_does_not_make_it_louder(app):
    """The loudness is set from the speech alone, not from the speech and
    the quiet around it, which is most of a short text's sound."""
    app.quiet_before_s = 0.5
    app.speaker.enqueue("Yes.")
    app.wait()
    samples = played_samples(app)
    voiced = samples[np.abs(samples) > 0.01]
    assert float(np.sqrt(np.mean(voiced ** 2))) == pytest.approx(of_a_steady_tone_at_the_voices_level(app.module), rel=0.1)


def test_a_recording_is_played_in_its_turn_and_as_it_is_in_its_file(app, tmp_path, capsys):
    clip = recording(tmp_path / "welcome.wav", rate=22050)
    app.speaker.enqueue("Before it.")
    app.speaker.enqueue_wav(clip)
    app.speaker.enqueue("After it.")
    app.wait()
    before, welcome, after = app.sounds()
    assert [sound["rate"] for sound in (before, welcome, after)] == [RATE, 22050, RATE]
    assert welcome["seconds"] == pytest.approx(0.4, abs=0.001)
    assert np.array_equal(welcome["samples"], in_the_file(clip)), "sample for sample, at the loudest volume"
    assert "[speaker] Playing welcome.wav (0.4 s)" in capsys.readouterr().out


def test_a_recording_with_two_channels_is_played_with_both(app, tmp_path):
    clip = recording(tmp_path / "chime.wav", rate=48000, channels=2)
    app.speaker.enqueue_wav(clip)
    app.wait()
    [chime] = app.sounds()
    assert (chime["rate"], chime["channels"]) == (48000, 2) and chime["seconds"] == pytest.approx(0.4, abs=0.001)
    assert np.array_equal(chime["samples"], in_the_file(clip))


def test_a_recording_that_is_not_16_bit_is_left_out(app, tmp_path, capsys):
    with wave.open(str(tmp_path / "old.wav"), "wb") as file:
        file.setnchannels(1), file.setsampwidth(1), file.setframerate(8000)
        file.writeframes(bytes(4000))
    app.speaker.enqueue_wav(str(tmp_path / "old.wav"))
    app.wait()
    assert app.sounds() == [] and app.names() == ["tts.started", "tts.finished"]
    assert "its samples are 8-bit, not 16-bit" in capsys.readouterr().out


def test_a_recording_that_is_not_there_is_not_asked_for(app, tmp_path, capsys):
    app.speaker.enqueue_wav(str(tmp_path / "missing.wav"))
    assert not app.speaker.is_playing() and app.events == []
    assert "WAV not found" in capsys.readouterr().out


# --- As loud as the user has set (speech/volume.py) ---------------------------------------

THREE_SECONDS = ("This sentence goes on for three seconds, so that the volume can be turned down while it is being said, "
                 "and turned down it is, by the user, on the screen.")


def under(level: int) -> float:
    """What a sound's samples are multiplied by at `level` of the volume: ten decibels less for each halving."""
    return 10 ** (-10 / 20 * np.log2(100 / level))


def heights(samples: np.ndarray, rate: int = RATE) -> np.ndarray:
    """How high a tone goes in each 5 ms of it."""
    block = rate // 200
    return np.abs(samples[:samples.size - samples.size % block]).reshape(-1, block).max(axis=1)


def test_at_half_the_volume_what_she_says_is_ten_decibels_quieter_and_the_same_otherwise(app):
    app.speaker.enqueue(LONG)
    app.wait()
    app.the_user_sets_the_volume(50)
    app.speaker.enqueue(LONG)
    app.wait()
    loudest, half = (sound["samples"] for sound in app.sounds())
    assert loudest.size == half.size and under(50) == pytest.approx(10 ** -0.5)
    assert np.abs(half - loudest * under(50)).max() <= 1.01 / 32767, "sample for sample, to the nearest step of 16 bits"


def test_the_ring_shows_her_voice_and_not_the_volume(app):
    """It is as thick as her voice is loud while she speaks. Turned down she would be a thin ring, and
    at nothing no ring at all."""
    levels = []
    for volume in (100, 25, 0):
        app.the_user_sets_the_volume(volume)
        app.levels.clear()
        app.speaker.enqueue(LONG)
        app.wait()
        levels.append(max(app.levels))
    assert levels[0] > 0.1 and levels[1] == pytest.approx(levels[0], rel=0.02) and levels[2] == pytest.approx(levels[0], rel=0.02)


def test_at_nothing_she_is_silent_and_takes_as_long_over_it(app):
    app.the_user_sets_the_volume(0)
    app.speaker.enqueue("The capital of France is Paris.")
    app.wait()
    [sound] = app.sounds()
    assert not sound["samples"].any() and sound["seconds"] == pytest.approx(seconds_of("The capital of France is Paris.", app.module))
    assert app.names() == ["tts.started", "tts.finished"] and [text for _, text in app.sentences] == ["The capital of France is Paris."]


def test_a_level_set_while_she_speaks_is_heard_a_third_of_a_second_later_and_comes_evenly(app):
    """Without a limit to how far ahead of the loudspeaker the sound is given to aplay, the pipe and aplay
    held a second and a half of it at the old level. And a level put on from one sample to the next is a click."""
    app.speaker.enqueue(THREE_SECONDS)
    app.wait_for_sound()
    time.sleep(1.2)
    set_at = time.time()
    app.the_user_sets_the_volume(50)
    app.wait()
    [sound] = app.sounds()
    high = heights(sound["samples"])
    before, after = float(np.median(high[100:200])), float(np.median(high[-140:-40]))    # 0.5 to 1 s in; the last half second of the tone
    assert after == pytest.approx(before * under(50), rel=0.03)
    falls = int(np.argmax((high < before * 0.97) & (np.arange(high.size) > 100))) * 0.005
    has_fallen = int(np.argmax((high <= after * 1.03) & (np.arange(high.size) > 100))) * 0.005
    heard_after = falls - (set_at - sound["started"])
    assert -0.1 < heard_after < 0.6, f"heard {heard_after:.2f} s after it was set"       # FED_AHEAD_S, and the stand-in's start
    assert 0.01 <= has_fallen - falls <= 0.035, "over a fiftieth of a second"
    tone_alone = np.abs(np.diff(sound["samples"][RATE // 2:RATE])).max()                 # from one sample to the next, before
    assert np.abs(np.diff(sound["samples"])).max() <= tone_alone * 1.02, "no step in it"


@pytest.mark.times_a_sound
def test_a_speaker_that_is_held_up_while_it_gives_aplay_the_sound_says_so_in_the_log(app, monkeypatch, capsys):
    """aplay has a third of a second in hand. Through "dmix" it says nothing when it runs out, so the speaker does."""
    asked, level = [], app.module.gain

    def held_up_once():
        asked.append(time.monotonic())
        if len(asked) == 40:                    # 0.8 s into the sentence
            time.sleep(0.8)
        return level()

    monkeypatch.setattr(app.module, "gain", held_up_once)
    app.speaker.enqueue(LONG)
    app.wait()
    said = capsys.readouterr().out
    late = re.search(r"\[speaker\] The sound was there and aplay was given it late: "
                     r"the loudspeaker had nothing to play for about (\d\.\d\d) s", said)
    assert late and 0.4 <= float(late.group(1)) <= 0.7, said    # 0.8 s, less what aplay had in hand
    assert app.sounds()[0]["seconds"] == pytest.approx(seconds_of(LONG, app.module)), "all of it is played all the same"


def test_a_sentence_given_to_aplay_in_time_has_no_such_line_in_the_log(app, capsys):
    app.pace = 0.5                              # the voice gives it in pieces, twice as fast as it is played
    app.speaker.enqueue(LONG)
    app.speaker.enqueue("And a short one.")
    app.wait()
    assert "given it late" not in capsys.readouterr().out


@pytest.mark.parametrize("channels", [1, 2])
def test_a_recording_is_played_as_loud_as_the_user_has_set_too(app, tmp_path, channels):
    clip = recording(tmp_path / "welcome.wav", rate=22050, channels=channels)
    app.the_user_sets_the_volume(50)
    app.speaker.enqueue_wav(clip)
    app.wait()
    [welcome] = app.sounds()
    assert welcome["channels"] == channels and welcome["seconds"] == pytest.approx(0.4, abs=0.001)
    assert np.abs(welcome["samples"] - in_the_file(clip) * under(50)).max() <= 1.01 / 32767


def test_from_one_level_to_another_both_channels_go_evenly_and_together(app):
    at_the_volume = app.module._at_the_volume
    left_right = np.full(960, 0.5, dtype=np.float32)                                    # 480 samples of each channel
    played = np.frombuffer(at_the_volume(left_right, 1.0, 0.5, channels=2), dtype=np.int16).reshape(-1, 2) / 32767
    assert np.array_equal(played[:, 0], played[:, 1])
    assert played[0, 0] == pytest.approx(0.5, abs=1e-4) and played[-1, 0] == pytest.approx(0.25, abs=1e-4)
    assert np.diff(played[:, 0]).max() <= 0 and np.diff(played[:, 0]).min() > -0.001
    assert at_the_volume(np.array([2.0, -2.0, 0.25], dtype=np.float32), 1.0, 1.0) == np.array([32767, -32767, 8192], dtype="<i2").tobytes()


# --- Speaking, and not ------------------------------------------------------------

def test_the_app_is_told_once_that_she_speaks_and_once_that_she_has_finished(app):
    """Before the first sound, so the listener stops listening in time; and
    not between the sentences of one answer."""
    app.making_s = 0.3
    for sentence in ("The first sentence.", "The second sentence."):
        app.speaker.enqueue(sentence)
    assert app.names() == ["tts.started"] and app.state.playing and app.speaker.is_playing()
    app.wait()
    assert app.names() == ["tts.started", "tts.finished"] and not app.state.playing
    first, second = app.sounds()
    assert app.events[0][0] < first["started"] - 0.25
    assert app.events[1][0] >= second["started"] + second["seconds"] - 0.05, "finished when the last sound has ended"


def test_she_speaks_again_for_what_is_asked_after_she_finished(app):
    app.speaker.enqueue("One.")
    app.wait()
    app.speaker.enqueue("Two.")
    app.wait()
    assert app.names() == ["tts.started", "tts.finished"] * 2


@pytest.mark.parametrize("text", ["", "   ", "...", "?!", "**", "<pause>"])
def test_a_text_with_nothing_to_say_is_not_said(app, text):
    app.speaker.enqueue(text)
    app.bus.emit("llm.sentence", text=text)
    assert not app.speaker.is_playing() and app.events == [] and app.made == []


@pytest.mark.parametrize("text", ["GGGGGGGGGGGG", "GG", "the the the the the", "aaaaaaaaab aaa"])
def test_what_the_model_writes_when_it_has_gone_wrong_is_not_said(app, text, capsys):
    app.bus.emit("llm.sentence", text=text)
    assert not app.speaker.is_playing() and app.made == []
    assert "[speaker] Dropped degenerate output" in capsys.readouterr().out


@pytest.mark.parametrize("text", ["Yes.", "No no no.", "It is 100,000.", "10,000.", "Mississippi.", "I do. I do. I do.", "Hmm.",
                                  "It goes knock knock knock on the door."])
def test_a_real_answer_is_not_taken_for_that(app, text):
    assert not app.module._is_garbage(app.module.spoken(text))


@pytest.mark.times_a_sound
def test_the_log_has_what_is_needed_to_time_a_sentence(app, capsys):
    app.making_s = 0.2
    app.speaker.enqueue("The capital of France is Paris.")
    app.wait()
    lines = [line for line in capsys.readouterr().out.splitlines() if line.startswith("[speaker] Sa")]
    assert len(lines) == 2
    assert re.fullmatch(r'\[speaker\] Saying "The capital of France is Paris\.", begun 0\.[2-4]\d s after it was asked for', lines[0]), lines[0]
    assert re.fullmatch(r"\[speaker\] Said 0\.8 s, made in 0\.2\d s", lines[1]), lines[1]


def test_the_log_does_not_have_the_users_name_in_what_she_says(app, capsys):
    """A greeting has it since 14 December, whenever the app has a name ("Hello, Elena Marsh. What's
    on your mind?"): she says it and the screen shows it, and the log says <name>."""
    app.state.active_user_name = "Elena Marsh"
    shown = []
    app.bus.on("tts.sentence", lambda text="", **_kw: shown.append(text))
    app.fails_on = "Elena Marsh, that cannot be said."
    for sentence in ("Hello, Elena Marsh. What's on your mind?", "Elena Marsh, that cannot be said.",
                     "Elena Marshall is somebody else."):
        app.speaker.enqueue(sentence)
    app.wait()
    out = capsys.readouterr().out
    assert '[speaker] Saying "Hello, <name>. What\'s on your mind?", begun' in out
    assert "[speaker] Cannot say '<name>, that cannot be said.'" in out
    assert '[speaker] Saying "Elena Marshall is somebody else."' in out, "the name, and not a word that begins with it"
    assert "Elena Marsh." not in out and "Elena Marsh," not in out
    assert shown[0] == "Hello, Elena Marsh. What's on your mind?", "shown as it is"
    assert app.made[:2] == ["Hello, Elena Marsh.", "What's on your mind?"], "and said as it is, a sentence at a time"
    app.state.active_user_name = None
    app.speaker.enqueue("Hello. I'm listening.")
    app.wait()
    assert '[speaker] Saying "Hello. I\'m listening."' in capsys.readouterr().out


@pytest.mark.times_a_sound
def test_the_screen_is_told_how_loud_the_sound_is_as_it_plays(app, tmp_path):
    app.speaker.enqueue_wav(recording(tmp_path / "clip.wav", seconds=0.6))
    app.wait()
    time.sleep(0.1)
    assert 15 <= len(app.levels) <= 31, "every 20 ms of 0.6 s"
    assert max(app.levels) == pytest.approx(1.0) and min(app.levels) >= 0.0 and app.levels[-1] == 0.0
    assert 0.4 < app.levels_at[-1] - app.levels_at[0] < 0.9, "each as its part of the sound is played"


# --- Stopping ---------------------------------------------------------------------------

LONG = "This sentence goes on for some time, so that it can be stopped while it is being said out loud."


@pytest.mark.times_a_sound
def test_the_screen_is_told_each_sentence_as_its_sound_begins_and_as_it_is_written(app, tmp_path):
    """What the voice is given is not what was written: "020 7946 0143" is given digit by digit, in words. The screen
    shows the sentence as the model wrote it, without the marks that are not read out."""
    app.making_s = 0.3
    app.speaker.enqueue("Ring **Dr. Patel** on 020 7946 0143.")
    app.speaker.enqueue_wav(recording(tmp_path / "chime.wav"))
    app.speaker.enqueue("It is  open\nuntil 5:00 pm")
    app.wait()
    assert [text for _, text in app.sentences] == ["Ring Dr. Patel on 020 7946 0143.", "It is open until 5:00 pm"]
    assert app.made[0].startswith("Ring Doctor Patel on zero two zero"), "the voice was given other words"
    first, chime, second = app.sounds()
    for (told, _), sound in zip(app.sentences, (first, second)):
        assert abs(told - sound["started"]) < 0.25, "told when the sound begins, not when it was asked for or made"
    assert app.sentences[0][0] - app.events[0][0] > 0.25, "and so after the app was told that she speaks"


def test_the_phrase_said_while_an_answer_is_worked_out_is_said_before_the_answer_and_shown(app):
    """"Let me check the lease.", which the client gives it before the answer's first sentence (llm/client.py):
    it is said as a sentence is, the answer after it, and the screen is told both as each begins to sound (the
    user, 14 December: "filler phrases are part of the conversation as reponses to user so should be part of
    thread")."""
    app.making_s = 0.2
    app.bus.emit("llm.started", text="Who signed the lease?")
    app.bus.emit("llm.filler", text="Let me check the lease.")
    app.bus.emit("llm.sentence", text="Mara Voss signed it.")
    app.wait()
    assert [text for _, text in app.sentences] == ["Let me check the lease.", "Mara Voss signed it."]
    phrase, answer = app.sounds()
    assert answer["started"] >= phrase["ended"] - 0.05, "the answer waits for the phrase's end"
    assert [event for _, event in app.events].count("tts.started") == 1, "one speech, with no silence between the two"


def test_the_screen_is_not_told_a_sentence_that_is_never_heard(app):
    app.making_s = 0.3
    app.fails_on = "The second cannot be made."
    for sentence in ("The first is said in full, to its end.", "The second cannot be made.", "The third is stopped before it sounds."):
        app.speaker.enqueue(sentence)
    app.speaker.enqueue("GGGGGGGGGGGGGGGGGGGGGGGG")
    app.wait_for_sound()
    app.speaker.interrupt()
    app.wait()
    assert [text for _, text in app.sentences] == ["The first is said in full, to its end."]


def test_stopping_ends_the_sound_at_once_and_nothing_asked_for_before_is_said(app):
    for sentence in (LONG, "A second sentence.", "A third sentence."):
        app.speaker.enqueue(sentence)
    app.wait_for_sound()
    time.sleep(0.4)
    stopped = time.time()
    app.speaker.interrupt()
    assert not app.speaker.is_playing() and not app.state.playing
    assert app.names() == ["tts.started", "tts.finished"]
    time.sleep(1.0)
    [sound] = app.sounds()
    assert sound["seconds"] < stopped - sound["started"] + 0.15, "the sound went on after it was stopped"
    assert app.names() == ["tts.started", "tts.finished"]


def test_a_sentence_being_made_when_she_is_stopped_is_not_said(app):
    app.making_s = 0.5
    app.speaker.enqueue("It was being made.")
    app.speaker.enqueue("It is never made.")
    time.sleep(0.2)
    app.speaker.interrupt()
    time.sleep(1.2)
    assert app.made == ["It was being made."] and app.sounds() == []
    assert app.names() == ["tts.started", "tts.finished"] and not app.speaker.is_playing()


def test_what_is_asked_for_after_stopping_is_said(app):
    """As when the user asks the next question while the last is answered."""
    app.making_s = 0.3
    app.speaker.enqueue(LONG)
    app.speaker.enqueue("Of the old answer.")
    app.wait_for_sound()
    app.speaker.interrupt()
    app.speaker.enqueue("The new answer.")
    assert app.speaker.is_playing()
    app.wait()
    assert app.sounds()[-1]["seconds"] == seconds_of("The new answer.", app.module) and len(app.sounds()) == 2
    assert "Of the old answer." not in app.made or len(app.sounds()) == 2
    assert app.names() == ["tts.started", "tts.finished"] * 2


def test_stopping_when_nothing_is_said_tells_the_app_nothing(app):
    app.speaker.interrupt()
    assert app.events == []


def test_the_user_speaking_over_her_stops_her(app):
    app.speaker.enqueue(LONG)
    app.wait_for_sound()
    app.bus.emit("bargein")
    assert not app.speaker.is_playing()
    time.sleep(0.3)
    assert app.sounds()[0]["seconds"] < 1.0


def test_muting_stops_her_and_nothing_is_said_until_unmuted(app, tmp_path):
    app.speaker.enqueue(LONG)
    app.wait_for_sound()
    app.bus.emit("mute.toggled", muted=True)
    assert not app.speaker.is_playing()
    app.speaker.enqueue("Said while muted.")
    app.bus.emit("llm.sentence", text="A sentence while muted.")
    app.speaker.enqueue_wav(recording(tmp_path / "clip.wav"))
    time.sleep(0.5)
    assert not app.speaker.is_playing() and len(app.sounds()) == 1 and app.made == [piece for piece in app.made if "muted" not in piece]
    app.bus.emit("mute.toggled", muted=False)
    app.speaker.enqueue("Said again.")
    app.wait()
    assert len(app.sounds()) == 2


def test_stop_ends_the_speech_and_the_two_threads(app):
    threads = list(app.speaker._threads)
    app.speaker.enqueue(LONG)
    app.wait_for_sound()
    app.speaker.stop()
    for thread in threads:
        thread.join(timeout=2.0)
    assert len(threads) == 2 and not any(thread.is_alive() for thread in threads)
    assert not app.speaker.is_playing() and app.sounds()[0]["seconds"] < 1.5


# --- When something fails -------------------------------------------------------------

def test_a_sentence_the_voice_cannot_make_is_left_out_and_the_rest_is_said(app, capsys):
    app.fails_on = "The second."
    for sentence in ("The first.", "The second.", "The third."):
        app.speaker.enqueue(sentence)
    app.wait()
    assert len(app.sounds()) == 2 and app.names() == ["tts.started", "tts.finished"]
    assert "[speaker] Cannot say 'The second.': the voice model is gone" in capsys.readouterr().out


def test_a_file_that_is_not_a_recording_is_left_out(app, tmp_path, capsys):
    (tmp_path / "notes.wav").write_text("not a sound")
    app.speaker.enqueue_wav(str(tmp_path / "notes.wav"))
    app.speaker.enqueue("After it.")
    app.wait()
    assert len(app.sounds()) == 1 and app.names() == ["tts.started", "tts.finished"]
    assert "[speaker] Cannot say" in capsys.readouterr().out


def test_a_loudspeaker_that_cannot_be_opened_is_in_the_log_with_what_aplay_said(app, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("PATH", another_aplay(tmp_path / "broken", 'echo "aplay: audio open error: No such device" >&2; exit 1'))
    app.speaker.enqueue("Nobody hears this.")
    app.wait()
    assert app.names() == ["tts.started", "tts.finished"] and not app.state.playing
    assert "[speaker] aplay failed (exit 1): aplay: audio open error: No such device" in capsys.readouterr().out


def test_a_loudspeaker_that_stops_taking_sound_does_not_leave_her_speaking(app, tmp_path, monkeypatch, capsys):
    """She would be "speaking" for good, and the listener deaf."""
    monkeypatch.setattr(app.module, "APLAY_PATIENCE_S", 0.5)
    monkeypatch.setenv("PATH", another_aplay(tmp_path / "stuck", "exec sleep 60"))
    began = time.time()
    app.speaker.enqueue("Short.")
    app.wait()
    assert seconds_of("Short.", app.module) + 0.5 <= time.time() - began < 4.0
    assert app.names() == ["tts.started", "tts.finished"]
    assert "[speaker] aplay was still running" in capsys.readouterr().out


def test_no_program_called_aplay_is_in_the_log_and_she_is_not_left_speaking(app, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("PATH", str(tmp_path))
    app.speaker.enqueue("Nobody hears this.")
    app.wait()
    assert app.names() == ["tts.started", "tts.finished"]
    assert "[speaker] Cannot play 'Nobody hears this.'" in capsys.readouterr().out


# --- The text as the voice is given it ----------------------------------------------

@pytest.mark.parametrize("written, given", [
    # What it lost before: the last word of a sentence, when it was one of these.
    ('Turn right.', 'Turn right.'),
    ('That is all right.', 'That is all right.'),
    ('It is okay.', 'It is okay.'),
    # It ends as a sentence.
    ('Yes', 'Yes.'),
    ('Is it?', 'Is it?'),
    ('She said: "call me after five."', 'She said: "call me after five."'),
    # The first part of a long sentence goes on: no full stop after its comma.
    ('The plumber is Dev Okafor,', 'The plumber is Dev Okafor,'),
    ('Before the trip you need three things:', 'Before the trip you need three things:'),
    ('It was serviced on 14 March 2027;', 'It was serviced on the fourteenth of March twenty twenty-seven;'),
    # Marks that are not read out.
    ('The password is **sunflower-42**.', 'The password is sunflower-forty-two.'),
    ('# Boiler\nIt is *off* <pause> now', 'Boiler It is off now.'),
    ('## The *boiler* is in room #4', 'The boiler is in room number four.'),
    # Titles and abbreviations: no full stop is left inside the sentence.
    ("Dr. Patel's surgery opens at 8 a.m. and closes at 6 p.m.", "Doctor Patel's surgery opens at eight am and closes at six pm."),
    ('Ring Mr. Okafor, Mrs. Marsh or Ms. Arden.', 'Ring Mister Okafor, Missus Marsh or Miz Arden.'),
    ('Prof. Lee vs. the council, e.g. on parking, i.e. the permits.',
     'Professor Lee versus the council, for example on parking, that is the permits.'),
    ('At 7:30 P.M. on 3 March.', 'At seven thirty pm on the third of March.'),
    ('It closes at 6 p.m. The surgery is on Mill Lane.', 'It closes at six pm. The surgery is on Mill Lane.'),
    # Times, and how long.
    ('The lesson is from 5:00 pm to 5:30 pm.', 'The lesson is from five pm to five thirty pm.'),
    ('It opens at 9:00 and the bus is at 7:05.', "It opens at nine o'clock and the bus is at seven oh five."),
    ('Between 9:15 and 10:33, or at 06:45.', 'Between nine fifteen and ten thirty-three, or at six forty-five.'),
    ('The film lasts 1:00:30.', 'The film lasts one hour and thirty seconds.'),
    # Measures.
    ('It is 21°C, or 70 °F, and -5 at night.', 'It is twenty-one degrees Celsius, or seventy degrees Fahrenheit, and minus five at night.'),
    ('The sofa is 2 m wide, 1 m deep and weighs 45 kg.', 'The sofa is two meters wide, one meter deep and weighs forty-five kilograms.'),
    ('The reading was 12,345.67 kWh, at 70 mph, 50% up.',
     'The reading was twelve thousand three hundred and forty-five point six seven kilowatt hours, at seventy miles an hour, fifty percent up.'),
    # Money.
    ('It costs $1,250.75 a year.', 'It costs one thousand two hundred and fifty dollars and seventy-five cents a year.'),
    ('It is $84.50.', 'It is eighty-four dollars and fifty cents.'),
    ('That is $1, or £1.01, or €2,000.', 'That is one dollar, or one pound and one penny, or two thousand euros.'),
    ('You paid £84.00.', 'You paid eighty-four pounds.'),
    ('A house for $3.5 million, $2 million down.', 'A house for three point five million dollars, two million dollars down.'),
    ('The house cost £3.5m, the car $25k.', 'The house cost three point five million pounds, the car twenty-five thousand dollars.'),
    ('The bill is $1250000.', 'The bill is one million two hundred and fifty thousand dollars.'),
    # Numbers to dial or to copy down are said digit by digit.
    ('Ring 020 7946 0143.', 'Ring zero two zero, seven nine four six, zero one four three.'),
    ('Call 555-0142 or +44 20 7946 0143.',
     'Call five five five, zero one four two or plus four four, two zero, seven nine four six, zero one four three.'),
    ('The account is 4471902, the meter G4 802213, the part 5550142-B.',
     'The account is four four seven one nine zero two, the meter G four, eight zero two two one three, the part five five five zero one four two-B.'),
    # A code: its letters and its digits one by one.
    ('Membership RA-22017, flight TP1351.', 'Membership R A, two two zero one seven, flight T P, one three five one.'),
    ('The policies are HL-20-883154, NG-4471-0098 and HH-4471-K.',
     'The policies are H L, two zero, eight eight three one five four, N G, four four seven one, zero zero nine eight and H H, four four seven one, K.'),
    ('Room B101.', 'Room B, one zero one.'),
    ('Fault code F2 on the M25 near junction 15, in Q4-2025, with COVID-19.',
     'Fault code F two on the M twenty-five near junction fifteen, in Q four-twenty twenty-five, with COVID-nineteen.'),
    ('An iPhone15, Year-2025 and ABCDEFG-123.', 'An iPhone fifteen, Year-twenty twenty-five and ABCDEFG-one hundred and twenty-three.'),
    ('The alarm code is 2749.', 'The alarm code is two seven four nine.'),
    ('The PIN is 0042, the door code: 918273.', 'The PIN is zero zero four two, the door code: nine one eight two seven three.'),
    ('The code is 2749 and the room 101.', 'The code is two seven four nine and the room one hundred and one.'),
    ('The postcode is SW1A 1AA, or M1 4BT.', 'The postcode is S W one A, one A A, or M one, four B T.'),
    # Quantities, places in a row, and parts.
    ('In 2026 it had done 262,400 miles and cost 12,000.50.',
     'In twenty twenty-six it had done two hundred and sixty-two thousand four hundred miles and cost twelve thousand point five zero.'),
    ('It weighs 180 pounds and cost 1500 pounds.', 'It weighs one hundred and eighty pounds and cost one thousand five hundred pounds.'),
    ('Pi is 3.14159265, the reading 1234567.5.',
     'Pi is three point one four one five nine two six five, the reading one million two hundred and thirty-four thousand five hundred and sixty-seven point five.'),
    ('The 3rd time, on the 21st floor, 1/2 a mile on, with 3/4 of it, in version 3.5.1.',
     'The third time, on the twenty-first floor, half a mile on, with three quarters of it, in version three point five point one.'),
    ('Ages 10-12, pages 3 - 5.', 'Ages ten to twelve, pages three to five.'),
    # Years and dates.
    ('Built in 1905, sold in 1999, again in 2005 and in 2027, in the 1990s.',
     'Built in nineteen oh five, sold in nineteen ninety-nine, again in two thousand and five and in twenty twenty-seven, in the nineteen nineties.'),
    ('The 2024-2025 year began on 2025-09-01.',
     'The twenty twenty-four to twenty twenty-five year began on the first of September twenty twenty-five.'),
    ('On 14 March 2027, the 3rd of May, or March 14.', 'On the fourteenth of March twenty twenty-seven, the third of May, or March fourteenth.'),
    ('Her birthday is on 14/03/2027, or 01/09/25.', 'Her birthday is on fourteen, three, twenty twenty-seven, or one, nine, twenty-five.'),
])
def test_the_text_as_the_voice_is_given_it(app, written, given):
    assert app.module.spoken(written) == given


# The voice loses its way in a stretch of some 90 of its tokens with no comma
# in it (measured: words lost and said twice, then sounds that are not words).

@pytest.mark.parametrize("written, given", [
    # Before a word a speaker would take a breath at, as near the middle as there is one.
    ("You are summoned to serve as a juror at Fairhaven Crown Court on Monday 9 November 2026 at 9:15 AM.",
     "You are summoned to serve as a juror at Fairhaven Crown Court, on Monday the ninth of November twenty twenty-six at nine fifteen AM."),
    ("The car insurance policy only covers named driver Elena Marsh and does not allow any driver under 25 to be added to the policy.",
     "The car insurance policy only covers named driver Elena Marsh, and does not allow any driver under twenty-five to be added to the policy."),
    # Not after "is": "the meeting is, on Thursday".
    ("The next residents' association meeting is on Thursday 11 June 2026 at 7:30 PM at Priya Nair's house.",
     "The next residents' association meeting is on Thursday the eleventh of June twenty twenty-six, at seven thirty PM at Priya Nair's house."),
    # One that has a comma where it is needed is left as it was written.
    ("A day trip to Sintra is booked for Monday 15 June, and dinner at Mesa de Lume is planned for Wednesday 17 June at 8 in the evening.",
     "A day trip to Sintra is booked for Monday the fifteenth of June, and dinner at Mesa de Lume is planned for Wednesday the seventeenth of June at eight in the evening."),
])
def test_a_long_stretch_without_a_comma_is_given_one(app, written, given):
    assert app.module.spoken(written) == given


def test_no_stretch_the_voice_is_given_is_too_long_to_say_in_one_go(app):
    words = ("the boiler and a letter at noon which nobody on the road until then was sure of because it rained "
             "for days with no end in sight so we waited by the door").split()
    chosen = random.Random(7)
    for _ in range(300):
        text = " ".join(chosen.choice(words) for _ in range(chosen.randint(5, 120))).capitalize() + "."
        given = app.module.spoken(text)
        assert all(len(stretch) <= app.module.BREATH_CHARS for stretch in re.split(r"(?<=[,;:.!?])", given)), given
        assert given.replace(",", "") == text, "nothing but commas was added"
        if len(text) <= app.module.BREATH_CHARS:
            assert given == text


def test_a_word_too_long_to_say_in_one_go_is_given_as_it_is(app):
    assert app.module.spoken("A" + "a" * 300 + " it said.") == "A" + "a" * 300 + " it said."


def test_the_boots_lines_are_written_to_a_file_as_they_would_be_said(app, tmp_path):
    took_ms = app.module._synth_to_file("Welcome back, Dr. Marsh", "warm", str(tmp_path / "line.wav"))
    assert app.made == ["Welcome back, Doctor Marsh."] and took_ms > 0
    with wave.open(str(tmp_path / "line.wav")) as file:
        assert (file.getframerate(), file.getnchannels(), file.getsampwidth()) == (RATE, 1, 2)
        samples = np.frombuffer(file.readframes(file.getnframes()), dtype=np.int16) / 32767
    said = tone("Welcome back, Doctor Marsh.").size
    assert loudness_of(samples[:said]) == pytest.approx(of_a_steady_tone_at_the_voices_level(app.module), rel=0.03)
    assert samples.size == said + int(RATE * app.module.END_SILENCE_S) and not samples[said:].any()


# --- Loading the voice ----------------------------------------------------------------

@pytest.mark.parametrize("starts", [True, False])
def test_the_boot_is_told_when_starting_the_voice_is_over_whether_it_worked_or_not(app, monkeypatch, starts, capsys):
    def start():
        if not starts:
            raise FileNotFoundError("models/pocket-tts/pocket-tts is missing")
    monkeypatch.setattr(app, "start", start)
    app.module.warm_local_tts_background()
    assert app.module._local_tts_ready.wait(2.0)
    time.sleep(0.05)
    said = capsys.readouterr().out
    assert ("[speaker] The voice could not be started: models/pocket-tts/pocket-tts is missing" in said) is not starts
    assert ("[speaker] The voice is ready" in said) is starts
    assert app.made == (["Ready."] if starts else []), "it says a word once, so the first sentence does not wait for it"


# --- The rest of the app ----------------------------------------------------------------

def test_the_app_no_longer_reaches_into_the_speaker_or_gives_it_a_style():
    for name in ("aura/aura.py", "aura/dialog/conversation.py", "aura/dialog/household.py", "aura/boot/orchestrator.py"):
        source = (REPO / name).read_text()
        assert "_wav_q" not in source and "_sentence_q" not in source, name
        assert not re.search(r"\benqueue\([^)\n]*style", source), name


def test_nothing_but_the_speaker_says_whether_she_is_speaking():
    """core/state.py used to put "tts.finished" on the bus by itself fifteen
    seconds after she began, mid-answer."""
    source = (REPO / "aura" / "core" / "state.py").read_text()
    assert "tts." not in source.split('"""', 2)[2].replace('"tts.started" and "tts.finished" on the bus', "")
