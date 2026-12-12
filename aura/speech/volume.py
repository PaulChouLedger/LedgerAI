"""How loud Aura is.

The level is the user's, 0 to 100: the volume on the screen's settings. It
is kept in the settings (state.volume), so it holds over a restart; until
the user has set it, it is TTS_VOLUME.

**A sound is made quieter in its samples, by whoever plays it**, not by the
sound card. The card's own volume control cannot be counted on: the Orin
Nano's loudspeaker has one, `amixer` sets it, and the loudspeaker is as loud
at 30 % of it as at 100 % (measured with the puck's microphone, and heard by
the user, who dragged the volume from 20 to 80 with nothing to hear of it).

    level()     the level that holds now
    gain()      what a sound's samples are multiplied by at that level
    Volume()    takes the level the user sets, says it and keeps it

    listens: "volume.set"      level=0..100    the user moved the volume on the screen
    emits:   "volume.changed"  level=0..100    the level that holds from now on

At 100 a sound is played as it was made, which is as loud as the loudspeaker
gives speech cleanly (the speaker's levels are set for that); there is
nothing over it. Half way along is half as loud, a quarter of the way a
quarter as loud, and 0 is silence (gain() has the numbers).

Who plays a sound asks gain() as it plays: the speaker for every fiftieth of
a second of what Aura says, so a level set while she speaks is heard in what
she says next; the boot for its music and its lines, when each begins.

Whoever asks is answered at once, and the level holds from that moment. It
is saved on a thread of its own, and only the last level asked for, not each
one on the way to it: writing the settings takes a moment, and a screen that
is being dragged across must not wait for it.

The card's own control is put at its top once, when the app starts, and left
there: on a card whose control does work, a level left under the top would
make everything quieter a second time. `amixer` is started without this
process being copied first (_set_the_card says how). Copied, the app with
its models loaded held the screen's drawing up for 0.05 to 0.15 s each time,
on the Mac.
"""

from __future__ import annotations

import math
import shutil
import subprocess
import threading

from core.bus import bus
from core.config import mixer_device
from core.state import state

# Halving the level takes this much off the sound. Ten decibels less is what
# is heard as half as loud, so the loudness follows the finger: 50 is half as
# loud as 100, and 25 half as loud as 50.
#
#     level   100    90    80    75    50    25    10     5
#     dB        0  -1.5  -3.2  -4.2   -10   -20   -33   -43
#
# The steps the screen goes in (five) are under a decibel at the top, and the
# last one over silence, from 10 to 5, is ten.
HALF_AS_LOUD_DB = 10.0

# Where the sound card's own control is kept, in percent of what it has.
CARD_AT = 100

# What the sound card calls its volume control differs between cards. The
# first of these the card has is the one used.
CONTROLS = ("PCM", "Speaker", "Master")

_now: int | None = None             # the level the user last set while the app has run; None: the kept one


def level() -> int:
    """The level that holds now, 0 to 100."""
    return state.volume if _now is None else _now


def gain(at: int | None = None) -> float:
    """What a sound's samples are multiplied by at the level `at`, or at the
    one that holds now: 1 at 100, nothing at 0."""
    at = level() if at is None else at
    if at <= 0:
        return 0.0
    return min(1.0, at / 100) ** (HALF_AS_LOUD_DB / (20 * math.log10(2)))


def _in_words(at: int) -> str:
    if at <= 0:
        return "silent"
    if at >= 100:
        return "as loud as she is made"
    return f"{-20 * math.log10(gain(at)):.1f} dB under the loudest"


class Volume:
    def __init__(self) -> None:
        global _now
        self._lock = threading.Lock()
        self._asked = _now = state.volume   # the level that holds
        self._to_do = threading.Event()
        self._to_do.set()                   # the card, to begin with
        self._control: str | None = None    # the card's control, once it has taken a level
        self._said_why_not = False
        self._amixer = shutil.which("amixer")
        bus.on("volume.set", self._on_set)
        threading.Thread(target=self._keep_up, daemon=True, name="volume").start()

    def _on_set(self, level: int = 0, **_kw) -> None:
        global _now
        level = max(0, min(100, int(level)))
        with self._lock:
            self._asked = _now = level
        self._to_do.set()
        bus.emit("volume.changed", level=level)

    def _keep_up(self) -> None:
        kept = state.volume
        print(f"[volume] At {kept}%: {_in_words(kept)}")
        while True:
            # While the card has not taken a level, look again: it may have
            # been plugged in after the app started.
            self._to_do.wait(None if self._control else 5)
            self._to_do.clear()
            if self._control is None:
                self._set_the_card()        # until it has been done once
            with self._lock:
                level = self._asked
            if level != kept:
                state.volume = kept = level
                print(f"[volume] At {level}%: {_in_words(level)}")

    def _set_the_card(self) -> None:
        """Python starts a program with posix_spawn, which copies nothing of
        this process, only when it is given the program's whole path and
        `close_fds=False`; otherwise it forks. (The files this process has
        open are not handed on either way: Python opens them so.)"""
        if self._amixer is None:
            self._could_not("there is no amixer here")
            return
        for control in CONTROLS:
            try:
                subprocess.run([self._amixer, "-D", mixer_device(), "sset", control, f"{CARD_AT}%"], close_fds=False,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True, timeout=2)
            except (OSError, subprocess.SubprocessError):
                continue
            self._control = control
            print(f"[volume] The card's own control is at {CARD_AT}% and stays there ({control} of {mixer_device()})")
            return
        self._could_not(f"amixer took none of {', '.join(CONTROLS)}")

    def _could_not(self, why: str) -> None:
        """Said once; it is tried again with each level the user sets."""
        if not self._said_why_not:
            print(f"[volume] The control of {mixer_device()} could not be put at {CARD_AT}%: {why}")
            self._said_why_not = True
