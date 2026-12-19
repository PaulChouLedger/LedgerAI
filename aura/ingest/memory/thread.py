"""
ingest.memory.thread -- What a conversation is about: the documents its last answer was read from.

A question that follows another often says little by itself: "What is his
number?" after "Who is the plumber?". It was searched for together with the
questions before it, four of them at the most, whatever they were about:
after three questions about a sofa and one about a washing machine, "Where
did we buy it?" found the sofa's shop. What it goes on from is one thing,
the answer before it, and that answer was read from somewhere.

    thread = Thread()
    thread.read("Who is the plumber?", rested)      # answered from these passages of the documents
    thread.apart("What is the capital of Norway?")  # asked, and answered with nothing of the documents
    thread.subject.files                            # the documents the conversation is about now
    thread.subject.questions                        # what was asked of them since it is about them
    thread.aside                                    # the last thing asked was not about the documents
    thread.side                                     # the thing it is asked of now, by its own documents

The subject is the documents the last answer that was read from the
documents rests on, with the passages it rests on and the questions asked
of those documents since: an answer from another document begins another
subject, and one from the same goes on with it. Something asked and
answered with nothing of the documents is an aside: the subject stays, for
what comes back to it, and what follows the aside is not searched for
together with what was asked before it.

A conversation may also be asked of one thing of the documents, a firm, a
person, a place: the last thing a question named (named.py). `side` is
that thing's own documents, and whether what is asked now is of them or of
everything else, which is what "mine" is when it is said after the other
firm's lease was asked about. Whoever asks the search sets it: nothing here
reads a question.

It is the conversation's and lasts as long: nothing of it is written
anywhere, and nothing here is printed. It has no model: which passages an
answer rests on is told by the answer's words and by how close the
embedding model has the two (`rests_on`).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from ingest import config, words
from ingest.records import Found


@dataclass
class Subject:
    """What a conversation is about."""
    files: tuple                                    # the documents, by their files' names
    passages: tuple                                 # the passages the last answer from them rests on, by number
    questions: list = field(default_factory=list)   # what was asked of them since, in its order


class Thread:
    """One conversation, by what it is about."""

    def __init__(self) -> None:
        self.subject: Optional[Subject] = None
        self.aside = False          # the last thing asked was answered with nothing of the documents
        self.side: Optional[tuple] = None       # (a thing's own documents, whether it is asked of every other)

    def begin(self) -> None:
        """A new conversation: it is about nothing yet."""
        self.subject, self.aside, self.side = None, False, None

    def keep_to(self, earlier: list[str]) -> None:
        """`earlier` is what was asked in this conversation and is still before whoever answers:
        what is not among it any more is no longer gone on from. With nothing asked before, the
        conversation is a new one."""
        if not earlier:
            self.begin()
        elif self.subject is not None:
            self.subject.questions = [asked for asked in self.subject.questions if asked in earlier]
            if not self.subject.questions:
                self.begin()

    def read(self, said: str, rested: list[Found]) -> None:
        """`said` was answered from the documents, and the answer rests on the passages `rested`.
        When one of them is of a document the conversation was about, it goes on with that;
        otherwise it is about these from here. An answer that rests on nothing (the documents did
        not have it) leaves the conversation about what it was about."""
        self.aside = False
        files = tuple(dict.fromkeys(passage.file for passage in rested))
        if not files:
            return
        passages = tuple(passage.id for passage in rested if passage.id)
        goes_on = self.subject is not None and set(files) & set(self.subject.files)
        self.subject = Subject(files, passages, [*(self.subject.questions if goes_on else ()), said])

    def apart(self, said: str) -> None:
        """`said` asked for something and was answered with nothing of the documents."""
        self.aside = True


def rests_on(answer: str, asked: str, given: list[Found], near: list[float]) -> list[Found]:
    """The passages of `given` that `answer`, given to the question `asked`, rests on: the one
    that has most of what the answer says and the question did not, and is closest to the answer
    for the embedding model (`near`: how close each of `given` is, in their order), and any
    other that is nearly as much so, RESTS_ON at the most. Nothing when nothing was given."""
    if not given:
        return []
    says = [word for word in words.asked(answer) if word not in words.asked(asked)] or words.asked(answer)
    scored = []
    for passage, close in zip(given, near):
        has = set(words.asked(f"{passage.heading} {passage.text}"))
        share = sum(word in has for word in says) / len(says) if says else 0.0
        scored.append((close + config.RESTS_ON_WORDS * share, passage))
    best = max(score for score, _ in scored)
    rested = [passage for score, passage in sorted(scored, key=lambda one: -one[0]) if score >= best - config.RESTS_ON_WITHIN]
    return rested[:config.RESTS_ON]
