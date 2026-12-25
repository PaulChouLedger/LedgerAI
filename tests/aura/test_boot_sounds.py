"""The boot's sounds are as loud as the user has set (aura/boot/, with aura/speech/volume.py).

The boot plays its lines itself (BootMic.play_prompt, aura/boot/voice_capture.py), not through the
speaker, and its music (BootOrchestrator._start_music). The volume is in the samples of each, at the
level that holds as the sound begins.

BootMic is run for real. The stand-ins are the loudspeaker (the simulation's `aplay`, which takes as
long as the sound lasts and keeps what it played) and `ffmpeg`, which decodes the boot's MP3s: one
that notes what it was asked and gives a tenth of a second of silence. The music is started by the
orchestrator, which these tests do not run: its ffmpeg command is read.
"""

from __future__ import annotations

import ast
import json
import os
import sys
import threading
import time
import wave
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[2]
STAND_INS = REPO / "tools" / "simulate" / "bin"

FFMPEG = '''#!/bin/sh
echo "$*" >> "$(dirname "$0")/asked"
head -c 19200 /dev/zero
'''


def under(level: int) -> float:
    """What a sound's samples are multiplied by at `level` of the volume: ten decibels less for each halving."""
    return 10 ** (-10 / 20 * np.log2(100 / level)) if level else 0.0


def line(path: Path, seconds: float = 0.4, rate: int = 24000, channels: int = 1, width: int = 2) -> str:
    """A WAV file with a tone in it; with two channels, the second is half as high as the first."""
    samples = (0.3 * np.sin(2 * np.pi * 330 * np.arange(int(rate * seconds)) / rate) * 32767).astype(np.int16)
    if channels == 2:
        samples = np.stack([samples, samples // 2], axis=1).reshape(-1)
    with wave.open(str(path), "wb") as file:
        file.setnchannels(channels), file.setsampwidth(width), file.setframerate(rate)
        file.writeframes(samples.tobytes() if width == 2 else bytes(samples.size))
    return str(path)


def in_the_file(path: str) -> np.ndarray:
    with wave.open(path) as file:
        return np.frombuffer(file.readframes(file.getnframes()), dtype=np.int16) / 32767


@pytest.fixture
def boot(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(REPO / "aura"))
    for name in [name for name in sys.modules if name.split(".")[0] in ("core", "speech", "boot")]:
        monkeypatch.delitem(sys.modules, name)
    played, programs = tmp_path / "played", tmp_path / "bin"
    played.mkdir(), programs.mkdir()
    (programs / "ffmpeg").write_text(FFMPEG)
    (programs / "ffmpeg").chmod(0o755)
    monkeypatch.setenv("PATH", f"{programs}{os.pathsep}{STAND_INS}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("AURA_SIM_PLAYED", str(played))
    import core.config
    monkeypatch.setattr(core.config, "SETTINGS_FILE", tmp_path / "app_settings.json")   # this test's settings, not the repo's
    from boot.voice_capture import BootMic
    from core.bus import bus
    from core.state import state

    class Boot:
        mic = BootMic()

        def the_volume_is(self, level: int) -> None:
            """As the settings keep it from the last time the app ran."""
            state.volume = level

        def the_user_sets_the_volume(self, level: int) -> None:
            from speech.volume import Volume
            Volume()
            bus.emit("volume.set", level=level)

        def plays(self, path: str, limit: float = 5.0) -> None:
            """A line, to its end."""
            self.mic.play_prompt(path)
            self.mic.wait_for_prompt(timeout=limit)

        def sounds(self) -> list[dict]:
            """What the loudspeaker played, in order, with its samples (of full scale, channel beside channel)."""
            heard = []
            for about in played.glob("*.json"):
                sound = json.loads(about.read_text())
                pcm = about.with_suffix(".pcm").read_bytes()
                sound["seconds"] = len(pcm) / (sound["rate"] * sound["channels"] * 2)
                sound["samples"] = np.frombuffer(pcm[:len(pcm) - len(pcm) % 2], dtype=np.int16) / 32767
                heard.append(sound)
            return sorted(heard, key=lambda sound: sound["started"])

        def ffmpeg_was_asked(self) -> list[str]:
            asked = programs / "asked"
            return asked.read_text().splitlines() if asked.exists() else []

    yield Boot()
    bus.clear()


def test_at_the_loudest_a_line_is_played_as_it_is_in_its_file(boot, tmp_path):
    intro = line(tmp_path / "intro.wav")
    boot.the_volume_is(100)
    began = time.monotonic()
    boot.plays(intro)
    assert 0.3 < time.monotonic() - began < 2.0, "it takes as long as it lasts"
    [sound] = boot.sounds()
    assert (sound["rate"], sound["channels"]) == (24000, 1) and np.array_equal(sound["samples"], in_the_file(intro))


@pytest.mark.parametrize("level", [75, 50, 25, 5])
def test_a_line_is_as_loud_as_the_user_has_set(boot, tmp_path, level):
    intro = line(tmp_path / "intro.wav")
    boot.the_volume_is(level)
    boot.plays(intro)
    [sound] = boot.sounds()
    assert sound["seconds"] == pytest.approx(0.4, abs=0.001)
    assert np.abs(sound["samples"] - in_the_file(intro) * under(level)).max() <= 0.51 / 32767


def test_at_nothing_a_line_is_silence_and_takes_as_long(boot, tmp_path):
    boot.the_volume_is(0)
    boot.plays(line(tmp_path / "intro.wav"))
    [sound] = boot.sounds()
    assert sound["seconds"] == pytest.approx(0.4, abs=0.001) and not sound["samples"].any()


def test_a_line_with_two_channels_is_played_with_both(boot, tmp_path):
    chime = line(tmp_path / "chime.wav", rate=48000, channels=2)
    boot.the_volume_is(50)
    boot.plays(chime)
    [sound] = boot.sounds()
    assert (sound["rate"], sound["channels"]) == (48000, 2)
    assert np.abs(sound["samples"] - in_the_file(chime) * under(50)).max() <= 0.51 / 32767


def test_the_level_is_the_one_that_holds_as_the_line_begins(boot, tmp_path):
    intro = line(tmp_path / "intro.wav")
    boot.the_volume_is(100)
    boot.the_user_sets_the_volume(25)
    boot.plays(intro)
    [sound] = boot.sounds()
    assert np.abs(sound["samples"] - in_the_file(intro) * under(25)).max() <= 0.51 / 32767


def test_a_line_that_is_stopped_ends_there(boot, tmp_path):
    boot.the_volume_is(50)
    boot.mic.play_prompt(line(tmp_path / "long.wav", seconds=3.0))
    time.sleep(0.6)
    boot.mic.stop_prompt()
    time.sleep(0.5)
    [sound] = boot.sounds()
    assert 0.2 < sound["seconds"] < 1.5
    assert not [thread for thread in threading.enumerate() if thread.name == "boot-prompt"], "nothing is left giving it sound"


def test_a_line_that_is_not_16_bit_is_not_played_and_the_log_says_why(boot, tmp_path, capsys):
    boot.the_volume_is(50)
    boot.plays(line(tmp_path / "old.wav", width=1))
    assert boot.sounds() == []
    assert "[boot_mic] Playback error: its samples are 8-bit, not 16-bit" in capsys.readouterr().out


@pytest.mark.parametrize("level, volume", [(100, "1.0000"), (50, "0.3162"), (0, "0.0000")])
def test_an_mp3_is_turned_down_by_ffmpeg_as_it_decodes_it(boot, tmp_path, level, volume):
    (tmp_path / "question.mp3").write_bytes(b"not looked at by the stand-in")
    boot.the_volume_is(level)
    boot.plays(str(tmp_path / "question.mp3"))
    [asked] = boot.ffmpeg_was_asked()
    assert f"-af volume={volume} " in asked and asked.startswith(f"-i {tmp_path / 'question.mp3'} ")
    [sound] = boot.sounds()
    assert (sound["rate"], sound["channels"], sound["seconds"]) == (48000, 2, pytest.approx(0.1))


@pytest.mark.parametrize("file", ["boot/orchestrator.py", "boot/voice_capture.py"])
def test_every_ffmpeg_the_boot_runs_is_given_the_volume(file):
    """The music is the orchestrator's (_start_music), decoded by ffmpeg and piped to aplay."""
    source = (REPO / "aura" / file).read_text()
    commands = [node for node in ast.walk(ast.parse(source))
                if isinstance(node, ast.List) and node.elts
                and isinstance(node.elts[0], ast.Constant) and node.elts[0].value == "ffmpeg"]
    assert len(commands) == 1
    arguments = [ast.get_source_segment(source, element) for element in commands[0].elts]
    assert arguments[arguments.index('"-af"') + 1].startswith('f"volume={gain():.4f}')
    assert "from speech.volume import gain" in source


def spoken(path: Path, said_s: float, quiet_s: float, rate: int = 24000) -> str:
    """A line as the voice makes one: a tone for `said_s`, then `quiet_s` of what is nearly silence."""
    t = np.arange(int(rate * said_s)) / rate
    said = 0.3 * np.sin(2 * np.pi * 330 * t)
    quiet = 0.002 * np.sin(2 * np.pi * 330 * np.arange(int(rate * quiet_s)) / rate)
    samples = (np.concatenate([said, quiet]) * 32767).astype(np.int16)
    with wave.open(str(path), "wb") as file:
        file.setnchannels(1), file.setsampwidth(2), file.setframerate(rate)
        file.writeframes(samples.tobytes())
    return str(path)


def test_what_follows_a_line_waits_for_its_last_sound_and_not_for_the_quiet_after_it(boot, tmp_path):
    """The boot's music followed the quiet at the end of her line, and aplay's end: 2.1 s after
    her last word on the Orin NX (25 December)."""
    from boot.voice_capture import AFTER_HER_LAST_SOUND_S
    boot.the_volume_is(100)
    began = time.monotonic()
    boot.mic.play_prompt(spoken(tmp_path / "intro.wav", said_s=0.5, quiet_s=1.5))
    boot.mic.wait_until_said(timeout=5.0)
    waited = time.monotonic() - began
    assert AFTER_HER_LAST_SOUND_S <= 0.2
    assert 0.5 <= waited < 1.4, f"waited {waited:.2f} s for a line said in 0.5 s and played in 2"
    boot.mic.wait_for_prompt(timeout=5.0)
    [sound] = boot.sounds()
    assert sound["seconds"] == pytest.approx(2.0, abs=0.001), "the line is played whole all the same"


def test_a_line_that_is_all_sound_is_waited_for_to_its_end(boot, tmp_path):
    boot.the_volume_is(50)
    began = time.monotonic()
    boot.mic.play_prompt(spoken(tmp_path / "intro.wav", said_s=0.6, quiet_s=0.0))
    boot.mic.wait_until_said(timeout=5.0)
    assert time.monotonic() - began >= 0.6


def test_a_line_whose_end_is_not_known_is_waited_for_until_its_player_ends(boot, tmp_path):
    (tmp_path / "question.mp3").write_bytes(b"not looked at by the stand-in")
    boot.the_volume_is(100)
    boot.mic.play_prompt(str(tmp_path / "question.mp3"))
    boot.mic.wait_until_said(timeout=5.0)
    assert boot.mic._play_proc.poll() is not None, "an MP3's end is not read: its player is waited for"


def test_the_boots_music_begins_where_it_can_be_heard():
    """AuraIntro.mp3 is barely there for its first 2.5 s; ffmpeg is told where to begin, before the file."""
    source = (REPO / "aura" / "boot" / "orchestrator.py").read_text()
    start_music = source[source.index("def _start_music"):source.index("def _alsa_set_vol")]
    assert '"ffmpeg", "-ss", f"{MUSIC_FROM_S}", "-i", path' in start_music
    assert "afade=t=in:d={MUSIC_FADE_IN_S}" in start_music
    assert "MUSIC_FROM_S = 5.0" in source
