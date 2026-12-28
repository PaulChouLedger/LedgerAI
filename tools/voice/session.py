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
  cd LedgerAI && ~/aura-env-*/bin/python tools/voice/session.py --keep ~/voice_kept/session --also-at-mic-gain 1
  sudo systemctl start aura4.service

  --short   57 things to say and two minutes of the room's own talk, about twelve minutes for the two
            (what it does without being told)
  --full    131 things and three minutes of the room, about twenty-three minutes: three ranges, and
            enough of each to say one in ten by
  --room 0  without the room's part (nine minutes, twenty); --room 90 has each piece of it 90 s long
  --room-alone   the room's part and nothing to say: three or four minutes
  --who h   her owner alone (o: the other person alone), for a session made in two visits
  --also-at-mic-gain 1   for setting the microphone's own gain (it is held at 2, and cannot be put under
            1). At arm's length and across the room her owner says five sentences to be written down,
            and straight after, with the gain at this, the phrase four times and the same five
            sentences. What the gain was is put back after each such part. tools/voice/written.py
            then says how many of their words were written wrong, from the kept sound.
  --plan    say what the session will ask, and end: nothing is listened to (on any machine)

At each change of place or of person it waits for Enter. In between nothing is typed: say what is shown,
wait for the beep, say the next. A thing said that does not fit what was asked (a phrase where a sentence
was wanted, a noise) is asked for again, twice at the most. Typed at any time, then Enter:

  -   the last try was not it (a noise, the wrong person): it is thrown out, and asked for again
  s   leave this one out            q   end here: the table is of what there is

The room's part is what nobody says to her. The two sit where they would, across the room, and talk to
each other, a minute each (and in the full one a minute together, the television on if it would be):
the tool says who talks, listens for the minute whatever is said, and beeps. Of each piece it says how
loud the room was throughout; where the wake word came near or went off, with its score, its level and
what the lock makes of the 1.4 s that end there against the voice she learned; and what the listener
would have recorded of it had no phrase been needed (after an answer of hers, at her lock's page), each
with the lock's score and how loud it was. Her owner's own talk across the room is the hard case: it is
his voice, and not said to her. Typed while a piece is listened to, `-` begins it again.

What each try is given to, as the app gives it (speech/listener.py):

  the wake word     the try, with its own last second (the room) given to the model first, as a listener
                    that has been listening has heard it; its highest score, and the level as the app's
                    log counts it (the loudest sample of the 1.6 s before)
  the lock, of the wake phrase     the 1.4 s that end where the wake word reports the phrase (where its
                    score is highest, when it does not reach what is needed)
  the lock, of what follows it     those 1.4 s and the recording after them, no frame twice
  the lock, of a reply, and at its page     the recording as the listener makes it

And how loud each reached her, beside every score, as the app's log counts it (of full scale, with the
app's gain): of a recording the listener's own figures, "the speech detector heard a voice for 1.3 s
..., at rms 0.0312 (the loudest frame 0.1040)", which is what the lock's 0.06 is counted in (a
recording whose loudest frame is under it is nobody speaking to her); of the phrase the same two of the
1.4 s the lock is given, and the wake word's level. For a question they are of what follows the phrase,
which is the recording the listener's line is of.

What it writes, in ~/voice_kept/numbers/ on the board, outside the tree, which an update replaces: a line a try, with numbers
only (which of the tool's lines was asked for is its number in the tool's list), and the table, both anew after every try, so a session that is ended in any way has left what it
had. No word that was said is written anywhere: what is said is the tool's own lines. The voice this
board learned is read and never written.

With --keep DIR each try's sound is kept there, on the board, as the microphone gave it (every channel,
before the app's gain), named as measure_on_board.py names its own, and each piece of the room's talk
whole (`..._058_hr2_mic2.wav`: a minute of what two people said to each other). They are a person's
voice and people's talk: they stay on the board and are deleted there when the tuning is done. Kept sound is gone through again, with
another gain of the app's or another number for the wake word, and nobody at the puck:

  ~/aura-env-*/bin/python tools/voice/session.py --again ~/voice_kept/numbers/session_....csv --keep ~/voice_kept/session

A folder of tries kept before there was a session (measure_on_board.py --keep: `..._07_hl1_mic2.wav`)
is gone through the same way, who said what and where read off each file's name and where the
listener's recording would have begun found again with the speech detector:

  ~/aura-env-*/bin/python tools/voice/session.py --again ~/voice_kept

The table of one session or of several together, on any machine:

  python3 tools/voice/session.py --table ~/voice_kept/numbers/session_*.csv
"""
from __future__ import annotations

import argparse
import collections
import csv
import math
import os
import re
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

OUT_DIR = Path.home() / "voice_kept" / "numbers"     # an update replaces the tree, and what was written in it
STEP = 1280                         # the wake word's: 80 ms (speech/wake_word.py, FRAME_SAMPLES)
LEVEL_STEPS = 20                    # and the level in its line is the loudest sample of this many (LEVEL_FRAMES)
PHRASE_FRAMES = 44                  # the listener's: what the lock is given of the wake phrase, 1.4 s
SCORED_FROM_S = 0.2                 # of speech: less has no score here
CLOSE_FROM = 0.2                    # the wake word's: from here its log has a score as close to the phrase (LOG_FROM)
WENT_ON_STEPS = 8                   # and after a wake it is run on for this many steps, then begins from silence (WENT_ON_FRAMES)

# What is in force, in the app (tests/aura/test_voice_session.py holds these to it).
WAKE_NEEDS = 0.54                                   # speech/wake_word.py, THRESHOLD
TELLS_FROM_S = 0.4                                  # boot/lock.py: with less speech nothing is told
NEEDS = ((1.0, 0.40), (TELLS_FROM_S, 0.22))         # boot/lock.py: by how much speech
PAGE_FROM_S, PAGE_NEEDS = 1.0, 0.50                 # the lock's page: boot/enrollment.py, core/config.py
NO_TRY_UNDER_S = 0.2                                # boot/lock.py: a recording with less of a voice in it is a knock at her lock's page,
NO_TRY_FAINTER_THAN = 0.06                          # and one whose loudest frame is under this is nobody speaking to her

WHO = {"h": "HER OWNER", "o": "THE OTHER PERSON", "m": "A LOUDSPEAKER"}     # m: only in tries kept by measure_on_board.py
WHOSE = {"h": "his", "o": "the other's", "m": "a loudspeaker's"}
WHAT = {"w": "the wake phrase alone", "q": "the phrase and a question", "n": "a reply of one word",
        "s": "a short sentence", "l": "a long sentence", "k": "a sentence, as to her lock's page",
        "t": "a sentence to be written down"}
PHRASED = ("w", "q")                # what begins with the wake phrase
RANGE = {"1": "at arm's length", "2": "across the room", "3": "far"}
WHERE = {"1": "half a metre to a metre from the puck",
         "2": "three or four metres from it",
         "3": "the far end of the room or the next room's door: as far as you would still speak to her"}
HINT = {"w": "the phrase and nothing after it", "q": "in one breath, as you would ask her",
        "n": "", "s": "", "l": "", "k": "as you would say it to open her",
        "t": "at your usual speed and loudness, as you would ask her: not slowly"}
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
    # No figures and no names, which can be written two ways. The same five at each gain.
    "t": ("What do you know about the game we played last weekend?",
          "How much did I spend on groceries and fuel last month?",
          "When does my car insurance renew and what will it cost?",
          "Can you remind me which documents I sent you this morning?",
          "Tell me what the plumber said about fixing the kitchen sink."),
}
# How much speech the lock's model has to find in a try for it to be what was asked for (seconds).
FITS = {"w": (0.25, 1.6), "q": (1.2, None), "n": (0.15, 1.3), "s": (0.5, 3.0), "l": (1.8, None), "k": (0.8, None), "t": (1.2, None)}
ASKS_AT_MOST = 3                    # a thing that does not fit is asked for this often, and then left out

# The room's part: nobody speaks to her. A piece is a minute of talk; in the lines it leaves, what is
# said of the piece itself, of each place in it where the wake word came near or went off, and of each
# recording the listener would have made of it.
ROOM, NEAR, RECORDED = "r", "rw", "rr"
TALKS = {"h": "HER OWNER talks", "o": "THE OTHER PERSON talks", "b": "BOTH talk"}
TALKING = {"h": "her owner talking", "o": "the other person talking", "b": "both talking"}
TALK = {"h": "Tell the other person what you did today, as you would. The other only listens.",
        "o": "Tell her owner what you did today, as you would. He only listens.",
        "b": "Talk to each other as you would, the television on if it would be."}
ROOMS = {"short": (("h", "2"), ("o", "2")), "full": (("h", "2"), ("o", "2"), ("b", "2"))}
ROOM_S = 60.0                       # a piece
SECONDS_A_PIECE_MORE = 10.0         # reading what is asked, and working the piece out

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
AT_ANOTHER_GAIN = {("h", "1"): {"w": 4, "t": 5}, ("h", "2"): {"w": 4, "t": 5}}
SECONDS_A_TRY, SECONDS_A_PLACE = 8.0, 20.0
WAITS_S = 20.0                      # with nobody speaking, what is to be said is shown again


# --- What is asked ---------------------------------------------------------------------------------

def plan(kind: str = "short", who: str = "ho", also_at_mic_gain: float | None = None, room_s: float = ROOM_S,
         things: bool = True) -> list:
    """What the session asks, in its order: place by place, at each her owner and then the other; then
    the room's own talk, a piece of `room_s` seconds for each who talks (none at 0). With
    `also_at_mic_gain` her owner ends each of his places with the sentences to be written down, and says
    the phrase and the same sentences there again at that gain. Without `things` it is the room's part alone."""
    steps, said = [], collections.Counter()

    def one(speaker: str, where: str, counts: dict, mic_gain=None) -> None:
        for what, count in counts.items():
            if what == "t":
                said[what] = 0          # the same sentences at each gain and place
            for _ in range(count):
                line = said[what] % len(WORDS[what])
                said[what] += 1
                steps.append({"who": speaker, "what": what, "range": where, "words": WORDS[what][line], "line": line,
                              "mic_gain": mic_gain})

    if things:
        for (speaker, where), counts in PLANS[kind].items():
            if speaker not in who:
                continue
            other = AT_ANOTHER_GAIN.get((speaker, where)) if also_at_mic_gain is not None else None
            one(speaker, where, {**counts, "t": other["t"]} if other else counts)
            if other:
                one(speaker, where, other, also_at_mic_gain)
    if room_s:
        for talks, where in ROOMS[kind]:
            if all(speaker in who for speaker in ("ho" if talks == "b" else talks)):
                steps.append({"who": talks, "what": ROOM, "range": where, "words": TALK[talks], "mic_gain": None,
                              "seconds": float(room_s)})
    return steps


def place(step: dict) -> tuple:
    """Where a thing is said and by whom: it waits for Enter when this changes. The room's pieces at one
    place are one, whoever talks: both sit there."""
    return ROOM if step["what"] == ROOM else step["who"], step["range"], step.get("mic_gain")


def lasts(steps: list) -> float:
    """About how many minutes a session of these takes."""
    places = len({place(step) for step in steps})
    pieces = [step for step in steps if step["what"] == ROOM]
    return ((len(steps) - len(pieces)) * SECONDS_A_TRY + places * SECONDS_A_PLACE
            + sum(step["seconds"] + SECONDS_A_PIECE_MORE for step in pieces)) / 60.0


def the_plan_said(steps: list) -> list:
    pieces = [step for step in steps if step["what"] == ROOM]
    asked = ([f"{len(steps) - len(pieces)} things to say"] if len(steps) > len(pieces) else []) \
        + ([f"{len(pieces)} pieces of the room's own talk"] if pieces else [])
    lines = [f"{' and '.join(asked) or 'Nothing to say'}, about {lasts(steps):.0f} minutes:"]
    for at in dict.fromkeys(place(step) for step in steps):
        here = [step for step in steps if place(step) == at]
        if at[0] == ROOM:
            lines.append(f"  THE ROOM, nobody speaking to her, {RANGE[at[1]]} ({len(here)}): "
                         + ", ".join(f"{TALKING[step['who']]} for {step['seconds']:.0f} s" for step in here))
            continue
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

def how_loud(voice: np.ndarray, said, first: int, last: int) -> tuple:
    """How loud the listener's frames `first` to `last` of a sound were, as its line says it of a
    recording (speech/listener.py, `_what_it_held`): for how long the speech detector heard a voice in
    them (at what a recording begins at), the level where it heard one (rms, of full scale), the loudest
    frame, and the level where it heard none. `said` is what the detector said of each frame of `voice`;
    without it there is the loudest frame alone."""
    last = min(last, len(voice) // PERIOD, len(said) if said is not None else last)
    if last <= first:
        return None, None, None, None
    frames = voice[first * PERIOD:last * PERIOD].astype(np.float64).reshape(-1, PERIOD)
    level = np.sqrt(np.mean(frames ** 2, axis=1))
    loudest = round(float(level.max()), 4)
    if said is None:
        return None, None, loudest, None
    voiced = np.asarray(said[first:last], dtype=np.float64) >= BEGINS_AT

    def of(which: np.ndarray):
        return round(float(np.sqrt(np.mean(level[which] ** 2))), 4) if which.any() else None

    return round(float(voiced.sum()) * PERIOD / RATE, 2), of(voiced), loudest, of(~voiced)


def _told(speech_of, embed, profiles):
    """What the lock makes of a piece of sound: how much speech its model finds, and how like the likest
    of the voices she learned it is (nothing, for next to no speech)."""
    def told(piece: np.ndarray) -> tuple:
        speech = speech_of(piece)
        if len(speech) < SCORED_FROM_S * RATE:
            return round(len(speech) / RATE, 2), None
        numbers = embed(speech)
        return round(len(speech) / RATE, 2), round(max(like(numbers, profile) for profile in profiles), 3)
    return told


def _level_at(voice: np.ndarray, step: int) -> float:
    """The level the wake word's line has with a score: the loudest sample of the 1.6 s that end there."""
    return round(float(np.abs(voice[max(0, step + 1 - LEVEL_STEPS) * STEP:(step + 1) * STEP]).max()), 2)


def _the_phrase_at(voice: np.ndarray, step: int) -> slice:
    """What the lock is given of a phrase the wake word reports at `step`: the 1.4 s that end with the
    listener's frame it is reported in."""
    end = min(len(voice), math.ceil((step + 1) * STEP / PERIOD) * PERIOD)
    return slice(max(0, end - PHRASE_FRAMES * PERIOD), end)


def figures(voice: np.ndarray, begins: int, given: np.ndarray, wake_scores, what: str, speech_of, embed,
            profiles, gain: float = 1.0, wake_needs: float = WAKE_NEEDS, said=None) -> dict:
    """One try's numbers. `voice` is its sound as the wake word and the lock are given it (mono float32,
    the app's gain on it), `begins` the sample at which the listener's recording of it would begin,
    `given` the speech channel as the microphone gave it (16-bit), `wake_scores` the wake word's score at
    each of its steps over the try. `speech_of(sound)` is the speech the lock's model finds and
    `embed(speech)` its numbers; `profiles` are the voices she learned (the lock takes the likest).
    `said` is what the app's speech detector said of each of the listener's frames of `voice`: with it
    the try has how loud it reached her as the listener's line says it of a recording, counted from the
    frame the recording begins to read at (after the phrase, where there is one), and of the phrase the
    same of the 1.4 s the lock is given."""
    told = _told(speech_of, embed, profiles)
    row = {"sound_s": round((len(voice) - begins) / RATE, 2), "begins": int(begins),
           "wake_score": None, "wake_level": None, "woke": None, "phrase_speech_s": None, "phrase_score": None,
           "phrase_rms": None, "phrase_loudest": None}
    row["speech_s"], row["score"] = told(voice[begins:])
    heard = slice(begins, len(voice))
    reads_from = (begins + int(THE_LISTENERS_BEFORE_S * RATE)) // PERIOD     # what it had before is not in its line
    if what in PHRASED and len(wake_scores):
        over = [step for step, score in enumerate(wake_scores) if score >= wake_needs]
        at = over[0] if over else int(np.argmax(wake_scores))
        row["wake_score"] = round(float(max(wake_scores)), 3)
        row["woke"] = 1 if over else 0
        row["wake_level"] = _level_at(voice, at)
        heard = _the_phrase_at(voice, at)
        row["phrase_speech_s"], row["phrase_score"] = told(voice[heard])
        _, row["phrase_rms"], row["phrase_loudest"], _ = how_loud(voice, said, heard.start // PERIOD, heard.stop // PERIOD)
        reads_from = heard.stop // PERIOD
        if what == "q":
            row["speech_s"], row["score"] = told(voice[heard.start:])
    row["voiced_s"], row["voice_rms"], row["loudest"], _ = how_loud(voice, said, reads_from, len(voice) // PERIOD)
    row.update(levels(given[heard], gain))      # of the phrase where there is one: that is what the wake word scored
    recording = levels(given[heard.stop if what == "q" and len(wake_scores) else begins:], gain)
    row["rec_peak"], row["rec_rail_pct"] = recording["mic_peak"], recording["mic_rail_pct"]
    return row


def before_the_gain(given: np.ndarray, begins: int = 0) -> dict:
    """The microphone's second channel, which its gain does not touch: whether the sound was at full
    scale before that gain."""
    if given.ndim < 2 or given.shape[1] < 2:
        return {}
    found = levels(given[begins:, 1], 1.0)
    return {"before_peak": found["mic_peak"], "before_rail_pct": found["mic_rail_pct"]}


def room_events(wake_scores, wake_needs: float = WAKE_NEEDS) -> list:
    """Where the wake word came near or went off in a piece of the room's talk, as the app's log would
    have it (speech/wake_word.py): (the step, the score, whether it wakes her). It goes off at the first
    step at or over what is needed, and the score is the highest it went on to in the steps the app runs
    it on for; it came near where the score stood at CLOSE_FROM or more and fell under it again without
    having gone off, and the score is the highest of that stretch, at its own step."""
    events, near, step = [], None, 0
    while step < len(wake_scores):
        score = float(wake_scores[step])
        if score >= wake_needs:
            events.append((step, max([score] + [float(on) for on in wake_scores[step + 1:step + 1 + WENT_ON_STEPS]]), 1))
            near, step = None, step + 1 + WENT_ON_STEPS
            continue
        if score >= CLOSE_FROM:
            near = max(near or (0.0, 0), (score, step))
        elif near:
            events.append((near[1], near[0], 0))
            near = None
        step += 1
    if near:
        events.append((near[1], near[0], 0))
    return events


def recordings(said) -> list:
    """What the listener would have recorded of a piece had no wake phrase been needed, as a try is
    taken: (the frame a recording begins to read at, the frame it ends before). It begins when the
    detector has heard speech for BEGINS_FRAMES frames in a row and ends after a second of silence, or
    when it is as long as a recording may be."""
    made, in_a_row, frame = [], 0, 0
    while frame < len(said):
        in_a_row = in_a_row + 1 if said[frame] >= BEGINS_AT else 0
        frame += 1
        if in_a_row < BEGINS_FRAMES:
            continue
        first, silent = frame, 0
        while frame < len(said):
            silent = 0 if said[frame] >= SILENT_UNDER else silent + 1
            frame += 1
            if silent * PERIOD / RATE >= ENDS_AFTER_S or (frame - first) * PERIOD / RATE >= LONGEST_S:
                break
        made.append((first, frame))
        in_a_row = 0
    return made


def the_room(voice: np.ndarray, given: np.ndarray, said, wake_scores, speech_of, embed, profiles,
             gain: float = 1.0, wake_needs: float = WAKE_NEEDS) -> dict:
    """A piece of the room's talk, nobody speaking to her: its numbers, and in `_events` a line for each
    place where the wake word came near or went off (NEAR: its score and level, what the lock makes of
    the 1.4 s that end there, and how loud they were) and for each recording the listener would have
    made of it (RECORDED: the lock's score and how loud it was). `voice`, `given`, `said` and the rest
    are as for a try; `wake_scores` are the wake word's over the whole piece, run as the app runs it."""
    told = _told(speech_of, embed, profiles)
    piece = {"sound_s": round(len(voice) / RATE, 2)}
    piece["voiced_s"], piece["voice_rms"], piece["loudest"], piece["rest_rms"] = how_loud(voice, said, 0, len(voice) // PERIOD)
    piece.update(levels(given, gain))
    events = []
    for step, score, woke in room_events(wake_scores, wake_needs):
        heard = _the_phrase_at(voice, step)
        event = {"what": NEAR, "at_s": round(heard.stop / RATE, 1), "wake_score": round(score, 3), "woke": woke,
                 "wake_level": _level_at(voice, step)}
        event["phrase_speech_s"], event["phrase_score"] = told(voice[heard])
        _, event["phrase_rms"], event["phrase_loudest"], _ = how_loud(voice, said, heard.start // PERIOD, heard.stop // PERIOD)
        event.update(levels(given[heard], gain))
        events.append(event)
    for first, last in recordings(said):
        begins = max(0, first * PERIOD - int(THE_LISTENERS_BEFORE_S * RATE))
        event = {"what": RECORDED, "at_s": round(begins / RATE, 1), "begins": begins,
                 "sound_s": round((last * PERIOD - begins) / RATE, 2)}
        event["speech_s"], event["score"] = told(voice[begins:last * PERIOD])
        event["voiced_s"], event["voice_rms"], event["loudest"], _ = how_loud(voice, said, first, last)
        event.update(levels(given[begins:last * PERIOD], gain))
        events.append(event)
    piece["_events"] = events
    return piece


def a_try(read, detector, gain: float, typed=lambda: None, gives_up_after_s: float | None = None):
    """Wait for somebody to speak and record until a second of silence, as the listener records. Returns
    the sound as the lock is given it, the sample at which the listener's recording would begin, the
    sound as the microphone gave it (every channel, before the app's gain), and what the detector said of
    each period of it; or what was typed meanwhile
    ("again", "skip", "quit": only while nobody speaks); or None when nobody has spoken for
    `gives_up_after_s`. `read()` is one period of the microphone; `detector(voice)` says how likely it is
    speech, and `detector.reset()` has it forget what it heard."""
    before = collections.deque(maxlen=int(KEPT_BEFORE_S * RATE / PERIOD))
    given_before = collections.deque(maxlen=before.maxlen)
    said_before = collections.deque(maxlen=before.maxlen)
    in_a_row, recording, given, said, silent, waited, begins = 0, None, None, None, 0, 0, 0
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
            said_before.append(speech)
            in_a_row = in_a_row + 1 if speech >= BEGINS_AT else 0
            waited += 1
            if in_a_row >= BEGINS_FRAMES:
                recording, given, said, silent = list(before), list(given_before), list(said_before), 0
                begins = max(0, len(recording) * PERIOD - int(THE_LISTENERS_BEFORE_S * RATE))
            elif gives_up_after_s is not None and waited * PERIOD / RATE >= gives_up_after_s:
                detector.reset()
                return None
        else:
            recording.append(voice)
            given.append(frames.copy())
            said.append(speech)
            silent = 0 if speech >= SILENT_UNDER else silent + 1
            if silent * PERIOD / RATE >= ENDS_AFTER_S or len(recording) * PERIOD / RATE >= LONGEST_S:
                detector.reset()
                return np.concatenate(recording), begins, np.concatenate(given), said


def a_piece(read, detector, gain: float, seconds: float, typed=lambda: None, left=lambda seconds: None):
    """Listen for `seconds`, whatever is said or not said: a piece of the room's talk. Returns the sound
    as the lock is given it, the sound as the microphone gave it (every channel, before the app's gain)
    and what the detector said of each period; or what was typed meanwhile ("again", "skip", "quit").
    `left(seconds)` is called each quarter of a minute with how long it still listens."""
    voice, given, said = [], [], []
    periods = int(round(seconds * RATE / PERIOD))
    detector.reset()
    for period in range(periods):
        frames = read()
        mono = np.clip(frames[:, 0].astype(np.float32) / 32768.0 * gain, -1.0, 1.0)
        said.append(detector(mono))
        voice.append(mono)
        given.append(frames.copy())
        line = typed()
        command = command_of(line) if line is not None else None
        if command:
            detector.reset()
            return command
        still = (periods - period - 1) * PERIOD / RATE
        if period and still >= 5.0 and int(still // 15) != int((still + PERIOD / RATE) // 15):
            left(15.0 * (int(still // 15) + 1))
    detector.reset()
    return np.concatenate(voice), np.concatenate(given), said


def detected(detector, voice: np.ndarray) -> list:
    """What the detector says of each period of a kept sound, heard from its beginning."""
    detector.reset()
    said = [detector(voice[start:start + PERIOD]) for start in range(0, len(voice) - PERIOD + 1, PERIOD)]
    detector.reset()
    return said


def begins_in(said) -> int:
    """The sample at which the listener's recording of a kept try would begin, found again as a try is
    taken: where the detector has heard speech for BEGINS_FRAMES periods in a row, less what the listener
    has from before. 0 for a sound in which it heard none."""
    made = recordings(said)
    return max(0, made[0][0] * PERIOD - int(THE_LISTENERS_BEFORE_S * RATE)) if made else 0


# --- The session -------------------------------------------------------------------------------------

def asks(step: dict, number: int, of: int) -> str:
    if step["what"] == ROOM:
        return (f"\n {number} of {of}   THE ROOM: {TALKS[step['who']]}, {RANGE[step['range']]}, for {step['seconds']:.0f} seconds. "
                f"Nobody speaks to her.\n     {step['words']}\n"
                "     Not her wake phrase. It listens from now, and beeps when the time is over.")
    hint = f"\n            ({HINT[step['what']]})" if HINT[step["what"]] else ""
    return (f"\n {number} of {of}   {WHO[step['who']]}, {RANGE[step['range']]}\n"
            f"     say:   {step['words']}{hint}")


def _loud_said(row: dict, rms: str = "voice_rms", loudest: str = "loudest") -> str:
    if row.get(loudest) is None:
        return ""
    return (f"at rms {row[rms]:.3f}, " if row.get(rms) is not None else "") + f"the loudest frame {row[loudest]:.3f}"


def heard(row: dict) -> str:
    if row["what"] == ROOM:
        events = row.get("_events", ())
        near = [event for event in events if event["what"] == NEAR]
        made = [event for event in events if event["what"] == RECORDED]
        scores = [event["score"] for event in made if event.get("score") is not None]
        text = (f"     heard: {row['sound_s']:.0f} s of the room, a voice in it for {row.get('voiced_s') or 0.0:.0f} s"
                + (f" ({_loud_said(row)})" if row.get("loudest") is not None else ""))
        text += (f"; the wake word went off {sum(event['woke'] for event in near)} x and came near "
                 f"{sum(1 - event['woke'] for event in near)} x more"
                 + (f" (its highest {max(event['wake_score'] for event in near):.2f}, "
                    f"at a level of {max(near, key=lambda event: event['wake_score'])['wake_level']:.2f})" if near else ""))
        return text + (f"; {len(made)} recordings" + (f", the lock's highest {max(scores):.2f}" if scores else ""))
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
    loud = _loud_said(row, "phrase_rms", "phrase_loudest") if row["what"] == "w" else _loud_said(row)
    if loud:
        text += f"; {'the phrase ' if row['what'] == 'w' else 'after the phrase ' if row['what'] == 'q' else ''}{loud}"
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
        done = sum(1 for row in rows if "_step" in row)
        say(asks(step, done + 1, done + len(pending)))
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
            while "_step" not in rows[-1]:          # what a piece of the room held goes with the piece
                rows.pop()
            last = rows.pop()
            thrown(last)
            written(rows)
            pending.appendleft(last["_step"])
            asked = 0
            say(f"     Try {last['n']} is thrown out, and asked for again.")
            continue
        row, sound = got
        unfit = None if step["what"] == ROOM else fits(step["what"], row["speech_s"])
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
        row.update(n=taken, t=now(), who=step["who"], what=step["what"], range=step["range"], line=step.get("line"),
                   _step=step)
        rows.append(row)
        for event in row.get("_events", ()):
            event.update({field: row[field] for field in ("n", "t", "who", "range", "mic_gain", "app_gain") if field in row})
            rows.append(event)
        keep(row, sound)
        written(rows)
        pending.popleft()
        asked = 0
        say(heard(row) + "\a")
    return rows


# --- The table ---------------------------------------------------------------------------------------

def _spread(scores: list, digits: int = 2) -> str:
    scores = sorted(scores)
    return " / ".join(f"{score:.{digits}f}" for score in (scores[0], scores[len(scores) // 2], scores[-1]))


def _loud(here: list, rms: str = "voice_rms", loudest: str = "loudest", level: str | None = None) -> str:
    """How loud these reached her, to stand beside their scores; nothing for lines that do not say."""
    text = ""
    for name, column, digits in (("level", level, 2), ("the voice's rms", rms, 3), ("loudest frame", loudest, 3)):
        values = [row[column] for row in here if column and row.get(column) is not None]
        if values:
            text += f"   {name} {_spread(values, digits)}"
    return text


def needed(speech_s: float) -> float:
    return next((score for seconds, score in NEEDS if speech_s >= seconds), NEEDS[-1][1])


def taken_for_his(speech_s, score):
    """What the lock would say of a thing said to her open, as its numbers stand: True, False, or None
    for too little speech to tell by."""
    if score is None or speech_s is None or speech_s < TELLS_FROM_S:
        return None
    return score >= needed(speech_s)


def apart(to_her: list, room: list, name: str) -> str:
    """Whether a number of `name` parts what was said to her from the room's own talk: each is (the
    figure, where it is from)."""
    if not to_her or not room:
        return f"   -> {name}: there is nothing of {'the room' if to_her else 'what was said to her'} to hold it against"
    lowest, highest = min(to_her), max(room)
    if lowest[0] > highest[0]:
        return (f"   -> {name}: {(lowest[0] + highest[0]) / 2:.3f} parts them: the room's highest is {highest[0]:.3f} ({highest[1]}), "
                f"the lowest said to her {lowest[0]:.3f} ({lowest[1]})")
    return (f"   -> {name}: no number parts them: {sum(value <= highest[0] for value, _ in to_her)} of {len(to_her)} said to her "
            f"are no louder than the room's loudest ({highest[0]:.3f}, {highest[1]}), and {sum(value >= lowest[0] for value, _ in room)} "
            f"of {len(room)} of the room's as loud as the faintest said to her ({lowest[0]:.3f}, {lowest[1]})")


def a_knock(row: dict) -> bool:
    """A recording her lock's page takes for a knock: the detector heard a voice in it for next to no
    time after it began. A word said back to her is one, the word being over when the recording begins."""
    return row.get("voiced_s") is not None and row["voiced_s"] < NO_TRY_UNDER_S


def _talk(row: dict) -> str:
    return f"{TALKING.get(row['who'], row['who'])}, {RANGE.get(row['range'], row['range'])}"


def the_rooms_part(rows: list) -> list:
    """The table's part for the room's own talk."""
    pieces = [row for row in rows if row["what"] == ROOM]
    if not pieces:
        return []
    lines = [f"\nTHE ROOM, WITH NOBODY SPEAKING TO HER: {len(pieces)} pieces, {sum(row['sound_s'] for row in pieces):.0f} s"]
    groups = list(dict.fromkeys((row["who"], row["range"]) for row in pieces))

    def of(group: tuple, what: str) -> list:
        return [row for row in rows if row["what"] == what and (row["who"], row["range"]) == group]

    for group in groups:
        here = of(group, ROOM)
        rest = [row["rest_rms"] for row in here if row.get("rest_rms") is not None]
        lines.append(f"   {_talk(here[0])}: {sum(row['sound_s'] for row in here):.0f} s, a voice in it for "
                     f"{sum(row.get('voiced_s') or 0.0 for row in here):.0f} s" + _loud(here)
                     + (f"   the rest at rms {_spread(rest, 4)}" if rest else ""))
    lines.append(f"   The wake word in it ({WAKE_NEEDS:.2f} wakes her; from {CLOSE_FROM:.2f} the app's log has a score as close to the "
                 "phrase), and the lock, of the 1.4 s that end there:")
    for group in groups:
        near = of(group, NEAR)
        if not near:
            lines.append(f"      {_talk(of(group, ROOM)[0])}: it did not come near")
            continue
        went_off = [row for row in near if row["woke"]]
        lines.append(f"      {_talk(near[0])}: went off {len(went_off)} x, came near {len(near) - len(went_off)} x more   "
                     f"score {_spread([row['wake_score'] for row in near])}" + _loud(near, "phrase_rms", "phrase_loudest", "wake_level"))
        told = [row for row in near if taken_for_his(row.get("phrase_speech_s"), row.get("phrase_score")) is not None]
        lines.append("         the lock: " + (f"n {len(told)}   {_spread([row['phrase_score'] for row in told])}, "
                                              f"{sum(taken_for_his(row['phrase_speech_s'], row['phrase_score']) for row in told)} "
                                              f"of them his by what a phrase needs now" if told else "none it could tell by")
                     + f"; too little speech to tell by: {len(near) - len(told)}")
        for row in went_off:
            his = taken_for_his(row.get("phrase_speech_s"), row.get("phrase_score"))
            lines.append(f"         went off {row['at_s']:.0f} s in: score {row['wake_score']:.2f}, level {row['wake_level']:.2f}; the lock "
                         + ("had too little speech to tell by: she wakes" if his is None else
                            f"{row['phrase_score']:.2f} of {row['phrase_speech_s']:.1f} s of speech: "
                            + ("his by its number, she wakes" if his else "not his, and where only his voice wakes her nothing comes of it")))
    lines.append("   What the listener would have recorded of it, had no phrase been needed (after an answer of hers; at her lock's page):")
    for group in groups:
        made = of(group, RECORDED)
        if not made:
            lines.append(f"      {_talk(of(group, ROOM)[0])}: nothing")
            continue
        told = [row for row in made if taken_for_his(row.get("speech_s"), row.get("score")) is not None]
        lines.append(f"      {_talk(made[0])}   n {len(made):2}" + (f"   the lock {_spread([row['score'] for row in told])}" if told else "")
                     + _loud(made))
        knocks = [row for row in made if a_knock(row)]
        faint = [row for row in made if not a_knock(row) and row.get("loudest") is not None and row["loudest"] < NO_TRY_FAINTER_THAN]
        opens = [row for row in made if not a_knock(row) and row not in faint and row.get("score") is not None
                 and row["speech_s"] >= PAGE_FROM_S and row["score"] >= PAGE_NEEDS]
        lines.append(f"         as a reply {sum(taken_for_his(row['speech_s'], row['score']) for row in told)} of {len(made)} are his by "
                     f"its number; at her lock's page {len(knocks)} of {len(made)} are a knock (a voice for under {NO_TRY_UNDER_S:g} s), "
                     f"{len(faint)} under {NO_TRY_FAINTER_THAN:.2f} at the loudest (nobody speaking to her), and {len(opens)} would open her")
    return lines


def how_loud_it_reached_her(rows: list) -> list:
    """The table's part for loudness: what was said to her by who said it, where and what, against the
    room's own talk."""
    lines = ["\nHOW LOUD IT REACHED HER, of full scale, as the app's log counts it: the wake word's level is the loudest sample of "
             "the 1.6 s before;\nthe voice's rms and the loudest frame are the listener's, of a recording (of the phrase: of the 1.4 s "
             f"the lock is given). At her lock's page\na recording whose loudest frame is under {NO_TRY_FAINTER_THAN:.2f} is nobody "
             "speaking to her.", "   said to her:"]
    levels_to_her, frames_to_her, levels_of_the_room, frames_of_the_room, knocks = [], [], [], [], [0, 0]
    kinds = (("the phrase", lambda row: row["what"] in PHRASED, "phrase_rms", "phrase_loudest", "wake_level"),
             ("after the phrase", lambda row: row["what"] == "q", "voice_rms", "loudest", None),
             ("with no phrase", lambda row: row["what"] in WHAT and row["what"] not in PHRASED, "voice_rms", "loudest", None))
    for who in WHO:
        for where in RANGE:
            for name, is_one, rms, loudest, level in kinds:
                here = [row for row in rows if row["who"] == who and row["range"] == where and is_one(row)]
                said = _loud(here, rms, loudest, level)
                if not said:
                    continue
                lines.append(f"      {WHOSE[who]:12} {RANGE[where]:16} {name:17} n {len(here):2}{said}")
                at = f"{WHOSE[who]} {RANGE[where]}"
                levels_to_her += [(row[level], at) for row in here if level and row.get(level) is not None]
                frames_to_her += [(row[loudest], at) for row in here if level is None and row.get(loudest) is not None and not a_knock(row)]
                knocks[0] += sum(a_knock(row) for row in here if level is None)
    if len(lines) == 2:
        return []                       # lines written before a try said how loud it was
    lines.append("   not said to her (the room's part):")
    groups = list(dict.fromkeys((row["who"], row["range"]) for row in rows if row["what"] == ROOM))
    for group in groups:
        for name, what, rms, loudest, level in (("where the wake word came near or went off", NEAR, "phrase_rms", "phrase_loudest", "wake_level"),
                                               ("what the listener would have recorded", RECORDED, "voice_rms", "loudest", None)):
            here = [row for row in rows if row["what"] == what and (row["who"], row["range"]) == group]
            if here:
                lines.append(f"      {_talk(here[0])}: {name}   n {len(here):2}{_loud(here, rms, loudest, level)}")
                levels_of_the_room += [(row[level], _talk(row)) for row in here if level and row.get(level) is not None]
                frames_of_the_room += [(row[loudest], _talk(row)) for row in here
                                       if level is None and row.get(loudest) is not None and not a_knock(row)]
                knocks[1] += sum(a_knock(row) for row in here if level is None)
    if not groups:
        lines.append("      there is no piece of the room's talk in these")
    lines.append(apart(levels_to_her, levels_of_the_room, "the wake word's level, the phrase said to her against the room where it came near"))
    lines.append(apart(frames_to_her, frames_of_the_room, "a recording's loudest frame, what was said to her against what the room would have had recorded"))
    if any(knocks):
        lines.append(f"      (not among those: {knocks[0]} said to her and {knocks[1]} of the room's in which a voice was heard for under "
                     f"{NO_TRY_UNDER_S:g} s after the recording began. Her lock's page takes such a one for a knock, however loud: a word "
                     "said back to her is over when its recording begins)")
    return lines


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
    everything, rows = rows, [row for row in rows if row["what"] in WHAT]       # the room's own talk has its own part
    pieces = [row for row in everything if row["what"] == ROOM]
    gains = collections.Counter(row.get("mic_gain") for row in rows or pieces)
    usual = (rows or pieces)[0].get("mic_gain") if gains else None     # what the session began at
    lines = [f"{len(rows)} tries: " + ", ".join(
        f"{sum(1 for row in rows if row['who'] == who and row['range'] == where)} of {WHOSE[who]} {RANGE[where]}"
        for where in RANGE for who in WHO if any(row["who"] == who and row["range"] == where for row in rows))
        + (f"; and {len(pieces)} pieces of the room's own talk, {sum(row['sound_s'] for row in pieces):.0f} s" if pieces else "")]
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
        lines.append("      What the room scores with nobody saying the phrase is in the room's part, below."
                     if pieces else
                     "      What the room scores with nobody saying the phrase is in a session's part for the room, and these "
                     "have none: the app's log has it (its \"Close to the wake phrase\" lines).")

    at_the_usual = [row for row in rows if row.get("mic_gain") == usual]
    if len(gains) > 1:
        lines.append(f"\n(The lock's numbers below are of the tries with the microphone's own gain at "
                     f"{'what it was' if usual is None else format(usual, 'g')}, as the voice was learned.)")

    def a_place(title: str, of: list, seconds: str, column: str, needs_now, rms: str = "voice_rms", loudest: str = "loudest") -> None:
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
                lines.extend(parted(*by_where(here, column, lambda here: _loud(here, rms, loudest))))

    def needed_now(least: float) -> str:
        return f"{needed(least):.2f} needed now"

    a_place("THE WAKE PHRASE, BY THE LOCK: the 1.4 s the app gives it when the wake word reports the phrase",
            [row for row in at_the_usual if row["what"] in PHRASED], "phrase_speech_s", "phrase_score", needed_now,
            "phrase_rms", "phrase_loudest")
    a_place("WHAT FOLLOWS THE PHRASE, BY THE LOCK: the phrase and the question together (how loud: what follows the phrase)",
            [row for row in at_the_usual if row["what"] == "q"], "speech_s", "score", needed_now)
    a_place("SAID WITH NO WAKE PHRASE, BY THE LOCK: a reply to her, and what is said to her lock's page",
            [row for row in at_the_usual if row["what"] not in PHRASED], "speech_s", "score",
            lambda least: needed_now(least) + " of a reply; at her lock's page "
            + (f"{PAGE_NEEDS:.2f}" if least >= PAGE_FROM_S else "it is not compared"))
    of_the_room = [row for row in everything if row["what"] in (ROOM, NEAR, RECORDED) and row.get("mic_gain") == usual]
    lines.extend(the_rooms_part(of_the_room))
    lines.extend(how_loud_it_reached_her(at_the_usual + of_the_room))
    lines.extend(at_each_gain(rows))
    return lines


def at_each_gain(rows: list) -> list:
    """The table's part for the microphone's own gain: the same sentences at each gain, by where."""
    of = [row for row in rows if row["what"] == "t"]
    if not of:
        return []
    lines = ["\nTHE MICROPHONE'S OWN GAIN: the same sentences at each gain (tools/voice/written.py says how they were written)"]
    for where in RANGE:
        for gain in dict.fromkeys(row.get("mic_gain") for row in of if row["range"] == where):
            here = [row for row in of if row["range"] == where and row.get("mic_gain") == gain]
            text = f"   {RANGE[where]:16} gain {'?' if gain is None else format(gain, 'g'):>3}   n {len(here):2}" + _loud(here)
            for name, column in (("loudest sample", "rec_peak"), ("% at its full scale", "rec_rail_pct"),
                                 ("% before the gain", "before_rail_pct"), ("the lock", "score")):
                values = [row[column] for row in here if row.get(column) is not None]
                if values:
                    text += f"   {name} {_spread(values)}"
            lines.append(text)
    return lines


FIELDS = ["n", "t", "who", "what", "range", "sound_s", "begins", "speech_s", "score", "wake_score", "wake_level", "woke",
          "phrase_speech_s", "phrase_score", "mic_gain", "app_gain", "mic_peak", "mic_rms", "mic_rail_pct", "app_cut_pct",
          "voiced_s", "voice_rms", "loudest", "phrase_rms", "phrase_loudest", "rest_rms", "at_s",
          "line", "rec_peak", "rec_rail_pct", "before_peak", "before_rail_pct", "lost"]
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


KEPT_NAME = re.compile(r"_(\d+)_([a-z])([a-z])([123])(?:_mic([0-9.]+?))?\.wav$")


def kept_tries(folder: Path) -> tuple:
    """The tries a folder of kept sound holds, by their names alone, for a folder that has no session's
    lines with it: each as a line with its file, and where its recording begins not known. And how many
    sound files there are that it does not know for a try."""
    rows, others = [], 0
    for file in sorted(Path(folder).glob("*.wav")):
        name = KEPT_NAME.search(file.name)
        if name and (name[3] in WHAT and name[2] in WHO or name[3] == ROOM and name[2] in TALKS):
            rows.append({"n": float(name[1]), "t": None, "who": name[2], "what": name[3], "range": name[4],
                         "mic_gain": float(name[5]) if name[5] else None, "begins": None, "_file": file})
        else:
            others += 1
    return rows, others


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


def _wake_run(wake, voice: np.ndarray, wake_needs: float = WAKE_NEEDS) -> list:
    """The wake word's score at each of its steps over a piece of the room's talk, run as the app runs
    it: on and on from silence, and after a step at or over what is needed for WENT_ON_STEPS more and
    then from silence again (speech/wake_word.py)."""
    wake._memory = wake._memory_after_silence
    scores, since = [], None
    for start in range(0, len(voice) - STEP + 1, STEP):
        scores.append(float(wake._score(voice[start:start + STEP])))
        if since is not None:
            since += 1
            if since >= WENT_ON_STEPS:
                wake._memory, since = wake._memory_after_silence, None
        elif scores[-1] >= wake_needs:
            since = 0
    return scores


def _again(options) -> int:
    """Kept sound, gone through again: the same tries and pieces of the room, with another gain of the
    app's or another number for the wake word, and with how loud each was whether or not the session
    said so when it was made. Given a folder in place of a session's lines, the tries are what the
    files' names say they are."""
    import wave
    models = _the_models()
    if models is None:
        return 1
    speech_of, embed, profiles, detector, wake = models
    from core.config import MIC_GAIN
    gain = options.app_gain if options.app_gain is not None else MIC_GAIN
    wake_needs = options.wake_needs if options.wake_needs is not None else WAKE_NEEDS
    if options.again.is_dir():
        were, others = kept_tries(options.again)
        print(f"{len(were)} kept tries in {options.again} by their names" + (f"; {others} sound files there are no try's" if others else ""),
              file=sys.stderr)
    else:
        were = [was for was in read([options.again]) if was["what"] not in (NEAR, RECORDED)]
    rows = []
    for was in were:
        found = [was["_file"]] if "_file" in was else \
            sorted(options.keep.glob(f"*_{int(was['n']):03d}_{was['who']}{was['what']}{was['range']}*.wav"))
        if not found:
            print(f"try {int(was['n'])}: its sound is not in {options.keep}", file=sys.stderr)
            continue
        with wave.open(str(found[-1]), "rb") as file:
            given = np.frombuffer(file.readframes(file.getnframes()), dtype="<i2").reshape(-1, file.getnchannels())
        voice = np.clip(given[:, 0].astype(np.float32) / 32768.0 * gain, -1.0, 1.0)
        said = detected(detector, voice)
        if was["what"] == ROOM:
            row = the_room(voice, given[:, 0], said, _wake_run(wake, voice, wake_needs), speech_of, embed, profiles, gain, wake_needs)
        else:
            begins = int(was["begins"]) if was.get("begins") is not None else begins_in(said)
            row = figures(voice, begins, given[:, 0], _wake_scores(wake, voice), was["what"], speech_of, embed,
                          profiles, gain, wake_needs, said)
            row.update(before_the_gain(given, begins), line=was.get("line"))
        row.update({field: was[field] for field in ("n", "t", "who", "what", "range", "mic_gain")}, app_gain=gain)
        rows.append(row)
        for event in row.get("_events", ()):
            event.update({field: row[field] for field in ("n", "t", "who", "range", "mic_gain", "app_gain")})
            rows.append(event)
    print("\n".join(table(rows)))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--short", action="store_const", dest="kind", const="short", default="short",
                        help="57 things to say and two minutes of the room's own talk, about twelve minutes for two people "
                             "(this, when nothing is said)")
    parser.add_argument("--full", action="store_const", dest="kind", const="full",
                        help="131 things to say and three minutes of the room, about twenty-three minutes, at three ranges")
    parser.add_argument("--room", metavar="SECONDS", type=float, default=ROOM_S,
                        help=f"how long each piece of the room's own talk is ({ROOM_S:.0f}); 0 for a session without it")
    parser.add_argument("--room-alone", action="store_true", help="the room's own talk and nothing to say")
    parser.add_argument("--who", choices=("ho", "h", "o"), default="ho", help="both (ho), her owner alone (h) or the other person alone (o)")
    parser.add_argument("--also-at-mic-gain", metavar="N", type=float,
                        help=f"her owner says five sentences at each of two places, and the phrase and those sentences again with the "
                             f"microphone's own gain ({MIC_GAIN_SETTING}) at this")
    parser.add_argument("--keep", metavar="DIR", type=Path,
                        help="keep each try's sound in this folder, on the board, as the microphone gave it")
    parser.add_argument("--app-gain", metavar="N", type=float, help="the app's gain, in place of MIC_GAIN")
    parser.add_argument("--wake-needs", metavar="N", type=float, help="with --again: another number for the wake word")
    parser.add_argument("--plan", action="store_true", help="say what would be asked, and end (on any machine)")
    parser.add_argument("--table", metavar="CSV", nargs="+", type=Path,
                        help="listen to nothing: the table of these sessions' files together (on any machine)")
    parser.add_argument("--again", metavar="CSV", type=Path,
                        help="listen to nothing: go through a session's kept sound again (with --keep DIR); or, given a "
                             "folder of kept tries, those by their names")
    options = parser.parse_args()
    if options.table:
        print("\n".join(table(read(options.table))))
        return 0
    if options.room_alone and not options.room:
        parser.error("--room-alone with --room 0 is nothing at all")
    steps = plan(options.kind, options.who, options.also_at_mic_gain, options.room, not options.room_alone)
    if options.plan:
        print("\n".join(the_plan_said(steps)))
        return 0
    if options.again:
        if not options.keep and not options.again.is_dir():
            parser.error("--again wants --keep DIR: where the session's sound is")
        return _again(options)

    models = _the_models()
    if models is None:
        return 1
    speech_of, embed, profiles, detector, wake = models
    from core.config import MIC_GAIN
    stream = _microphone()
    lost = [0]

    def read_a_period():
        frames, overflowed = stream.read(PERIOD)
        lost[0] += bool(overflowed)
        return frames
    app_gain = options.app_gain if options.app_gain is not None else MIC_GAIN
    mic_gain_was = _mic_gain()
    mic_gain = [mic_gain_was]
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    print("\n".join(the_plan_said(steps)))
    print(f"The microphone's own gain {'not known' if mic_gain_was is None else format(mic_gain_was, 'g')}; the app's gain "
          f"{app_gain:g}; the voice this board learned; nothing is written to it.\n"
          "Say what is shown, wait for the beep, say the next. Typed at any time, then Enter:\n"
          "   -  the last try was not it (a noise, the wrong person): throw it out, and it is asked for again\n"
          "      (while a piece of the room's talk is listened to: begin the piece again)\n"
          "   s  leave this one out          q  end here: the table is of what there is", flush=True)

    def wait(step: dict) -> bool:
        wanted = step.get("mic_gain")
        to_be = wanted if wanted is not None else mic_gain_was      # a try of before that is asked for again: as it was
        if to_be is not None and (mic_gain[0] is None or abs(mic_gain[0] - to_be) > 1e-3):
            mic_gain[0] = _mic_gain(to_be)
            if mic_gain[0] is None or abs(mic_gain[0] - to_be) > 1e-3:
                print(f"\nThe microphone did not take {MIC_GAIN_SETTING} {to_be:g}: the session ends here.", flush=True)
                return False
        here = [other for other in steps if place(other) == place(step)]
        if step["what"] == ROOM:
            print(f"\n{'=' * 78}\n NOW: THE ROOM. Nobody speaks to her. Sit where you would sit and talk, "
                  f"{RANGE[step['range']].upper()} ({WHERE[step['range']]}).\n {len(here)} pieces of talk, "
                  f"about {lasts(here) - SECONDS_A_PLACE / 60:.0f} minutes; each begins when it is shown. Press Enter when in place.",
                  flush=True)
        else:
            print(f"\n{'=' * 78}\n NOW: {WHO[step['who']]}, {RANGE[step['range']].upper()} ({WHERE[step['range']]})"
                  + (f"\n The microphone's own gain is at {wanted:g} for this." if wanted is not None else "")
                  + f"\n {len(here)} things to say here, about {len(here) * SECONDS_A_TRY / 60:.0f} minutes. Press Enter when in place.",
                  flush=True)
        try:
            return command_of(input()) != "quit"
        except EOFError:
            return False

    def take(step: dict):
        _settled(read_a_period)
        lost[0] = 0
        if step["what"] == ROOM:
            got = "again"
            while got == "again":           # typed while it listened: this piece, from its beginning
                got = a_piece(read_a_period, detector, app_gain, step["seconds"], _typed,
                              lambda seconds: print(f"     ... {seconds:.0f} s more", flush=True))
                if got == "again":
                    print("     The piece is begun again: it listens from now.", flush=True)
                    _settled(read_a_period)
            if isinstance(got, str):
                return got
            voice, given, said = got
            print("     That is it: thank you. (It is worked out, some seconds.)\a", flush=True)
            row = the_room(voice, given[:, 0], said, _wake_run(wake, voice), speech_of, embed, profiles, app_gain)
        else:
            got = a_try(read_a_period, detector, app_gain, _typed, WAITS_S)
            if got is None or isinstance(got, str):
                return got
            voice, begins, given, said = got
            row = figures(voice, begins, given[:, 0], _wake_scores(wake, voice), step["what"], speech_of, embed, profiles,
                          app_gain, said=said)
            row.update(before_the_gain(given, begins))
        row.update(mic_gain=mic_gain[0], app_gain=app_gain, lost=lost[0])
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
    kept = sum(1 for row in rows if row["what"] not in (NEAR, RECORDED))
    print(f"\nwrote {OUT_DIR / f'session_{stamp}.csv'} and its .txt"
          + (f"; the sound of {kept} tries and pieces is in {options.keep}" if options.keep else "")
          + "\nStart the app again:  sudo systemctl start aura4.service", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
