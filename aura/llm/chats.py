"""
llm.chats -- What was counted of a conversation exported from a messenger, said in words.

    chats.is_one(counted)       whether what was counted of a document is of a conversation
    chats.described(counted)    that, in words: "a conversation of 1,430 messages, from ..."
    chats.by_month(counted)     how many messages each month has, in words
    chats.over_time(counted)    that, worked out: the busiest month, months without, each year, the span

The ingest reads such a conversation message by message, and counts how
many messages it has, who wrote how many, from when to when and how many in
each month (aura/ingest/parse/chat.py, kept with the document as `counted`),
so that the model never counts. The user sent the Orin NX a conversation of
sixteen months on 15 December and asked for a summary: she was given seven
pieces of it and said of about 1,400 messages that there were twenty-eight.
What is said here is what she is given with a question about the whole, and
what the list of the documents says of it (llm/about.py, llm/engine.py).

Until 19 December this was rag/chats.py, which also read the messages for
the ingest of before; that reading is the new ingest's now.
"""

from __future__ import annotations

import re

# How many of those who wrote are named with their count; the others are counted together.
NAMED = 6

_MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
           "November", "December")


def _day(iso: str) -> str:
    """ "14 June 2025" for "2025-06-14"."""
    year, month, day = iso.split("-")
    return f"{int(day)} {_MONTHS[int(month) - 1]} {year}"


def its_day(counted: dict, first: bool) -> str:
    """The day of a conversation's first message (else its last), "14 June 2025"; "" when it was not counted."""
    day = counted.get("first" if first else "last") if is_one(counted) else None
    return _day(day) if day else ""


def _so_many(count: int) -> str:
    return "one message" if count == 1 else f"{count:,} messages"


def is_one(counted) -> bool:
    """Whether `counted`, as the ingest keeps it of a document, is of a conversation."""
    return isinstance(counted, dict) and counted.get("kind") == "conversation" and bool(counted.get("messages"))


# How the ingest writes a message of a conversation that says its day (ingest/parse/chat.py): "14 June, 09:12,
# Mara Lind: ...", one a line; who wrote it is what stands between the time and the colon after it.
WRITTEN_BY = re.compile(r"^\d{1,2} [A-Z][a-z]+, \d{1,2}:\d{2}, ([^:\n]+?): ")


def with_its_ends(counted: dict, first: str, last: str) -> dict:
    """`counted` with who wrote the first message and who the last ("first_by", "last_by"), read off the
    first line of `first` and the last line of `last`, the conversation's first and last passages. The
    counts did not say it, and asked who began the conversation, the 9B named the one it is named after."""
    if not is_one(counted) or "first_by" in counted:
        return counted
    began = WRITTEN_BY.match(first.strip().split("\n")[0]) if first.strip() else None
    ended = WRITTEN_BY.match(last.strip().split("\n")[-1]) if last.strip() else None
    return {**counted, **({"first_by": began.group(1)} if began else {}), **({"last_by": ended.group(1)} if ended else {})}


def described(counted: dict, whose: bool = True) -> str:
    """What was counted of a conversation, in words: 'a conversation named "Tobias Renner" of 1,430
    messages, from 14 June 2025 to 26 September 2026: 720 from Tobias Renner and 710 from Mara
    Lind'; without `whose`, up to the days. "" when `counted` is not of a conversation."""
    if not is_one(counted):
        return ""
    what = "a conversation"
    if counted.get("title"):
        what += f' named "{counted["title"]}"'
    what += f" of {_so_many(counted['messages'])}"
    if counted.get("first") and counted.get("last"):
        what += (f", all on {_day(counted['first'])}" if counted["first"] == counted["last"]
                 else f", from {_day(counted['first'])} to {_day(counted['last'])}")
    if not whose:
        return what
    by = [(str(who), int(count)) for who, count in counted.get("by") or []]
    named = [f"{count:,} from {who}" for who, count in by[:NAMED]]
    others = sum(count for _who, count in by[NAMED:])
    if others:
        named.append(f"{others:,} from {len(by) - NAMED} others")
    if len(named) > 1:
        what += ": " + ", ".join(named[:-1]) + " and " + named[-1]
    elif named and by[0][1] != counted["messages"]:
        what += ": " + named[0]
    elif named:
        what += f", all from {by[0][0]}"
    if counted.get("first_by") and counted.get("last_by") and len(by) > 1:
        what += f"; the first message is from {counted['first_by']}, the last from {counted['last_by']}"
    return what


def by_month(counted: dict) -> str:
    """ "June 2025: 80; July 2025: 166; ..." of what was counted, or "" when the days are not known."""
    if not is_one(counted):
        return ""
    return "; ".join(f"{_MONTHS[int(month[5:7]) - 1]} {month[:4]}: {count:,}" for month, count in counted.get("months") or [])


# What asks of the conversation's times is given them worked out (over_time): which month had the most,
# which none, each year's count, how long it spans. On the Mac with the Orin NX's index on 22 December,
# "When was the conversation busiest?" was answered with a day of ten messages, "Which months had no
# messages?" that it was not found, and "How many messages in 2025?" with 14 and 46, where it has 48.
OF_ITS_TIMES = re.compile(r"\b(months?|monthly|years?|20\d\d|busiest|busy|quiet\w*|most|least|when|start\w*|began|begin\w*|"
                          r"first|last|end\w*|span\w*|long|period|over time|since|until|"
                          + "|".join(_MONTHS) + r")\b", re.IGNORECASE)


def _after(month: str) -> str:
    """ "2026-01" after "2025-12"."""
    year, number = int(month[:4]), int(month[5:7])
    return f"{year + 1:04d}-01" if number == 12 else f"{year:04d}-{number + 1:02d}"


def over_time(counted: dict) -> str:
    """ "busiest month March 2026 (325); quietest November 2025 (6); no messages in July 2025 to October
    2025; in 2025, 48; in 2026, 1,364; it spans 17 months, from ... to ...; month by month: ..." of
    what was counted, or "" when the days are not known."""
    months = [(month, int(count)) for month, count in counted.get("months") or []] if is_one(counted) else []
    if not months:
        return ""

    def name(month: str) -> str:
        return f"{_MONTHS[int(month[5:7]) - 1]} {month[:4]}"

    said = []
    if len(months) > 1:
        most, least = max(months, key=lambda one: one[1]), min(months, key=lambda one: one[1])
        said.append(f"the busiest month is {name(most[0])} ({most[1]:,} messages), the quietest {name(least[0])} ({least[1]:,})")
    have = {month for month, _count in months}
    every, without, month = [], [], months[0][0]
    while month <= months[-1][0]:
        every.append(month)
        if month not in have:
            without.append(month)
        month = _after(month)
    if without:
        runs: list = []
        for month in without:
            if runs and month == _after(runs[-1][1]):
                runs[-1][1] = month
            else:
                runs.append([month, month])
        said.append("no messages at all in " + ", ".join(name(first) if first == last else f"{name(first)} to {name(last)}"
                                                       for first, last in runs))
    years: dict = {}
    for month, count in months:
        years[month[:4]] = years.get(month[:4], 0) + count
    if len(years) > 1:
        said.append("; ".join(f"in {year}, {_so_many(count)}" for year, count in years.items()))
    span = f"it spans {len(every)} months" if len(every) > 1 else "it is all in one month"
    if counted.get("first") and counted.get("last"):
        span += (f", from its first message on {_day(counted['first'])}"
                 + (f" (from {counted['first_by']})" if counted.get("first_by") else "")
                 + f" to its last on {_day(counted['last'])}"
                 + (f" (from {counted['last_by']})" if counted.get("last_by") else ""))
    said.append(span)
    said.append("month by month: " + by_month(counted))
    return "; ".join(said)
