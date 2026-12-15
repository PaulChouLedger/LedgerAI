"""What a wake word model makes of macOS's voices, run by the app's own code (aura/speech/wake_word.py).
For a model made anew (tools/wake_word/hey_aura.sh), before it goes into git. On a Mac.

  .venv-sim/bin/python tools/wake_word/trial.py MODEL.onnx "hey aura" "hey laura" "aurora" ...

The first phrase is the model's; the others are phrases close to it, which it should not hear.

Each phrase is said by each voice (`say`), put at three levels with half a second of quiet before
and a second after, and given to the app's WakeWord 80 ms at a time from silence. The number is the
highest score of the utterance; the app counts the phrase as heard from THRESHOLD
(aura/speech/wake_word.py: 0.54 since 15 December, 0.5 when the trials kept were made).
"""
import contextlib
import io
import json
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "aura"))
from speech import wake_word  # noqa: E402

RATE = 16000
VOICES = ["Daniel", "Samantha", "Karen", "Moira", "Rishi", "Tessa", "Fred", "Kathy", "Ralph", "Junior",
          "Eddy (English (US))", "Flo (English (US))", "Reed (English (US))", "Sandy (English (US))",
          "Shelley (English (US))", "Rocko (English (US))", "Grandma (English (US))", "Grandpa (English (US))",
          "Eddy (English (UK))", "Flo (English (UK))", "Reed (English (UK))", "Sandy (English (UK))",
          "Shelley (English (UK))"]
LEVELS = [0.05, 0.25, 1.0]          # the loudest sample; full scale is 1


def say(voice: str, text: str) -> np.ndarray:
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "said.wav"
        subprocess.run(["say", "-v", voice, "-o", str(path), f"--data-format=LEI16@{RATE}", text], check=True)
        with wave.open(str(path)) as file:
            sound = np.frombuffer(file.readframes(file.getnframes()), np.int16).astype(np.float32) / 32768.0
    return sound / max(1e-9, float(np.abs(sound).max()))


def highest(model, sound: np.ndarray) -> float:
    model._memory = model._memory_after_silence
    padded = np.concatenate([np.zeros(RATE // 2, np.float32), sound, np.zeros(RATE, np.float32)])
    best = 0.0
    for start in range(0, len(padded) - wake_word.FRAME_SAMPLES + 1, wake_word.FRAME_SAMPLES):
        best = max(best, model._score(padded[start:start + wake_word.FRAME_SAMPLES]))
    return best


def main() -> None:
    model_path, phrase = Path(sys.argv[1]), sys.argv[2]
    close = sys.argv[3:]
    with contextlib.redirect_stdout(io.StringIO()) as said:
        model = wake_word.WakeWord(model_path)
    print(said.getvalue().strip())
    phrases = {
        "the phrase": [phrase.capitalize() + ".", f"{phrase.capitalize()}, what time is it?"],
        "close to it": [text.capitalize() + "." for text in close],
        "other speech": ["What time is it?", "Who is the electrician?", "Go to sleep.", "Hey, are you there?",
                         "I was there for an hour or a little more.", "Have a good day, Laura.",
                         "The aurora was visible over the whole area yesterday.", "Hey Siri.", "Hey Jarvis.", "Hello."],
    }
    out = {}
    for kind, texts in phrases.items():
        print(f"\n{kind}")
        for text in texts:
            scores = {}
            for voice in VOICES:
                try:
                    sound = say(voice, text)
                except subprocess.CalledProcessError:
                    continue
                scores[voice] = [round(highest(model, sound * level), 2) for level in LEVELS]
            out[text] = scores
            every = np.array(list(scores.values()))
            heard = (every >= wake_word.THRESHOLD)
            print(f'  "{text}": heard {int(heard.sum())} of {heard.size} (voices x levels); by level '
                  + ", ".join(f"{level}: {int(heard[:, i].sum())}/{len(scores)}, median {np.median(every[:, i]):.2f}"
                              for i, level in enumerate(LEVELS)))
    kept = REPO / "scratch" / "wake_word" / f"trial_{model_path.stem}.json"
    kept.parent.mkdir(parents=True, exist_ok=True)
    kept.write_text(json.dumps(out, indent=1))
    print(f"\nEvery score: {kept}")
    first = out[phrases["the phrase"][0]]
    print("\nThe phrase alone, by voice (levels " + ", ".join(map(str, LEVELS)) + "):")
    for voice, scores in sorted(first.items(), key=lambda item: -min(item[1])):
        print(f"  {voice:28} " + "  ".join(f"{score:.2f}" for score in scores))


if __name__ == "__main__":
    main()
