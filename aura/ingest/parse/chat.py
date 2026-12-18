"""
ingest.parse.chat -- A conversation exported from a messenger: its messages one by one, and what is counted of it.

Read as any page is, a message of such an export was three paragraphs (the
time of day, the name, the words), the day it was written on stood in no
text of the page, and a name stood once for several messages of one person.
So a conversation is read as what it is. Each message is one block that says
when it was written, who wrote it and what it says, under the month it was
written in:

    March 2026
    4 March, 18:02, Tobias Renner: The mooring fee went up again.
    4 March, 18:10, Mara Lind: (a photo)

and what a question about the whole needs is counted here, by the code: how
many messages, whose, from when to when, how many in each month.

Two exports are told, each by how it is built and not by its name:

- a web page as Telegram writes it (parse/chat_page.py);
- a text file as WhatsApp writes it: each message a line that begins with
  the day, the time and the name, "[14/06/2025, 18:02:11] Mara Lind: ..." or
  "14/06/2025, 18:02 - Mara Lind: ...", and goes on over the lines after it
  that begin with none.

Any other page or text is not a conversation here. What is in a message
besides words is said in brackets ("(a photo)"); a picture or a file is
never opened, and nothing the page names is fetched.
"""

from __future__ import annotations

import datetime
import re
from collections import Counter
from dataclasses import dataclass
from typing import Optional

from ingest.records import TURN, Block, Parsed

# A page or a text is a conversation from this many messages on. Fewer are read as any page is.
MESSAGES_FROM = 3
# The longest a name may be. A line of a text file with more before its first colon is no message.
NAME_CHARS = 60

MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December")
_MONTH = {name.lower(): number for number, name in enumerate(MONTHS, 1)}
_MONTH.update({name[:3].lower(): number for number, name in enumerate(MONTHS, 1)})

# "14.06.2025 18:02:11" (Telegram, and after it "UTC+02:00"), "14 June 2025, 18:02:11", "2025-06-14 18:02:11".
_DOTTED = re.compile(r"(\d{1,2})\.(\d{1,2})\.(\d{4})[ ,T]+(\d{1,2}):(\d{2})(?::(\d{2}))?")
_NAMED = re.compile(r"(\d{1,2}) ([A-Za-z]{3,9}) (\d{4})(?:[ ,T]+(\d{1,2}):(\d{2})(?::(\d{2}))?)?")
_ISO = re.compile(r"(\d{4})-(\d{1,2})-(\d{1,2})[ T]+(\d{1,2}):(\d{2})(?::(\d{2}))?")
_TIME = re.compile(r"(\d{1,2})[:.](\d{2})(?:[:.](\d{2}))?(?:[\s\u202f]?([AaPp])\.?\s?[Mm]\.?)?")


@dataclass(frozen=True)
class Message:
    when: Optional[datetime.datetime]   # the day and the time it was written; None when the export does not say
    written: str                        # the day and time as the export writes them, for when `when` is None
    who: str                            # who wrote it; "" when the export does not say
    text: str                           # what it says; "(a photo)" and the like for what is not words


def _moment(year, month, day, hour=0, minute=0, second=0) -> Optional[datetime.datetime]:
    try:
        return datetime.datetime(int(year), int(month), int(day), int(hour or 0), int(minute or 0), int(second or 0))
    except (TypeError, ValueError):
        return None


def when(written: str) -> Optional[datetime.datetime]:
    """The day and time `written` says, in one of the ways an export writes them; None for any other."""
    found = _DOTTED.search(written)
    if found:
        day, month, year, *time = found.groups()
        return _moment(year, month, day, *time)
    found = _ISO.search(written)
    if found:
        return _moment(*found.groups())
    found = _NAMED.search(written)
    if found and found.group(2).lower() in _MONTH:
        day, month, year, *time = found.groups()
        return _moment(year, _MONTH[month.lower()], day, *time)
    return None


def _time_of_day(written: str) -> Optional[datetime.time]:
    found = _TIME.search(written)
    if not found:
        return None
    hour, minute, second, half = found.groups()
    hour = int(hour)
    if half:
        hour = hour % 12 + (12 if half.lower() == "p" else 0)
    try:
        return datetime.time(hour, int(minute), int(second or 0))
    except ValueError:
        return None


# ── A text file ──────────────────────────────────────────────────────────────

# "[14/06/2025, 18:02:11] " and "14/06/2025, 18:02 - ", with the marks a phone puts before them.
# In brackets with a space after them, or with a dash between two spaces: a line that begins with a
# day and a time and has neither (a log, a diary) is no message.
_LINE = re.compile(r"^[\u200e\u200f\ufeff]*(\[)?(\d{1,4})([./-])(\d{1,2})\3(\d{2,4}),?\s"
                   r"(\d{1,2}[:.]\d{2}(?:[:.]\d{2})?(?:[\s\u202f]?[AaPp]\.?\s?[Mm]\.?)?)(?(1)\]\s|\s[-\u2013]\s)(.*)$")
_MARKS = " \u200e\u200f"


def of_a_text(text: str) -> Optional[tuple]:
    """(the messages, "") of a text file that is a conversation's export; None for one that is not."""
    lines = [line for line in text.splitlines() if line.strip()]
    if len(lines) < MESSAGES_FROM or not _LINE.match(lines[0]):
        return None
    read: list = []                         # of each message: the three numbers of its day, its time, who, its lines, as written
    for line in lines:
        found = _LINE.match(line)
        if found:
            _bracket, first, _mark, second, third, time, rest = found.groups()
            who, colon, words = rest.partition(": ")
            if colon and len(who) <= NAME_CHARS:
                read.append([(first, second, third), time, who.strip(_MARKS + "~"), [words.strip(_MARKS)],
                             line[:found.start(7)].strip(" -\u2013[]\u200e\u200f\ufeff")])
            else:
                read.append(None)           # what the messenger itself says: no message, and no part of one
        elif read and read[-1]:
            read[-1][3].append(line.strip())
    read = [message for message in read if message]
    if len(read) < MESSAGES_FROM:
        return None
    # Which of the first two numbers is the day: the one that is over twelve somewhere. When neither
    # is, in the whole file, it is not known, and no day is said.
    days = [numbers for numbers, *_rest in read]
    year_first = all(len(first) == 4 for first, _second, _third in days)
    day_first = any(int(first) > 12 for first, _second, _third in days)
    month_first = any(int(second) > 12 for _first, second, _third in days)
    messages = []
    for (first, second, third), time, who, words, written in read:
        of_day, moment = _time_of_day(time), None
        if of_day is not None and (year_first or day_first != month_first):
            year, month, day = (first, second, third) if year_first else (third, second, first) if day_first \
                else (third, first, second)
            year = int(year) + (2000 if len(year) <= 2 else 0)
            moment = _moment(year, month, day, of_day.hour, of_day.minute, of_day.second)
        messages.append(Message(moment, written, who, " ".join(" ".join(words).split()) or "(something that is not words)"))
    return messages, ""


# ── What is made of them ─────────────────────────────────────────────────────

def parsed(messages: list, title: str = "") -> Parsed:
    """A conversation as a file that was read: each message a block that says its day, its time,
    who wrote it and what it says, under the month it was written in; and what was counted."""
    blocks = []
    for message in messages:
        if message.when is not None:
            heading = f"{MONTHS[message.when.month - 1]} {message.when.year}"
            at = f"{message.when.day} {MONTHS[message.when.month - 1]}, {message.when:%H:%M}"
        else:
            heading, at = "", message.written
        blocks.append(Block(", ".join(part for part in (at, message.who) if part) + ": " + message.text, heading, kind=TURN))
    return Parsed(blocks, counted(messages, title))


def counted(messages: list, title: str = "") -> dict:
    """What is counted of the conversation as a whole, in plain lists and text:

        {"kind": "conversation", "title": "Tobias Renner", "messages": 1412,
         "by": [["Tobias Renner", 804], ["Mara Lind", 608]],      who wrote how many, the most first
         "first": "2025-06-14", "last": "2026-10-20",             the days of the first and the last
         "months": [["2025-06", 80], ...]}                        how many in each month, in order

    "first", "last" and "months" are left out when the export does not say the days."""
    by = Counter(message.who for message in messages if message.who)
    found: dict = {"kind": "conversation", "title": title, "messages": len(messages),
                   "by": [[who, count] for who, count in sorted(by.items(), key=lambda one: (-one[1], one[0]))]}
    dated = sorted(message.when for message in messages if message.when is not None)
    if dated and len(dated) == len(messages):
        months = Counter(f"{moment.year}-{moment.month:02d}" for moment in dated)
        found.update(first=dated[0].date().isoformat(), last=dated[-1].date().isoformat(),
                     months=[[month, months[month]] for month in sorted(months)])
    return found
