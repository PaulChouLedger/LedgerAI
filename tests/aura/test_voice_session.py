"""tools/voice/session.py: a session at the puck that says who is to say what, from where, takes each
try and ends in a table of the numbers that could be set. What it asks, what it makes of a try, how it
goes on and what it writes are run here with stand-ins for the models; the microphone, the speech
detector, the wake word and the lock's model are the board's.

The user, 16 December, 19:39: "lets make a script that gathers data in a structured manner and tells who
should speak what, when and where to we can finally find some thresholds. leave gate swithed off for now".
"""
import csv
import importlib.util
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[2]
TOOL = REPO / "tools" / "voice" / "session.py"
RATE, PERIOD, STEP = 16000, 512, 1280


def loaded(name):
    spec = importlib.util.spec_from_file_location(f"voice_{name}", REPO / "tools" / "voice" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def tool():
    return loaded("session")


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


def score_of(seconds):
    return float(np.dot(embed(np.full(int(round(seconds * RATE)), 0.1)), PROFILE)
                 / np.linalg.norm(embed(np.full(int(round(seconds * RATE)), 0.1))))


def quiet(seconds):
    return np.zeros(int(round(seconds * RATE)), np.float32)


def sound(seconds, level=0.1):
    return np.full(int(round(seconds * RATE)), level, np.float32)


def as_given(voice):
    return (voice * 32767).astype(np.int16)


def found(tool, voice, what, wake=(), begins=0, profiles=(PROFILE,)):
    return tool.figures(voice, begins, as_given(voice), list(wake), what, speech_of, embed, list(profiles))


# --- what is asked -------------------------------------------------------------------------------------

def test_the_short_session_and_the_full_one_are_as_long_as_the_tool_says(tool):
    short, full = tool.plan("short"), tool.plan("full")
    assert len(short) == 57 and 8 < tool.lasts(short) < 10
    assert len(full) == 131 and 18 < tool.lasts(full) < 21
    said = TOOL.read_text()
    assert "--short   57 things to say, about nine minutes" in said and "--full    131 things, about twenty minutes" in said
    assert tool.the_plan_said(short)[0] == "57 things to say, about 9 minutes:"
    assert tool.plan() == short, "the short one, when nothing is said: he will not stand there an hour"


def test_it_is_asked_place_by_place_and_at_each_her_owner_first(tool):
    """Nobody walks to and fro: everything at arm's length, then everything across the room, then far."""
    for kind, places in (("short", [("h", "1"), ("o", "1"), ("h", "2"), ("o", "2")]),
                         ("full", [("h", "1"), ("o", "1"), ("h", "2"), ("o", "2"), ("h", "3"), ("o", "3")])):
        steps = tool.plan(kind)
        assert list(dict.fromkeys((step["who"], step["range"]) for step in steps)) == places
        assert all(step["mic_gain"] is None for step in steps)
        for who in "ho":
            for where in {step["range"] for step in steps}:
                of = [step["what"] for step in steps if step["who"] == who and step["range"] == where]
                assert of.count("w") >= 4 and of.count("q") >= 3, "the phrase, and the phrase with a question, everywhere"
    full = tool.plan("full")
    his = [step for step in full if step["who"] == "h" and step["what"] in ("w", "q")]
    assert min(sum(1 for step in his if step["range"] == where) for where in "123") >= 12, \
        "enough of his phrases at each place to say one in ten by"


def test_what_is_to_be_said_is_the_tools_own_words_and_the_phrase_is_the_apps(tool):
    for what, words in tool.WORDS.items():
        assert what in tool.WHAT and what in tool.FITS and what in tool.HINT
        assert all(line.startswith("Hey Aura") for line in words) == (what in tool.PHRASED), what
    steps = tool.plan("full")
    assert {step["words"] for step in steps if step["what"] == "q"} == set(tool.WORDS["q"]), "short questions and long ones"
    assert all(step["words"] in tool.WORDS[step["what"]] for step in steps)
    wake_word = (REPO / "aura" / "speech" / "wake_word.py").read_text()
    assert "hey_aura" in wake_word.lower() or "Hey Aura" in wake_word


def test_one_of_the_two_alone_and_the_phrase_again_at_another_gain_of_the_microphones(tool):
    alone = tool.plan("short", who="h")
    assert {step["who"] for step in alone} == {"h"} and len(alone) == 33
    assert {step["who"] for step in tool.plan("short", who="o")} == {"o"}
    more = tool.plan("short", also_at_mic_gain=1.0)
    extra = more[57:]
    assert more[:57] == tool.plan("short") and len(extra) == 10
    assert all(step["who"] == "h" and step["what"] == "w" and step["mic_gain"] == 1.0 for step in extra)
    assert [step["range"] for step in extra] == ["1"] * 5 + ["2"] * 5, "close by against across the room"
    assert tool.plan("short", who="o", also_at_mic_gain=1.0) == tool.plan("short", who="o"), "that is her owner's to say"
    assert "the microphone's own gain at 1" in "\n".join(tool.the_plan_said(more))


def test_a_try_fits_what_was_asked_by_how_much_speech_it_holds(tool):
    assert tool.fits("w", 0.7) is None and tool.fits("q", 2.4) is None and tool.fits("n", 0.4) is None
    assert tool.fits("s", 1.2) is None and tool.fits("l", 3.0) is None and tool.fits("k", 1.5) is None
    assert "1.6 s at the most" in tool.fits("w", 2.5), "a sentence where the phrase alone was wanted"
    assert "0.25 s at the least" in tool.fits("w", 0.1), "a click"
    assert "1.2 s at the least" in tool.fits("q", 0.7), "the phrase, and the question came after a pause"
    assert tool.fits("l", 1.0) and tool.fits("n", 2.0)


def test_what_is_typed_between_two_tries(tool):
    assert tool.command_of("-\n") == tool.command_of("again") == "again"
    assert tool.command_of(" s ") == "skip" and tool.command_of("Q\n") == "quit"
    for nothing in ("", "\n", "yes", "h w 1"):
        assert tool.command_of(nothing) is None, nothing


# --- what a try is found to be -------------------------------------------------------------------------

def test_a_reply_is_the_recording_as_the_listener_makes_it(tool):
    before = sound(1.0, 0.2)                                    # another sound, in what the tool keeps before a try
    voice = np.concatenate([before, quiet(0.5), sound(2.2), quiet(1.0)])
    row = found(tool, voice, "l", begins=len(before))
    assert row["speech_s"] == 2.2 and row["score"] == pytest.approx(score_of(2.2), abs=0.001)
    assert row["sound_s"] == 3.7 and row["begins"] == RATE
    assert row["wake_score"] is None and row["phrase_score"] is None and row["woke"] is None
    with_a_wake = found(tool, voice, "l", wake=[0.9] * (len(voice) // STEP), begins=len(before))
    assert with_a_wake == row, "what was said with no wake phrase is not put to the wake word"


def test_next_to_nothing_has_no_score(tool):
    row = found(tool, np.concatenate([quiet(0.5), sound(0.1), quiet(1.0)]), "n")
    assert row["score"] is None and row["speech_s"] == 0.1


def test_the_likest_of_the_voices_she_learned_is_what_counts(tool):
    """As the lock compares (boot/enrollment.py, compare)."""
    voice = np.concatenate([quiet(0.5), sound(2.2), quiet(1.0)])
    one = found(tool, voice, "l", profiles=(np.array([0.0, 1.0, 0.0]),))
    both = found(tool, voice, "l", profiles=(np.array([0.0, 1.0, 0.0]), PROFILE))
    assert both["score"] == pytest.approx(max(one["score"], score_of(2.2)), abs=0.001)


def the_phrase(tool, heard_at=0.83, others=0.02):
    """A second of another sound, a pause, a second of the phrase, and a second of the room: the wake
    word's score is highest in the step the phrase ends in."""
    voice = np.concatenate([sound(1.0, 0.2), quiet(1.5), sound(1.0), quiet(1.0)])
    wake = [others] * (len(voice) // STEP)
    step = int(3.5 * RATE) // STEP
    wake[step] = heard_at
    return voice, wake, step


def test_the_lock_is_given_the_wake_phrase_as_the_app_gives_it(tool):
    """The 1.4 s that end in the listener's frame in which the wake word reports the phrase."""
    voice, wake, step = the_phrase(tool)
    row = found(tool, voice, "w", wake)
    end = -(-(step + 1) * STEP // PERIOD) * PERIOD
    piece = voice[end - 44 * PERIOD:end]
    assert row["phrase_speech_s"] == round(len(speech_of(piece)) / RATE, 2) and 0.9 < row["phrase_speech_s"] <= 1.0
    assert row["phrase_score"] == pytest.approx(score_of(row["phrase_speech_s"]), abs=0.01), \
        "the phrase alone, and nothing of the other sound before it"
    assert row["wake_score"] == 0.83 and row["woke"] == 1
    assert row["wake_level"] == 0.1, "the loudest sample of the 1.6 s before, as the wake word's line has it"
    assert row["mic_peak"] == pytest.approx(0.1, abs=0.001), "how loud the phrase was, not what came before it"


def test_a_phrase_the_wake_word_does_not_hear_is_scored_where_its_score_is_highest(tool):
    voice, wake, _ = the_phrase(tool, heard_at=0.41)
    row = found(tool, voice, "w", wake)
    assert row["wake_score"] == 0.41 and row["woke"] == 0
    assert row["phrase_score"] == found(tool, *the_phrase(tool)[:1], "w", the_phrase(tool)[1])["phrase_score"]


def test_a_phrase_is_reported_at_the_first_step_that_reaches_what_is_needed_as_in_the_app(tool):
    """The wake word reports at the first step at or over its threshold, and its score goes on rising:
    the lock is given what was heard until then."""
    voice, wake, step = the_phrase(tool, heard_at=0.60)
    wake[step + 4] = 0.95
    row = found(tool, voice, "w", wake)
    assert row["wake_score"] == 0.95, "the highest: what a higher threshold would have heard too"
    assert row["phrase_score"] == found(tool, voice, "w", the_phrase(tool)[1])["phrase_score"], "taken at the first"
    assert tool.WAKE_NEEDS <= 0.60


def test_what_follows_the_phrase_is_given_with_the_phrase_before_it(tool):
    """So that a short question has more of the voice to tell by (speech/listener.py, `lead`)."""
    voice = np.concatenate([sound(1.0, 0.2), quiet(1.5), sound(1.0), quiet(0.3), sound(1.5), quiet(1.0)])
    wake = [0.02] * (len(voice) // STEP)
    wake[int(3.5 * RATE) // STEP] = 0.83
    row = found(tool, voice, "q", wake)
    assert 0.9 < row["phrase_speech_s"] <= 1.0
    assert row["speech_s"] == pytest.approx(row["phrase_speech_s"] + 1.5, abs=0.01), "the phrase and the question, no frame twice"
    assert row["score"] == pytest.approx(score_of(row["speech_s"]), abs=0.01) and row["score"] > row["phrase_score"]


# --- a try is taken as the listener records ---------------------------------------------------------------

class Detector:
    """Stands in for the app's speech detector: speech is what is loud."""

    def __init__(self):
        self.forgot = 0

    def __call__(self, voice):
        return 1.0 if float(np.abs(voice).max()) > 0.05 else 0.0

    def reset(self):
        self.forgot += 1


def a_microphone(*parts):
    """Reads of one period, two channels, 16-bit: (seconds, level) one after another, then silence for ever."""
    samples = np.concatenate([np.full(int(seconds * RATE), int(level * 32767), np.int16) for seconds, level in parts])
    periods = [samples[start:start + PERIOD] for start in range(0, len(samples) - PERIOD + 1, PERIOD)]
    left = iter(periods)

    def read():
        channel = next(left, np.zeros(PERIOD, np.int16))
        return np.stack([channel, channel // 2], axis=1)
    return read


def test_a_try_is_recorded_as_the_listener_records_and_kept_as_the_microphone_gave_it(tool):
    detector = Detector()
    voice, begins, given = tool.a_try(a_microphone((3.0, 0.0), (2.0, 0.3), (2.0, 0.0)), detector, 1.0)
    assert given.dtype == np.int16 and given.shape == (len(voice), 2), "every channel, before any gain"
    assert np.array_equal(given[:, 1], given[:, 0] // 2)
    speech = int(np.sum(np.abs(voice) > 0.05))
    assert abs(speech - 2 * RATE) <= PERIOD
    first = int(np.argmax(np.abs(voice) > 0.05))
    assert 1.4 * RATE <= first <= 1.5 * RATE, "a second and a half of the room before it, for the wake phrase"
    assert abs((first - begins) - 0.48 * RATE) <= 3 * PERIOD, "the listener's recording has half a second"
    assert abs((len(voice) - first - speech) - RATE) <= 2 * PERIOD, "a second of silence ends it"
    assert detector.forgot == 1
    measure = loaded("measure_on_board")
    assert (tool.BEGINS_AT, tool.BEGINS_FRAMES, tool.SILENT_UNDER, tool.ENDS_AFTER_S) == \
        (measure.BEGINS_AT, measure.BEGINS_FRAMES, measure.SILENT_UNDER, measure.ENDS_AFTER_S) == (0.45, 3, 0.10, 1.0)


def test_the_apps_gain_is_on_what_the_lock_is_given_and_not_on_what_is_kept(tool):
    voice, _, given = tool.a_try(a_microphone((1.0, 0.0), (1.0, 0.3), (2.0, 0.0)), Detector(), 3.0)
    assert float(np.abs(voice).max()) == pytest.approx(0.9, abs=0.01) and int(np.abs(given).max()) == int(0.3 * 32767)
    cut, _, _ = tool.a_try(a_microphone((1.0, 0.0), (1.0, 0.5), (2.0, 0.0)), Detector(), 3.0)
    assert float(np.abs(cut).max()) == 1.0, "cut off at full scale, as the listener's is"


def test_what_is_typed_is_taken_while_nobody_speaks_and_only_then(tool):
    lines = iter([None, None, "\n", None, "-\n"])
    asked = []

    def typed():
        asked.append(1)
        return next(lines, None)
    detector = Detector()
    assert tool.a_try(a_microphone((60.0, 0.0)), detector, 1.0, typed) == "again"
    assert len(asked) == 5 and detector.forgot == 1, "Enter alone is nothing"
    asked.clear()
    got = tool.a_try(a_microphone((1.0, 0.0), (2.0, 0.3), (2.0, 0.0)), Detector(), 1.0, typed)
    assert not isinstance(got, str)
    assert len(asked) <= RATE // PERIOD + 4, "not while somebody speaks: the try is not broken off"


def test_with_nobody_speaking_it_gives_up_so_that_what_is_to_be_said_is_shown_again(tool):
    assert tool.a_try(a_microphone((60.0, 0.0)), Detector(), 1.0, gives_up_after_s=5.0) is None
    assert tool.WAITS_S == 20.0


# --- the session ----------------------------------------------------------------------------------------

def a_row(speech_s=1.0, **more):
    row = {"speech_s": speech_s, "score": 0.5, "wake_score": None, "wake_level": None, "woke": None,
           "phrase_speech_s": None, "phrase_score": None, "mic_rail_pct": 0.0}
    row.update(more)
    return row


SPEECH = {"w": 0.7, "q": 2.5, "n": 0.4, "s": 1.2, "l": 3.0, "k": 1.5}


class Session:
    """Runs the tool's `run` with things said as scripted: for each ask, what `take` returns. Without a
    script every try is what was asked for."""

    def __init__(self, tool, steps, script=()):
        self.said, self.waited, self.kept, self.thrown, self.written, self.asked = [], [], [], [], [], []
        script = iter(script)

        def take(step):
            self.asked.append((step["who"], step["what"], step["range"]))
            got = next(script, "fits")
            if got == "fits":
                return a_row(SPEECH[step["what"]]), "its sound"
            if isinstance(got, float):
                return a_row(got), "its sound"
            return got

        def wait(step):
            self.waited.append((step["who"], step["range"]))
            return True
        self.rows = tool.run(steps, take, self.said.append, wait, lambda row, sound: self.kept.append((row["n"], sound)),
                             lambda row: self.thrown.append(row["n"]), lambda rows: self.written.append(len(rows)),
                             now=lambda: "20:00:00")


def test_a_session_goes_through_what_is_asked_and_waits_at_each_change_of_place_or_person(tool):
    steps = tool.plan("short")
    session = Session(tool, steps)
    assert [(row["who"], row["what"], row["range"]) for row in session.rows] == \
        [(step["who"], step["what"], step["range"]) for step in steps]
    assert [row["n"] for row in session.rows] == list(range(1, 58)) and session.rows[0]["t"] == "20:00:00"
    assert session.waited == [("h", "1"), ("o", "1"), ("h", "2"), ("o", "2")]
    assert session.kept == [(n, "its sound") for n in range(1, 58)]
    assert session.written == list(range(1, 58)), "written after every try: whatever ends it, this much is there"
    asks = [line for line in session.said if "say:" in line]
    assert " 1 of 57   HER OWNER, at arm's length" in asks[0] and "say:   Hey Aura." in asks[0]
    assert " 57 of 57   THE OTHER PERSON, across the room" in asks[-1]
    taken = [line for line in session.said if "heard:" in line]
    assert len(taken) == 57 and all(line.endswith("\a") for line in taken), "it beeps when a try is taken"


def test_what_does_not_fit_is_asked_for_again_twice_and_then_left_out(tool):
    steps = tool.plan("short")[:3]                              # the phrase alone, three times
    session = Session(tool, steps, [3.0, "fits", 3.0, 0.1, 3.0, "fits"])
    assert session.asked == [("h", "w", "1")] * 6
    assert [row["n"] for row in session.rows] == [1, 2], "the second was left out after three that were not the phrase"
    assert sum("Once more." in line for line in session.said) == 3 and sum("It is left out." in line for line in session.said) == 1
    assert session.kept == [(1, "its sound"), (2, "its sound")], "what does not fit is not kept"


def test_the_last_try_can_be_thrown_out_and_is_asked_for_again(tool):
    """A noise, or the wrong one of the two: `-` and Enter."""
    steps = tool.plan("short")[4:7]                             # his last phrase, then two questions
    session = Session(tool, steps, ["fits", "again", "fits", "fits", "fits"])
    assert session.asked == [("h", "w", "1"), ("h", "q", "1"), ("h", "w", "1"), ("h", "q", "1"), ("h", "q", "1")]
    assert [(row["n"], row["what"]) for row in session.rows] == [(2, "w"), (3, "q"), (4, "q")], "no number is used twice"
    assert session.thrown == [1] and session.written == [1, 0, 1, 2, 3]
    assert any("Try 1 is thrown out" in line for line in session.said)
    nothing = Session(tool, steps, ["again", "quit"])
    assert nothing.rows == [] and any("no try to throw out" in line for line in nothing.said)


def test_a_try_of_the_place_before_that_is_thrown_out_is_waited_for_there(tool):
    steps = [step for step in tool.plan("short") if step["what"] == "k"][:3]        # his two close by, then hers
    session = Session(tool, steps, ["fits", "fits", "again"])
    assert session.waited == [("h", "1"), ("o", "1"), ("h", "1"), ("o", "1")]
    assert [(row["who"], row["n"]) for row in session.rows] == [("h", 1), ("h", 3), ("o", 4)]


def test_one_is_left_out_the_session_is_ended_and_silence_shows_what_is_to_be_said_again(tool):
    steps = tool.plan("short")[:4]
    session = Session(tool, steps, ["fits", "skip", None, "fits", "quit"])
    assert [row["n"] for row in session.rows] == [1, 2] and len(session.asked) == 5
    assert sum("say:" in line for line in session.said) == 5, "shown again when nobody has spoken for a while"
    assert any("Left out." in line for line in session.said)
    ended_at_once = tool.run(steps, lambda step: pytest.fail("nothing is listened to"), lambda text: None, lambda step: False)
    assert ended_at_once == []


def test_what_is_said_of_a_try_is_numbers(tool):
    phrase = a_row(0.7, what="w", wake_score=0.58, wake_level=1.0, woke=1, phrase_score=0.41, mic_rail_pct=1.2)
    assert tool.heard(phrase) == ("     heard: 0.7 s of speech; the wake word 0.58 at a level of 1.00 (it wakes her); "
                                  "the lock, of the phrase 0.41; 1.2 % at the microphone's full scale")
    missed = a_row(0.7, what="w", wake_score=0.37, wake_level=1.0, woke=0, phrase_score=0.25)
    assert "it does NOT wake her" in tool.heard(missed)
    question = a_row(2.6, what="q", score=0.63, wake_score=0.8, wake_level=0.7, woke=1, phrase_score=0.44)
    assert "of the phrase 0.44, of the question 0.63" in tool.heard(question)
    assert tool.heard(a_row(1.5, what="s", score=0.52)) == "     heard: 1.5 s of speech; the lock 0.52"
    assert "full scale" not in tool.heard(a_row(1.5, what="s", score=0.52, mic_rail_pct=0.01))


# --- the table ------------------------------------------------------------------------------------------

def tries(*of):
    """(who, what, where, speech_s, score[, wake_score[, mic_gain]]) each."""
    rows = []
    for number, (who, what, where, speech_s, score, *more) in enumerate(of, start=1):
        wake, gain = (list(more) + [None, 2.0])[:2] if more else (None, 2.0)
        phrased = what in ("w", "q")
        rows.append({"n": number, "t": "20:00:00", "who": who, "what": what, "range": where, "sound_s": speech_s + 1.5,
                     "begins": 16000, "speech_s": speech_s if not phrased or what == "q" else 0.7, "score": score,
                     "wake_score": wake if phrased else None, "wake_level": 1.0 if phrased and where == "1" else 0.75 if phrased else None,
                     "woke": (1 if (wake or 0) >= 0.54 else 0) if phrased else None,
                     "phrase_speech_s": 0.7 if phrased else None, "phrase_score": (score if what == "w" else round(score - 0.1, 2)) if phrased else None,
                     "mic_gain": gain if gain is not None else 2.0, "app_gain": 1.0, "mic_peak": 1.0, "mic_rms": 0.1,
                     "mic_rail_pct": 1.2 if where == "1" else 0.0, "app_cut_pct": 0.0})
    return rows


def test_the_table_says_the_number_that_parts_his_voice_from_the_others_and_the_room_on_either_side(tool):
    rows = tries(("h", "l", "1", 3.0, 0.62), ("h", "l", "2", 2.8, 0.55), ("h", "s", "1", 2.1, 0.70),
                 ("o", "l", "1", 3.0, 0.15), ("o", "l", "2", 2.9, 0.04))
    table = "\n".join(tool.table(rows))
    assert "SAID WITH NO WAKE PHRASE" in table and "2 s and more (0.45 needed now of a reply; at her lock's page 0.50):" in table
    assert "his          at arm's length  n  2   0.62 / 0.70 / 0.70" in table
    assert "his          across the room  n  1   0.55 / 0.55 / 0.55" in table
    assert "the other's  at arm's length  n  1   0.15 / 0.15 / 0.15" in table
    assert "-> 0.35 parts them: the other's highest is 0.15 (0.20 under it), his lowest 0.55 (0.20 over it)" in table
    assert "0.05 to 0.15    0 of 3          1 of 2" in table and "0.20 to 0.55    0 of 3          0 of 2" in table, \
        "numbers that refuse and let through the same are one line"
    assert "0.60            1 of 3          0 of 2" in table and "0.65 to 0.70    2 of 3          0 of 2" in table
    assert "THE WAKE WORD ITSELF" not in table and "THE WAKE PHRASE" not in table, "nothing of what was not said"
    assert "5 tries: 2 of his at arm's length, 1 of the other's at arm's length, 1 of his across the room, " \
           "1 of the other's across the room" in table


def test_where_no_number_parts_them_it_says_what_each_way_costs(tool):
    rows = tries(("h", "s", "1", 1.2, 0.19), ("h", "s", "1", 1.4, 0.28), ("h", "s", "2", 1.5, 0.52),
                 ("o", "s", "1", 1.3, 0.35), ("o", "s", "2", 1.6, 0.10))
    table = "\n".join(tool.table(rows))
    assert "1 to 2 s (0.40 needed now of a reply; at her lock's page 0.50):" in table
    assert ("-> no number parts them. To keep every one of the other's out: 0.36, which refuses 2 of 3 of his. "
            "To take every one of his: 0.19, which lets 1 of 2 of the other's through") in table


def test_a_reply_too_short_for_the_lock_and_one_her_page_does_not_compare(tool):
    rows = tries(("h", "n", "1", 0.3, 0.2), ("h", "n", "1", 0.6, 0.37), ("o", "n", "1", 0.5, 0.05))
    table = "\n".join(tool.table(rows))
    assert "under 0.4 s of speech, too little to tell by: 1 of his, 0 of the other's" in table
    assert "0.4 to 1 s of speech (0.30 needed now of a reply; at her lock's page it is not compared):" in table
    assert "-> 0.21 parts them" in table


def test_the_wake_phrase_and_what_follows_it_each_have_their_own_part_of_the_table(tool):
    rows = tries(("h", "w", "1", 0.7, 0.45, 0.58), ("h", "w", "2", 0.7, 0.39, 0.83), ("h", "q", "1", 2.6, 0.63, 0.60),
                 ("o", "w", "1", 0.7, 0.09, 0.76), ("o", "q", "2", 2.4, 0.15, 0.91))
    table = "\n".join(tool.table(rows))
    phrase = table[table.index("THE WAKE PHRASE, BY THE LOCK"):table.index("WHAT FOLLOWS THE PHRASE")]
    assert "0.4 to 1 s of speech (0.30 needed now):" in phrase
    assert "his          at arm's length  n  2   0.45 / 0.53 / 0.53" in phrase, "the phrase of a question is a phrase too"
    assert "-> 0.24 parts them: the other's highest is 0.09 (0.15 under it), his lowest 0.39 (0.15 over it)" in phrase
    follows = table[table.index("WHAT FOLLOWS THE PHRASE"):]
    assert "2 s and more (0.45 needed now):" in follows and "-> 0.39 parts them" in follows
    assert "SAID WITH NO WAKE PHRASE" not in table


def test_the_wake_words_own_threshold_is_counted_by_where_the_phrase_was_said_whoever_said_it(tool):
    """The user, 16 December: close by some phrases were not caught; from across the room they scored higher."""
    rows = tries(("h", "w", "1", 0.7, 0.45, 0.58), ("h", "w", "1", 0.7, 0.41, 0.37), ("o", "w", "1", 0.7, 0.05, 0.64),
                 ("h", "w", "2", 0.7, 0.38, 0.83), ("o", "w", "2", 0.7, 0.02, 0.76))
    table = "\n".join(tool.table(rows))
    wake = table[table.index("THE WAKE WORD ITSELF (0.54 needed now)"):table.index("THE WAKE PHRASE, BY THE LOCK")]
    assert "the microphone's own gain 2:" in wake
    assert "his          at arm's length  n  2   0.37 / 0.58 / 0.58   level 1.00 / 1.00 / 1.00   " \
           "% at the microphone's full scale 1.20 / 1.20 / 1.20" in wake
    assert "the other's  across the room  n  1   0.76 / 0.76 / 0.76   level 0.75 / 0.75 / 0.75" in wake
    lines = wake.splitlines()
    at = {line.split()[0]: line for line in lines if line.strip()[:1] in "0" and " of " in line}
    assert at["0.54"].split()[1:] == ["1", "of", "3", "0", "of", "2"], "close by, across the room"
    assert at["0.40"].split()[1:] == ["1", "of", "3", "0", "of", "2"] and at["0.35"].split()[1:] == ["0", "of", "3", "0", "of", "2"]
    assert at["0.70"].split()[1:] == ["3", "of", "3", "0", "of", "2"]
    assert "What the room scores with nobody saying the phrase is not in a session" in wake


def test_what_was_said_at_another_gain_of_the_microphones_is_apart_and_not_among_the_locks(tool):
    """The voice was learned at the gain the boot holds: a phrase at another is for the wake word alone."""
    rows = tries(("h", "w", "1", 0.7, 0.45, 0.58), ("h", "w", "1", 0.7, 0.44, 0.60), ("o", "w", "1", 0.7, 0.05, 0.64),
                 ("h", "w", "1", 0.7, 0.11, 0.88, 1.0))
    table = "\n".join(tool.table(rows))
    wake = table[table.index("THE WAKE WORD ITSELF"):table.index("THE WAKE PHRASE, BY THE LOCK")]
    assert wake.index("the microphone's own gain 2:") < wake.index("the microphone's own gain 1:")
    assert "n  1   0.88 / 0.88 / 0.88" in wake[wake.index("the microphone's own gain 1:"):]
    assert "(The lock's numbers below are of the tries with the microphone's own gain at 2, as the voice was learned.)" in table
    lock = table[table.index("THE WAKE PHRASE, BY THE LOCK"):]
    assert "n  2   0.44 / 0.45 / 0.45" in lock and "0.11" not in lock


def test_it_says_how_little_a_few_tries_say(tool):
    assert "ten tries say \"under a third\", thirty \"under a tenth\"" in "\n".join(tool.table(tries(("h", "l", "1", 3.0, 0.6))))
    assert tool.parted([0.5], []) == ["      only one of the two is here: there is nothing to part"]


# --- what is written --------------------------------------------------------------------------------------

def test_what_is_written_is_numbers_and_no_sound_no_voice_and_no_word(tool, tmp_path):
    rows = tries(("h", "w", "1", 0.7, 0.45, 0.58), ("o", "q", "2", 2.4, 0.15, 0.91), ("h", "l", "1", 3.0, 0.62))
    for row, step in zip(rows, tool.plan("short")):
        row["_step"] = step                                    # as a session has them: what was asked is not written
    path = tool.write(rows, tmp_path, "20261216-200000")
    assert sorted(file.name for file in tmp_path.iterdir()) == ["session_20261216-200000.csv", "session_20261216-200000.txt"]
    with path.open() as file:
        written = list(csv.DictReader(file))
    assert [line["who"] + line["what"] + line["range"] for line in written] == ["hw1", "oq2", "hl1"]
    assert set(written[0]) == set(tool.FIELDS) and "begins" in tool.FIELDS
    assert max(len(value) for line in written for value in line.values()) < 12, "a score, a length, a tag: no embedding"
    text = path.read_text() + path.with_suffix(".txt").read_text()
    for words in tool.WORDS.values():
        assert not any(line in text for line in words)
    again = tool.read([path])
    assert tool.table(again) == tool.table(rows), "the table of a session's file on any machine"
    assert tool.table(tool.read([path, path]))[0].startswith("6 tries"), "and of several together"
    source = TOOL.read_text()
    assert "write(now, OUT_DIR, stamp)" in source and 'OUT_DIR = REPO / "scratch" / "sound" / "voice_session"' in source
    assert "scratch/" in (REPO / ".gitignore").read_text()


def test_a_kept_try_is_named_as_the_measuring_tool_names_its_own(tool):
    """So that tools/voice/score_kept.py reads who, what and where from it, for what it knows."""
    kept = loaded("score_kept")
    name = tool.kept_name("20261216-200000", {"n": 7, "who": "h", "what": "l", "range": "1", "mic_gain": 2.0})
    assert name == "20261216-200000_007_hl1_mic2.wav"
    assert kept.named(name) == {"voice": "h", "what": "l", "where": "1", "mic_gain": 2.0, "kept": True}
    assert tool.kept_name("x", {"n": 112.0, "who": "o", "what": "w", "range": "3", "mic_gain": None}) == "x_112_ow3.wav"
    assert kept.named(tool.kept_name("x", {"n": 3, "who": "h", "what": "q", "range": "2", "mic_gain": 2.0})) is None, \
        "the phrase with a question and what is said to the lock's page are this tool's own, gone through by --again"


def test_sound_is_kept_only_when_asked_for_as_the_microphone_gave_it_and_a_thrown_try_is_gone(tool):
    source = TOOL.read_text()
    keep = source[source.index("    def keep(row: dict, given: np.ndarray)"):source.index("    def thrown(row: dict)")]
    assert "if options.keep:" in keep and "setnchannels(given.shape[1])" in keep and "voice" not in keep
    thrown = source[source.index("    def thrown(row: dict)"):source.index("    def written(now: list)")]
    assert "if options.keep:" in thrown and ".unlink(missing_ok=True)" in thrown
    assert source.count("wave.open(") == 2, "written in one place, and read in one (--again)"


def test_the_tool_reads_the_voice_she_learned_and_never_writes_it():
    source = TOOL.read_text()
    for writes in ("enroll(", "_save_profiles", "deepen_profile", "np.save", "write_text(json", "whisper", "transcri"):
        assert writes not in source, writes
    assert "enrollment._embeddings.values()" in source and "nothing is written to it" in source


def test_the_microphones_own_gain_is_put_back_after_a_session_that_changed_it(tool):
    source = TOOL.read_text()
    main = source[source.index("def main()"):]
    assert main.index("mic_gain_was = _mic_gain()") < main.index("mic_gain[0] = _mic_gain(to_be)") < main.index("_mic_gain(mic_gain_was)")
    assert "to_be = wanted if wanted is not None else mic_gain_was" in main, "a try of before, asked for again, is at the gain of before"
    ending = main[main.index("except KeyboardInterrupt:"):]
    assert "_mic_gain(mic_gain_was)" in ending, "whatever ends the session"
    assert tool.MIC_GAIN_SETTING == "PP_AGCGAIN"


# --- the numbers in force are the app's --------------------------------------------------------------------

def test_what_the_table_calls_needed_now_is_what_the_app_holds_a_voice_to(tool):
    aura = REPO / "aura"
    lock = (aura / "boot" / "lock.py").read_text()
    assert "NEEDS = ((2.0, 0.45), (1.0, 0.40), (TELLS_FROM_S, 0.30))" in lock and "TELLS_FROM_S = 0.4" in lock
    assert tool.NEEDS == ((2.0, 0.45), (1.0, 0.40), (0.4, 0.30)) and tool.TELLS_FROM_S == 0.4
    assert "ENOUGH_TO_TELL_S = 1.0" in (aura / "boot" / "enrollment.py").read_text() and tool.PAGE_FROM_S == 1.0
    config = (aura / "core" / "config.py").read_text()
    assert f"EMBEDDING_MATCH_THRESHOLD = {tool.PAGE_NEEDS:.2f}" in config
    wake_word = (aura / "speech" / "wake_word.py").read_text()
    assert f"THRESHOLD = {tool.WAKE_NEEDS}\n" in wake_word
    assert f"FRAME_SAMPLES = {tool.STEP} " in wake_word and f"LEVEL_FRAMES = {tool.LEVEL_STEPS} " in wake_word
    listener = (aura / "speech" / "listener.py").read_text()
    assert f"PHRASE_FRAMES       = {tool.PHRASE_FRAMES} " in listener and tool.PERIOD == 512
    assert "FRAME_SIZE          = int(SAMPLE_RATE * 0.032)" in listener
    assert [(name, least) for name, least, _ in tool.BANDS] == \
        [("0.4 to 1 s of speech", 0.4), ("1 to 2 s", 1.0), ("2 s and more", 2.0)], "the lock's own bands"
