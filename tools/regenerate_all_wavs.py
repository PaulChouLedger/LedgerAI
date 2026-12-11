#!/usr/bin/env python3
"""Regenerate ALL pre-synthesized WAVs using current Piper voice model.

Boot prompts, the boot's questions and responses, greetings and tour lines.
Run on the board, from the repo folder: python3 tools/regenerate_all_wavs.py
"""

import ast
import sys
import wave
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
PIPER_MODEL = str(ROOT / "voices" / "aura_olga_29999.onnx")
BOOT_DIR = ROOT / "assets" / "boot_prompts"
LENGTH_SCALE = 1.05
NOISE_SCALE = 0.667
NOISE_W = 0.8
SAMPLE_RATE = 22050

# ---------------------------------------------------------------------------
# Boot fillers (20) — conversational questions during boot pauses
# ---------------------------------------------------------------------------
FILLERS = [
    "So, what's been on your mind lately?",
    "Tell me something good that happened to you recently.",
    "If you could travel anywhere right now, where would you go?",
    "What's your favorite way to unwind after a long day?",
    "Have you been watching anything interesting lately?",
    "What's the best meal you've had this week?",
    "If you could learn any new skill overnight, what would it be?",
    "What's something you're looking forward to?",
    "Do you have any weekend plans coming up?",
    "What kind of music have you been listening to?",
    "Is there a book or podcast you'd recommend?",
    "What's the most interesting thing you learned recently?",
    "If you could have dinner with anyone, who would it be?",
    "What's your favorite thing about where you live?",
    "Do you have a morning routine that helps you start the day?",
    "What's a hobby you've always wanted to try?",
    "What's the best advice anyone ever gave you?",
    "If you had a free afternoon with nothing to do, how would you spend it?",
    "What's something small that always makes you smile?",
    "Tell me about someone who inspires you.",
]

# ---------------------------------------------------------------------------
# Filler responses (10) — short acknowledgments
# ---------------------------------------------------------------------------
RESPONSES = [
    "Oh, I love that.",
    "That's really nice.",
    "What a great answer.",
    "I like the way you think.",
    "That sounds wonderful.",
    "Oh, that's lovely.",
    "I can see why.",
    "That's a good one.",
    "I appreciate you sharing that.",
    "How nice.",
]

# ---------------------------------------------------------------------------
# Greetings
# ---------------------------------------------------------------------------
GREETINGS = {
    "greeting_first": "Hello! I'm Aura. It's so nice to meet you.",
    "greeting_natural": "Hey there! Good to see you.",
    "greeting_returning": "Welcome back. It's good to see you again.",
}

# ---------------------------------------------------------------------------
# Boot enrollment prompts
# ---------------------------------------------------------------------------
BOOT_PROMPTS = {
    "ask_name": "I'd love to know your name. What should I call you?",
    "confirm_name": "Got it, thank you.",
    "ask_voice_sample": "Now, tell me something about yourself so I can learn your voice.",
    "no_name_fallback": "No worries, we can do that later.",
    "no_voice_fallback": "That's alright. I'll learn your voice as we talk.",
    "enrollment_done": "Perfect, you're all set. I've saved your voice profile.",
    "casual_waiting": "Just a moment while I finish setting things up.",
    "waiting_filler": "Still loading a few things. Won't be much longer.",
}

# ---------------------------------------------------------------------------
# Tour lines: the texts in TOUR_LINES of aura/boot/orchestrator.py, which
# plays recording i for line i. Read from the source, so there is one list.
# ---------------------------------------------------------------------------
def tour_lines() -> list[str]:
    source = (ROOT / "aura" / "boot" / "orchestrator.py").read_text()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Assign) and any(
                isinstance(target, ast.Name) and target.id == "TOUR_LINES" for target in node.targets):
            return [line[0] for line in ast.literal_eval(node.value)]
    raise SystemExit("TOUR_LINES not found in aura/boot/orchestrator.py")


TOUR_LINES = tour_lines()


_voice = None
_syn_config = None


def _load_piper():
    global _voice, _syn_config
    if _voice is not None:
        return
    from piper import PiperVoice
    from piper.config import SynthesisConfig
    _voice = PiperVoice.load(PIPER_MODEL)
    _syn_config = SynthesisConfig(
        length_scale=LENGTH_SCALE,
        noise_scale=NOISE_SCALE,
        noise_w_scale=NOISE_W,
        normalize_audio=False,
    )


def synthesize(text: str, out_path: Path):
    """Synthesize text to WAV using Piper Python API."""
    _load_piper()
    parts = []
    for chunk in _voice.synthesize(text, syn_config=_syn_config):
        parts.append(chunk.audio_float_array)
    if not parts:
        print(f"  WARNING: no audio for '{text}'")
        return False
    audio = np.concatenate(parts)
    # Normalize
    peak = np.abs(audio).max()
    if peak > 0:
        audio = audio / peak * 0.95
    pcm16 = (audio * 32767.0).astype(np.int16)
    with wave.open(str(out_path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(pcm16.tobytes())
    return True


def main():
    filler_dir = BOOT_DIR / "fillers"
    response_dir = BOOT_DIR / "filler_responses"
    tour_dir = BOOT_DIR / "tour"
    filler_dir.mkdir(parents=True, exist_ok=True)
    response_dir.mkdir(parents=True, exist_ok=True)
    tour_dir.mkdir(parents=True, exist_ok=True)

    print(f"Model: {PIPER_MODEL}")
    print(f"length_scale={LENGTH_SCALE}, noise_scale={NOISE_SCALE}, noise_w={NOISE_W}")
    print()

    # Load model once
    _load_piper()
    print("Piper loaded.\n")

    total = 0

    # Boot fillers
    print(f"--- {len(FILLERS)} boot fillers ---")
    for i, text in enumerate(FILLERS):
        out = filler_dir / f"filler_{i:03d}.wav"
        synthesize(text, out)
        total += 1
    print(f"  done ({total})")

    # Responses
    print(f"--- {len(RESPONSES)} filler responses ---")
    for i, text in enumerate(RESPONSES):
        out = response_dir / f"response_{i:03d}.wav"
        synthesize(text, out)
        total += 1
    print(f"  done ({total})")

    # Greetings
    print(f"--- {len(GREETINGS)} greetings ---")
    for name, text in GREETINGS.items():
        out = BOOT_DIR / f"{name}.wav"
        synthesize(text, out)
        total += 1
    print(f"  done ({total})")

    # Boot prompts
    print(f"--- {len(BOOT_PROMPTS)} boot prompts ---")
    for name, text in BOOT_PROMPTS.items():
        out = BOOT_DIR / f"{name}.wav"
        synthesize(text, out)
        total += 1
    print(f"  done ({total})")

    # Tour
    print(f"--- {len(TOUR_LINES)} tour lines ---")
    for i, text in enumerate(TOUR_LINES):
        out = tour_dir / f"tour_{i}.wav"
        synthesize(text, out)
        total += 1
    print(f"  done ({total})")

    print(f"\nAll done! {total} WAVs regenerated with {Path(PIPER_MODEL).stem}")


if __name__ == "__main__":
    main()
