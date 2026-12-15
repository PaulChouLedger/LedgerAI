"""A test that times a sound, on a machine that holds its timers back (tests/conftest.py).

Run for real: pytest, in a folder of its own with that conftest.py, on four
small tests, once with a short sleep taking what it should and once with it
taking five times as long.
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]

TESTS = '''
import os
import pytest
import conftest

conftest.a_short_sleep_takes = lambda sleeps: float(os.environ["A_SHORT_SLEEP_TAKES"])


@pytest.mark.times_a_sound
def test_timed_and_wrong():
    assert 0.4 < 0.3


@pytest.mark.times_a_sound
def test_timed_and_right():
    pass


def test_not_timed_and_wrong():
    assert 0.4 < 0.3


@pytest.mark.times_a_sound
@pytest.mark.parametrize("pieces", [1])
def test_timed_with_values_and_wrong(pieces):
    assert 0.4 < 0.3
'''


def outcomes(tmp_path, a_short_sleep_takes: float) -> tuple[dict, str]:
    shutil.copy(REPO / "tests" / "conftest.py", tmp_path / "conftest.py")
    (tmp_path / "test_sounds.py").write_text(TESTS)
    (tmp_path / "pytest.ini").write_text("[pytest]\n")
    ran = subprocess.run([sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "-rs", "-v", "--strict-markers",
                          "test_sounds.py"], cwd=tmp_path, capture_output=True, text=True,
                         env={**os.environ, "A_SHORT_SLEEP_TAKES": str(a_short_sleep_takes)})
    said = ran.stdout + ran.stderr
    found = {}
    for line in said.splitlines():
        if line.startswith("test_sounds.py::"):
            name, outcome = line.split()[0].split("::")[1], line.split()[1]
            found[name] = outcome
    return found, said


def test_where_timers_are_kept_a_timed_test_that_fails_has_failed(tmp_path):
    found, said = outcomes(tmp_path, 0.012)
    assert found == {"test_timed_and_wrong": "FAILED", "test_timed_and_right": "PASSED",
                     "test_not_timed_and_wrong": "FAILED", "test_timed_with_values_and_wrong[1]": "FAILED"}, said


def test_where_timers_are_held_back_it_is_skipped_and_the_reason_says_what_a_sleep_took(tmp_path):
    found, said = outcomes(tmp_path, 0.05)
    assert found == {"test_timed_and_wrong": "SKIPPED", "test_timed_and_right": "PASSED",
                     "test_not_timed_and_wrong": "FAILED", "test_timed_with_values_and_wrong[1]": "SKIPPED"}, said
    assert said.count("time.sleep(0.01) took 0.050 s") == 2, said
    assert "1 failed, 1 passed, 2 skipped" in said


def test_the_timers_count_as_held_back_when_they_were_while_the_test_ran(tmp_path):
    """They are held back for a second or two and then not: what counts is the worst
    seven sleeps in a row while the test ran, not how a sleep goes once it has failed."""
    shutil.copy(REPO / "tests" / "conftest.py", tmp_path / "timers.py")
    sys.path.insert(0, str(tmp_path))
    try:
        import timers
    finally:
        sys.path.pop(0)
    quick, late = [0.012] * 30, [0.05] * 7
    assert timers.a_short_sleep_takes(quick + late + quick) == pytest.approx(0.05)
    assert timers.a_short_sleep_takes(quick + [0.2] + quick) == pytest.approx(0.012), "one late sleep is not held back"
    assert timers.a_short_sleep_takes(quick + [0.05, 0.012] * 4 + quick) == pytest.approx(0.05)
    # A test that was over before seven sleeps were noted: the sleeps are taken now.
    assert 0.01 <= timers.a_short_sleep_takes([0.3, 0.3]) < 0.3


def test_short_sleeps_are_noted_beside_a_timed_test_and_not_beside_another(tmp_path):
    shutil.copy(REPO / "tests" / "conftest.py", tmp_path / "conftest.py")
    (tmp_path / "pytest.ini").write_text("[pytest]\n")
    (tmp_path / "test_noted.py").write_text('''
import threading, time
import pytest
import conftest


def beside():
    return [thread for thread in threading.enumerate() if thread.name == "short-sleeps"]


@pytest.mark.times_a_sound
def test_timed(request):
    time.sleep(0.2)
    assert len(beside()) == 1 and len(request.node.stash[conftest.SLEEPS]) >= 3


def test_not_timed(request):
    assert beside() == [] and conftest.SLEEPS not in request.node.stash
''')
    ran = subprocess.run([sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "-q", "test_noted.py"],
                         cwd=tmp_path, capture_output=True, text=True)
    assert "2 passed" in ran.stdout, ran.stdout + ran.stderr


@pytest.mark.parametrize("path, names", [
    ("tests/aura/test_speaker.py", [
        "test_the_next_sentence_is_made_while_the_one_before_is_played",
        "test_a_sentence_begins_to_sound_while_the_rest_of_it_is_still_being_made",
        "test_a_sentence_whose_sound_comes_in_lumps_is_played_without_a_break",
        "test_a_voice_that_keeps_ahead_of_the_loudspeaker_is_not_said_to_fall_behind",
        "test_a_speaker_that_is_held_up_while_it_gives_aplay_the_sound_says_so_in_the_log",
        "test_the_log_has_what_is_needed_to_time_a_sentence",
        "test_the_screen_is_told_how_loud_the_sound_is_as_it_plays",
        "test_the_screen_is_told_each_sentence_as_its_sound_begins_and_as_it_is_written"]),
    ("tests/aura/test_voice.py", [
        "test_each_piece_is_given_on_when_it_is_made_not_when_all_are"]),
    ("tests/simulate/test_simulation.py", [
        "test_the_apps_microphone_code_hears_what_is_said_in_the_room",
        "test_audio_arrives_at_the_speed_it_happens",
        "test_a_wav_file_takes_as_long_as_playing_it_and_is_kept",
        "test_speech_takes_as_long_as_it_lasts_however_it_arrives",
        "test_a_silence_between_two_sounds_is_as_long_as_the_wait_for_the_second",
        "test_speech_begins_when_the_player_has_been_given_as_much_as_its_buffer_holds"]),
])
def test_the_tests_seen_to_fail_with_held_back_timers_are_the_ones_marked(path, names):
    source = (REPO / path).read_text()
    marked = []
    lines = source.splitlines()
    for number, line in enumerate(lines):
        if line.startswith("def test_"):
            above = []
            while number > 0 and lines[number - 1].startswith("@"):
                number -= 1
                above.append(lines[number])
            if "@pytest.mark.times_a_sound" in above:
                marked.append(line[4:line.index("(")])
    assert marked == names
