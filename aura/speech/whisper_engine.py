"""
speech.whisper_engine -- Whisper (faster-whisper) inside the app: audio in, text out.

Thread-safe via core.gpu.gpu_lock.
"""

from __future__ import annotations

import os
import time
from typing import Callable, Optional

import numpy as np

from core.gpu import gpu_lock

# ── Config ──

MODEL_NAME = "distil-whisper/distil-large-v3.5-ct2"
BEAM_SIZE = 1           # greedy — fastest for short conversational utterances
TEMPERATURE = 0.0
PATIENCE = 1.0
LENGTH_PENALTY = 1.0
# On the Jetson's GPU, beside the LLM. Not on the CPU: the Jetson build of
# CTranslate2 has float32 only there, which takes the memory the LLM needs.
DEVICE = "cuda"
# The precision Whisper computes in. Measured on an earlier board, which had
# the Orin NX's GPU at the same clock and 8 GB of memory, with 80 recordings
# of 40 questions (five voices, played through the puck's loudspeaker into
# its microphone): float16 gave the same transcript as
# "int8" for every one, took 1.60 s a recording instead of 1.73, and loaded in
# 2.2 s instead of 5.8. The model's file is float16, and for "int8" CTranslate2
# converts it at each load and then runs it as int8_float16 on this GPU.
# int8_float32 took 1.95 s, and float32 did not fit in that board's memory.
COMPUTE_TYPE = "float16"
# How many seconds of sound the model's encoder is given. It is the encoder
# that takes the time: faster-whisper fills every recording up with silence
# to the 30 s the model was trained on, and the encoder then takes 1.49 s of
# the 1.62 s a transcription takes, for a word as for a long question. With 24
# the same 80 recordings and three of noise came out word for word the same,
# in 1.25 s instead of 1.60. With 22 the room with nothing said became "Thank
# you." in place of "you", with 20 one sentence in 80 was wrong, and with 15
# most sentences were written twice. The user chose 24 on 11 December. The
# listener's longest recording is 24 s (MAX_RECORD_S, 15 s until 23 December); a
# longer one would be transcribed in pieces of this length.
ENCODER_WINDOW_S = 24
_WHOLE_WINDOW_S = 30        # what faster-whisper gives the encoder when left alone
# Whisper is given the names of his documents, and nothing else, as words
# it is to know (faster-whisper's `hotwords`, which go before the transcript
# as text said earlier would): at most this many characters of them, the
# last changed first (`llm.library.names_of_documents`, which aura.py gives
# it), read again whenever the ingest's set changes. None: none. The puck
# wrote a name of two words that one of its documents' names has run
# together, said after "the game", as the possessive and two lower-case
# words, five times of eleven on 27 and 28 December, and nothing was found
# of it. Said by the simulation's voice at three rates on 29 December with
# the room's noise, it was written as the document writes it 3 times in 12
# with no names and 10 to 12 with the names of the puck's four documents,
# and as the possessive 6 times with none and never with them. Thirty things
# said that name nothing of his were written the same either way. Given the
# names of the things the documents are about as well, it came out right
# fewer times (7 to 8) and a sentence was once written twice: they are not
# given.
#
# A prompt makes Whisper sure there is speech: with the names its no-speech
# score read 0.00 for a door slam, the hum, the chords and the room as for a
# sentence (0.01 to 0.22 without). That score is therefore taken without
# them, of the same pass of the encoder: one step of the decoder more (0.05 s
# on a Mac's CPU), the score Whisper gives with no prompt to the fourth
# decimal. None of those sounds was written as a name, with the names or
# with the things' names after them. Before 29 December Whisper
# was given no prompt at all: one that was a sentence made it sure of
# everything, came back as the transcript of a noise, and scored short
# answers worse.
NAMES_GIVEN = 400


def _give_the_encoder(seconds: int) -> bool:
    """Have faster-whisper fill a recording up to `seconds` instead of 30;
    False, with the reason in the log, if this faster-whisper cannot be made to.

    It has no setting for this: `chunk_length` cuts the audio at that length
    and each piece is still filled up to 30 s, by the `pad_or_trim` its
    transcribe module calls with no length. So that name is given a
    `pad_or_trim` which fills up to `seconds` (a hundred frames a second)."""
    import faster_whisper.audio
    import faster_whisper.transcribe
    if not hasattr(faster_whisper.transcribe, "pad_or_trim"):
        print(f"[whisper_engine] This faster-whisper fills a recording another way; "
              f"the encoder is given {_WHOLE_WINDOW_S} s, not {seconds}")
        return False
    whole = faster_whisper.audio.pad_or_trim

    def pad_or_trim(array, length: int = seconds * 100, *, axis: int = -1):
        return whole(array, length, axis=axis)

    faster_whisper.transcribe.pad_or_trim = pad_or_trim
    return True


class _ItsOwnNoSpeech:
    """A result of the decoder with the no-speech score of another run on the same sound."""

    def __init__(self, result, no_speech_prob: float) -> None:
        self._result, self.no_speech_prob = result, no_speech_prob

    def __getattr__(self, name):
        return getattr(self._result, name)


def _no_speech_without_the_names(model) -> bool:
    """Have `model` (a faster-whisper WhisperModel) score whether there is speech as it does with no
    prompt when it is given words to know; False, with the reason in the log, if it cannot be made to.

    Each piece of a recording is encoded once and decoded in `generate_with_fallback`, with the
    words before the start of the transcript. This runs one step of the decoder more on the same
    output of the encoder, from the start alone, and its no-speech score is the one the piece is
    given, which faster-whisper also decides by whether a piece is silence."""
    given = getattr(model, "generate_with_fallback", None)
    if given is None or not hasattr(model, "model"):
        print("[whisper_engine] This faster-whisper decodes another way; Whisper is given no names")
        return False

    def generate_with_fallback(encoder_output, prompt, tokenizer, options):
        result, *rest = given(encoder_output, prompt, tokenizer, options)
        if options.hotwords:
            start = [*tokenizer.sot_sequence, *([tokenizer.no_timestamps] if options.without_timestamps else [])]
            alone = model.model.generate(encoder_output, [start], max_length=len(start) + 1,
                                         return_no_speech_prob=True, beam_size=1)[0]
            result = _ItsOwnNoSpeech(result, alone.no_speech_prob)
        return (result, *rest)

    model.generate_with_fallback = generate_with_fallback
    return True


class WhisperEngine:
    """In-process faster-whisper wrapper with GPU locking."""

    def __init__(self) -> None:
        self._model = None
        self._loaded = False
        self._window_s = _WHOLE_WINDOW_S        # what the encoder is given; set when the model is loaded
        self._names_given = False               # whether it can be given the names (set when it is loaded)
        self._names_from: Optional[Callable[[int], str]] = None
        self._names = ""                        # what it was given last
        self._names_failed: Optional[str] = None

    @property
    def loaded(self) -> bool:
        return self._loaded

    def load(self) -> bool:
        """Load faster-whisper model onto GPU.  Called once during boot."""
        if self._loaded:
            return True
        try:
            from faster_whisper import WhisperModel

            hf_cache = os.path.expanduser("~/.cache/huggingface/hub")
            if ENCODER_WINDOW_S != _WHOLE_WINDOW_S and _give_the_encoder(ENCODER_WINDOW_S):
                self._window_s = ENCODER_WINDOW_S
            print(f"[whisper_engine] Loading {MODEL_NAME} ({COMPUTE_TYPE}, "
                  f"the encoder is given {self._window_s} s)...")
            t0 = time.monotonic()
            self._model = WhisperModel(
                MODEL_NAME,
                device=DEVICE,
                compute_type=COMPUTE_TYPE,
                download_root=hf_cache,
            )
            self._names_given = bool(NAMES_GIVEN) and _no_speech_without_the_names(self._model)
            self._loaded = True
            print(f"[whisper_engine] Model loaded in {time.monotonic()-t0:.1f}s")
            return True
        except Exception as e:
            print(f"[whisper_engine] Failed to load: {e}")
            import traceback
            traceback.print_exc()
            return False

    def transcribe(self, audio: np.ndarray, sr: int = 16000) -> tuple[str, float, float]:
        """Transcribe float32 numpy audio directly.

        Args:
            audio: mono float32 numpy array at `sr` Hz
            sr: sample rate (should be 16000 — listener already resamples)

        Returns:
            (text, avg_log_prob, no_speech_prob)
        """
        if not self._loaded or self._model is None:
            print("[whisper_engine] Model not loaded!")
            return "", -1.0, 1.0

        names = self._names_now() if self._names_given else ""
        t0 = time.monotonic()

        with gpu_lock:
            try:
                segments, info = self._model.transcribe(
                    audio,
                    language="en",
                    beam_size=BEAM_SIZE,
                    temperature=TEMPERATURE,
                    patience=PATIENCE,
                    length_penalty=LENGTH_PENALTY,
                    condition_on_previous_text=False,
                    no_speech_threshold=0.6,
                    log_prob_threshold=-1.0,
                    chunk_length=self._window_s,    # a longer recording is cut into pieces of what the encoder is given
                    hotwords=names or None,
                )
                segment_list = list(segments)
            except RuntimeError as e:
                print(f"[whisper_engine] Runtime error: {e}")
                return "", -1.0, 1.0

        # Post-processing outside the lock
        text = " ".join(s.text.strip() for s in segment_list if s.text.strip())
        avg_log_prob = (
            float(np.mean([s.avg_logprob for s in segment_list]))
            if segment_list
            else -1.0
        )
        no_speech_prob = (
            float(np.mean([s.no_speech_prob for s in segment_list]))
            if segment_list
            else 1.0
        )
        dur = len(audio) / sr
        elapsed = time.monotonic() - t0
        print(
            f"[whisper_engine] '{text}' ({elapsed:.2f}s, {dur:.1f}s audio, "
            f"conf={avg_log_prob:.2f}, nsp={no_speech_prob:.2f})"
        )
        return text, avg_log_prob, no_speech_prob

    def names_from(self, names: Callable[[int], str]) -> None:
        """Give Whisper, from the next recording on, what `names(most)` returns then: the names of his
        documents, ", " between them, in at most `most` characters (aura.py gives it
        `llm.library.names_of_documents`; the speech part does not read the documents itself)."""
        self._names_from = names

    def _names_now(self) -> str:
        """The names of his documents now (NAMES_GIVEN); "" if there are none or they cannot be read."""
        if self._names_from is None:
            return ""
        try:
            names = self._names_from(NAMES_GIVEN)
        except Exception as e:
            if self._names_failed != str(e):
                print(f"[whisper_engine] The names of the documents could not be read, and Whisper is given none: {e}")
            self._names_failed = str(e)
            return ""
        if names != self._names or self._names_failed is not None:
            print(f"[whisper_engine] Whisper is given the names of {len(names.split(', ')) if names else 0} "
                  f"documents ({len(names)} characters)")
        self._names, self._names_failed = names, None
        return names

    def warmup(self) -> None:
        """Send 1s silence to prime CUDA JIT."""
        if self._loaded:
            silence = np.zeros(16000, dtype=np.float32)
            self.transcribe(silence)
            print("[whisper_engine] Warmed up")


# Module-level singleton
whisper_engine = WhisperEngine()
