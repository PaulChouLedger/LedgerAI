"""
speech.wake_word -- hears the wake phrase in the microphone's audio.

Runs one LiveKit WakeWord model (https://github.com/livekit/livekit-wakeword,
Apache-2.0) with onnxruntime on the CPU. LiveKit's own Python package needs
Python 3.11 and the board has 3.10, so this file does what that package does
with a model: 80 ms of audio in, a score out, and the model's memory carried
from one step to the next.

Nothing is fetched when the app runs. The model is in git, under
assets/wake_word/, and is read there, as her voice is read from voices/: a
deploy and the pucks' own update bring it with the code, and no stage of
the install has to be run for a model made anew. Without the file, loading
fails and the listener stops. setup/install_board.sh holds it to its
checksum.

To change the phrase or the model, make one with LiveKit's tool
(tools/wake_word/hey_aura.sh), put it in assets/wake_word/, and name the
file here and the file and its checksum in setup/install_board.sh.
"""

from __future__ import annotations

import collections
from pathlib import Path

import numpy as np
import onnxruntime

from core.config import ASSETS_DIR

MODEL_FILE = "hey_aura.onnx"        # "Hey Aura", made with LiveKit WakeWord 2.1.4 on 14 December (tools/wake_word/)
MODEL_PATH = ASSETS_DIR / "wake_word" / MODEL_FILE
# The score, 0 to 1, from which the phrase counts as heard. The model was made
# for 0.5. By LiveKit's own test of it (500 sayings of the phrase, an hour of
# other speech): 91 % heard and two false wakes in the hour at 0.5, 91 % and
# none at 0.52.
#
# 0.6 is a stopgap, the user's word of 14 December, from one evening at the
# Orin NX: a 3D printer and talk in the room woke her four times, at 0.50,
# 0.51, 0.50 and 0.55 (near misses up to 0.49), and his own three sayings, at
# the puck, scored 0.68, 0.78 and 0.79; a fourth, later, 0.51. Those are the
# log's numbers, and the log has the score of the first step at or over the
# threshold, after which the model starts again from silence: not the highest
# the sound would have reached. So they do not show that 0.6 keeps those four
# out, nor that it loses his fourth (the simulation's voice crosses 0.5 at
# 0.52 to 0.89 and goes on to 0.87 or more every time). What his voice
# scores from across the room is not known, and 0.6 may cost him wakes there:
# of LiveKit's 500 sayings it hears 436 where 0.5 hears 457. The tuning run
# sets it (his voice at four distances, an hour of television, the printer
# and talk in the room; the jetson-setup skill has the steps).
THRESHOLD = 0.6
FRAME_SAMPLES = 1280                # the model takes 80 ms of 16 kHz audio at a time
WARMUP_FRAMES = 25                  # a new model first hears 2 s of silence, as in LiveKit's package
# The threads onnxruntime runs the model with. Left to itself it starts one
# for every core but one and keeps them turning between two steps: on an
# earlier board, of six cores, those five took a whole core between them with
# nothing said. One
# thread gives the same scores, takes a step as fast (5 ms of the 80) and a
# fifth of the processor (6 % of a core against 30 to 37 %, the model run
# beside the app).
THREADS = 1

# For setting THRESHOLD on the device: a score from LOG_FROM up that stays
# under THRESHOLD is logged too, and every logged score comes with the level
# of the audio, because the same words score differently at different levels.
# Ordinary speech rarely scores 0.2; a missed phrase usually scores more.
LOG_FROM = 0.2
LEVEL_FRAMES = 20                   # the level is the loudest sample (0 to 1) of the last 1.6 s

AUDIO_INPUT = "chunk"
SCORE_OUTPUT = "score"
MEMORY_OUTPUT_SUFFIX = "_out"       # output "ctx_out" is the next step's input "ctx"


class WakeWord:
    def __init__(self, model_path: Path = MODEL_PATH):
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = THREADS
        self._session = onnxruntime.InferenceSession(str(model_path), sess_options=options,
                                                     providers=["CPUExecutionProvider"])
        self._output_names = [output.name for output in self._session.get_outputs()]
        # Every input but the audio is the model's memory. It starts at zero.
        self._memory = {
            entry.name: np.zeros(entry.shape, np.int64 if "int64" in entry.type else np.float32)
            for entry in self._session.get_inputs() if entry.name != AUDIO_INPUT
        }
        silence = np.zeros(FRAME_SAMPLES, np.float32)
        for _ in range(WARMUP_FRAMES):
            self._score(silence)
        self._memory_after_silence = self._memory
        self._waiting = np.zeros(0, np.float32)     # audio short of a full frame
        self._levels = collections.deque(maxlen=LEVEL_FRAMES)
        self._near_miss = None                      # (score, level) of the best frame since scores rose to LOG_FROM
        phrase = self._session.get_modelmeta().custom_metadata_map["wake_word"]
        print(f'[wake_word] Listening for "{phrase}" ({Path(model_path).name}, threshold {THRESHOLD})')

    def heard(self, audio: np.ndarray) -> bool:
        """Take the next stretch of microphone audio: mono float32 at 16 kHz,
        any length. True when the phrase has just been heard. The model then
        starts again from silence, so one utterance is not heard twice."""
        self._waiting = np.concatenate([self._waiting, audio])
        while len(self._waiting) >= FRAME_SAMPLES:
            frame, self._waiting = self._waiting[:FRAME_SAMPLES], self._waiting[FRAME_SAMPLES:]
            score = self._score(frame)
            self._levels.append(float(np.abs(frame).max()))
            level = max(self._levels)
            if score >= THRESHOLD:
                print(f"[wake_word] Heard the wake phrase (score {score:.2f}, level {level:.2f})")
                self._memory = self._memory_after_silence
                self._waiting = np.zeros(0, np.float32)
                self._levels.clear()
                self._near_miss = None
                return True
            if score >= LOG_FROM:
                self._near_miss = max(self._near_miss or (0.0, 0.0), (score, level))
            elif self._near_miss:
                print("[wake_word] Close to the wake phrase, under the threshold "
                      "(score {:.2f}, level {:.2f})".format(*self._near_miss))
                self._near_miss = None
        return False

    def _score(self, frame: np.ndarray) -> float:
        inputs = {**self._memory, AUDIO_INPUT: frame.reshape(1, FRAME_SAMPLES)}
        outputs = dict(zip(self._output_names, self._session.run(None, inputs)))
        self._memory = {name: outputs[name + MEMORY_OUTPUT_SUFFIX] for name in self._memory}
        return float(outputs[SCORE_OUTPUT].reshape(-1)[0])
