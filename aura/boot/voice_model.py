"""
boot.voice_model -- the model that tells one voice from another, and the features it is given.

WeSpeaker's CAM++, trained on VoxCeleb: one ONNX file, run with onnxruntime on
the CPU, which makes 512 numbers of a recording's speech. Two voices are as
alike as the cosine of theirs (boot/enrollment.py). The file follows the
licence of the data it was trained on, Creative Commons Attribution 4.0
(WeSpeaker's docs/pretrained.md): it may be used in a product, with its source
named. It is the file sherpa-onnx's releases have, which is where the install
fetches it (setup/install_board.sh, LOCK_VOICE_MODEL_...), into models/.

Until 16 December the lock told voices apart with resemblyzer. On the user's
own voice through the puck's microphone (44 tries kept at the Orin NX on 15
December, gone through by tools/voice/score_kept.py) this model had a whole
sentence of his over every other voice there was 97 to 98 times in 100, where
resemblyzer had 16 to 58 and let a third of the other voices' sentences in at
the number it was held to. It takes 39 ms for a second of speech on the board.

A board has nothing that makes this model's features, so they are made here:
80 mel bands every 10 ms, as Kaldi makes them and as the model was trained on,
the mean over the recording taken off each band. Worked out as sherpa-onnx
does it; tests/aura/test_voice_kept.py holds them to numbers of Kaldi's own
code. tools/voice/models.py takes all of this from here, for the sound kept
at a puck.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np

from core.config import MODELS_DIR

MODEL_NAME = "cam++"                # kept with a learned voice: numbers of another model's are not compared with this one's
MODEL_FILE = "wespeaker_en_voxceleb_CAM++.onnx"
MODEL_PATH = MODELS_DIR / MODEL_FILE

RATE = 16000
FRAME = 400                 # 25 ms
SHIFT = 160                 # 10 ms
FFT = 512
BANDS = 80
LOW_HZ, HIGH_HZ = 20.0, RATE / 2 - 400.0
PREEMPHASIS = 0.97
FLOOR = float(np.finfo(np.float32).eps)


def _mel(hz):
    return 1127.0 * np.log(1.0 + np.asarray(hz, dtype=np.float64) / 700.0)


def _bands() -> np.ndarray:
    """Kaldi's triangles: BANDS of them, even on the mel scale, over the FFT's bins below the highest."""
    edges = np.linspace(_mel(LOW_HZ), _mel(HIGH_HZ), BANDS + 2)
    of_bin = _mel(np.arange(FFT // 2) * RATE / FFT)
    bands = np.zeros((BANDS, FFT // 2 + 1))
    for band in range(BANDS):
        left, centre, right = edges[band], edges[band + 1], edges[band + 2]
        rising = (of_bin - left) / (centre - left)
        falling = (right - of_bin) / (right - centre)
        inside = (of_bin > left) & (of_bin < right)
        bands[band, :FFT // 2] = np.where(inside, np.where(of_bin <= centre, rising, falling), 0.0)
    return bands


_BANDS = _bands()
_WINDOW = (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(FRAME) / (FRAME - 1))) ** 0.85      # Kaldi's "povey"


def features(samples: np.ndarray) -> np.ndarray:
    """A recording's features (frames by BANDS, float32), before the mean is taken off.

    `samples` is float, mono, 16 kHz, within -1 to 1. The models were trained on sound counted as a
    sound file counts it, so it is brought to that scale here. A frame every 10 ms, the recording's ends
    mirrored (Kaldi's snip_edges=false, which is what sherpa-onnx sets), no noise added.
    """
    sound = np.asarray(samples, dtype=np.float64).reshape(-1) * 32768.0
    count = (len(sound) + SHIFT // 2) // SHIFT
    if count < 1:
        return np.zeros((0, BANDS), dtype=np.float32)
    at = (np.arange(count)[:, None] * SHIFT + SHIFT // 2 - FRAME // 2) + np.arange(FRAME)[None, :]
    for _ in range(4):                                  # mirrored at both ends, as often as a short sound needs
        at = np.where(at < 0, -at - 1, at)
        at = np.where(at >= len(sound), 2 * len(sound) - 1 - at, at)
    frames = sound[np.clip(at, 0, len(sound) - 1)]
    frames = frames - frames.mean(axis=1, keepdims=True)
    frames = np.concatenate([frames[:, :1] * (1 - PREEMPHASIS), frames[:, 1:] - PREEMPHASIS * frames[:, :-1]], axis=1)
    power = np.abs(np.fft.rfft(frames * _WINDOW, FFT, axis=1)) ** 2
    with np.errstate(all="ignore"):     # numpy 2 on a Mac warns of this product whatever is in it
        in_bands = power @ _BANDS.T
    return np.log(np.maximum(in_bands, FLOOR)).astype(np.float32)


class Model:
    """One of the models, loaded on the CPU. `numbers(speech)` is a voice's numbers, of length 1."""

    def __init__(self, path, threads: int = 2) -> None:
        import onnxruntime
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = threads
        options.inter_op_num_threads = 1
        self.path = Path(path)
        self._session = onnxruntime.InferenceSession(str(path), sess_options=options, providers=["CPUExecutionProvider"])
        said = self._session.get_modelmeta().custom_metadata_map
        # What the file says of itself is what this code does; one that says otherwise is not for it.
        if said.get("normalize_samples", "0") != "0" or said.get("feature_normalize_type", "global-mean") != "global-mean":
            raise ValueError(f"{self.path.name} wants other features than these: {said}")
        self._takes = self._session.get_inputs()[0].name

    def numbers(self, speech: np.ndarray) -> np.ndarray | None:
        """None for less than a fifth of a second: there is nothing to tell a voice by."""
        if len(speech) < 0.2 * RATE:
            return None
        made = features(speech)
        made = made - made.mean(axis=0, keepdims=True)
        found = self._session.run(None, {self._takes: made[None, :, :]})[0][0].astype(np.float64)
        return found / (np.linalg.norm(found) + 1e-8)
