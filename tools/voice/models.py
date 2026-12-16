"""Newer models that tell voices apart, run with what a board has: numpy and onnxruntime.

Two were tried beside resemblyzer, which the lock told a voice by until 16 December (the user, 15
December: "would it not make more sense to use a newer speaker model"): WeSpeaker's CAM++ and its
ResNet34, both trained on VoxCeleb and both a single ONNX file. CAM++ is the lock's since
(aura/boot/voice_model.py), and what makes these models' features and runs them is there, taken from
here: 80 mel bands every 10 ms, as Kaldi makes them, the mean over the recording taken off each band,
worked out the same as sherpa-onnx does it. tests/aura/test_voice_kept.py holds the features to numbers
of Kaldi's own code, and scratch/sound/speaker_models/against_sherpa.py held the voices' numbers against
sherpa-onnx's.

tools/voice/score_kept.py uses this, for sound kept at the puck: it holds any of the models here against
the same sound.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "aura"))

from boot.voice_model import (BANDS, FFT, FLOOR, FRAME, HIGH_HZ, LOW_HZ, PREEMPHASIS, RATE, SHIFT,  # noqa: E402,F401
                              Model, features)

# The files, as sherpa-onnx's releases have them (github.com/k2-fsa/sherpa-onnx, the release
# "speaker-recongition-models", spelled so). CAM++ is in the install (LOCK_VOICE_MODEL_...); the
# other is fetched by hand to be held against it.
RELEASE = "https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/"
FILES = {
    "cam++": ("wespeaker_en_voxceleb_CAM++.onnx",
              "00eddc01af58afef93d870df1138e41711619b4b7c1c505b48106ee003daa833"),
    "resnet34": ("wespeaker_en_voxceleb_resnet34_LM.onnx",
                 "ce2c5db3fb2c438f1d58de35577c951bc27ea0d41ef74968de4a480a1a59e39b"),
}


def found(folder) -> dict:
    """The models whose files are in `folder`, by name. A file whose checksum is another's is not taken."""
    import hashlib
    there = {}
    for name, (file, checksum) in FILES.items():
        path = Path(folder) / file
        if path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == checksum:
            there[name] = path
    return there
