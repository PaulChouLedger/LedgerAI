"""
speech.chime -- The sound she makes when the wake phrase is heard.

The user, 20 December: "saying hey aura activates listning which is
noticebale by flashing ring and chat bubble but no auditory signal is
present. We need a sound that plays when listening is activated simialr to
sound iphine makes after saying hey siri". So when the listener says it has
heard the phrase ("listener.wake": awake, asleep and locked alike), two soft
rising notes are played, and what he says next is recorded as before. Which
two is his choice of the evening, heard on the Mac beside eleven others: low
and round, a fifth apart, "slightly louder" than they were first made, and
four notes higher than he first heard it (below).

It is made here, in numbers, and no recording comes with the device. It is
played by an aplay of its own beside whatever else plays (the loudspeaker's
card is kept open, speech/loudspeaker.py), at the loudness he has set
(speech/volume.py), and **it does not say on the bus that she speaks**: the
listener would then listen only for somebody speaking over her
("tts.started"), and the question said after the phrase would not be heard.
So the chime reaches the microphone while the question may begin, as
nothing of hers does; it is short, soft against her voice, and over before
most questions begin.

    hears:  "listener.wake"     the wake phrase was heard
    emits:  nothing

Zero Qt imports.
"""

from __future__ import annotations

import subprocess
import threading

import numpy as np

from core.bus import bus
from core.config import playback_device
from speech import volume

RATE = 48000                # what the loudspeaker's card takes (speech/loudspeaker.py)
CHANNELS = 2
# Two pure tones, the second a fifth above the first and begun while the
# first still sounds: F5, then C6. Each swells in over 30 ms, which keeps it
# soft, and falls to a third of itself in the time beside it. Not lower: as
# C5 and G5 the speech detector took it for a voice (0.61, three frames in a
# row over VAD_START_THRESH, which begins a recording), and "Hey Aura", a
# pause, and the question was recorded as the chime alone and ended before the
# question. As F5 and C6 it scores 0.23 at the most, at any level.
NOTES = ((698.5, 0.0, 0.20), (1046.5, 0.09, 0.26))  # (Hz, when it begins, s; how quickly it dies, s)
ATTACK_S = 0.03
LASTS_S = 0.80
LOUDEST = 0.38              # its loudest sample, at full volume; her voice's are 0.7 to 0.95


def sound() -> np.ndarray:
    """The chime at full volume, mono, -1 to 1."""
    t = np.arange(int(LASTS_S * RATE)) / RATE
    out = np.zeros_like(t)
    for hz, begins, dies in NOTES:
        since = np.clip(t - begins, 0, None)
        envelope = np.where(t >= begins, np.minimum(since / ATTACK_S, 1.0) * np.exp(-since / dies), 0.0)
        out += envelope * np.sin(2 * np.pi * hz * since)
    fade = int(0.015 * RATE)
    out[-fade:] *= np.linspace(1.0, 0.0, fade)
    return out / np.abs(out).max() * LOUDEST


def samples(gain: float) -> bytes:
    """What aplay is given: 16-bit, two channels, at `gain` (volume.gain())."""
    mono = np.clip(sound() * gain, -1.0, 1.0)
    return (np.repeat(mono, CHANNELS) * 32767.0).astype("<i2").tobytes()


class Chime:
    """Plays the chime at each "listener.wake"; one at a time."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._playing = False

    def start(self) -> None:
        bus.on("listener.wake", self._on_wake)

    def _on_wake(self, **_kw) -> None:
        gain = volume.gain()
        if gain <= 0:
            return                          # he has her silent
        with self._lock:
            if self._playing:
                return
            self._playing = True
        threading.Thread(target=self._play, args=(gain,), daemon=True, name="chime").start()

    def _play(self, gain: float) -> None:
        try:
            command = ["aplay", "-q", "-D", playback_device(), "-f", "S16_LE", "-r", str(RATE), "-c", str(CHANNELS)]
            played = subprocess.run(command, input=samples(gain), stdout=subprocess.DEVNULL,
                                    stderr=subprocess.PIPE, timeout=5)
            if played.returncode != 0:
                print(f"[chime] aplay ended with {played.returncode}: "
                      f"{played.stderr.decode(errors='replace').strip()[:200] or 'nothing written'}")
        except Exception as e:
            print(f"[chime] Not played: {type(e).__name__}: {e}")
        finally:
            with self._lock:
                self._playing = False


chime = Chime()
