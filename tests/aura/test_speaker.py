"""From a text to the loudspeaker (aura/speech/speaker.py).

The speaker is run for real, its two threads included. The stand-ins are the
voice (a tone as long as the text, made in a time the test chooses, in place
of Piper) and the loudspeaker: the simulation's `aplay`, which takes as long
as the sound lasts and keeps what it played and when.
"""

from __future__ import annotations

import json
import os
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
RATE = 22050
CHARACTER_S = 0.02                  # the stand-in voice takes this long over each character


def tone(text: str) -> np.ndarray:
    t = np.arange(int(RATE * CHARACTER_S * len(text))) / RATE
    return (0.1 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)


class App:
    """The speaker with what the test needs to see of it."""

    def __init__(self, module, folder: Path):
        self.module, self.folder = module, folder
        self.making_s = 0.0                             # how long the voice takes to make a sentence
        self.fails_on = None                            # a text the voice cannot make
        self.made: list[str] = []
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

    def voice(self, text: str) -> list[np.ndarray]:
        """A tone for each sentence of the text, as Piper gives a sound for each."""
        self.made.append(text)
        time.sleep(self.making_s)
        if text == self.fails_on:
            raise RuntimeError("the voice model is gone")
        return [tone(sentence) for sentence in re.split(r"(?<=[.!?])\s+", text)]

    def sounds(self) -> list[dict]:
        """What the loudspeaker played, in order: when each sound began, how
        long it is, how long the whole of it would be, and its file if it was one."""
        played = []
        for about in self.folder.glob("*.json"):
            sound = json.loads(about.read_text())
            sound["seconds"] = about.with_suffix(".pcm").stat().st_size / (sound["rate"] * sound["channels"] * 2)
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
    """How long the sound of a sentence is: the voice's tone, the pause
    after its last mark, and the silence the speaker ends it with."""
    return (int(RATE * CHARACTER_S * len(sentence)) + int(RATE * module._PAUSE_AFTER[sentence[-1]])
            + int(RATE * module.END_SILENCE_S)) / RATE


@pytest.fixture
def app(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(REPO / "aura"))
    for name in [name for name in sys.modules if name.split(".")[0] in ("core", "speech")]:
        monkeypatch.delitem(sys.modules, name)
    played = tmp_path / "played"
    played.mkdir()
    monkeypatch.setenv("PATH", f"{STAND_INS}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("AURA_SIM_PLAYED", str(played))
    from speech import speaker as module
    monkeypatch.setattr(module, "_diag_said", lambda *_args: None)         # it writes to /tmp
    app = App(module, played)
    monkeypatch.setattr(module, "_piper_sentences", app.voice)
    yield app
    threads = list(app.speaker._threads)
    app.speaker.stop()
    for thread in threads:
        thread.join(timeout=5.0)


def recording(path: Path, seconds: float = 0.4, rate: int = RATE) -> str:
    samples = (0.3 * np.sin(2 * np.pi * 330 * np.arange(int(rate * seconds)) / rate) * 32767).astype(np.int16)
    with wave.open(str(path), "wb") as file:
        file.setnchannels(1), file.setsampwidth(2), file.setframerate(rate)
        file.writeframes(samples.tobytes())
    return str(path)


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


def test_the_voice_is_given_a_sentence_whole_and_what_follows_it_is_silence(app):
    """Given a sentence in pieces, cut at its commas, the voice began again
    at each; and the pauses were noise, heard as a hiss after every phrase."""
    sentence = "One, two; three: four \u2014 five?"
    app.speaker.enqueue(sentence)
    app.wait()
    assert app.made == [sentence]
    samples, said = played_samples(app), tone(sentence).size
    pause = int(RATE * app.module._PAUSE_AFTER["?"]) + int(RATE * app.module.END_SILENCE_S)
    assert samples.size == said + pause
    assert samples[:said].any() and not samples[said:].any()


def test_text_of_several_sentences_has_a_pause_after_each(app):
    app.speaker.enqueue("It is ready. Shall I read it to you?")
    app.wait()
    first, second = tone("It is ready.").size, tone("Shall I read it to you?").size
    between, after = (int(RATE * app.module._PAUSE_AFTER[mark]) for mark in ".?")
    samples = played_samples(app)
    assert samples.size == first + between + second + after + int(RATE * app.module.END_SILENCE_S)
    assert not samples[first:first + between].any() and samples[first + between:first + between + second].any()


def test_the_speech_is_brought_to_the_loudness_speech_is_given(app):
    """tests/aura/test_speaker_level.py has what happens to its loudest moments."""
    sentence = "A sentence to be heard across the room."
    app.speaker.enqueue(sentence)
    app.wait()
    samples, said = played_samples(app), tone(sentence).size
    loudness = float(np.sqrt(np.mean(samples[:said] ** 2)))
    assert loudness == pytest.approx(app.module._TARGET_RMS * app.module.TTS_GAIN, rel=0.01)


def test_a_short_sentence_is_as_loud_as_a_long_one(app):
    """The loudness is set from the speech alone, not from the speech and
    the silence it ends with, which is most of a short sentence's sound."""
    app.speaker.enqueue("Yes.")
    app.wait()
    loudness = float(np.sqrt(np.mean(played_samples(app)[:tone("Yes.").size] ** 2)))
    assert loudness == pytest.approx(app.module._TARGET_RMS * app.module.TTS_GAIN, rel=0.02)


def test_a_recording_is_played_from_its_file_in_its_turn(app, tmp_path):
    clip = recording(tmp_path / "welcome.wav")
    app.speaker.enqueue("Before it.")
    app.speaker.enqueue_wav(clip)
    app.speaker.enqueue("After it.")
    app.wait()
    assert [sound["file"] for sound in app.sounds()] == [None, clip, None]
    assert app.sounds()[1]["seconds"] == pytest.approx(0.4, abs=0.001)


def test_a_recording_that_is_not_there_is_not_asked_for(app, tmp_path, capsys):
    app.speaker.enqueue_wav(str(tmp_path / "missing.wav"))
    assert not app.speaker.is_playing() and app.events == []
    assert "WAV not found" in capsys.readouterr().out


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


def test_the_log_has_what_is_needed_to_time_a_sentence(app, capsys):
    app.making_s = 0.2
    app.speaker.enqueue("The capital of France is Paris.")
    app.wait()
    [line] = [line for line in capsys.readouterr().out.splitlines() if line.startswith("[speaker] Saying")]
    assert ' s, made in 0.2' in line and ' s after it was asked for: "The capital of France is Paris."' in line


def test_the_screen_is_told_how_loud_the_sound_is_as_it_plays(app, tmp_path):
    app.speaker.enqueue_wav(recording(tmp_path / "clip.wav", seconds=0.6))
    app.wait()
    time.sleep(0.1)
    assert 15 <= len(app.levels) <= 31, "every 20 ms of 0.6 s"
    assert max(app.levels) == pytest.approx(1.0) and min(app.levels) >= 0.0 and app.levels[-1] == 0.0
    assert 0.4 < app.levels_at[-1] - app.levels_at[0] < 0.9, "each as its part of the sound is played"


# --- Stopping ---------------------------------------------------------------------------

LONG = "This sentence goes on for some time, so that it can be stopped while it is being said out loud."


def test_the_screen_is_told_each_sentence_as_its_sound_begins_and_as_it_is_written(app, tmp_path):
    """What the voice is given is not what was written: "020 7946 0143" is given digit by digit. The screen
    shows the sentence as the model wrote it, without the marks that are not read out."""
    app.making_s = 0.3
    app.speaker.enqueue("Ring **Dr. Patel** on 020 7946 0143.")
    app.speaker.enqueue_wav(recording(tmp_path / "chime.wav"))
    app.speaker.enqueue("It is  open\nuntil 5:00 pm")
    app.wait()
    assert [text for _, text in app.sentences] == ["Ring Dr. Patel on 020 7946 0143.", "It is open until 5:00 pm"]
    assert app.made[0].startswith("Ring Doctor Patel on 0 2 0"), "the voice was given other words"
    first, chime, second = app.sounds()
    for (told, _), sound in zip(app.sentences, (first, second)):
        assert abs(told - sound["started"]) < 0.25, "told when the sound begins, not when it was asked for or made"
    assert app.sentences[0][0] - app.events[0][0] > 0.25, "and so after the app was told that she speaks"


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
    ("Turn right.", "Turn right."),
    ("That is all right.", "That is all right."),
    ("It is okay.", "It is okay."),
    # It ends as a sentence.
    ("Yes", "Yes."),
    ("Is it?", "Is it?"),
    ('She said: "call me after five."', 'She said: "call me after five."'),
    # Marks that are not read out.
    ("The password is **sunflower-42**.", "The password is sunflower-42."),
    ("# Boiler\nIt is *off* <pause> now", "Boiler It is off now."),
    ("## The *boiler* is in room #4", "The boiler is in room #4."),
    # Titles and abbreviations: no full stop is left inside the sentence.
    ("Dr. Patel's surgery opens at 8 a.m. and closes at 6 p.m.", "Doctor Patel's surgery opens at 8 am and closes at 6 pm."),
    ("Ring Mr. Okafor, Mrs. Marsh or Ms. Arden.", "Ring Mister Okafor, Missus Marsh or Miz Arden."),
    ("Prof. Lee vs. the council, e.g. on parking, i.e. the permits.", "Professor Lee versus the council, for example on parking, that is the permits."),
    ("At 7:30 P.M. on 3 March.", "At 7:30 pm on 3 March."),
    ("It closes at 6 p.m. The surgery is on Mill Lane.", "It closes at 6 pm. The surgery is on Mill Lane."),
    # Times.
    ("The lesson is from 5:00 pm to 5:30 pm.", "The lesson is from 5 pm to 5:30 pm."),
    ("It opens at 9:00 and the bus is at 7:05.", "It opens at 9 o'clock and the bus is at 7 oh 5."),
    ("The film lasts 1:00:30.", "The film lasts 1:00:30."),
    ("It is 21°C, or 70 °F.", "It is 21 degrees Celsius, or 70 degrees Fahrenheit."),
    # Money.
    ("It costs $1,250.75 a year.", "It costs 1,250 dollars and 75 cents a year."),
    ("It is $84.50.", "It is 84 dollars and 50 cents."),
    ("That is $1, or £1.01, or €2,000.", "That is 1 dollar, or 1 pound and 1 penny, or 2,000 euros."),
    ("You paid £84.00.", "You paid 84 pounds."),
    ("A $3.5 million house, $2 million down.", "A $3.5 million house, $2 million down."),
    # Numbers to dial or to copy down are said digit by digit.
    ("Ring 020 7946 0143.", "Ring 0 2 0, 7 9 4 6, 0 1 4 3."),
    ("Call 555-0142 or +44 20 7946 0143.", "Call 5 5 5, 0 1 4 2 or plus 4 4, 2 0, 7 9 4 6, 0 1 4 3."),
    ("The account is 4471902, the meter G4 802213, the part 5550142-B.", "The account is 4 4 7 1 9 0 2, the meter G4, 8 0 2 2 1 3, the part 5 5 5 0 1 4 2-B."),
    # A code: its letters and its digits one by one.
    ("Membership RA-22017, flight TP1351.", "Membership R A, 2 2 0 1 7, flight T P, 1 3 5 1."),
    ("The policies are HL-20-883154, NG-4471-0098 and HH-4471-K.",
     "The policies are H L, 2 0, 8 8 3 1 5 4, N G, 4 4 7 1, 0 0 9 8 and H H, 4 4 7 1, K."),
    ("Room B101.", "Room B, 1 0 1."),
    ("Fault code F2 on the M25 near junction 15, in Q4-2025, with COVID-19.",
     "Fault code F2 on the M25 near junction 15, in Q4-2025, with COVID-19."),
    ("An iPhone15, Year-2025 and ABCDEFG-123.", "An iPhone15, Year-2025 and ABCDEFG-123."),
    # Quantities, years, dates and times are left to the voice.
    ("In 2026 it had done 262,400 miles and cost 12,000.50.", "In 2026 it had done 262,400 miles and cost 12,000.50."),
    ("The code is 2749 and the room 101.", "The code is 2749 and the room 101."),
    ("The 2024-2025 year began on 2025-09-01, or 01/09/2025.", "The 2024-2025 year began on 2025-09-01, or 01/09/2025."),
    ("Pi is 3.14159265, the reading 1234567.5 and the bill $1250000.", "Pi is 3.14159265, the reading 1234567.5 and the bill 1250000 dollars."),
    ("Between 9:15 and 10:33 on 14 2026.", "Between 9:15 and 10:33 on 14 2026."),
])
def test_the_text_as_the_voice_is_given_it(app, written, given):
    assert app.module.spoken(written) == given


def test_the_boots_lines_are_written_to_a_file_as_they_would_be_said(app, tmp_path):
    took_ms = app.module._synth_to_file("Welcome back, Dr. Marsh", "warm", str(tmp_path / "line.wav"))
    assert app.made == ["Welcome back, Doctor Marsh."] and took_ms > 0
    with wave.open(str(tmp_path / "line.wav")) as file:
        assert (file.getframerate(), file.getnchannels(), file.getsampwidth()) == (RATE, 1, 2)
        samples = np.frombuffer(file.readframes(file.getnframes()), dtype=np.int16) / 32767
    said = tone("Welcome back, Doctor Marsh.").size
    assert float(np.sqrt(np.mean(samples[:said] ** 2))) == pytest.approx(app.module._TARGET_RMS * app.module.TTS_GAIN, rel=0.01)
    assert samples.size == said + int(RATE * app.module._PAUSE_AFTER["."]) and not samples[said:].any()


# --- Loading the voice ----------------------------------------------------------------

@pytest.mark.parametrize("loads", [True, False])
def test_the_boot_is_told_when_loading_the_voice_is_over_whether_it_worked_or_not(app, monkeypatch, loads, capsys):
    def get_piper():
        if not loads:
            raise FileNotFoundError("aura_olga.onnx")
    monkeypatch.setattr(app.module, "_get_piper", get_piper)
    app.module.warm_local_tts_background()
    assert app.module._local_tts_ready.wait(2.0)
    assert ("warmup failed: aura_olga.onnx" in capsys.readouterr().out) is not loads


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
