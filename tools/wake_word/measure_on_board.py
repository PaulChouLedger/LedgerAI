#!/usr/bin/env python3
"""Measure wake-word score and level on the puck's own microphone.

Uses the app's model, gain, and ALSA path (same numbers as the log's
`Heard` / `Close` lines). The app must be stopped first — it holds the mic.

On the board, from the tree:

  sudo systemctl stop aura4.service
  ~/aura-env/bin/python tools/wake_word/measure_on_board.py
  # … say "Hey Aura", then check off the tags for that try …
  # then:  sudo systemctl start aura4.service

After every Heard or Close you check off three things (one each):

  expected   p = expected to pass     f = expected to fail
  voice      n = normal               s = soft               l = loud
  range      1 = near                 2 = normal range       3 = far

Example:  p n 2
Also:     q = quit and save CSV under scratch/sound/wake_measure/
          ? = reprint the checklist
"""
from __future__ import annotations

import csv
import sys
import termios
import tty
from datetime import datetime
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "aura"))

from core.config import MIC_CARD, MIC_GAIN, SAMPLE_RATE  # noqa: E402
from speech.alsa_mic import AlsaMic  # noqa: E402
from speech import wake_word as ww  # noqa: E402

PERIOD = 512
MIC_CHANNEL = 0                     # XVF3800 channel 0 — same as the listener
OUT_DIR = REPO / "scratch" / "sound" / "wake_measure"

EXPECTED = {"p": "expected to pass", "f": "expected to fail"}
VOICE = {"n": "normal voice", "s": "soft voice", "l": "loud voice"}
RANGE = {"1": "near", "2": "normal range", "3": "far"}

CHECKLIST = """\
  expected   p = expected to pass     f = expected to fail
  voice      n = normal               s = soft               l = loud
  range      1 = near                 2 = normal range       3 = far
  example: p n 2     |  q = quit     |  ? = this list"""


def _alsa_card(name_fragment: str = MIC_CARD) -> str | None:
    """The reSpeaker's ALSA device this moment (same scan as the listener)."""
    try:
        with open("/proc/asound/cards") as f:
            for line in f:
                line = line.strip()
                if not line or not line[0].isdigit():
                    continue
                parts = line.split("[", 1)
                if len(parts) < 2:
                    continue
                if name_fragment in line:
                    return f"hw:{parts[0].strip()},0"
    except OSError as e:
        print(f"ALSA card scan failed: {e}", file=sys.stderr)
    return None


def _voice(frames: np.ndarray) -> np.ndarray:
    """Speech channel × MIC_GAIN, clipped — what the wake word hears in the app."""
    mono = frames[:, MIC_CHANNEL].astype(np.float32) / 32768.0
    return np.clip(mono * MIC_GAIN, -1.0, 1.0)


def _med(xs: list) -> float:
    s = sorted(xs)
    n = len(s)
    return s[n // 2] if n % 2 else 0.5 * (s[n // 2 - 1] + s[n // 2])


def _parse_tags(line: str) -> dict | str | None:
    """Tags dict, 'quit', 'help', or None if incomplete/invalid."""
    line = line.strip().lower()
    if not line:
        return None
    if line in ("q", "quit", "exit"):
        return "quit"
    if line in ("?", "h", "help"):
        return "help"
    parts = line.replace(",", " ").split()
    # Also allow packed form: pn2
    if len(parts) == 1 and len(parts[0]) == 3:
        parts = list(parts[0])
    if len(parts) != 3:
        return None
    a, b, c = parts
    if a not in EXPECTED or b not in VOICE or c not in RANGE:
        return None
    return {
        "expected": EXPECTED[a],
        "voice": VOICE[b],
        "range": RANGE[c],
        "tags": f"{a} {b} {c}",
    }


def _ask_tags(n: int, mark: str, kind: str, score: float, went_on: float | None,
              level: float) -> dict | str:
    """Block until the three checkboxes are set (or quit)."""
    went = f"  went_on={went_on:.2f}" if went_on is not None else ""
    best = went_on if went_on is not None else score
    print(f"\n#{n:02d}  {mark}  {kind:5}  score={score:.2f}{went}  level={level:.2f}  "
          f"(best {best:.2f})", flush=True)
    print("Check off for this try:", flush=True)
    print(CHECKLIST, flush=True)
    while True:
        try:
            line = input("> ").strip()
        except EOFError:
            return "quit"
        parsed = _parse_tags(line)
        if parsed == "quit":
            return "quit"
        if parsed == "help" or parsed is None:
            print(CHECKLIST, flush=True)
            if parsed is None and line:
                print("  need three: expected voice range  (e.g. p n 2 or pn2)", flush=True)
            continue
        print(f"  → {parsed['expected']}  |  {parsed['voice']}  |  {parsed['range']}", flush=True)
        return parsed


def _drain(stream: AlsaMic, seconds: float = 0.4) -> None:
    """Throw away buffered mic audio so the next try starts clean."""
    n = max(1, int(seconds * SAMPLE_RATE / PERIOD))
    for _ in range(n):
        stream.read(PERIOD)


def _summary(rows: list) -> None:
    if not rows:
        print("  (no tries yet)", flush=True)
        return
    heard = [r for r in rows if r["kind"] == "HEARD"]
    close = [r for r in rows if r["kind"] == "CLOSE"]
    print("--- summary ---", flush=True)
    print(f"  tries {len(rows)}  HEARD {len(heard)}  CLOSE {len(close)}  "
          f"threshold {ww.THRESHOLD}", flush=True)
    by: dict = {}
    for r in rows:
        key = f"{r['range']} / {r['voice']} / {r['expected']}"
        by.setdefault(key, []).append(r)
    for key, group in sorted(by.items()):
        scores = [r["best"] for r in group]
        levels = [r["level"] for r in group]
        n_ok = sum(1 for r in group if r["kind"] == "HEARD")
        surprise = sum(
            1 for r in group
            if (r["kind"] == "HEARD") != (r["expected"] == "expected to pass")
        )
        print(f"  {key}: {len(group)} tries, {n_ok} heard, {surprise} vs expectation; "
              f"score {min(scores):.2f}/{_med(scores):.2f}/{max(scores):.2f}; "
              f"level {min(levels):.2f}/{max(levels):.2f}", flush=True)
    print("---------------", flush=True)


class _Meter(ww.WakeWord):
    """WakeWord that queues each try for tagging instead of only printing."""

    def __init__(self, state: dict):
        super().__init__()
        self._state = state
        self._pending_score: float | None = None
        self._pending_level: float | None = None

    def heard(self, audio: np.ndarray) -> bool:
        if self._state.get("paused"):
            return False
        if self._after_wake is not None:
            self.goes_on(audio)
            return False
        self._waiting = np.concatenate([self._waiting, audio])
        while len(self._waiting) >= ww.FRAME_SAMPLES:
            frame, self._waiting = self._waiting[:ww.FRAME_SAMPLES], self._waiting[ww.FRAME_SAMPLES:]
            score = self._score(frame)
            self._levels.append(float(np.abs(frame).max()))
            level = max(self._levels)
            if score >= ww.THRESHOLD:
                self._pending_score, self._pending_level = score, level
                self._after_wake = [score, 0, 0]
                self._near_miss = None
                return True
            if score >= ww.LOG_FROM:
                self._near_miss = max(self._near_miss or (0.0, 0.0), (score, level))
            elif self._near_miss:
                s, lv = self._near_miss
                self._near_miss = None
                self._state["pending"] = {
                    "kind": "CLOSE", "score": s, "went_on": None, "level": lv,
                }
                self._state["paused"] = True
                return False
        return False

    def goes_on(self, audio: np.ndarray) -> None:
        if self._after_wake is None:
            return
        self._waiting = np.concatenate([self._waiting, audio])
        while self._after_wake is not None and len(self._waiting) >= ww.FRAME_SAMPLES:
            frame, self._waiting = self._waiting[:ww.FRAME_SAMPLES], self._waiting[ww.FRAME_SAMPLES:]
            score = self._score(frame)
            after = self._after_wake
            after[2] += 1
            if score > after[0]:
                after[0], after[1] = score, after[2]
            if after[2] >= ww.WENT_ON_FRAMES:
                highest = after[0]
                first = self._pending_score if self._pending_score is not None else highest
                level = self._pending_level if self._pending_level is not None else 0.0
                self._pending_score = self._pending_level = None
                self._memory = self._memory_after_silence
                self._waiting = np.zeros(0, np.float32)
                self._levels.clear()
                self._after_wake = None
                self._state["pending"] = {
                    "kind": "HEARD", "score": first, "went_on": highest, "level": level,
                }
                self._state["paused"] = True


def _flush_stdin() -> None:
    """Drop typed keys that arrived while the phrase was being said."""
    if not sys.stdin.isatty():
        return
    try:
        fd = sys.stdin.fileno()
        old = termios.tcgetattr(fd)
        try:
            tty.setcbreak(fd)
            import select
            while select.select([sys.stdin], [], [], 0)[0]:
                sys.stdin.read(1)
        finally:
            termios.tcsetattr(fd, termios.TCSADRAIN, old)
    except (termios.error, OSError):
        pass


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    mic_dev = _alsa_card(MIC_CARD)
    if not mic_dev:
        print(f"No ALSA card matching {MIC_CARD!r}. Is the mic plugged in?", file=sys.stderr)
        return 1

    state: dict = {"done": False, "paused": False, "pending": None, "rows": []}
    print(f"threshold={ww.THRESHOLD}  MIC_GAIN={MIC_GAIN}  device={mic_dev}", flush=True)
    print("Stop aura4 first if you have not. Say \"Hey Aura\", then check off tags.", flush=True)
    print(CHECKLIST, flush=True)
    print("Listening…", flush=True)

    wake = _Meter(state)
    stream = AlsaMic(device=mic_dev, rate=SAMPLE_RATE, period_size=PERIOD)

    try:
        while not state["done"]:
            if state["paused"] and state["pending"]:
                p = state["pending"]
                best = p["went_on"] if p["went_on"] is not None else p["score"]
                mark = "PASS" if best >= ww.THRESHOLD else "MISS"
                n = len(state["rows"]) + 1
                _flush_stdin()
                tags = _ask_tags(n, mark, p["kind"], p["score"], p["went_on"], p["level"])
                if tags == "quit":
                    state["done"] = True
                    break
                assert isinstance(tags, dict)
                row = {
                    "n": n,
                    "t": datetime.now().strftime("%H:%M:%S"),
                    "kind": p["kind"],
                    "score": round(p["score"], 3),
                    "went_on": None if p["went_on"] is None else round(p["went_on"], 3),
                    "best": round(best, 3),
                    "level": round(p["level"], 3),
                    "passes_0_6": best >= 0.6,
                    "passes_0_5": best >= 0.5,
                    "expected": tags["expected"],
                    "voice": tags["voice"],
                    "range": tags["range"],
                    "tags": tags["tags"],
                    "match_expectation": (
                        (p["kind"] == "HEARD") == (tags["expected"] == "expected to pass")
                    ),
                }
                state["rows"].append(row)
                state["pending"] = None
                state["paused"] = False
                _drain(stream)
                print("Listening…", flush=True)
                continue

            frames, _overflowed = stream.read(PERIOD)
            wake.heard(_voice(frames))
    except KeyboardInterrupt:
        state["done"] = True

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    path = OUT_DIR / f"wake_{stamp}.csv"
    fields = [
        "n", "t", "kind", "score", "went_on", "best", "level",
        "passes_0_6", "passes_0_5",
        "expected", "voice", "range", "tags", "match_expectation",
    ]
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(state["rows"])
    _summary(state["rows"])
    print(f"wrote {path}", flush=True)
    print("Start the app again:  sudo systemctl start aura4.service", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
