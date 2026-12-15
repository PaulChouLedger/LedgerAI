#!/usr/bin/env python3
"""How like the voice she learned is what the puck's own microphone hears, by how much speech there is.

For setting what the lock, a reply with no wake phrase and the wake phrase itself need to count as her
owner's voice: his voice and other voices, short and long, in the room the puck stands in. It uses the
app's microphone code and gain, the app's speech detector and wake word, and the lock's own model and
the profile this board has learned (boot/enrollment.py), which it reads and never writes.

The app must be stopped first: it holds the microphone. On the board, from the tree:

  sudo systemctl stop aura4.service
  ~/aura-env/bin/python tools/voice/measure_on_board.py
  # ... somebody says something; when the silence after it has lasted a second, check off the try ...
  sudo systemctl start aura4.service

After each try, three things, one of each:

  who     h = her owner himself     o = another person      m = a loudspeaker (the Mac's `say`, a television)
  what    w = the wake phrase alone n = a name or one word  s = a short sentence   l = a long sentence
  range   1 = near                  2 = across the room     3 = far

Example:  h w 1        Also:  - = not a try (a noise), drop it     q = done     ? = this list

Other voices from the Mac, with nobody typing (every try gets the same three):

  ~/aura-env/bin/python tools/voice/measure_on_board.py --auto "m w 2"      # on the board
  for v in Samantha Daniel Karen Moira Rishi Tessa; do say -v $v "Hey Aura"; sleep 4; done    # on the Mac

What it writes, in scratch/sound/voice_measure/ on the board (not in git): one line a try, with numbers
only. For each try: how much speech the lock's model finds in it and its score as a whole; its score
for the first 0.5, 0.75, 1, 1.5, 2 and 3 s of that speech, so one long sentence says what a short one of
the same voice would have scored; the wake word's highest score in it, and the score of the second and
a half around the phrase, which is what a wake could be judged by. When her owner has said the phrase
three times, the rest of the phrases are also scored against those three (in memory only): whether a
voice is told better by the phrase when the phrase is what was learned.

The two files are written anew after every try, so a run that is ended in any way has left what it had.
Runs made one after another (he, then the Mac's voices) are put in one table afterwards, on any machine:

  python3 tools/voice/measure_on_board.py --table scratch/sound/voice_measure/voice_*.csv

No sound is kept, unless --keep DIR is given: then each try is written there as a sound file, on the
board, for trying another way of comparing afterwards. They are a person's voice: they stay there.
"""
from __future__ import annotations

import argparse
import collections
import csv
import os
import signal
import sys
import time
from datetime import datetime
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "aura"))

RATE = 16000
PERIOD = 512                        # samples a read, as the listener reads: 32 ms
BEGINS_AT, BEGINS_FRAMES = 0.45, 3  # the listener's: three frames the speech detector calls speech begin a recording
SILENT_UNDER, ENDS_AFTER_S = 0.10, 1.0      # and a second under this ends it
KEPT_BEFORE_S = 1.5                 # of sound before a try's first speech: the wake phrase's own length
THE_LISTENERS_BEFORE_S = 0.48       # of which the listener's recording has this much (its PRE_ROLL_FRAMES, 15)
LONGEST_S = 15.0
FIRSTS_S = (0.5, 0.75, 1.0, 1.5, 2.0, 3.0)
AROUND_THE_PHRASE_S = (1.3, 0.2)    # before and after the step at which the wake word's score is highest
LEARNS_THE_PHRASE_FROM = 3          # of her owner's sayings of it
OUT_DIR = REPO / "scratch" / "sound" / "voice_measure"

WHO = {"h": "her owner", "o": "another person", "m": "a loudspeaker"}
WHAT = {"w": "the wake phrase alone", "n": "a name or one word", "s": "a short sentence", "l": "a long sentence"}
RANGE = {"1": "near", "2": "across the room", "3": "far"}
CHECKLIST = """\
  who     h = her owner himself     o = another person      m = a loudspeaker (the Mac's `say`, a television)
  what    w = the wake phrase alone n = a name or one word  s = a short sentence   l = a long sentence
  range   1 = near                  2 = across the room     3 = far
  example: h w 1     |  - = not a try, drop it     |  q = done     |  ? = this list"""


def tags_of(line: str):
    """The three things checked off, as a dict; "quit", "drop" or "help"; None if they are not three of the lists."""
    line = line.strip().lower()
    if line in ("q", "quit", "exit"):
        return "quit"
    if line in ("-", "d", "drop"):
        return "drop"
    if line in ("?", "help"):
        return "help"
    parts = line.replace(",", " ").split()
    if len(parts) == 1 and len(parts[0]) == 3:
        parts = list(parts[0])
    if len(parts) != 3 or parts[0] not in WHO or parts[1] not in WHAT or parts[2] not in RANGE:
        return None
    return {"who": parts[0], "what": parts[1], "range": parts[2]}


def like(embedding, profile) -> float:
    """How like a profile a recording's embedding is, as the lock counts it (enrollment.compare): 1 is the same."""
    return float(np.dot(embedding, profile) / (np.linalg.norm(embedding) * np.linalg.norm(profile) + 1e-8))


def scored(voice: np.ndarray, speech_of, embed, profile, wake_scores=(), begins: int = 0) -> tuple[dict, dict]:
    """What one try scores. `voice` is its sound as the lock is given it (mono float32 at 16 kHz, the app's
    gain on it); `speech_of(voice)` is the speech the lock's model finds in it and `embed(speech)` its
    embedding; `profile` is the voice she learned; `wake_scores` is the wake word's score at each of its
    steps over the try; `begins` is the sample at which the listener's recording of it would begin (the
    try has more of the room before it than that, for the wake phrase). Returns the line for the file,
    and the embeddings the phrase is scored by later (kept in memory only)."""
    recording = voice[begins:]
    speech = speech_of(recording)
    row = {
        "sound_s": round(len(recording) / RATE, 2),
        "level": round(float(np.abs(recording).max()), 2) if len(recording) else 0.0,
        "speech_s": round(len(speech) / RATE, 2),
        "score": None,
    }
    kept = {"whole": None, "phrase": None}
    if len(speech) >= 0.2 * RATE:
        kept["whole"] = embed(speech)
        row["score"] = round(like(kept["whole"], profile), 3)
    for seconds in FIRSTS_S:
        enough = len(speech) >= seconds * RATE
        row[f"first_{seconds:g}s"] = round(like(embed(speech[:int(seconds * RATE)]), profile), 3) if enough else None
    row["wake_score"], row["phrase_speech_s"], row["phrase_score"] = None, None, None
    if len(wake_scores):
        step = len(voice) / len(wake_scores)
        highest = int(np.argmax(wake_scores))
        row["wake_score"] = round(float(wake_scores[highest]), 3)
        before, after = AROUND_THE_PHRASE_S
        end = (highest + 1) * step
        around = speech_of(voice[max(0, int(end - before * RATE)):int(end + after * RATE)])
        row["phrase_speech_s"] = round(len(around) / RATE, 2)
        if len(around) >= 0.2 * RATE:
            kept["phrase"] = embed(around)
            row["phrase_score"] = round(like(kept["phrase"], profile), 3)
    return row, kept


def learned_from_the_phrase(rows: list, kept: list) -> None:
    """Score every saying of the phrase against a profile of her owner's first three sayings of it, made
    as the lock makes one (the mean of their embeddings). Adds "by_the_phrase" to the rows; the three it
    was learned from get none."""
    for row in rows:
        row["by_the_phrase"] = None
    his = [number for number, row in enumerate(rows)
           if row["who"] == "h" and row["what"] == "w" and kept[number]["phrase"] is not None]
    if len(his) < LEARNS_THE_PHRASE_FROM:
        return
    learned = his[:LEARNS_THE_PHRASE_FROM]
    profile = np.mean([kept[number]["phrase"] for number in learned], axis=0)
    for number, row in enumerate(rows):
        if row["what"] == "w" and number not in learned and kept[number]["phrase"] is not None:
            row["by_the_phrase"] = round(like(kept[number]["phrase"], profile), 3)


def summary(rows: list) -> list:
    """The table: for each kind of try and each length, his scores, the others', and what number would
    keep every other voice heard here out and how many of his own it would then let in."""
    lines = [f"{len(rows)} tries: " + ", ".join(
        f"{sum(1 for row in rows if row['who'] == who)} of {name}" for who, name in WHO.items())]

    def line(name: str, column: str, of) -> None:
        his = sorted(row[column] for row in rows if row["who"] == "h" and of(row) and row[column] is not None)
        others = sorted(row[column] for row in rows if row["who"] != "h" and of(row) and row[column] is not None)
        if not his and not others:
            return
        text = f"  {name:34}"
        text += (f" his n {len(his):2}: {his[0]:.2f} / {his[len(his) // 2]:.2f} / {his[-1]:.2f}" if his
                 else " his n  0                     ")
        text += (f"   others n {len(others):2}: {others[0]:.2f} / {others[len(others) // 2]:.2f} / {others[-1]:.2f}"
                 if others else "   others n  0")
        if his and others:
            needed = others[-1] + 0.01
            text += f"   over every other ({needed:.2f}): {sum(1 for score in his if score >= needed)} of {len(his)} of his"
        lines.append(text)

    lines.append("  (lowest / middle / highest)")
    for what, name in WHAT.items():
        line(name + ", whole", "score", lambda row, what=what: row["what"] == what)
    lines.append("  by how much speech, whatever was said:")
    for seconds in FIRSTS_S:
        line(f"the first {seconds:g} s of speech", f"first_{seconds:g}s", lambda row: True)
    lines.append("  the wake phrase, by the second and a half around it:")
    line("against the voice she learned", "phrase_score", lambda row: row["what"] == "w")
    line("against his first three sayings", "by_the_phrase", lambda row: row["what"] == "w")
    return lines


FIELDS = (["n", "t", "who", "what", "range", "sound_s", "level", "speech_s", "score"]
          + [f"first_{seconds:g}s" for seconds in FIRSTS_S]
          + ["wake_score", "phrase_speech_s", "phrase_score", "by_the_phrase"])


def write(rows: list, folder: Path, stamp: str) -> Path:
    """The lines and their table, each written beside itself and put in place whole: it is done after
    every try, and a run that is ended in the middle of it has still the files of the try before."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"voice_{stamp}.csv"
    beside = path.with_name(path.name + ".new")
    with beside.open("w", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    os.replace(beside, path)
    beside = path.with_name(path.stem + ".txt.new")
    beside.write_text("\n".join(summary(rows)) + "\n")
    os.replace(beside, path.with_suffix(".txt"))
    return path


def read(paths) -> list:
    """The lines of one run's file or of several, as they were written, for one table of them all."""
    rows = []
    for path in paths:
        with Path(path).open(newline="") as file:
            for line in csv.DictReader(file):
                row = {field: None for field in FIELDS}
                for field, value in line.items():
                    if field in ("who", "what", "range", "t"):
                        row[field] = value
                    elif value not in ("", None):
                        row[field] = float(value)
                rows.append(row)
    return rows


# --- On the board ------------------------------------------------------------------------------

def _microphone():
    """The app's microphone, opened as the listener opens it."""
    from core.config import MIC_CARD
    from speech.alsa_mic import AlsaMic
    with open("/proc/asound/cards") as cards:
        for card in cards:
            card = card.strip()
            if card and card[0].isdigit() and MIC_CARD in card:
                return AlsaMic(device=f"hw:{card.split('[', 1)[0].strip()},0", rate=RATE, period_size=PERIOD)
    raise SystemExit(f"No sound card named {MIC_CARD!r}: is the microphone plugged in?")


def _a_try(stream, detector, torch, gain: float):
    """Wait for somebody to speak and record until a second of silence: the sound as the lock is given it,
    and the sample at which the listener's recording of it would begin."""
    before = collections.deque(maxlen=int(KEPT_BEFORE_S * RATE / PERIOD))
    in_a_row, recording, silent = 0, None, 0
    while True:
        frames, _lost = stream.read(PERIOD)
        voice = np.clip(frames[:, 0].astype(np.float32) / 32768.0 * gain, -1.0, 1.0)
        speech = float(detector(torch.from_numpy(voice), RATE).detach())
        if recording is None:
            before.append(voice)
            in_a_row = in_a_row + 1 if speech >= BEGINS_AT else 0
            if in_a_row >= BEGINS_FRAMES:
                recording, silent = list(before), 0
                begins = max(0, len(recording) * PERIOD - int(THE_LISTENERS_BEFORE_S * RATE))
                print("  ...", end="", flush=True)
        else:
            recording.append(voice)
            silent = 0 if speech >= SILENT_UNDER else silent + 1
            if silent * PERIOD / RATE >= ENDS_AFTER_S or len(recording) * PERIOD / RATE >= LONGEST_S:
                detector.reset_states()
                return np.concatenate(recording), begins


def _wake_scores(wake, voice: np.ndarray) -> list:
    """The wake word's score at each of its steps over a try, from silence."""
    from speech.wake_word import FRAME_SAMPLES
    wake._memory = wake._memory_after_silence
    return [float(wake._score(voice[start:start + FRAME_SAMPLES]))
            for start in range(0, len(voice) - FRAME_SAMPLES + 1, FRAME_SAMPLES)]


def _asked():
    while True:
        try:
            line = input("> ")
        except EOFError:
            return "quit"
        tags = tags_of(line)
        if tags == "help" or tags is None:
            print(CHECKLIST, flush=True)
            continue
        return tags


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--auto", metavar='"WHO WHAT RANGE"', help="every try gets these three, and nothing is asked")
    parser.add_argument("--keep", metavar="DIR", type=Path, help="keep each try's sound in this folder, on the board")
    parser.add_argument("--table", metavar="CSV", nargs="+", type=Path,
                        help="measure nothing: the table of these runs' files together (on any machine)")
    options = parser.parse_args()
    if options.table:
        print("\n".join(summary(read(options.table))))
        return 0
    auto = tags_of(options.auto) if options.auto else None
    if options.auto and not isinstance(auto, dict):
        parser.error("--auto wants three of the lists, as in \"m w 2\"")

    import torch
    from boot.enrollment import VoiceEnrollment
    from core.config import MIC_GAIN
    from speech.wake_word import WakeWord

    enrollment = VoiceEnrollment()
    if enrollment.is_first_boot() or not enrollment._embeddings:
        print("This board has learned no voice: there is nothing to compare with.", file=sys.stderr)
        return 1
    profile = next(iter(enrollment._embeddings.values()))
    enrollment.warm_up()
    detector, _ = torch.hub.load("snakers4/silero-vad", "silero_vad", onnx=False)
    wake = WakeWord()
    stream = _microphone()
    print(f"The app's gain {MIC_GAIN}; the voice this board learned; nothing is written to it.", flush=True)
    print(CHECKLIST if not auto else f"every try: {auto['who']} {auto['what']} {auto['range']}  (Ctrl-C when done)", flush=True)

    rows, kept, stamp = [], [], datetime.now().strftime("%Y%m%d-%H%M%S")

    def ended(*_):                      # a terminal that is closed and `kill` end the run as Ctrl-C does
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, ended)
    signal.signal(signal.SIGHUP, ended)
    try:
        while True:
            print("Listening.", end="", flush=True)
            voice, begins = _a_try(stream, detector, torch, MIC_GAIN)
            began = time.monotonic()
            row, embeddings = scored(voice, lambda sound: enrollment._speech(sound, RATE), enrollment._embed, profile,
                                     _wake_scores(wake, voice), begins)
            row["n"], row["t"] = len(rows) + 1, datetime.now().strftime("%H:%M:%S")
            firsts = "  ".join(f"{seconds:g}s {row[f'first_{seconds:g}s']:.2f}" for seconds in FIRSTS_S
                               if row[f"first_{seconds:g}s"] is not None)
            print(f"\n#{row['n']:02d}  {row['speech_s']:.1f} s of speech, score "
                  + (f"{row['score']:.2f}" if row["score"] is not None else "none") + f"   [{firsts}]   "
                  f"wake {row['wake_score'] if row['wake_score'] is not None else 0:.2f}, around it "
                  + (f"{row['phrase_score']:.2f}" if row["phrase_score"] is not None else "none")
                  + f"   (level {row['level']:.2f}, worked out in {time.monotonic() - began:.1f} s)", flush=True)
            tags = auto or _asked()
            if tags == "quit":
                break
            if tags == "drop":
                continue
            row.update(tags)
            rows.append(row)
            kept.append(embeddings)
            learned_from_the_phrase(rows, kept)
            write(rows, OUT_DIR, stamp)             # after every try: whatever ends the run, this much is there
            if options.keep:
                import wave
                options.keep.mkdir(parents=True, exist_ok=True)
                with wave.open(str(options.keep / f"{stamp}_{row['n']:02d}_{row['who']}{row['what']}{row['range']}.wav"), "wb") as file:
                    file.setnchannels(1), file.setsampwidth(2), file.setframerate(RATE)
                    file.writeframes((voice * 32767).astype(np.int16).tobytes())
    except KeyboardInterrupt:
        pass
    for ending in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(ending, signal.SIG_IGN)       # a second Ctrl-C does not keep the table from being said
    if not rows:
        print("\nNo try was checked off, and nothing was written.", flush=True)
        return 0
    path = OUT_DIR / f"voice_{stamp}.csv"           # written after the last try that was checked off
    print("\n" + "\n".join(summary(rows)))
    print(f"\nwrote {path} and its .txt\nStart the app again:  sudo systemctl start aura4.service", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
