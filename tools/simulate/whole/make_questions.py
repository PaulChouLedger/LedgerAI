#!/usr/bin/env python3
"""Writes questions.json beside itself: what is asked of a document as a whole, when its parts are about different things.

    python3 tools/simulate/whole/make_questions.py
    .venv-sim/bin/python tools/simulate/ask.py tools/simulate/whole --maps

The scenario has three documents (make_documents.py beside this writes them, and everything in them is
made up): fourteen months of a sister and a brother writing to each other, about six things one after
another; the minutes of a committee's twelve meetings, each with a matter of its own; and a workbook of
three sheets. **Run it with `--maps`**: a question for the whole of a document is answered from the map
that is made when she reads it through (aura/rag/maps.py, aura/llm/reads.py), and without one it is
given the handful of pieces that score best, as any question is.

**What is asked of the whole** (a summary, an overview, what it is about) must be of all of it: the
answer has to name something of its beginning, of its middle and of its end. The Orin NX, 17 December,
asked to summarise a conversation of 1,412 messages that she had read through a minute before, was
given seven pieces of it; the user: "answer provided incomplete, looks like it oncly focused on the
first few chats of the conversation". How many of the six matters, or of the twelve meetings', an
answer names is not checked: **read the answers of a run.**

**What is asked of all the documents** must say something of each, and of the workbook more than its
first sheet (that evening a workbook of three sheets was spoken of as its first sheet's alone).

**What is asked for one thing** must still find the place that says it, and what is not about the
documents must be given nothing of them.

The checks are of words, and a right answer in other words fails them.
"""

import importlib.util
import json
from pathlib import Path

_spec = importlib.util.spec_from_file_location("whole_make_documents", Path(__file__).with_name("make_documents.py"))
make = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(make)

COUNTED = make.counted()
ME = make.ME
CONVERSATION, MINUTES, WORKBOOK = "messages.html", "minutes_2025.md", make.WORKBOOK


def ways(count: int) -> list:
    """A count as it may be said: "1,430" and "1430"."""
    return sorted({f"{count:,}", str(count)})


# Any number of messages that is none of those there are: in figures, and in words.
_THERE_ARE = sorted({way for count in [COUNTED["messages"], *COUNTED["by"].values(), *COUNTED["months"].values()]
                     for way in ways(count)}, key=lambda way: (len(way), way))
COUNTS_NOTHING_ELSE = [r"(?<![\d,.])(?!(?:" + "|".join(_THERE_ARE) + r")\b)\d[\d,]*\s+(?:\w+\s+)?messages?\b",
                       r"\b(ten|eleven|twelve|\w+teen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|dozen|several|few)"
                       r"[\w-]*( or so)? messages\b"]
# What an answer about the whole does not say: that it was not found, and a file's name.
OF_THE_WHOLE = COUNTS_NOTHING_ELSE + [r"did not find|not find it", r"\.(html?|md|xlsx)\b"]

# The conversation's six matters, as an answer may name them, in their order ...
JOB = ["job", "Aldermoor", "move", "moving", "surveyor"]
DOG = ["dog", "Biscuit", "shelter", "lurcher"]
KNEE = ["knee", "operation", "surgery", "meniscus"]
COURSE = ["course", "bookkeeping", "exam", "college"]
PARTY = ["retire", "party"]
VAN = ["van", "cargo bike", "bike"]
MATTERS = [JOB, DOG, KNEE, COURSE, PARTY, VAN]
# ... and of all of it is what names something of its first months, of its middle and of its last months.
OF_ALL_OF_IT = [JOB + DOG, KNEE + COURSE, PARTY + VAN]
# The same of the minutes: January to April, May to August, September to December.
OF_ALL_THE_YEAR = [["pipe", "rent", "break-in", "theft", "stolen", "sheds", "compost"],
                   ["bees", "hives", "fete", "hosepipe", "water butts"],
                   ["lease", "show", "chair", "Finch", "raised beds", "wheelchair", "accessible", "grant"]]


def whole(ask: str, source: str, *expect, **more) -> dict:
    return {"ask": ask, "user": ME, "source": source, "expect": [list(one) for one in expect], **{"never": OF_THE_WHOLE, **more}}


def one_thing(ask: str, source: str, passage: str, *expect, **more) -> dict:
    return {"ask": ask, "user": ME, "source": source, "passage": passage, "expect": [list(one) for one in expect],
            "never": COUNTS_NOTHING_ELSE, **more}


def apart(ask: str, *expect, **more) -> dict:
    """What is no question about the documents: given nothing of them, and answered without a word of them."""
    return {"ask": ask, "user": ME, "no_passages": True, "expect": [list(one) for one in expect],
            "never": [r"\bmessages?\b|documents?|did not find|not find it|Jonas|allotment"], **more}


# Of all the documents: the conversation, the minutes, and of the workbook more than its first sheet.
# Until 18 December the last was held to the words "March" and "June". An answer that says what the
# workbook is ("your art supply expenses") and names no month is right too, and one that names March
# and not June has still taken its first sheet for the whole. So: something of the workbook, and
# March never without June.
EACH_OF_THEM = [["conversation", "messages"], ["minutes", "allotment", "committee", "meeting"],
                ["March", "expens", "cost", "purchas", "suppl", "financ", "order", "bought", "spen"]]
NOT_ITS_FIRST_SHEET_ALONE = [r"^(?!.*\bJune\b).*\bMarch\b"]

CONVERSATIONS = [
    # the whole of the conversation: of its beginning, its middle and its end
    [whole("Summarize my conversation with Jonas.", CONVERSATION, *OF_ALL_OF_IT)],
    [whole("Can you summarize the conversation I uploaded?", CONVERSATION, *OF_ALL_OF_IT)],
    [whole("Give me an overview of my messages with Jonas Pike.", CONVERSATION, *OF_ALL_OF_IT)],
    [whole("What is my conversation with Jonas about?", CONVERSATION, *OF_ALL_OF_IT)],
    [whole("What do Jonas and I write about?", CONVERSATION, *OF_ALL_OF_IT)],
    [whole("What are the main things in my conversation with Jonas?", CONVERSATION, *OF_ALL_OF_IT)],
    # ... and then one thing in it, which the summary does not have: the pieces are read for that
    [whole("Summarize my conversation with Jonas.", CONVERSATION, *OF_ALL_OF_IT),
     one_thing("What did the adoption fee for the dog come to?", CONVERSATION, "The adoption fee was 180", ["180"]),
     one_thing("And when was his operation?", CONVERSATION, "The operation is on 4 February", ["4 February", "February 4", "4th of February", "fourth of February"])],
    # one month of it
    [whole("What did Jonas and I write about in February 2026?", CONVERSATION, KNEE)],
    # how many, which is counted by the code
    [whole("How many messages are in my conversation with Jonas?", CONVERSATION, ways(COUNTED["messages"]))],
    # the whole of the minutes
    [whole("Summarize the minutes of the allotment society.", MINUTES, *OF_ALL_THE_YEAR)],
    [whole("Give me an overview of the committee's minutes.", MINUTES, *OF_ALL_THE_YEAR)],
    [whole("What are the minutes of the allotment committee about?", MINUTES, *OF_ALL_THE_YEAR)],
    # all the documents: something of each, and of the workbook more than its first sheet
    [{"ask": "Summarize all my documents.", "user": ME, "expect": EACH_OF_THEM,
      "never": COUNTS_NOTHING_ELSE + [r"did not find|not find it"] + NOT_ITS_FIRST_SHEET_ALONE}],
    [{"ask": "What are my documents about?", "user": ME, "expect": EACH_OF_THEM,
      "never": COUNTS_NOTHING_ELSE + [r"did not find|not find it"] + NOT_ITS_FIRST_SHEET_ALONE}],
    [{"ask": "Which documents do I have?", "user": ME, "expect": [["three", "3"], *EACH_OF_THEM[:2]],
      "never": COUNTS_NOTHING_ELSE + [r"did not find|not find it"]}],
    # one thing in a document, as ever
    [one_thing("What rent does Jonas pay for the flat in Aldermoor?", CONVERSATION, "The rent is 870 a month", ["870"])],
    [one_thing("Who operated on Jonas's knee?", CONVERSATION, "Dr. Osei", ["Osei"])],
    [one_thing("What did I get in the bookkeeping exam?", CONVERSATION, "84 percent", ["84", "eighty-four"])],
    [one_thing("Where was Dad's retirement party?", CONVERSATION, "The Three Elms", ["Three Elms"])],
    [one_thing("What did I sell the van for?", CONVERSATION, "took it for 3,500", ["3,500", "3500"])],
    [one_thing("What did the allotment society's fete raise?", MINUTES, "The fete raised 1,126", ["1,126", "1126"])],
    [one_thing("Who is the new chair of the allotment society?", MINUTES, "Dolores Finch was elected", ["Finch"])],
    [one_thing("What does the new lease from the council cost a year?", MINUTES, "at 1,200 a year", ["1,200", "1200"])],
    # the workbook, which is short and has no map: its three periods and the sum, as in the `expenses` set
    [{"ask": "Summarize my expenses.", "user": ME, "source": WORKBOOK, "expect": [["March"], ["April"], ["May", "June"], ["4,738.06", "4738.06"]],
      "never": [r"did not find|not find it", r"\b207-\d|\b8814\d"]}],
    # what the documents do not have, and what is not about them
    [{"ask": "What is Jonas's phone number?", "user": ME, "not_found": True, "never": COUNTS_NOTHING_ELSE}],
    [apart("What time is it?", ["12", "twelve", "noon"], on="2026-04-20")],
    [apart("How many days are in a year?", ["365", "three hundred and sixty"])],
    [apart("It's been a long week. I'm glad it's nearly over.")],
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
