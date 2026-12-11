"""
speech.speaker -- Says what the app has to say: Piper makes each sentence
into sound, and aplay plays it.

Two threads. One makes the sound of each thing in the order it was asked
for; the other plays the sounds. So the next sentence of an answer is made
while the one before it is played, and what lies between two sentences is the
pause the first one ends with. (Made only when the one before had been
played to its end, a sentence began 1.4 to 3.6 s after the last at the speed
the Orin Nano makes speech.)

    listens: "llm.sentence"   text=str      a sentence of the reply
             "mute.toggled"   muted=bool    muted: stop, and say nothing until unmuted
             "bargein"                      the user spoke over Aura: stop
    emits:   "tts.started"                  there is something to say; before its first sound
             "tts.finished"                 all of it has been said, or speech was stopped
             "tts.sentence"   text=str      the sentence whose sound begins now, as it is written
             "tts.amplitude"  level=float   how loud the sound being played is, 0 to 1

The voice is a Piper model (VITS, an ONNX file of about 60 MB, on the CPU).
Zero Qt imports.
"""

from __future__ import annotations

import os
import queue
import re
import subprocess
import threading
import time
import wave
from collections import Counter
from dataclasses import dataclass
from typing import Optional

import numpy as np

from core.bus import bus
from core.config import (
    ALSA_MIXER_DEVICE, ALSA_PLAYBACK_DEVICE, TTS_VOLUME, TTS_GAIN,
    PIPER_MODEL_PATH, PIPER_SAMPLE_RATE, PIPER_LENGTH_SCALE,
    PIPER_NOISE_SCALE, PIPER_NOISE_W,
)
from core.state import state
from core.diaglog import said as _diag_said
from core.memlog import memlog

# Silence after each sentence, so the sound card has played its last syllable
# before aplay closes it.
END_SILENCE_S = 0.15

# How much longer than a sound lasts aplay may take to play it. After that it
# is killed: a sound card that has stopped taking sound must not leave Aura
# "speaking", and the listener deaf, for good.
APLAY_PATIENCE_S = 5.0

# How often the loudness of the sound being played is put on the bus.
LEVEL_S = 0.02


# ---------------------------------------------------------------------------
# What is said: the text as Piper is given it
# ---------------------------------------------------------------------------

# Marks the model sometimes writes that are not to be read out: <pause> and
# the like, and Markdown's asterisks and heading signs.
_NOT_SPOKEN = [
    (re.compile(r"<[^>]+>"), ""),
    (re.compile(r"\*+|#+(?=\s|$)"), ""),
]

# Written forms Piper reads wrongly, and the words it is given instead. Each
# was looked up in what Piper makes of the text (PiperVoice.phonemize):
# "Dr. Patel" came out as two sentences, "Doctor." and "Patel"; "Ms." as "em
# ess"; and a full stop inside a sentence is taken for a pause below, which
# cut "8 a.m. and" and "e.g. the car" in two.
_WORDS_FOR = [
    (re.compile(r"\bMr\."), "Mister"),
    (re.compile(r"\bMrs\."), "Missus"),
    (re.compile(r"\bMs\."), "Miz"),
    (re.compile(r"\bDr\."), "Doctor"),
    (re.compile(r"\bProf\."), "Professor"),
    # "am" and "pm"; the full stop goes when the sentence goes on after it
    (re.compile(r"\b([aApP])\.[mM]\.(?=\s+[a-z0-9])|\b([aApP])\.[mM]\b"),
     lambda found: (found.group(1) or found.group(2)).lower() + "m"),
    (re.compile(r"\be\.g\."), "for example"),
    (re.compile(r"\bi\.e\."), "that is"),
    (re.compile(r"\bvs\."), "versus"),
    (re.compile(r"\s*°C\b"), " degrees Celsius"),
    (re.compile(r"\s*°F\b"), " degrees Fahrenheit"),
    # "5:00 pm" was read "five zero zero pm", and "7:05" "seven zero five".
    (re.compile(r"\b(\d{1,2}):00(?=\s*[aApP][mM]\b)"), r"\1"),
    (re.compile(r"\b(\d{1,2}):00\b(?!:)"), r"\1 o'clock"),
    (re.compile(r"\b(\d{1,2}):0(\d)\b(?!:)"), r"\1 oh \2"),
]

# A number to dial or to copy down, not a quantity: seven digits or more with
# no comma or point in them, in one group or in several with spaces or hyphens
# between ("0800 555 0142", "555-0142", "4471902"). Piper read "020 7946 0143"
# as "zero twenty, seven thousand nine hundred forty-six, zero one four
# three"; it is given every digit, with a pause between the groups. A date
# written 2026-11-09 and the years 2024-2025 are left alone.
#
# So is a code: capital letters and, straight after them or after a hyphen,
# three digits or more of which the first two stand together ("RA-22017",
# "TP1351", "HH-4471-K"; not "M25", "F2" or "Q4-2025"). Piper read
# "HL-20-883154" as "H L twenty dash eight hundred eighty-three thousand one
# hundred fifty-four"; the letters are given one by one as well, with a
# pause after them.
_NUMBER_TO_COPY = re.compile(r"(?<![\d$£€.,:/])(?:\b([A-Z]{1,5})(-?))?(\+?)(\d+(?:[ -]\d+)*)(?![.,:/]?\d)(-[A-Z]{1,5}\b)?")
_DATE = re.compile(r"\d{4}-\d\d-\d\d|(?:19|20)\d\d-(?:19|20)\d\d")

# An amount with its sign: "$1,250.75" was read "dollar one thousand two
# hundred fifty point seven five". Not "$3.5 million", which is left as it is.
_MONEY = re.compile(r"([$£€])(\d+(?:,\d{3})*)(?:\.(\d\d))?(?!\d|\.\d|\s*(?:thousand|million|billion)\b)")
_MONEY_WORDS = {"$": ("dollar", "dollars", "cent", "cents"),
                "£": ("pound", "pounds", "penny", "pence"),
                "€": ("euro", "euros", "cent", "cents")}


def _digit_by_digit(number: re.Match) -> str:
    letters, hyphen, plus, groups, ending = number.groups()
    digits = sum(character.isdigit() for character in groups)
    code = letters and digits >= 3 and re.match(r"\d\d", groups)
    if not code and (digits < 7 or _DATE.fullmatch(groups)):
        return number.group(0)
    said = ("plus " if plus else "") + ", ".join(" ".join(group) for group in re.split("[ -]", groups))
    if code:
        return f"{' '.join(letters)}, {said}" + (f", {' '.join(ending[1:])}" if ending else "")
    return f"{letters or ''}{hyphen or ''}{said}{ending or ''}"


def _in_words(amount: re.Match) -> str:
    one, many, part, parts = _MONEY_WORDS[amount.group(1)]
    whole, hundredths = amount.group(2), int(amount.group(3) or 0)
    said = f"{whole} {one if whole == '1' else many}"
    return f"{said} and {hundredths} {part if hundredths == 1 else parts}" if hundredths else said


def spoken(text: str) -> str:
    """`text` as Piper is given it: without the marks that are not read out,
    with words for what Piper reads wrongly, and ending as a sentence."""
    for pattern, instead in _NOT_SPOKEN + _WORDS_FOR:
        text = pattern.sub(instead, text)
    text = _MONEY.sub(_in_words, _NUMBER_TO_COPY.sub(_digit_by_digit, text))
    text = " ".join(text.split())
    if text and not re.search(r"[.!?][\"')\]]*$", text):
        text += "."
    return text


def written(text: str) -> str:
    """`text` as the screen shows it while it is said: as the model wrote
    it, without the marks that are not read out."""
    for pattern, instead in _NOT_SPOKEN:
        text = pattern.sub(instead, text)
    return " ".join(text.split())


def _is_garbage(text: str) -> bool:
    """One letter or one word over and over ("GGGGGG", "the the the the"):
    what the model writes when its sampling has gone wrong (seen after an
    interrupted reply, before the engine was changed). Never said."""
    letters = [character.lower() for character in text if character.isalpha()]
    if len(letters) >= 2 and len(set(letters)) == 1:
        return True
    if len(letters) >= 5 and Counter(letters).most_common(1)[0][1] / len(letters) > 0.70:
        return True
    words = text.lower().split()
    return any(len(set(words[at:at + 4])) == 1 for at in range(len(words) - 3))


# ---------------------------------------------------------------------------
# Piper: text to sound
# ---------------------------------------------------------------------------

_piper_voice = None
_piper_synth_config = None
_local_tts_ready = threading.Event()            # set when loading the voice is over, whether it worked or not


def _get_piper():
    """The voice, loaded on first use and kept."""
    global _piper_voice, _piper_synth_config
    if _piper_voice is not None:
        return _piper_voice

    memlog.delta("speaker: before Piper load")
    from piper import PiperVoice
    from piper.config import SynthesisConfig

    _piper_synth_config = SynthesisConfig(
        length_scale=PIPER_LENGTH_SCALE,
        noise_scale=PIPER_NOISE_SCALE,
        noise_w_scale=PIPER_NOISE_W,
        normalize_audio=False,                  # _normalize_audio does it
    )
    _piper_voice = PiperVoice.load(str(PIPER_MODEL_PATH))
    print(f"[speaker] Piper loaded: {PIPER_MODEL_PATH} (sr={PIPER_SAMPLE_RATE})")
    memlog.delta("speaker: Piper loaded")
    return _piper_voice


def warm_local_tts_background() -> None:
    """Load the voice on a thread of its own; the boot does not wait for it."""
    def load() -> None:
        try:
            _get_piper()
            print("[speaker] Local TTS pipeline warm (Piper ready)")
        except Exception as error:
            print(f"[speaker] Local TTS warmup failed: {error}")
        finally:
            _local_tts_ready.set()
    threading.Thread(target=load, daemon=True, name="tts-local-warm").start()


def _piper_sentences(text: str) -> list[np.ndarray]:
    """The sound of `text` as Piper makes it, float32: one sound for each
    sentence Piper finds in it."""
    voice = _get_piper()
    return [chunk.audio_float_array for chunk in voice.synthesize(text, syn_config=_piper_synth_config)]


# Piper is given a sentence whole, and the pauses inside it are the voice's
# own. (It used to be given a sentence in pieces, cut at every comma, so the
# voice began again at each one; and every pause was filled with noise, which
# at the loudness speech is given lay 35 dB under the speech and was heard as
# a hiss after every phrase.)
#
# The silence a sentence ends with, in seconds, by its last mark.
_PAUSE_AFTER = {'.': 0.35, '!': 0.35, '?': 0.40}
_LAST_MARK = re.compile(r"([.!?])[\"')\]]*$")

# A sentence's sound fades in and out over this long, so that there is no
# click where it meets the silence.
_XFADE_SAMPLES = int(PIPER_SAMPLE_RATE * 0.012)


def _silence(seconds: float) -> np.ndarray:
    return np.zeros(int(PIPER_SAMPLE_RATE * seconds), dtype=np.float32)


def _faded(audio: np.ndarray) -> np.ndarray:
    if len(audio) < _XFADE_SAMPLES * 2:
        return audio
    audio = audio.copy()
    audio[:_XFADE_SAMPLES] *= np.linspace(0, 1, _XFADE_SAMPLES, dtype=np.float32)
    audio[-_XFADE_SAMPLES:] *= np.linspace(1, 0, _XFADE_SAMPLES, dtype=np.float32)
    return audio


def _piper_synthesize(text: str) -> np.ndarray:
    """The sound of `text`, float32, at the loudness speech is given and
    ending with its pause. Text of several sentences has a pause after each."""
    sounds = [_faded(sound) for sound in _piper_sentences(text.strip()) if sound.size]
    if not sounds:
        return np.array([], dtype=np.float32)
    # The loudness is set from the speech alone: with the silence counted in,
    # a short sentence would be made louder than a long one.
    speech = _normalize_audio(np.concatenate(sounds))
    last = _LAST_MARK.search(text.strip())
    parts = []
    for sound in np.split(speech, np.cumsum([sound.size for sound in sounds])[:-1]):
        parts += [sound, _silence(_PAUSE_AFTER["."])]
    parts[-1] = _silence(_PAUSE_AFTER[last.group(1)] if last else _PAUSE_AFTER["."])
    return np.concatenate(parts)


# ---------------------------------------------------------------------------
# How loud the speech is made
# ---------------------------------------------------------------------------

# Speech is brought to this average level (RMS, of full scale) and then
# multiplied by TTS_GAIN.
_TARGET_RMS = 0.05

# The loudest a sample may be, of full scale, and the stretch of speech that
# is turned down together around one that would be louder.
_PEAK = 0.95
_PEAK_BLOCK_S = 0.005


def _normalize_audio(audio_np: np.ndarray) -> np.ndarray:
    """Normalize audio to a consistent RMS level, then apply TTS_GAIN."""
    if audio_np.size == 0:
        return audio_np
    rms = float(np.sqrt(np.mean(audio_np ** 2)))
    if rms < 1e-8:
        return audio_np
    gain = (_TARGET_RMS / rms) * TTS_GAIN
    return _hold_the_peaks(audio_np * gain)


def _hold_the_peaks(audio_np: np.ndarray, rate: int = PIPER_SAMPLE_RATE) -> np.ndarray:
    """Turn the loudest moments down far enough to fit, and leave the rest.

    At TTS_GAIN the loud syllables of a sentence reach 1.6 to 2.3 times full
    scale (measured on the board's voice). They used to be cut off flat at
    full scale, which is heard as distortion. Here each 5 ms of the speech
    is turned down by what its loudest sample needs, or what a neighbour up
    to 10 ms away needs if that is more, and the change is spread evenly
    from one 5 ms to the next, so the shape of the wave is kept.
    """
    if float(np.abs(audio_np).max()) <= _PEAK:
        return audio_np
    block = max(1, int(rate * _PEAK_BLOCK_S))
    blocks = -(-audio_np.size // block)
    loudest = np.abs(np.pad(audio_np, (0, blocks * block - audio_np.size))).reshape(blocks, block).max(axis=1)
    needed = np.minimum(1.0, _PEAK / np.maximum(loudest, 1e-9))
    # A sample gets a gain between its own block's and a neighbour's. Both
    # are the least needed over two blocks either side, so neither is more
    # than the sample's own block needs.
    around = np.pad(needed, 2, constant_values=1.0)
    least = np.min([around[i:i + blocks] for i in range(5)], axis=0)
    middles = np.arange(blocks) * block + block / 2
    return audio_np * np.interp(np.arange(audio_np.size), middles, least).astype(audio_np.dtype)


def _set_volume() -> None:
    """Set the loudspeaker to TTS_VOLUME. Done once, when the speaker starts;
    the volume does not follow the room's noise."""
    vol_pct = int(TTS_VOLUME * 100) if TTS_VOLUME <= 2.0 else int(TTS_VOLUME)
    # The name of the sound card's volume control differs between cards
    for ctrl in ("PCM", "Speaker", "Master"):
        try:
            subprocess.run(
                ["amixer", "-D", ALSA_MIXER_DEVICE, "sset", ctrl, f"{vol_pct}%"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                check=True, timeout=2,
            )
            print(f"[speaker] Volume set to {vol_pct}% ({ctrl} of {ALSA_MIXER_DEVICE})")
            return
        except Exception:
            continue
    print(f"[speaker] The volume of {ALSA_MIXER_DEVICE} could not be set to {vol_pct}%: amixer took none of PCM, Speaker, Master")


# ---------------------------------------------------------------------------
# A sound, ready to be played
# ---------------------------------------------------------------------------

@dataclass
class _Sound:
    said: str                   # the words, or the name of the recording
    seconds: float
    levels: np.ndarray          # its loudness every LEVEL_S, from 0 to 1 of its loudest moment
    made_s: float = 0.0         # how long Piper took
    pcm: bytes = b""            # speech: 16-bit samples at PIPER_SAMPLE_RATE, piped to aplay
    file: str = ""              # a recording: the WAV file aplay is given
    written: str = ""           # speech: the sentence as the screen shows it


def _levels(samples: np.ndarray, rate: int) -> np.ndarray:
    block = max(1, int(rate * LEVEL_S))
    blocks = samples.size // block
    levels = np.sqrt(np.mean(samples[:blocks * block].reshape(blocks, block) ** 2, axis=1))
    return levels / levels.max() if blocks and levels.max() > 1e-6 else levels


def _speech(text: str, written: str) -> _Sound:
    """The sound of `text`, at the loudness speech is given."""
    began = time.perf_counter()
    audio = _piper_synthesize(text)
    if audio.size == 0:
        raise ValueError("Piper made no sound of it")
    silence = np.zeros(int(PIPER_SAMPLE_RATE * END_SILENCE_S), dtype=np.int16)
    pcm = np.concatenate([(audio * 32767.0).astype(np.int16), silence])
    return _Sound(said=text, seconds=pcm.size / PIPER_SAMPLE_RATE, levels=_levels(audio, PIPER_SAMPLE_RATE),
                  made_s=time.perf_counter() - began, pcm=pcm.tobytes(), written=written)


def _recording(path: str) -> _Sound:
    """A WAV file as it is; read here for how long and how loud it is."""
    with wave.open(path) as file:
        rate, channels = file.getframerate(), file.getnchannels()
        samples = np.frombuffer(file.readframes(file.getnframes()), dtype=np.int16)[::channels]
    return _Sound(said=os.path.basename(path), seconds=samples.size / rate,
                  levels=_levels(samples.astype(np.float32) / 32768.0, rate), file=path)


def _synth_to_file(text: str, style: str, out_path: str) -> float:
    """Write `text` as speech to a WAV file; the boot makes its lines this
    way. Returns how long it took, in ms. (`style` does nothing: this voice
    has one. The boot's lines each carry one, from an earlier voice.)"""
    began = time.perf_counter()
    text = spoken(text)
    if not text:
        return 0.0
    audio = _piper_synthesize(text)
    with wave.open(out_path, "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(PIPER_SAMPLE_RATE)
        file.writeframes((audio * 32767.0).astype(np.int16).tobytes())
    return (time.perf_counter() - began) * 1000


def _show_loudness(levels: np.ndarray, over: threading.Event) -> None:
    """Put the loudness of the sound being played on the bus as it plays, for
    the screen; `over` is set when the sound has ended or was stopped."""
    began = time.monotonic()
    for number, level in enumerate(levels):
        if over.wait(max(0.0, began + number * LEVEL_S - time.monotonic())):
            break
        bus.emit("tts.amplitude", level=float(level))
    bus.emit("tts.amplitude", level=0.0)


# ---------------------------------------------------------------------------
# The speaker
# ---------------------------------------------------------------------------

class Speaker:
    """Says texts and plays recordings, one after the other in the order they
    were asked for, until told to stop."""

    def __init__(self) -> None:
        self._to_make: queue.Queue = queue.Queue()      # (stops, when asked, text or WAV path, is it a file, the text for the screen)
        self._to_play: queue.Queue = queue.Queue()      # (stops, when asked, _Sound)
        self._threads: list[threading.Thread] = []
        # The lock keeps what follows in step, and "tts.started" and
        # "tts.finished" in the order things happened.
        self._lock = threading.RLock()
        self._stops = 0                 # how often speech has been stopped; what was asked for before the last time is dropped
        self._waiting = 0               # things asked for since then that have not been played to their end
        self._aplay: Optional[subprocess.Popen] = None
        self._muted = False             # while muted nothing is said

        bus.on("llm.sentence", lambda text="", **_kw: self.enqueue(text))
        bus.on("mute.toggled", self._on_mute_toggled)
        bus.on("bargein", lambda **_kw: self.interrupt())

    # ----- What the app asks for -----

    def enqueue(self, text: str) -> None:
        """Say `text`, after everything asked for before it."""
        shown, text = written(text), spoken(text)
        if _is_garbage(text):
            print(f"[speaker] Dropped degenerate output: {text[:50]!r}")
        elif any(character.isalnum() for character in text):
            self._ask(text, shown=shown)

    def enqueue_wav(self, wav_path: str) -> None:
        """Play a recording, after everything asked for before it."""
        if os.path.exists(wav_path):
            self._ask(wav_path, is_file=True)
        else:
            print(f"[speaker] Pre-synth WAV not found: {wav_path}")

    def is_playing(self) -> bool:
        """Whether there is anything still to be said, the sound being
        played included."""
        return self._waiting > 0

    def interrupt(self) -> None:
        """Stop: the sound being played ends at once, and nothing that was
        asked for until now is said."""
        with self._lock:
            self._stops += 1
            if self._aplay is not None:
                self._aplay.kill()
            if self._waiting:
                self._waiting = 0
                self._speaking(False)

    def start(self) -> None:
        if not self._threads:
            self._threads = [threading.Thread(target=self._make_sounds, daemon=True, name="speaker-make"),
                             threading.Thread(target=self._play_sounds, daemon=True, name="speaker-play")]
            for thread in self._threads:
                thread.start()

    def stop(self) -> None:
        """Stop speaking and end the two threads."""
        self.interrupt()
        self._to_make.put(None)
        self._to_play.put(None)
        self._threads = []

    # ----- Inside -----

    def _on_mute_toggled(self, muted: bool = False, **_kw) -> None:
        with self._lock:
            self._muted = muted
            if muted:
                self.interrupt()

    def _ask(self, what: str, is_file: bool = False, shown: str = "") -> None:
        with self._lock:
            if self._muted:
                return
            self._waiting += 1
            if self._waiting == 1:
                # Before any sound, so the listener stops listening in time.
                self._speaking(True)
            self._to_make.put((self._stops, time.monotonic(), what, is_file, shown))

    def _speaking(self, speaking: bool) -> None:
        state.playing = speaking
        if speaking:
            bus.emit("tts.started")
        else:
            bus.emit("tts.finished")

    def _over(self, stops: int) -> None:
        """One thing asked for has been played to its end, or could not be."""
        with self._lock:
            if stops == self._stops:
                self._waiting -= 1
                if self._waiting == 0:
                    self._speaking(False)

    def _make_sounds(self) -> None:
        while (asked := self._to_make.get()) is not None:
            stops, asked_at, what, is_file, shown = asked
            if stops != self._stops:
                continue
            try:
                sound = _recording(what) if is_file else _speech(what, shown)
            except Exception as error:
                print(f"[speaker] Cannot say {what[:70]!r}: {error}")
                self._over(stops)
                continue
            self._to_play.put((stops, asked_at, sound))

    def _play_sounds(self) -> None:
        _set_volume()
        print(f"[speaker] Started (aplay -> {ALSA_PLAYBACK_DEVICE})")
        while (ready := self._to_play.get()) is not None:
            stops, asked_at, sound = ready
            try:
                self._play(stops, asked_at, sound)
            except Exception as error:
                print(f"[speaker] Cannot play {sound.said[:70]!r}: {error}")
            finally:
                self._over(stops)

    def _play(self, stops: int, asked_at: float, sound: _Sound) -> None:
        """Run aplay on one sound and wait until it has been played, or
        until interrupt() kills aplay."""
        command = (["aplay", "-D", ALSA_PLAYBACK_DEVICE, sound.file] if sound.file else
                   ["aplay", "-D", ALSA_PLAYBACK_DEVICE, "-f", "S16_LE", "-r", str(PIPER_SAMPLE_RATE), "-c", "1",
                    "--buffer-size", "4096"])             # a small buffer: the first sound comes sooner
        with self._lock:
            if stops != self._stops:
                return
            aplay = self._aplay = subprocess.Popen(command, stdin=None if sound.file else subprocess.PIPE,
                                                   stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        waited = time.monotonic() - asked_at
        if sound.written:
            bus.emit("tts.sentence", text=sound.written)
        if sound.file:
            print(f"[speaker] Playing {sound.said} ({sound.seconds:.1f} s)")
        else:
            print(f"[speaker] Saying {sound.seconds:.1f} s, made in {sound.made_s:.2f} s, "
                  f"begun {waited:.2f} s after it was asked for: \"{sound.said[:70]}\"")
            _diag_said(sound.said[:70], waited * 1000)
        over = threading.Event()
        threading.Thread(target=_show_loudness, args=(sound.levels, over), daemon=True, name="speaker-loudness").start()
        try:
            _, error = aplay.communicate(input=sound.pcm or None, timeout=sound.seconds + APLAY_PATIENCE_S)
        except subprocess.TimeoutExpired:
            aplay.kill()
            _, error = aplay.communicate()
            print(f"[speaker] aplay was still running {APLAY_PATIENCE_S:.0f} s after the sound should have ended; killed")
        finally:
            over.set()
            with self._lock:
                self._aplay = None
        if aplay.returncode and stops == self._stops:
            print(f"[speaker] aplay failed (exit {aplay.returncode}): {error.decode(errors='replace').strip()[-300:]}")
