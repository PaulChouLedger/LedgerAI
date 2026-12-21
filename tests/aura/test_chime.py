"""The chime when the wake phrase is heard (aura/speech/chime.py).

The user, 20 December: "We need a sound that plays when listening is activated simialr to sound iphine makes
after saying hey siri". The sound is made and played for real; aplay is a stand-in that keeps what it was given.
"""

import importlib
import sys
import threading
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture
def chime(monkeypatch):
    monkeypatch.syspath_prepend(str(REPO / "aura"))
    for name in ("speech.chime", "core.bus"):
        monkeypatch.delitem(sys.modules, name, raising=False)
    module = importlib.import_module("speech.chime")
    bus = importlib.import_module("core.bus").bus
    played, done = [], threading.Event()

    class Ran:
        returncode, stderr = 0, b""

    def run(command, input=b"", **_kw):
        played.append((command, input))
        done.set()
        return Ran()

    monkeypatch.setattr(module.subprocess, "run", run)
    monkeypatch.setattr(module, "playback_device", lambda: "plug:dmix_test")
    module.played, module.done, module.bus = played, done, bus
    yield module
    bus.clear()


def test_it_is_two_rising_notes_short_and_softer_than_her_voice(chime):
    sound = chime.sound()
    assert len(sound) / chime.RATE <= 0.85
    assert 0.2 <= np.abs(sound).max() <= 0.45, "her voice's loudest samples are 0.7 to 0.95"
    third = len(sound) // 3

    def pitch(part):
        spectrum = np.abs(np.fft.rfft(part * np.hanning(len(part))))
        return np.fft.rfftfreq(len(part), 1 / chime.RATE)[spectrum.argmax()]

    assert pitch(sound[:int(0.09 * chime.RATE)]) < pitch(sound[third:2 * third]), "the second note is higher"
    assert np.abs(sound[:int(0.03 * chime.RATE)]).max() > 0.05, "it begins at once, with no silence before it"
    assert abs(sound[-1]) < 1e-3, "and ends without a click"


def test_it_is_no_lower_than_the_speech_detector_leaves_alone(chime):
    """As C5 and G5 Silero scored it 0.61, three frames in a row: a recording began at the chime and ended
    in the pause before the question (the hearing set's 14). As F5 and C6, 0.23 at the most."""
    assert min(hz for hz, _begins, _dies in chime.NOTES) >= 690

def test_it_is_made_in_numbers_and_no_recording_comes_with_it():
    source = (REPO / "aura" / "speech" / "chime.py").read_text()
    assert ".wav" not in source and "open(" not in source


def test_the_wake_phrase_plays_it_on_the_loudspeakers_mixer_at_his_volume(chime, monkeypatch):
    monkeypatch.setattr(chime.volume, "gain", lambda: 0.5)
    chime.chime.start()
    chime.bus.emit("listener.wake")
    assert chime.done.wait(2)
    [(command, given)] = chime.played
    assert command[:4] == ["aplay", "-q", "-D", "plug:dmix_test"] and "48000" in command and "2" in command
    samples = np.frombuffer(given, "<i2").astype(np.float32) / 32767
    assert len(samples) == 2 * len(chime.sound())
    assert np.abs(samples).max() == pytest.approx(0.5 * np.abs(chime.sound()).max(), abs=0.002)


def test_silent_at_volume_nothing(chime, monkeypatch):
    monkeypatch.setattr(chime.volume, "gain", lambda: 0.0)
    chime.chime.start()
    chime.bus.emit("listener.wake")
    assert not chime.done.wait(0.2) and chime.played == []


def test_it_never_says_that_she_speaks_or_the_listener_would_not_hear_the_question(chime, monkeypatch):
    """tts.started puts the listener's echo gate on: it then listens only for somebody speaking over her."""
    said = []
    monkeypatch.setattr(chime.volume, "gain", lambda: 1.0)
    for event in ("tts.started", "tts.finished", "speaker.playing"):
        chime.bus.on(event, lambda event=event, **_kw: said.append(event))
    chime.chime.start()
    chime.bus.emit("listener.wake")
    assert chime.done.wait(2)
    assert said == []
    assert "bus.emit" not in (REPO / "aura" / "speech" / "chime.py").read_text()


def test_one_at_a_time(chime, monkeypatch):
    monkeypatch.setattr(chime.volume, "gain", lambda: 1.0)
    release = threading.Event()
    real = chime.subprocess.run

    def slow(*args, **kwargs):
        release.wait(2)
        return real(*args, **kwargs)

    monkeypatch.setattr(chime.subprocess, "run", slow)
    chime.chime.start()
    chime.bus.emit("listener.wake")
    chime.bus.emit("listener.wake")
    release.set()
    assert chime.done.wait(2)
    for thread in threading.enumerate():
        if thread.name == "chime":
            thread.join(2)
    assert len(chime.played) == 1


def test_the_app_starts_it():
    assert "chime.start()" in (REPO / "aura" / "aura.py").read_text()
