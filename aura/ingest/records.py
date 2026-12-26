"""
ingest.records -- What the ingest's modules hand one another.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

# What a document is in: it has arrived and is being worked on; it can be asked about; nothing
# could be made of it.
NEW, READY, ERROR = "new", "ready", "error"

# What a job is in: to be done; being done (or left so by a process that ended); done; given up.
WAITING, RUNNING, DONE, FAILED = "waiting", "running", "done", "failed"


@dataclass(frozen=True)
class Exchange:
    """One thing the user said and what she answered (memory/keep.py)."""
    at: str                 # when, by the board's clock: "2026-12-19T08:15:00"
    said: str               # what he said, as it was heard
    answered: str           # what she answered, word for word
    given: tuple = ()       # the passages she was given for it, by number: never their text
    id: int = 0             # its number once it is put away
    thread: int = 0         # ... and its conversation's


class Unreadable(Exception):
    """Nothing can be made of a file, and why, in words for the user (a PDF that wants a
    password, a kind of file that is not read). It is a stage's answer, not its failure: the
    file is not tried again until it changes."""


@dataclass(frozen=True)
class Document:
    id: int
    name: str               # the file's name in data/input/
    sha256: str             # of its bytes: what a stage's work is done once for
    size: int
    mtime_ns: int
    state: str              # NEW, READY or ERROR
    error: str              # why nothing could be made of it; "" otherwise
    kind: str               # which kind of document it is; "" while nobody has said
    kind_sure: float        # how sure that is, 0 to 1
    counted: dict           # what the code counted of it as a whole (a conversation's messages)
    progress: float         # how far the work on it is, 0 to 1, while it is NEW
    pages: int = 0          # how many pages it has; 0 of a file without pages
    pictures: int = 0       # how many of them were pictures, whose text was read from the picture


# What a block of a file is: a paragraph (an item of a list is one too), a row of a table, a
# message of a conversation.
PARAGRAPH, ROW, TURN = "paragraph", "row", "turn"


@dataclass(frozen=True)
class Block:
    """A piece of a file as its reader gives it, in the file's order: what a reader of the
    document would call one paragraph."""
    text: str
    heading: str = ""                   # the heading it stands under; "" when there is none
    page: Optional[int] = None          # the page it is on, the first being 1; None in a file without pages
    kind: str = PARAGRAPH


@dataclass(frozen=True)
class Parsed:
    """A file as it was read."""
    blocks: list
    counted: dict = field(default_factory=dict)     # what the code counted of it as a whole; {} of most
    pictures: int = 0       # how many of its pages were pictures, whose text was read from the picture


@dataclass(frozen=True)
class Span:
    """Something that stands in a passage as written: a date, an amount, a number of an order."""
    type: str
    as_written: str
    at: int                             # where in the passage's text it begins
    from_day: Optional[str] = None      # a date's first and last day, once they are worked out
    to_day: Optional[str] = None
    sure: float = 1.0                   # how sure those days are (dates.py); of one not worked out, why not


@dataclass(frozen=True)
class Cut:
    """A passage as it is cut from a document, before it is kept. Two with the same heading and
    text are the same passage, wherever they stand."""
    heading: str            # the heading it stands under; "" when there is none
    text: str
    # Where its text stands in the document: (where in `text` it begins, page, paragraph,
    # sentence) of each paragraph in it or part of one.
    parts: tuple = field(default=(), compare=False)
    spans: tuple = field(default=(), compare=False)         # the Spans in it


@dataclass(frozen=True)
class Passage:
    id: int                 # never given to another passage, also when this one is gone
    document: int
    order: int              # its place in the document, from 0
    heading: str
    text: str
    parts: tuple = field(default=(), compare=False)


@dataclass(frozen=True)
class Indexed:
    """A passage's words as they are looked up by: what the search by words is given of it."""
    heading: str
    text: str
    sentences: tuple = ()   # each sentence of the text, for which passage says something in one sentence


@dataclass(frozen=True)
class Found:
    """A passage as the search gives it to the chat side."""
    file: str               # the name of the file it is from
    heading: str            # the heading it stands under; "" when there is none
    text: str
    score: float            # how close the passage is to the question, 1 at the most
    parts: tuple = field(default=(), compare=False)     # where its text stands in the document, as a Cut's
    id: int = field(default=0, compare=False)           # the passage's number in the store; 0 of what is no passage of a document


@dataclass(frozen=True)
class Job:
    document: int
    stage: str
    version: str            # the way the stage was made when this was noted
    state: str              # WAITING, RUNNING, DONE or FAILED
    tries: int              # how often it was begun and did not end well
    why: str = ""           # what the last failure was: the error's kind, never its words
