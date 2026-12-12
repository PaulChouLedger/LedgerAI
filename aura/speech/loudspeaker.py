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

Zero Qt imports.
"""

from __future__ import annotations

import atexit
import subprocess
import threading

from core.config import playback_device

# The silence: what the loudspeaker's card takes as it is (48 kHz, two channels).
# The card is named when the silence is started, not when this module loads,
# so a loudspeaker plugged in after the app has started is the one kept awake.
def _silence() -> list[str]:
    return ["aplay", "-q", "-D", playback_device(), "-f", "S16_LE", "-r", "48000", "-c", "2", "/dev/zero"]

# How long after the silence has ended it is started again.
AGAIN_AFTER_S = 2.0


class Loudspeaker:
    """The silence that keeps the loudspeaker awake, started again whenever
    it ends (the loudspeaker unplugged and put back, say)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._silence: subprocess.Popen | None = None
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

    def stop(self) -> None:
        """End the silence."""
        self._stopped.set()
        with self._lock:
            silence, self._silence = self._silence, None
        if silence and silence.poll() is None:
            silence.terminate()
            try:
                silence.wait(timeout=2)
            except subprocess.TimeoutExpired:
                silence.kill()

    def _keep(self) -> None:
        said = None                 # what was last written in the log, so that it is written once
        while not self._stopped.is_set():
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
                silence.wait(timeout=1.0)
            except subprocess.TimeoutExpired:
                if said != "awake":
                    print(f"[loudspeaker] Kept awake: silence is played to {playback_device()}")
                    said = "awake"
                silence.wait()
            if self._stopped.is_set():
                return
            wrote = silence.stderr.read().decode(errors="replace").strip().replace("\n", " | ")
            if wrote != said:
                print(f"[loudspeaker] The silence that keeps the loudspeaker awake ended (exit {silence.returncode}); "
                      f"it is started again every {AGAIN_AFTER_S:g} s. aplay wrote: {wrote or 'nothing'}")
                said = wrote
            self._stopped.wait(AGAIN_AFTER_S)


loudspeaker = Loudspeaker()
atexit.register(loudspeaker.stop)
