"""The silence that keeps the loudspeaker awake (aura/speech/loudspeaker.py).

The puck's loudspeaker brings its loudness up over half a second each time its sound card is
opened, so every sentence began softly. The app keeps the card open by playing silence to it.
Here `aplay` is a script that writes down what it was asked and does what the test says.
"""

from __future__ import annotations

import os
import re
import stat
import sys
import time
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture
def module(monkeypatch):
    monkeypatch.syspath_prepend(str(REPO / "aura"))
    for name in [name for name in sys.modules if name.split(".")[0] in ("core", "speech")]:
        monkeypatch.delitem(sys.modules, name)
    from speech import loudspeaker as module
    monkeypatch.setattr(module, "AGAIN_AFTER_S", 0.2)
    yield module
    module.loudspeaker.stop()


def aplay_that(monkeypatch, folder: Path, does: str) -> Path:
    """Put an `aplay` first on PATH that adds its arguments to a file, one line a start, and
    then does what `does` says. Returns the file."""
    asked = folder / "asked"
    program = folder / "bin" / "aplay"
    program.parent.mkdir()
    program.write_text(f'#!/bin/sh\necho "$@" >> "{asked}"\n{does}\n')
    program.chmod(program.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{program.parent}{os.pathsep}{os.environ['PATH']}")
    return asked


def wait_until(happened, limit: float = 5.0) -> None:
    began = time.time()
    while not happened():
        assert time.time() - began < limit, "it did not happen"
        time.sleep(0.02)


def starts(asked: Path) -> list[str]:
    return asked.read_text().splitlines() if asked.exists() else []


def test_silence_is_played_to_the_loudspeaker_until_it_is_stopped(module, monkeypatch, tmp_path, capsys):
    asked = aplay_that(monkeypatch, tmp_path, "exec sleep 30")
    module.loudspeaker.keep_awake()
    wait_until(lambda: module.loudspeaker.awake() and starts(asked))
    from core.config import playback_device
    assert starts(asked) == [f"-q -D {playback_device()} -f S16_LE -r 48000 -c 2 /dev/zero"], \
        "silence in the card's own format, to the name everything else is played to"
    wait_until(lambda: "[loudspeaker] Kept awake" in capsys.readouterr().out)
    module.loudspeaker.stop()
    assert not module.loudspeaker.awake()
    time.sleep(0.5)
    assert len(starts(asked)) == 1, "stopped, it is not started again"


def test_asked_twice_it_plays_one_silence(module, monkeypatch, tmp_path):
    asked = aplay_that(monkeypatch, tmp_path, "exec sleep 30")
    module.loudspeaker.keep_awake()
    module.loudspeaker.keep_awake()
    wait_until(lambda: module.loudspeaker.awake() and starts(asked))
    time.sleep(0.3)
    assert len(starts(asked)) == 1


def test_a_silence_that_ends_is_started_again_and_the_log_says_why_once(module, monkeypatch, tmp_path, capsys):
    """The loudspeaker unplugged, say: aplay ends, and goes on ending until it is back."""
    asked = aplay_that(monkeypatch, tmp_path, 'echo "aplay: main:831: audio open error: No such device" >&2; exit 1')
    # On a Mac with a load of seven the stand-in, a shell that writes a line and ends, was once still
    # running 0.15 s after its start, and the loudspeaker said the card was open. How long an aplay that
    # cannot open the card takes to end is the board's, and not what is tested here.
    monkeypatch.setattr(module, "OPEN_AFTER_S", 3.0)
    module.loudspeaker.keep_awake()
    # The start is written before aplay ends. Awake is "that process has not
    # ended", so the third start can be counted while it is still alive.
    wait_until(lambda: len(starts(asked)) >= 3 and not module.loudspeaker.awake())
    assert not module.loudspeaker.awake()
    module.loudspeaker.stop()
    lines = [line for line in capsys.readouterr().out.splitlines() if line.startswith("[loudspeaker]")]
    assert len(lines) == 1 and "ended (exit 1)" in lines[0] and "audio open error: No such device" in lines[0]


def test_the_card_is_open_once_the_silence_has_lasted_and_says_for_how_long(module, monkeypatch, tmp_path):
    """Her first line is given to the loudspeaker when its card has been open long enough to be loud."""
    aplay_that(monkeypatch, tmp_path, "exec sleep 30")
    assert module.loudspeaker.open_for() == 0.0
    began = time.monotonic()            # before the card is opened: it counts from a moment inside keep_awake()
    module.loudspeaker.keep_awake()
    assert module.loudspeaker.wait_until_open(for_s=0.4, within_s=5.0)
    assert 0.4 <= time.monotonic() - began < 2.0 and module.loudspeaker.open_for() >= 0.4
    assert module.loudspeaker.wait_until_open(), "open now: nothing to wait for"
    module.loudspeaker.stop()
    assert module.loudspeaker.open_for() == 0.0 and not module.loudspeaker.wait_until_open(within_s=0.2)


def test_a_card_that_cannot_be_opened_is_not_open(module, monkeypatch, tmp_path):
    aplay_that(monkeypatch, tmp_path, 'echo "audio open error: Device or resource busy" >&2; exit 1')
    module.loudspeaker.keep_awake()
    began = time.monotonic()
    assert not module.loudspeaker.wait_until_open(within_s=0.6)
    assert 0.6 <= time.monotonic() - began < 2.0 and module.loudspeaker.open_for() == 0.0


def test_nothing_waits_for_a_silence_nobody_asked_for(module):
    began = time.monotonic()
    assert not module.loudspeaker.wait_until_open(for_s=0.7, within_s=8.0)
    assert time.monotonic() - began < 0.5


def test_a_card_that_is_somebody_elses_at_the_start_is_tried_again_soon(module, monkeypatch, tmp_path, capsys):
    """On the Orin NX PulseAudio kept the card for five seconds from the app's start; tried again
    every two seconds, the silence had it after four, and her first line waits for it."""
    monkeypatch.setattr(module, "AGAIN_AFTER_S", 30.0)
    monkeypatch.setattr(module, "OPEN_AFTER_S", 0.75)       # the stand-in is a shell: see the test above
    free = tmp_path / "free"
    asked = aplay_that(monkeypatch, tmp_path, f'[ -e "{free}" ] && exec sleep 30\n'
                       'echo "aplay: main:831: audio open error: Device or resource busy" >&2; exit 1')
    module.loudspeaker.keep_awake()
    wait_until(lambda: len(starts(asked)) >= 3)
    assert module.loudspeaker.open_for() == 0.0
    free.touch()
    assert module.loudspeaker.wait_until_open(within_s=3.0), "tried again within a moment, not after thirty seconds"
    lines = [line for line in capsys.readouterr().out.splitlines() if line.startswith("[loudspeaker]")]
    assert len(lines) == 2 and "Device or resource busy" in lines[0], lines
    assert re.fullmatch(r"\[loudspeaker\] Kept awake: silence is played to .*, \d+\.\d s after the card first "
                        r"could not be opened", lines[1]), lines[1]


def test_after_the_first_seconds_a_silence_that_ends_is_started_again_less_often(module, monkeypatch, tmp_path):
    """The loudspeaker unplugged while the app runs: every two seconds, as before."""
    monkeypatch.setattr(module, "SOON_FOR_S", 0.0)
    monkeypatch.setattr(module, "AGAIN_AFTER_S", 30.0)
    asked = aplay_that(monkeypatch, tmp_path, "exit 1")
    module.loudspeaker.keep_awake()
    wait_until(lambda: starts(asked))
    time.sleep(1.0)
    assert len(starts(asked)) == 1


def test_without_aplay_the_log_says_so_and_the_app_goes_on(module, monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("PATH", str(tmp_path))
    module.loudspeaker.keep_awake()
    wait_until(lambda: "[loudspeaker] Cannot keep the loudspeaker awake" in capsys.readouterr().out)
    assert not module.loudspeaker.awake()


def test_the_app_starts_the_silence_before_the_boot_makes_its_first_sound():
    """The boot plays its music and says its first line long before the speaker is started."""
    app = (REPO / "aura" / "aura.py").read_text()
    assert app.index("loudspeaker.keep_awake()") < app.index("orchestrator.start()")


def test_the_loudspeaker_is_named_so_that_several_can_play_to_it_at_once():
    """Opened as "plughw", the card takes one player: the silence would shut out every sentence."""
    config = (REPO / "aura" / "core" / "config.py").read_text()
    assert "def playback_device()" in config
    assert "plug:SLAVE='dmix:CARD={speaker_card()},DEV=0'" in config


def test_the_boot_script_ends_what_a_start_before_left_playing():
    script = (REPO / "boot" / "start_aura.sh").read_text()
    assert 'pkill -f "aplay.*(plughw|dmix)"' in script
