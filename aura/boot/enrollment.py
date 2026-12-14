"""
boot.enrollment -- Whose voice it is: one person's, kept on the device.

A voice is turned into 256 numbers by resemblyzer, on the CPU, and two
voices are compared by the cosine of theirs. The device learns one voice
(enroll) and learns no second: that voice is what opens her when she is
locked (boot/lock.py). Her owner can have it learned anew, which takes the
place of the one before.

Storage layout in data/voice_profiles/ (on the device only, never in git):
    profiles.json           — index: {user_id: {name, created, embedding_file}}
    <user_id>_embedding.npy — numpy array (256,)
    <user_id>_samples/      — the recordings the voice was learned from
"""

from __future__ import annotations

import json
import shutil
import time
import uuid
from pathlib import Path
from typing import NamedTuple, Optional, Sequence, Tuple

import numpy as np

from core.config import VOICE_PROFILES_DIR, EMBEDDING_MATCH_THRESHOLD

# Less speech than this is not compared: resemblyzer makes numbers of
# anything, also of a cough, and they say nothing about whose it was.
ENOUGH_TO_TELL_S = 1.0


class OneUserOnly(Exception):
    """She has learned a voice, and learns no second."""


class Heard(NamedTuple):
    """What a recording was found to be."""
    user_id: Optional[str]      # whose voice it is, or None: not the user's, or too little to tell
    score: Optional[float]      # how like the user's voice (1 is the same); None when it was not compared
    speech_s: float             # how much of the recording was speech, by resemblyzer's own trimming


class VoiceEnrollment:
    """One person's voice, learned once and compared with what is heard."""

    def __init__(self) -> None:
        self._dir = Path(VOICE_PROFILES_DIR)
        self._profiles_path = self._dir / "profiles.json"
        self._encoder = None  # lazy-loaded
        self._profiles: dict = {}
        self._embeddings: dict[str, np.ndarray] = {}
        self._load_profiles()

    # ------------------------------------------------------------------
    # resemblyzer, loaded when it is first needed
    # ------------------------------------------------------------------

    def _get_encoder(self):
        if self._encoder is None:
            # torch before resemblyzer. resemblyzer imports scipy first, and
            # on the board scipy brings a BLAS library that torch cannot use:
            # with that one loaded, torch fails with "libtorch_cpu.so:
            # undefined symbol: sbgemm_". With torch's own loaded first, both work.
            import torch  # noqa: F401
            from resemblyzer import VoiceEncoder
            self._encoder = VoiceEncoder("cpu", verbose=False)
        return self._encoder

    def _speech(self, audio: np.ndarray, sr: int) -> np.ndarray:
        """The recording at 16 kHz, at resemblyzer's level, without its silences."""
        self._get_encoder()
        from resemblyzer import preprocess_wav
        return preprocess_wav(np.asarray(audio, dtype=np.float32), source_sr=sr)

    def _embed(self, speech: np.ndarray) -> np.ndarray:
        return self._get_encoder().embed_utterance(speech)

    def warm_up(self) -> float:
        """Load the model and run it once, so the first voice does not wait
        for it. Returns the seconds it took.

        On the Orin NX: two seconds to load, and the first recording took
        two more than any after it (0.3 to 0.4 s for four seconds of sound).
        The very first on a board takes half a minute: numba compiles what
        librosa needs and keeps it beside librosa's modules.
        """
        began = time.monotonic()
        noise = (0.05 * np.random.default_rng(0).standard_normal(16000)).astype(np.float32)
        self._embed(self._speech(noise, 16000))
        return time.monotonic() - began

    # ------------------------------------------------------------------
    # Profile persistence
    # ------------------------------------------------------------------

    def _load_profiles(self) -> None:
        if not self._profiles_path.exists():
            self._profiles = {}
            return
        try:
            with open(self._profiles_path) as f:
                self._profiles = json.load(f)
        except Exception as e:
            print(f"[enrollment] Failed to load profiles: {e}")
            self._profiles = {}

        # Pre-load embeddings
        for uid, meta in self._profiles.items():
            emb_file = self._dir / meta.get("embedding_file", "")
            if emb_file.exists():
                try:
                    self._embeddings[uid] = np.load(str(emb_file))
                except Exception:
                    pass

    def _save_profiles(self) -> None:
        self._dir.mkdir(parents=True, exist_ok=True)
        with open(self._profiles_path, "w") as f:
            json.dump(self._profiles, f, indent=2)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def is_first_boot(self) -> bool:
        """True if no voice has been learned."""
        return len(self._profiles) == 0

    def speech_seconds(self, audio: np.ndarray, sr: int = 16000) -> float:
        """How much of a recording is speech."""
        return len(self._speech(audio, sr)) / 16000

    def extract_embedding(self, audio: np.ndarray, sr: int = 16000) -> np.ndarray:
        """The 256 numbers of a recording's voice (float32 mono, any rate)."""
        return self._embed(self._speech(audio, sr))

    def compare(self, audio: np.ndarray, sr: int = 16000) -> Heard:
        """Whether a recording is the voice she learned, and how like it."""
        speech = self._speech(audio, sr)
        speech_s = len(speech) / 16000
        if speech_s < ENOUGH_TO_TELL_S or not self._embeddings:
            return Heard(None, None, speech_s)

        emb = self._embed(speech)
        best_uid = None
        best_score = 0.0
        for uid, stored_emb in self._embeddings.items():
            score = float(np.dot(emb, stored_emb) / (
                np.linalg.norm(emb) * np.linalg.norm(stored_emb) + 1e-8
            ))
            if score > best_score:
                best_score = score
                best_uid = uid

        if best_score >= EMBEDDING_MATCH_THRESHOLD and best_uid is not None:
            return Heard(best_uid, best_score, speech_s)
        return Heard(None, best_score, speech_s)

    def identify(self, audio: np.ndarray, sr: int = 16000) -> Tuple[Optional[str], float]:
        """(user_id, score) if the voice is the one she learned, else (None, score)."""
        heard = self.compare(audio, sr)
        return heard.user_id, heard.score or 0.0

    def enroll(self, name: str, audio: np.ndarray, sr: int = 16000,
               more: Sequence[np.ndarray] = (), anew: bool = False) -> str:
        """Learn the user's voice from a recording, and from `more` of them.

        The voice is the middle of what each recording gives. Raises
        OneUserOnly when a voice has been learned already, unless it is
        learned `anew`: then the one before is forgotten, with its
        recordings, once the new one has been made. Returns the new user_id.
        """
        if self._profiles and not anew:
            raise OneUserOnly("a voice has been learned already; data/voice_profiles/ holds it")

        recordings = [audio, *more]
        embeddings = [self.extract_embedding(recording, sr) for recording in recordings]
        emb = np.mean(embeddings, axis=0).astype(np.float32)
        emb = emb / (np.linalg.norm(emb) + 1e-8)
        self._forget()

        user_id = uuid.uuid4().hex[:12]
        self._dir.mkdir(parents=True, exist_ok=True)
        emb_filename = f"{user_id}_embedding.npy"
        np.save(str(self._dir / emb_filename), emb)

        # The recordings, so the voice can be learned again from them
        samples_dir = self._dir / f"{user_id}_samples"
        samples_dir.mkdir(parents=True, exist_ok=True)
        stamp = int(time.time())
        for number, recording in enumerate(recordings):
            np.save(str(samples_dir / f"enroll_{stamp}_{number}.npy"), recording)

        self._profiles[user_id] = {
            "name": name,
            "created": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "embedding_file": emb_filename,
        }
        self._embeddings[user_id] = emb
        self._save_profiles()

        print(f"[enrollment] Learned a voice from {len(recordings)} recordings, as {user_id}")
        return user_id

    def _forget(self) -> None:
        """Forget every voice that was learned, and the recordings it was learned from."""
        for user_id, meta in self._profiles.items():
            try:
                (self._dir / meta.get("embedding_file", f"{user_id}_embedding.npy")).unlink()
            except OSError:
                pass
            shutil.rmtree(self._dir / f"{user_id}_samples", ignore_errors=True)
        if self._profiles:
            print(f"[enrollment] Forgot the voice learned before ({', '.join(self._profiles)})")
        self._profiles, self._embeddings = {}, {}

    def update_name(self, user_id: str, name: str) -> bool:
        """Change the name kept with the voice."""
        if user_id not in self._profiles:
            return False
        self._profiles[user_id]["name"] = name
        self._save_profiles()
        print(f"[enrollment] The name kept with {user_id} was changed")
        return True

    def deepen_profile(self, user_id: str, audio_samples: list[np.ndarray],
                       sr: int = 16000) -> bool:
        """Strengthen a voice profile by averaging in additional embeddings.

        The lock does not call this: a voice that opens her must not move
        what the next one is compared with. Only the household service
        (switched off) does.
        """
        if user_id not in self._embeddings or not audio_samples:
            return False

        new_embs = []
        for audio in audio_samples:
            if audio is not None and len(audio) > sr * 0.5:  # at least 0.5s
                try:
                    emb = self.extract_embedding(audio, sr)
                    new_embs.append(emb)
                except Exception:
                    continue

        if not new_embs:
            return False

        # Average: old embedding + all new ones (old counts as 2x for stability)
        old_emb = self._embeddings[user_id]
        all_embs = [old_emb, old_emb] + new_embs  # weight original 2x
        avg_emb = np.mean(all_embs, axis=0).astype(np.float32)
        # Re-normalize
        norm = np.linalg.norm(avg_emb)
        if norm > 1e-8:
            avg_emb = avg_emb / norm

        # Save updated embedding
        emb_filename = self._profiles[user_id]["embedding_file"]
        np.save(str(self._dir / emb_filename), avg_emb)
        self._embeddings[user_id] = avg_emb

        print(f"[enrollment] Deepened profile {user_id} with {len(new_embs)} samples")
        return True

    def get_name(self, user_id: str) -> Optional[str]:
        """Get the stored name for a user_id."""
        meta = self._profiles.get(user_id)
        return meta["name"] if meta else None
