"""
rag.chats -- A conversation exported from a messenger: its messages one by one, and what is counted of it.

    chats.of_a_page(text)       the messages of a web page that is such an export, or None
    chats.of_a_text(text)       the messages of a text file that is one, or None
    chats.blocks(messages)      the messages as the paragraphs of a document, a month a heading
    chats.facts(messages)       what the code counts of the whole: how many, who, from when to when
    chats.described(facts)      that, in words: "a conversation of 1,430 messages, from ..."
    chats.by_month(facts)       how many messages each month has, in words

The user sent the Orin NX a conversation of sixteen months on 15 December, a
web page of 650 KB, and asked for a summary of it. Read as any page is, a
message was three paragraphs, the time of day, the name and the words: the
day it was written on stands in no text of the page, and every third message
had no name, because a messenger writes the name once for several messages
of one person. She was given seven pieces of that, and said of about 1,400
messages that there were twenty-eight.

So a conversation is read as what it is. Each message is one paragraph that
says when it was written, who wrote it and what it says, under the month it
was written in:

    March 2026
    4 March, 18:02, Tobias Renner: The mooring fee went up again.
    4 March, 18:03, Tobias Renner: 310 a quarter now.
    4 March, 18:10, Mara Lind: (a photo)

and what a question about the whole needs is counted here, by the code, and
kept with the document (rag/ingest.py), so that the model never counts.

Two exports are told, each by how it is built and not by its name:

- a web page as Telegram writes it: each message an element of the class
  "message", with its time in one of the class "date" (the day and time in
  that element's title), its sender in "from_name", left out when it is the
  sender of the message before ("joined"), and its words in "text";
- a text file as WhatsApp writes it: each message a line that begins with
  the day, the time and the name, "[14/06/2025, 18:02:11] Mara Lind: ..." or
  "14/06/2025, 18:02 - Mara Lind: ...", and goes on over the lines after it
  that begin with none.

Any other page or text is not a conversation here, and is read as it was.
What is in a message besides words is said in brackets ("(a photo)"); a
picture or a file is never opened, and nothing the page names is fetched.

Nothing here knows the app, and nothing but the standard library is used.
"""

from __future__ import annotations

import datetime
import re
from collections import Counter
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Optional

# A page or a text is a conversation from this many messages on. Fewer are read as any page is.
MESSAGES_FROM = 3
# How many of those who wrote are named with their count; the others are counted together.
NAMED = 6
# The longest a name may be. A line of a text file with more before its first colon is no message.
NAME_CHARS = 60

_MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
           "November", "December")
_MONTH = {name.lower(): number for number, name in enumerate(_MONTHS, 1)}
_MONTH.update({name[:3].lower(): number for number, name in enumerate(_MONTHS, 1)})


@dataclass(frozen=True)
class Message:
    when: Optional[datetime.datetime]   # the day and the time it was written; None when the export does not say
    written: str                        # the day and time as the export writes them, for when `when` is None
    who: str                            # who wrote it; "" when the export does not say
    text: str                           # what it says; "(a photo)" and the like for what is not words


# ── When ─────────────────────────────────────────────────────────────────────

# "14.06.2025 18:02:11" (Telegram, and after it "UTC+02:00"), "14 June 2025, 18:02:11", "2025-06-14 18:02:11".
_DOTTED = re.compile(r"(\d{1,2})\.(\d{1,2})\.(\d{4})[ ,T]+(\d{1,2}):(\d{2})(?::(\d{2}))?")
_NAMED = re.compile(r"(\d{1,2}) ([A-Za-z]{3,9}) (\d{4})(?:[ ,T]+(\d{1,2}):(\d{2})(?::(\d{2}))?)?")
_ISO = re.compile(r"(\d{4})-(\d{1,2})-(\d{1,2})[ T]+(\d{1,2}):(\d{2})(?::(\d{2}))?")
_TIME = re.compile(r"(\d{1,2})[:.](\d{2})(?:[:.](\d{2}))?(?:[\s\u202f]?([AaPp])\.?\s?[Mm]\.?)?")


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


# ── A web page ───────────────────────────────────────────────────────────────

_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}
# What a message holds that is not words, by what a class of an element in it has in its name; of
# several, the one that stands first here.
_KINDS = (("photo", "a photo"), ("video", "a video"), ("sticker", "a sticker"), ("voice", "a voice message"),
          ("audio", "a sound file"), ("call", "a call"), ("location", "a place on the map"), ("contact", "a contact"),
          ("poll", "a poll"), ("file", "a file"), ("document", "a file"), ("media", "something that is not words"))
# Inside these a name and a time are not the message's own: what it answers, and what was passed on.
_NOT_ITS_OWN = {"reply_to", "forwarded", "forwarded_from"}


class _Export(HTMLParser):
    """The messages of a page built as Telegram's export is, in `messages`, and the conversation's
    name as the page's top has it, in `title`."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.messages: list[Message] = []
        self.title = ""
        self._open: list[tuple[str, frozenset]] = []    # the elements that are open: (tag, its classes)
        self._at: Optional[int] = None                  # how many were open when the message being read began
        self._now: dict = {}                            # the message being read
        self._into: Optional[tuple[str, int]] = None    # what the text read now is part of, and where that began
        self._who = ""                                  # who wrote the message before
        self._day: Optional[datetime.date] = None       # the day the page last said between two messages

    def _inside(self, classes) -> bool:
        return any(element[1] & classes for element in self._open[self._at or 0:])

    def handle_starttag(self, tag, attrs):
        about = dict(attrs)
        classes = frozenset((about.get("class") or "").split())
        if tag == "br" and self._into:
            self._now[self._into[0]].append(" ")
        if tag in _VOID:
            return
        self._open.append((tag, classes))
        if self._at is None:
            if "message" in classes:
                self._at = len(self._open) - 1
                self._now = {"service": "service" in classes, "joined": "joined" in classes, "written": "",
                             "time": [], "who": [], "text": [], "passed_on": [], "note": [], "kinds": []}
                if self._now["service"]:
                    self._into = ("note", len(self._open))
            elif "bold" in classes and not self.messages and not self.title and self._into is None \
                    and any("page_header" in element[1] for element in self._open):
                self._now = {"title": []}
                self._into = ("title", len(self._open))
            return
        if self._now["service"] or self._into and self._into[0] in ("text", "passed_on"):
            return                                      # (what is set in bold or linked inside it is part of it)
        own = not self._inside(_NOT_ITS_OWN - classes)
        take = None
        if "date" in classes and own and not self._now["written"] and not self._now["time"]:
            self._now["written"] = (about.get("title") or "").strip()
            take = "time"
        elif "from_name" in classes:
            take = "who" if own and not self._now["who"] else "passed_on" if not own else None
        elif "forwarded_from" in classes:
            take = "passed_on"
        elif "text" in classes and not self._inside({"reply_to", "media_wrap", "page_header"}):
            take = "text"
        elif "webpage_title" in classes:
            take = "note"
        if not self._inside({"reply_to"}):
            self._now["kinds"] += [number for number, (of_class, _kind) in enumerate(_KINDS)
                                   if any(of_class in name for name in classes)]
        if take and self._into is None:
            self._into = (take, len(self._open))

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in _VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        for at in range(len(self._open) - 1, -1, -1):
            if self._open[at][0] == tag:
                del self._open[at:]
                break
        else:
            return
        if self._into and len(self._open) < self._into[1]:
            if self._into[0] == "title":
                self.title = " ".join("".join(self._now["title"]).split())
                self._now = {}
            self._into = None
        if self._at is not None and len(self._open) <= self._at:
            self._end()

    def handle_data(self, data):
        if self._into:
            self._now[self._into[0]].append(data)

    def close(self):
        super().close()
        if self._at is not None:
            self._end()

    def _end(self) -> None:
        """The message being read is over."""
        now, self._at, self._into, self._now = self._now, None, None, {}
        said = {key: " ".join("".join(now[key]).split()) for key in ("time", "who", "text", "passed_on", "note")}
        if now["service"]:
            day = when(said["note"])        # between two days the page says the new one; anything else is no message
            if day is not None:
                self._day = day.date()
            return
        if not said["time"] and not now["written"]:
            return                          # an element of that class with no time in it is no message
        moment = when(now["written"])
        if moment is None and self._day is not None and _time_of_day(said["time"]):
            moment = datetime.datetime.combine(self._day, _time_of_day(said["time"]))
        who = said["who"] or (self._who if now["joined"] else "")
        self._who = who or self._who
        text = said["text"]
        if said["note"]:
            text = f"{text} ({said['note']})".strip()
        if not text:
            text = f"({_KINDS[min(now['kinds'])][1]})" if now["kinds"] else "(something that is not words)"
        if said["passed_on"]:
            of_whom = re.sub(r"^forwarded from\s*", "", _NAMED.sub("", _DOTTED.sub("", said["passed_on"])),
                             flags=re.IGNORECASE).strip(" ,")
            text = f"(passed on from {of_whom}) {text}" if of_whom else f"(passed on) {text}"
        self.messages.append(Message(moment, now["written"] or said["time"], who, text))


def of_a_page(text: str) -> Optional[tuple]:
    """(the messages, the conversation's name) of a web page that is a conversation's export; None
    for a page that is not."""
    if "message" not in text or "from_name" not in text:
        return None                         # not worth reading twice
    page = _Export()
    try:
        page.feed(text)
        page.close()
    except Exception:                       # whatever it is, it is read as a page
        return None
    if len(page.messages) < MESSAGES_FROM or not any(message.who for message in page.messages):
        return None
    return page.messages, page.title


# ── A text file ──────────────────────────────────────────────────────────────

# "[14/06/2025, 18:02:11] " and "14/06/2025, 18:02 - ", with the marks a phone puts before them.
# In brackets with a space after them, or with a dash between two spaces: a line that begins with a
# day and a time and has neither (a log, a diary) is no message.
_LINE = re.compile(r"^[\u200e\u200f\ufeff]*(\[)?(\d{1,4})([./-])(\d{1,2})\3(\d{2,4}),?\s"
                   r"(\d{1,2}[:.]\d{2}(?:[:.]\d{2})?(?:[\s\u202f]?[AaPp]\.?\s?[Mm]\.?)?)(?(1)\]\s|\s[-\u2013]\s)(.*)$")


def of_a_text(text: str) -> Optional[tuple]:
    """(the messages, "") of a text file that is a conversation's export; None for one that is not."""
    lines = [line for line in text.splitlines() if line.strip()]
    if len(lines) < MESSAGES_FROM or not _LINE.match(lines[0]):
        return None
    read: list[list] = []                   # [the three numbers of the day, the time, who, the words]
    for line in lines:
        found = _LINE.match(line)
        if found:
            _bracket, first, _mark, second, third, time, rest = found.groups()
            who, colon, words = rest.partition(": ")
            if colon and len(who) <= NAME_CHARS:
                read.append([(first, second, third), time, who.strip(" \u200e\u200f~"), [words.strip(" \u200e\u200f")],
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

def blocks(messages: list) -> list[tuple[str, str]]:
    """The messages as the paragraphs of a document, each (heading, text): the heading is the month
    it was written in, and the text says the day, the time, who and what."""
    found = []
    for message in messages:
        if message.when is not None:
            heading = f"{_MONTHS[message.when.month - 1]} {message.when.year}"
            at = f"{message.when.day} {_MONTHS[message.when.month - 1]}, {message.when:%H:%M}"
        else:
            heading, at = "", message.written
        found.append((heading, ", ".join(part for part in (at, message.who) if part) + ": " + message.text))
    return found


def facts(messages: list, title: str = "") -> dict:
    """What is counted of the conversation as a whole, as the index keeps it (plain lists and text):

        {"kind": "conversation", "title": "Tobias Renner", "messages": 1412,
         "by": [["Tobias Renner", 804], ["Mara Lind", 608]],      who wrote how many, the most first
         "first": "2025-06-14", "last": "2026-10-20",             the days of the first and the last
         "months": [["2025-06", 80], ...]}                        how many in each month, in order

    "first", "last" and "months" are left out when the export does not say the days."""
    by = Counter(message.who for message in messages if message.who)
    counted: dict = {"kind": "conversation", "title": title, "messages": len(messages),
                     "by": [[who, count] for who, count in sorted(by.items(), key=lambda one: (-one[1], one[0]))]}
    dated = sorted(message.when for message in messages if message.when is not None)
    if dated and len(dated) == len(messages):
        months = Counter(f"{moment.year}-{moment.month:02d}" for moment in dated)
        counted.update(first=dated[0].date().isoformat(), last=dated[-1].date().isoformat(),
                       months=[[month, months[month]] for month in sorted(months)])
    return counted


def _day(iso: str) -> str:
    """ "14 June 2025" for "2025-06-14"."""
    year, month, day = iso.split("-")
    return f"{int(day)} {_MONTHS[int(month) - 1]} {year}"


def _so_many(count: int) -> str:
    return "one message" if count == 1 else f"{count:,} messages"


def is_one(counted) -> bool:
    """Whether `counted`, as the index keeps it of a document, is of a conversation."""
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
