"""
speech.loudspeaker -- Keeps the puck's loudspeaker awake.

The loudspeaker brings its loudness up slowly whenever sound begins to be
played to it: a quarter of the loudness in the first 25 ms, half after a
third of a second, all of it after half a second to a second (tones, heard by
the puck's own microphone). Every sentence Aura says is played by an aplay of
its own, so every sentence began softly and grew loud, and its first word was
partly lost. Half a second after a sound has ended the loudspeaker has
forgotten it, and the next one is brought up again.

It does that when the sound card is opened, not when sound follows silence.
So the card is kept open: one aplay plays silence to it for as long as the
app runs, and everything else is played beside it (ALSA's "dmix", which
ALSA_PLAYBACK_DEVICE names). A tone then comes at its full loudness within
25 ms, after 25 s with nothing played as well. The loudspeaker makes no
more noise for it: the room at the puck's microphone measured the same with
the silence playing and without.

Whatever plays to the loudspeaker while this runs has to use
ALSA_PLAYBACK_DEVICE too. The card itself ("plughw:...") is then busy.

At a start the card can be somebody else's for some seconds: on the Orin NX
PulseAudio, started again by the boot script's clearing of the sound devices,
opened every card and kept each for five seconds, and the silence was refused
at the app's start and two seconds later and had the card after four
(14 December). So for the first seconds it is tried again four times a
second, and what is to sound first, the boot's line, asks here whether the
card is open and how long it has been (wait_until_open).

Zero Qt imports.
"""

from __future__ import annotations

import atexit
import subprocess
import threading
import time

from core.config import playback_device

# The silence: what the loudspeaker's card takes as it is (48 kHz, two channels).
# The card is named when the silence is started, not when this module loads,
# so a loudspeaker plugged in after the app has started is the one kept awake.
def _silence() -> list[str]:
    return ["aplay", "-q", "-D", playback_device(), "-f", "S16_LE", "-r", "48000", "-c", "2", "/dev/zero"]

# How long after the silence has ended it is started again; and for the first
# seconds after it was asked for, when a card that is somebody else's for a
# moment is the likely reason and her first line waits for it.
AGAIN_AFTER_S = 2.0
AGAIN_SOON_S = 0.25
SOON_FOR_S = 20.0

# A silence that has played this long has the card: an aplay that cannot open
# it has ended by then (0.03 s after it was started, on the Orin NX).
OPEN_AFTER_S = 0.15


class Loudspeaker:
    """The silence that keeps the loudspeaker awake, started again whenever
    it ends (the loudspeaker unplugged and put back, say)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._silence: subprocess.Popen | None = None
        self._open_since: float | None = None       # when the silence that has the card was started
        self._stopped = threading.Event()
        self._thread: threading.Thread | None = None

    def keep_awake(self) -> None:
        """Start the silence. Returns at once; it is kept up from a thread."""
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            self._stopped.clear()
            self._thread = threading.Thread(target=self._keep, name="loudspeaker", daemon=True)
            self._thread.start()

    def awake(self) -> bool:
        """Whether the silence is playing."""
        with self._lock:
            return self._silence is not None and self._silence.poll() is None

    def open_for(self) -> float:
        """How long the card has been open, in seconds; 0.0 while the silence
        does not have it."""
        with self._lock:
            return time.monotonic() - self._open_since if self._open_since is not None else 0.0

    def wait_until_open(self, for_s: float = 0.0, within_s: float = 0.0) -> bool:
        """Wait, `within_s` at the most, until the card has been open for
        `for_s`: the loudspeaker brings its loudness up over the first half
        second after that. Whether it has."""
        until = time.monotonic() + within_s
        while True:
            open_for = self.open_for()
            if open_for > 0.0 and open_for >= for_s:
                return True
            left = until - time.monotonic()
            with self._lock:
                kept = self._thread is not None and self._thread.is_alive()
            if left <= 0 or not kept or self._stopped.is_set():
                return False                    # nobody keeps it awake: there is nothing to wait for
            time.sleep(min(0.02, left))

    def stop(self) -> None:
        """End the silence."""
        self._stopped.set()
        with self._lock:
            silence, self._silence = self._silence, None
            self._open_since = None
        if silence and silence.poll() is None:
            silence.terminate()
            try:
                silence.wait(timeout=2)
            except subprocess.TimeoutExpired:
                silence.kill()

    def _keep(self) -> None:
        said = None                 # what was last written in the log, so that it is written once
        asked = time.monotonic()
        refused_since = None        # since when the silence has not played
        while not self._stopped.is_set():
            began = time.monotonic()
            try:
                silence = subprocess.Popen(_silence(), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                           stderr=subprocess.PIPE)
            except OSError as error:
                print(f"[loudspeaker] Cannot keep the loudspeaker awake: {error}")
                return
            with self._lock:
                if self._stopped.is_set():
                    silence.kill()
                    return
                self._silence = silence
            try:
                silence.wait(timeout=OPEN_AFTER_S)
            except subprocess.TimeoutExpired:
                # Said before anybody who waits for the card is told that it is
                # open, so the log has it before what was waited with.
                if said != "awake":
                    print(f"[loudspeaker] Kept awake: silence is played to {playback_device()}"
                          + (f", {began - refused_since:.1f} s after the card first could not be opened"
                             if refused_since is not None else ""))
                    said = "awake"
                refused_since = None
                with self._lock:
                    if self._silence is silence:
                        self._open_since = began
                silence.wait()
                with self._lock:
                    self._open_since = None
            if self._stopped.is_set():
                return
            if refused_since is None:
                refused_since = began
            wrote = silence.stderr.read().decode(errors="replace").strip().replace("\n", " | ")
            if wrote != said:
                print(f"[loudspeaker] The silence that keeps the loudspeaker awake ended (exit {silence.returncode}); "
                      f"it is started again until it plays. aplay wrote: {wrote or 'nothing'}")
                said = wrote
            self._stopped.wait(AGAIN_SOON_S if time.monotonic() - asked < SOON_FOR_S else AGAIN_AFTER_S)


loudspeaker = Loudspeaker()
atexit.register(loudspeaker.stop)
