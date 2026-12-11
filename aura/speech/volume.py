"""How loud the loudspeaker is set.

The level is a percentage of the sound card's own volume control, set with
`amixer` on the card the speaker plays to. It is kept in the settings
(state.volume), so it holds over a restart; until the user has set it, it is
TTS_VOLUME.

    Volume()    puts the kept level on the card, and after it every level asked for

    listens: "volume.set"      level=0..100    the user moved the volume on the screen
    emits:   "volume.changed"  level=0..100    the level that holds from now on

Whoever asks is answered at once. The card is set and the level saved on a
thread of its own, and only the last level asked for, not each one on the
way to it: starting `amixer` takes a moment, and a screen that is being
dragged across must not wait for it.

`amixer` is started without this process being copied first (_set_the_card
says how). Copied, the app with its models loaded held the screen's drawing
up for 0.05 to 0.15 s each time, on the Mac: dragged across, the volume was
drawn 48 to 50 times a second, and 58 to 60 times this way.
"""

from __future__ import annotations

import shutil
import subprocess
import threading

from core.bus import bus
from core.config import ALSA_MIXER_DEVICE
from core.state import state

# What the sound card calls its volume control differs between cards. The
# first of these the card has is the one used.
CONTROLS = ("PCM", "Speaker", "Master")


class Volume:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._asked = state.volume          # the level the card is to have
        self._to_do = threading.Event()
        self._to_do.set()                   # the kept level, to begin with
        self._control: str | None = None    # the card's control, once one has taken a level
        self._amixer = shutil.which("amixer")
        bus.on("volume.set", self._on_set)
        threading.Thread(target=self._keep_up, daemon=True, name="volume").start()

    def _on_set(self, level: int = 0, **_kw) -> None:
        level = max(0, min(100, int(level)))
        with self._lock:
            self._asked = level
        self._to_do.set()
        bus.emit("volume.changed", level=level)

    def _keep_up(self) -> None:
        on_the_card = None
        while True:
            self._to_do.wait()
            self._to_do.clear()
            with self._lock:
                level = self._asked
            if level == on_the_card:
                continue
            self._set_the_card(level)
            on_the_card = level
            if state.volume != level:
                state.volume = level

    def _set_the_card(self, level: int) -> None:
        """Python starts a program with posix_spawn, which copies nothing of
        this process, only when it is given the program's whole path and
        `close_fds=False`; otherwise it forks. (The files this process has
        open are not handed on either way: Python opens them so.)"""
        if self._amixer is None:
            print(f"[volume] The volume of {ALSA_MIXER_DEVICE} could not be set to {level}%: there is no amixer here")
            return
        for control in ([self._control] if self._control else CONTROLS):
            try:
                subprocess.run([self._amixer, "-D", ALSA_MIXER_DEVICE, "sset", control, f"{level}%"], close_fds=False,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True, timeout=2)
            except (OSError, subprocess.SubprocessError):
                continue
            self._control = control
            print(f"[volume] Set to {level}% ({control} of {ALSA_MIXER_DEVICE})")
            return
        print(f"[volume] The volume of {ALSA_MIXER_DEVICE} could not be set to {level}%: "
              f"amixer took none of {', '.join(CONTROLS)}")
