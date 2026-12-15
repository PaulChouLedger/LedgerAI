#!/usr/bin/env python3
"""Measure wake-word score and level on the puck's own microphone.

Uses the app's model, gain, and ALSA path (same numbers as the log's
`Heard` / `Close` lines). The app must be stopped first — it holds the mic.

On the board, from the tree:

  sudo systemctl stop aura4.service
  ~/aura-env/bin/python tools/wake_word/measure_on_board.py
  # … say "Hey Aura" from several distances …
  # then:  sudo systemctl start aura4.service

While it runs (type a line and Enter):

  d 1m              set the label for the next tries (distance / place)
  d across room
  (empty line)      just remind you it is listening
  s                 print a short summary
  q                 quit and write CSV under scratch/sound/wake_measure/

Each Heard or Close is one try: score (and went-on-to for Heard), level,
whether it would pass the current THRESHOLD (0.6).
"""
from __future__ import annotations

import csv
import select
import sys
import threading
import time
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


def _prompt_loop(state: dict) -> None:
    """Read commands from stdin without blocking the mic loop."""
    while not state["done"]:
        if not select.select([sys.stdin], [], [], 0.25)[0]:
            continue
        line = sys.stdin.readline()
        if line == "":
            state["done"] = True
            break
        line = line.strip()
        if not line:
            print(f"  … listening  label={state['label']!r}  threshold={ww.THRESHOLD}", flush=True)
            continue
        if line in ("q", "quit", "exit"):
            state["done"] = True
            break
        if line in ("s", "summary"):
            _summary(state["rows"])
            continue
        if line.startswith("d ") or line.startswith("d\t"):
            state["label"] = line[2:].strip() or state["label"]
            print(f"  label → {state['label']!r}", flush=True)
            continue
        if line.startswith("d"):
            state["label"] = line[1:].strip() or state["label"]
            print(f"  label → {state['label']!r}", flush=True)
            continue
        print("  commands:  d <label>  |  s  |  q  |  empty line", flush=True)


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
        by.setdefault(r["label"], []).append(r)
    for label, group in by.items():
        scores = [r["best"] for r in group]
        levels = [r["level"] for r in group]
        n_ok = sum(1 for r in group if r["kind"] == "HEARD")
        print(f"  {label!r}: {len(group)} tries, {n_ok} heard; "
              f"score min/med/max {min(scores):.2f}/{_med(scores):.2f}/{max(scores):.2f}; "
              f"level min/max {min(levels):.2f}/{max(levels):.2f}", flush=True)
    print("---------------", flush=True)


def _med(xs: list) -> float:
    s = sorted(xs)
    n = len(s)
    return s[n // 2] if n % 2 else 0.5 * (s[n // 2 - 1] + s[n // 2])


def _record(kind: str, score: float, went_on: float | None, level: float,
            state: dict) -> None:
    best = went_on if went_on is not None else score
    n = len(state["rows"]) + 1
    row = {
        "n": n,
        "t": datetime.now().strftime("%H:%M:%S"),
        "label": state["label"],
        "kind": kind,
        "score": round(score, 3),
        "went_on": None if went_on is None else round(went_on, 3),
        "best": round(best, 3),
        "level": round(level, 3),
        "passes_0_6": best >= 0.6,
        "passes_0_5": best >= 0.5,
    }
    state["rows"].append(row)
    went = f"  went_on={went_on:.2f}" if went_on is not None else ""
    mark = "PASS" if best >= ww.THRESHOLD else "MISS"
    print(f"#{n:02d}  {mark}  {kind:5}  score={score:.2f}{went}  level={level:.2f}  "
          f"[{state['label']}]  (best {best:.2f})", flush=True)


class _Meter(ww.WakeWord):
    """WakeWord that reports each try to the measure script instead of only printing."""

    def __init__(self, state: dict):
        super().__init__()
        self._state = state
        self._pending_score: float | None = None
        self._pending_level: float | None = None

    def heard(self, audio: np.ndarray) -> bool:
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
                _record("CLOSE", s, None, lv, self._state)
                self._near_miss = None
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
                highest, at, steps = after
                first = self._pending_score if self._pending_score is not None else highest
                level = self._pending_level if self._pending_level is not None else 0.0
                _record("HEARD", first, highest, level, self._state)
                self._pending_score = self._pending_level = None
                self._memory = self._memory_after_silence
                self._waiting = np.zeros(0, np.float32)
                self._levels.clear()
                self._after_wake = None


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    mic_dev = _alsa_card(MIC_CARD)
    if not mic_dev:
        print(f"No ALSA card matching {MIC_CARD!r}. Is the mic plugged in?", file=sys.stderr)
        return 1

    state = {"done": False, "label": "unlabeled", "rows": []}
    print(f"threshold={ww.THRESHOLD}  MIC_GAIN={MIC_GAIN}  device={mic_dev}", flush=True)
    print("Stop aura4 first if you have not. Say \"Hey Aura\". "
          "Commands: d <label> | s | q", flush=True)

    wake = _Meter(state)
    stream = AlsaMic(device=mic_dev, rate=SAMPLE_RATE, period_size=PERIOD)
    threading.Thread(target=_prompt_loop, args=(state,), daemon=True).start()

    try:
        while not state["done"]:
            frames, _overflowed = stream.read(PERIOD)
            audio = _voice(frames)
            wake.heard(audio)
    except KeyboardInterrupt:
        state["done"] = True

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    path = OUT_DIR / f"wake_{stamp}.csv"
    fields = ["n", "t", "label", "kind", "score", "went_on", "best", "level", "passes_0_6", "passes_0_5"]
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
