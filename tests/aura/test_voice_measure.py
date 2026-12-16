"""tools/voice/measure_on_board.py: how like the voice she learned a recording is, by how much speech
it holds. What it works out of a try and what it writes are run here with stand-ins for the model; the
microphone, the speech detector and the model itself are the board's.
"""
import csv
import importlib.util
import types
import sys
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[2]
TOOL = REPO / "tools" / "voice" / "measure_on_board.py"
RATE = 16000


@pytest.fixture(scope="module")
def tool():
    spec = importlib.util.spec_from_file_location("voice_measure_on_board", TOOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


PROFILE = np.array([1.0, 0.0, 0.0])
ANOTHER = np.array([0.8, 0.6, 0.0])         # another voice, whatever its length: 0.8 like the profile


def speech_of(voice):
    """Stands in for the model's own speech detector: what is not silence."""
    return voice[np.abs(voice) > 0.01]


def embed(speech):
    """Stands in for the model: the more speech, the more like the profile; and a voice of 0.2 is another's."""
    if abs(float(speech[0])) > 0.15:
        return ANOTHER
    more = min(len(speech) / RATE, 3.0) / 3.0
    return np.array([more, 1.0 - more, 0.0])


def said(seconds, level=0.1, lead=0.5):
    return np.concatenate([np.zeros(int(lead * RATE), np.float32), np.full(int(seconds * RATE), level, np.float32),
                           np.zeros(RATE, np.float32)])


def test_a_try_is_scored_whole_and_by_its_first_seconds_of_speech(tool):
    row, kept = tool.scored(said(2.2), speech_of, embed, PROFILE)
    assert row["sound_s"] == 3.7 and row["speech_s"] == 2.2 and row["level"] == 0.1
    assert row["score"] == pytest.approx(tool.like(embed(np.full(int(2.2 * RATE), 0.1)), PROFILE), abs=0.001)
    assert [row[f"first_{seconds:g}s"] is not None for seconds in tool.FIRSTS_S] == [True, True, True, True, True, False], \
        "a try says what a shorter one of the same voice scores, and nothing for more speech than it holds"
    assert row["first_0.5s"] < row["first_1s"] < row["first_2s"] <= row["score"]
    assert row["wake_score"] is None and row["phrase_score"] is None and kept["phrase"] is None
    assert kept["whole"] is not None


def test_a_try_is_scored_from_where_the_listeners_recording_would_begin(tool):
    """The tool keeps a second and a half of the room before a try, for the wake phrase; the listener's
    recording has half a second, and that is what the lock is given."""
    before = np.full(RATE, 0.2, np.float32)                 # another sound, a second before the try
    row, _ = tool.scored(np.concatenate([before, said(2.2)]), speech_of, embed, PROFILE, begins=RATE)
    alone, _ = tool.scored(said(2.2), speech_of, embed, PROFILE)
    assert row == alone


def test_next_to_nothing_has_no_score(tool):
    row, kept = tool.scored(said(0.1), speech_of, embed, PROFILE)
    assert row["score"] is None and kept["whole"] is None and row["speech_s"] == 0.1


def test_the_wake_phrase_is_scored_by_the_sound_around_where_the_wake_word_heard_it(tool):
    """A second of the phrase, then two seconds of another sound: the phrase's score is of the phrase alone."""
    voice = np.concatenate([np.zeros(RATE // 2, np.float32), np.full(RATE, 0.1, np.float32),
                            np.zeros(RATE, np.float32), np.full(2 * RATE, 0.2, np.float32)])
    steps = len(voice) // 1280
    wake = [0.02] * steps
    wake[int(1.5 * RATE / 1280)] = 0.83                  # the phrase's end
    row, kept = tool.scored(voice, speech_of, embed, PROFILE, wake)
    assert row["wake_score"] == 0.83 and 0.9 <= row["phrase_speech_s"] <= 1.0
    assert row["phrase_score"] == pytest.approx(tool.like(embed(np.full(int(row["phrase_speech_s"] * RATE), 0.1)), PROFILE), abs=0.001)
    assert kept["phrase"] is not None


def tries(tool, *what):
    rows, kept = [], []
    for who, kind, seconds, level in what:
        voice = said(seconds, level)
        wake = [0.02] * (len(voice) // 1280)
        if kind == "w":
            wake[int((0.5 + seconds) * RATE / 1280)] = 0.8
        row, embeddings = tool.scored(voice, speech_of, embed, PROFILE, wake)
        row.update(n=len(rows) + 1, t="12:00:00", who=who, what=kind, range="1")
        rows.append(row)
        kept.append(embeddings)
    return rows, kept


def test_the_phrase_is_also_scored_against_his_first_three_sayings_of_it(tool):
    rows, kept = tries(tool, ("h", "w", 0.8, 0.1), ("h", "s", 2.0, 0.1), ("h", "w", 0.9, 0.1), ("m", "w", 0.8, 0.2),
                       ("h", "w", 0.8, 0.1), ("h", "w", 0.8, 0.1), ("o", "w", 0.8, 0.2))
    tool.learned_from_the_phrase(rows, kept)
    by = [row["by_the_phrase"] for row in rows]
    assert by[0] is None and by[2] is None and by[4] is None, "the three it was learned from"
    assert by[1] is None, "a sentence is not the phrase"
    assert by[5] > 0.95 > by[3] and by[3] == by[6], "his fourth saying against his first three, and the others'"
    # ... and with fewer than three of his, nothing
    rows, kept = tries(tool, ("h", "w", 0.8, 0.1), ("m", "w", 0.8, 0.2), ("h", "w", 0.8, 0.1))
    tool.learned_from_the_phrase(rows, kept)
    assert [row["by_the_phrase"] for row in rows] == [None, None, None]


def test_the_table_says_what_would_keep_every_other_voice_out_and_how_many_of_his_that_lets_in(tool):
    rows, kept = tries(tool, ("h", "l", 3.0, 0.1), ("h", "l", 2.5, 0.1), ("h", "l", 1.2, 0.1), ("o", "l", 3.0, 0.2),
                       ("m", "l", 3.0, 0.2))
    tool.learned_from_the_phrase(rows, kept)
    lines = tool.summary(rows)
    assert lines[0] == "5 tries: 3 of her owner, 1 of another person, 1 of a loudspeaker"
    other = tool.like(ANOTHER, PROFILE)
    [long] = [line for line in lines if line.strip().startswith("a long sentence, whole")]
    assert f"others n  2: {other:.2f} / {other:.2f} / {other:.2f}" in long
    assert f"over every other ({other + 0.01:.2f}): 2 of 3 of his" in long, "his 1.2 s scores under the others; the two long ones over"
    assert not any(line.strip().startswith("the wake phrase alone") for line in lines), "nothing of what was not tried"


def test_what_is_written_is_numbers_and_no_sound_and_no_voice(tool, tmp_path):
    rows, kept = tries(tool, ("h", "w", 0.8, 0.1), ("m", "l", 3.0, 0.2))
    tool.learned_from_the_phrase(rows, kept)
    path = tool.write(rows, tmp_path, "20261215-130000")
    assert sorted(file.name for file in tmp_path.iterdir()) == ["voice_20261215-130000.csv", "voice_20261215-130000.txt"]
    with path.open() as file:
        written = list(csv.DictReader(file))
    assert [line["who"] + line["what"] for line in written] == ["hw", "ml"] and set(written[0]) == set(tool.FIELDS)
    assert max(len(value) for line in written for value in line.values()) < 12, "a score, a length, a tag: no embedding"
    assert "wave" not in path.read_text()


def test_the_files_are_written_anew_after_every_try_and_several_runs_make_one_table(tool, tmp_path):
    """On the Orin NX on 15 December two runs were ended while the microphone was read and wrote nothing:
    the files are there after every try. And he and the Mac's voices were three runs, each with a table
    that had nobody to compare with."""
    his, _ = tool.scored(said(2.2), speech_of, embed, PROFILE)
    his.update(n=1, t="13:14:00", who="h", what="l", range="1", by_the_phrase=None)
    first = tool.write([his], tmp_path, "one")
    again, _ = tool.scored(said(2.2), speech_of, embed, PROFILE)
    again.update(n=2, t="13:14:20", who="h", what="l", range="2", by_the_phrase=None)
    assert tool.write([his, again], tmp_path, "one") == first
    assert len(first.read_text().splitlines()) == 3 and "2 tries" in first.with_suffix(".txt").read_text()
    other, _ = tool.scored(said(2.2), speech_of, lambda speech: ANOTHER, PROFILE)
    other.update(n=1, t="13:22:00", who="m", what="l", range="2", by_the_phrase=None)
    second = tool.write([other], tmp_path, "two")
    assert sorted(file.name for file in tmp_path.iterdir()) == ["voice_one.csv", "voice_one.txt", "voice_two.csv", "voice_two.txt"]
    together = tool.read([first, second])
    assert [(row["who"], row["what"], row["range"]) for row in together] == [("h", "l", "1"), ("h", "l", "2"), ("m", "l", "2")]
    assert tool.summary(together) == tool.summary([his, again, other])
    assert "over every other" in "\n".join(tool.summary(together))
    source = TOOL.read_text()
    loop = source[source.index("        while True:\n            print(\"Listening.\""):source.index("    except KeyboardInterrupt:")]
    assert "write(rows, OUT_DIR, stamp)" in loop


def test_a_try_says_how_loud_it_was_at_the_microphone_and_after_the_apps_gain(tool):
    """On 15 December every try but two said `level 1.00`, which is one sample at full scale after the
    app's gain and says nothing of how much was cut off, or whether the microphone itself was at its end."""
    given = np.array([0, 8000, -12000, 20000, -32768, 32767, 100, -100, 11000, -10000], dtype=np.int16)
    found = tool.levels(given, 3.0)
    assert found["mic_peak"] == 1.0
    assert found["mic_rail_pct"] == 20.0                    # two of ten at the microphone's own full scale
    assert found["app_cut_pct"] == 50.0                     # and three more that only the app's gain takes beyond it
    assert tool.levels(given // 2, 3.0) == {"mic_peak": 0.5, "mic_rms": tool.levels(given // 2, 3.0)["mic_rms"],
                                            "mic_rail_pct": 0.0, "app_cut_pct": 20.0}
    assert tool.levels(given // 2, 1.0)["app_cut_pct"] == 0.0
    assert tool.levels(given[:0], 3.0)["mic_peak"] == 0.0
    for field in ("mic_gain", "app_gain", "mic_peak", "mic_rms", "mic_rail_pct", "app_cut_pct"):
        assert field in tool.FIELDS
    row, _ = tool.scored(said(2.2), speech_of, embed, PROFILE)
    row.update(found, n=1, t="14:00:00", who="h", what="l", range="1", by_the_phrase=None, mic_gain=1.0, app_gain=3.0)
    table = "\n".join(tool.summary([row]))
    assert "the microphone's own gain: 1" in table and "at the microphone's full scale" in table
    assert "20.00" in table and "50.00" in table


def test_what_is_kept_is_the_sound_as_the_microphone_gave_it(tool):
    """So that another gain, another cut and another model can be tried on it afterwards: with the app's
    gain on it and cut off, as it was kept at first, what was beyond full scale is gone for good."""
    source = TOOL.read_text()
    keeping = source[source.index("if options.keep:"):source.index("    except KeyboardInterrupt:")]
    assert "given" in keeping and "voice" not in keeping.replace("voice_", "")
    assert "setnchannels(given.shape[1])" in keeping
    a_try = source[source.index("def _a_try("):source.index("def _wake_scores(")]
    assert "given.append(frames.copy())" in a_try, "the frames as they were read, before any gain"


def test_the_microphones_own_gain_is_put_back_after_a_run_that_changed_it(tool):
    source = TOOL.read_text()
    main = source[source.index("def main()"):]
    assert main.index("mic_gain_was = _mic_gain()") < main.index("_mic_gain(options.mic_gain)") < main.index("_mic_gain(mic_gain_was)")
    assert 'MIC_GAIN_SETTING = "PP_AGCGAIN"' in source
    tuning = (REPO / "boot" / "tune_xvf3800.py").read_text()
    assert 'run_xvf_command("PP_AGCGAIN", 2)' in tuning, "the tool says the boot holds it at 2"
    assert tool.XVF_HOST == "/opt/xvf_host/xvf_host" and 'XVF_HOST_PATH = "/opt/xvf_host/xvf_host"' in tuning


def test_the_three_things_checked_off(tool):
    assert tool.tags_of("h w 1") == tool.tags_of("hw1") == tool.tags_of(" H, W, 1 ") == {"who": "h", "what": "w", "range": "1"}
    assert tool.tags_of("q") == "quit" and tool.tags_of("-") == "drop" and tool.tags_of("?") == "help"
    for wrong in ("", "h w", "x w 1", "h w 4", "h w 1 2", "hw"):
        assert tool.tags_of(wrong) is None, wrong


def test_the_tool_reads_the_voice_she_learned_and_never_writes_it():
    source = TOOL.read_text()
    for writes in ("enroll(", "_save_profiles", "deepen_profile", "np.save", "write_text(json"):
        assert writes not in source, writes
    assert "if options.keep:" in source, "sound is kept only when asked for"
    assert source.index("if options.keep:") < source.index("wave.open(")
    for theirs in ("BEGINS_AT, BEGINS_FRAMES = 0.45, 3", "SILENT_UNDER, ENDS_AFTER_S = 0.10, 1.0"):
        assert theirs in source
    listener = (REPO / "aura" / "speech" / "listener.py").read_text()
    for the_listeners in ("VAD_START_THRESH    = 0.45", "VAD_CONFIRM_FRAMES  = 3", "VAD_SILENCE_THRESH  = 0.10",
                          "SILENCE_TIMEOUT     = 1.0"):
        assert the_listeners in listener, f"the tool records as the listener does: {the_listeners}"


class AWake:
    """Stands in for the app's wake word: its score is how loud the step is, and it notes what it was given."""

    def __init__(self):
        self._memory, self._memory_after_silence, self.given = "of what came before", "after silence", []

    def _score(self, frame):
        self.given.append((self._memory, float(np.abs(frame).max())))
        self._memory = "of this run"
        return float(np.abs(frame).max())


@pytest.fixture
def wake_word(monkeypatch):
    import speech
    module = types.ModuleType("speech.wake_word")
    module.FRAME_SAMPLES = 1280
    monkeypatch.setitem(sys.modules, "speech.wake_word", module)
    monkeypatch.setattr(speech, "wake_word", module, raising=False)


def test_the_wake_word_is_given_a_trys_own_room_before_the_try(tool, wake_word):
    """A phrase said again at once has next to nothing of the room before it in its try, and from silence
    the wake word scores such a phrase far lower than a listener's does, which has heard the room."""
    room = lambda seconds: np.full(int(seconds * RATE), 0.001, np.float32)
    voice = np.concatenate([room(0.1), np.full(int(0.8 * RATE), 0.3, np.float32), room(1.0)])
    wake = AWake()
    scores = tool._wake_scores(wake, voice)
    assert len(scores) == len(voice) // 1280 and max(scores) == pytest.approx(0.3), "a score a step of the try, and no more"
    assert len(wake.given) == 24 + len(scores), "the try's last 0.96 s, twice, and then the try"
    assert wake.given[0][0] == "after silence", "from silence, and then the room"
    assert all(loudest == pytest.approx(0.001) for _, loudest in wake.given[:24]), "the room, and nothing of the phrase"
    assert [loudest for _, loudest in wake.given[24:]] == pytest.approx(scores)


def test_a_try_that_ended_for_its_length_has_no_room_at_its_end(tool, wake_word):
    wake = AWake()
    voice = np.full(int(tool.LONGEST_S * RATE), 0.3, np.float32)
    scores = tool._wake_scores(wake, voice)
    assert len(wake.given) == len(scores) == len(voice) // 1280 and wake.given[0][0] == "after silence"
