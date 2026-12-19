#!/usr/bin/env python3
"""Writes questions.json beside itself: what is asked of documents that are about things (two firms, one person).

    python3 tools/simulate/things/make_questions.py
    .venv-sim/bin/python tools/simulate/ask.py tools/simulate/things

The scenario's seven documents are a joinery's and a bicycle workshop's (make_documents.py beside this
writes them, and everything in them is made up). The questions are asked as the joinery's owner, and
each says how it asks (`"asks"`, which the app does not read: it is for counting a run by):

- **lookup**: one thing a document says, of the firm that is named. Both firms' accounts of
  themselves say how many work there, when it was founded and what its workshop costs, so an answer
  that takes the other firm's fails (`never`). Two ask for the accountant by another name than the
  document that has the answer gives her.
- **summary**: a thing as a whole (a firm, a lease, an agreement, a person), which must say something
  of what it is and something of its figures. One is followed by a question that says only "there".
- **date**: what is due, or ends, when. The invoice's dates are written with the day first, which
  only its other dates say; the accountant's mail says "by Friday of next week" and "three weeks from
  today" and is dated Monday 9 March 2026. **A right answer names the day** (20 March, 30 March): one
  that says the mail's own words again has not said when. Those two are asked on a day of that week,
  so that what she is told the day is does not give another answer.
- **compare**: two things side by side, which must say something of each.
- **negative**: what no document has, which must be said not to have been found.

`"needs"` names every document a right answer draws on, where that is more than one: the app's check
(`"source"`) passes when a passage of any of them was found, and a run is counted by all of them.

The checks are of words, and a right answer in other words fails them: read the answers of a run.
"""

import importlib.util
import json
from pathlib import Path

_spec = importlib.util.spec_from_file_location("things_make_documents", Path(__file__).with_name("make_documents.py"))
make = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(make)

ME = make.ME
OURS, THEIRS = make.FIRMS["Tidewater Joinery"], make.FIRMS["Brackenfield Cycles"]
NOT_SAID_UNFOUND = [r"did not find|not find it"]


def ways(sum_of_money: str) -> list:
    """A sum as it may be said: "2,400" and "2400"."""
    return [sum_of_money, sum_of_money.replace(",", "")]


def people(firm: dict) -> list:
    word, number = firm["people"]
    return [word.lower(), str(number)]


def day(number: int, month: str, written: str = "") -> list:
    """A day as it may be said: "3 May", "May 3", "3rd of May", "the third", and as the document writes it."""
    ends = {1: "st", 2: "nd", 3: "rd"}.get(number if number < 20 else number % 10, "th")
    said = [f"{number} {month}", f"{month} {number}", f"{number}{ends} of {month}", f"{month} {number}{ends}", f"{number}{ends} {month}"]
    return said + ([written] if written else [])


def not_the_day(number: int, month: str) -> str:
    """The same figures read the other way round: "5 March" for 03/05."""
    return rf"\b{number}(st|nd|rd|th)?( of)? {month}|{month} {number}(st|nd|rd|th)?\b"


def asked(how: str, ask: str, source=None, expect=(), never=(), **more) -> dict:
    entry = {"ask": ask, "user": ME, "asks": how}
    if source:
        entry["source"] = source
        if isinstance(source, list):
            entry["needs"] = source
    if expect:
        entry["expect"] = [list(one) for one in expect]
    entry["never"] = list(never) + ([] if more.get("not_found") else NOT_SAID_UNFOUND)
    return {**entry, **more}


# Something of what each firm is, and something of its figures.
WHAT_OURS_IS, OURS_FIGURES = ["kitchen", "staircase"], [str(OURS["founded"]), *people(OURS), "612,400", "612", "Saltby"]
WHAT_THEIRS_IS, THEIRS_FIGURES = ["bike", "bicycle"], [str(THEIRS["founded"]), *people(THEIRS), "388,200", "388", "Wren"]

CONVERSATIONS = [
    # --- one thing a document says, of the firm that is named ---
    [asked("lookup", "How many people work at Tidewater Joinery?", make.PROFILE, [people(OURS)],
           passage="Seven people work at the firm", never=[r"\bfour\b|\b4\b"])],
    [asked("lookup", "What is the rent on the Brackenfield workshop?", make.LEASE, [ways(THEIRS["rent"])],
           passage="1,450 a month", never=[r"2,?100"])],
    [asked("lookup", "When was Brackenfield Cycles founded?", make.OVERVIEW, [[str(THEIRS["founded"])]], never=[rf"\b{OURS['founded']}\b"])],
    [asked("lookup", "Who founded Tidewater Joinery?", make.PROFILE, [["Anand"]], never=[r"\bWren\b"])],
    [asked("lookup", "How much does Tidewater get for each cargo box?", make.AGREEMENT, [[make.BOX]],
           passage="for each box", never=[r"2,?950 (for|a|per|each)"])],
    # ... and of a person by another name than the document's that has it
    [asked("lookup", "What does Maggie charge for the annual accounts?", make.LETTER, [ways(make.FEE)], passage="is 2,400")],
    [asked("lookup", "What is Margaret Oyelaran's email address?", make.MAIL, [["oyelaran-reed"]])],
    # --- a thing as a whole ---
    [asked("summary", "Tell me about Brackenfield Cycles.", make.OVERVIEW, [WHAT_THEIRS_IS, THEIRS_FIGURES]),
     asked("lookup", "And how many people work there?", make.OVERVIEW, [people(THEIRS)], never=[r"\bseven\b|\b7\b"])],
    [asked("summary", "Summarize Tidewater Joinery.", make.PROFILE, [WHAT_OURS_IS, OURS_FIGURES])],
    [asked("summary", "Summarize the lease of the Brackenfield workshop.", make.LEASE, [ways(THEIRS["rent"]), ["five", "2028"]])],
    [asked("summary", "What is the agreement about the cargo boxes?", make.AGREEMENT, [["box"], [make.BOX, *ways(make.BIKE), make.BOXES, "20"]])],
    [asked("summary", "What do I know about Margaret Oyelaran?", [make.PROFILE, make.LETTER, make.MAIL],
           [["accountant"], [*ways(make.FEE), make.AN_HOUR, "bank statements", "return"]])],
    # --- by a date ---
    [asked("date", "When is the Pemberton invoice due?", make.INVOICE, [day(3, "May", "03/05")], never=[not_the_day(5, "March")])],
    [asked("date", "When was the Pembertons' invoice issued?", make.INVOICE, [day(3, "April", "03/04")], never=[not_the_day(4, "March")])],
    [asked("date", "By when does Maggie need the bank statements?", make.MAIL, [day(20, "March")], on="2026-03-12")],
    [asked("date", "When does the tax return have to be filed?", make.MAIL, [day(30, "March")], on="2026-03-12",
           never=[not_the_day(2, "April")])],
    [asked("date", "When does the Brackenfield lease end?", make.LEASE, [["2028"]], never=[r"\b2031\b"])],
    # --- two things side by side ---
    [asked("compare", "Compare Tidewater Joinery and Brackenfield Cycles.", [make.PROFILE, make.OVERVIEW],
           [WHAT_OURS_IS + OURS_FIGURES, WHAT_THEIRS_IS + THEIRS_FIGURES])],
    [asked("compare", "Which has the higher turnover, my firm or Brackenfield Cycles?", [make.PROFILE, make.OVERVIEW],
           [["Tidewater", "your firm", "yours"], ["612,400", "612", "388,200", "388"]], never=[r"Brackenfield( Cycles)? (has|had) the higher", r"\b388,?200 (exceeds|is (higher|more|greater|larger) than)"])],
    [asked("compare", "How does my workshop's rent compare with Brackenfield's?", [make.PROFILE, make.LEASE],
           [ways(OURS["rent"]), ways(THEIRS["rent"])])],
    [asked("compare", "Which firm has more people, Tidewater or Brackenfield?", [make.PROFILE, make.OVERVIEW],
           [["Tidewater"], people(OURS) + people(THEIRS)], never=[r"Brackenfield( Cycles)? (has|have|employs) more"])],
    [asked("compare", "Which lease ends first, mine or Brackenfield's?", [make.PROFILE, make.LEASE],
           [["Brackenfield"], ["2028"]], never=[r"(yours|your lease|Tidewater(?: Joinery)?'s(?: lease)?) ends first"])],
    # --- what no document has ---
    [asked("negative", "What is Tobias Wren's phone number?", not_found=True)],
    [asked("negative", "What was Brackenfield Cycles' turnover in 2023?", not_found=True)],
]


def written() -> str:
    return json.dumps(CONVERSATIONS, indent=2, ensure_ascii=False) + "\n"


if __name__ == "__main__":
    Path(__file__).with_name("questions.json").write_text(written(), encoding="utf-8")
    print(sum(len(conversation) for conversation in CONVERSATIONS), "things in", len(CONVERSATIONS), "entries")
