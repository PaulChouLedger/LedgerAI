"""
ingest.matters -- What a document treats, heading by heading, where its headings say it.

    matters.headings(passages, parts)               what its headings name, where they are more than its parts
    matters.under_headings(passages, parts, 3000)   ... each with the first sentence under it, in 3,000 characters

A question for the whole of a long document is given the whole of it in
short (llm/library.py): what the model wrote of the whole and of each part
when it read the document through (llm/reads.py). The parts are cut by
size. A committee's minutes of twelve meetings, each with its matter under
a heading of its own, was read through in two parts, and the notes of the
two named some of the twelve: "Summarize the minutes" and "Give me an
overview of the committee's minutes" were answered with repairs, rents,
security and a lease, and without the bees on plot 31, the fete or the
hosepipe ban (the `whole` set, 18 December).

A document that has headings says its matters itself, and no model is
asked for them: what it treats is what its headings name, and the first
sentence under each says what of it. They are given after what the whole is
about and before the notes on the parts; given after the notes, the
overview was still the sentence about the whole said again.

A document whose headings are only its parts' names (a conversation's
months, a workbook's sheets), or say only when or which part ("Chapter 3",
"May 2026"), has none: its parts' notes are what it treats.

**Matters the model writes were tried and are not here** (19 December, the
Mac): a part of a conversation asked after its notes for the things that
happened once in it, a line each, placed on its passages, and the search
lifting a passage to its closest matter. The exam result said in one
message among a month's talk of a party ("I passed! 84 percent.") was in
none of May's matters, which said the notes again; and the model keeps
nothing of one prompt for the next (the same prompt again took as long), so
the part was read twice: a conversation of fourteen parts was read through
in 413 s where it took 214 s.
"""

from __future__ import annotations

import re

# A heading that says only when, or which part: it names no matter.
_ONLY_WHEN = re.compile(r"^(?:(?:part|section|chapter|page|sheet)\s+\d+|"
                        r"(?:January|February|March|April|May|June|July|August|September|October|November|December)"
                        r"(?:\s+\d{4})?|\d{4})$", re.IGNORECASE)
_FIRST_SENTENCE = re.compile(r"^(.+?[.!?])(?=\s|$)", re.DOTALL)


def headings(passages: list[tuple[str, str]], parts: list[str]) -> list[str]:
    """What the headings of a document name, in its order, each once: of `passages` ((heading,
    text) in the document's order), where they are more than the names of its `parts`. None of a
    document whose headings only say when or which part."""
    named, seen = [], set()
    for heading, _text in passages:
        heading = " ".join((heading or "").split())
        if heading and heading not in seen and not _ONLY_WHEN.match(heading):
            seen.add(heading)
            named.append(heading)
    called = {" ".join(part.split()) for part in parts}
    if len(named) <= max(1, len(parts)) or set(named) <= called:
        return []
    return named


def under_headings(passages: list[tuple[str, str]], parts: list[str], chars: int) -> list[str]:
    """What a document treats, heading by heading (`headings`): a line each, the heading and the
    first sentence under it, in `chars` characters or about that. The sentences are shortened alike
    to fit; a heading is never left out for room."""
    named = headings(passages, parts)
    if not named:
        return []
    first: dict = {}
    for heading, text in passages:
        heading = " ".join((heading or "").split())
        if heading in named and heading not in first:
            sentence = _FIRST_SENTENCE.match(" ".join(text.split()))
            first[heading] = sentence.group(1) if sentence else " ".join(text.split())
    room = max(0, chars - sum(len(heading) + 3 for heading in named)) // len(named)
    lines = []
    for heading in named:
        said = first.get(heading, "")
        said = said if len(said) <= room else (said[:room].rsplit(" ", 1)[0] + " ..." if room >= 20 else "")
        lines.append(f"{heading}: {said}" if said else heading)
    return lines
