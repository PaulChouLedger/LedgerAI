#!/usr/bin/env python3
"""How well Whisper writes down what was said in a session at the puck, by the microphone's own gain.

For setting that gain (PP_AGCGAIN in boot/tune_xvf3800.py). tools/voice/session.py --also-at-mic-gain 1
--keep DIR has her owner say the same five sentences at each gain, at arm's length and across the room.
This gives each kept sentence to Whisper as the listener gives a recording (speech/listener.py,
`transcribe`), and counts the words it got wrong against the tool's own line. The short and long
sentences of the session are counted too.

On the board, with the app stopped (Whisper takes its memory):

  ~/aura-env-*/bin/python tools/voice/written.py ~/voice_kept/numbers/session_....csv --keep ~/voice_kept/session

It writes numbers only, beside the session's file (written_....csv and .txt). What Whisper wrote is
neither shown nor kept.
"""
from __future__ import annotations

import argparse
import contextlib
import csv
import io
import os
import re
import sys
import wave
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import session  # noqa: E402
from measure_on_board import ENDS_AFTER_S, LONGEST_S, PERIOD, RATE  # noqa: E402

COUNTED = ("t", "l", "s")           # sentences said with no wake phrase before them
BEGINS_AFTER_S = 0.3                # the listener's WHISPER_BEGINS_AFTER_S: what Whisper is given ends this far into the silence
FIELDS = ["n", "who", "what", "range", "line", "mic_gain", "words", "wrong", "conf", "no_speech", "answered",
          "voice_rms", "loudest", "rec_peak", "rec_rail_pct", "before_rail_pct", "lost"]


def words_of(text: str) -> list:
    return re.sub(r"[^a-z0-9' ]", " ", text.lower().replace("-", " ")).split()


def wrong(asked: str, written: str) -> int:
    """How many words were changed, left out or put in."""
    a, b = words_of(asked), words_of(written)
    row = list(range(len(b) + 1))
    for i, word in enumerate(a, 1):
        before, row[0] = row[0], i
        for j, other in enumerate(b, 1):
            before, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, before + (word != other))
    return row[-1]


def recording(given: np.ndarray, begins: int) -> np.ndarray:
    """A kept try as the listener hands a recording to Whisper: from where the recording begins to
    BEGINS_AFTER_S into the silence that ended it."""
    end = len(given)
    if end < LONGEST_S * RATE:
        end = max(begins + PERIOD, end - int((ENDS_AFTER_S - BEGINS_AFTER_S) * RATE))
    return given[begins:end, 0].astype(np.float32) / 32768.0


def counted(rows: list) -> list:
    return [row for row in rows if row["what"] in COUNTED and row.get("line") is not None and row.get("begins") is not None]


def one(row: dict, given: np.ndarray, transcribe, why_not, gain: float = 1.0) -> dict:
    asked = session.WORDS[row["what"]][int(row["line"])]
    text, conf, no_speech = transcribe(recording(given, int(row["begins"])) * gain)
    out = {field: row.get(field) for field in FIELDS}
    out.update(words=len(words_of(asked)), wrong=wrong(asked, text), conf=round(float(conf), 3),
               no_speech=round(float(no_speech), 3), answered=0 if why_not(text, conf, no_speech) else 1)
    return out


def table(rows: list) -> list:
    lines = ["WHAT WHISPER WROTE OF THE SENTENCES, against the tool's own lines"]
    for title, kinds in (("the same five sentences at each gain", ("t",)), ("the session's other sentences", ("l", "s"))):
        of = [row for row in rows if row["what"] in kinds]
        if not of:
            continue
        lines.append(f"   {title}:")
        for who, where, gain in dict.fromkeys((row["who"], row["range"], row.get("mic_gain")) for row in of):
            here = [row for row in of if (row["who"], row["range"], row.get("mic_gain")) == (who, where, gain)]
            words, bad = sum(row["words"] for row in here), sum(row["wrong"] for row in here)
            rails = [row["rec_rail_pct"] for row in here if row.get("rec_rail_pct") is not None]
            lines.append(
                f"      {session.WHOSE[who]:12} {session.RANGE[where]:16} gain {'?' if gain is None else format(gain, 'g'):>3}"
                f"   {sum(row['wrong'] == 0 for row in here)} of {len(here)} to the letter"
                f"   {bad:.0f} of {words:.0f} words wrong ({100 * bad / words:.1f} %)"
                f"   conf {session._spread([row['conf'] for row in here])}"
                f"   {sum(not row['answered'] for row in here)} not answered"
                + (f"   % at full scale {session._spread(rails)}" if rails else ""))
    clipped = [row for row in rows if (row.get("rec_rail_pct") or 0.0) >= 0.2]
    whole = [row for row in rows if row.get("rec_rail_pct") is not None and row["rec_rail_pct"] < 0.2]
    for name, here in (("0.2 % or more at full scale", clipped), ("less", whole)):
        if here:
            lines.append(f"   {name}: {len(here)} sentences, {sum(row['wrong'] for row in here):.0f} of "
                         f"{sum(row['words'] for row in here):.0f} words wrong")
    return lines


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("csv", type=Path, help="the session's file")
    parser.add_argument("--keep", metavar="DIR", type=Path, required=True, help="where the session's sound is")
    options = parser.parse_args()
    rows = counted(session.read([options.csv]))
    if not rows:
        print("This session's file does not say which sentences were asked for: nothing to count.", file=sys.stderr)
        return 1
    stamp = options.csv.stem.removeprefix("session_")

    import torch  # noqa: F401  (torch before scipy on the board)
    from speech import listener, whisper_engine
    listener._diag_rejected = lambda *_: None
    if not whisper_engine.whisper_engine.load():
        return 1
    with contextlib.redirect_stdout(io.StringIO()):
        whisper_engine.whisper_engine.warmup()

    def transcribe(sound):
        with contextlib.redirect_stdout(io.StringIO()):
            return listener.transcribe(sound)

    done = []
    for number, row in enumerate(rows, 1):
        file = options.keep / session.kept_name(stamp, row)
        if not file.exists():
            print(f"try {int(row['n'])}: its sound is not in {options.keep}", file=sys.stderr)
            continue
        with wave.open(str(file), "rb") as sound:
            given = np.frombuffer(sound.readframes(sound.getnframes()), dtype="<i2").reshape(-1, sound.getnchannels())
        done.append(one(row, given, transcribe, listener.why_not_answered, listener.MIC_GAIN))
        print(f"\r{number} of {len(rows)}", end="", flush=True)
    print()
    if not done:
        return 1
    path = options.csv.with_name(f"written_{stamp}.csv")
    beside = path.with_name(path.name + ".new")
    with beside.open("w", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(done)
    os.replace(beside, path)
    said = "\n".join(table(done))
    path.with_suffix(".txt").write_text(said + "\n")
    print(said + f"\n\nwrote {path} and its .txt")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
