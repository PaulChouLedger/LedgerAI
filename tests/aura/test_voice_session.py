"""tools/voice/session.py: a session at the puck that says who is to say what, from where, takes each
try and ends in a table of the numbers that could be set. What it asks, what it makes of a try, how it
goes on and what it writes are run here with stand-ins for the models; the microphone, the speech
detector, the wake word and the lock's model are the board's.

The user, 16 December, 19:39: "lets make a script that gathers data in a structured manner and tells who
should speak what, when and where to we can finally find some thresholds. leave gate swithed off for now".

And 17 December, 21:18, of a wake with nobody in the room: "That must have been background [noise] with
loudness at 0.08. I was not in the room and nobody spoke to the puck. We need to [add] loudness in speech
script so we can get some numbers when that script is ran with my friend". So every try says how loud it
reached her, as the app's log counts it, and the session has a part for the room's own talk.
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


def detector_said(voice):
    """Stands in for the app's speech detector over a whole sound: of each period, speech is what is loud."""
    return [1.0 if float(np.abs(voice[start:start + PERIOD]).max()) > 0.05 else 0.0
            for start in range(0, len(voice) - PERIOD + 1, PERIOD)]


def found(tool, voice, what, wake=(), begins=0, profiles=(PROFILE,), said=None):
    return tool.figures(voice, begins, as_given(voice), list(wake), what, speech_of, embed, list(profiles), said=said)


# --- what is asked -------------------------------------------------------------------------------------

def test_the_short_session_and_the_full_one_are_as_long_as_the_tool_says(tool):
    short, full = tool.plan("short"), tool.plan("full")
    without = tool.plan("short", room_s=0), tool.plan("full", room_s=0)
    assert len(without[0]) == 57 and 8 < tool.lasts(without[0]) < 10
    assert len(without[1]) == 131 and 18 < tool.lasts(without[1]) < 21
    assert len(short) == 59 and 11 < tool.lasts(short) < 12.5, "the room's two minutes, and getting there"
    assert len(full) == 134 and 22 < tool.lasts(full) < 24.5
    said = TOOL.read_text()
    assert "--short   57 things to say and two minutes of the room's own talk, about twelve minutes" in said
    assert "--full    131 things and three minutes of the room, about twenty-three minutes" in said
    assert "--room 0  without the room's part (nine minutes, twenty)" in said
    assert tool.the_plan_said(short)[0] == "57 things to say and 2 pieces of the room's own talk, about 12 minutes:"
    assert tool.the_plan_said(without[0])[0] == "57 things to say, about 9 minutes:"
    assert tool.plan() == short, "the short one, when nothing is said: he will not stand there an hour"


def test_the_rooms_own_talk_is_asked_for_after_what_is_said_to_her_where_they_would_sit(tool):
    """The user, 17 December: she woke at a level of 0.08 with nobody speaking to her. Her owner's own
    talk across the room is the hard case: it is his voice, and not said to her."""
    short, full = tool.plan("short"), tool.plan("full")
    pieces = [step for step in short if step["what"] == tool.ROOM]
    assert short[57:] == pieces and [(step["who"], step["range"], step["seconds"]) for step in pieces] == \
        [("h", "2", 60.0), ("o", "2", 60.0)], "a minute of his talk and a minute of the other's, across the room"
    assert [(step["who"], step["range"]) for step in full if step["what"] == tool.ROOM] == [("h", "2"), ("o", "2"), ("b", "2")]
    assert len({tool.place(step) for step in pieces}) == 1, "both sit there: it waits for Enter once"
    assert tool.place(pieces[0]) != tool.place(short[56])
    assert "THE ROOM, nobody speaking to her, across the room (2): her owner talking for 60 s, the other person talking for 60 s" \
        in "\n".join(tool.the_plan_said(short))
    asked = tool.asks(pieces[0], 58, 59)
    assert " 58 of 59   THE ROOM: HER OWNER talks, across the room, for 60 seconds. Nobody speaks to her." in asked
    assert "Not her wake phrase." in asked and not any(line in asked for line in tool.WORDS["w"])
    alone = tool.plan("short", things=False)
    assert alone == pieces and tool.the_plan_said(alone)[0] == "2 pieces of the room's own talk, about 3 minutes:"
    assert [step["seconds"] for step in tool.plan("short", room_s=90, things=False)] == [90.0, 90.0]
    assert [step["who"] for step in tool.plan("full", who="h", things=False)] == ["h"], "talk of the two takes the two"
    more = tool.plan("short", also_at_mic_gain=1.0)
    assert more[-2:] == pieces and all(step["mic_gain"] is None for step in more[-2:]), "at the gain it had"


def test_it_is_asked_place_by_place_and_at_each_her_owner_first(tool):
    """Nobody walks to and fro: everything at arm's length, then everything across the room, then far."""
    for kind, places in (("short", [("h", "1"), ("o", "1"), ("h", "2"), ("o", "2")]),
                         ("full", [("h", "1"), ("o", "1"), ("h", "2"), ("o", "2"), ("h", "3"), ("o", "3")])):
        steps = tool.plan(kind, room_s=0)
        assert list(dict.fromkeys((step["who"], step["range"]) for step in steps)) == places
        assert all(step["mic_gain"] is None for step in steps)
        for who in "ho":
            for where in {step["range"] for step in steps}:
                of = [step["what"] for step in steps if step["who"] == who and step["range"] == where]
                assert of.count("w") >= 4 and of.count("q") >= 3, "the phrase, and the phrase with a question, everywhere"
    full = tool.plan("full", room_s=0)
    his = [step for step in full if step["who"] == "h" and step["what"] in ("w", "q")]
    assert min(sum(1 for step in his if step["range"] == where) for where in "123") >= 12, \
        "enough of his phrases at each place to say one in ten by"


def test_what_is_to_be_said_is_the_tools_own_words_and_the_phrase_is_the_apps(tool):
    for what, words in tool.WORDS.items():
        assert what in tool.WHAT and what in tool.FITS and what in tool.HINT
        assert all(line.startswith("Hey Aura") for line in words) == (what in tool.PHRASED), what
    steps = tool.plan("full", room_s=0)
    assert {step["words"] for step in steps if step["what"] == "q"} == set(tool.WORDS["q"]), "short questions and long ones"
    assert all(step["words"] in tool.WORDS[step["what"]] for step in steps)
    wake_word = (REPO / "aura" / "speech" / "wake_word.py").read_text()
    assert "hey_aura" in wake_word.lower() or "Hey Aura" in wake_word


def test_one_of_the_two_alone_and_the_phrase_again_at_another_gain_of_the_microphones(tool):
    alone = tool.plan("short", who="h")
    assert {step["who"] for step in alone} == {"h"} and len(alone) == 34, "33 things to say, and his talk in the room"
    assert {step["who"] for step in tool.plan("short", who="o")} == {"o"}
    more = tool.plan("short", also_at_mic_gain=1.0)
    extra = [step for step in more if step["mic_gain"] is not None]
    assert [step for step in more if step["mic_gain"] is None and step["what"] != "t"] == tool.plan("short")
    assert all(step["who"] == "h" and step["mic_gain"] == 1.0 for step in extra)
    assert [step["what"] for step in extra] == (["w"] * 4 + ["t"] * 5) * 2
    assert [step["range"] for step in extra] == ["1"] * 9 + ["2"] * 9, "close by against across the room"
    assert list(dict.fromkeys(tool.place(step) for step in more))[:3] == [("h", "1", None), ("h", "1", 1.0), ("o", "1", None)], \
        "the other gain straight after, at the same place"
    for where in "12":
        for gain in (None, 1.0):
            assert [step["words"] for step in more if step["what"] == "t" and step["range"] == where and step["mic_gain"] == gain] \
                == list(tool.WORDS["t"]), "the same sentences at each gain and place"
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
    voice, begins, given, said = tool.a_try(a_microphone((3.0, 0.0), (2.0, 0.3), (2.0, 0.0)), detector, 1.0)
    assert given.dtype == np.int16 and given.shape == (len(voice), 2), "every channel, before any gain"
    assert said == detector_said(voice), "what the detector said of each period of it, what came before it too"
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
    voice, _, given, _ = tool.a_try(a_microphone((1.0, 0.0), (1.0, 0.3), (2.0, 0.0)), Detector(), 3.0)
    assert float(np.abs(voice).max()) == pytest.approx(0.9, abs=0.01) and int(np.abs(given).max()) == int(0.3 * 32767)
    cut, _, _, _ = tool.a_try(a_microphone((1.0, 0.0), (1.0, 0.5), (2.0, 0.0)), Detector(), 3.0)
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


SPEECH = {"w": 0.7, "q": 2.5, "n": 0.4, "s": 1.2, "l": 3.0, "k": 1.5, "t": 2.5}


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
    steps = tool.plan("short", room_s=0)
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
    assert "SAID WITH NO WAKE PHRASE" in table and "2 s and more (0.40 needed now of a reply; at her lock's page 0.50):" in table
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
    assert "0.4 to 1 s of speech (0.22 needed now of a reply; at her lock's page it is not compared):" in table
    assert "-> 0.21 parts them" in table


def test_the_wake_phrase_and_what_follows_it_each_have_their_own_part_of_the_table(tool):
    rows = tries(("h", "w", "1", 0.7, 0.45, 0.58), ("h", "w", "2", 0.7, 0.39, 0.83), ("h", "q", "1", 2.6, 0.63, 0.60),
                 ("o", "w", "1", 0.7, 0.09, 0.76), ("o", "q", "2", 2.4, 0.15, 0.91))
    table = "\n".join(tool.table(rows))
    phrase = table[table.index("THE WAKE PHRASE, BY THE LOCK"):table.index("WHAT FOLLOWS THE PHRASE")]
    assert "0.4 to 1 s of speech (0.22 needed now):" in phrase
    assert "his          at arm's length  n  2   0.45 / 0.53 / 0.53" in phrase, "the phrase of a question is a phrase too"
    assert "-> 0.24 parts them: the other's highest is 0.09 (0.15 under it), his lowest 0.39 (0.15 over it)" in phrase
    follows = table[table.index("WHAT FOLLOWS THE PHRASE"):]
    assert "2 s and more (0.40 needed now):" in follows and "-> 0.39 parts them" in follows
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
    assert "What the room scores with nobody saying the phrase is in a session's part for the room, and these have none" in wake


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
    assert "write(now, OUT_DIR, stamp)" in source and 'OUT_DIR = Path.home() / "voice_kept" / "numbers"' in source, \
        "outside the tree, which the next update replaces"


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
    assert "NEEDS = ((1.0, 0.40), (TELLS_FROM_S, 0.22))" in lock and "TELLS_FROM_S = 0.4" in lock
    assert tool.NEEDS == ((1.0, 0.40), (0.4, 0.22)) and tool.TELLS_FROM_S == 0.4
    assert "ENOUGH_TO_TELL_S = 1.0" in (aura / "boot" / "enrollment.py").read_text() and tool.PAGE_FROM_S == 1.0
    config = (aura / "core" / "config.py").read_text()
    assert f"EMBEDDING_MATCH_THRESHOLD = {tool.PAGE_NEEDS:.2f}" in config
    wake_word = (aura / "speech" / "wake_word.py").read_text()
    assert f"THRESHOLD = {tool.WAKE_NEEDS}\n" in wake_word
    assert f"FRAME_SAMPLES = {tool.STEP} " in wake_word and f"LEVEL_FRAMES = {tool.LEVEL_STEPS} " in wake_word
    assert f"LOG_FROM = {tool.CLOSE_FROM}\n" in wake_word and f"WENT_ON_FRAMES = {tool.WENT_ON_STEPS} " in wake_word
    assert f"NO_TRY_FAINTER_THAN = {tool.NO_TRY_FAINTER_THAN}\n" in lock and f"NO_TRY_UNDER_S = {tool.NO_TRY_UNDER_S}\n" in lock
    listener = (aura / "speech" / "listener.py").read_text()
    assert f"PHRASE_FRAMES       = {tool.PHRASE_FRAMES} " in listener and tool.PERIOD == 512
    assert "FRAME_SIZE          = int(SAMPLE_RATE * 0.032)" in listener
    assert f"VAD_START_THRESH    = {tool.BEGINS_AT} " in listener, "a voice, in the listener's line of what a recording held"
    assert "at rms {level(voiced):.4f} \"" in listener and "(the loudest frame {said[:, 1].max():.4f})" in listener
    assert [(name, least) for name, least, _ in tool.BANDS] == \
        [("0.4 to 1 s of speech", 0.4), ("1 to 2 s", 1.0), ("2 s and more", 2.0)], "the lock's own bands"


# --- how loud each thing reached her ----------------------------------------------------------------------

def test_a_try_says_how_loud_it_reached_her_as_the_listeners_line_says_it_of_a_recording(tool):
    """speech/listener.py, `_what_it_held`: "the speech detector heard a voice for 1.9 s of 2.9 s ..., at
    rms 0.3000 (the loudest frame 0.3000)". Those are what the lock's 0.06 is counted in."""
    voice, begins, given, said = tool.a_try(a_microphone((3.0, 0.0), (2.0, 0.3), (2.0, 0.0)), Detector(), 1.0)
    row = tool.figures(voice, begins, given[:, 0], [], "k", speech_of, embed, [PROFILE], said=said)
    assert row["voiced_s"] == pytest.approx(61 * PERIOD / RATE, abs=0.01), \
        "the 64 periods the two seconds lie in, from the one the recording begins to read at: the three it began by are not in the listener's line"
    assert row["voice_rms"] == pytest.approx(0.3, abs=0.003) and row["loudest"] == pytest.approx(0.3, abs=0.001), \
        "a period that is partly the room's counts as a period of the voice, as in the listener"
    assert row["phrase_rms"] is None and row["phrase_loudest"] is None
    quieter = np.concatenate([quiet(1.0), sound(1.0, 0.1), sound(1.0, 0.03), quiet(1.0)])
    row = found(tool, quieter, "l", begins=RATE - 7680, said=detector_said(quieter))
    assert row["voiced_s"] == pytest.approx(1.0, abs=0.04) and row["voice_rms"] == pytest.approx(0.1, abs=0.002), \
        "where the detector heard a voice: the second it took for none is the rest"
    assert row["loudest"] == pytest.approx(0.1, abs=0.001)
    unknown = found(tool, quieter, "l", begins=RATE - 7680)
    assert unknown["loudest"] == row["loudest"] and unknown["voiced_s"] is None and unknown["voice_rms"] is None, \
        "without the detector there is the loudest frame alone"
    assert tool.heard(dict(row, what="l")).endswith("; the lock 0.89; at rms 0.099, the loudest frame 0.100")


def test_the_phrase_says_how_loud_its_own_second_and_a_half_was_and_a_question_what_follows_it(tool):
    """The wake word's level is of the 1.6 s before; the lock is given 1.4 s, and those are measured as
    a recording is. Of a question the listener's line is of the recording, which begins after the phrase."""
    voice = np.concatenate([sound(1.0, 0.2), quiet(1.5), sound(1.0, 0.1), quiet(0.3), sound(1.5, 0.06), quiet(1.0)])
    wake = [0.02] * (len(voice) // STEP)
    wake[int(3.5 * RATE) // STEP] = 0.83
    said = detector_said(voice)
    alone = found(tool, voice, "w", wake, said=said)
    assert alone["phrase_rms"] == pytest.approx(0.1, abs=0.002) and alone["phrase_loudest"] == pytest.approx(0.1, abs=0.001), \
        "the phrase, and nothing of the louder sound before it"
    question = found(tool, voice, "q", wake, said=said)
    assert (question["phrase_rms"], question["phrase_loudest"]) == (alone["phrase_rms"], alone["phrase_loudest"])
    assert question["voice_rms"] == pytest.approx(0.06, abs=0.002) and question["loudest"] == pytest.approx(0.06, abs=0.002)
    assert question["voiced_s"] == pytest.approx(1.5, abs=0.07), "what follows the phrase: no frame of the phrase"
    said_of_it = tool.heard(dict(question, what="q"))
    assert "after the phrase at rms 0.059, the loudest frame 0.060" in said_of_it, "its last period is half the room's"
    assert "the phrase at rms 0.099, the loudest frame 0.100" in tool.heard(dict(alone, what="w"))


def loud(rows, **columns):
    for row in rows:
        row.update(columns)
    return rows


def test_the_table_has_how_loud_beside_every_score_by_who_and_where(tool):
    """So that one can read: his voice across the room is at this level and scores this; the friend's
    at this and this (the lead's task of 17 December, 21:18)."""
    near = loud(tries(("h", "w", "1", 0.7, 0.45, 0.58), ("h", "w", "1", 0.7, 0.41, 0.66), ("o", "w", "1", 0.7, 0.05, 0.64)),
                phrase_rms=0.21, phrase_loudest=0.4)
    far = loud(tries(("h", "w", "2", 0.7, 0.38, 0.83), ("o", "w", "2", 0.7, 0.02, 0.76)), phrase_rms=0.031, phrase_loudest=0.09)
    replies = loud(tries(("h", "l", "2", 3.0, 0.62), ("o", "l", "2", 3.0, 0.11)), voice_rms=0.028, loudest=0.074, voiced_s=2.8)
    question = loud(tries(("h", "q", "2", 2.4, 0.6, 0.9)), voice_rms=0.02, loudest=0.05, phrase_rms=0.03, phrase_loudest=0.08)
    table = "\n".join(tool.table(near + far + replies + question))
    phrase = table[table.index("THE WAKE PHRASE, BY THE LOCK"):table.index("WHAT FOLLOWS THE PHRASE")]
    assert "his          at arm's length  n  2   0.41 / 0.45 / 0.45   the voice's rms 0.210 / 0.210 / 0.210   " \
           "loudest frame 0.400 / 0.400 / 0.400" in phrase
    assert "the other's  across the room  n  1   0.02 / 0.02 / 0.02   the voice's rms 0.031 / 0.031 / 0.031   " \
           "loudest frame 0.090 / 0.090 / 0.090" in phrase
    follows = table[table.index("WHAT FOLLOWS THE PHRASE"):table.index("SAID WITH NO WAKE PHRASE")]
    assert "how loud: what follows the phrase" in follows
    assert "his          across the room  n  1   0.60 / 0.60 / 0.60   the voice's rms 0.020 / 0.020 / 0.020   " \
           "loudest frame 0.050 / 0.050 / 0.050" in follows
    no_phrase = table[table.index("SAID WITH NO WAKE PHRASE"):table.index("HOW LOUD IT REACHED HER")]
    assert "the other's  across the room  n  1   0.11 / 0.11 / 0.11   the voice's rms 0.028 / 0.028 / 0.028   " \
           "loudest frame 0.074 / 0.074 / 0.074" in no_phrase
    how = table[table.index("HOW LOUD IT REACHED HER"):]
    assert "a recording whose loudest frame is under 0.06 is nobody\nspeaking to her" in how.replace(" \n", "\n") or \
        "under 0.06 is nobody speaking to her" in how
    assert "his          at arm's length  the phrase        n  2   level 1.00 / 1.00 / 1.00   " \
           "the voice's rms 0.210 / 0.210 / 0.210   loudest frame 0.400 / 0.400 / 0.400" in how
    assert "his          across the room  after the phrase  n  1   the voice's rms 0.020 / 0.020 / 0.020   " \
           "loudest frame 0.050 / 0.050 / 0.050" in how
    assert "the other's  across the room  with no phrase    n  1   the voice's rms 0.028" in how
    assert "there is no piece of the room's talk in these" in how
    assert "-> the wake word's level, the phrase said to her against the room where it came near: there is nothing of " \
           "the room to hold it against" in how
    before = "\n".join(tool.table(tries(("h", "w", "1", 0.7, 0.45, 0.58), ("h", "l", "1", 3.0, 0.62))))
    assert "the voice's rms" not in before.split("HOW LOUD")[0], "a session made before says nothing it did not measure"


# --- the room's own talk ----------------------------------------------------------------------------------

def test_where_the_wake_word_came_near_or_went_off_is_what_the_apps_log_would_have(tool):
    """speech/wake_word.py: it goes off at the first step at or over what is needed and is run on for
    eight more, and its line says the highest it went on to; under that, from 0.2, a stretch is one
    "Close to the wake phrase" line with its highest score."""
    scores = [0.0, 0.1, 0.25, 0.4, 0.3, 0.1, 0.0, 0.6, 0.9, 0.7] + [0.3] * 6 + [0.3, 0.0, 0.21]
    assert tool.room_events(scores) == [(3, 0.4, 0), (7, 0.9, 1), (16, 0.3, 0), (18, 0.21, 0)], \
        "the steps it is run on for after a wake are that wake's, and no second thing"
    assert tool.room_events([0.1, 0.19, 0.0]) == [] and tool.room_events([]) == []
    assert tool.room_events([0.5, 0.0, 0.5], 0.45) == [(0, 0.5, 1)], "with another number for the wake word"
    assert tool.room_events([0.3, 0.53, 0.2, 0.0])[0] == (1, 0.53, 0), "just under it: close, at its own step"


def test_what_the_listener_would_have_recorded_of_the_room_begins_and_ends_as_a_try_does(tool):
    said = [0.0] * 10 + [1.0] * 20 + [0.0] * 40 + [1.0] * 2 + [0.0] * 10 + [1.0] * 600
    assert tool.recordings(said) == [(13, 62), (85, 554), (557, 682)], \
        "three periods of speech begin one, a second of silence ends it, two periods are a noise, and fifteen seconds are the most"
    assert tool.recordings([0.0] * 100) == [] and tool.begins_in([0.0] * 100) == 0
    assert tool.begins_in([0.0] * 40 + [1.0] * 20 + [0.0] * 40) == 43 * PERIOD - 7680, "less the half second the listener has from before"
    assert tool.begins_in(said) == 0, "and not before the sound begins"
    voice, begins, _, heard = tool.a_try(a_microphone((3.0, 0.0), (2.0, 0.3), (2.0, 0.0)), Detector(), 1.0)
    assert tool.begins_in(heard) == begins, "found again in a kept try, where a try that was taken had it"


def a_room():
    """Ten seconds of nobody speaking to her: his talk for three seconds, quiet, another voice for two,
    louder, and a hum the detector takes for nothing. The wake word comes near in his talk and goes off
    in the other's."""
    voice = np.concatenate([quiet(2.0), sound(3.0, 0.08), quiet(2.0), sound(2.0, 0.2), sound(0.5, 0.03), quiet(0.5)])
    voice = voice[:len(voice) // PERIOD * PERIOD]
    wake = [0.01] * (len(voice) // STEP)
    wake[int(4.0 * RATE) // STEP] = 0.31
    wake[int(8.0 * RATE) // STEP], wake[int(8.0 * RATE) // STEP + 2] = 0.56, 0.71
    return voice, wake


def test_a_piece_of_the_rooms_talk_says_how_loud_it_was_and_what_the_wake_word_and_the_lock_made_of_it(tool):
    voice, wake = a_room()
    piece = tool.the_room(voice, as_given(voice), detector_said(voice), wake, speech_of, embed, [PROFILE])
    assert piece["sound_s"] == pytest.approx(10.0, abs=0.04) and piece["voiced_s"] == pytest.approx(5.0, abs=0.1)
    assert piece["loudest"] == pytest.approx(0.2, abs=0.001) and 0.08 < piece["voice_rms"] < 0.2
    assert piece["rest_rms"] == pytest.approx(0.03 * (0.5 / 5.0) ** 0.5, abs=0.002), "the room's level where no voice was heard"
    assert piece["mic_peak"] == pytest.approx(0.2, abs=0.001)
    near = [event for event in piece["_events"] if event["what"] == tool.NEAR]
    assert [(event["wake_score"], event["woke"]) for event in near] == [(0.31, 0), (0.71, 1)], "came near; went off, and on to 0.71"
    close, off = near
    assert close["wake_level"] == 0.08 and off["wake_level"] == 0.2, "the loudest sample of the 1.6 s before, as its line has it"
    assert close["at_s"] == pytest.approx(4.1, abs=0.1) and off["at_s"] == pytest.approx(8.1, abs=0.1)
    assert close["phrase_speech_s"] == pytest.approx(1.4, abs=0.05) and close["phrase_score"] == pytest.approx(score_of(1.4), abs=0.01), \
        "the lock, of the 1.4 s that end there: his talk, by how much of it there was"
    assert off["phrase_score"] == pytest.approx(0.8, abs=0.001), "and the other voice"
    assert close["phrase_rms"] == pytest.approx(0.08, abs=0.001) and close["phrase_loudest"] == pytest.approx(0.08, abs=0.001)
    assert off["phrase_loudest"] == pytest.approx(0.2, abs=0.001) and off["mic_peak"] == pytest.approx(0.2, abs=0.001)
    made = [event for event in piece["_events"] if event["what"] == tool.RECORDED]
    assert len(made) == 2, "his talk, and the other's with the hum after it"
    his, others = made
    assert his["speech_s"] == pytest.approx(3.0, abs=0.01) and his["score"] == pytest.approx(score_of(3.0), abs=0.001)
    assert his["voiced_s"] == pytest.approx(3.0 - 3 * PERIOD / RATE, abs=0.04) and his["voice_rms"] == pytest.approx(0.08, abs=0.001)
    assert his["loudest"] == pytest.approx(0.08, abs=0.001) and his["sound_s"] == pytest.approx(0.48 + 3.0 + 1.0 - 0.1, abs=0.1)
    assert his["at_s"] == pytest.approx(2.0 + 0.1 - 0.48, abs=0.05) and his["begins"] == int(round(his["at_s"] * RATE, -2)) or his["begins"] > 0
    assert others["loudest"] == pytest.approx(0.2, abs=0.001) and others["score"] == pytest.approx(0.8, abs=0.001)
    for event in piece["_events"]:
        assert all(isinstance(value, (int, float, str)) or value is None for value in event.values()), "numbers, and no sound"


def test_a_piece_is_listened_to_for_its_time_whatever_is_said_and_can_be_begun_again(tool):
    detector, told = Detector(), []
    voice, given, said = tool.a_piece(a_microphone((2.0, 0.0), (5.0, 0.3), (60.0, 0.0)), detector, 1.0, 31.0, left=told.append)
    assert len(voice) == len(said) * PERIOD and abs(len(voice) / RATE - 31.0) < 0.04, "silence does not end it, and talk does not"
    assert given.shape == (len(voice), 2) and given.dtype == np.int16 and said == detector_said(voice)
    assert told == [30.0, 15.0], "it says how long it still listens, a quarter of a minute at a time"
    assert detector.forgot == 2, "before it and after it: a try that follows is heard from silence"
    lines = iter([None] * 40 + ["-\n"])
    assert tool.a_piece(a_microphone((60.0, 0.1)), Detector(), 1.0, 30.0, lambda: next(lines, None)) == "again"
    source = TOOL.read_text()
    take = source[source.index("    def take(step: dict):"):source.index("    def keep(row: dict, given: np.ndarray)")]
    assert 'while got == "again":' in take and "The piece is begun again" in take
    assert "the_room(voice, given[:, 0], said, _wake_run(wake, voice)" in take and "app_gain, said=said)" in take


def a_piece_heard(seconds=60.0):
    return {"sound_s": seconds, "voiced_s": 31.0, "voice_rms": 0.012, "loudest": 0.041, "rest_rms": 0.002, "mic_peak": 0.2,
            "mic_rms": 0.01, "mic_rail_pct": 0.0, "app_cut_pct": 0.0,
            "_events": [{"what": "rw", "at_s": 12.0, "wake_score": 0.31, "woke": 0, "wake_level": 0.08, "phrase_speech_s": 1.1,
                         "phrase_score": 0.35, "phrase_rms": 0.011, "phrase_loudest": 0.03},
                        {"what": "rr", "at_s": 3.0, "begins": 48000, "sound_s": 6.0, "speech_s": 4.0, "score": 0.61,
                         "voiced_s": 3.9, "voice_rms": 0.012, "loudest": 0.041}]}


def test_a_session_takes_the_rooms_pieces_as_it_takes_a_try(tool):
    steps = tool.plan("short")[56:]                             # the other's last sentence, then the room's two pieces
    said, waited, kept, thrown = [], [], [], []
    script = iter(["fits", "piece", "again", "piece", "piece"])

    def take(step):
        got = next(script)
        if got == "again":
            return got
        return (a_piece_heard(), "its sound") if step["what"] == tool.ROOM else (a_row(1.5), "its sound")

    rows = tool.run(steps, take, said.append, lambda step: waited.append(tool.place(step)) or True,
                    lambda row, sound: kept.append(row["n"]), lambda row: thrown.append(row["n"]), lambda rows: None,
                    now=lambda: "20:00:00")
    assert waited == [("o", "2", None), (tool.ROOM, "2", None)], "Enter once for the room: both sit there"
    assert [(row["n"], row["who"], row["what"]) for row in rows] == \
        [(1, "o", "k"), (3, "h", "r"), (3, "h", "rw"), (3, "h", "rr"), (4, "o", "r"), (4, "o", "rw"), (4, "o", "rr")], \
        "what a piece held goes with it, under its number, and a piece thrown out takes it along"
    assert thrown == [2] and kept == [1, 2, 3, 4] and any("Try 2 is thrown out" in line for line in said)
    assert all(row["range"] == "2" and row["t"] == "20:00:00" for row in rows)
    asks = [line for line in said if "THE ROOM:" in line]
    assert " 2 of 3   THE ROOM: HER OWNER talks" in asks[0] and " 3 of 3   THE ROOM: THE OTHER PERSON talks" in asks[-1], \
        "counted by what is asked, not by the lines a piece leaves"
    assert not any("Once more." in line for line in said), "a piece is as long as it is: nothing is held to how much was said"
    heard = [line for line in said if "of the room" in line][-1]
    assert heard == ("     heard: 60 s of the room, a voice in it for 31 s (at rms 0.012, the loudest frame 0.041); the wake word "
                     "went off 0 x and came near 1 x more (its highest 0.31, at a level of 0.08); 1 recordings, the lock's "
                     "highest 0.61\a")


def room_rows(tool, who, where="2", n=90, near=(), made=()):
    """A piece's lines as a session leaves them: `near` is (score, woke, level, speech_s, the lock's score),
    `made` (speech_s, the lock's score, the voice's rms, the loudest frame)."""
    mine = {"n": n, "t": "20:10:00", "who": who, "range": where, "mic_gain": 2.0, "app_gain": 1.0}
    rows = [dict(mine, what=tool.ROOM, sound_s=60.0, voiced_s=30.0, voice_rms=0.02, loudest=0.07, rest_rms=0.002)]
    for at, (score, woke, level, speech_s, lock) in enumerate(near):
        rows.append(dict(mine, what=tool.NEAR, at_s=10.0 * at + 5, wake_score=score, woke=woke, wake_level=level,
                         phrase_speech_s=speech_s, phrase_score=lock, phrase_rms=round(level / 5, 4), phrase_loudest=round(level / 3, 4)))
    for at, (speech_s, lock, rms, loudest) in enumerate(made):
        rows.append(dict(mine, what=tool.RECORDED, at_s=8.0 * at, begins=1000, sound_s=speech_s + 1.5, speech_s=speech_s,
                         score=lock, voiced_s=speech_s, voice_rms=rms, loudest=loudest))
    return rows


def test_the_table_has_a_part_for_the_room_and_holds_what_was_said_to_her_against_it(tool, tmp_path):
    """The number the evening of 17 December lacked: how loud and how like his voice the room is when
    it is not speaking to her, with a friend's voice in it and with his own."""
    said = loud(tries(("h", "w", "1", 0.7, 0.45, 0.58), ("h", "w", "2", 0.7, 0.38, 0.83), ("o", "w", "2", 0.7, 0.02, 0.76)),
                phrase_rms=0.05, phrase_loudest=0.12) \
        + loud(tries(("h", "l", "2", 3.0, 0.62), ("o", "k", "2", 2.0, 0.11)), voice_rms=0.03, loudest=0.098, voiced_s=2.8)
    his = room_rows(tool, "h", near=[(0.31, 0, 0.09, 0.8, 0.35), (0.62, 1, 0.12, 0.9, 0.20), (0.22, 0, 0.05, 0.2, None)],
                    made=[(4.0, 0.61, 0.012, 0.041), (1.5, 0.52, 0.02, 0.07), (0.3, None, 0.006, 0.02)])
    others = room_rows(tool, "o", n=91, made=[(5.0, 0.08, 0.015, 0.05)])
    rows = said + his + others
    table = "\n".join(tool.table(rows))
    assert table.startswith("5 tries: 1 of his at arm's length, 2 of his across the room, 2 of the other's across the room; "
                            "and 2 pieces of the room's own talk, 120 s")
    assert "What the room scores with nobody saying the phrase is in the room's part, below." in table
    assert "0.31" not in table[:table.index("THE ROOM, WITH NOBODY SPEAKING TO HER")], \
        "nothing of the room is among what was said to her"
    room = table[table.index("THE ROOM, WITH NOBODY SPEAKING TO HER: 2 pieces, 120 s"):table.index("HOW LOUD IT REACHED HER")]
    assert "her owner talking, across the room: 60 s, a voice in it for 30 s   the voice's rms 0.020 / 0.020 / 0.020   " \
           "loudest frame 0.070 / 0.070 / 0.070   the rest at rms 0.0020 / 0.0020 / 0.0020" in room
    assert "her owner talking, across the room: went off 1 x, came near 2 x more   score 0.22 / 0.31 / 0.62   " \
           "level 0.05 / 0.09 / 0.12" in room
    assert "the lock: n 2   0.20 / 0.35 / 0.35, 1 of them his by what a phrase needs now; too little speech to tell by: 1" in room
    assert "went off 15 s in: score 0.62, level 0.12; the lock 0.20 of 0.9 s of speech: not his, and where only his voice " \
           "wakes her nothing comes of it" in room
    assert "the other person talking, across the room: it did not come near" in room
    assert "her owner talking, across the room   n  3   the lock 0.52 / 0.61 / 0.61   the voice's rms 0.006 / 0.012 / 0.020   " \
           "loudest frame 0.020 / 0.041 / 0.070" in room
    assert "as a reply 2 of 3 are his by its number; at her lock's page 0 of 3 are a knock (a voice for under 0.2 s), 2 under 0.06 " \
           "at the loudest (nobody speaking to her), and 1 would open her" in room, \
        "his own talk across the room: it is his voice, and not said to her"
    assert "the other person talking, across the room   n  1   the lock 0.08 / 0.08 / 0.08" in room
    assert "as a reply 0 of 1 are his by its number; at her lock's page 0 of 1 are a knock (a voice for under 0.2 s), 1 under 0.06" in room
    how = table[table.index("HOW LOUD IT REACHED HER"):]
    assert "her owner talking, across the room: where the wake word came near or went off   n  3   level 0.05 / 0.09 / 0.12" in how
    assert "the other person talking, across the room: what the listener would have recorded   n  1   the voice's rms 0.015" in how
    assert "-> the wake word's level, the phrase said to her against the room where it came near: 0.435 parts them: the room's " \
           "highest is 0.120 (her owner talking, across the room), the lowest said to her 0.750 (his across the room)" in how
    assert "-> a recording's loudest frame, what was said to her against what the room would have had recorded: 0.084 parts " \
           "them: the room's highest is 0.070 (her owner talking, across the room), the lowest said to her 0.098 " \
           "(his across the room)" in how
    louder = "\n".join(tool.table(said + room_rows(tool, "b", made=[(4.0, 0.3, 0.05, 0.2), (2.0, 0.1, 0.01, 0.03)])))
    assert "no number parts them: 2 of 2 said to her are no louder than the room's loudest (0.200, both talking, across the room), " \
           "and 1 of 2 of the room's as loud as the faintest said to her (0.098, his across the room)" in louder
    word = loud(tries(("o", "n", "1", 0.4, 0.02)), voice_rms=None, loudest=0.001, voiced_s=0.0)
    with_a_word = "\n".join(tool.table(said + word + his + others
                                       + room_rows(tool, "b", n=92, made=[(0.5, 0.2, None, 0.3)])[:1]
                                       + [dict(room_rows(tool, "b", n=92, made=[(0.5, 0.2, None, 0.3)])[1], voiced_s=0.1)]))
    assert "0.084 parts them: the room's highest is 0.070" in with_a_word, \
        "a word said back to her is over when its recording begins, and a knock is a knock however loud: neither is in the number"
    assert "(not among those: 1 said to her and 1 of the room's in which a voice was heard for under 0.2 s after the recording began." \
        in with_a_word
    assert "at her lock's page 1 of 1 are a knock (a voice for under 0.2 s), 0 under 0.06" in with_a_word
    path = tool.write(rows, tmp_path, "20261217-220000")
    with path.open() as file:
        written = list(csv.DictReader(file))
    assert [line["what"] for line in written[5:]] == ["r", "rw", "rw", "rw", "rr", "rr", "rr", "r", "rr"]
    assert max(len(value) for line in written for value in line.values()) < 12
    assert tool.table(tool.read([path])) == tool.table(rows), "the table of a session's file on any machine"
    alone = "\n".join(tool.table(his))
    assert alone.startswith("0 tries: ; and 1 pieces of the room's own talk, 60 s") and "THE ROOM, WITH NOBODY SPEAKING TO HER" in alone


def test_kept_sound_is_gone_through_again_with_how_loud_it_was_whether_the_session_said_so_or_not(tool, tmp_path):
    """A session made before the tool said how loud a try was, and the tries measure_on_board.py kept
    before there was a session: the sound is there, and the detector is run over it again."""
    for name in ("20261215-230132_07_hl1_mic2.wav", "20261215-230132_15_hw1_mic1.wav", "20261215-230132_31_mw2_mic2.wav",
                 "20261217-220000_058_hr2_mic2.wav", "20261217-220000_060_br2.wav", "20261217-220000_003_hq2_mic2.wav",
                 "v70_Daniel.wav", "20261217-220000_004_xq2_mic2.wav", "scores_mic2.csv"):
        (tmp_path / name).write_bytes(b"")
    rows, others = tool.kept_tries(tmp_path)
    assert [(int(row["n"]), row["who"], row["what"], row["range"], row["mic_gain"]) for row in rows] == \
        [(7, "h", "l", "1", 2.0), (15, "h", "w", "1", 1.0), (31, "m", "w", "2", 2.0), (3, "h", "q", "2", 2.0),
         (58, "h", "r", "2", 2.0), (60, "b", "r", "2", None)]
    assert others == 2 and all(row["begins"] is None and row["_file"].parent == tmp_path for row in rows)
    assert "A LOUDSPEAKER" == tool.WHO["m"] and "m" not in "".join(who for who, _ in tool.PLANS["full"]), \
        "a loudspeaker's tries are the measuring tool's: read, and never asked for"
    detector = Detector()
    voice = np.concatenate([quiet(1.5), sound(2.0, 0.3), quiet(1.0)])
    assert tool.detected(detector, voice) == detector_said(voice) and detector.forgot == 2
    source = TOOL.read_text()
    again = source[source.index("def _again(options)"):source.index("def main()")]
    assert "said = detected(detector, voice)" in again and "begins_in(said)" in again and "kept_tries(options.again)" in again
    assert "the_room(voice, given[:, 0], said, _wake_run(wake, voice, wake_needs)" in again
    assert 'if was["what"] not in (NEAR, RECORDED)' in again, "what a piece held is made anew from its sound"
    assert "wave.open(str(found[-1]), \"rb\")" in again and "writeframes" not in again and "write(" not in again, \
        "kept sound is read, and nothing is written"


def test_which_line_was_asked_for_is_kept_as_its_number_and_the_gains_are_held_side_by_side(tool, tmp_path):
    """27 December: the session is to gather what sets the microphone's gain for Whisper as well."""
    steps = [step for step in tool.plan("short", also_at_mic_gain=1.0, room_s=0) if step["what"] == "t"]
    rows = Session(tool, steps).rows
    assert [row["line"] for row in rows] == list(range(5)) * 4
    for row in rows:
        row["mic_gain"] = row["_step"]["mic_gain"] or 2.0
    table = "\n".join(tool.table(tool.read([tool.write(rows, tmp_path, "x")])))
    part = table[table.index("THE MICROPHONE'S OWN GAIN"):]
    assert part.count("gain   2") == 2 and part.count("gain   1") == 2


def test_a_questions_own_share_at_full_scale_and_the_channel_before_the_gain(tool):
    voice = np.concatenate([quiet(1.0), sound(0.8), sound(1.5, 1.0), quiet(1.0)])
    wake = [0.0] * (len(voice) // STEP)
    wake[int(1.8 * RATE) // STEP] = 0.9
    row = found(tool, voice, "q", wake=wake, begins=RATE)
    assert row["mic_rail_pct"] < row["rec_rail_pct"] and row["rec_peak"] == 1.0, "the phrase's, and the question's"
    given = np.stack([as_given(voice), np.full(len(voice), 1000, np.int16)], axis=1)
    assert tool.before_the_gain(given, RATE)["before_rail_pct"] == 0.0
    assert tool.before_the_gain(given[:, :1]) == {}
