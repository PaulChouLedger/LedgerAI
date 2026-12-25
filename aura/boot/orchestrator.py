"""
boot.orchestrator -- The start: the models are loaded behind the boot screen.

Runs on a daemon thread. It loads Whisper and the LLM, starts the voice,
says the intro line, makes the welcome, and says on the bus when she has
started (boot.complete), which is when aura.py starts the listener and
everything else. It asks nobody anything, and the microphone is not opened
during the boot.

**She has not started until both models are loaded, however long that
takes.** Until 14 December the boot waited a minute for them and then said
she had started all the same: on the Orin NX, with the disk standing still
twice while Whisper was read, the lock opened and she welcomed the user 20 s
before she could hear and 30 s before she could answer, and what he said
meanwhile was lost with nothing told to him. Now the boot's screen stays,
with what it waits for on it, for as long as a model is being loaded. After
that minute (BOOT_SERVICE_TIMEOUT_S) she says once that it is taking long.
A model that could not be loaded at all, which its load says at once (a file
that is not there), or one still not loaded after MODELS_GIVEN_UP_AFTER_S,
ends the wait: she starts without it, boot.complete names it (`without`),
her welcome is what is wrong in its place, and whenever she is then spoken
to she says so (boot/without.py). The screen, the Wi-Fi, the update and the
report are there for putting it right, and aura.py does not count such a
start as a finished one, so a pack that brought it is put back.

Whether she then waits to be opened by her owner's voice or a passcode is
not the boot's: the lock (boot/lock.py) is a state of the app that has
started, the same at the start as after she has slept.

The intro line is the first thing the boot does, as the boot's screen
appears, and it is another line at every start: one of a list
(boot/conversation_engine.py, "starting"), each held to a test. **The voice
makes it a start ahead**: once the voice's program has started, it makes
the line the next start is to begin with, another than this start's, and
its sound is kept until then (data/kept_sounds/). So the line waits neither
for the voice's program to start nor to be made, and the music begins when
she has said it. Made at the start itself, the line was given to the
loudspeaker 3.1 s after the screen was shown, the music having played
meanwhile (the Orin NX, 14 December). Only the first start, and the first
after the list, the voice or the code that makes speech have changed, makes
its line so.

    INIT → WAITING_SERVICES → COMPLETE

Emits bus events: boot.phase (phase, progress, text: each step, as a
screen may show it), boot.service_up (name: "voice", "whisper" or "llm",
when each is loaded), boot.late (names: what is still being loaded, when
the start has taken longer than it should; once), boot.complete (without:
the models she started without, when there are any).
"""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import threading
import time
import wave
from enum import Enum, auto
from pathlib import Path
from typing import Optional

from core.bus import bus
from core.config import (
    mixer_device,
    BOOT_MUSIC_PATH,
    BOOT_TOTAL_S,
    BOOT_SERVICE_TIMEOUT_S,
    DATA_DIR,
)
from core.state import state
from boot.voice_capture import BootMic
from boot.without import TAKING_LONG, said_of
from device.health import check_service
from core.memlog import memlog
from speech.volume import CARD_AT


# What she says while the boot's screen is up is a line of the kind
# "starting" (boot/conversation_engine.py), another at every start.

# Where the sound of the next start's line is kept until then, under a name
# that says what it was made of (intro_made_of).
KEPT_SOUNDS_DIR = DATA_DIR / "kept_sounds"
# How long the making of the next start's line waits for the voice's program.
NEXT_INTRO_PATIENCE_S = 120.0

# How long a model that is still being loaded is waited for before she starts
# without it. A load has taken 82 s on the Orin NX (14 December, two reads of
# the disk left unanswered for thirty seconds each) and 62 s on an earlier
# board, where it takes 4 to 6 s; this is past anything a load has taken, and
# within the quarter of an hour the update's guard gives a pack.
MODELS_GIVEN_UP_AFTER_S = 600.0
# How often the wait looks again when nothing tells it that a load is over.
LOOKS_EVERY_S = 0.5

# The loudspeaker brings its loudness up over the first second after its
# card is opened (speech/loudspeaker.py): 7 to 15 dB short between 0.2 and
# 0.4 s, 1 to 3 dB between 0.7 and 1 s. The line is given to it when the
# card has been open this long, which it has when the boot begins: aura.py
# has the card opened before it makes the screen, which takes half a second.
CARD_OPEN_FOR_S = 0.7
# How long the line waits for a card that is somebody else's (PulseAudio's,
# for five seconds after it starts); then it is played all the same.
CARD_PATIENCE_S = 8.0

# Where in its file the boot's music begins, and how long it is faded in
# there (_start_music says why).
MUSIC_FROM_S = 5.0
MUSIC_FADE_IN_S = 0.3


def voice_made_of() -> str:
    """What makes words into her speech, as hex digits: the voice's file
    and settings, the code that makes words into speech, and the size of
    the voice's model and program."""
    from speech import voice
    speech_dir = Path(voice.__file__).parent
    of = hashlib.sha256()
    for whole in (voice.VOICE_FILE, voice.MODEL_CONFIG,
                  speech_dir / "speaker.py", speech_dir / "voice.py", speech_dir / "in_words.py"):
        of.update(Path(whole).read_bytes())
    for large in (voice.PROGRAM, *(voice.VOICE_DIR / name for name in voice.MODEL_FILES)):
        of.update(f"{Path(large).name} {Path(large).stat().st_size} ".encode())
    of.update(f"8-bit {voice.EIGHT_BIT}".encode())
    return of.hexdigest()


def intro_made_of(words: str, voice: Optional[str] = None) -> str:
    """What the sound of an intro line comes of, as sixteen hex digits: the
    words and the voice (voice_made_of, when it is not given). A sound kept
    under another name is of another voice or of other words."""
    of = hashlib.sha256(words.encode())
    of.update((voice_made_of() if voice is None else voice).encode())
    return of.hexdigest()[:16]


def _since_the_app_began() -> float:
    """Seconds since the app's start, as the log's [memlog] lines count
    them ("screen shown ... +0.5s")."""
    return time.monotonic() - getattr(memlog, "_t0", time.monotonic())


# ---------------------------------------------------------------------------
# States
# ---------------------------------------------------------------------------

class Phase(Enum):
    INIT = auto()
    WAITING_SERVICES = auto()
    COMPLETE = auto()


# ---------------------------------------------------------------------------
# Orchestrator
# ---------------------------------------------------------------------------

class BootOrchestrator:
    """Boot-phase state machine. Call start() to run on a daemon thread."""

    def __init__(self) -> None:
        self._thread: Optional[threading.Thread] = None
        self._mic = BootMic()           # for the intro line's sound; the microphone itself is not opened
        self._music_proc: Optional[subprocess.Popen] = None
        self._music_ff_proc: Optional[subprocess.Popen] = None

        # The welcome, made by the voice before the boot is complete
        self._welcome_wav: Optional[str] = None
        # The voice makes one of the boot's lines at a time: the welcome
        # does not share it with the next start's line.
        self._voice_makes = threading.Lock()

        # Progress tracking
        self._phase = Phase.INIT
        self._start_time = 0.0
        # What the boot waits for: both models, so the app does not listen
        # before it can hear and answer.
        self._services_up: dict[str, bool] = {"whisper": False}
        self._services_up["llm"] = False
        self._says_up = threading.Lock()        # each is said to be loaded once
        self._a_load_ended = threading.Event()  # a model's load is over, whatever came of it: the wait looks at once
        self._loads_over = threading.Event()    # both are over: what is not loaded now will not be
        # The models she started without ("whisper", "llm"); none, for a start as it should be.
        self.without: list[str] = []

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def start(self) -> None:
        """Launch the orchestrator on a daemon thread."""
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._run, daemon=True, name="boot-orch")
        self._thread.start()

    # ------------------------------------------------------------------
    # Progress helpers
    # ------------------------------------------------------------------

    def _set_phase(self, phase: Phase, progress: float, text: str) -> None:
        self._phase = phase
        bus.emit("boot.phase", phase=phase.name, progress=progress, text=text)

    def _elapsed(self) -> float:
        return time.monotonic() - self._start_time

    def _progress_from_time(self) -> float:
        """Map elapsed time to 0..0.7 (services fill the remaining 0.3)."""
        return min(0.7, self._elapsed() / max(1.0, BOOT_TOTAL_S) * 0.7)

    def _services_progress(self) -> float:
        """Map service readiness to 0.7..1.0."""
        n_up = sum(1 for v in self._services_up.values() if v)
        n_total = len(self._services_up)
        return 0.7 + 0.3 * (n_up / max(1, n_total))

    # ------------------------------------------------------------------
    # Music
    #
    # How loud the user has set Aura is in the samples of each sound the
    # boot plays (speech/volume.py says why): of the music here, and of
    # each line in BootMic.play_prompt, at the level that holds as the
    # sound begins. The sound card's own control stays at its top
    # (CARD_AT), where speech.volume.Volume puts it when the app starts;
    # the fades below bring it down from there for a moment and back, and
    # are heard only on a card whose control does something.
    #
    # The file (AuraIntro.mp3) rises out of silence: it is barely there for
    # its first 2.5 s, and a quarter as loud as it gets at 5 s. The boot's
    # music lasts about 20 s, so it begins MUSIC_FROM_S in, faded in over
    # MUSIC_FADE_IN_S so it does not click, and is heard at once.
    # ------------------------------------------------------------------

    def _start_music(self) -> None:
        from core.config import playback_device
        from speech.volume import gain
        path = str(BOOT_MUSIC_PATH)
        if not os.path.isfile(path):
            print(f"[boot] Music file not found: {path}")
            return
        try:
            if shutil.which("ffmpeg") and shutil.which("aplay"):
                # Decode MP3 with ffmpeg, pipe raw PCM to aplay on the ALSA device
                ff_cmd = ["ffmpeg", "-ss", f"{MUSIC_FROM_S}", "-i", path, "-loglevel", "quiet",
                          "-af", f"volume={gain():.4f},afade=t=in:d={MUSIC_FADE_IN_S}",
                          "-f", "s16le", "-acodec", "pcm_s16le",
                          "-ac", "2", "-ar", "48000", "-"]
                aplay_cmd = ["aplay", "-D", playback_device(),
                             "-f", "S16_LE", "-c", "2", "-r", "48000", "-q"]
                ff_proc = subprocess.Popen(
                    ff_cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
                cmd = aplay_cmd
                self._music_proc = subprocess.Popen(
                    aplay_cmd, stdin=ff_proc.stdout,
                    stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                )
                ff_proc.stdout.close()  # allow SIGPIPE
                self._music_ff_proc = ff_proc
                print(f"[boot] Music started: ffmpeg|aplay → {playback_device()}")
                return
            elif shutil.which("aplay"):
                cmd = ["aplay", "-D", playback_device(), path]
            else:
                print("[boot] No audio player found for music")
                return
            self._music_proc = subprocess.Popen(
                cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            print(f"[boot] Music started: {cmd[0]} {path}")
        except Exception as e:
            print(f"[boot] Music playback error: {e}")
            self._music_proc = None

    def _alsa_set_vol(self, pct: int) -> None:
        """Set USB DAC PCM volume via amixer (hardware mixer, no device lock)."""
        try:
            subprocess.run(
                ["amixer", "-D", mixer_device(), "sset", "PCM", f"{pct}%"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=1,
            )
        except Exception:
            pass

    def _alsa_fade(self, from_pct: int, to_pct: int,
                   steps: int = 12, duration: float = 1.0) -> None:
        """Smoothly ramp USB DAC PCM volume between two levels."""
        step_delay = duration / max(steps, 1)
        for i in range(1, steps + 1):
            pct = from_pct + (to_pct - from_pct) * i / steps
            self._alsa_set_vol(int(pct))
            time.sleep(step_delay)

    def _duck_music(self) -> None:
        """Fade the music out and end it, so the prompt is heard alone.

        The hardware mixer is faded to 0, then the music's aplay is ended.
        """
        had_music = self._music_proc is not None
        self._say_if_the_music_was_not_heard()
        if self._music_proc and self._music_proc.poll() is None:
            # Quick fade-out via hardware mixer
            vol_pct = CARD_AT
            self._alsa_fade(from_pct=vol_pct, to_pct=0, steps=8, duration=0.5)
            # Now kill the silent process to release the device
            try:
                self._music_proc.terminate()
                self._music_proc.wait(timeout=2)
            except Exception:
                try:
                    self._music_proc.kill()
                except Exception:
                    pass
        if self._music_ff_proc is not None:
            try:
                self._music_ff_proc.kill()
            except Exception:
                pass
            self._music_ff_proc = None
        self._music_proc = None
        # Brief delay for ALSA kernel driver to fully release the device
        time.sleep(0.2)
        if had_music:
            print("[boot] Music ducked (faded out + killed)")

    def _say_if_the_music_was_not_heard(self) -> None:
        """The music's player ends at once when it cannot open the
        loudspeaker's card, and nothing else says so."""
        music = self._music_proc
        if music is not None and music.poll() not in (None, 0):
            wrote = ""
            try:
                wrote = music.stderr.read().decode(errors="replace").strip().replace("\n", " | ") if music.stderr else ""
            except Exception:
                pass
            print(f"[boot] The music's player had ended (exit {music.returncode}): it was not heard"
                  + (f". aplay wrote: {wrote[:200]}" if wrote else ""))

    def _unduck_music(self) -> None:
        """Bring the music back as soon as the line has ended, already audible, and fade it up.

        It used to start silent and take a second and a half to reach full,
        so the room went quiet after the first greeting. It now begins at a
        level that can be heard and is at full in under half a second.
        """
        time.sleep(0.05)
        heard = 40
        self._alsa_set_vol(heard)
        self._start_music()
        if self._music_proc and self._music_proc.poll() is None:
            vol_pct = CARD_AT
            self._alsa_fade(from_pct=heard, to_pct=vol_pct, steps=8, duration=0.4)
            print("[boot] Music unducked (faded in)")
        else:
            print("[boot] Music unduck: restart failed")

    def _stop_music(self) -> None:
        """Stop music playback (kills both ffmpeg feeder and aplay)."""
        if self._music_proc is None:
            return
        self._say_if_the_music_was_not_heard()
        try:
            if self._music_proc.poll() is None:
                import signal as sig
                # Ensure it's running (not SIGSTOP'd)
                try:
                    self._music_proc.send_signal(sig.SIGCONT)
                except Exception:
                    pass
                self._music_proc.terminate()
                self._music_proc.wait(timeout=3)
                print("[boot] Music stopped")
        except Exception:
            try:
                self._music_proc.kill()
            except Exception:
                pass
        # Kill ffmpeg feeder if piped
        if self._music_ff_proc is not None:
            try:
                self._music_ff_proc.kill()
            except Exception:
                pass
            self._music_ff_proc = None
        self._music_proc = None

    # The intro line, while the boot's screen is up
    # ------------------------------------------------------------------

    def _kept_intro(self) -> Optional[tuple[Path, str]]:
        """The sound kept for this start's intro line, and the line it is:
        of a line she may say today (the list's, each held to its test) in
        the voice she has. None when the line has to be made: nothing is
        kept, or what is kept is of other words, of another voice, or is
        not a sound."""
        try:
            from boot.conversation_engine import lines
            voice = voice_made_of()
            may_say = {f"boot_intro_{intro_made_of(words, voice)}.wav": words for words in lines("starting")}
        except Exception as error:
            print(f"[boot] The intro line is not kept from one start to the next: what it is made of cannot be told "
                  f"({type(error).__name__}: {error})")
            return None
        if not KEPT_SOUNDS_DIR.is_dir():
            return None
        for kept in sorted(KEPT_SOUNDS_DIR.glob("boot_intro_*.wav")):
            if kept.name not in may_say:
                continue                        # of other words or another voice: dropped when the next is kept
            try:
                with wave.open(str(kept)) as file:
                    if file.getsampwidth() == 2 and file.getnframes() > 0:
                        return kept, may_say[kept.name]
                print(f"[boot] The intro line kept in {kept.name} is not a sound; it is made again")
            except Exception as error:
                print(f"[boot] The intro line kept in {kept.name} cannot be read ({type(error).__name__}: {error}); "
                      f"it is made again")
        return None

    def _say_the_intro(self, sound: str, how: str) -> None:
        """Give the line's sound to the loudspeaker, once its card is open
        and at its loudness, and wait until it has been played."""
        from speech.loudspeaker import loudspeaker
        try:
            asked = time.monotonic()
            vol_pct = CARD_AT
            self._alsa_set_vol(vol_pct)
            is_open = loudspeaker.wait_until_open(for_s=CARD_OPEN_FOR_S, within_s=CARD_PATIENCE_S)
            waited = time.monotonic() - asked
            self._mic.play_prompt(sound)
            print(f"[boot] The intro line was given to the loudspeaker {_since_the_app_began():.1f} s after the app's start"
                  f" ({how}); "
                  + (f"its card had been open for {loudspeaker.open_for():.1f} s" if is_open else
                     f"its card was still not open after {waited:.1f} s, and the line may not be heard")
                  + (f", which the line waited {waited:.1f} s for" if is_open and waited >= 0.1 else ""))
            self._mic.wait_until_said(timeout=15.0)
        except Exception as e:
            print(f"[boot] Boot-intro playback failed: {e}")

    def _make_the_intro_and_say_it(self) -> Optional[str]:
        """A start that has no sound of a line kept: the voice makes one
        once it has started, and she says it in place of the music. Waits
        up to 10 s for the voice; if it is not ready by then the line is
        left out rather than the rest of the boot held up. Returns the
        line that was said, or None.
        """
        from boot.conversation_engine import line
        from speech.speaker import _local_tts_ready, _synth_to_file

        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline and not _local_tts_ready.is_set():
            time.sleep(0.05)
        if not _local_tts_ready.is_set():
            print("[boot] The voice was not ready in 10 s — skipping boot intro line")
            return None

        words = line("starting")
        intro_wav = "/tmp/aura_boot_intro.wav"
        try:
            print(f"[boot] Synthesizing boot-intro: \"{words}\"")
            with self._voice_makes:
                took_ms = _synth_to_file(words, "warm", intro_wav)
        except Exception as e:
            print(f"[boot] Boot-intro synth failed: {e}")
            return None

        # Duck music for the line, play it, then bring music back up.
        self._duck_music()
        self._say_the_intro(intro_wav, f"made now, in {took_ms / 1000:.1f} s")
        self._unduck_music()
        return words

    def _make_the_next_intro(self, not_this: Optional[str]) -> None:
        """Have the voice make the line the next start begins with, another
        than this start's (`not_this`), and keep its sound until then. On a
        thread of its own, as soon as the voice's program has started: the
        models are still being loaded then, and nothing waits for this."""
        from boot.conversation_engine import line
        from speech.speaker import _local_tts_ready, _synth_to_file

        if not _local_tts_ready.wait(NEXT_INTRO_PATIENCE_S):
            print(f"[boot] The voice was not ready in {NEXT_INTRO_PATIENCE_S:.0f} s: no line was made for the next start, "
                  "which makes its own")
            return
        words = line("starting", not_these=[not_this] if not_this else [])
        made = "/tmp/aura_boot_intro_next.wav"
        try:
            with self._voice_makes:
                took_ms = _synth_to_file(words, "warm", made)
        except Exception as error:
            print(f"[boot] The line for the next start was not made ({type(error).__name__}: {error}); that start makes its own")
            return
        if self._keep_the_intro(made, words):
            print(f"[boot] The next start's intro line was made in {took_ms / 1000:.1f} s and is kept: \"{words}\"")

    def _keep_the_intro(self, made: str, words: str) -> bool:
        """Keep the sound just made for the start after this one, and drop
        every other that is kept: the one this start began with, and what
        is of another voice or of other words."""
        try:
            kept = KEPT_SOUNDS_DIR / f"boot_intro_{intro_made_of(words)}.wav"
        except Exception as error:
            print(f"[boot] The intro line is not kept from one start to the next: what it is made of cannot be told "
                  f"({type(error).__name__}: {error})")
            return False
        try:
            KEPT_SOUNDS_DIR.mkdir(parents=True, exist_ok=True)
            beside = kept.with_suffix(".new")
            shutil.copyfile(made, beside)
            os.replace(beside, kept)            # whole or not at all, should the power go
            for old in KEPT_SOUNDS_DIR.glob("boot_intro_*.wav"):
                if old != kept:
                    old.unlink()
            return True
        except Exception as error:
            print(f"[boot] The intro line was not kept for the next start: {type(error).__name__}: {error}")
            return False

    # ------------------------------------------------------------------
    # Service polling
    # ------------------------------------------------------------------

    def _first_seen_up(self, name: str) -> bool:
        """Note that a model is loaded. True the first time: it is said once,
        by whichever of the load and the wait sees it first."""
        with self._says_up:
            if self._services_up[name]:
                return False
            self._services_up[name] = True
        print(f"[boot] Service UP: {name}")
        return True

    def _poll_services_once(self) -> bool:
        """Check all services once. Returns True if all are up."""
        for name in self._services_up:
            if not self._services_up[name] and check_service(name) and self._first_seen_up(name):
                bus.emit("boot.service_up", name=name)
        return all(self._services_up.values())

    def _wait_for_services(self) -> list[str]:
        """Wait until both models are loaded, and for as long as one is
        still being loaded. Returns the models she starts without: none,
        unless one could not be loaded or was given up
        (MODELS_GIVEN_UP_AFTER_S). Says once, after BOOT_SERVICE_TIMEOUT_S,
        that it is taking long."""
        start = time.monotonic()
        said_late = False

        while True:
            over = self._loads_over.is_set()        # asked before the look: what is loaded by then is seen by it
            self._a_load_ended.clear()
            if self._poll_services_once():
                self._set_phase(Phase.WAITING_SERVICES, 1.0, "All systems ready")
                return []
            waited = time.monotonic() - start
            missing = [name for name, up in self._services_up.items() if not up]
            if over:
                print(f"[boot] Not loaded: {' and '.join(missing)}; the lines above say why. She starts without, and says so")
                return missing
            if waited >= MODELS_GIVEN_UP_AFTER_S:
                print(f"[boot] Still not loaded after {waited:.0f} s: {' and '.join(missing)}. She starts without, and says so")
                return missing
            if not said_late and waited >= BOOT_SERVICE_TIMEOUT_S:
                said_late = True
                print(f"[boot] Still being loaded after {waited:.0f} s: {' and '.join(missing)}. The boot waits on, and she says so")
                bus.emit("boot.late", names=missing)
                self._say_while_starting(TAKING_LONG)

            svc_prog = self._services_progress()
            elapsed_frac = min(1.0, waited / max(1.0, BOOT_SERVICE_TIMEOUT_S))
            time_prog = 0.7 + 0.29 * elapsed_frac
            prog = max(svc_prog, time_prog)
            self._set_phase(Phase.WAITING_SERVICES, prog, "Loading AI models")
            self._a_load_ended.wait(LOOKS_EVERY_S)

    def _say_while_starting(self, words: str) -> bool:
        """Say a line while the boot's screen is up: the voice makes it, and
        the music gives way to it. The wait for the models stands still for
        as long as it takes to say, so that she is not still saying it when
        her welcome begins. True if it was given to the loudspeaker."""
        from speech.speaker import _local_tts_ready, _synth_to_file
        if not _local_tts_ready.is_set():
            print(f"[boot] The voice has not started, so this was not said: \"{words}\"")
            return False
        made = "/tmp/aura_boot_says.wav"
        try:
            with self._voice_makes:
                _synth_to_file(words, "warm", made)
        except Exception as error:
            print(f"[boot] Not said, the voice did not make it ({type(error).__name__}: {error}): \"{words}\"")
            return False
        self._duck_music()
        try:
            self._alsa_set_vol(CARD_AT)
            self._mic.play_prompt(made)
            self._mic.wait_until_said(timeout=15.0)
            print(f"[boot] Said while starting: \"{words}\"")
            return True
        except Exception as error:
            print(f"[boot] Not said, it could not be played ({type(error).__name__}: {error}): \"{words}\"")
            return False
        finally:
            self._unduck_music()

    # ------------------------------------------------------------------
    # The voice's start (beside the models')
    # ------------------------------------------------------------------

    def _warmup_tts(self) -> None:
        """Wait for the voice's program to have started. Runs on a
        background thread."""
        try:
            import speech.speaker as _spk

            # The voice's program is being started (warm_local_tts_background,
            # in _run); it is a process of its own, so its memory is not the app's.
            _spk._local_tts_ready.wait()
            if not _spk.voice.is_running():
                raise RuntimeError("the voice did not start; the [speaker] line above says why")
            print("[boot] TTS warmup: the voice is ready")
        except Exception as e:
            import traceback
            print(f"[boot] TTS warmup failed (non-fatal): {e}")
            traceback.print_exc()

    def _run(self) -> None:
        """The start, on the daemon thread.

        The intro line is said at once, and the models load on a thread of
        their own meanwhile. Then the models are waited for, the welcome is
        made, and boot.complete is said.
        """
        self._start_time = time.monotonic()
        print("[boot] Orchestrator started")

        # Her first line, before anything else: the screen is up, and its
        # sound was made by the voice at the start before (unless this is
        # the first).
        kept = self._kept_intro()
        saying, said = None, None
        if kept is not None:
            said = kept[1]
            saying = threading.Thread(target=self._say_the_intro, args=(str(kept[0]), "made at the start before"),
                                      daemon=True, name="boot-intro")
            saying.start()
        memlog.delta("boot orchestrator started")

        # ---- Load in-process inference engines (sequential: Whisper first, then LLM) ----
        # Must be sequential: Whisper (~1GB) must claim GPU memory before the LLM
        # to avoid CUDA OOM from fragmentation on Jetson unified memory.
        # A load that fails says so itself and is over at once; one that is
        # late is still inside load(). The wait is told when each is over,
        # and sees for itself what came of it (_poll_services_once).
        def _load_engines():
            try:
                from speech.whisper_engine import whisper_engine
                whisper_engine.load()
                # Only when it is: the load returns without the model when it could not be loaded.
                if whisper_engine.loaded and self._first_seen_up("whisper"):
                    bus.emit("boot.service_up", name="whisper")
                memlog.delta("whisper loaded (in-process)" if whisper_engine.loaded else "whisper NOT loaded (in-process)")
            except Exception as e:
                print(f"[boot] Whisper in-process load failed: {e}")
            self._a_load_ended.set()

            try:
                from llm.engine import llm_engine
                llm_engine.load()
                memlog.delta("LLM loaded (in-process)" if llm_engine.loaded else "LLM NOT loaded (in-process)")
            except Exception as e:
                print(f"[boot] LLM in-process load failed: {e}")
            self._loads_over.set()
            self._a_load_ended.set()

        threading.Thread(target=_load_engines, daemon=True, name="engine-load").start()

        # ---- TTS warmup (parallel, non-blocking) ----
        from speech.speaker import warm_local_tts_background
        warm_local_tts_background()

        tts_ready = threading.Event()
        def _tts_thread():
            self._warmup_tts()
            bus.emit("boot.service_up", name="voice")
            tts_ready.set()
        threading.Thread(target=_tts_thread, daemon=True, name="tts-warmup").start()

        # The music: after her line when its sound was kept, and until the
        # line has been made when it was not.
        if saying is not None:
            saying.join()
            self._unduck_music()
        else:
            self._start_music()
            said = self._make_the_intro_and_say_it()
        # The next start's line, once this start's has been said (its sound
        # is dropped when the next is kept) and while the models are loaded.
        threading.Thread(target=self._make_the_next_intro, args=(said,), daemon=True, name="boot-next-intro").start()

        # ── Wait for services ──────────────────────────────────────
        self._set_phase(Phase.WAITING_SERVICES, self._progress_from_time(),
                        "Loading AI models")
        self.without = self._wait_for_services()

        # ── Wait for TTS warmup ───────────────────────────────────
        if not tts_ready.is_set():
            self._set_phase(Phase.WAITING_SERVICES, 0.97, "Warming up voice")
            print("[boot] Waiting for TTS warmup to finish...")
            tts_ready.wait()

        # ── Choose the post-boot welcome ──────────────────────────
        # A greeting was already spoken during the boot screen. This
        # line is a second one, when the face comes up.
        #
        # A line of the list, made by the voice, with the user's name in
        # it when the app has one. The model is not asked, and no recording
        # stands in for it.
        #
        # A start without a model has no welcome: what she says first is
        # what is wrong (boot/without.py).
        #
        # With a summary report ready, or the question whether a new one is
        # wanted, the welcome is that line (boot/summary.py), and the
        # conversation marks it when it has been said (`_welcome_summary`,
        # handed to it by aura.py).
        self._welcome_wav = None
        self._welcome_summary = ()
        welcome_text = None
        name = ""
        if self.without:
            welcome_text = said_of(self.without)
        else:
            try:
                from boot.conversation_engine import name_to_say, write_greeting
                from boot.summary import summary_greeting
                name = name_to_say(state.active_user_name)
                said, event, values = summary_greeting(True, name)
                if said:
                    self._welcome_summary = (event, values)
                welcome_text = said or write_greeting(name=name)
            except Exception as e:
                print(f"[boot] Greeting was not written: {e}")
        if welcome_text:
            welcome_wav = "/tmp/aura_welcome.wav"
            try:
                from speech.speaker import _synth_to_file
                # The log does not have the user's name
                shown = welcome_text.replace(name, "<name>") if name else welcome_text
                print(f"[boot] Synthesizing welcome: \"{shown}\"")
                with self._voice_makes:
                    ms = _synth_to_file(welcome_text, "warm", welcome_wav)
                self._welcome_wav = welcome_wav
                print(f"[boot] Welcome synthesized: {ms:.0f}ms")
            except Exception as e:
                print(f"[boot] Welcome synth failed: {e}")
                self._welcome_wav = None

        # With no welcome made, aura.py has the voice make one when she is
        # to say it.

        # ── Stop music → complete ─────────────────────────────────
        if self._music_proc and self._music_proc.poll() is None:
            self._set_phase(Phase.WAITING_SERVICES, 0.99, "Almost ready")
            self._stop_music()

        self._set_phase(Phase.COMPLETE, 1.0, "Ready")
        memlog("boot complete (pre-emit)")
        if self.without:
            bus.emit("boot.complete", without=list(self.without))
            print(f"[boot] Complete ({self._elapsed():.1f}s), WITHOUT {' and '.join(self.without)}")
        else:
            bus.emit("boot.complete")
            print(f"[boot] Complete ({self._elapsed():.1f}s)")

