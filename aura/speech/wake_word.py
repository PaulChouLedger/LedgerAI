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
# 0.54 is the user's word of 15 December, from eleven sayings of his at the
# Orin NX in its enclosure, each with the highest score it reached (the app
# stopped; tools/wake_word/measure_on_board.py): soft, normal and loud, at
# the puck, at his usual distance and far. Ten reached 0.65 to 0.91. One,
# soft and at the puck, reached 0.546, and 0.54 is the threshold that hears
# it: 0.55, which he said first from a table that had rounded it, does not.
# The app, at 0.6 that morning, had heard three of his seven sayings at the
# puck; the other four reached 0.58, 0.44, 0.42 and 0.29, so 0.54 gains one
# of them. A soft voice at the puck is not to be had by a threshold: three
# such reached 0.546, 0.67 and 0.85.
#
# What it lets in is not measured: no hour of television, the 3D printer or
# talk in the room has been run. On 14 December, at 0.5, the printer and
# talk woke her four times, the first step over the threshold at 0.50, 0.51,
# 0.50 and 0.55. The last would wake her at 0.54 too; what the other three
# went on to is not known (the log had only that first step then). From that
# evening to this measure it was 0.6, his stopgap. Of LiveKit's clips, by
# the app's code, 0.54 hears 453 of 500 sayings of the phrase and 99 of 500
# phrases one sound away (0.6: 436 and 82; 0.5: 457 and 115).
THRESHOLD = 0.54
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
# The score of a wake's line is that of the first step at or over THRESHOLD,
# and says nothing of a higher threshold: his saying at 0.51 and a 3D printer
# at 0.50 look alike in it (the Orin NX, 14 December). So the model is run on
# for this many steps past a wake, on what the microphone hears next, before
# it starts again from silence, and the log says the highest score it reached:
# a wake whose score went on to 0.9 is one a threshold of 0.8 would have
# heard too, this much later at the most. The simulation's voice reaches its
# highest 2 to 5 steps after the first at 0.5 or more (80 sayings). It costs
# the wake nothing: the phrase is reported at the step it was, and a step
# takes the listener 5 ms of 80, as while it waits for the phrase.
WENT_ON_FRAMES = 8                  # 0.64 s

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
        self._after_wake = None                     # after a wake: [the highest score since, the step it came at, steps taken]
        phrase = self._session.get_modelmeta().custom_metadata_map["wake_word"]
        print(f'[wake_word] Listening for "{phrase}" ({Path(model_path).name}, threshold {THRESHOLD})')

    @property
    def follows_a_wake(self) -> bool:
        """The phrase was heard and the model is still run on past it (WENT_ON_FRAMES)."""
        return self._after_wake is not None

    def heard(self, audio: np.ndarray) -> bool:
        """Take the next stretch of microphone audio: mono float32 at 16 kHz,
        any length. True when the phrase has just been heard. For
        WENT_ON_FRAMES steps after that, what it is given is the same
        utterance going on and is not the phrase again; the model then starts
        again from silence, so one utterance is not heard twice."""
        if self._after_wake is not None:
            self.goes_on(audio)
            return False
        self._waiting = np.concatenate([self._waiting, audio])
        while len(self._waiting) >= FRAME_SAMPLES:
            frame, self._waiting = self._waiting[:FRAME_SAMPLES], self._waiting[FRAME_SAMPLES:]
            score = self._score(frame)
            self._levels.append(float(np.abs(frame).max()))
            level = max(self._levels)
            if score >= THRESHOLD:
                print(f"[wake_word] Heard the wake phrase (score {score:.2f}, level {level:.2f})")
                # What is left of `audio` is kept: it is where the model goes on from.
                self._after_wake = [score, 0, 0]
                self._near_miss = None
                return True
            if score >= LOG_FROM:
                self._near_miss = max(self._near_miss or (0.0, 0.0), (score, level))
            elif self._near_miss:
                print("[wake_word] Close to the wake phrase, under the threshold "
                      "(score {:.2f}, level {:.2f})".format(*self._near_miss))
                self._near_miss = None
        return False

    def goes_on(self, audio: np.ndarray) -> None:
        """After a wake: the audio that follows it, from whoever has it,
        asking nothing. The model is run on it as if the phrase had not been
        reported, and when WENT_ON_FRAMES steps are through the log says the
        highest score there was, and the model starts again from silence.
        Does nothing when no wake is being followed."""
        if self._after_wake is None:
            return
        self._waiting = np.concatenate([self._waiting, audio])
        while self._after_wake is not None and len(self._waiting) >= FRAME_SAMPLES:
            frame, self._waiting = self._waiting[:FRAME_SAMPLES], self._waiting[FRAME_SAMPLES:]
            score = self._score(frame)
            after = self._after_wake
            after[2] += 1
            if score > after[0]:
                after[0], after[1] = score, after[2]
            if after[2] >= WENT_ON_FRAMES:
                highest, at, steps = after
                seconds = FRAME_SAMPLES / 16000
                if at:
                    print(f"[wake_word] Its score went on to {highest:.2f}, {at * seconds:.2f} s after it was heard")
                else:
                    print(f"[wake_word] Its score went no higher in the {steps * seconds:.2f} s after it was heard")
                self._memory = self._memory_after_silence
                self._waiting = np.zeros(0, np.float32)
                self._levels.clear()
                self._after_wake = None

    def _score(self, frame: np.ndarray) -> float:
        inputs = {**self._memory, AUDIO_INPUT: frame.reshape(1, FRAME_SAMPLES)}
        outputs = dict(zip(self._output_names, self._session.run(None, inputs)))
        self._memory = {name: outputs[name + MEMORY_OUTPUT_SUFFIX] for name in self._memory}
        return float(outputs[SCORE_OUTPUT].reshape(-1)[0])
