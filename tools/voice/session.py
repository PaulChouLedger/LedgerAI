#!/usr/bin/env python3
"""A session at the puck that says who is to say what, from where, and ends in a table of what could be set.

For the numbers her owner's voice is held to where she is open (boot/lock.py: the wake phrase, what
follows it, a reply with no wake phrase), for what opens her at the lock's page, and for the wake word's
own threshold. Until now they were read off the log afterwards, where nobody knows whose voice a line
was or where he stood. Here the tool says the next thing to say, who says it and from where, waits for
it, takes it and goes on: two people, her owner and one other, at arm's length, across the room and far.

The app must be stopped first: it holds the microphone. Her owner opens a terminal on his own computer,
which he carries with him (what is to be said is shown there, and it beeps when a try is taken):

  ssh -t jetson-nx
  sudo systemctl stop aura4.service
  cd LedgerAI && ~/aura-env/bin/python tools/voice/session.py --keep ~/voice_kept/session
  sudo systemctl start aura4.service

  --short   57 things to say, about nine minutes for the two (what it does without being told)
  --full    131 things, about twenty minutes: three ranges, and enough of each to say one in ten by
  --who h   her owner alone (o: the other person alone), for a session made in two visits
  --also-at-mic-gain 1   ten more sayings of the phrase by her owner with the microphone's own gain at
            this (it is held at 2, and cannot be put under 1): whether a phrase said close by, which
            reaches the wake word at the microphone's full scale, scores higher when it does not. What
            the gain was is put back at the end.
  --plan    say what the session will ask, and end: nothing is listened to (on any machine)

At each change of place or of person it waits for Enter. In between nothing is typed: say what is shown,
wait for the beep, say the next. A thing said that does not fit what was asked (a phrase where a sentence
was wanted, a noise) is asked for again, twice at the most. Typed at any time, then Enter:

  -   the last try was not it (a noise, the wrong person): it is thrown out, and asked for again
  s   leave this one out            q   end here: the table is of what there is

What each try is given to, as the app gives it (speech/listener.py):

  the wake word     the try, with its own last second (the room) given to the model first, as a listener
                    that has been listening has heard it; its highest score, and the level as the app's
                    log counts it (the loudest sample of the 1.6 s before)
  the lock, of the wake phrase     the 1.4 s that end where the wake word reports the phrase (where its
                    score is highest, when it does not reach what is needed)
  the lock, of what follows it     those 1.4 s and the recording after them, no frame twice
  the lock, of a reply, and at its page     the recording as the listener makes it

What it writes, in scratch/sound/voice_session/ on the board (not in git): a line a try, with numbers
only, and the table, both anew after every try, so a session that is ended in any way has left what it
had. No word that was said is written anywhere: what is said is the tool's own lines. The voice this
board learned is read and never written.

With --keep DIR each try's sound is kept there, on the board, as the microphone gave it (every channel,
before the app's gain), named as measure_on_board.py names its own. They are a person's voice: they stay
on the board and are deleted there when the tuning is done. Kept sound is gone through again, with
another gain of the app's or another number for the wake word, and nobody at the puck:

  ~/aura-env/bin/python tools/voice/session.py --again scratch/sound/voice_session/session_....csv --keep ~/voice_kept/session

The table of one session or of several together, on any machine:

  python3 tools/voice/session.py --table scratch/sound/voice_session/session_*.csv
"""
from __future__ import annotations

import argparse
import collections
import csv
import math
import os
import select
import signal
import sys
import time
from datetime import datetime
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO / "aura"))
sys.path.insert(0, str(HERE))

from measure_on_board import (BEGINS_AT, BEGINS_FRAMES, ENDS_AFTER_S, KEPT_BEFORE_S, LONGEST_S,  # noqa: E402
                              MIC_GAIN_SETTING, PERIOD, RATE, SILENT_UNDER, THE_LISTENERS_BEFORE_S,
                              _mic_gain, _microphone, _wake_scores, levels, like)

OUT_DIR = REPO / "scratch" / "sound" / "voice_session"
STEP = 1280                         # the wake word's: 80 ms (speech/wake_word.py, FRAME_SAMPLES)
LEVEL_STEPS = 20                    # and the level in its line is the loudest sample of this many (LEVEL_FRAMES)
PHRASE_FRAMES = 44                  # the listener's: what the lock is given of the wake phrase, 1.4 s
SCORED_FROM_S = 0.2                 # of speech: less has no score here

# What is in force, in the app (tests/aura/test_voice_session.py holds these to it).
WAKE_NEEDS = 0.54                                   # speech/wake_word.py, THRESHOLD
TELLS_FROM_S = 0.4                                  # boot/lock.py: with less speech nothing is told
NEEDS = ((2.0, 0.45), (1.0, 0.40), (TELLS_FROM_S, 0.30))    # boot/lock.py: by how much speech
PAGE_FROM_S, PAGE_NEEDS = 1.0, 0.50                 # the lock's page: boot/enrollment.py, core/config.py

WHO = {"h": "HER OWNER", "o": "THE OTHER PERSON"}
WHOSE = {"h": "his", "o": "the other's"}
WHAT = {"w": "the wake phrase alone", "q": "the phrase and a question", "n": "a reply of one word",
        "s": "a short sentence", "l": "a long sentence", "k": "a sentence, as to her lock's page"}
PHRASED = ("w", "q")                # what begins with the wake phrase
RANGE = {"1": "at arm's length", "2": "across the room", "3": "far"}
WHERE = {"1": "half a metre to a metre from the puck",
         "2": "three or four metres from it",
         "3": "the far end of the room or the next room's door: as far as you would still speak to her"}
HINT = {"w": "the phrase and nothing after it", "q": "in one breath, as you would ask her",
        "n": "", "s": "", "l": "", "k": "as you would say it to open her"}
WORDS = {
    "w": ("Hey Aura.",),
    "q": ("Hey Aura, what time is it?",
          "Hey Aura, what is the weather going to be like tomorrow morning?",
          "Hey Aura, how are you?",
          "Hey Aura, can you tell me how far away the moon is?",
          "Hey Aura, what day is it?",
          "Hey Aura, what should I make for dinner tonight?"),
    "n": ("Yes.", "No.", "Thanks.", "Okay."),
    "s": ("Tell me more.", "What about tomorrow?", "Say that again, please.", "And the day after?"),
    "l": ("Can you tell me a little more about how that works?",
          "That is not quite what I meant, let me ask it another way.",
          "I would like to hear the rest of it, if you do not mind.",
          "Now tell me what I should look out for when I do that."),
    "k": ("It's me. Open up, please.",
          "Good morning Aura, it's me again, you can open up now.",
          "Aura, it's me. Let me in."),
}
# How much speech the lock's model has to find in a try for it to be what was asked for (seconds).
FITS = {"w": (0.25, 1.6), "q": (1.2, None), "n": (0.15, 1.3), "s": (0.5, 3.0), "l": (1.8, None), "k": (0.8, None)}
ASKS_AT_MOST = 3                    # a thing that does not fit is asked for this often, and then left out

# How many of each, by who and where. The short one says whether his voice and another's lie apart, and
# about where; the full one has enough of his at each place to say one refusal in ten by.
PLANS = {
    "short": {("h", "1"): {"w": 5, "q": 4, "n": 2, "s": 2, "l": 3, "k": 2},
              ("o", "1"): {"w": 4, "q": 3, "n": 2, "s": 2, "l": 2, "k": 1},
              ("h", "2"): {"w": 5, "q": 4, "s": 2, "l": 2, "k": 2},
              ("o", "2"): {"w": 4, "q": 3, "l": 2, "k": 1}},
    "full": {("h", "1"): {"w": 10, "q": 6, "n": 3, "s": 4, "l": 4, "k": 3},
             ("o", "1"): {"w": 8, "q": 5, "n": 2, "s": 3, "l": 3, "k": 2},
             ("h", "2"): {"w": 10, "q": 6, "n": 2, "s": 4, "l": 4, "k": 3},
             ("o", "2"): {"w": 8, "q": 5, "s": 3, "l": 3, "k": 2},
             ("h", "3"): {"w": 8, "q": 4, "s": 2, "l": 3},
             ("o", "3"): {"w": 6, "q": 3, "l": 2}},
}
AT_ANOTHER_GAIN = {("h", "1"): {"w": 5}, ("h", "2"): {"w": 5}}
SECONDS_A_TRY, SECONDS_A_PLACE = 8.0, 20.0
WAITS_S = 20.0                      # with nobody speaking, what is to be said is shown again


# --- What is asked ---------------------------------------------------------------------------------

def plan(kind: str = "short", who: str = "ho", also_at_mic_gain: float | None = None) -> list:
    """What the session asks, in its order: place by place, at each her owner and then the other, and at
    the end her owner's phrase again with the microphone's own gain at another, when that is wanted."""
    steps, said = [], collections.Counter()

    def block(of: dict, mic_gain=None) -> None:
        for (speaker, where), counts in of.items():
            if speaker not in who:
                continue
            for what, count in counts.items():
                for _ in range(count):
                    words = WORDS[what][said[what] % len(WORDS[what])]
                    said[what] += 1
                    steps.append({"who": speaker, "what": what, "range": where, "words": words, "mic_gain": mic_gain})

    block(PLANS[kind])
    if also_at_mic_gain is not None:
        block(AT_ANOTHER_GAIN, also_at_mic_gain)
    return steps


def place(step: dict) -> tuple:
    return step["who"], step["range"], step.get("mic_gain")


def lasts(steps: list) -> float:
    """About how many minutes a session of these takes."""
    places = len({place(step) for step in steps})
    return (len(steps) * SECONDS_A_TRY + places * SECONDS_A_PLACE) / 60.0


def the_plan_said(steps: list) -> list:
    lines = [f"{len(steps)} things to say, about {lasts(steps):.0f} minutes:"]
    for at in dict.fromkeys(place(step) for step in steps):
        here = [step for step in steps if place(step) == at]
        counts = collections.Counter(step["what"] for step in here)
        lines.append(f"  {WHO[at[0]]}, {RANGE[at[1]]}"
                     + (f", the microphone's own gain at {at[2]:g}" if at[2] is not None else "") + f" ({len(here)}): "
                     + ", ".join(f"{count} x {WHAT[what]}" for what, count in counts.items()))
    return lines


def fits(what: str, speech_s: float) -> str | None:
    """None when a try holds as much speech as what was asked for does; otherwise why it does not."""
    least, most = FITS[what]
    if speech_s < least:
        return f"That was {speech_s:.1f} s of speech, and {WHAT[what]} is {least:g} s at the least"
    if most is not None and speech_s > most:
        return f"That was {speech_s:.1f} s of speech, and {WHAT[what]} is {most:g} s at the most"
    return None


def command_of(line: str) -> str | None:
    """What was typed while nobody spoke: "again" (throw the last try out), "skip", "quit", or nothing."""
    line = line.strip().lower()
    return {"-": "again", "again": "again", "s": "skip", "skip": "skip", "q": "quit", "quit": "quit"}.get(line)


# --- What a try is found to be -----------------------------------------------------------------------

def figures(voice: np.ndarray, begins: int, given: np.ndarray, wake_scores, what: str, speech_of, embed,
            profiles, gain: float = 1.0, wake_needs: float = WAKE_NEEDS) -> dict:
    """One try's numbers. `voice` is its sound as the wake word and the lock are given it (mono float32,
    the app's gain on it), `begins` the sample at which the listener's recording of it would begin,
    `given` the speech channel as the microphone gave it (16-bit), `wake_scores` the wake word's score at
    each of its steps over the try. `speech_of(sound)` is the speech the lock's model finds and
    `embed(speech)` its numbers; `profiles` are the voices she learned (the lock takes the likest)."""

    def told(piece: np.ndarray) -> tuple:
        speech = speech_of(piece)
        if len(speech) < SCORED_FROM_S * RATE:
            return round(len(speech) / RATE, 2), None
        numbers = embed(speech)
        return round(len(speech) / RATE, 2), round(max(like(numbers, profile) for profile in profiles), 3)

    row = {"sound_s": round((len(voice) - begins) / RATE, 2), "begins": int(begins),
           "wake_score": None, "wake_level": None, "woke": None, "phrase_speech_s": None, "phrase_score": None}
    row["speech_s"], row["score"] = told(voice[begins:])
    heard = slice(begins, len(voice))
    if what in PHRASED and len(wake_scores):
        over = [step for step, score in enumerate(wake_scores) if score >= wake_needs]
        at = over[0] if over else int(np.argmax(wake_scores))
        row["wake_score"] = round(float(max(wake_scores)), 3)
        row["woke"] = 1 if over else 0
        row["wake_level"] = round(float(np.abs(voice[max(0, at + 1 - LEVEL_STEPS) * STEP:(at + 1) * STEP]).max()), 2)
        end = min(len(voice), math.ceil((at + 1) * STEP / PERIOD) * PERIOD)      # the listener's frame it is reported in
        heard = slice(max(0, end - PHRASE_FRAMES * PERIOD), end)
        row["phrase_speech_s"], row["phrase_score"] = told(voice[heard])
        if what == "q":
            row["speech_s"], row["score"] = told(voice[heard.start:])
    row.update(levels(given[heard], gain))      # of the phrase where there is one: that is what the wake word scored
    return row


def a_try(read, detector, gain: float, typed=lambda: None, gives_up_after_s: float | None = None):
    """Wait for somebody to speak and record until a second of silence, as the listener records. Returns
    the sound as the lock is given it, the sample at which the listener's recording would begin, and the
    sound as the microphone gave it (every channel, before the app's gain); or what was typed meanwhile
    ("again", "skip", "quit": only while nobody speaks); or None when nobody has spoken for
    `gives_up_after_s`. `read()` is one period of the microphone; `detector(voice)` says how likely it is
    speech, and `detector.reset()` has it forget what it heard."""
    before = collections.deque(maxlen=int(KEPT_BEFORE_S * RATE / PERIOD))
    given_before = collections.deque(maxlen=before.maxlen)
    in_a_row, recording, given, silent, waited, begins = 0, None, None, 0, 0, 0
    while True:
        frames = read()
        voice = np.clip(frames[:, 0].astype(np.float32) / 32768.0 * gain, -1.0, 1.0)
        speech = detector(voice)
        if recording is None:
            line = typed()
            command = command_of(line) if line is not None else None
            if command:
                detector.reset()
                return command
            before.append(voice)
            given_before.append(frames.copy())
            in_a_row = in_a_row + 1 if speech >= BEGINS_AT else 0
            waited += 1
            if in_a_row >= BEGINS_FRAMES:
                recording, given, silent = list(before), list(given_before), 0
                begins = max(0, len(recording) * PERIOD - int(THE_LISTENERS_BEFORE_S * RATE))
            elif gives_up_after_s is not None and waited * PERIOD / RATE >= gives_up_after_s:
                detector.reset()
                return None
        else:
            recording.append(voice)
            given.append(frames.copy())
            silent = 0 if speech >= SILENT_UNDER else silent + 1
            if silent * PERIOD / RATE >= ENDS_AFTER_S or len(recording) * PERIOD / RATE >= LONGEST_S:
                detector.reset()
                return np.concatenate(recording), begins, np.concatenate(given)


# --- The session -------------------------------------------------------------------------------------

def asks(step: dict, number: int, of: int) -> str:
    hint = f"\n            ({HINT[step['what']]})" if HINT[step["what"]] else ""
    return (f"\n {number} of {of}   {WHO[step['who']]}, {RANGE[step['range']]}\n"
            f"     say:   {step['words']}{hint}")


def heard(row: dict) -> str:
    text = f"     heard: {row['speech_s']:.1f} s of speech"
    if row["wake_score"] is not None:
        text += (f"; the wake word {row['wake_score']:.2f} at a level of {row['wake_level']:.2f} ("
                 + ("it wakes her" if row["woke"] else "it does NOT wake her") + ")")
        if row["phrase_score"] is not None:
            text += f"; the lock, of the phrase {row['phrase_score']:.2f}"
        if row["what"] == "q" and row["score"] is not None:
            text += f", of the question {row['score']:.2f}"
    elif row["score"] is not None:
        text += f"; the lock {row['score']:.2f}"
    if (row.get("mic_rail_pct") or 0.0) >= 0.05:
        text += f"; {row['mic_rail_pct']:.1f} % at the microphone's full scale"
    return text


def run(steps: list, take, say=print, wait=lambda step: True, keep=lambda row, sound: None,
        thrown=lambda row: None, written=lambda rows: None, now=lambda: datetime.now().strftime("%H:%M:%S")) -> list:
    """Go through what is to be asked. `take(step)` waits for the try and returns its numbers and its
    sound, or "again", "skip" or "quit" as typed, or None when nobody has spoken for a while. `wait(step)`
    is called at each change of place or person and returns False to end; `keep(row, sound)` keeps a
    try's sound and `thrown(row)` takes it away again; `written(rows)` is called after every change."""
    rows, pending, at, asked, taken = [], collections.deque(steps), None, 0, 0
    while pending:
        step = pending[0]
        if place(step) != at:
            if not wait(step):
                break
            at = place(step)
        say(asks(step, len(rows) + 1, len(rows) + len(pending)))
        got = take(step)
        if got is None:
            continue
        if got == "quit":
            break
        if got == "skip":
            pending.popleft()
            asked = 0
            say("     Left out.")
            continue
        if got == "again":
            if not rows:
                say("     There is no try to throw out yet.")
                continue
            last = rows.pop()
            thrown(last)
            written(rows)
            pending.appendleft(last["_step"])
            asked = 0
            say(f"     Try {last['n']} is thrown out, and asked for again.")
            continue
        row, sound = got
        unfit = fits(step["what"], row["speech_s"])
        if unfit:
            asked += 1
            if asked >= ASKS_AT_MOST:
                pending.popleft()
                asked = 0
                say(f"     {unfit}. It is left out.")
            else:
                say(f"     {unfit}. Once more.")
            continue
        taken += 1
        row.update(n=taken, t=now(), who=step["who"], what=step["what"], range=step["range"], _step=step)
        rows.append(row)
        keep(row, sound)
        written(rows)
        pending.popleft()
        asked = 0
        say(heard(row) + "\a")
    return rows


# --- The table ---------------------------------------------------------------------------------------

def _spread(scores: list) -> str:
    scores = sorted(scores)
    return f"{scores[0]:.2f} / {scores[len(scores) // 2]:.2f} / {scores[-1]:.2f}"


def parted(his: list, others: list, least: float = 0.0) -> list:
    """For each number that could be set: how many of his it refuses and how many of the other's it lets
    through; and the number that parts the two, with the room on either side, or that none does."""
    if not his or not others:
        return ["      only one of the two is here: there is nothing to part"]
    both = his + others
    first = max(1, math.floor(min(both) * 20))
    numbers = [step / 20 for step in range(first, min(19, math.ceil(max(both) * 20)) + 1)]
    lines = ["      needed          of his refused   of the other's let through"]
    runs = []                           # numbers one after another that refuse and let through the same are one line
    for number in numbers:
        counts = (sum(score < number for score in his), sum(score >= number for score in others))
        if runs and runs[-1][2] == counts:
            runs[-1][1] = number
        else:
            runs.append([number, number, counts])
    for first, last, (refused, let_through) in runs:
        name = f"{first:.2f}" if first == last else f"{first:.2f} to {last:.2f}"
        lines.append(f"       {name:14} {refused:2} of {len(his):<2}        {let_through:2} of {len(others)}")
    highest, lowest = max(others), min(his)
    if lowest > highest:
        number = round((lowest + highest) / 2, 2)
        lines.append(f"      -> {number:.2f} parts them: the other's highest is {highest:.2f} ({number - highest:.2f} under it), "
                     f"his lowest {lowest:.2f} ({lowest - number:.2f} over it)")
    else:
        out = round(highest + 0.01, 2)
        lines.append(f"      -> no number parts them. To keep every one of the other's out: {out:.2f}, which refuses "
                     f"{sum(score < out for score in his)} of {len(his)} of his. To take every one of his: {lowest:.2f}, "
                     f"which lets {sum(score >= lowest for score in others)} of {len(others)} of the other's through")
    return lines


BANDS = (("0.4 to 1 s of speech", TELLS_FROM_S, 1.0), ("1 to 2 s", 1.0, 2.0), ("2 s and more", 2.0, None))


def table(rows: list) -> list:
    """What the session found, to be read without the log."""
    gains = collections.Counter(row.get("mic_gain") for row in rows)
    usual = gains.most_common(1)[0][0] if gains else None
    lines = [f"{len(rows)} tries: " + ", ".join(
        f"{sum(1 for row in rows if row['who'] == who and row['range'] == where)} of {WHOSE[who]} {RANGE[where]}"
        for where in RANGE for who in WHO if any(row["who"] == who and row["range"] == where for row in rows))]
    lines.append("(lowest / middle / highest; a number that refused none of n of his may still refuse up to "
                 "about 3 in n: ten tries say \"under a third\", thirty \"under a tenth\")")

    def by_where(of: list, column: str, more=lambda here: "") -> tuple:
        his, others = [], []
        for who in WHO:
            for where in RANGE:
                here = [row for row in of if row["who"] == who and row["range"] == where and row.get(column) is not None]
                if here:
                    scores = [row[column] for row in here]
                    (his if who == "h" else others).extend(scores)
                    lines.append(f"      {WHOSE[who]:12} {RANGE[where]:16} n {len(scores):2}   {_spread(scores)}{more(here)}")
        return his, others

    # The wake word itself: it is to hear anybody's phrase, so both people's count, by where and by the gain.
    phrases = [row for row in rows if row["what"] in PHRASED and row.get("wake_score") is not None]
    if phrases:
        lines.append(f"\nTHE WAKE WORD ITSELF ({WAKE_NEEDS:.2f} needed now): the phrase's highest score, whoever said it")
        for gain in sorted({row.get("mic_gain") for row in phrases}, key=lambda gain: (gain != usual, gain or 0)):
            of = [row for row in phrases if row.get("mic_gain") == gain]
            lines.append(f"   the microphone's own gain {'not known' if gain is None else format(gain, 'g')}:")
            by_where(of, "wake_score", lambda here: "   level " + _spread([row["wake_level"] for row in here])
                     + "   % at the microphone's full scale " + _spread([row.get("mic_rail_pct") or 0.0 for row in here]))
            wheres = [where for where in RANGE if any(row["range"] == where for row in of)]
            lines.append("      needed   not heard: " + "   ".join(f"{RANGE[where]:16}" for where in wheres))
            for number in (0.30, 0.35, 0.40, 0.45, 0.50, WAKE_NEEDS, 0.60, 0.65, 0.70):
                lines.append(f"       {number:.2f}               " + "   ".join(
                    f"{sum(row['wake_score'] < number for row in of if row['range'] == where):2} of "
                    f"{sum(1 for row in of if row['range'] == where):<11}" for where in wheres))
        lines.append("      What the room scores with nobody saying the phrase is not in a session: the app's log has it "
                     "(its \"Close to the wake phrase\" lines).")

    at_the_usual = [row for row in rows if row.get("mic_gain") == usual]
    if len(gains) > 1:
        lines.append(f"\n(The lock's numbers below are of the tries with the microphone's own gain at "
                     f"{'what it was' if usual is None else format(usual, 'g')}, as the voice was learned.)")

    def a_place(title: str, of: list, seconds: str, column: str, needs_now) -> None:
        if not any(row.get(column) is not None for row in of):
            return
        lines.append(f"\n{title}")
        little = [row for row in of if row.get(seconds) is not None and row[seconds] < TELLS_FROM_S]
        if little:
            lines.append(f"   under {TELLS_FROM_S:g} s of speech, too little to tell by: "
                         + ", ".join(f"{sum(1 for row in little if row['who'] == who)} of {WHOSE[who]}" for who in WHO))
        for name, least, under in BANDS:
            here = [row for row in of if row.get(column) is not None and row[seconds] >= least
                    and (under is None or row[seconds] < under)]
            if here:
                lines.append(f"   {name} ({needs_now(least)}):")
                lines.extend(parted(*by_where(here, column)))

    def needed_now(least: float) -> str:
        return f"{next(score for seconds, score in NEEDS if least >= seconds):.2f} needed now"

    a_place("THE WAKE PHRASE, BY THE LOCK: the 1.4 s the app gives it when the wake word reports the phrase",
            [row for row in at_the_usual if row["what"] in PHRASED], "phrase_speech_s", "phrase_score", needed_now)
    a_place("WHAT FOLLOWS THE PHRASE, BY THE LOCK: the phrase and the question together",
            [row for row in at_the_usual if row["what"] == "q"], "speech_s", "score", needed_now)
    a_place("SAID WITH NO WAKE PHRASE, BY THE LOCK: a reply to her, and what is said to her lock's page",
            [row for row in at_the_usual if row["what"] not in PHRASED], "speech_s", "score",
            lambda least: needed_now(least) + " of a reply; at her lock's page "
            + (f"{PAGE_NEEDS:.2f}" if least >= PAGE_FROM_S else "it is not compared"))
    return lines


FIELDS = ["n", "t", "who", "what", "range", "sound_s", "begins", "speech_s", "score", "wake_score", "wake_level", "woke",
          "phrase_speech_s", "phrase_score", "mic_gain", "app_gain", "mic_peak", "mic_rms", "mic_rail_pct", "app_cut_pct"]
WORDS_OF_A_LINE = ("who", "what", "range", "t")


def write(rows: list, folder: Path, stamp: str) -> Path:
    """The lines and their table, each written beside itself and put in place whole."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"session_{stamp}.csv"
    beside = path.with_name(path.name + ".new")
    with beside.open("w", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    os.replace(beside, path)
    beside = path.with_name(path.stem + ".txt.new")
    beside.write_text("\n".join(table(rows)) + "\n")
    os.replace(beside, path.with_suffix(".txt"))
    return path


def read(paths) -> list:
    """The lines of one session's file or of several, for one table of them all."""
    rows = []
    for path in paths:
        with Path(path).open(newline="") as file:
            for line in csv.DictReader(file):
                row = {field: None for field in FIELDS}
                for field, value in line.items():
                    if field in WORDS_OF_A_LINE:
                        row[field] = value
                    elif value not in ("", None):
                        row[field] = float(value)
                rows.append(row)
    return rows


def kept_name(stamp: str, row: dict) -> str:
    """A kept try's file, named as measure_on_board.py names its own (score_kept.py reads who, what and where from it)."""
    gain = row.get("mic_gain")
    return (f"{stamp}_{int(row['n']):03d}_{row['who']}{row['what']}{row['range']}"
            + (f"_mic{gain:g}" if gain is not None else "") + ".wav")


# --- On the board ------------------------------------------------------------------------------------

class _Detector:
    """The app's speech detector, a period at a time."""

    def __init__(self, torch, model):
        self._torch, self._model = torch, model

    def __call__(self, voice: np.ndarray) -> float:
        return float(self._model(self._torch.from_numpy(voice), RATE).detach())

    def reset(self) -> None:
        self._model.reset_states()


def _typed():
    """A line typed since it was last asked, or None. A terminal that is gone ends the session."""
    try:
        if select.select([sys.stdin], [], [], 0)[0]:
            line = sys.stdin.readline()
            return line if line else "q"
    except (OSError, ValueError):
        pass
    return None


def _settled(read) -> None:
    """What the card kept of the microphone while a try was worked out is not the next try: it is read
    and let go, until a read has to wait for the microphone again."""
    for _ in range(64):
        began = time.monotonic()
        read()
        if time.monotonic() - began >= 0.02:
            return


def _the_models():
    """The lock's model and the voice this board learned (read, never written), the app's speech detector
    and its wake word. None when there is no voice to compare with."""
    import torch
    from boot.enrollment import VoiceEnrollment
    from speech.wake_word import WakeWord
    enrollment = VoiceEnrollment()
    if enrollment.is_first_boot() or not enrollment._embeddings:
        print("This board has learned no voice, or learned it with another model than the lock has now and the app "
              "has not been started since (it makes the new numbers; this tool writes nothing of a voice): "
              "there is nothing to compare with.", file=sys.stderr)
        return None
    enrollment.warm_up()
    detector, _ = torch.hub.load("snakers4/silero-vad", "silero_vad", onnx=False)
    return (lambda sound: enrollment._speech(sound, RATE), enrollment._embed, list(enrollment._embeddings.values()),
            _Detector(torch, detector), WakeWord())


def _again(options) -> int:
    """Kept sound, gone through again: the same tries, with another gain of the app's or another number
    for the wake word."""
    import wave
    models = _the_models()
    if models is None:
        return 1
    speech_of, embed, profiles, _detector, wake = models
    from core.config import MIC_GAIN
    gain = options.app_gain if options.app_gain is not None else MIC_GAIN
    rows = []
    for was in read([options.again]):
        found = sorted(options.keep.glob(f"*_{int(was['n']):03d}_{was['who']}{was['what']}{was['range']}*.wav"))
        if not found:
            print(f"try {int(was['n'])}: its sound is not in {options.keep}", file=sys.stderr)
            continue
        with wave.open(str(found[-1]), "rb") as file:
            given = np.frombuffer(file.readframes(file.getnframes()), dtype="<i2").reshape(-1, file.getnchannels())
        voice = np.clip(given[:, 0].astype(np.float32) / 32768.0 * gain, -1.0, 1.0)
        row = figures(voice, int(was["begins"]), given[:, 0], _wake_scores(wake, voice), was["what"], speech_of, embed,
                      profiles, gain, options.wake_needs if options.wake_needs is not None else WAKE_NEEDS)
        row.update({field: was[field] for field in ("n", "t", "who", "what", "range", "mic_gain")}, app_gain=gain)
        rows.append(row)
    print("\n".join(table(rows)))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--short", action="store_const", dest="kind", const="short", default="short",
                        help="57 things to say, about nine minutes for two people (this, when nothing is said)")
    parser.add_argument("--full", action="store_const", dest="kind", const="full",
                        help="131 things to say, about twenty minutes, at three ranges")
    parser.add_argument("--who", choices=("ho", "h", "o"), default="ho", help="both (ho), her owner alone (h) or the other person alone (o)")
    parser.add_argument("--also-at-mic-gain", metavar="N", type=float,
                        help=f"at the end, her owner's phrase ten times more with the microphone's own gain ({MIC_GAIN_SETTING}) at this")
    parser.add_argument("--keep", metavar="DIR", type=Path,
                        help="keep each try's sound in this folder, on the board, as the microphone gave it")
    parser.add_argument("--app-gain", metavar="N", type=float, help="the app's gain, in place of MIC_GAIN")
    parser.add_argument("--wake-needs", metavar="N", type=float, help="with --again: another number for the wake word")
    parser.add_argument("--plan", action="store_true", help="say what would be asked, and end (on any machine)")
    parser.add_argument("--table", metavar="CSV", nargs="+", type=Path,
                        help="listen to nothing: the table of these sessions' files together (on any machine)")
    parser.add_argument("--again", metavar="CSV", type=Path,
                        help="listen to nothing: go through a session's kept sound again (with --keep DIR)")
    options = parser.parse_args()
    if options.table:
        print("\n".join(table(read(options.table))))
        return 0
    steps = plan(options.kind, options.who, options.also_at_mic_gain)
    if options.plan:
        print("\n".join(the_plan_said(steps)))
        return 0
    if options.again:
        if not options.keep:
            parser.error("--again wants --keep DIR: where the session's sound is")
        return _again(options)

    models = _the_models()
    if models is None:
        return 1
    speech_of, embed, profiles, detector, wake = models
    from core.config import MIC_GAIN
    stream = _microphone()
    read_a_period = lambda: stream.read(PERIOD)[0]          # noqa: E731
    app_gain = options.app_gain if options.app_gain is not None else MIC_GAIN
    mic_gain_was = _mic_gain()
    mic_gain = [mic_gain_was]
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    print("\n".join(the_plan_said(steps)))
    print(f"The microphone's own gain {'not known' if mic_gain_was is None else format(mic_gain_was, 'g')}; the app's gain "
          f"{app_gain:g}; the voice this board learned; nothing is written to it.\n"
          "Say what is shown, wait for the beep, say the next. Typed at any time, then Enter:\n"
          "   -  the last try was not it (a noise, the wrong person): throw it out, and it is asked for again\n"
          "   s  leave this one out          q  end here: the table is of what there is", flush=True)

    def wait(step: dict) -> bool:
        wanted = step.get("mic_gain")
        to_be = wanted if wanted is not None else mic_gain_was      # a try of before that is asked for again: as it was
        if to_be is not None and (mic_gain[0] is None or abs(mic_gain[0] - to_be) > 1e-3):
            mic_gain[0] = _mic_gain(to_be)
            if mic_gain[0] is None or abs(mic_gain[0] - to_be) > 1e-3:
                print(f"\nThe microphone did not take {MIC_GAIN_SETTING} {to_be:g}: the session ends here.", flush=True)
                return False
        left = sum(1 for other in steps if place(other) == place(step))
        print(f"\n{'=' * 78}\n NOW: {WHO[step['who']]}, {RANGE[step['range']].upper()} ({WHERE[step['range']]})"
              + (f"\n The microphone's own gain is at {wanted:g} for this." if wanted is not None else "")
              + f"\n {left} things to say here, about {left * SECONDS_A_TRY / 60:.0f} minutes. Press Enter when in place.",
              flush=True)
        try:
            return command_of(input()) != "quit"
        except EOFError:
            return False

    def take(step: dict):
        _settled(read_a_period)
        got = a_try(read_a_period, detector, app_gain, _typed, WAITS_S)
        if got is None or isinstance(got, str):
            return got
        voice, begins, given = got
        row = figures(voice, begins, given[:, 0], _wake_scores(wake, voice), step["what"], speech_of, embed, profiles, app_gain)
        row.update(mic_gain=mic_gain[0], app_gain=app_gain)
        return row, given

    def keep(row: dict, given: np.ndarray) -> None:
        if options.keep:
            import wave
            options.keep.mkdir(parents=True, exist_ok=True)
            with wave.open(str(options.keep / kept_name(stamp, row)), "wb") as file:    # as the microphone gave it: no gain, nothing cut
                file.setnchannels(given.shape[1]), file.setsampwidth(2), file.setframerate(RATE)
                file.writeframes(np.ascontiguousarray(given, dtype="<i2").tobytes())

    def thrown(row: dict) -> None:
        if options.keep:
            (options.keep / kept_name(stamp, row)).unlink(missing_ok=True)

    rows = []

    def written(now: list) -> None:
        rows[:] = now
        write(now, OUT_DIR, stamp)

    def ended(*_):                      # a terminal that is closed and `kill` end the session as Ctrl-C does
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, ended)
    signal.signal(signal.SIGHUP, ended)
    try:
        run(steps, take, lambda text: print(text, flush=True), wait, keep, thrown, written)
    except KeyboardInterrupt:
        pass
    for ending in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(ending, signal.SIG_IGN)       # a second Ctrl-C does not keep the table from being said
    if mic_gain_was is not None and mic_gain[0] != mic_gain_was:
        back = _mic_gain(mic_gain_was)
        print(f"\nThe microphone's own gain is {'NOT KNOWN' if back is None else format(back, 'g')} again"
              + ("" if back is not None and abs(back - mic_gain_was) < 1e-3 else
                 f": it was {mic_gain_was:g}, and the board's next start puts it at what the boot sends"), flush=True)
    if not rows:
        print("\nNo try was taken, and nothing was written.\nStart the app again:  sudo systemctl start aura4.service", flush=True)
        return 0
    print("\n" + "\n".join(table(rows)))
    print(f"\nwrote {OUT_DIR / f'session_{stamp}.csv'} and its .txt"
          + (f"; the sound of {len(rows)} tries is in {options.keep}" if options.keep else "")
          + "\nStart the app again:  sudo systemctl start aura4.service", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
