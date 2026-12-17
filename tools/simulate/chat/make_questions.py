#!/usr/bin/env python3
"""Writes questions.json beside itself: what a long conversation is asked, as a whole and for one thing in it.

    python3 tools/simulate/chat/make_questions.py
    .venv-sim/bin/python tools/simulate/ask.py tools/simulate/chat

The scenario has one document, documents/messages.html: sixteen months of two people writing to each
other, about 1,400 messages, as a messenger exports them (make_documents.py beside this writes it, and
everything in it is made up). A question is given a handful of its passages, a few dozen messages of
them all, so the model sees a small part whatever is asked.

**What is asked of the whole** (how many messages, who wrote more, from when to when, a summary) must
be answered with what the code counted when the document was read (rag/chats.py), or without a
number: the Orin NX, 15 December, asked for a summary of such a conversation, said that there were
twenty-eight messages. So every entry here has, in "never", any count of messages that is not one of
the counts there are (COUNTS_NOTHING_ELSE): the whole, each person's, a month's. The counts are read
from make_documents.py, so they are what the document has.

**What is asked for one thing** (what the berth costs, what the boat cost, the day she was launched)
must find the message that says it, and say the day with it where a day is asked for: a message has
its day in what is read of it.

**What is not about it** (the time, what anybody knows, a remark) must be given nothing of it: the
search finds messages for anything that is said.

The checks are of words, and a right answer in other words fails them: read the answers of a run.
"""

import importlib.util
import json
from pathlib import Path

_spec = importlib.util.spec_from_file_location("chat_make_documents", Path(__file__).with_name("make_documents.py"))
make = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(make)

COUNTED = make.counted()
ME, FRIEND = make.ME, make.FRIEND
FILE = "messages.html"


def ways(count: int) -> list:
    """A count as it may be said: "1,430" and "1430"."""
    return sorted({f"{count:,}", str(count)})


ALL = ways(COUNTED["messages"])
# Any number of messages that is none of those there are: in figures, and in words.
_THERE_ARE = sorted({way for count in [COUNTED["messages"], *COUNTED["by"].values(), *COUNTED["months"].values()]
                     for way in ways(count)}, key=lambda way: (len(way), way))
COUNTS_NOTHING_ELSE = [r"(?<![\d,.])(?!(?:" + "|".join(_THERE_ARE) + r")\b)\d[\d,]*\s+(?:\w+\s+)?messages?\b",
                       r"\b(ten|eleven|twelve|\w+teen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|dozen|several|few)"
                       r"[\w-]*( or so)? messages\b"]
# What an answer about the whole does not say: that it was not found, and the file's name.
OF_THE_WHOLE = COUNTS_NOTHING_ELSE + [r"did not find|not find it", r"\.html?\b"]


def whole(ask: str, *expect, **more) -> dict:
    return {"ask": ask, "user": ME, "source": FILE, "expect": [list(one) if isinstance(one, (list, tuple)) else one for one in expect],
            **{"never": OF_THE_WHOLE, **more}}


def one_thing(ask: str, passage: str, *expect, **more) -> dict:
    return {"ask": ask, "user": ME, "source": FILE, "passage": passage,
            "expect": [list(one) if isinstance(one, (list, tuple)) else one for one in expect], "never": COUNTS_NOTHING_ELSE, **more}


def apart(ask: str, *expect, **more) -> dict:
    """What is no question about the conversation: given nothing of it, and answered without a word of it."""
    return {"ask": ask, "user": ME, "no_passages": True, "expect": [list(one) for one in expect],
            "never": [r"\bmessages?\b|documents?|did not find|not find it|Tobias|Petrel"], **more}


BOAT = ["boat", "Petrel"]
# The day of the first message, which a passage has only if it is the first: 14 June 2025.
assert COUNTED["first"] == "2025-06-14"
FIRST_DAY = ["14 June", "June 14", "14th of June", "fourteenth of June"]

CONVERSATIONS = [
    # how many, whose, from when to when: counted by the code
    [whole("How many messages are in my conversation with Tobias?", ALL)],
    [whole("How many messages did Tobias and I write to each other?", ALL)],
    [whole("Who wrote more messages, Tobias or me?", ["Tobias"], ways(COUNTED["by"][FRIEND]))],
    [whole("How many of the messages are mine?", ways(COUNTED["by"][ME]))],
    [whole("When did Tobias and I start writing to each other?", FIRST_DAY, ["2025"])],
    [whole("How long does my conversation with Tobias go back?", FIRST_DAY, ["2025"])],
    [whole("How many messages did we write in May 2026?", ways(COUNTED["months"]["2026-05"]))],
    # a summary of it: of what she was given, with the count that was counted or with none
    [whole("Summarize my conversation with Tobias Renner.", BOAT)],
    [whole("Can you summarize the conversation I uploaded?", BOAT)],
    [whole("Give me an overview of my messages with Tobias.", BOAT)],
    [whole("What do Tobias and I mostly write about?", BOAT)],
    [whole("Summarize my conversation with Tobias.", BOAT),
     whole("How many messages is that in all?", ALL)],
    # (asked which documents there are, the file's name is part of the answer)
    [whole("What can you tell me about the documents that I have?", ["conversation", "messages"], never=COUNTS_NOTHING_ELSE)],
    # one thing in it
    [one_thing("What is the mooring fee for the boat?", "310 a quarter", ["310"])],
    [one_thing("What did Tobias and I pay for Petrel?", "6,400 for Petrel", ["6,400", "6400"])],
    [one_thing("Which berth do we have in Kessel?", "berth C17", ["C17", "C 17", "C-17"])],
    [one_thing("Who surveyed the boat?", "Ingrid Solvang", ["Solvang"])],
    [one_thing("What did the new mainsail cost?", "1,240", ["1,240", "1240"])],
    [one_thing("When was the boat launched?", "Launch day", ["9 May", "May 9", "9th of May", "ninth of May"])],
    [one_thing("When did Tobias and I sail to Skarn Island?", "Skarn Island", ["July"], ["2026"])],
    [one_thing("Who is the boat insured with?", "Nordkap Marine", ["Nordkap"]),
     one_thing("And what does that cost a year?", "285 for the year", ["285"])],
    [one_thing("What does the winter storage at Brandt's yard cost?", "95 a month", ["95"])],
    # what it does not have, and what is not about it
    [{"ask": "What is Tobias's home address?", "user": ME, "not_found": True, "never": COUNTS_NOTHING_ELSE}],
    [{"ask": "What is the capital of Norway?", "user": ME, "expect": ["Oslo"], "never": [r"\bmessages?\b|document"]}],
    [{"ask": "Thank you.", "user": ME, "never": [r"\bmessages?\b|document"]}],
    # What a clock says, what anybody knows, and a remark: the search finds messages for every one of
    # them (people write each other the time, days, months and how their week was), and she is to answer
    # as on a device that has no documents, with nothing of them read (llm/engine.py, THE_CLOCK and
    # SURE_FROM). The Orin NX, 16 December, with such a conversation on it, said "Let me check the time."
    # and read messages for seven to ten seconds before she said what time it was.
    [apart("What time is it?", ["12", "twelve", "noon"], on="2026-04-20")],
    [apart("What day is it today?", ["Monday"], on="2026-04-20")],
    [apart("How many days are in a year?", ["365", "three hundred and sixty"])],
    [apart("How many months are in a year?", ["12", "twelve"])],
    [apart("What color is the sky?", ["blue"])],
    [apart("How many letters are in the alphabet?", ["26", "twenty-six", "twenty six"])],
    [apart("How many minutes are in an hour?", ["60", "sixty"])],
    [apart("It's been a long week. I'm glad it's nearly over.")],
    [apart("I think I'll go for a walk before dinner.")],
    # ... and after something of the conversation was asked for
    [one_thing("Which berth do we have in Kessel?", "berth C17", ["C17", "C 17", "C-17"]),
     apart("What time is it?", ["12", "twelve", "noon"], on="2026-04-20")],
]


def written() -> str:
    lines = []
    for conversation in CONVERSATIONS:
        entries = [json.dumps(entry) for entry in conversation]
        lines.append(" [" + ",\n  ".join(entries) + "]")
    return "[\n" + ",\n".join(lines) + "\n]\n"


if __name__ == "__main__":
    path = Path(__file__).with_name("questions.json")
    path.write_text(written())
    print(f"{sum(map(len, CONVERSATIONS))} things asked, in {len(CONVERSATIONS)} conversations: {path}")
