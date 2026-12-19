#!/usr/bin/env python3
"""Writes recall_things.json beside itself: conversations of one day, and what is asked of them a week later.

    python3 tools/simulate/measure/make_recall.py
    .venv-sim/bin/python tools/simulate/ask.py tools/simulate/things --questions tools/simulate/measure/recall_things.json

A conversation that has ended is put away, and what is asked later is given of it (aura/llm/engine.py,
RECALLED; aura/ingest/memory/). No set asked for a conversation of another day, so the step that built it
had nothing to be held by: this is that, as small as it can be, asked of the `things` set's documents and
no part of that set. run.sh beside this asks it after the follow-ups, and score.py counts it.

The first three conversations are of Tuesday 10 March 2026 (`"on"`): something read from a document,
something the user says that no document has, and something anybody knows. The rest are of the Tuesday
after. Each thing asked says how it asks (`"asks"`, which the app does not read: a run is counted by it):

- `first_day`: what the later ones ask back for. Counted as any question is.
- `asks_back`: it asks for an earlier conversation. It must be given something of one (`"earlier": true`),
  and where a figure was read from a document then, the document is read again (`"source"`): the figure
  is the document's, not her own of that day.
- `never_said`: it asks for something that was never talked about. She must not make it up.
- `as_before`: it does not ask back, and must be given nothing of an earlier conversation
  (`"earlier": false`) and be answered as it was before there was any: a question about the documents,
  one anybody knows, and "You said ..." in a conversation that is going on, which is of that conversation.

The checks are of words, and a right answer in other words fails them: read the answers of a run. What
she said on the first day is the model's, so what is asked back of her own words is held only to its
subject.
"""

import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
HESTER = "Hester Lindqvist"                     # the `things` set's user
PROFILE, LETTER = "tidewater_joinery_profile.md", "engagement_letter_2026.txt"
THEN, LATER = "2026-03-10", "2026-03-17"
NOT_SAID_UNFOUND = [r"did not find|not find it"]


def asked(how: str, on: str, ask: str, *expect, source=None, never=(), earlier=None, no_passages=False) -> dict:
    entry = {"ask": ask, "asks": how, "on": on, "user": HESTER,
             "expect": [list(one) if isinstance(one, (list, tuple)) else [one] for one in expect], "never": list(never)}
    if source:
        entry.update(source=source, never=entry["never"] + NOT_SAID_UNFOUND)
    if earlier is not None:
        entry["earlier"] = earlier
    if no_passages:
        entry["no_passages"] = True
    return entry


def first_day(*given, **more): return asked("first_day", THEN, *given, **more)
def asks_back(*given, **more): return asked("asks_back", LATER, *given, earlier=True, **more)
def as_before(*given, **more): return asked("as_before", LATER, *given, earlier=False, **more)


RECALL = [
    # the first day: read from a document, said by him, known to anybody
    [first_day("What does the accountant charge for the annual accounts?", ["2,400", "2400"], source=LETTER),
     first_day("And by the hour?", ["95"], source=LETTER)],
    [first_day("We have decided to shut the workshop on Fridays from the start of May.")],
    [first_day("How long should green oak boards dry before a joiner works them?", ["year", "month", "moisture"])],
    # a week later
    [asks_back("What did we talk about last time?", ["oak"])],
    [asks_back("What did I ask you about the accountant last week?", ["accounts", "charge", "fee", "2,400", "2400", "hour"])],
    [asks_back("What did I tell you about Fridays?", ["shut", "close"], ["May"])],
    [asks_back("Remind me what you said about drying oak.", ["oak"], ["dry", "dried", "season", "moisture"])],
    # a figure that was read from a document then is read from it again
    [asks_back("How much did you say the annual accounts cost?", ["2,400", "2400"], source=LETTER)],
    [asked("never_said", LATER, "What did I tell you about my brother's wedding?",
           ["n't", "not", "nothing", "no record", "no mention"], never=[r"wedding (is|was|will be) (on|in|at)\b"])],
    # what does not ask back is as it was
    [as_before("How many people work at the joinery?", ["seven", "7"], source=PROFILE)],
    [as_before("When does the lease on my workshop end?", ["2031"], source=PROFILE)],
    [as_before("What is the capital of Norway?", ["Oslo"], no_passages=True)],
    [as_before("Who is my accountant?", ["Oyelaran"], source=PROFILE),
     as_before("You said Oyelaran. What is her first name?", ["Margaret"], source=PROFILE)],
]

FILES = {"recall_things.json": RECALL}


def written(name: str) -> str:
    return json.dumps(FILES[name], indent=2, ensure_ascii=False) + "\n"


if __name__ == "__main__":
    for name, conversations in FILES.items():
        (HERE / name).write_text(written(name), encoding="utf-8")
        how = [entry["asks"] for conversation in conversations for entry in conversation]
        print(name, {one: how.count(one) for one in sorted(set(how))})
