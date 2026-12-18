"""
ingest.parse.chat_page -- A conversation as Telegram exports it: a web page, a message an element.

Each message is an element of the class "message", with its time in one of
the class "date" (the day and time in that element's title), its sender in
"from_name", left out when it is the sender of the message before
("joined"), and its words in "text". It is told by how it is built, not by
its name. A picture or a file in it is never opened, and nothing the page
names is fetched.
"""

from __future__ import annotations

import datetime
import re
from html.parser import HTMLParser
from typing import Optional

from ingest.parse.chat import MESSAGES_FROM, Message, _DOTTED, _NAMED, _time_of_day, when

_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}
# What a message holds that is not words, by what a class of an element in it has in its name; of
# several, the one that stands first here.
_KINDS = (("photo", "a photo"), ("video", "a video"), ("sticker", "a sticker"), ("voice", "a voice message"),
          ("audio", "a sound file"), ("call", "a call"), ("location", "a place on the map"), ("contact", "a contact"),
          ("poll", "a poll"), ("file", "a file"), ("document", "a file"), ("media", "something that is not words"))
# Inside these a name and a time are not the message's own: what it answers, and what was passed on.
_NOT_ITS_OWN = {"reply_to", "forwarded", "forwarded_from"}
_SAID = ("time", "who", "text", "passed_on", "note")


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
            self._outside_a_message(classes)
        elif not (self._now["service"] or self._into and self._into[0] in ("text", "passed_on")):
            self._inside_a_message(about, classes)      # (what is set in bold or linked inside its words is part of them)

    def _outside_a_message(self, classes: frozenset) -> None:
        if "message" in classes:
            self._at = len(self._open) - 1
            self._now = {"service": "service" in classes, "joined": "joined" in classes, "written": "", "kinds": [],
                         **{key: [] for key in _SAID}}
            if self._now["service"]:
                self._into = ("note", len(self._open))
        elif "bold" in classes and not self.messages and not self.title and self._into is None \
                and any("page_header" in element[1] for element in self._open):
            self._now = {"title": []}
            self._into = ("title", len(self._open))

    def _inside_a_message(self, about: dict, classes: frozenset) -> None:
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
        said = {key: " ".join("".join(now[key]).split()) for key in _SAID}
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
