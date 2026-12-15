"""The simulation's user: the audio of someone saying the wake phrase and a question.

A question written as text is spoken by one of macOS's voices (`say`), after
the wake phrase or exactly as written. A question given as a WAV file is
used as it is, so a recording made with the real microphone on the board can
be played back through the app here.
"""

from __future__ import annotations

import hashlib
import shutil
import subprocess
import tempfile
import wave
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from room import RATE

# The wake word's model hears half of macOS's voices. Of the twenty-three
# English ones tried with "Hey Aura" (tools/wake_word/trial.py), Daniel scored
# highest at every level (0.95 to 0.96), eleven were under 0.5 at every level,
# and Samantha scored 0.80 when quiet and 0.37 at full scale. With "Hey
# Jarvis", the model before, Daniel was the only one above 0.6 at every level.
VOICE = "Daniel"
SPOKEN_PEAK = 0.25          # loudest sample of the voice at the microphone (full scale is 1), before the app's MIC_GAIN
PAUSE_AFTER_WAKE_S = 0.3    # between the wake phrase and the question
PAUSE_BEFORE_SOUND_S = 1.0  # between what is said and a sound that follows it
QUIET_BEFORE_S = 0.5        # room noise before the wake phrase
SILENCE = 0.02              # a spoken clip begins and ends where it passes this share of its peak


@dataclass
class Utterance:
    sound: np.ndarray               # what the microphone hears: float samples, mono or one column per channel
    wake_ends_s: float | None       # where the wake phrase ends, in seconds from the start; None for a recording
    question_starts_s: float | None # where the question starts; None for a recording
    ends_s: float                   # where the last word ends


# A folder the voice is kept in (simulate.py --spoken): what has been said
# once is taken from there, so a machine without macOS's `say` (a board) can
# ask what a Mac has said before.
KEPT: Path | None = None
# What has been said in this run: `say` takes half a second over a sentence,
# and a reply that is to come a fifth of a second after Aura's last sound is
# made before she has finished (simulate.py).
_said: dict[str, np.ndarray] = {}


def speak(text: str) -> np.ndarray:
    """`text` in the simulated user's voice: mono float samples, no silence at either end."""
    if text not in _said:
        _said[text] = _speak(text)
    return _said[text]


def _speak(text: str) -> np.ndarray:
    kept = KEPT / f"{hashlib.sha1(f'{VOICE}: {text}'.encode()).hexdigest()[:16]}.wav" if KEPT else None
    if kept and kept.exists():
        return read_wav(kept)
    if not shutil.which("say"):
        raise SystemExit(f'There is no `say` on this machine to speak "{text}" with'
                         + (f", and {KEPT} does not have it." if KEPT else
                            "; run the scenario on a Mac with --spoken DIR and give that folder here."))
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "spoken.wav"
        subprocess.run(["say", "-v", VOICE, "-o", str(path), f"--data-format=LEI16@{RATE}", text], check=True)
        sound = read_wav(path)
    first, last = speech_span(sound)
    sound = sound[first:last] * (SPOKEN_PEAK / np.abs(sound).max())
    if kept:
        with wave.open(str(kept), "wb") as file:
            file.setnchannels(1)
            file.setsampwidth(2)
            file.setframerate(RATE)
            file.writeframes(np.clip(sound * 32768.0, -32768, 32767).astype(np.int16).tobytes())
        return read_wav(kept)       # what a machine that takes it from the folder is given
    return sound


def read_wav(path: Path) -> np.ndarray:
    """A 16-bit, 16 kHz WAV file as float samples: mono, or one column per channel."""
    with wave.open(str(path), "rb") as file:
        if (file.getframerate(), file.getsampwidth()) != (RATE, 2):
            raise ValueError(f"{path}: the microphone gives 16-bit audio at {RATE} Hz; this file is "
                             f"{8 * file.getsampwidth()}-bit at {file.getframerate()} Hz")
        channels = file.getnchannels()
        samples = np.frombuffer(file.readframes(file.getnframes()), np.int16).astype(np.float32) / 32768.0
    return samples if channels == 1 else samples.reshape(-1, channels)


def speech_span(sound: np.ndarray) -> tuple[int, int]:
    """The first sample of speech in `sound` and the one after the last."""
    level = np.abs(sound if sound.ndim == 1 else sound[:, 0])
    loud = np.flatnonzero(level > SILENCE * level.max())
    return int(loud[0]), int(loud[-1]) + 1


def asking(wake_phrase: str, question: str, quiet_before_s: float = QUIET_BEFORE_S) -> Utterance:
    """The user says the wake phrase, pauses, and asks `question`. The first
    sound comes `quiet_before_s` after the start."""
    wake = speak(wake_phrase.title() + ".")
    asked = speak(question)
    quiet, pause = int(quiet_before_s * RATE), int(PAUSE_AFTER_WAKE_S * RATE)
    sound = np.concatenate([np.zeros(quiet, np.float32), wake, np.zeros(pause, np.float32), asked])
    wake_ends = quiet + len(wake)
    return Utterance(sound, wake_ends / RATE, (wake_ends + pause) / RATE, len(sound) / RATE)


def saying(words: str, then: np.ndarray | None = None, quiet_before_s: float = QUIET_BEFORE_S,
           a_question: bool = False) -> Utterance:
    """The user says exactly `words`: no wake phrase unless it is among them.
    `then` is a sound heard a moment later that is not the user speaking.
    The first sound comes `quiet_before_s` after the start. With
    `a_question` the words are a question said with no wake phrase (a reply
    to what Aura has just said), and where it starts is kept."""
    quiet = int(quiet_before_s * RATE)
    parts = [np.zeros(quiet, np.float32), speak(words)]
    if then is not None:
        parts += [np.zeros(int(PAUSE_BEFORE_SOUND_S * RATE), np.float32), then]
    sound = np.concatenate(parts)
    return Utterance(sound, None, quiet / RATE if a_question else None, len(sound) / RATE)


def recorded(path: Path) -> Utterance:
    """A recording of someone saying the wake phrase and a question."""
    sound = read_wav(path)
    return Utterance(sound, None, None, speech_span(sound)[1] / RATE)
