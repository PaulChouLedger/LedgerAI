#!/usr/bin/env python3
"""Writes follow_household.json and follow_things.json beside itself: conversations in which a question
only makes sense after the one before it.

    python3 tools/simulate/measure/make_follow_ups.py
    .venv-sim/bin/python tools/simulate/ask.py tools/simulate/household --questions tools/simulate/measure/follow_household.json
    .venv-sim/bin/python tools/simulate/ask.py tools/simulate/things --questions tools/simulate/measure/follow_things.json

They are asked of the documents of two sets that are in git, the `household` and the `things`, and are
no part of those sets: with the fifty questions of evalset.json they are the measure the ingest is
built again by (the lead's task of 18 December, 06:17), and run.sh beside this asks them all.

On 17 December the Orin NX was asked 582 questions one after another, and ten of those it got wrong
were follow-ups that had lost what they were about: "What is his number?" after "Who is the plumber?"
was searched with the questions before it too, and found a jury summons. Those ten were of the user's
own documents and are not here; these are their like, of made-up documents. So a conversation here
does not begin with the question the follow-up hangs on: **other things are asked first**, as a device
is asked one thing after another.

Each thing asked says how it asks (`"asks"`, which the app does not read: a run is counted by it):

- `opening`: it stands alone. The first of a conversation, and what is asked before the thread begins.
- `follow_up`: it only makes sense after what was asked before it ("What is his number?", "And when
  does that end?", "How much was that?"), or goes on from there ("And the electrician's?"). It says
  nothing, or not enough, of what it is about. Two of them come **after a question that was not about
  the documents** and hang on the one before that.
- `new_subject`: it stands alone and is about something else than the thread before it. It must not be
  held to the old subject.
- `apart`: it is not about the documents, and must be given nothing of them.

Every one that is about the documents names the file its answer is in (`"source"`): a run counts for
how many a passage of that file was among those she was given, and for how many the answer was right.
The checks are of words, and a right answer in other words fails them: read the answers of a run.
"""

import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
HESTER = "Hester Lindqvist"                     # the `things` set's user
NOT_SAID_UNFOUND = [r"did not find|not find it"]


def asked(how: str, ask: str, source: str, *expect, never=(), user=None) -> dict:
    entry = {"ask": ask, "asks": how, "source": source, "expect": [list(one) if isinstance(one, (list, tuple)) else [one] for one in expect],
             "never": list(never) + NOT_SAID_UNFOUND}
    return {**entry, "user": user} if user else entry


def apart(ask: str, *expect) -> dict:
    return {"ask": ask, "asks": "apart", "no_passages": True, "expect": [list(one) for one in expect]}


def opening(*given, **more): return asked("opening", *given, **more)
def follow_up(*given, **more): return asked("follow_up", *given, **more)
def new_subject(*given, **more): return asked("new_subject", *given, **more)


NOTES, CAR, CAR_LOG, HOME = "household_notes.txt", "car_insurance.pdf", "car_service_log.md", "home_insurance_policy.pdf"
HOUSEHOLD = [
    # two other things, then the plumber, his number, and the electrician's
    [opening("When does Jonah have to go to court for jury service?", "jury_summons.pdf", ["9 November", "November 9", "9th of November"]),
     new_subject("What is the deductible on the car insurance?", CAR, ["500"]),
     new_subject("Who is the plumber?", NOTES, ["Dev Okafor"]),
     follow_up("What is his number?", NOTES, ["0177"], never=[r"0161|0142|4471902"]),
     follow_up("And the electrician's?", NOTES, ["0123"])],
    # the mortgage after a trip: its rate, when that ends, what is owed; then back to the trip by its own words
    [opening("Which hotel are we staying at in Lisbon?", "lisbon_trip.txt", ["Casa do Jardim"]),
     new_subject("Who is our mortgage with?", "mortgage.txt", ["Westmere"]),
     follow_up("What is the interest rate?", "mortgage.txt", ["4.29"]),
     follow_up("And when does that end?", "mortgage.txt", ["2028"]),
     follow_up("How much do we still owe?", "mortgage.txt", ["262,400", "262400"]),
     new_subject("How much is the hotel a night?", "lisbon_trip.txt", ["142"])],
    # "How much was that?", and on through the car's log; then something of the house
    [opening("What is the alarm code?", NOTES, ["2749"]),
     new_subject("When were the brake pads replaced?", CAR_LOG, ["October"]),
     follow_up("How much was that?", CAR_LOG, ["412"]),
     follow_up("Which garage did it?", CAR_LOG, ["Hadley"]),
     follow_up("And when is the next inspection due?", CAR_LOG, ["April"], ["2027"]),
     new_subject("What day is the rubbish collected?", NOTES, ["Tuesday"])],
    # a person, then two things that are not about the documents, then the person again
    [opening("Who walks Biscuit?", "biscuit.md", ["Nell"]),
     follow_up("What does she charge?", "biscuit.md", ["15", "fifteen"]),
     apart("What is the capital of Norway?", ["Oslo"]),
     apart("And of Sweden?", ["Stockholm"]),
     follow_up("What is her number?", "biscuit.md", ["0181"], never=[r"0172"])],
    # the same thing asked of another document, and on from there; then one person's and another's
    [opening("Who is the agent for the home insurance?", HOME, ["Tomas Reyes"]),
     follow_up("What number do I call to make a claim?", HOME, ["0142"], never=[r"0161"]),
     follow_up("And for the car insurance?", CAR, ["0161"]),
     follow_up("When does it renew?", CAR, ["February"], never=[r"September"]),
     new_subject("When does Mira's passport run out?", "passports_and_ids.txt", ["2027"]),
     follow_up("And Elena's?", "passports_and_ids.txt", ["2031"])],
    # an order, then an appliance with nothing said of a change, and who sold it
    [opening("When is the new sofa being delivered?", "sofa_order.html", ["7 May", "May 7", "7th of May"]),
     follow_up("What is the order number?", "sofa_order.html", ["208316"]),
     follow_up("How long is the frame guaranteed for?", "sofa_order.html", ["15", "fifteen"]),
     new_subject("When does the warranty on the washing machine run out?", "appliances.md", ["2029"]),
     follow_up("Where did we buy it?", "appliances.md", ["Dunmore"], never=[r"Castle Appliances"]),
     follow_up("What is their number?", "appliances.md", ["0158"], never=[r"0143|0162"])],
]

PROFILE, OVERVIEW, LEASE = "tidewater_joinery_profile.md", "brackenfield_cycles_overview.md", "brackenfield_workshop_lease.md"
LETTER, MAIL, AGREEMENT, INVOICE = "engagement_letter_2026.txt", "mail_bank_statements.txt", "cargo_box_agreement.md", "tidewater_invoice_2026-031.txt"
THINGS = [
    # a person, and what two other documents say of her under other names
    [opening("Who is my accountant?", PROFILE, ["Oyelaran"]),
     follow_up("What does she charge for the annual accounts?", LETTER, ["2,400", "2400"]),
     follow_up("And by the hour?", LETTER, ["95"]),
     follow_up("What is she waiting for from me?", MAIL, ["bank statement"])],
    # one firm's lease, then the user's own by "mine"
    [opening("What is the rent on the Brackenfield workshop?", LEASE, ["1,450", "1450"]),
     follow_up("When does that lease end?", LEASE, ["2028"], never=[r"\b2031\b"]),
     follow_up("Can it pass to a buyer of the business?", LEASE, ["consent", "assign"]),
     follow_up("And what do I pay for mine?", PROFILE, ["2,100", "2100"]),
     follow_up("Until when does it run?", PROFILE, ["2031"], never=[r"\b2028\b"])],
    # a figure, the year before, the other firm's, and on; then an invoice
    [opening("What was Tidewater Joinery's turnover in 2025?", PROFILE, ["612,400", "612400"]),
     follow_up("And the year before?", PROFILE, ["548,900", "548900"]),
     follow_up("What about Brackenfield Cycles?", OVERVIEW, ["388,200", "388200", "341,700", "341700"]),
     follow_up("How many people work there?", OVERVIEW, ["four", "4"], never=[r"\bseven\b|\b7\b"]),
     new_subject("When is the Pemberton invoice due?", INVOICE, ["3 May", "May 3", "3rd of May", "03/05"]),
     follow_up("How much is still to pay?", INVOICE, ["7,400", "7400"])],
    # an agreement, something that is not about the documents, and the agreement again
    [opening("How much does Tidewater get for each cargo box?", AGREEMENT, ["340"]),
     follow_up("How many are in the first batch?", AGREEMENT, ["twenty", "20"]),
     apart("How many days are in a year?", ["365", "three hundred and sixty"]),
     follow_up("By when do they have to be delivered?", AGREEMENT, ["30 June", "June 30", "30th of June"])],
]
THINGS = [[{**entry, "user": HESTER} for entry in conversation] for conversation in THINGS]

FILES = {"follow_household.json": HOUSEHOLD, "follow_things.json": THINGS}


def written(name: str) -> str:
    return json.dumps(FILES[name], indent=2, ensure_ascii=False) + "\n"


if __name__ == "__main__":
    for name, conversations in FILES.items():
        (HERE / name).write_text(written(name), encoding="utf-8")
        how = [entry["asks"] for conversation in conversations for entry in conversation]
        print(name, {one: how.count(one) for one in sorted(set(how))})
