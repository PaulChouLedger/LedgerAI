"""The simulation's microphone: stands in for the XVF3800 and the room it is in.

The app opens the microphone through the `alsaaudio` module (speech/alsa_mic.py).
`install()` puts a stand-in for that module in its place, so the app's own
microphone code runs unchanged and gets its audio from a `Room`:

    room = Room()
    install(room)
    ...start the app's listener...
    heard_at = room.say(samples)        # the app hears it as it is said

Like the real card, the stand-in hands out audio at the speed it happens and
keeps as much unread audio as the app asked for when it opened the microphone
(`periods`). If the app stops reading for longer (while Whisper works, say)
the audio of that time is lost, and the next read reports the overrun the way
ALSA does.
"""

from __future__ import annotations

import sys
import threading
import time
import types

import numpy as np

RATE = 16000                # the XVF3800's sample rate
CHANNELS = 2                # and its two channels; the simulation gives both the same sound
ROOM_NOISE = 0.0005         # what a quiet room sounds like at the microphone (RMS; full scale is 1)
DEFAULT_PERIODS = 4         # unread audio the card keeps, in periods, unless the app asks for more (pyalsaaudio's default)
OVERRUN = -32               # what ALSA's read returns when unread audio was lost (-EPIPE)

# The values of the alsaaudio constants the app passes; only their identity matters.
PCM_CAPTURE, PCM_NORMAL, PCM_FORMAT_S16_LE = "capture", "normal", "s16_le"


class Room:
    """What the microphone hears: a quiet room, and whatever is said in it."""

    def __init__(self) -> None:
        self._began = time.time()
        self._said: list[tuple[int, np.ndarray]] = []    # (sample it starts at, int16 samples x channels)
        self._lock = threading.Lock()
        self._noise = np.random.default_rng(0)

    def now(self) -> int:
        """The sample being heard at this moment, counted from when the room began."""
        return int((time.time() - self._began) * RATE)

    def say(self, sound: np.ndarray) -> float:
        """Say `sound` now: 16 kHz float samples from -1 to 1, mono or one
        column per channel. Returns the time (as time.time()) its first sample
        reaches the microphone."""
        if sound.ndim == 1:
            sound = np.repeat(sound[:, None], CHANNELS, axis=1)
        if sound.shape[1] != CHANNELS:
            raise ValueError(f"sound has {sound.shape[1]} channels; the microphone has {CHANNELS}")
        samples = np.clip(sound * 32767.0, -32768, 32767).astype(np.int16)
        with self._lock:
            start = self.now()
            self._said.append((start, samples))
        return self._began + start / RATE

    def heard(self, first: int, count: int) -> np.ndarray:
        """`count` samples of the room from sample `first`: int16, one column per channel."""
        noise = self._noise.normal(0.0, ROOM_NOISE * 32767.0, (count, 1))
        out = np.repeat(noise, CHANNELS, axis=1)
        with self._lock:
            for start, samples in self._said:
                begin, end = max(start, first), min(start + len(samples), first + count)
                if begin < end:
                    out[begin - first:end - first] += samples[begin - start:end - start]
        return np.clip(out, -32768, 32767).astype(np.int16)


class PCM:
    """Stands in for alsaaudio.PCM, opened for capture."""

    def __init__(self, room: Room, *, type, mode, device, channels, rate, format, periodsize,
                 periods=DEFAULT_PERIODS) -> None:
        if (type, mode, format) != (PCM_CAPTURE, PCM_NORMAL, PCM_FORMAT_S16_LE):
            raise ValueError("the stand-in microphone only captures 16-bit audio in blocking mode")
        if (channels, rate) != (CHANNELS, RATE):
            raise ValueError(f"the stand-in microphone has {CHANNELS} channels at {RATE} Hz, "
                             f"not {channels} at {rate}")
        self._room = room
        self._period = periodsize
        self._kept = periods * periodsize   # samples of unread audio the card keeps
        self._next = room.now()         # the first sample not yet read

    def info(self) -> dict:
        """What alsaaudio's info() says about the buffer the card gave."""
        return {"buffer_size": self._kept}

    def read(self) -> tuple[int, bytes]:
        """One period of audio as (frames, bytes), when the room has produced it."""
        unread = self._room.now() - self._next
        if unread > self._kept:
            self._next = self._room.now()
            return OVERRUN, b""
        wait = (self._next + self._period - self._room.now()) / RATE
        if wait > 0:
            time.sleep(wait)
        data = self._room.heard(self._next, self._period)
        self._next += self._period
        return self._period, data.tobytes()

    def close(self) -> None:
        pass


def install(room: Room) -> None:
    """Make `import alsaaudio` give the app this room's microphone."""
    sys.modules["alsaaudio"] = types.SimpleNamespace(
        PCM=lambda **settings: PCM(room, **settings),
        PCM_CAPTURE=PCM_CAPTURE,
        PCM_NORMAL=PCM_NORMAL,
        PCM_FORMAT_S16_LE=PCM_FORMAT_S16_LE,
    )
