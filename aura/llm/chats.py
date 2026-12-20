"""
llm.chats -- What was counted of a conversation exported from a messenger, said in words.

    chats.is_one(counted)       whether what was counted of a document is of a conversation
    chats.described(counted)    that, in words: "a conversation of 1,430 messages, from ..."
    chats.by_month(counted)     how many messages each month has, in words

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

# How many of those who wrote are named with their count; the others are counted together.
NAMED = 6

_MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
           "November", "December")


def _day(iso: str) -> str:
    """ "14 June 2025" for "2025-06-14"."""
    year, month, day = iso.split("-")
    return f"{int(day)} {_MONTHS[int(month) - 1]} {year}"


def _so_many(count: int) -> str:
    return "one message" if count == 1 else f"{count:,} messages"


def is_one(counted) -> bool:
    """Whether `counted`, as the ingest keeps it of a document, is of a conversation."""
    return isinstance(counted, dict) and counted.get("kind") == "conversation" and bool(counted.get("messages"))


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
    return what


def by_month(counted: dict) -> str:
    """ "June 2025: 80; July 2025: 166; ..." of what was counted, or "" when the days are not known."""
    if not is_one(counted):
        return ""
    return "; ".join(f"{_MONTHS[int(month[5:7]) - 1]} {month[:4]}: {count:,}" for month, count in counted.get("months") or [])
