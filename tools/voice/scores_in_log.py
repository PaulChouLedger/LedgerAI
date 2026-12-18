#!/usr/bin/env python3
"""What the lock made of everything said to her open, counted from the app's log.

On a device that has learned its owner's voice the lock is asked whose the wake phrase, what followed
it and a reply with no wake phrase were (aura/boot/lock.py, `is_hers`), whether anything is held to the
answer or not, and writes a line for each:

  [lock] The wake phrase: the voice she learned (score 0.52, 0.22 needed; 0.7 s of speech, compared in 0.06 s); nothing is held to it

This reads a log and says, for each of the three and by how much speech there was, how the scores lie:
how many at each tenth, how many were taken for his voice with the number in force, and how many would be
with another. Nobody says whose voice a thing was, so it cannot count mistakes. What it shows is whether
the scores fall into two heaps, his own and the room's, and where the gap between them is; that is where
a number belongs before its switch goes on.

  ops/logs.sh unit aura4.service 100000 | python3 tools/voice/scores_in_log.py
  ops/logs.sh unit aura4.service 100000 | python3 tools/voice/scores_in_log.py --needs 0.35

It reads the lock's lines of those three and nothing else of the log: no word of what was said is in
them, and none is printed. It needs nothing but Python.
"""
import argparse
import re
import sys

THINGS = ("The wake phrase", "What followed the wake phrase", "A reply with no wake phrase")
LINE = re.compile(r"\[lock\] (" + "|".join(THINGS) + r"): (.*)")
TOLD = re.compile(r"(not )?the voice she learned \(score (\d\.\d\d), (\d\.\d\d) needed; (\d+\.\d) s of speech, "
                  r"compared in (\d+\.\d\d) s\)(; nothing is held to it)?")
TOO_LITTLE = re.compile(r"\d+\.\d s of speech, too little to tell whose voice it is")
NOT_TOLD = "whose voice it is could not be told"
SPEECH = ((0.0, 1.0, "under 1 s of speech"), (1.0, 2.0, "1 to 2 s"), (2.0, float("inf"), "2 s and more"))


def read(lines):
    """Of each thing: the scores told, as (score, needed, speech_s, compared_s, held), and how many
    had too little speech to tell by and how many could not be told at all."""
    found = {thing: {"told": [], "too little": 0, "not told": 0} for thing in THINGS}
    for line in lines:
        match = LINE.search(line)
        if not match:
            continue
        of, rest = found[match.group(1)], match.group(2)
        told = TOLD.match(rest)
        if told:
            of["told"].append((float(told.group(2)), float(told.group(3)), float(told.group(4)), float(told.group(5)),
                               told.group(6) is None))
        elif TOO_LITTLE.match(rest):
            of["too little"] += 1
        elif rest.startswith(NOT_TOLD):
            of["not told"] += 1
    return found


def tenths(scores):
    """How many scores at each tenth, as the log has them: "0.2: 3  0.3: 1"."""
    counts = {}
    for score in scores:
        tenth = min(int(score * 10 + 1e-6), 9)
        counts[tenth] = counts.get(tenth, 0) + 1
    return "  ".join(f"{tenth / 10:.1f}: {counts[tenth]}" for tenth in sorted(counts))


def report(found, needs=None):
    lines = []
    for thing in THINGS:
        of = found[thing]
        told = of["told"]
        lines.append(f"{thing}: {len(told)} told of, {of['too little']} with too little speech to tell by, "
                     f"{of['not told']} that could not be told")
        if not told:
            continue
        held = sum(1 for *_, was_held in told if was_held)
        lines.append(f"  held to his voice when it was said: {held} of {len(told)}; "
                     f"compared in {max(took for _, _, _, took, _ in told):.2f} s at the most")
        for low, high, name in SPEECH:
            these = [(score, needed) for score, needed, speech_s, _, _ in told if low <= speech_s < high]
            if not these:
                continue
            scores = [score for score, _ in these]
            needed = sorted({needed for _, needed in these})
            lines.append(f"  {name}: {len(these)}, scores {min(scores):.2f} to {max(scores):.2f}; "
                         f"taken for his voice with {' and '.join(f'{number:.2f}' for number in needed)} needed: "
                         f"{sum(1 for score, number in these if score >= number)}"
                         + (f"; with {needs:.2f}: {sum(1 for score in scores if score >= needs)}" if needs is not None else ""))
            lines.append(f"    at each tenth  {tenths(scores)}")
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("log", nargs="?", help="a file with the log; without it, the log is read from the input")
    parser.add_argument("--needs", type=float, help="count also how many would be taken for his voice with this number")
    options = parser.parse_args(argv)
    if options.log:
        with open(options.log, errors="replace") as file:
            found = read(file)
    else:
        found = read(sys.stdin)
    print(report(found, options.needs))


if __name__ == "__main__":
    main()
