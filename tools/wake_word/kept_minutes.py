#!/usr/bin/env python3
"""Some minutes of the puck's microphone kept whole, and gone through as the wake word hears them.

On 15 December the app missed the user's "Hey Aura" five times one after another and let "Hey Nora"
in, and no sound of it was kept. The sound the other tools keep is a try at a time, each from silence;
what a saying is scored at also hangs on what the model heard before it. So this keeps one recording
from its start to its end, as the listener reads the microphone, while somebody says a list of things
in a fixed order, and then scores it with the app's own wake word listening on through all of it.

On the board, from the tree, the app stopped for the first (it holds the microphone):

  ~/aura-env/bin/python -u tools/wake_word/kept_minutes.py --record ~/voice_kept/minutes.wav
  ~/aura-env/bin/python tools/wake_word/kept_minutes.py ~/voice_kept/minutes.wav

Recording, it says each step as the step begins (a line that begins STEP) and NOW when what is said
from then on counts: whoever runs it tells the person the step in the seconds between the two, which
are not gone through, so a voice that reads the step out is not taken for a saying. The steps and when
each began are kept beside the sound, in a file of the same name that ends in .steps.json.

Going through it, the model's steps of 80 ms are laid over the recording in WAYS ways, a tenth of a
second apart at the most, because the same saying scores differently by where they fall. A saying is
any stretch where one of them scored LOG_FROM or more; for each it says when, in which step, the
lowest, middle and highest of the ways, how loud, and how many of the ways hear it at each threshold:
one way alone, and the higher of two that lie half a step apart. Then the same by step.

What is kept is a person's voice. It stays on the board: not in git, not in a report, not in the log.
What this prints is numbers, the steps' own words and the file's name.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import wave
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "aura"))

RATE = 16000
PERIOD = 512                        # frames a read, as the listener reads
MIC_CHANNEL = 0                     # the XVF3800's channel 0, the listener's
WAYS = 8                            # how many ways the model's steps are laid over the recording
TOLD_S = 10.0                       # at a step's start: the seconds in which the person is told it
JOINED_S = 0.5                      # scores this near one another are one saying
AROUND_S = 0.16                     # a way's highest score is looked for this far to either side of a saying
LEVEL_S = 1.6                       # how loud: the loudest sample of this long before a saying's end, as the log's
FULL_SCALE = 32767
THRESHOLDS = (0.54, 0.60, 0.70)

# What is said, for how long after the step was told, and how many times. The order is what says which
# saying is which; the times, how many of a step's sayings scored too little to be found at all.
STEPS = [
    ('Near the puck. "Hey Aura", five times, five seconds between two.', 28.0, 5),
    ('"Hey Aura", ten times one after another, as when she does not answer. About two seconds between two.', 24.0, 10),
    ('"Hey Aura", five times, loudly. Three seconds between two.', 17.0, 5),
    ('"Hey Laura", five times. Three seconds between two.', 17.0, 5),
    ('"Hey Nora", five times. Three seconds between two.', 17.0, 5),
    ('Go across the room. Then "Hey Aura", six times, three seconds between two.', 28.0, 6),
]


def steps_file(sound: Path) -> Path:
    return sound.with_suffix(".steps.json")


def record(sound: Path, read, steps=STEPS, told_s: float = TOLD_S, say=print) -> dict:
    """Keep what `read(PERIOD)` gives, int16 frames by channels, until every step is through.

    Time is counted in frames read, not by a clock, so a step's start is where it is in the sound.
    `steps` is (the words, the seconds, how many times) each. Returns what is written beside the sound: each
    step's words, when it began and from when it counts."""
    begins, frames_due = [], 0
    for words, seconds, times in steps:
        begins.append({"step": words, "times": times, "told_at": frames_due / RATE, "from": frames_due / RATE + told_s,
                       "to": frames_due / RATE + told_s + seconds})
        frames_due += int((told_s + seconds) * RATE)
    kept, frames, lost, at = [], 0, 0, 0
    told = counted = -1
    while frames < frames_due:
        while at < len(begins) and frames >= int(begins[at]["told_at"] * RATE) and told < at:
            told = at
            say(f"STEP {at + 1} of {len(begins)} ({begins[at]['to'] - begins[at]['from']:.0f} s): {begins[at]['step']}")
        if at < len(begins) and counted < at and frames >= int(begins[at]["from"] * RATE):
            counted = at
            say("NOW")
        if at < len(begins) and frames >= int(begins[at]["to"] * RATE):
            at += 1
            continue
        data, overflowed = read(PERIOD)
        lost += bool(overflowed)
        kept.append(np.asarray(data, dtype=np.int16))
        frames += len(data)
    whole = np.concatenate(kept) if kept else np.zeros((0, 1), np.int16)
    sound.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(sound), "wb") as out:
        out.setnchannels(whole.shape[1] if whole.ndim > 1 else 1)
        out.setsampwidth(2)
        out.setframerate(RATE)
        out.writeframes(whole.tobytes())
    noted = {"seconds": round(frames / RATE, 2), "reads_that_lost_sound": lost, "steps": begins}
    steps_file(sound).write_text(json.dumps(noted, indent=1))
    say(f"END: {frames / RATE:.1f} s kept in {sound.name}"
        + (f"; the microphone lost sound at {lost} reads" if lost else "; no sound lost"))
    return noted


def as_the_microphone_gave_it(sound: Path, channel: int = MIC_CHANNEL) -> np.ndarray:
    """One channel of a kept recording, int16."""
    with wave.open(str(sound), "rb") as kept:
        if kept.getframerate() != RATE or kept.getsampwidth() != 2:
            raise ValueError(f"{sound.name} is not 16-bit sound at {RATE} Hz")
        frames = np.frombuffer(kept.readframes(kept.getnframes()), dtype=np.int16)
        return frames.reshape(-1, kept.getnchannels())[:, channel]


def scores_each_way(voice: np.ndarray, scores_of, step: int, ways: int = WAYS) -> list:
    """For each way the steps are laid: (when each step ended, in seconds; its score). `scores_of(sound)`
    is the model's score at each of its steps over a sound, from its memory after silence."""
    found = []
    for shift in range(0, step, max(1, step // ways)):
        scores = np.asarray(scores_of(voice[shift:]), dtype=np.float64)
        found.append(((shift + step * (1 + np.arange(len(scores)))) / RATE, scores))
    return found


def sayings(each_way: list, log_from: float) -> list:
    """The stretches where any way scored `log_from` or more: (from, to) in seconds, in order."""
    times = np.sort(np.concatenate([when[scores >= log_from] for when, scores in each_way])) if each_way else []
    found = []
    for moment in times:
        if found and moment - found[-1][1] <= JOINED_S:
            found[-1][1] = float(moment)
        else:
            found.append([float(moment), float(moment)])
    return [tuple(one) for one in found]


def of_a_saying(span: tuple, each_way: list) -> list:
    """Each way's highest score in a saying, and a little to either side of it."""
    highest = []
    for when, scores in each_way:
        inside = scores[(when >= span[0] - AROUND_S) & (when <= span[1] + AROUND_S)]
        highest.append(float(inside.max()) if len(inside) else 0.0)
    return highest


def heard(highest: list, threshold: float) -> tuple:
    """(of the ways alone, how many hear it; of the pairs half a step apart, how many do)."""
    half = len(highest) // 2
    pairs = [max(highest[way], highest[way + half]) for way in range(half)] if half else list(highest)
    return sum(1 for score in highest if score >= threshold), sum(1 for score in pairs if score >= threshold)


def step_of(moment: float, steps: list):
    """(the step's number from 1, whether what is said then counts); (None, False) outside every step."""
    for number, step in enumerate(steps, 1):
        if step["told_at"] <= moment < step["to"]:
            return number, moment >= step["from"]
    return None, False


def gone_through(sound: np.ndarray, steps: list, scores_of, step: int, log_from: float, gain: float = 1.0,
                 thresholds=THRESHOLDS, ways: int = WAYS, say=print) -> list:
    """Every saying in a kept recording, said a line each and then by step. Returns the lines' numbers."""
    voice = np.clip(sound.astype(np.float32) / 32768.0 * gain, -1.0, 1.0)
    each_way = scores_each_way(voice, scores_of, step, ways)
    half = max(1, len(each_way) // 2)
    rows = []
    say(f"{len(sound) / RATE:.1f} s, the app's gain {gain:g}; the model's steps laid {len(each_way)} ways. A saying: "
        f"lowest / middle / highest of the ways; then how many ways hear it alone (of {len(each_way)}) and as the "
        f"higher of two half a step apart (of {half}), at " + ", ".join(f"{t:g}" for t in thresholds))
    for span in sayings(each_way, log_from):
        highest = of_a_saying(span, each_way)
        number, counts = step_of(span[0], steps)
        last = sound[max(0, int((span[1] - LEVEL_S) * RATE)):int(span[1] * RATE) + 1].astype(np.int32)
        row = {"at": round(span[0], 2), "step": number, "counts": counts,
               "lowest": round(min(highest), 3), "middle": round(sorted(highest)[len(highest) // 2], 3),
               "highest": round(max(highest), 3),
               "level": round(float(np.abs(last).max()) / 32768.0, 2) if len(last) else 0.0,
               "full_scale_pct": round(100.0 * float(np.mean(np.abs(last) >= FULL_SCALE)), 2) if len(last) else 0.0,
               "heard": {f"{t:g}": heard(highest, t) for t in thresholds}}
        rows.append(row)
        where = "outside the steps" if number is None else f"step {number}" + ("" if counts else ", while it was told")
        say(f"  {row['at']:7.2f} s  {where:28}  {row['lowest']:.2f} / {row['middle']:.2f} / {row['highest']:.2f}"
            f"   level {row['level']:.2f} ({row['full_scale_pct']:.2f} % at full scale)   "
            + "   ".join(f"{t:g}: {row['heard'][f'{t:g}'][0]} and {row['heard'][f'{t:g}'][1]}" for t in thresholds))
    for number, a_step in enumerate(steps, 1):
        these = [row for row in rows if row["step"] == number and row["counts"]]
        asked = f" of the {a_step['times']} asked for (one that scored under {log_from:g} every way is not found)" \
            if a_step.get("times") else ""
        say(f"\nStep {number}: {a_step['step']}\n  {len(these)} sayings found{asked}"
            + (f", the middle of each {min(r['middle'] for r in these):.2f} to {max(r['middle'] for r in these):.2f}"
               if these else ""))
        for t in thresholds:
            alone = sum(row["heard"][f"{t:g}"][0] for row in these)
            pairs = sum(row["heard"][f"{t:g}"][1] for row in these)
            if these:
                say(f"  at {t:g}: heard one way {alone} of {len(these) * len(each_way)}"
                    f" ({100 * alone / (len(these) * len(each_way)):.0f} in 100), "
                    f"the higher of two {pairs} of {len(these) * half} ({100 * pairs / (len(these) * half):.0f} in 100)")
    return rows


def _alsa_card(name_fragment: str):
    """The microphone's ALSA device this moment (the listener's own scan)."""
    try:
        with open("/proc/asound/cards") as cards:
            for line in cards:
                line = line.strip()
                if line and line[0].isdigit() and "[" in line and name_fragment in line:
                    return f"hw:{line.split('[', 1)[0].strip()},0"
    except OSError as error:
        print(f"ALSA card scan failed: {error}", file=sys.stderr)
    return None


def main(arguments=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("sound", metavar="FILE", type=Path, help="the kept recording (.wav)")
    parser.add_argument("--record", action="store_true", help="keep the microphone's sound in FILE (the app stopped)")
    parser.add_argument("--gain", metavar="N", type=float, help="the app's gain, in place of MIC_GAIN")
    options = parser.parse_args(arguments)

    if options.record:
        if options.sound.exists():
            print(f"{options.sound} is there already; another name, so that nothing kept is lost.", file=sys.stderr)
            return 1
        from core.config import MIC_CARD
        from speech.alsa_mic import AlsaMic
        device = _alsa_card(MIC_CARD)
        if not device:
            print(f"No ALSA card matching {MIC_CARD!r}. Is the microphone plugged in?", file=sys.stderr)
            return 1
        try:
            stream = AlsaMic(device, rate=RATE, period_size=PERIOD)
        except Exception as error:
            print(f"The microphone could not be opened ({error}). Is the app stopped?", file=sys.stderr)
            return 1
        for _ in range(int(0.5 * RATE / PERIOD)):       # what the card had waiting is not of this run
            stream.read(PERIOD)
        record(options.sound, stream.read, say=lambda line: print(line, flush=True))
        return 0

    from core.config import MIC_GAIN
    from speech.wake_word import FRAME_SAMPLES, LOG_FROM, THRESHOLD, WakeWord
    sound = as_the_microphone_gave_it(options.sound)
    noted = json.loads(steps_file(options.sound).read_text()) if steps_file(options.sound).exists() else {"steps": []}
    wake = WakeWord()

    def scores_of(voice: np.ndarray) -> list:
        wake._memory = wake._memory_after_silence
        return [wake._score(voice[start:start + FRAME_SAMPLES])
                for start in range(0, len(voice) - FRAME_SAMPLES + 1, FRAME_SAMPLES)]

    began = time.monotonic()
    print(f"{options.sound.name}"
          + (f"; the microphone lost sound at {noted['reads_that_lost_sound']} reads while it was kept"
             if noted.get("reads_that_lost_sound") else ""))
    gone_through(sound, noted["steps"], scores_of, FRAME_SAMPLES, LOG_FROM,
                 gain=MIC_GAIN if options.gain is None else options.gain,
                 thresholds=tuple(sorted({THRESHOLD, *THRESHOLDS})))
    print(f"\n({time.monotonic() - began:.0f} s to go through it)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
