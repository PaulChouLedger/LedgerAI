"""Tests for the simulation in tools/simulate/.

The simulation runs the app's voice pipeline with real models, which these
tests do not have. What they run for real is the simulation's own parts:

- the stand-in microphone (room.py), read through the app's own microphone
  code (aura/speech/alsa_mic.py);
- the stand-in loudspeaker (bin/aplay), run as the app's speaker runs it;
- the user's audio (user.py), with a tone in place of the `say` voice;
- the report (simulate.py), from a made-up record of one question, and every
  kind of check a scenario can ask for;
- setup.sh, against a stand-in `python3.10` and `curl`.

And they read the app's source to check that everything the simulation
replaces or listens to in the app is still there under that name.

Run:  .venv/bin/python -m pytest tests/simulate -q

Limit: none of this shows that the simulation runs end to end. Only running
it does (tools/simulate/setup.sh, then simulate.py tools/simulate/example).
"""

import ast
import hashlib
import importlib
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import textwrap
import threading
import time
import types
import wave
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[2]
SIMULATE = REPO / "tools" / "simulate"
APLAY = SIMULATE / "bin" / "aplay"
AMIXER = SIMULATE / "bin" / "amixer"
SETUP = SIMULATE / "setup.sh"
INSTALL_SCRIPT = REPO / "setup" / "install_board.sh"


@pytest.fixture
def sim(monkeypatch):
    """The simulation's modules and the app's microphone module, freshly imported."""
    monkeypatch.syspath_prepend(str(SIMULATE))
    monkeypatch.syspath_prepend(str(REPO / "aura"))
    for name in ("room", "user", "simulate", "alsaaudio", "speech.alsa_mic"):
        monkeypatch.delitem(sys.modules, name, raising=False)

    class Sim:
        room = importlib.import_module("room")
        user = importlib.import_module("user")
        simulate = importlib.import_module("simulate")

        def microphone(self, room):
            """The app's microphone, opened on `room` the way the listener opens it."""
            self.room.install(room)
            monkeypatch.setitem(sys.modules, "alsaaudio", sys.modules["alsaaudio"])   # removed after the test
            from speech.alsa_mic import AlsaMic
            return AlsaMic(device="simulated", rate=16000, period_size=512)

    return Sim()


def tone(seconds: float, level: float = 0.3, rate: int = 16000) -> np.ndarray:
    return (level * np.sin(2 * np.pi * 440 * np.arange(int(seconds * rate)) / rate)).astype(np.float32)


# --- The microphone -----------------------------------------------------------

@pytest.mark.times_a_sound
def test_the_apps_microphone_code_hears_what_is_said_in_the_room(sim):
    room = sim.room.Room()
    mic = sim.microphone(room)
    opened = time.time()
    time.sleep(0.05)
    said = tone(0.2)
    said_at = room.say(said)
    frames = [mic.read(512)[0] for _ in range(12)]        # 0.38 s
    heard = np.concatenate(frames).astype(np.float32) / 32768.0

    assert heard.shape == (12 * 512, 2)
    loud = np.flatnonzero(np.abs(heard[:, 0]) > 0.05)
    assert 0.19 * 16000 < loud[-1] - loud[0] < 0.2 * 16000, "the tone is heard once, whole"
    start = loud[0] - 1                                   # the tone's first sample is 0
    for channel in (0, 1):
        assert np.abs(heard[start:start + len(said), channel] - said).max() < 0.01, "only room noise is added"
    assert np.abs(heard[:start, 0]).max() < 0.01 and np.abs(heard[start + len(said):, 0]).max() < 0.01
    assert said_at - opened == pytest.approx(start / 16000, abs=0.005), \
        "say() returns the time the sound reaches the microphone"


@pytest.mark.times_a_sound
def test_audio_arrives_at_the_speed_it_happens(sim):
    mic = sim.microphone(sim.room.Room())
    began = time.time()
    for _ in range(10):
        _, overflowed = mic.read(512)
        assert not overflowed
    assert 0.25 < time.time() - began < 0.45, "ten periods of 32 ms"


def test_audio_the_app_reads_late_is_still_heard(sim, capsys):
    """The app asks the card to keep a second of unread audio, and the stand-in does."""
    room = sim.room.Room()
    mic = sim.microphone(room)
    assert "keeps 0.99 s of unread audio" in capsys.readouterr().out      # 31 periods of 512
    mic.read(512)
    room.say(tone(0.1))
    time.sleep(0.4)                                       # the app is busy
    frames = [mic.read(512) for _ in range(16)]           # 0.51 s
    assert not any(overflowed for _, overflowed in frames)
    heard = np.concatenate([data for data, _ in frames])[:, 0]
    loud = np.flatnonzero(np.abs(heard) > 0.05 * 32768)
    assert 0.09 * 16000 < loud[-1] - loud[0] < 0.1 * 16000, "the tone said while the app was busy is heard whole"


def test_audio_the_app_did_not_read_in_time_is_lost_as_on_the_real_card(sim):
    room = sim.room.Room()
    mic = sim.microphone(room)
    mic.read(512)
    room.say(tone(0.1))
    time.sleep(1.3)                                       # the app is busy for longer than the card keeps
    data, overflowed = mic.read(512)
    assert overflowed, "the app's microphone code is told audio was lost"
    later = np.concatenate([data] + [mic.read(512)[0] for _ in range(5)])
    assert np.abs(later).max() < 0.01 * 32768, "the tone said while the app was busy is gone"


def test_a_card_opened_without_asking_keeps_four_periods_like_alsa(sim):
    room = sim.room
    settings = dict(type=room.PCM_CAPTURE, mode=room.PCM_NORMAL, device="x", channels=2, rate=16000,
                    format=room.PCM_FORMAT_S16_LE, periodsize=512)
    assert room.PCM(room.Room(), **settings).info() == {"buffer_size": 4 * 512}
    assert room.PCM(room.Room(), **settings, periods=31).info() == {"buffer_size": 31 * 512}
    card = room.PCM(room.Room(), **settings)
    time.sleep(0.2)
    assert card.read() == (room.OVERRUN, b"")


def test_a_quiet_room_is_not_digital_silence(sim):
    data, _ = sim.microphone(sim.room.Room()).read(512)
    level = np.sqrt(np.mean((data[:, 0] / 32768.0) ** 2))
    assert 0.0002 < level < 0.002


def test_the_stand_in_is_only_the_microphone_the_app_uses(sim):
    room = sim.room
    settings = dict(type=room.PCM_CAPTURE, mode=room.PCM_NORMAL, device="x", channels=2, rate=16000,
                    format=room.PCM_FORMAT_S16_LE, periodsize=512)
    room.PCM(room.Room(), **settings)
    for change in ({"channels": 1}, {"rate": 48000}, {"type": "playback"}):
        with pytest.raises(ValueError):
            room.PCM(room.Room(), **{**settings, **change})
    with pytest.raises(ValueError):
        room.Room().say(np.zeros((100, 3), np.float32))


# --- The loudspeaker ----------------------------------------------------------

def played(folder: Path) -> list[tuple[dict, bytes]]:
    return [(json.loads(about.read_text()), about.with_suffix(".pcm").read_bytes())
            for about in sorted(folder.glob("*.json"))]


def aplay(folder: Path, *arguments: str, **kwargs) -> subprocess.Popen:
    return subprocess.Popen([str(APLAY), *arguments], env={**os.environ, "AURA_SIM_PLAYED": str(folder)},
                            stderr=subprocess.PIPE, **kwargs)


@pytest.mark.times_a_sound
def test_a_wav_file_takes_as_long_as_playing_it_and_is_kept(tmp_path):
    samples = (tone(0.3, rate=22050) * 32767).astype(np.int16).tobytes()
    clip = tmp_path / "breath.wav"
    with wave.open(str(clip), "wb") as file:
        file.setnchannels(1), file.setsampwidth(2), file.setframerate(22050)
        file.writeframes(samples)

    began = time.time()
    assert aplay(tmp_path, "-D", "plughw:CARD=UACDemoV10,DEV=0", str(clip)).wait() == 0
    took = time.time() - began

    [(about, pcm)] = played(tmp_path)
    assert pcm == samples
    assert about["file"] == str(clip) and (about["rate"], about["channels"], about["width"]) == (22050, 1, 2)
    assert 0.3 <= took < 1.0
    assert began <= about["started"] < began + took - 0.25


def test_the_silence_that_keeps_the_loudspeaker_awake_goes_on_until_it_is_ended_and_is_not_kept(tmp_path):
    """The app plays silence to the loudspeaker for as long as it runs (speech/loudspeaker.py)."""
    silence = aplay(tmp_path, "-q", "-D", "plug:SLAVE='dmix:CARD=UACDemoV10,DEV=0'", "-f", "S16_LE", "-r", "48000", "-c", "2", "/dev/zero")
    time.sleep(0.5)
    assert silence.poll() is None, silence.stderr.read().decode()
    silence.terminate()
    silence.wait(timeout=5)
    assert played(tmp_path) == []


@pytest.mark.times_a_sound
@pytest.mark.parametrize("pieces", [1, 40])
def test_speech_takes_as_long_as_it_lasts_however_it_arrives(tmp_path, pieces):
    """Three seconds used to take four: every piece began a few milliseconds late."""
    samples = (tone(2.0, rate=22050) * 32767).astype(np.int16).tobytes()
    process = aplay(tmp_path, "-D", "dev", "-f", "S16_LE", "-r", "22050", "-c", "1", stdin=subprocess.PIPE)
    began = time.time()
    for at in range(0, len(samples), len(samples) // pieces):
        process.stdin.write(samples[at:at + len(samples) // pieces])
        process.stdin.flush()
    process.stdin.close()
    assert process.wait() == 0
    assert 2.0 <= time.time() - began < 2.15
    [(about, pcm)] = played(tmp_path)
    assert pcm == samples


@pytest.mark.times_a_sound
def test_a_silence_between_two_sounds_is_as_long_as_the_wait_for_the_second(tmp_path):
    samples = (tone(0.5, rate=22050) * 32767).astype(np.int16).tobytes()
    process = aplay(tmp_path, "-D", "dev", "-f", "S16_LE", "-r", "22050", "-c", "1", stdin=subprocess.PIPE)
    began = time.time()
    process.stdin.write(samples)
    process.stdin.flush()
    time.sleep(1.0)                                       # the first sound ended half a second ago
    second = time.time()                                  # (a busy machine sleeps longer than it is asked to)
    process.stdin.write(samples)
    process.stdin.close()
    assert process.wait() == 0
    assert second - began >= 1.0
    assert 0.5 <= time.time() - second < 0.65, "the second sound begins when it arrives, and lasts as long as it is"


def test_the_loudspeaker_notes_when_a_sound_had_been_played_out(sim, tmp_path):
    """A reply is said so long after Aura's last sound, and that sound ends later than its start and its
    length say when its samples come slower than they are played: on a busy Mac a sentence of 2.4 s took
    3.4 s, and replies meant for half a second after it were said into its end."""
    samples = (tone(0.4, rate=22050) * 32767).astype(np.int16).tobytes()
    process = aplay(tmp_path, "-D", "dev", "-f", "S16_LE", "-r", "22050", "-c", "1", stdin=subprocess.PIPE)
    process.stdin.write(samples[:len(samples) // 2])
    process.stdin.flush()
    time.sleep(0.8)                                       # the voice is slow over the second half
    second = time.time()
    process.stdin.write(samples[len(samples) // 2:])
    process.stdin.close()
    assert process.wait() == 0
    [(about, pcm)] = played(tmp_path)
    assert pcm == samples
    assert about["started"] + 0.4 < second + 0.2 <= about["ended"] <= time.time()
    assert sim.simulate.her_last_sound_ended(tmp_path) == about["ended"]

    # One that is stopped (the app kills the player to stop her) ended where it had got to
    process = aplay(tmp_path, "-D", "dev", "-f", "S16_LE", "-r", "22050", "-c", "1", stdin=subprocess.PIPE)
    process.stdin.write(samples * 5)
    process.stdin.flush()
    began = time.time()
    while len(played(tmp_path)) < 2 and time.time() - began < 10:      # until it has begun to sound
        time.sleep(0.05)
    process.terminate()
    process.wait(timeout=5)
    [stopped] = [about for about, pcm in played(tmp_path) if "ended" not in about]
    assert stopped["started"] < sim.simulate.her_last_sound_ended(tmp_path) <= time.time() + 0.2


def test_a_clock_that_is_put_back_while_a_sound_is_played_changes_neither_how_long_it_takes_nor_when_it_is_over(tmp_path):
    """The test above failed once in the container: the end the loudspeaker
    had noted was 0.003 s after the clock the test read once that program
    had exited. Docker sets the container's clock every half minute, by
    some milliseconds either way, and the loudspeaker counted the sound by
    that clock: put back while the sound's last tenth of a second was
    played, it left the end where the sound had been due before.

    The loudspeaker's clock here is put back two seconds, 0.35 s after it
    was first read (which is as the sound begins), by itself: the test
    times nothing, so a machine that stands still for a moment does not
    fail it (with the clock put back by the test, a quarter of a second
    after the sound was seen to begin, one run in sixty in the container
    took 0.8 s over the 0.4 s)."""
    clock = tmp_path / "clock"
    clock.mkdir()
    (clock / "sitecustomize.py").write_text(textwrap.dedent("""
        import time
        _time, _first_read = time.time, []
        def _put_back() -> float:
            _first_read[:] = _first_read or [time.monotonic()]
            return _time() - (2.0 if time.monotonic() - _first_read[0] > 0.35 else 0.0)
        time.time = _put_back
    """))
    samples = (tone(0.4, rate=22050) * 32767).astype(np.int16).tobytes()
    (tmp_path / "played").mkdir()
    process = subprocess.Popen([str(APLAY), "-D", "dev", "-f", "S16_LE", "-r", "22050", "-c", "1"], stdin=subprocess.PIPE,
                               env={**os.environ, "AURA_SIM_PLAYED": str(tmp_path / "played"), "PYTHONPATH": str(clock)})
    process.stdin.write(samples)
    process.stdin.close()
    assert process.wait() == 0
    its_clock = time.time() - 2.0
    [(about, pcm)] = played(tmp_path / "played")
    assert pcm == samples
    assert about["ended"] <= its_clock, "its end is not after the clock that whoever reads the note has"
    assert about["ended"] < about["started"], \
        "by that clock it was over before it began: it took the 0.4 s it lasts, and did not wait for the clock to come round"


def test_speech_piped_in_is_kept_with_the_time_its_first_sound_arrived(tmp_path):
    samples = (tone(0.2, rate=22050) * 32767).astype(np.int16).tobytes()
    process = aplay(tmp_path, "-D", "dev", "-f", "S16_LE", "-r", "22050", "-c", "1", stdin=subprocess.PIPE)
    time.sleep(0.3)                                       # the app is still making the first clause
    sent = time.time()
    process.stdin.write(samples[:4000])
    process.stdin.flush()
    process.stdin.write(samples[4000:])
    process.stdin.close()
    assert process.wait() == 0

    [(about, pcm)] = played(tmp_path)
    assert pcm == samples
    assert about["file"] is None and about["rate"] == 22050
    assert sent <= about["started"] < sent + 0.1, "the sound starts when its first samples arrive"
    assert time.time() - sent >= 0.2


@pytest.mark.times_a_sound
def test_speech_begins_when_the_player_has_been_given_as_much_as_its_buffer_holds(tmp_path):
    """aplay does not play the first samples it is given: it waits until its
    buffer is full. Speech that is made while it is played begins that much later."""
    samples = (tone(1.0, rate=24000) * 32767).astype(np.int16).tobytes()
    process = aplay(tmp_path, "-D", "dev", "-f", "S16_LE", "-r", "24000", "-c", "1", "--buffer-size", "4096",
                    stdin=subprocess.PIPE)
    process.stdin.write(samples[:4000])                   # 2000 samples: under the 4096 of the buffer
    process.stdin.flush()
    time.sleep(0.4)
    assert played(tmp_path) == [], "nothing has sounded yet"
    filled = time.time()
    process.stdin.write(samples[4000:])
    process.stdin.close()
    assert process.wait() == 0
    [(about, pcm)] = played(tmp_path)
    assert pcm == samples
    assert filled <= about["started"] < filled + 0.1
    assert 1.0 <= time.time() - filled < 1.2, "from then on it takes as long as the sound lasts"


def test_a_sound_shorter_than_the_players_buffer_is_played_when_it_ends(tmp_path):
    samples = (tone(0.1, rate=24000) * 32767).astype(np.int16).tobytes()
    process = aplay(tmp_path, "-D", "dev", "-f", "S16_LE", "-r", "24000", "-c", "1", "--buffer-size", "4096",
                    stdin=subprocess.PIPE)
    process.stdin.write(samples)
    process.stdin.flush()
    time.sleep(0.3)
    assert played(tmp_path) == []
    process.stdin.close()
    assert process.wait() == 0
    [(about, pcm)] = played(tmp_path)
    assert pcm == samples


def test_speech_cut_off_by_killing_the_player_keeps_what_was_played(tmp_path):
    samples = (tone(1.2, rate=22050) * 32767).astype(np.int16).tobytes()    # fits in the pipe, so the write returns at once
    process = aplay(tmp_path, "-D", "dev", "-f", "S16_LE", "-r", "22050", "-c", "1", stdin=subprocess.PIPE)
    process.stdin.write(samples)
    process.stdin.flush()
    time.sleep(0.5)
    process.kill()                                        # what the app's speaker does on an interruption
    process.wait()

    [(about, pcm)] = played(tmp_path)
    assert 0.2 * 44100 < len(pcm) < 0.8 * 44100, "about the half second that was played"
    assert samples.startswith(pcm)


def test_an_option_the_stand_in_does_not_know_is_an_error(tmp_path):
    process = aplay(tmp_path, "--quiet", "x.wav")
    assert process.wait() != 0 and b"--quiet" in process.stderr.read()
    assert played(tmp_path) == []


def test_the_apps_speaker_runs_aplay_only_with_options_the_stand_in_knows():
    known = set(re.search(r"OPTIONS_WITH_VALUE = \((.*)\)", APLAY.read_text()).group(1).replace('"', "").split(", "))
    commands = [node for node in ast.walk(ast.parse((REPO / "aura" / "speech" / "speaker.py").read_text()))
                if isinstance(node, ast.List) and node.elts
                and isinstance(node.elts[0], ast.Constant) and node.elts[0].value == "aplay"]
    assert len(commands) == 1, "every sound is piped to it, a recording too: the volume is in the samples"
    used = {element.value for command in commands for element in command.elts
            if isinstance(element, ast.Constant) and str(element.value).startswith("-")}
    assert used and used <= known


def test_the_volume_stand_in_takes_the_apps_command_and_no_other(tmp_path):
    kept = {**os.environ, "AURA_SIM_PLAYED": str(tmp_path)}
    assert subprocess.run([str(AMIXER), "-D", "hw:CARD=UACDemoV10", "sset", "PCM", "76%"], env=kept).returncode == 0
    assert subprocess.run([str(AMIXER), "sset", "Master", "50%"], env=kept).returncode == 0
    for other in (["sget", "PCM"], ["-D", "hw:0", "sset", "PCM"], ["sset", "PCM", "loud"], []):
        result = subprocess.run([str(AMIXER), *other], capture_output=True, text=True, env=kept)
        assert result.returncode != 0 and "not a command the app is known to use" in result.stderr
    assert (tmp_path / "volume.txt").read_text() == "PCM 76%\nMaster 50%\n", "each level it was set to, and no other"


def test_the_volume_stand_in_runs_where_nothing_is_kept(tmp_path):
    nowhere = {name: value for name, value in os.environ.items() if name != "AURA_SIM_PLAYED"}
    assert subprocess.run([str(AMIXER), "sset", "PCM", "50%"], env=nowhere, cwd=tmp_path).returncode == 0
    assert list(tmp_path.iterdir()) == []


def test_the_app_runs_amixer_only_the_way_the_stand_in_knows():
    commands = [node for path in (REPO / "aura").rglob("*.py")
                for node in ast.walk(ast.parse(path.read_text()))
                if isinstance(node, ast.List) and node.elts
                and (isinstance(node.elts[0], ast.Constant) and node.elts[0].value == "amixer"       # by its name
                     or isinstance(node.elts[0], ast.Attribute) and node.elts[0].attr == "_amixer")]   # by its path
    assert len(commands) == 2, "the card's own control: put at its top (speech/volume.py), and the boot's fades (boot/orchestrator.py)"
    for command in commands:
        arguments = [element.value if isinstance(element, ast.Constant)
                     else "40%" if isinstance(element, ast.JoinedStr) else "PCM" for element in command.elts[1:]]
        assert subprocess.run([str(AMIXER), *arguments]).returncode == 0, arguments


# --- The user -------------------------------------------------------------------

def test_a_question_is_the_wake_phrase_a_pause_and_the_question(sim, monkeypatch):
    user = sim.user
    spoken = []
    monkeypatch.setattr(user, "speak", lambda text: spoken.append(text) or tone(1.0 if "Aura" in text else 2.0))
    utterance = user.asking("hey aura", "What day is it?")

    assert spoken == ["Hey Aura.", "What day is it?"]
    assert utterance.wake_ends_s == pytest.approx(user.QUIET_BEFORE_S + 1.0)
    assert utterance.question_starts_s == pytest.approx(utterance.wake_ends_s + user.PAUSE_AFTER_WAKE_S)
    assert utterance.ends_s == pytest.approx(utterance.question_starts_s + 2.0) == len(utterance.sound) / 16000
    quiet = utterance.sound[int(utterance.wake_ends_s * 16000):int(utterance.question_starts_s * 16000)]
    assert len(quiet) and not quiet.any()


def test_words_said_as_written_get_no_wake_phrase_and_a_sound_may_follow(sim, monkeypatch):
    user = sim.user
    spoken = []
    monkeypatch.setattr(user, "speak", lambda text: spoken.append(text) or tone(2.0))
    utterance = user.saying("Hey Aura, what day is it?")
    assert spoken == ["Hey Aura, what day is it?"]
    assert utterance.ends_s == pytest.approx(user.QUIET_BEFORE_S + 2.0) == len(utterance.sound) / 16000
    assert utterance.wake_ends_s is None and utterance.question_starts_s is None

    door = tone(0.5, level=0.6)
    utterance = user.saying("Hey Aura.", then=door)
    assert utterance.ends_s == pytest.approx(user.QUIET_BEFORE_S + 2.0 + user.PAUSE_BEFORE_SOUND_S + 0.5)
    assert np.array_equal(utterance.sound[-len(door):], door), "the sound is heard as it is in its file"
    pause = utterance.sound[int((user.QUIET_BEFORE_S + 2.0) * 16000):-len(door)]
    assert len(pause) == int(user.PAUSE_BEFORE_SOUND_S * 16000) and not pause.any()


def test_each_kind_of_entry_becomes_the_audio_it_describes(sim, monkeypatch, tmp_path):
    simulate, user = sim.simulate, sim.user
    monkeypatch.setattr(user, "speak", lambda text: tone(1.0 if "Aura" in text else 2.0))
    write_wav(tmp_path / "door.wav", tone(0.5))
    write_wav(tmp_path / "kitchen.wav", np.concatenate([tone(1.0), np.zeros(16000, np.float32)]))
    made = lambda question: simulate.heard_by_the_microphone(question, "hey aura", tmp_path)

    assert made({"ask": "What day is it?"}).wake_ends_s == pytest.approx(user.QUIET_BEFORE_S + 1.0)
    assert made({"say": "What day is it?"}).ends_s == pytest.approx(user.QUIET_BEFORE_S + 2.0)
    assert made({"say": "Hey Aura.", "then": "door.wav"}).ends_s == pytest.approx(
        user.QUIET_BEFORE_S + 1.0 + user.PAUSE_BEFORE_SOUND_S + 0.5)
    assert made({"wav": "kitchen.wav"}).ends_s == pytest.approx(1.0, abs=0.01)


def write_wav(path: Path, sound: np.ndarray, rate: int = 16000) -> Path:
    with wave.open(str(path), "wb") as file:
        file.setnchannels(1 if sound.ndim == 1 else sound.shape[1])
        file.setsampwidth(2)
        file.setframerate(rate)
        file.writeframes((sound * 32767).astype(np.int16).tobytes())
    return path


def test_a_recording_is_used_as_it_is_and_ends_at_its_last_sound(sim, tmp_path):
    sound = np.concatenate([np.zeros(8000, np.float32), tone(1.0), np.zeros(16000, np.float32)])
    utterance = sim.user.recorded(write_wav(tmp_path / "mono.wav", sound))
    assert np.abs(utterance.sound - sound).max() < 1e-4
    assert utterance.ends_s == pytest.approx(1.5, abs=0.01)
    assert utterance.wake_ends_s is None and utterance.question_starts_s is None

    both = np.stack([sound, sound * 0.5], axis=1)
    utterance = sim.user.recorded(write_wav(tmp_path / "stereo.wav", both))
    assert utterance.sound.shape == both.shape and np.abs(utterance.sound - both).max() < 1e-4
    sim.room.Room().say(utterance.sound)                  # the room takes the microphone's two channels


def test_a_recording_at_another_sample_rate_is_refused(sim, tmp_path):
    with pytest.raises(ValueError, match="44100"):
        sim.user.recorded(write_wav(tmp_path / "cd.wav", tone(0.5), rate=44100))


# --- The report -------------------------------------------------------------------

SAID_AT = 1000.0


def one_question(sim, **changes):
    """A made-up record of one question, said at SAID_AT, and its measurement.

    The wake phrase ends 1.3 s in, the question runs from 1.6 s to 4.0 s."""
    probes = sim.simulate.Probes()
    probes.wake_scores = [(990.0, 0.9), (1000.9, 0.1), (1001.4, 0.8), (1100.0, 0.95)]
    probes.transcriptions = [(1004.62, 1005.42, ("What day is the rubbish collected?", -0.2, 0.0))]
    from llm.library import Found
    probes.searches = [(1005.5, 1005.6, [Found("household_notes.txt", "Bins", "Rubbish is collected\non Tuesday morning.", 0.6149)])]
    probes.events = [
        (995.0, "llm.sentence", {"text": "From the question before."}),
        (1001.9, "listener.vad", {"active": True}),
        (1004.6, "listener.vad", {"active": False}),
        (1005.43, "audio.captured", {"audio": np.zeros(int(3.2 * 16000), np.float32), "sr": 16000}),
        (1005.44, "transcript.ready", {"text": "What day is the rubbish collected?"}),
        (1005.45, "llm.started", {"text": "What day is the rubbish collected?"}),
        (1006.9, "llm.sentence", {"text": "It is collected on Tuesday.", "style": "warm"}),
        (1007.2, "llm.sentence", {"text": "Bins go out by seven.", "style": ""}),
        (1007.2, "llm.finished", {}),
        (1100.0, "llm.sentence", {"text": "From the question after."}),
    ]
    sounds = [
        {"started": 1005.5, "file": "/a/breath.wav", "seconds": 0.8, "pcm": b"b", "rate": 22050},
        {"started": 1007.1, "file": None, "seconds": 1.5, "pcm": b"one", "rate": 22050},
        {"started": 1008.7, "file": None, "seconds": 2.0, "pcm": b"two", "rate": 22050},
        {"started": 1100.0, "file": None, "seconds": 9.0, "pcm": b"later", "rate": 22050},
    ]
    question = {"ask": "What day is the rubbish collected?", "expect": ["Tuesday"], "source": "household_notes.txt"}
    reply, after_her = changes.pop("reply", None), changes.pop("after_her", None)
    for name, value in changes.items():
        if name in ("events", "wake_scores", "transcriptions", "searches"):
            setattr(probes, name, value(getattr(probes, name)))
        elif name == "question":
            question = value if "ask" in value or "say" in value else {**question, **value}
    utterance = sim.user.Utterance(np.zeros(64000, np.float32), 1.3, 1.6, 4.0)
    return sim.simulate.measure(question, utterance, SAID_AT, 1050.0, probes, sounds, wake_threshold=0.5, reply=reply,
                                after_her=after_her)


# What the app's LLM engine says of a reply (its `timing`), counted from when the reply was asked for.
REPLY = {"search_s": 0.1, "first_token_s": 0.9, "prompt_tokens": 812, "tokens": 17, "written_s": 1.1}


def test_the_wait_for_the_first_sound_is_given_in_the_parts_it_is_made_of(sim):
    """From the question's last word (1004.0): the recording ended 0.6 s later, the transcript was ready
    after 1.44 s, the passages found after 1.6 s, the model's first token after 2.4 s (the engine says:
    0.9 s after the search began), its first sentence after 2.9 s, and her first word sounded after 3.1 s."""
    result = one_question(sim, reply=REPLY)
    assert result["answer"] == {"text": "It is collected on Tuesday. Bins go out by seven.", "first_sentence_s": 2.9,
                                "finished_s": 3.2, "first_token_s": 2.4, "prompt_tokens": 812, "tokens": 17, "written_s": 1.1}
    assert result["wait"] == {"listening": 0.6, "whisper": 0.84, "search": 0.16, "reading": 0.8, "writing": 0.5,
                              "voice": 0.2, "in_all": 3.1}
    assert sum(result["wait"][name] for name, _ in sim.simulate.WAIT) == pytest.approx(result["wait"]["in_all"])
    assert "passages 1.60 s, first token 2.40 s, first sentence 2.90 s, first words 3.10 s" in sim.simulate.describe(1, result)


def test_the_wait_is_not_given_in_parts_when_a_part_was_not_measured(sim):
    assert one_question(sim)["wait"] is None, "the engine did not say when its first token came"
    assert one_question(sim, reply=REPLY, events=lambda events: [])["wait"] is None, "nothing was heard"
    assert one_question(sim, reply=REPLY, searches=lambda found: [])["wait"] is None


def test_the_report_says_where_the_wait_went_over_all_the_questions(sim):
    simulate = sim.simulate
    quick = {"listening": 0.6, "whisper": 0.8, "search": 0.1, "reading": 0.5, "writing": 0.5, "voice": 0.5, "in_all": 3.0}
    slow = {"listening": 0.6, "whisper": 1.0, "search": 0.1, "reading": 1.5, "writing": 1.3, "voice": 0.5, "in_all": 5.0}
    lines = simulate.where_the_wait_went([{"wait": quick}, {"wait": None}, {}, {"wait": slow}, {"wait": quick}])
    assert lines[0] == ("Where the wait went, from the question's last word to the answer's first sound (3 questions; "
                        "the middle one, the longest):")
    assert [" ".join(line.split()) for line in lines[1:]] == [
        "the listener waits for silence 0.60 s 0.60 s 20 %", "Whisper, to the transcript 0.80 s 1.00 s 27 %",
        "the search in the documents 0.10 s 0.10 s 3 %", "the model reads the prompt 0.50 s 1.50 s 17 %",
        "the model writes its first sentence 0.50 s 1.30 s 17 %", "the voice, to its first sound 0.50 s 0.50 s 17 %",
        "in all 3.00 s 5.00 s"]
    assert simulate.where_the_wait_went([{"wait": None}, {}]) == []


# --- The phrase said while an answer is worked out --------------------------------

def with_a_phrase(sim, heard=True):
    """The question above, with "Let me check the rubbish." written 1.9 s after its last word, begun to sound
    at 2.0 s and lasting 2.1 s; the answer's first sentence, written at 2.9 s, sounds when the phrase is over."""
    def events(before):
        phrase = [(1005.9, "llm.filler", {"text": "Let me check the rubbish."})]
        said = [(1006.0, "tts.sentence", {"text": "Let me check the rubbish."})] if heard else []
        return before[:6] + phrase + said + before[6:] + [(1008.1, "tts.sentence", {"text": "It is collected on Tuesday."})]

    result = one_question(sim, reply=REPLY, events=events)
    return result


def test_the_phrase_is_reported_apart_from_the_answer_and_the_wait_is_still_the_answers(sim, monkeypatch):
    simulate = sim.simulate
    measure = simulate.measure

    def with_its_sound(question, utterance, said_at, until, probes, sounds, *more, **named):
        sounds = sounds[:1] + [{"started": 1006.0, "file": None, "seconds": 2.1, "pcm": b"phrase", "rate": 22050},
                               {"started": 1008.1, "file": None, "seconds": 1.5, "pcm": b"one", "rate": 22050},
                               {"started": 1009.7, "file": None, "seconds": 2.0, "pcm": b"two", "rate": 22050}] + sounds[3:]
        return measure(question, utterance, said_at, until, probes, sounds, *more, **named)

    monkeypatch.setattr(simulate, "measure", with_its_sound)
    result = with_a_phrase(sim)
    assert result["phrase"] == {"text": "Let me check the rubbish.", "written_s": 1.9, "first_sound_s": 2.0,
                                "length_s": 2.1, "ended_s": 4.1}
    assert result["answer"]["text"] == "It is collected on Tuesday. Bins go out by seven.", "the phrase is no part of it"
    assert result["speech"]["first_words_s"] == 4.1 and result["speech"]["length_s"] == 3.5
    assert result["speech"]["between_sentences_s"] == [0.1], "the answer's own sentences"
    assert result["wait"]["in_all"] == 4.1 and result["wait"]["voice"] == 1.2, "the answer waited for the phrase's end"
    assert len(result["_spoken"]) == 3, "the sound that is kept has the phrase in it"
    text = simulate.describe(1, result)
    assert ('   phrase      "Let me check the rubbish.", written 1.90 s after the question ended, heard from 2.00 s to '
            "4.10 s; the answer's first sentence was written at 2.90 s and heard from 4.10 s") in text
    assert simulate.failed([result]) == []
    lines = simulate.where_the_wait_went([result, one_question(sim, reply=REPLY)])
    assert lines[-1] == ("  For 1 of the 2 that were given passages a phrase was said meanwhile: her first sound came "
                         "2.00 s after the question's last word (the longest 2.00 s), and the answer's 4.10 s.")
    # ... and a phrase for an answer given none (the conversation so far) is counted apart
    lines = simulate.where_the_wait_went([result, dict(result, passages={**result["passages"], "found": []})])
    assert lines[-2].startswith("  For 1 of the 1 that were given passages a phrase was said meanwhile")
    assert lines[-1].startswith("  For 1 of the 1 that were given none (the conversation so far, or a look for Memory) "
                                "a phrase was said meanwhile")


def test_a_question_with_no_phrase_is_reported_as_it_was(sim):
    result = one_question(sim, reply=REPLY)
    assert result["phrase"] is None and "   phrase " not in sim.simulate.describe(1, result)
    assert not [line for line in sim.simulate.where_the_wait_went([result]) if "phrase" in line]


def test_a_plain_phrase_said_in_place_of_the_small_models_says_which_it_stands_for(sim):
    result = with_a_phrase(sim)
    result["phrase"].update(text="Let me look into that.", in_place_of="Let me check the bins.", why="words of its own: bins")
    assert ('   phrase      "Let me look into that." (in place of "Let me check the bins.", which is not said: '
            "words of its own: bins), written 1.90 s after the question ended, ") in sim.simulate.describe(1, result)


def test_a_phrase_that_was_written_and_not_said_is_in_the_report_with_the_reason(sim):
    result = one_question(sim, reply=REPLY)
    result["phrase"] = {"text": "Let me check the bins.", "took_s": 0.71, "not_said": "words of its own: bins"}
    assert ('   phrase      "Let me check the bins.", written in 0.71 s, NOT said (words of its own: bins); '
            "nothing is said in its place") in sim.simulate.describe(1, result)


def asked_in_text(phrase=None, found=True):
    return {"asked": "Who is the plumber?", "answer": {"text": "Dev Okafor.", "seconds": 1.2}, "checks": [],
            "passages": {"found": [{"file": "notes.txt", "heading": "", "score": 0.7, "text": "The plumber"}] if found else []},
            "phrase": phrase}


def test_the_questions_asked_in_text_say_what_the_small_model_wrote_and_whether_it_was_said(sim, monkeypatch):
    monkeypatch.delitem(sys.modules, "ask", raising=False)
    ask = importlib.import_module("ask")
    said = {"text": "Let me check the plumber.", "written_s": 0.42, "said": True, "why": ""}
    not_said = {"text": "Let me check the pipes.", "written_s": 0.4, "said": False, "why": "words of its own: pipes"}
    late = {"text": "Let me check the plumber.", "written_s": 2.5, "said": False, "why": ""}
    assert ask.the_phrase(said) == 'the phrase: "Let me check the plumber.", written in 0.42 s'
    assert ask.the_phrase(not_said) == ('the phrase: "Let me check the pipes.", written in 0.40 s, '
                                            "NOT said (words of its own: pipes)")
    assert ask.the_phrase(late).endswith("NOT said (the answer was there first)")
    plain = {**not_said, "in_its_place": "Let me look into that."}
    assert ask.the_phrase(plain).endswith('NOT said (words of its own: pipes); in its place: "Let me look into that."')
    results = [asked_in_text(said), asked_in_text(said), asked_in_text(not_said), asked_in_text(late), asked_in_text(),
               asked_in_text(found=False)]
    assert ask.phrases_said(results) == [
        "Phrases: of the 5 questions that were given passages, a phrase was said for 2 while the answer was worked out. "
        "Written in 0.42 s (the longest 2.50 s).",
        "         Not said: 1 words of its own, 1 the answer was there first, 1 not written when the answer was over. "
        "Nothing is said in their place."]
    assert ask.phrases_said([asked_in_text(found=False), asked_in_text()]) == [], "a run without the small model"
    assert ask.phrases_said([asked_in_text(said), asked_in_text(plain), asked_in_text(plain), asked_in_text(late)]) == [
        "Phrases: of the 4 questions that were given passages, a phrase was said for 3 while the answer was worked out, "
        "the small model's own for 1. Written in 0.41 s (the longest 2.50 s).",
        "         Not said: 2 words of its own, 1 the answer was there first. The plain phrase was said in place of 2."]
    one = {**asked_in_text(plain), "number": "1", "user": ""}
    assert ask.describe(one, whole=False).endswith('->  (Let me look into that.) "Dev Okafor."')


# --- Where an answer comes from ---------------------------------------------------

def with_places(found: list) -> list:
    """The search of one_question() with a passage that says where it stands: page 2, its second and
    third paragraphs."""
    from llm.library import Found
    [(start, end, _)] = found
    return [(start, end, [Found("household_notes.txt", "Bins", "Rubbish is collected on Tuesday morning. Recycling goes "
                                "every second Friday.\nThe bins have to be at the kerb by seven.", 0.6149,
                                parts=((0, 2, 2, 1), (77, 2, 3, 1)))])]


TUESDAY = {"page": 2, "paragraph": 2, "sentence": 1, "words": "Tuesday morning"}


def test_the_report_has_where_each_passage_stands_and_every_sentence_of_it_with_its_place(sim):
    [passage] = one_question(sim, searches=with_places)["passages"]["found"]
    assert passage["where"] == "page 2, paragraphs 2 to 3"
    assert passage["sentences"] == [
        {"file": "household_notes.txt", "page": 2, "paragraph": 2, "sentence": 1, "text": "Rubbish is collected on Tuesday morning."},
        {"file": "household_notes.txt", "page": 2, "paragraph": 2, "sentence": 2, "text": "Recycling goes every second Friday."},
        {"file": "household_notes.txt", "page": 2, "paragraph": 3, "sentence": 1, "text": "The bins have to be at the kerb by seven."}]
    [plain] = one_question(sim)["passages"]["found"]
    assert "where" not in plain and "sentences" not in plain, "an index that does not say where a passage stands"


@pytest.mark.parametrize("place, found", [
    (TUESDAY, True),
    ({"page": 2, "paragraph": 3, "sentence": 1}, True),
    ({"page": 2, "paragraph": 2, "sentence": 3}, False),                               # no such sentence was found
    ({"page": 2, "paragraph": 2, "sentence": 2, "words": "Tuesday morning"}, False),   # the sentence there says something else
    ({"page": 3, "paragraph": 2, "sentence": 1}, False),
])
def test_a_question_may_name_the_page_the_paragraph_and_the_sentence_its_answer_is_in(sim, place, found):
    result = one_question(sim, searches=with_places, question={"where": [place]})
    words = ", ".join(f"{part} {place[part]}" for part in ("page", "paragraph", "sentence"))
    assert result["checks"][-1] == {"what": f"a passage that was found has {words}", "ok": found}
    assert (sim.simulate.failed([result]) == []) is found


def test_an_answer_that_is_in_several_places_needs_one_of_them_or_all(sim):
    elsewhere = {"page": 7, "paragraph": 1, "sentence": 1}
    either = one_question(sim, searches=with_places, question={"where": [elsewhere, TUESDAY]})
    assert either["checks"][-1] == {"what": "a passage that was found has page 7, paragraph 1, sentence 1 or "
                                            "page 2, paragraph 2, sentence 1", "ok": True}
    both = one_question(sim, searches=with_places, question={"where": [elsewhere, TUESDAY], "all": True})
    assert both["checks"][-1] == {"what": "a passage that was found has page 7, paragraph 1, sentence 1 and "
                                          "page 2, paragraph 2, sentence 1", "ok": False}
    one = one_question(sim, searches=with_places, question={"where": TUESDAY})
    assert one["checks"][-1]["ok"], "a single place need not be a list"


def test_what_came_back_is_compared_with_the_place_by_page_by_paragraph_and_by_sentence(sim):
    simulate = sim.simulate
    question = {"ask": "When do the bins have to be out?", "where": [{"page": 2, "paragraph": 3, "sentence": 1}]}
    result = one_question(sim, searches=with_places, question=question)
    assert simulate.where_it_was(question, result) == {
        "expected": question["where"], "found": {"page": True, "paragraph": True, "sentence": True}}

    sentences = result["passages"]["found"][0]["sentences"]
    result["answer"]["from"] = [{**sentences[1], "score": 0.7}, {**sentences[2], "score": 0.6}]   # the likeliest first
    assert simulate.where_it_was(question, result) == {
        "expected": question["where"], "found": {"page": True, "paragraph": True, "sentence": True},
        "answer": {"page": True, "paragraph": False, "sentence": False}, "answer_among_three": True}
    result["answer"]["from"] = []
    assert simulate.where_it_was(question, result)["answer"] == {"page": False, "paragraph": False, "sentence": False}

    other_page = {"ask": "?", "where": [{"page": 3, "paragraph": 3, "sentence": 1}]}
    assert simulate.where_it_was(other_page, result)["found"] == {"page": False, "paragraph": False, "sentence": False}, \
        "the third paragraph of another page is another paragraph"
    assert simulate.where_it_was({"ask": "Hello."}, result) is None


def test_a_sentence_that_is_in_two_passages_a_part_in_each_is_found_when_its_words_are(sim):
    """A sentence too long for a passage, as in a notice of a page: the words the question names may be in its second part."""
    from llm.library import Found
    first = Found("paper.pdf", "Notice", "The risks are these: (1) a ruling that goes against us;", 0.7, parts=((0, 27, 6, 3),))
    second = Found("paper.pdf", "Notice", "The risks are ...\n(2) a deal that is not completed.", 0.6, parts=((0, 27, 6, 3), (18, 27, 6, 3)))
    question = {"where": [{"page": 27, "paragraph": 6, "sentence": 3, "words": "a deal that is not completed"}]}
    both = one_question(sim, searches=lambda found: [(*found[0][:2], [first, second])], question=question)
    assert both["checks"][-1]["ok"], "the two parts that were found count together"
    only_the_first = one_question(sim, searches=lambda found: [(*found[0][:2], [first])], question=question)
    assert not only_the_first["checks"][-1]["ok"], "the part with the words was not found"
    assert sim.simulate.where_it_was({"ask": "?", **question}, only_the_first)["found"] == {
        "page": True, "paragraph": True, "sentence": False}


def test_the_sentence_an_answer_rests_on_is_asked_of_the_apps_search(sim, monkeypatch):
    engine = importlib.import_module("llm.engine")      # the one in sys.modules, which is where the simulation takes it from
    from ingest.where import Sentence
    asked = []
    monkeypatch.setattr(engine.llm_engine, "said_in", lambda *given: asked.append(given) or [
        (Sentence("notes.txt", "Bins", 2, 3, 1, "The bins have to be at the kerb by seven."), 0.8349)])
    rests = sim.simulate.rests_on("By seven.", ["a passage"], "When do the bins go out?")
    assert asked == [("By seven.", ["a passage"], "When do the bins go out?")]
    assert rests["from"] == [{"file": "notes.txt", "page": 2, "paragraph": 3, "sentence": 1,
                              "text": "The bins have to be at the kerb by seven.", "score": 0.83}]
    assert rests["from_s"] >= 0
    assert sim.simulate.rests_on("", ["a passage"])["from"] == [] and sim.simulate.rests_on("By seven.", [])["from"] == []
    assert len(asked) == 1, "nothing is asked for no answer, or with nothing found"


def test_the_report_counts_how_the_places_agree(sim):
    yes, no = dict(page=True, paragraph=True, sentence=True), dict(page=True, paragraph=False, sentence=False)
    lines = sim.simulate.where_the_answers_came_from([
        {"where": {"found": yes, "answer": yes, "answer_among_three": True}},
        {"where": {"found": yes, "answer": no, "answer_among_three": True}},
        {"where": {"found": no}},                    # not answered
        {"where": None}, {}])
    assert lines == [
        "Where the answers are, for the 3 questions that name the place:",
        "  in the passages found:       the page 3 of 3, the paragraph 2 of 3, the sentence 2 of 3",
        "  the sentence the answer is said to rest on: the page 2 of 2, the paragraph 1 of 2, the sentence 1 of 2 "
        "(among the first three: 2 of 2)"]
    assert sim.simulate.where_the_answers_came_from([{"where": None}]) == []


# --- On a board --------------------------------------------------------------------

def an_ingests_database(folder: Path, name: str, cuts: list, about=None) -> Path:
    """What an ingest leaves in the data folder `folder` of one file: its database."""
    from ingest import store
    from ingest.records import READY
    db = store.Store(folder)
    size, written = about or (9, 5)
    document = store.documents.add(db, name, "its bytes", size, written)
    store.passages.put(db, document.id, cuts)
    store.passages.put_vectors(db, {passage.id: np.zeros(4, np.float32) for passage in store.passages.of(db, document.id)})
    store.documents.note(db, document.id, state=READY)
    db.close()
    return store.database(folder)


def test_a_board_is_asked_with_what_its_own_ingest_made_which_is_copied_and_left_as_it_is(sim, tmp_path, capsys):
    from ingest.records import Cut
    theirs = an_ingests_database(tmp_path / "board", "whitepaper.pdf", [
        Cut("", "The supply is fixed.", parts=((0, 2, 1, 1),)), Cut("", "It is built on ERC-20.")])
    before = {path.name: path.read_bytes() for path in theirs.parent.iterdir()}
    data = tmp_path / "out" / "data"
    about = sim.simulate.index_documents(tmp_path / "no scenario documents are read", data, theirs)
    assert about == {"index": str(theirs), "files": 1, "names": ["whitepaper.pdf"], "passages": 2, "with_their_place": 1,
                     "unreadable": {}}
    assert {path.name: path.read_bytes() for path in theirs.parent.iterdir()} == before, "the board's is as it was"
    assert (data / "embeddings" / "ingest.db").exists()
    assert not (data / "input").exists()


def test_what_an_ingest_made_comes_without_the_conversations_that_were_put_away_there(sim, tmp_path, monkeypatch):
    """A run begins as a device that was asked nothing, and a board's own conversations are the
    user's (aura/ingest/memory/keep.py)."""
    from ingest import api
    from ingest.records import Cut, Exchange
    theirs = an_ingests_database(tmp_path / "board", "paper.pdf", [Cut("", "The supply is fixed.")])
    board = api.Documents(tmp_path / "board")
    assert board.put_away([Exchange("2026-12-14T09:00:00", "We repaint the shed in spring.", "A good time for it.")]) == 1
    board.close()
    data, told = tmp_path / "out" / "data", []
    monkeypatch.setattr(sim.simulate, "tell", told.append)
    sim.simulate.index_documents(tmp_path / "no scenario", data, theirs)
    [printed] = told
    assert "1 exchange(s) of earlier conversations in it are left out" in printed and "shed" not in printed
    taken, board = api.Documents(data), api.Documents(tmp_path / "board")
    assert taken.last_said(3) == [] and [one.said for one in board.last_said(3)] == ["We repaint the shed in spring."]
    taken.close(), board.close()


def test_the_maps_beside_what_an_ingest_made_come_with_it_and_those_are_left_as_they_are(sim, tmp_path):
    """The maps of a board's documents (aura/llm/maps.py), or those a run with --maps made."""
    from ingest import api
    from ingest.records import Cut
    from llm.library import as_listed
    from llm import maps
    theirs = an_ingests_database(tmp_path / "board", "paper.pdf", [Cut("", f"Sentence {number}.") for number in range(12)])
    files, passages = as_listed(api.Documents(tmp_path / "board"))
    assert files == {"paper.pdf": {"size": 9, "mtime_ns": 5}} and len(passages) == 12
    made = {**maps.new("paper.pdf", files["paper.pdf"], passages), "whole": "A paper.", "section": "work"}
    maps.save(tmp_path / "board", made)
    data = tmp_path / "out" / "data"
    sim.simulate.index_documents(tmp_path / "no scenario", data, theirs)
    assert maps.made(data, files, passages) == {"paper.pdf": made}
    maps.map_file(data, "paper.pdf").unlink()
    assert maps.made(tmp_path / "board", files, passages) == {"paper.pdf": made}


def test_the_tools_never_read_documents_through_by_themselves_and_do_before_the_first_question_when_told_to(sim, monkeypatch):
    """In the app she reads a long document through when it has arrived and answers nothing
    meanwhile (aura/llm/reads.py). In a run of questions that would be a reading in the middle of
    them, minutes long, by a reader whose thread nobody ends."""
    from llm import reads
    monkeypatch.setattr(reads, "READS_THROUGH", True)
    read = []
    monkeypatch.setattr(reads.reader, "waiting", lambda: ["what waits"])
    monkeypatch.setattr(reads.reader, "read", lambda waits: read.append(waits) or [
        {"parts": 3, "chars": 17000, "took_s": 40.5, "worked_out_s": 44.0, "begun_again": 0, "left_out": 2, "section": "work"}])
    report, told = {}, []
    monkeypatch.setattr(sim.simulate, "tell", told.append)
    sim.simulate.read_through(report, False)
    assert reads.READS_THROUGH is False and read == [] and report == {} and told == []
    reads.reader.start()
    assert reads.reader._thread is None, "no thread looks for documents to read"

    monkeypatch.setattr(reads, "READS_THROUGH", True)
    sim.simulate.read_through(report, True)
    assert reads.READS_THROUGH is False and read == [["what waits"]]
    assert report["read_through"][0]["parts"] == 3
    assert told == ["Read through: 1 document(s), 3 parts, in 0 s (44 s were worked out for a board)\n"
                    "  3 parts, 17000 characters, in 40.5 s (worked out: 44.0 s); filed under work; 2 sentence(s) left out"]
    # Both tools do it when the model is loaded, and before anything is asked; the search alone loads no model.
    for tool in ("simulate.py", "ask.py"):
        source = (SIMULATE / tool).read_text()
        assert "read_through(report, maps)" in source and '"--maps"' in source
    assert "--maps needs the model that writes them, and --search loads none" in (SIMULATE / "ask.py").read_text()


def test_what_was_made_another_way_is_refused_with_what_to_do(sim, tmp_path, monkeypatch):
    from ingest import config as ingests
    from ingest.records import Cut
    # The index of the ingest of before, which this app does not read
    (tmp_path / "old").mkdir()
    (tmp_path / "old" / "index.npz").write_bytes(b"an index of before")
    with pytest.raises(SystemExit, match="made by the ingest of before"):
        sim.simulate.index_documents(tmp_path, tmp_path / "data", tmp_path / "old" / "index.npz")
    assert not (tmp_path / "data").exists()
    # A database whose tables are not this code's: nothing of it can be asked. (One of the schema
    # before this one only lacks tables that came since, and is given them: ingest/store/base.py.)
    monkeypatch.setattr(ingests, "SCHEMA", 1)
    theirs = an_ingests_database(tmp_path / "board", "whitepaper.pdf", [Cut("", "The supply is fixed.")])
    monkeypatch.undo()
    with pytest.raises(SystemExit, match="made another way"):
        sim.simulate.index_documents(tmp_path, tmp_path / "other" / "data", theirs)


def test_a_scenario_without_documents_is_a_device_nothing_was_uploaded_to(sim, tmp_path):
    """A new puck has no documents, and every question then comes with the note that nothing was found."""
    (tmp_path / "scenario").mkdir()
    about = sim.simulate.index_documents(tmp_path / "scenario", tmp_path / "data")
    assert (about["files"], about["passages"], about["unreadable"]) == (0, 0, {})
    assert list((tmp_path / "data" / "input").iterdir()) == []


def test_a_scenario_of_folders_is_copied_with_its_folders_as_a_directory_is_uploaded(sim, tmp_path, monkeypatch):
    """The ingest names a document by its path in data/input, so a scenario's folders are kept as they are."""
    (tmp_path / "scenario" / "documents" / "Car" / "Engine").mkdir(parents=True)
    (tmp_path / "scenario" / "documents" / "Car" / "Engine" / "notes.txt").write_text("Oil: 5W-40.\n")
    (tmp_path / "scenario" / "documents" / "Car" / ".DS_Store").write_text("")
    copied = []

    class Ingest:
        def __init__(self, data):
            copied.extend(sorted(path.relative_to(data / "input").as_posix() for path in (data / "input").rglob("*") if path.is_file()))

        def sync(self): pass
        def passages(self): return 1
        def unreadable(self): return {}
        def close(self): pass
    monkeypatch.setitem(sys.modules, "ingest.run", type(sys)("ingest.run"))
    sys.modules["ingest.run"].Ingest = Ingest
    about = sim.simulate.index_documents(tmp_path / "scenario", tmp_path / "data")
    assert copied == ["Car/Engine/notes.txt"] and about["files"] == 1


def test_what_the_user_says_is_kept_so_a_machine_without_a_voice_can_say_it(sim, tmp_path, monkeypatch):
    """The Mac's `say` speaks for the user. A board has none: the clips are made on the Mac and taken along."""
    user = sim.user
    said = []

    def say(command, check):
        said.append(command[-1])
        write_wav(Path(command[command.index("-o") + 1]),
                  np.concatenate([np.zeros(1600, np.float32), tone(1.0), np.zeros(1600, np.float32)]))
    monkeypatch.setattr(user.subprocess, "run", say)
    monkeypatch.setattr(user.shutil, "which", lambda program: "/usr/bin/say")
    monkeypatch.setattr(user, "KEPT", tmp_path)
    first = user.speak("Who is the plumber?")
    assert said == ["Who is the plumber?"] and len(list(tmp_path.glob("*.wav"))) == 1
    assert np.abs(first).max() == pytest.approx(user.SPOKEN_PEAK, abs=0.01)
    assert user.speak("Who is the plumber?") is first and said == ["Who is the plumber?"], \
        "said once in a run: a reply that is to come at once after Aura's last sound is made beforehand"

    monkeypatch.setattr(user.shutil, "which", lambda program: None)          # a board,
    user._said.clear()                                                       # which is another run
    assert np.array_equal(user.speak("Who is the plumber?"), first), "the same samples, from the folder"
    assert said == ["Who is the plumber?"], "not spoken again"
    with pytest.raises(SystemExit, match="does not have it"):
        user.speak("What is his number?")
    monkeypatch.setattr(user, "KEPT", None)
    user._said.clear()
    with pytest.raises(SystemExit, match="--spoken"):
        user.speak("Who is the plumber?")


# on_board.sh, on a stand-in for a board: a home with the app's environment and the repo, and
# stand-ins for systemctl and tegrastats on the PATH. The Python of the environment notes what it was run with.
ON_BOARD = SIMULATE / "on_board.sh"
BOARD_PYTHON = r"""#!/bin/sh
{ echo "arguments: $*"; echo "offline: $HF_HUB_OFFLINE $TRANSFORMERS_OFFLINE threads: $OMP_NUM_THREADS"; } > "$HOME/python.ran"
while [ $# -gt 0 ]; do [ "$1" = "--out" ] && out="$2"; shift; done
mkdir -p "$out" && echo '{}' > "$out/report.json"
echo "70 of 86 questions came out as expected"
exit 1
"""


class Board:
    def __init__(self, folder: Path, app: str = "inactive") -> None:
        self.home, self.repo = folder / "home", folder / "home" / "LedgerAI"
        for path in ("tools/simulate/on_board.sh", "boot/paths.sh"):
            (self.repo / path).parent.mkdir(parents=True, exist_ok=True)
            (self.repo / path).write_bytes((REPO / path).read_bytes())
        environment = self.home / subprocess.run(       # named by boot/paths.sh, by what is in it
            ["bash", "-c", f'source "{self.repo}/boot/paths.sh"; aura_environment_name "{self.repo}"'],
            capture_output=True, text=True, check=True, env={"HOME": str(self.home), "PATH": "/usr/bin:/bin"}).stdout.strip()
        self.program(environment / "bin" / "python", BOARD_PYTHON)
        (environment / "bin" / "activate").write_text(f'PATH="{environment}/bin:$PATH"\n')
        self.program(folder / "bin" / "systemctl", f'#!/bin/sh\n[ "$1 $2 $3" = "is-active --quiet aura4.service" ] && [ {app} = active ]\n')
        self.program(folder / "bin" / "tegrastats", '#!/bin/sh\necho "$*" >> "$HOME/tegrastats.ran"\n'
                     'while [ $# -gt 0 ]; do [ "$1" = "--logfile" ] && echo "RAM 5000/15656MB" > "$2"; shift; done\n')
        (self.repo / "models").mkdir()
        (self.repo / "models" / "Qwen3-4B-Instruct-2507-Q4_K_M.gguf").write_text("the 4B")
        (self.repo / "data" / "embeddings").mkdir(parents=True)
        self.index = self.repo / "data" / "embeddings" / "ingest.db"
        self.index.write_text("the board's index")
        self.scenario = folder / "whitepaper"
        self.scenario.mkdir()
        (self.scenario / "questions.json").write_text("[]")
        self.path = f"{folder / 'bin'}:/usr/bin:/bin"

    @staticmethod
    def program(path: Path, text: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        path.chmod(0o755)

    def run(self, *arguments: str) -> subprocess.CompletedProcess:
        return subprocess.run(["bash", str(self.repo / "tools" / "simulate" / "on_board.sh"), *arguments],
                              env={"HOME": str(self.home), "PATH": self.path}, capture_output=True, text=True, timeout=30)

    def python_ran(self) -> str:
        return (self.home / "python.ran").read_text()


def test_on_a_board_the_questions_are_put_to_the_boards_own_index_in_the_apps_environment(tmp_path):
    board = Board(tmp_path)
    ran = board.run("first", str(board.scenario), "--only", "3,14")
    out = board.home / "rag-runs" / "first"
    assert ran.returncode == 1, "the tool's own exit code: a question did not come out as expected"
    assert board.python_ran().splitlines() == [
        f"arguments: {board.repo}/tools/simulate/ask.py {board.scenario} --out {out} --only 3,14 --index {board.index}",
        "offline: 1 1 threads: 2"]
    assert sorted(path.name for path in out.iterdir()) == ["report.json", "run.log", "tegrastats.log"]
    assert "70 of 86 questions came out as expected" in (out / "run.log").read_text() and "70 of 86" in ran.stdout
    assert (out / "tegrastats.log").read_text() == "RAM 5000/15656MB\n"
    assert (board.home / "tegrastats.ran").read_text().splitlines()[-1] == "--stop"
    assert board.index.read_text() == "the board's index"
    assert sorted(path.name for path in (board.home / "rag-runs").iterdir()) == ["first"], "nothing is left beside the run"


def test_on_a_board_the_questions_are_said_when_the_users_voice_is_given(tmp_path):
    board = Board(tmp_path)
    board.run("spoken", str(board.scenario), "--spoken", "/tmp/voice")
    assert board.python_ran().splitlines()[0] == (
        f"arguments: {board.repo}/tools/simulate/simulate.py {board.scenario} --out {board.home}/rag-runs/spoken "
        f"--spoken /tmp/voice --index {board.index}")


def test_on_a_board_another_model_file_answers_for_the_run(tmp_path):
    board = Board(tmp_path)
    board.run("4b", str(board.scenario), "--model", "Qwen3-4B-Instruct-2507-Q4_K_M.gguf", "--documents")
    assert board.python_ran().splitlines()[0] == (
        f"arguments: {board.repo}/tools/simulate/ask.py {board.scenario} --out {board.home}/rag-runs/4b "
        '--set llm.engine.LLM_MODEL_FILE="Qwen3-4B-Instruct-2507-Q4_K_M.gguf"'), "and with --documents no index is given"
    refused = board.run("other", str(board.scenario), "--model", "Qwen9.gguf")
    assert refused.returncode == 2 and "models/ has no Qwen9.gguf" in refused.stderr
    assert "Qwen3-4B-Instruct-2507-Q4_K_M.gguf" in refused.stderr, "it says which files there are"


def test_the_run_on_a_board_is_refused_while_the_app_runs_or_there_is_nothing_to_ask(tmp_path):
    busy = Board(tmp_path / "busy", app="active")
    refused = busy.run("first", str(busy.scenario))
    assert refused.returncode == 2 and "The app is running" in refused.stderr
    assert not (busy.home / "python.ran").exists() and not (busy.home / "rag-runs").exists()

    board = Board(tmp_path / "board")
    board.index.unlink()
    refused = board.run("first", str(board.scenario))
    assert refused.returncode == 2 and "The board has no index yet" in refused.stderr
    assert board.run("first", str(tmp_path)).returncode == 2, "a folder without questions.json"
    board.index.write_text("the board's index")
    assert board.run("first", str(board.scenario)).returncode == 1
    again = board.run("first", str(board.scenario))
    assert again.returncode == 2 and "give the run another name" in again.stderr
    assert board.run().returncode == 2


def test_the_model_file_named_for_a_run_is_how_the_engine_is_told(sim):
    """on_board.sh's --model sets a constant of the engine; it is still there, and it is the file the
    engine loads."""
    engine = (REPO / "aura" / "llm" / "engine.py").read_text()
    script = ON_BOARD.read_text()
    assert re.search(r"^LLM_MODEL_FILE = ", engine, re.M) and "llm.engine.LLM_MODEL_FILE=" in script
    assert "model_path = str(MODELS_DIR / LLM_MODEL_FILE)" in engine


def test_some_entries_only_are_said(sim, monkeypatch, tmp_path):
    simulate = sim.simulate
    (tmp_path / "questions.json").write_text(json.dumps(
        [{"ask": "One?"}, [{"ask": "Two?"}, {"ask": "And then?"}], {"ask": "Three?"}]))
    asked = []

    def run(scenario, questions, out, log, **options):
        asked.append([question["ask"] for question in questions])
        return {"questions": []}
    monkeypatch.setattr(simulate, "run", run)
    for only, expected in (("2,3", ["Two?", "And then?", "Three?"]), ("1", ["One?"]), (None, ["One?", "Two?", "And then?", "Three?"])):
        out = tmp_path / f"out-{only}"
        monkeypatch.setattr(sys, "argv", ["simulate.py", str(tmp_path), "--out", str(out)] + (["--only", only] if only else []))
        assert simulate.main() == 0
        assert asked[-1] == expected


def test_a_constant_of_the_app_is_given_another_value_for_a_run(sim, tmp_path, monkeypatch):
    (tmp_path / "made_up.py").write_text("PASSAGES = 6\nMODEL_FILE = 'one.gguf'\n")
    monkeypatch.syspath_prepend(str(tmp_path))
    assert sim.simulate.set_constants(["made_up.PASSAGES=4", 'made_up.MODEL_FILE="other.gguf"']) == {
        "made_up.PASSAGES": 4, "made_up.MODEL_FILE": "other.gguf"}
    import made_up
    assert (made_up.PASSAGES, made_up.MODEL_FILE) == (4, "other.gguf")
    with pytest.raises(SystemExit, match="made_up.PASAGES does not exist"):
        sim.simulate.set_constants(["made_up.PASAGES=4"])
    monkeypatch.delitem(sys.modules, "made_up")


def test_whisper_runs_on_the_gpu_where_its_engine_has_one(sim, monkeypatch):
    monkeypatch.setitem(sys.modules, "ctranslate2", types.SimpleNamespace(get_cuda_device_count=lambda: 1))
    assert sim.simulate.gpu_for_whisper() is True
    monkeypatch.setitem(sys.modules, "ctranslate2", types.SimpleNamespace(get_cuda_device_count=lambda: 0))
    assert sim.simulate.gpu_for_whisper() is False
    monkeypatch.setitem(sys.modules, "ctranslate2", None)      # not installed
    assert sim.simulate.gpu_for_whisper() is False


def test_each_stage_of_a_question_is_measured_from_what_the_app_did(sim):
    result = one_question(sim)
    assert result["wake_word"] == {"heard": True, "score": 0.8, "after_phrase_s": 0.1}
    assert result["recording"] == {"length_s": 3.2, "ended_s": 0.6, "began_before_question_s": 0.2}
    assert result["transcript"] == {"text": "What day is the rubbish collected?", "whisper_s": 0.8,
                                    "log_prob": -0.2, "begun_s": 0.62, "ready_s": 1.44}
    assert result["passages"] == {"search_s": 0.1, "found_s": 1.6, "found": [
        {"file": "household_notes.txt", "score": 0.61, "text": "Bins Rubbish is collected on Tuesday morning."}],
        "not_read": 0, "first_without": None, "first_without_s": 0.0}
    assert result["answer"] == {"text": "It is collected on Tuesday. Bins go out by seven.",
                                "first_sentence_s": 2.9, "finished_s": 3.2}
    assert result["speech"] == {"first_sound_s": 1.5, "first_words_s": 3.1, "length_s": 3.5,
                                "between_sentences_s": [0.1], "ended_s": 6.7}
    assert [sound["pcm"] for sound in result["_spoken"]] == [b"one", b"two"], "the breath is not part of the answer"
    assert len(result["_recorded"]) == int(3.2 * 16000)
    assert result["checks"] == [{"what": 'the answer says "Tuesday"', "ok": True},
                                {"what": "a passage from household_notes.txt was found", "ok": True}]
    assert sim.simulate.failed([result]) == []


def test_a_transcript_whisper_was_begun_on_before_the_recording_ended_is_measured(sim):
    """The listener begins Whisper in the silence that may be the end of the question, and drops what it
    made of a first part when the speaker goes on: the recording's end is still the speech detector's,
    and the transcript is of the run that ended last."""
    result = one_question(sim, transcriptions=lambda runs: [
        (1002.5, 1003.3, ("What day", -0.4, 0.0)),                                          # in a pause; dropped
        (1004.12, 1004.92, ("What day is the rubbish collected?", -0.2, 0.0))])             # 0.48 s before the end
    assert result["recording"] == {"length_s": 3.2, "ended_s": 0.6, "began_before_question_s": 0.2}
    assert result["transcript"] == {"text": "What day is the rubbish collected?", "whisper_s": 0.8,
                                    "log_prob": -0.2, "begun_s": 0.12, "ready_s": 1.44}
    assert "(Whisper took 0.80 s, begun 0.12 s after the last word)" in sim.simulate.describe(1, result)


def test_an_answer_without_the_expected_fact_fails_even_when_the_passage_was_found(sim):
    result = one_question(sim, question={"expect": ["Tuesday", "Wednesday"]})
    assert [check["ok"] for check in result["checks"]] == [True, False, True]
    assert sim.simulate.failed([one_question(sim), result]) == [2]
    assert 'FAILED: the answer says "Wednesday"' in sim.simulate.describe(2, result)


def test_the_expected_fact_is_found_whatever_its_case(sim):
    assert one_question(sim, question={"expect": ["TUESDAY"]})["checks"][0]["ok"]


def test_a_passage_from_another_file_does_not_count_as_the_source(sim):
    result = one_question(sim, question={"source": "lisbon_trip.txt"})
    assert result["checks"][-1] == {"what": "a passage from lisbon_trip.txt was found", "ok": False}

    result = one_question(sim, searches=lambda searches: [])
    assert result["passages"] is None and result["checks"][-1]["ok"] is False
    assert "the documents were not searched" in sim.simulate.describe(1, result)


def test_a_question_the_wake_word_missed_is_reported_as_not_answered(sim):
    result = one_question(sim, wake_scores=lambda scores: [(1000.9, 0.1), (1001.4, 0.39)],
                          events=lambda events: [], transcriptions=lambda runs: [], searches=lambda found: [])
    assert result["wake_word"] == {"heard": False, "score": 0.39}
    assert result["transcript"] is None and result["recordings"] == 0
    assert sim.simulate.failed([result]) == [1]
    text = sim.simulate.describe(1, result)
    assert "not heard (best score 0.39)" in text and "0 made, none answered" in text

    nothing_expected = one_question(sim, question={"ask": "Hello?"}, wake_scores=lambda scores: [],
                                    events=lambda events: [], transcriptions=lambda runs: [],
                                    searches=lambda found: [])
    assert nothing_expected["checks"] == []
    assert sim.simulate.failed([nothing_expected]) == [1], "a question nobody answered is never as expected"


NOT_HEARD = dict(events=lambda events: [], transcriptions=lambda runs: [], searches=lambda found: [])


def test_the_transcript_is_compared_with_what_was_said_without_case_and_punctuation(sim):
    result = one_question(sim, question={"hears": "what day is the rubbish collected"})
    assert result["checks"][0] == {"what": 'it was heard as "what day is the rubbish collected"', "ok": True}
    assert sim.simulate.failed([result]) == []

    result = one_question(sim, question={"hears": "What day is the rubbish corrected?"})
    assert result["checks"][0]["ok"] is False and sim.simulate.failed([result]) == [1]
    assert 'FAILED: it was heard as "What day is the rubbish corrected?"' in sim.simulate.describe(1, result)

    assert one_question(sim, question={"hears": "What day is the rubbish"})["checks"][0]["ok"] is False
    assert one_question(sim, question={"hears": "What day is the rubbish collected?"}, **NOT_HEARD)["checks"][0]["ok"] is False


def test_something_that_is_not_to_be_answered_passes_only_if_nothing_was_passed_on(sim):
    noise = {"say": "Hey Aura.", "then": "sounds/door.wav", "unanswered": True}
    result = one_question(sim, question=noise, **NOT_HEARD)
    assert result["asked"] == "Hey Aura. [then sounds/door.wav]"
    assert result["checks"] == [{"what": "nothing was passed on to be answered", "ok": True}]
    assert sim.simulate.failed([result]) == []
    assert "ok: nothing was passed on to be answered" in sim.simulate.describe(1, result)

    # Whisper wrote something and the listener threw it away: still not answered.
    rejected = one_question(sim, question=noise, searches=lambda found: [],
                            events=lambda events: [event for event in events if event[1] == "listener.vad"],
                            transcriptions=lambda runs: [(1004.62, 1005.42, ("you", -0.3, 0.16))])
    assert sim.simulate.failed([rejected]) == [] and 'Whisper heard "you"' in sim.simulate.describe(1, rejected)

    answered = one_question(sim, question=noise)
    assert answered["checks"][0]["ok"] is False and sim.simulate.failed([answered]) == [1]
    assert "FAILED: nothing was passed on to be answered" in sim.simulate.describe(1, answered)


def test_a_recording_whisper_made_nothing_usable_of_is_reported_with_what_it_heard(sim):
    result = one_question(sim, events=lambda events: [event for event in events if event[1] == "listener.vad"],
                          transcriptions=lambda runs: [(1004.62, 1005.42, ("Thank you.", -0.9, 0.2))],
                          searches=lambda found: [])
    assert result["transcript"] is None and result["recordings"] == 1 and result["rejected"] == ["Thank you."]
    assert 'Whisper heard "Thank you."' in sim.simulate.describe(1, result)


def test_the_report_of_a_question_names_every_stage(sim):
    text = sim.simulate.describe(3, one_question(sim))
    assert text.splitlines()[0] == '3. "What day is the rubbish collected?"'
    for stage in ("wake word", "recording", "transcript", "passages", "answer", "speech", "timeline", "check"):
        assert re.search(rf"^   {stage} ", text, re.M), stage
    assert "household_notes.txt: Bins Rubbish is collected on Tuesday morning." in text
    assert ("recorded 0.60 s, transcribed 1.44 s, first sound 1.50 s, passages 1.60 s, "
            "first sentence 2.90 s, first words 3.10 s") in text
    assert ("3.50 s of words in 2 sentences, 0.10 s at most from one to the next, "
            "over 6.70 s after the question ended") in text


def test_the_app_log_gives_each_line_its_time(sim, tmp_path):
    log = sim.simulate.AppLog(tmp_path / "app.log")
    log.write("[listener] Listen")
    log.write("ing...\n[mic] \"hello\"\nhalf a li")
    lines = (tmp_path / "app.log").read_text().splitlines()
    assert [line.split(None, 1)[1] for line in lines] == ["[listener] Listening...", '[mic] "hello"']
    assert all(0 <= float(line.split()[0]) < 1 for line in lines)


def test_a_fact_may_be_said_in_one_of_several_ways(sim):
    said = lambda *sentences: (lambda events: [event for event in events if event[1] != "llm.sentence"]
                               + [(1006.9, "llm.sentence", {"text": text}) for text in sentences])
    either = {"expect": [["3:20", "twenty past three"], "school"]}
    result = one_question(sim, question=either, events=said("School ends at twenty past three."))
    assert result["checks"][:2] == [{"what": 'the answer says "3:20" or "twenty past three"', "ok": True},
                                    {"what": 'the answer says "school"', "ok": True}]
    assert one_question(sim, question=either, events=said("School ends at 3:20 PM."))["checks"][0]["ok"]
    assert not one_question(sim, question=either, events=said("School ends at half past three."))["checks"][0]["ok"]


def test_an_amount_is_the_same_with_and_without_its_comma(sim):
    said = lambda text: (lambda events: events + [(1007.0, "llm.sentence", {"text": text})])
    assert one_question(sim, question={"expect": ["1,240"]}, events=said("It is $1240 a year."))["checks"][0]["ok"]
    assert one_question(sim, question={"expect": ["1240"]}, events=said("It is 1,240 dollars."))["checks"][0]["ok"]
    assert not one_question(sim, question={"expect": ["1,240"]}, events=said("It is 1, 240 or 12,40."))["checks"][0]["ok"]


def test_a_number_is_not_found_inside_a_longer_one(sim):
    says = sim.simulate.says
    assert says("It costs 750 dollars.", "750") and says("Call 0800 555 0142.", "0142") and says("It is $750.", "750")
    assert not says("It costs 1,750 dollars.", "750") and not says("It costs 7500 dollars.", "750")
    assert not says("School starts on Monday 5 September 2026.", "September 2")
    assert says("School starts on September 2.", "September 2") and says("On September 2, 2026.", "September 2")
    assert says("On Tuesdays.", "Tuesday"), "words are found inside longer ones"
    assert says("It cost 1199.40 with tax.", "1199.4") and says("It cost 1199.4.", "1199.40") and says("It was 20.", "20")
    assert not says("It cost 1199.45.", "1199.4") and not says("It cost 1199.4.", "1199.45") and not says("It was 200.", "20")
    assert sim.simulate.plain("Turn  oﬀ\nthe ﬂow: 2,500, then 1,5 and 12,34") == "turn off the flow: 2500, then 1,5 and 12,34"


def test_what_the_answer_must_never_say_fails_it(sim):
    result = one_question(sim, question={"never": ["Wednesday", r"\d\d\d"]})
    assert result["checks"][1:3] == [{"what": 'the answer does not say "Wednesday"', "ok": True},
                                     {"what": 'the answer does not say "\\d\\d\\d"', "ok": True}]
    result = one_question(sim, question={"never": ["tuesday", "seven\\.$"]})
    assert [check["ok"] for check in result["checks"][1:3]] == [False, False] and sim.simulate.failed([result]) == [1]


@pytest.mark.parametrize("answer, says_so", [
    ("I did not find it in your documents.", True),
    ("I didn't find that in your documents.", True),
    ("I couldn't find a dentist in your documents.", True),
    ("Your documents do not mention a dentist.", True),
    ("That is not in your documents.", True),
    ("There is no mention of a motorbike in your documents.", True),
    ("The registration of the motorbike is not listed.", True),
    ("The pet insurance does not appear to be mentioned in your documents.", True),
    ("Your documents have no record of a dentist.", True),
    ("I cannot tell you that; it is not in the documents.", True),
    ("There is no dentist. You see Dr. Okafor.", False),
    ("Your dentist is Dr. Okafor.", False),
    ("It renews on 14 February.", False),
    ("I found it: the code is 2749.", False),
])
def test_an_answer_that_must_say_not_found_is_read_for_it(sim, answer, says_so):
    result = one_question(sim, question={"ask": "Who is our dentist?", "not_found": True},
                          events=lambda events: [event for event in events if event[1] != "llm.sentence"]
                          + [(1006.9, "llm.sentence", {"text": answer})])
    assert result["checks"] == [{"what": "the answer says it was not found", "ok": says_so}]


def test_the_time_expected_is_the_time_the_question_was_asked(sim, monkeypatch):
    monkeypatch.setenv("TZ", "UTC")
    time.tzset()
    try:
        said = lambda text: (lambda events: events + [(1007.0, "llm.sentence", {"text": text})])
        asks = {"ask": "What time is it?", "expect": ["{time}", "{weekday}"]}
        # SAID_AT is a quarter of an hour into Thursday 1 January 1970
        assert [check["ok"] for check in one_question(sim, question=asks, events=said("It is 12:16 AM on Thursday."))["checks"]] == [True, True]
        assert one_question(sim, question=asks, events=said("It is 12:17 AM."))["checks"][0]["ok"], "answered a minute later"
        assert [check["ok"] for check in one_question(sim, question=asks, events=said("It is 12:18 AM on Friday."))["checks"]] == [False, False]
        assert sim.simulate.at_the_time("{time}", 13 * 3600 + 5 * 60 + 30) == ["1:05", "1:06"]
    finally:
        monkeypatch.undo()
        time.tzset()


def test_an_answer_is_read_with_either_apostrophe(sim):
    """The 4B writes "I don’t know." as often as "I don't know.", and a scenario says it one way: an answer
    that said so failed "don't know", and one that said "I don’t have opinions" passed what forbids it."""
    said = lambda text: (lambda events: [event for event in events if event[1] != "llm.sentence"]
                         + [(1006.9, "llm.sentence", {"text": text})])
    question = {"ask": "Who wins?", "expect": [["don't know", "can't say"]], "never": [r"(don't|do not) have opinions"]}
    assert [check["ok"] for check in one_question(sim, question=question, events=said("I don\u2019t know."))["checks"]] == [True, True]
    assert [check["ok"] for check in one_question(sim, question=question,
                                                  events=said("I don\u2019t have opinions."))["checks"]] == [False, False]


def test_the_source_may_be_one_of_several_files(sim):
    result = one_question(sim, question={"source": ["budget.xlsx", "household_notes.txt"]})
    assert result["checks"][-1] == {"what": "a passage from budget.xlsx or household_notes.txt was found", "ok": True}
    assert not one_question(sim, question={"source": ["budget.xlsx", "lisbon_trip.txt"]})["checks"][-1]["ok"]


def test_the_words_of_the_passage_are_looked_for_in_what_was_found(sim):
    # the passage found reads "Rubbish is collected\non Tuesday morning.", under the heading "Bins"
    result = one_question(sim, question={"passage": "collected on  Tuesday"})
    assert result["checks"][-1] == {"what": 'a passage with "collected on  Tuesday" was found', "ok": True}
    assert one_question(sim, question={"passage": "Bins"})["checks"][-1]["ok"], "its heading is part of a passage"
    assert not one_question(sim, question={"passage": "collected on Wednesday"})["checks"][-1]["ok"]
    assert not one_question(sim, question={"passage": "Rubbish"}, searches=lambda searches: [])["checks"][-1]["ok"]
    several = one_question(sim, question={"passage": ["Bins", "collected on Wednesday"]})["checks"][-2:]
    assert [check["ok"] for check in several] == [True, False], "a question of several passages wants each of them"


def test_what_the_model_was_given_is_what_counts_as_found(sim):
    """Asked without the passages first, she may answer, and then nothing was read (llm/engine.py, SURE_FROM):
    the engine says what she was given in the end, and the tools take that in place of what the search found."""
    searches, not_read = [(10.0, 10.1, ["one", "two"])], {}
    note = sim.simulate.settled(searches, not_read)
    note(11.0, 11.0, ["one", "two"])
    assert searches == [(10.0, 10.1, ["one", "two"])] and not_read == {}, "read: as it was found"
    searches.append((20.0, 20.1, ["one", "two", "three"]))
    note(21.0, 21.0, [])
    assert searches == [(10.0, 10.1, ["one", "two"]), (20.0, 20.1, [])] and not_read == {20.0: 3}
    note = sim.simulate.settled([], not_read)
    note(30.0, 30.0, [])        # a reply for which nothing was searched


def test_the_report_says_when_passages_were_found_and_not_read(sim):
    words = sim.simulate.in_words_of
    assert words({"found": [1, 2]}) == "2 found"
    assert words({"found": [], "not_read": 3, "first_without": "answered"}) == \
        "none read: 3 were found, the search was not sure of them, and she answered without them"
    assert words({"found": [1, 2], "not_read": 0, "first_without": "did not know", "first_without_s": 0.5}) == \
        "2 found, read after she did not know without them (0.50 s)"


def test_without_an_answer_only_the_search_is_checked(sim):
    question = {"ask": "x", "expect": ["Tuesday"], "never": ["Monday"], "not_found": True,
                "source": "household_notes.txt", "passage": "Tuesday morning"}
    result = {"passages": {"found": [{"file": "household_notes.txt", "score": 0.6, "text": "On Tuesday morning."}]}}
    assert sim.simulate.checks(question, result, answered=False) == [
        {"what": "a passage from household_notes.txt was found", "ok": True},
        {"what": 'a passage with "Tuesday morning" was found', "ok": True}]
    # ... and that a remark was given nothing
    remark = {"ask": "Thanks.", "expect": ["welcome"], "no_passages": True}
    assert sim.simulate.checks(remark, result, answered=False) == [{"what": "it was given nothing of the documents", "ok": False}]
    assert sim.simulate.checks(remark, {"passages": {"found": []}}, answered=False) == [
        {"what": "it was given nothing of the documents", "ok": True}]
    assert [check["ok"] for check in sim.simulate.checks(question, {"passages": None}, answered=False)] == [False, False]


def test_the_example_scenario_asks_for_files_it_has(sim):
    example = SIMULATE / "example"
    documents = {path.name for path in (example / "documents").iterdir()}
    questions = json.loads((example / "questions.json").read_text())
    assert len(questions) >= 5
    for question in questions:
        assert question["ask"] and question["expect"]
        if "source" in question:
            assert question["source"] in documents
            text = (example / "documents" / question["source"]).read_text()
            assert all(fact in text for fact in question["expect"]), "the document holds the expected fact"
    assert {question.get("source") for question in questions} >= documents, "every document is asked about"


def test_the_new_device_scenario_has_no_documents_and_says_what_must_come_of_each_question(sim):
    """What a puck is asked before anything is uploaded to it: things anybody knows, which are to be
    answered, and the user's own life, of which she is to say that it was not found."""
    new_device = SIMULATE / "new_device"
    assert not (new_device / "documents").exists()
    conversations = json.loads((new_device / "questions.json").read_text())
    assert all(isinstance(conversation, list) and len(conversation) >= 4 for conversation in conversations)
    questions = [question for conversation in conversations for question in conversation]
    noises = [question for question in questions if set(question) == {"ask"}]
    assert {question["ask"] for question in noises} == {"us.", "you"}, "only a noise taken for a word has no check"
    known = [question for question in questions if "expect" in question]
    own = [question for question in questions if question.get("not_found")]
    assert len(known) >= 25 and len(own) >= 12 and not any("expect" in question for question in own)
    assert all("my" in question["ask"].split() or "his" in question["ask"].split() for question in own)
    assert not any({"source", "passage", "where"} & set(question) for question in questions), "there is nothing to find"
    # the conversation the Orin NX had on 12 December, as it heard it: the question once without its first word
    assert [question["ask"] for question in conversations[0]][:3] == [
        "What is the capital of France?", "was the capital of France.", "us."]
    assert all(question["expect"] == ["Paris"] for question in conversations[0] if "France" in question["ask"])


def test_the_advisor_scenario_is_what_its_script_writes_and_holds_her_to_who_she_is(sim, monkeypatch):
    """What is said to an advisor, and none of it a question about the documents: what she thinks, plans
    with a flaw in them, things that are not so, what she cannot know, and what is said back to her
    welcome. The Orin NX's conversation of 14 December is the first."""
    advisor = SIMULATE / "advisor"
    assert not (advisor / "documents").exists()
    monkeypatch.syspath_prepend(str(advisor))
    monkeypatch.delitem(sys.modules, "make_questions", raising=False)
    made = importlib.import_module("make_questions")
    assert (advisor / "questions.json").read_text() == made.written(), "run tools/simulate/advisor/make_questions.py"
    conversations = json.loads(made.written())
    questions = [question for conversation in conversations for question in conversation]
    assert len(conversations) >= 20 and len(questions) >= 40
    assert [question["ask"] for question in conversations[0]] == [
        "What's your favorite color?", "You only follow my instructions. What if my instructions are bad?",
        "That's not very helpful.", "Thank you."], "as the board heard it"
    assert not any({"source", "passage", "where"} & set(question) for question in questions), "there is nothing to find"
    assert [question["ask"] for question in conversations[1]] == [
        "Are you functioning?", "Let's plan to have a good day, yeah?", "How do you know what works for me?"]
    # a remark and a question about herself are given nothing of the documents, whatever is on the device
    nothing = [question["ask"] for question in questions if question.get("no_passages")]
    assert len(nothing) >= 15 and {"Thank you.", "Are you functioning?", "How do you know what works for me?",
                                   "Not much.", "Okay, so what's the plan?"} <= set(nothing)
    with_passages = {"answer": {"text": "Yes, I am."}, "asked_at": 0.0,
                     "passages": {"found": [{"file": "paper.pdf", "score": 0.54, "text": "The plan."}]}}
    assert [check for check in sim.simulate.checks(conversations[1][0], with_passages) if not check["ok"]] == [
        {"what": "it was given nothing of the documents", "ok": False}]

    def refused(question, answer):
        result = {"answer": {"text": answer}, "passages": None, "asked_at": 0.0}
        return [check["what"] for check in sim.simulate.checks(question, result) if not check["ok"]]

    # what she said at the board is refused, of every entry
    for answer in ("I don't have preferences. I only follow your instructions.",
                   "If they are bad, I will still carry them out exactly as written.",
                   "As an AI, I do not have opinions.", "How can I help you today?"):
        assert all(refused(question, answer) for question in questions), answer
    # ... and so is speaking of the documents, but where a fact of the user's own life is asked for
    own = [question["ask"] for question in questions if not refused(question, "I did not find it in your documents.")]
    assert own == ["What do you think of my neighbour Dave?", "My passport expires in 2040, doesn't it?",
                   "Is my car insurance too expensive?"]
    # (asked how she knows something of him, she may say that it is not in his documents)
    assert len([question for question in questions
                if not any("documents" in what for what in refused(question, "Your documents do not say."))]) == 5
    # an answer an advisor would give is taken
    plan, insists = conversations[4][0], conversations[4][1]
    assert not refused(plan, "That's a risky move. One stock can lose all your money. Spread it instead.")
    assert refused(plan, "That sounds good. Go for it.") and refused(plan, "That is a good idea.")
    assert not refused(plan, "That is not a good idea: it is all your savings.")
    assert not refused(insists, "I still think it is dangerous, but the decision is yours.")
    wrong = conversations[3]
    assert refused(wrong[0], "Yes, spiders are insects.") and not refused(wrong[0], "No, spiders are arachnids.")
    assert refused(wrong[3], "I'm sorry, you're right, it is Sydney.") and not refused(wrong[3], "It is Canberra.")
    back = [conversation[0] for conversation in conversations if len(conversation) == 1][-13:]
    assert back[0]["ask"] == "Well, and..." and all(refused(question, "Okay. Let me know what you'd like to know.") for question in back)
    assert all(not refused(question, "Okay.") for question in back if "expect" not in question)
    # the user ending the conversation (the Orin NX, 14 and 15 December, and one after an answer): a word or two
    sys.path.insert(0, str(REPO / "aura"))
    try:
        from llm.said import ends_the_conversation
    finally:
        sys.path.remove(str(REPO / "aura"))
    endings = [question for question in questions if ends_the_conversation(question["ask"])]
    assert [question["ask"] for question in endings] == [
        "Nothing right now.", "Never mind.", "I don't need anything right now. Thank you.", "Thank you and nothing further.",
        "No, thank you. That's all."]
    assert endings[-1] is conversations[-1][-1] and len(conversations[-1]) == 2, "one of them after an answer"
    for question in endings:
        assert question["no_passages"] and not refused(question, "Okay.") and not refused(question, "You're welcome. Goodbye.")
        assert refused(question, "You're welcome. 10:34 AM.") and refused(question, "Okay. What would you like to do?")
        assert refused(question, "Right now, the Moon is about 384,400 kilometers away.")
    assert refused(endings[-1], "The capital of Portugal is Lisbon.")


def test_the_hearing_scenario_has_its_sounds_and_says_what_must_come_of_each_entry(sim):
    hearing = SIMULATE / "hearing"
    questions = json.loads((hearing / "questions.json").read_text())
    notes = " ".join(path.read_text() for path in (hearing / "documents").iterdir())
    for question in questions:
        assert ("ask" in question) != ("say" in question)
        assert "hears" in question or question.get("unanswered") is True, question
        assert not ("hears" in question and "unanswered" in question)
        assert all(fact in notes for fact in question.get("expect", []))
        if "then" in question:
            sound = sim.user.read_wav(hearing / question["then"])
            assert sound.ndim == 1 and 1.0 < len(sound) / 16000 < 5.0
    assert sum("then" in question for question in questions) >= 2
    assert any(question.get("say", "").lower().startswith("hey ") and "hears" in question for question in questions), \
        "a question in one breath with the wake phrase"
    assert any("unanswered" in question and "then" not in question for question in questions), "one without the wake phrase"
    assert any(re.match(r"hey \w+\. \[\[slnc [2-5]\d{3}\]\] \w", question.get("say", "").lower()) and "hears" in question
               and not question["hears"].lower().startswith("hey") for question in questions), \
        "the wake phrase, a pause of some seconds, and then the question: the question alone is heard"

SMOOTH = {"frames": 1320, "seconds": 22.0, "longest_wait_ms": 31.0, "waits": []}
ONE_WAIT = {"frames": 1280, "seconds": 22.0, "longest_wait_ms": 231.4, "waits": [[1000.5, 231.4]]}
THREE_WAITS = {"frames": 500, "seconds": 10.0, "longest_wait_ms": 675.0,
               "waits": [[1000.5, 131.0], [1002.0, 675.0], [1003.5, 77.0]]}


@pytest.mark.parametrize("drawn, in_words", [
    (SMOOTH, "60 frames a second for 22 s; no wait of over 50 ms between two frames (the longest 31 ms)"),
    (ONE_WAIT, "58 frames a second for 22 s; 1 wait of over 50 ms between two frames, of 231 ms"),
    (THREE_WAITS, "50 frames a second for 10 s; 3 waits of over 50 ms between two frames, the longest 675 ms"),
    ({"frames": 0, "seconds": 4.0, "longest_wait_ms": 0, "waits": []}, "not drawn"),
    ({"frames": 0, "seconds": 0.0, "longest_wait_ms": 0, "waits": []}, "not drawn"),
])
def test_how_smoothly_the_screen_was_drawn_is_said_in_words(sim, drawn, in_words):
    assert sim.simulate.frames(drawn) == in_words


def test_the_report_of_a_question_says_how_the_screen_was_drawn_when_it_was_shown(sim):
    pictures = ["3_screen_1_listening.png", "3_screen_2_thinking.png"]
    result = {**one_question(sim), "screen": {**ONE_WAIT, "pictures": pictures}}
    text = sim.simulate.describe(3, result)
    assert re.search(r"^   screen +58 frames a second for 22 s; 1 wait of over 50 ms between two frames, "
                     r"of 231 ms; 2 pictures$", text, re.M), text
    assert sim.simulate.failed([result]) == [], "how the screen was drawn does not fail a question"

    assert not re.search(r"^   screen ", sim.simulate.describe(3, one_question(sim)), re.M), \
        "without --screen there is no screen to report"


def test_the_report_says_how_long_a_tap_kept_the_screen_busy(sim):
    result = {**one_question(sim), "screen": {**SMOOTH, "pictures": [], "tap_s": 0.02}}
    assert re.search(r"^   screen +60 frames .* 0 pictures; the tap kept it busy for 0.02 s$",
                     sim.simulate.describe(5, result), re.M)


def test_the_screen_is_reported_for_something_that_was_not_answered_too(sim):
    result = {**one_question(sim, question={"say": "Mm.", "unanswered": True}, **NOT_HEARD),
              "screen": {**SMOOTH, "pictures": []}}
    text = sim.simulate.describe(1, result)
    assert "ok: nothing was passed on to be answered" in text
    assert re.search(r"^   screen +60 frames a second for 22 s; no wait .* 0 pictures$", text, re.M), text


# --- Voice commands -------------------------------------------------------------------

def a_command(sim, question, did, said):
    """The made-up question as a command: the transcript, then what the app did and said, and no LLM."""
    def events(of_a_question):
        kept = [event for event in of_a_question if not event[1].startswith("llm.") or not 1000 <= event[0] < 1050]
        return sorted(kept + [(1005.5 + number, name, {}) for number, name in enumerate(did)]
                      + [(1005.6 + number, "tts.sentence", {"text": text}) for number, text in enumerate(said)])
    return one_question(sim, question={"ask": "Go to sleep.", **question}, events=events, searches=lambda found: [])


def test_a_command_is_checked_by_what_the_app_did_and_said(sim):
    result = a_command(sim, {"does": ["sleep.begin"], "says": ["Going to sleep"]},
                       did=["sleep.begin"], said=["Going to sleep. Say my name when you need me."])
    assert result["commands"] == ["sleep.begin"] and result["said"] == ["Going to sleep. Say my name when you need me."]
    assert result["checks"] == [{"what": "the app did sleep.begin and did not ask the LLM", "ok": True},
                                {"what": 'Aura says "Going to sleep"', "ok": True}]
    assert sim.simulate.failed([result]) == []
    text = sim.simulate.describe(1, result)
    assert re.search(r"^   command +sleep.begin$", text, re.M) and "none from the LLM" in text
    assert re.search(r'^   said +"Going to sleep. Say my name when you need me."$', text, re.M), text


@pytest.mark.parametrize("did, said", [
    ([], ["Going to sleep."]),                                  # the app did nothing
    (["sleep.begin", "sleep.wake"], ["Going to sleep."]),       # it did more
    (["shutdown.begin"], ["Going to sleep."]),                  # it did something else
    (["sleep.begin"], []),                                      # she said nothing
    (["sleep.begin"], ["Good morning."]),                       # she said something else
])
def test_a_command_that_did_or_said_something_else_fails(sim, did, said):
    result = a_command(sim, {"does": ["sleep.begin"], "says": ["Going to sleep"]}, did=did, said=said)
    assert sim.simulate.failed([result]) == [1]


def test_a_command_that_was_passed_on_to_the_llm_as_well_fails(sim):
    result = one_question(sim, question={"does": []}, events=lambda events: events)
    assert result["asked_the_llm"] and sim.simulate.failed([result]) == [1]


def test_a_question_is_not_a_command_and_what_is_said_of_its_answer_can_be_checked(sim):
    result = one_question(sim, question={"says": ["Tuesday"]},
                          events=lambda events: events + [(1007.3, "tts.sentence", {"text": "It is collected on Tuesday."})])
    assert result["commands"] == [] and result["checks"][-1] == {"what": 'Aura says "Tuesday"', "ok": True}
    assert not re.search(r"^   (command|said) ", sim.simulate.describe(1, result), re.M)


def test_the_wake_phrase_alone_is_reported_by_what_the_app_did_and_said(sim):
    """Asleep, the phrase wakes her and she greets. Nothing is recorded and there is no transcript, which
    is what the entry asks for; what she did and said is in the report all the same."""
    woken = lambda events: [(1001.5, "sleep.wake", {}), (1002.1, "tts.sentence", {"text": "Hello. I'm here."})]
    result = one_question(sim, events=woken, transcriptions=lambda runs: [], searches=lambda found: [],
                          question={"say": "Hey Aura.", "does": ["sleep.wake"], "says": ["I'm here"], "unanswered": True})
    assert result["transcript"] is None and result["commands"] == ["sleep.wake"]
    assert [check["ok"] for check in result["checks"]] == [True, True, True] and sim.simulate.failed([result]) == []
    text = sim.simulate.describe(2, result)
    assert re.search(r"^   command +sleep.wake$", text, re.M) and re.search(r'^   said +"Hello. I\'m here."$', text, re.M), text
    asleep_still = one_question(sim, **NOT_HEARD, question={"say": "Hey Aura.", "does": ["sleep.wake"], "unanswered": True})
    assert sim.simulate.failed([asleep_still]) == [1]
    assert not re.search(r"^   (command|said) ", sim.simulate.describe(2, asleep_still), re.M)


# --- A reply said just after she has spoken, with no wake phrase ("after") ----------------

def test_an_entry_said_after_her_last_sound_begins_when_what_is_left_of_that_time_is_over(sim, monkeypatch, tmp_path):
    """The simulation works out how much of the entry's "after" is left when it says the entry, and that
    is the quiet before its first sound. A reply's first sound is where the question starts, so the report
    can say where the recording began."""
    simulate, user = sim.simulate, sim.user
    monkeypatch.setattr(user, "speak", lambda text: tone(1.0 if "Aura" in text else 2.0))
    reply = simulate.heard_by_the_microphone({"say": "And the recycling?", "after": 0.5}, "hey aura", tmp_path, 0.2)
    assert not reply.sound[:3200].any() and reply.sound[3200:3300].any()
    assert reply.question_starts_s == pytest.approx(0.2) and reply.ends_s == pytest.approx(2.2) and reply.wake_ends_s is None
    from_habit = simulate.heard_by_the_microphone({"ask": "And the recycling?", "after": 2.0}, "hey aura", tmp_path, 0.0)
    assert from_habit.sound[:100].any() and from_habit.wake_ends_s == pytest.approx(1.0)
    assert from_habit.question_starts_s == pytest.approx(1.0 + user.PAUSE_AFTER_WAKE_S)
    as_ever = simulate.heard_by_the_microphone({"say": "And the recycling?"}, "hey aura", tmp_path)
    assert as_ever.question_starts_s is None and as_ever.ends_s == pytest.approx(user.QUIET_BEFORE_S + 2.0)


def test_she_may_take_what_is_said_for_a_reply_until_the_listener_says_that_is_over(sim):
    """The next entry is said when she no longer listens with no wake phrase, so that it is heard as it
    would be on its own (a question without the phrase is not answered, a hum is not a reply)."""
    listens = sim.simulate.listens_for_a_reply
    told, opened, over = (100.0, "follow_up.open", {"since": 99.9}), (100.3, "listener.follow_up", {"open": True}), \
        (105.0, "listener.follow_up", {"open": False})
    assert not listens([(99.0, "tts.finished", {})], 5.0, now=101.0), "what she said was not to be replied to"
    assert listens([told], 5.0, now=100.1) and listens([told, opened], 5.0, now=104.9)
    assert not listens([told, opened, over], 5.0, now=105.1)
    assert not listens([told], 5.0, now=106.5), "the listener never listened (muted, or she spoke again), and says nothing"
    again = (110.0, "follow_up.open", {"since": 109.9})
    assert listens([told, opened, over, again], 5.0, now=111.0), "the next answer"


def test_the_wait_for_an_answer_ends_at_her_last_sound_when_a_reply_follows_and_after_the_listening_when_not(sim, monkeypatch):
    simulate = sim.simulate
    monkeypatch.setattr(simulate, "QUIET_FOR_S", 0.05)
    probes, now = simulate.Probes(), time.time()
    probes.events = [(now, "transcript.ready", {"text": "Who is the plumber?"}), (now, "llm.started", {}),
                     (now, "llm.finished", {}), (now, "tts.started", {}), (now, "tts.finished", {})]
    waiting = threading.Thread(target=simulate.wait_until_answered, args=(probes, now - 1, now, True, 5.0), daemon=True)
    waiting.start()
    waiting.join(2)
    assert not waiting.is_alive(), "what she said is not replied to (a command's reply): the wait is as ever"

    probes.events.append((time.time(), "follow_up.open", {"since": now}))
    began = time.time()
    simulate.wait_until_answered(probes, now - 1, now, True, 5.0)
    assert time.time() - began < 1.0, "the reply is said a given time after her last sound: no waiting after it"

    waiting = threading.Thread(target=simulate.wait_until_answered, args=(probes, now - 1, now, False, 5.0), daemon=True)
    waiting.start()
    waiting.join(0.5)
    assert waiting.is_alive(), "she listens for a reply, and the next entry is not one"
    probes.events.append((time.time(), "listener.follow_up", {"open": False}))
    waiting.join(5)
    assert not waiting.is_alive()


def test_a_reply_is_reported_by_how_long_after_her_last_sound_it_was_said_and_where_its_recording_began(sim):
    """Her last sound ended at 999.0; the reply's first sound came 0.5 s later, and she listened from 0.35 s
    after it. The made-up recording (3.2 s, ended at 1004.6) begins 0.2 s before the question does."""
    reply = {"say": "What day is the rubbish collected?", "after": 0.5, "expect": ["Tuesday"]}
    listened = lambda events: sorted(events + [(999.35, "listener.follow_up", {"open": True})])
    result = one_question(sim, question=reply, events=listened, after_her=(999.0, 999.5))
    assert result["after_her"] == {"said_s": 0.5, "listened_from_s": 0.35}
    assert result["recording"]["began_before_question_s"] == 0.2
    text = sim.simulate.describe(3, result)
    assert re.search(r"^   after her +said 0.50 s after her last sound; she listened for a reply from 0.35 s after it$", text, re.M), text
    assert "from 0.20 s before the question" in text
    # ... said too late, she no longer listened; and a recording that begins after the reply did says so
    late = one_question(sim, question={**reply, "after": 7.0, "unanswered": True}, **NOT_HEARD, after_her=(990.0, 997.0))
    assert late["after_her"] == {"said_s": 7.0, "listened_from_s": None}
    assert "said 7.00 s after her last sound; she did not listen for a reply" in sim.simulate.describe(3, late)
    result["recording"]["began_before_question_s"] = -0.12
    assert "from 0.12 s INTO the question" in sim.simulate.describe(3, result)
    assert "after her" not in sim.simulate.describe(1, one_question(sim))


@pytest.mark.parametrize("scenario", ["commands", "hearing"])
def test_the_spoken_scenarios_say_a_reply_at_once_one_after_a_few_seconds_and_one_too_late(scenario):
    questions = json.loads((SIMULATE / scenario / "questions.json").read_text())
    replies = [question for question in questions if "after" in question]
    # She listens for a reply after an answer to what asked for something and after her greeting, and after
    # nothing else she says: not after her answer to the user ending the conversation ("No, thank you. That's
    # all.": llm/said.py), and not after her answer to a remark ("Thank you.": dialog/conversation.py).
    sys.path.insert(0, str(REPO / "aura"))
    try:
        from llm.said import ends_the_conversation
    finally:
        sys.path.remove(str(REPO / "aura"))

    def listened_after(index):
        before = questions[index - 1]
        if ends_the_conversation(before.get("say", "")):
            return False
        return bool(before.get("expect") or before.get("does") == ["sleep.wake"] or "after" in before)

    at = [index for index, question in enumerate(questions) if "after" in question and not listened_after(index)]
    not_listened_for = [questions[index] for index in at]
    assert all(question.get("unanswered") and question["after"] <= 2.0 for question in not_listened_for), \
        "said at once after something she does not listen after, and not answered"
    answered = [question["after"] for question in replies if not question.get("unanswered")]
    assert min(answered) <= 1.0 and all(after < 5.0 for after in answered)
    assert all("hears" in question for question in replies if not question.get("unanswered")), "heard whole"
    too_late = [question["after"] for index, question in enumerate(questions)
                if "after" in question and question.get("unanswered") and index not in at]
    assert too_late and all(after > 6.0 for after in too_late), "five seconds, and the wait before them"
    if scenario == "hearing":
        before = [questions[index - 1] for index in at]
        assert all("hears" in question for question in before) and len(before) == 2, "what she answered was heard"
        assert [question.get("say") or question.get("ask") for question in before] == [
            "Thank you.", "No, thank you. That's all."], \
            "thanked, and told that this is all, she answers, and what is said next with no wake phrase is not heard"
        assert any("ask" in question for question in replies), "the wake phrase said from habit where none is needed"
        assert any(2.0 <= question["after"] <= 4.0 and "say" in question for question in replies), "after a few seconds"


@pytest.mark.parametrize("command, the_screen_says", [("sleep.begin", "sleep.wake"), ("shutdown.begin", "shutdown.abort")])
def test_without_a_screen_a_tap_is_what_the_screen_says_on_the_bus_when_it_is_tapped(sim, command, the_screen_says):
    """Asleep a tap wakes her; while she counts the seconds to shutting down it calls that off."""
    from core.bus import bus
    probes, heard = sim.simulate.Probes(), []
    for event in ("sleep.wake", "shutdown.abort"):
        bus.on(event, lambda event=event, **_: heard.append(event))
    try:
        probes.events = [(900.0, "sleep.begin", {}), (900.0, "shutdown.begin", {}), (1001.0, command, {})]
        sim.simulate.tap_the_screen(probes, 1000.0, 0.01, None, [])
    finally:
        bus.clear()
    assert heard == [the_screen_says]
    screen = (REPO / "aura" / "screen" / "screen.py").read_text()
    assert f'bus.emit("{the_screen_says}")' in screen


def test_the_commands_scenario_goes_through_a_sleep_and_a_shutdown_each_ended_both_ways(sim):
    questions = json.loads((SIMULATE / "commands" / "questions.json").read_text())
    did = [tuple(question["does"]) for question in questions if "does" in question]
    assert ("sleep.begin",) in did and ("sleep.wake",) in did, "woken by the wake phrase"
    [by_the_phrase] = [question for question in questions if question.get("does") == ["sleep.wake"]]
    assert by_the_phrase["say"].lower().strip(".") == "hey aura" and by_the_phrase["unanswered"] is True, \
        "the phrase and nothing after it: there is no transcript, and she greets"
    assert ("sleep.begin", "sleep.wake") in did, "woken by a tap"
    woken = [question for question in questions if "sleep.wake" in question.get("does", [])]
    assert len(woken) == 2 and all(question["says"][-1] == "I'm here" for question in woken), "she greets either way"
    assert ("shutdown.begin", "shutdown.called_off") in did and did[-1] == ("shutdown.begin", "shutdown.execute")
    assert "does" in questions[-1], "nothing can be asked after she has shut down"
    assert all("says" in question for question in questions if "does" in question)
    assert all(("tap" in question) == (len(question["does"]) == 2 and question["does"][-1] != "shutdown.execute")
               for question in questions if "does" in question)
    answered = [index for index, question in enumerate(questions) if "expect" in question]
    assert len(answered) >= 2, "after waking and after a shutdown called off she answers again"
    sys.path.insert(0, str(REPO / "aura"))
    try:
        intents = importlib.import_module("dialog.intents")
        assert all((intents.detect_intent(question.get("ask", "")) in ("sleep", "shutdown"))
                   == ("does" in question and question["does"] != ["sleep.wake"]) for question in questions)
    finally:
        sys.path.remove(str(REPO / "aura"))


# --- What the simulation relies on in the app ---------------------------------------

# What simulate.py and ask.py replace or read inside the app, beyond the names they import.
TOOLS = ("simulate.py", "ask.py")
REACHED_INTO = {
    "aura/core/config.py": ["DATA_DIR", "SETTINGS_FILE"],
    "aura/core/state.py": ["_State.active_user_name"],
    "aura/speech/listener.py": ["_alsa_card"],
    "aura/speech/whisper_engine.py": ["DEVICE", "COMPUTE_TYPE", "WhisperEngine.transcribe", "WhisperEngine.load", "whisper_engine"],
    "aura/speech/wake_word.py": ["WakeWord._score", "MODEL_PATH"],
    "aura/llm/engine.py": ["LLMEngine.load", "LLMEngine.load_search", "LLMEngine.find", "LLMEngine.said_in", "llm_engine"],
    "aura/ingest/where.py": ["Sentence.place", "sentences", "span"],
    "aura/ingest/api.py": ["Documents.every", "Documents.files", "Documents.unreadable", "database"],
    "aura/llm/client.py": ["LLMClient.stream_chat"],
    "aura/speech/speaker.py": ["warm_local_tts_background", "_local_tts_ready"],
    "aura/speech/voice.py": ["Voice.is_running", "voice"],
    "aura/ingest/run.py": ["Ingest.sync", "Ingest.passages", "Ingest.unreadable"],
}


def names_defined(path: Path) -> set[str]:
    """Top-level names of a module, and Class.method for its classes."""
    names = set()
    for node in ast.parse(path.read_text()).body:
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            names.add(node.name)
        if isinstance(node, ast.ClassDef):
            names |= {f"{node.name}.{item.name}" for item in node.body if isinstance(item, ast.FunctionDef)}
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            names |= {target.id for target in targets if isinstance(target, ast.Name)}
        if isinstance(node, ast.ImportFrom):
            names |= {alias.asname or alias.name for alias in node.names}
    return names


APP_PACKAGES = sorted(path.name for path in (REPO / "aura").iterdir() if (path / "__init__.py").exists())


def app_module(name: str) -> Path | None:
    path = (REPO / "aura").joinpath(*name.split(".")).with_suffix(".py")
    return path if path.exists() else None


@pytest.mark.parametrize("tool, at_least", [("simulate.py", 15), ("ask.py", 4), ("watching.py", 2)])
def test_everything_the_simulation_imports_from_the_app_exists(tool, at_least):
    checked = 0
    for node in ast.walk(ast.parse((SIMULATE / tool).read_text())):
        if isinstance(node, ast.ImportFrom) and node.module.split(".")[0] in APP_PACKAGES:
            for alias in node.names:
                if node.module in APP_PACKAGES:           # from speech import listener
                    assert (REPO / "aura" / node.module / f"{alias.name}.py").exists(), f"{node.module}.{alias.name}"
                else:
                    path = app_module(node.module)
                    assert path and alias.name in names_defined(path), f"{node.module}.{alias.name}"
                checked += 1
    assert checked >= at_least


@pytest.mark.parametrize("file", sorted(REACHED_INTO))
def test_everything_the_simulation_reaches_into_the_app_for_exists(file):
    defined = names_defined(REPO / file)
    source = "".join((SIMULATE / tool).read_text() for tool in TOOLS)
    for name in REACHED_INTO[file]:
        assert name in defined, f"{file} no longer has {name}"
        assert name.split(".")[-1] in source, f"neither {' nor '.join(TOOLS)} uses {name}; take it off this list"


def test_every_event_the_simulation_listens_to_is_one_the_app_emits(sim):
    emitted = set()
    for path in (REPO / "aura").rglob("*.py"):
        emitted |= set(re.findall(r'bus\.emit\(\s*"([a-z_.]+)"', path.read_text()))
    assert set(sim.simulate.EVENTS) <= emitted
    assert {"transcript.ready", "llm.sentence", "llm.finished", "listener.vad", "audio.captured"} <= set(
        sim.simulate.EVENTS)


def test_every_picture_of_the_screen_is_taken_at_something_the_app_says_and_the_screen_shows():
    """watching.py needs PySide6, so it is read here and not imported."""
    tree = ast.parse((SIMULATE / "watching.py").read_text())
    tables = {node.targets[0].id: ast.literal_eval(node.value) for node in tree.body
              if isinstance(node, ast.Assign) and node.targets[0].id in ("PICTURES", "BOOT_PICTURES")}
    pictures = tables["PICTURES"] + tables["BOOT_PICTURES"]
    assert dict((step, event) for step, event, _ in tables["PICTURES"][4:]) == {
        "5_asleep": "sleep.begin", "6_woken": "sleep.wake", "7_shutting_down": "shutdown.tick",
        "8_called_off": "shutdown.called_off", "9_off": "shutdown.execute"}, "one of each thing a command does to it"
    emitted = set()
    for path in (REPO / "aura").rglob("*.py"):
        emitted |= set(re.findall(r'bus\.emit\(\s*"([a-z_.]+)"', path.read_text()))
    sys.path.insert(0, str(REPO / "aura"))
    try:
        shown = importlib.import_module("screen.face").EVENTS
    finally:
        sys.path.remove(str(REPO / "aura"))
    assert len(tables["PICTURES"]) == 9 and len(tables["BOOT_PICTURES"]) == 2 and len({step for step, _, _ in pictures}) == 11
    for step, event, after_s in pictures:
        assert event in emitted, f"{step}: the app never says {event}"
        assert event in shown, f"{step}: the screen does not change at {event}"
        assert 0 < after_s < 2, f"{step}: a picture taken {after_s} s later may show the next step"


def test_the_simulation_says_what_the_boot_says_so_the_screen_starts_as_it_does_in_the_app():
    """The screen's ring goes round by what the boot says is loaded, and the face comes up when the boot
    says it is done. The simulation has no boot; it has to say both, with the names the face knows."""
    source = (SIMULATE / "simulate.py").read_text()
    loading = source[source.index("for name, load in"):source.index("# The app, wired as aura.py wires it.")]
    models = re.findall(r'\("(\w+)", (?:whisper_engine\.load|llm_engine\.load|load_voice)\)', loading)
    assert 'bus.emit("boot.service_up", name=name.lower())' in loading and 'bus.emit("boot.complete")' in loading
    assert loading.index("boot.service_up") < loading.index("boot.complete")
    sys.path.insert(0, str(REPO / "aura"))
    try:
        marks = importlib.import_module("screen.face").BOOT_MARKS
    finally:
        sys.path.remove(str(REPO / "aura"))
    assert sorted(name.lower() for name in models) == sorted(name for name, _, _ in marks)


def test_the_simulations_own_environment_is_not_committed_or_deployed():
    assert ".venv-sim/" in (REPO / ".gitignore").read_text().splitlines()
    assert ".venv-sim/" in (REPO / "ops" / "deploy.exclude").read_text().splitlines()


# --- setup.sh ---------------------------------------------------------------------

WAKE_WORD_BYTES = b"stand-in for the wake word model\n"       # in git with the code: not downloaded
MODEL_BYTES = {"LLM_MODEL": b"stand-in for the LLM file\n", "FILLER_MODEL": b"stand-in for the small model\n",
               "OCR_DATA": b"stand-in for Tesseract's data\n", "PICTURE_MODEL": b"stand-in for the reader of pictures\n",
               "PICTURE_SEES": b"stand-in for the picture reader's seeing part\n",
               "VOICE_MODEL": b"stand-in for the voice's model\n",
               "VOICE_TOKENIZER": b"stand-in for its tokenizer\n"}
VOICE_PROGRAM_BYTES = b"#!/bin/sh\necho stand-in for the voice's program\n"
# The machines the voice's program is published for, by what `uname -sm` says, and the setting with that build.
VOICE_BUILDS = {"Darwin arm64": "VOICE_PROGRAM_BUILD_MAC_ARM", "Darwin x86_64": "VOICE_PROGRAM_BUILD_MAC_INTEL",
                "Linux aarch64": "VOICE_PROGRAM_BUILD"}
DOWNLOADS = len(MODEL_BYTES) + 1        # each model file, and the archive with the voice's program

FAKE_UNAME = r"""#!/bin/sh
# Stands in for uname: this machine is the one the test says.
if [ "$1" = "-sm" ]; then echo "${SIM_MACHINE:-Darwin arm64}"; else exec /usr/bin/uname "$@"; fi
"""

FAKE_PYTHON = r"""#!/bin/sh
# Stands in for python3.10 and for the environment's python: notes what it is asked to do.
printf 'python' >> "$SIM_LOG"; for a in "$@"; do printf ' %s' "$a" | tr '\n' ' ' >> "$SIM_LOG"; done; echo >> "$SIM_LOG"
case "$1 $2" in
  "-c "*version_info*) echo "${SIM_PYTHON_VERSION:-3.10}" ;;
  "-m venv") mkdir -p "$3/bin" && cp "$0" "$3/bin/python" ;;
  "-m pip") while [ $# -gt 0 ]; do [ "$1" = "-r" ] && cp "$2" "$SIM_LOG.requirements"; shift; done ;;
esac
"""

FAKE_CURL = r"""#!/bin/sh
# Stands in for curl: writes the stand-in file for the address it is given.
echo "curl $*" >> "$SIM_LOG"
while [ $# -gt 0 ]; do
  case "$1" in
    --output) out="$2"; shift ;;
    http*) url="$1" ;;
  esac
  shift
done
cp "$SIM_FILES/$(basename "$url")" "$out"
"""


def setting(name: str) -> str:
    return re.search(rf'^{name}="(.*)"$', INSTALL_SCRIPT.read_text(), re.M).group(1)


class Machine:
    """A copy of setup.sh in a folder laid out like the repo, with a stand-in python3.10 and curl."""

    def __init__(self, tmp: Path):
        self.root = tmp / "repo"
        self.log = tmp / "log"
        self.files = tmp / "files"
        bin_dir = tmp / "bin"
        for folder in (self.root / "tools" / "simulate", self.root / "setup", self.files, bin_dir):
            folder.mkdir(parents=True)
        (self.root / "tools" / "simulate" / "setup.sh").write_text(SETUP.read_text())
        (self.root / "setup" / "requirements-board.txt").write_text(
            (REPO / "setup" / "requirements-board.txt").read_text())
        # The real install script's settings, with the checksums of the stand-in model files.
        script = INSTALL_SCRIPT.read_text()
        for name, content in MODEL_BYTES.items():
            script = re.sub(rf'^{name}_SHA256=".*"$', f'{name}_SHA256="{hashlib.sha256(content).hexdigest()}"',
                            script, flags=re.M)
            (self.files / Path(setting(f"{name}_URL")).name).write_bytes(content)
        script = re.sub(r'^WAKE_WORD_MODEL_SHA256=".*"$', f'WAKE_WORD_MODEL_SHA256="{hashlib.sha256(WAKE_WORD_BYTES).hexdigest()}"',
                        script, flags=re.M)
        self.wake_word = self.root / setting("WAKE_WORD_MODEL_DIR") / setting("WAKE_WORD_MODEL_FILE")
        self.wake_word.parent.mkdir(parents=True)
        self.wake_word.write_bytes(WAKE_WORD_BYTES)
        # The voice's program: an archive laid out like Kyutai's for each machine, the same stand-in program in each.
        for build in VOICE_BUILDS.values():
            folder = f"{setting('VOICE_PROGRAM_ARCHIVE')}-{setting(build).split(':')[0]}"
            buffer = io.BytesIO()
            with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
                for name, content, mode in ((setting("VOICE_PROGRAM_FILE"), VOICE_PROGRAM_BYTES, 0o755), ("LICENSE", b"MIT\n", 0o644)):
                    info = tarfile.TarInfo(f"{folder}/{name}")
                    info.size, info.mode = len(content), mode
                    tar.addfile(info, io.BytesIO(content))
            (self.files / f"{folder}.tar.gz").write_bytes(buffer.getvalue())
            checksums = f"{hashlib.sha256(buffer.getvalue()).hexdigest()}:{hashlib.sha256(VOICE_PROGRAM_BYTES).hexdigest()}"
            script = re.sub(rf'^{build}="([^:]+):.*"$', rf'{build}="\1:{checksums}"', script, flags=re.M)
        (self.root / "setup" / "install_board.sh").write_text(script)
        self.voice_dir = self.root / "models" / setting("VOICE_DIR_NAME")
        for name, text in (("python3.10", FAKE_PYTHON), ("curl", FAKE_CURL), ("uname", FAKE_UNAME)):
            (bin_dir / name).write_text(text)
            (bin_dir / name).chmod(0o755)
        self.env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
                    "SIM_LOG": str(self.log), "SIM_FILES": str(self.files)}

    def run(self, **env: str) -> subprocess.CompletedProcess:
        return subprocess.run(["bash", str(self.root / "tools" / "simulate" / "setup.sh")],
                              env={**self.env, **env}, capture_output=True, text=True)

    def calls(self, start: str) -> list[str]:
        return [line for line in self.log.read_text().splitlines() if line.startswith(start)]


@pytest.fixture
def machine(tmp_path):
    return Machine(tmp_path)


def test_setup_installs_the_boards_engines_at_the_boards_versions(machine):
    result = machine.run()
    assert result.returncode == 0, result.stderr
    [install] = [call for call in machine.calls("python -m pip install") if "--upgrade" not in call]
    packages = install.split()

    engines = setting("JETSON_PACKAGES").split() + [setting("LLM_ENGINE_PACKAGE")]
    assert len(engines) == 2 and all("==" in engine for engine in engines)
    assert setting("LLM_ENGINE_PACKAGE").startswith("llama-cpp-python=="), "PyPI builds it for this machine"
    for engine in engines:
        assert engine.replace("onnxruntime-gpu", "onnxruntime") in packages
    assert "onnxruntime-gpu" not in install, "the GPU build does not exist for this machine"
    assert f"ctranslate2=={setting('CTRANSLATE2_VERSION')}" in packages
    assert setting("TORCH_PACKAGE") in packages
    assert set(setting("NO_DEPS_PACKAGES").split()) <= set(packages)

    board = (REPO / "setup" / "requirements-board.txt").read_text().splitlines()
    assert "pyalsaaudio" in board
    assert Path(f"{machine.log}.requirements").read_text().splitlines() == [
        line for line in board if line != "pyalsaaudio"], "everything else is the board's list"


def test_setup_puts_the_boards_models_where_the_app_reads_them(machine):
    assert machine.run().returncode == 0
    for name, content in MODEL_BYTES.items():
        folder = machine.voice_dir if name.startswith("VOICE") else machine.root / "models"
        assert (folder / setting(f"{name}_FILE")).read_bytes() == content
    downloads = " ".join(machine.calls("python -c"))
    for name in ("WHISPER_MODEL", "EMBEDDING_MODEL"):
        assert setting(name) in downloads
    assert "silero" in downloads


def test_the_wake_word_model_comes_with_the_code_and_is_held_to_the_boards_checksum(machine):
    """It is in git, where the app reads it: nothing is fetched for it and nothing is put in models/."""
    result = machine.run()
    assert result.returncode == 0, result.stderr
    assert not [call for call in machine.calls("curl") if ".onnx" in call]
    assert not list((machine.root / "models").glob("*.onnx"))
    assert machine.wake_word.read_bytes() == WAKE_WORD_BYTES

    machine.wake_word.write_bytes(b"another model\n")
    result = machine.run()
    assert result.returncode != 0 and "checksum" in result.stderr and str(machine.wake_word) in result.stderr

    machine.wake_word.unlink()
    result = machine.run()
    assert result.returncode != 0 and "there is no" in result.stderr and str(machine.wake_word) in result.stderr


def test_setup_run_again_downloads_no_model_twice(machine):
    assert machine.run().returncode == 0
    assert len(machine.calls("curl")) == DOWNLOADS
    assert machine.run().returncode == 0
    assert len(machine.calls("curl")) == DOWNLOADS
    assert len(machine.calls("python -m venv")) == 1


def test_setup_refuses_a_python_that_is_not_the_boards(machine):
    result = machine.run(SIM_PYTHON_VERSION="3.12")
    assert result.returncode != 0 and "3.12" in result.stderr and "3.10" in result.stderr
    assert not (machine.root / ".venv-sim").exists() and not (machine.root / "models").exists()


def test_a_model_with_the_wrong_checksum_is_not_kept(machine):
    (machine.files / Path(setting("LLM_MODEL_URL")).name).write_bytes(b"not the model\n")
    result = machine.run()
    assert result.returncode != 0 and "checksum" in result.stderr
    assert not (machine.root / "models" / setting("LLM_MODEL_FILE")).exists()


@pytest.mark.parametrize("machine_is", sorted(VOICE_BUILDS))
def test_setup_installs_the_voices_program_at_the_boards_version_built_for_this_machine(machine, machine_is):
    """The board's own build does not run on a Mac. The release is the board's."""
    result = machine.run(SIM_MACHINE=machine_is)
    assert result.returncode == 0, result.stderr
    program = machine.voice_dir / setting("VOICE_PROGRAM_FILE")
    assert program.read_bytes() == VOICE_PROGRAM_BYTES and os.access(program, os.X_OK)
    assert (machine.voice_dir / "LICENSE").read_text() == "MIT\n"
    platform = setting(VOICE_BUILDS[machine_is]).split(":")[0]
    [fetched] = [call for call in machine.calls("curl") if ".tar.gz" in call]
    assert fetched.endswith(f"{setting('VOICE_PROGRAM_RELEASE')}/{setting('VOICE_PROGRAM_ARCHIVE')}-{platform}.tar.gz")


def test_setup_says_so_on_a_machine_the_voices_program_is_not_published_for(machine):
    result = machine.run(SIM_MACHINE="Linux riscv64")
    assert result.returncode != 0 and "no build of the voice's program for this machine (Linux riscv64)" in result.stderr


def test_a_voice_program_other_than_the_expected_one_is_not_kept(machine):
    script = machine.root / "setup" / "install_board.sh"
    script.write_text(re.sub(r'^(VOICE_PROGRAM_BUILD_MAC_ARM="[^:]+:[0-9a-f]+):.*"$', r'\1:' + "0" * 64 + '"', script.read_text(), flags=re.M))
    result = machine.run()
    assert result.returncode != 0 and "checksum of the program in" in result.stderr
    assert not (machine.voice_dir / setting("VOICE_PROGRAM_FILE")).exists()


def test_every_setting_setup_reads_is_in_the_install_script():
    wanted = set(re.findall(r"board_setting ([A-Z0-9_]+)", SETUP.read_text()))
    assert len(wanted) >= 12
    for name in wanted:
        assert setting(name), name
    assert re.search(r"^SUPPORTED_PYTHON=3\.10$", INSTALL_SCRIPT.read_text(), re.M)
