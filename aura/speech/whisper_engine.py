"""
speech.whisper_engine -- Whisper (faster-whisper) inside the app: audio in, text out.

Thread-safe via core.gpu.gpu_lock.
"""

from __future__ import annotations

import os
import time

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
# The precision Whisper computes in. Measured on the Orin Nano with 80
# recordings of 40 questions (five voices, played through the puck's
# loudspeaker into its microphone): float16 gave the same transcript as
# "int8" for every one, took 1.60 s a recording instead of 1.73, and loaded in
# 2.2 s instead of 5.8. The model's file is float16, and for "int8" CTranslate2
# converts it at each load and then runs it as int8_float16 on this GPU.
# int8_float32 took 1.95 s, and float32 does not fit in the board's memory.
COMPUTE_TYPE = "float16"
# Whisper is given no prompt. A prompt makes it sure of everything (its
# no-speech score read 0.00 for a door slam as for a sentence), it can come
# back as the transcript of a noise, and short answers scored worse with one.


class WhisperEngine:
    """In-process faster-whisper wrapper with GPU locking."""

    def __init__(self) -> None:
        self._model = None
        self._loaded = False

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
            print(f"[whisper_engine] Loading {MODEL_NAME} ({COMPUTE_TYPE})...")
            t0 = time.time()
            self._model = WhisperModel(
                MODEL_NAME,
                device=DEVICE,
                compute_type=COMPUTE_TYPE,
                download_root=hf_cache,
            )
            self._loaded = True
            print(f"[whisper_engine] Model loaded in {time.time()-t0:.1f}s")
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

        t0 = time.time()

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
        elapsed = time.time() - t0
        print(
            f"[whisper_engine] '{text}' ({elapsed:.2f}s, {dur:.1f}s audio, "
            f"conf={avg_log_prob:.2f}, nsp={no_speech_prob:.2f})"
        )
        return text, avg_log_prob, no_speech_prob

    def warmup(self) -> None:
        """Send 1s silence to prime CUDA JIT."""
        if self._loaded:
            silence = np.zeros(16000, dtype=np.float32)
            self.transcribe(silence)
            print("[whisper_engine] Warmed up")


# Module-level singleton
whisper_engine = WhisperEngine()
