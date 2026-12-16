"""tools/wake_word/kept_minutes.py: some minutes of the microphone kept whole while a list of things is
said in a fixed order, and gone through as the wake word hears them, its steps laid several ways.

The microphone and the model are stood in for."""
import importlib.util
import json
import wave
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[2]
RATE = 16000
STEP = 1280


@pytest.fixture(scope="module")
def tool():
    spec = importlib.util.spec_from_file_location("wake_kept_minutes", REPO / "tools" / "wake_word" / "kept_minutes.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class AMicrophone:
    """Two channels that count up, so that what is kept can be told from what was read."""

    def __init__(self, loses_at=()):
        self.reads, self.loses_at = 0, set(loses_at)

    def read(self, frames):
        first = self.reads * frames
        self.reads += 1
        count = (first + np.arange(frames)) % 30000
        return np.stack([count, -count], axis=1).astype(np.int16), self.reads in self.loses_at


def loudest_scores(voice):
    """A model that scores a step by its loudest sample."""
    return [float(np.abs(voice[start:start + STEP]).max()) for start in range(0, len(voice) - STEP + 1, STEP)]


def test_the_recording_is_kept_whole_and_each_step_is_said_as_it_begins(tool, tmp_path):
    said, microphone = [], AMicrophone()
    noted = tool.record(tmp_path / "kept" / "minutes.wav", microphone.read,
                        steps=[("The first thing.", 1.0, 3), ("The second.", 0.5, 2)], told_s=0.25, say=said.append)
    assert said[0] == "STEP 1 of 2 (1 s): The first thing." and said[1] == "NOW"
    assert said[2] == "STEP 2 of 2 (0 s): The second." and said[3] == "NOW" and said[4].startswith("END: 2.0 s kept in minutes.wav")
    assert "no sound lost" in said[4]
    assert [(step["told_at"], step["from"], step["to"]) for step in noted["steps"]] == [(0.0, 0.25, 1.25), (1.25, 1.5, 2.0)]
    assert [step["times"] for step in noted["steps"]] == [3, 2]
    with wave.open(str(tmp_path / "kept" / "minutes.wav")) as kept:
        assert (kept.getnchannels(), kept.getframerate(), kept.getsampwidth()) == (2, RATE, 2)
        frames = np.frombuffer(kept.readframes(kept.getnframes()), dtype=np.int16).reshape(-1, 2)
    assert len(frames) == microphone.reads * tool.PERIOD >= 2.0 * RATE, "every read is kept, and nothing between two is left out"
    assert (frames[:5, 0] == np.arange(5)).all() and (frames[:5, 1] == -np.arange(5)).all()
    assert json.loads(tool.steps_file(tmp_path / "kept" / "minutes.wav").read_text()) == noted
    assert (tool.as_the_microphone_gave_it(tmp_path / "kept" / "minutes.wav") == frames[:, 0]).all(), "the listener's channel"


def test_a_step_is_said_when_the_sound_has_come_to_it_not_by_a_clock(tool, tmp_path):
    """A step's start is a place in the sound: it is counted in what was read."""
    said, microphone = [], AMicrophone()
    reads_at = []
    tool.record(tmp_path / "minutes.wav", microphone.read, steps=[("One.", 0.5, 1), ("Two.", 0.5, 1)], told_s=0.5,
                say=lambda line: reads_at.append((line.split(":")[0].split(" (")[0], microphone.reads)))
    by_line = dict(reads_at[:4])
    assert by_line["STEP 1 of 2"] == 0 and by_line["STEP 2 of 2"] * tool.PERIOD >= 1.0 * RATE > (by_line["STEP 2 of 2"] - 1) * tool.PERIOD


def test_a_read_that_lost_sound_is_said_and_noted(tool, tmp_path):
    said = []
    noted = tool.record(tmp_path / "minutes.wav", AMicrophone(loses_at={3, 7}).read, steps=[("One.", 0.5, 1)], told_s=0.1,
                        say=said.append)
    assert noted["reads_that_lost_sound"] == 2 and "lost sound at 2 reads" in said[-1]


def test_a_recording_that_is_there_is_not_written_over(tool, tmp_path, capsys):
    (tmp_path / "minutes.wav").write_bytes(b"kept")
    assert tool.main(["--record", str(tmp_path / "minutes.wav")]) == 1
    assert (tmp_path / "minutes.wav").read_bytes() == b"kept" and "another name" in capsys.readouterr().err


def a_recording(*sayings, seconds=10.0):
    """Silence, with a loud stretch of 0.3 s at each (when, how loud)."""
    sound = np.zeros(int(seconds * RATE), np.int16)
    for when, loud in sayings:
        sound[int(when * RATE):int((when + 0.3) * RATE)] = int(loud * 32768)
    return sound


def test_the_models_steps_are_laid_over_the_recording_eight_ways(tool):
    each_way = tool.scores_each_way(np.zeros(3 * RATE, np.float32), loudest_scores, STEP)
    assert len(each_way) == 8
    assert [round(float(when[0]) * RATE) for when, _ in each_way] == [STEP + 160 * way for way in range(8)], \
        "a step's time is its end, and each way begins a hundredth of a second after the one before"
    assert all(len(when) == len(scores) for when, scores in each_way)


def test_a_saying_is_a_stretch_where_some_way_scored_enough_and_two_apart_are_two(tool):
    voice = a_recording((2.0, 0.5), (4.0, 0.9), (4.6, 0.3)).astype(np.float32) / 32768
    found = tool.sayings(tool.scores_each_way(voice, loudest_scores, STEP), 0.2)
    assert len(found) == 2, "what follows within half a second is the same saying"
    assert 2.0 < found[0][0] < 2.1 and 4.0 < found[1][0] < 4.1 and 4.9 < found[1][1] < 5.0
    assert tool.sayings(tool.scores_each_way(voice, loudest_scores, STEP), 0.95) == []


def test_how_many_ways_hear_a_saying_alone_and_as_the_higher_of_two_half_a_step_apart(tool):
    highest = [0.9, 0.3, 0.3, 0.3, 0.3, 0.6, 0.3, 0.3]
    assert tool.heard(highest, 0.54) == (2, 2), "the first and the fifth are a pair, and the second and the sixth"
    assert tool.heard(highest, 0.7) == (1, 1) and tool.heard(highest, 0.2) == (8, 4) and tool.heard(highest, 0.95) == (0, 0)
    assert tool.heard([0.9, 0.9, 0.3, 0.3, 0.3, 0.3, 0.3, 0.3], 0.54) == (2, 2)
    assert tool.heard([0.9, 0.3, 0.3, 0.3, 0.9, 0.3, 0.3, 0.3], 0.54) == (2, 1), "two ways of one pair hear it once"


def test_each_saying_is_said_with_its_step_and_what_is_said_while_a_step_is_told_is_not_counted(tool):
    steps = [{"step": "The phrase.", "times": 3, "told_at": 0.0, "from": 3.0, "to": 6.0},
             {"step": "Another phrase.", "told_at": 6.0, "from": 7.0, "to": 9.0}]
    said = []
    rows = tool.gone_through(a_recording((1.0, 0.9), (4.0, 0.6), (5.0, 0.9), (7.5, 0.3), (9.5, 0.9)), steps, loudest_scores,
                             STEP, 0.2, thresholds=(0.54, 0.7), say=said.append)
    assert [(row["step"], row["counts"]) for row in rows] == [(1, False), (1, True), (1, True), (2, True), (None, False)]
    assert [row["highest"] for row in rows] == [0.9, 0.6, 0.9, 0.3, 0.9] and rows[1]["level"] == 0.6
    assert rows[1]["heard"] == {"0.54": (8, 4), "0.7": (0, 0)} and rows[2]["full_scale_pct"] == 0.0
    text = "\n".join(said)
    assert "step 1, while it was told" in text and "outside the steps" in text
    first = text[text.index("Step 1: The phrase."):text.index("Step 2: Another phrase.")]
    assert "2 sayings found of the 3 asked for (one that scored under 0.2 every way is not found)" in first and "at 0.54: heard one way 16 of 16 (100 in 100), the higher of two 8 of 8 (100 in 100)" in first
    assert "at 0.7: heard one way 8 of 16 (50 in 100), the higher of two 4 of 8 (50 in 100)" in first
    second = text[text.index("Step 2: Another phrase."):]
    assert "1 sayings found, the middle" in second and "at 0.54: heard one way 0 of 8 (0 in 100)" in second


def test_the_app_s_gain_is_put_on_the_sound_and_what_is_over_is_cut_off_as_in_the_app(tool):
    rows = tool.gone_through(a_recording((2.0, 0.5)), [], loudest_scores, STEP, 0.2, gain=3.0, thresholds=(0.54,),
                             say=lambda line: None)
    assert rows[0]["highest"] == 1.0 and rows[0]["level"] == 0.5, "the level is the microphone's own, the score the app's"


def test_how_much_of_a_saying_the_microphone_gave_at_its_full_scale(tool):
    sound = a_recording((2.0, 0.5))
    sound[int(2.1 * RATE):int(2.1 * RATE) + 256] = 32767
    rows = tool.gone_through(sound, [], loudest_scores, STEP, 0.2, thresholds=(0.54,), say=lambda line: None)
    assert rows[0]["level"] == 1.0 and 0.5 < rows[0]["full_scale_pct"] < 1.5


def test_it_is_the_apps_wake_word_listening_on_and_no_word_of_what_was_said_is_printed(tool):
    source = (REPO / "tools" / "wake_word" / "kept_minutes.py").read_text()
    assert "from speech.wake_word import FRAME_SAMPLES, LOG_FROM, THRESHOLD, WakeWord" in source
    assert "from speech.alsa_mic import AlsaMic" in source, "the microphone as the listener reads it"
    scoring = source[source.index("    def scores_of("):source.index("    began = time.monotonic()")]
    assert scoring.count("wake._memory = wake._memory_after_silence") == 1 and "for start in range" in scoring, \
        "from silence once, and then every step of the recording with what the model heard before it"
    assert "whisper" not in source.lower() and "transcri" not in source.lower()


def test_the_steps_are_what_was_asked_of_him_and_take_little_over_three_minutes(tool):
    words = [step for step, _, _ in tool.STEPS]
    assert sum(1 for step in words if '"Hey Aura"' in step) == 4 and any('"Hey Laura"' in step for step in words)
    assert any('"Hey Nora"' in step for step in words) and "across the room" in words[-1]
    assert sum(tool.TOLD_S + seconds for _, seconds, _ in tool.STEPS) <= 195
    assert [times for _, _, times in tool.STEPS] == [5, 10, 5, 5, 5, 6]
