"""
ingest.parse.hyphens -- A hyphen at the end of a line of a PDF: the word's own, or the page's.

A line ends in a hyphen for two reasons: the word has one ("long-", "term"),
or the program that set the page broke a word that did not fit ("deduct-",
"ible"). The document itself says which, by the words it has elsewhere,
where no line ends:

- a capital or a number either side of it ("Co-", "Founder"; "AI-",
  "driven"), or a hyphen earlier in the same word ("pay-as-you-", "go"): the
  word's own;
- the two halves written as one word elsewhere: a broken word;
- the two halves written with the hyphen elsewhere, or each a word of the
  document by itself: the word's own;
- otherwise as most of the document's others: the word's own when
  config.HYPHENS_TELL or more were told so and none was told broken ("know-",
  "how" in a document that never breaks a word), and a broken word in any
  other document.

A paper of 29 pages has 21 lines that end in a hyphen, every one a word's
own; taken for broken words they read "longterm", "decisionmaking",
"datadriven".
"""

from __future__ import annotations

import re
from collections import Counter

from ingest import config

# Stands where a line ended in a hyphen, until told() has said whether the hyphen is the word's own.
LINE_END = "\x00"

_HALVES = re.compile(rf"([^\s{LINE_END}]+){LINE_END}([^\W_]+)")


def ends_in_one(text: str, next_line: str) -> bool:
    """Whether `text` ends in a hyphen after which the word goes on in `next_line`."""
    return bool(re.search(r"[^\W_]-$", text)) and next_line[:1].isalnum()


def told(texts: list[str]) -> list[str]:
    """`texts`, the blocks of one document, with each LINE_END in them made a hyphen or nothing."""
    if not any(LINE_END in text for text in texts):
        return texts
    elsewhere = " ".join(re.sub(rf"[^\W_]+{LINE_END}[^\W_]+", " ", text) for text in texts).lower()
    words = Counter(re.findall(r"[^\W\d_]+", elsewhere))
    hyphened = Counter(re.findall(r"[^\W\d_]+-[^\W\d_]+", elsewhere))
    own: dict = {}              # (the half before, the half after) -> the hyphen is the word's own; None: not told
    for text in texts:
        for before, after in _HALVES.findall(text):
            first, second = _last_word(before), after
            if (first, second) in own:
                continue
            if not (first[-1].islower() and second[0].islower()) or "-" in before:
                own[first, second] = True
            elif words[(first + second).lower()]:
                own[first, second] = False
            elif hyphened[f"{first}-{second}".lower()] or (words[first.lower()] and words[second.lower()]):
                own[first, second] = True
            else:
                own[first, second] = None
    by_the_document = [is_own for (first, second), is_own in own.items()
                       if is_own is not None and first[-1].islower() and second[0].islower()]
    others = len(by_the_document) >= config.HYPHENS_TELL and all(by_the_document)

    def joined(match) -> str:
        is_own = own.get((_last_word(match.group(1)), match.group(2)))
        return match.group(1) + ("-" if (others if is_own is None else is_own) else "") + match.group(2)

    return [_HALVES.sub(joined, text) if LINE_END in text else text for text in texts]


def _last_word(before: str) -> str:
    return re.findall(r"[^\W_]+$", before)[0]
