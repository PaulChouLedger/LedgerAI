"""
ingest.chunk -- The blocks of a file cut into passages, each with where it stands.

A passage is what the search finds and the model is given: a few sentences
that belong together, with the heading they stand under. Neighbours under
one heading are kept together up to config.PASSAGE_CHARS; a paragraph longer
than that is cut where a sentence ends, and each later piece of it begins
with the paragraph's first sentence, so that it says whom it is about.

A passage says where its words stand (`parts`): for each paragraph in it or
part of one, where in the passage's text it begins, the page, the paragraph
on that page and the sentence of that paragraph it begins with. They are
counted from 1, as a reader would count them: a paragraph from the top of
its page (through the file, in a file without pages), each item of a list
and each row of a table as one, headings not counted.
"""

from __future__ import annotations

import bisect
import re
from collections import Counter

from ingest import config
from ingest.records import Block, Cut, Unreadable

# A row of dots that leads from a line of a table of contents to its page number.
_DOTS = re.compile(r"\s*\.{4,}\s*")

# What may stand between the full stop that ends a sentence and the space after it, and what the
# next sentence may begin with besides a capital letter or a figure: quotation marks, brackets, a
# list's mark, "$".
_SENTENCE_END = re.compile(r"[.!?]+[\"'”’)\]]*\s+(?=[A-Z0-9\"'“‘(\[$●•○◦▪■])")
# A full stop after one of these does not end a sentence: a single letter ("U.S. Securities",
# "J. Smith"), a title or the short form of a word, and a number that stands alone, which numbers
# a heading or an item ("1. Scope").
_NO_END = re.compile(r"(?:\b[A-Za-z]|\b(?:Mr|Mrs|Ms|Dr|Prof|Inc|Ltd|Corp|Co|vs|St|No|Jr|Sr|e\.g|i\.e)|(?:^|\s)\(?\d{1,3})$")


def clean(text: str) -> str:
    """`text` with one space wherever it has several or a no-break one, and none at the ends of
    a line. A row of dots is three: a contents page of a dozen lines was 1,700 characters of
    dots."""
    return "\n".join(" ".join(_DOTS.sub(" ... ", line).split()) for line in text.strip().splitlines())


def sentence_starts(text: str) -> list[int]:
    """Where in `text` each of its sentences begins."""
    starts = [0]
    for end in _SENTENCE_END.finditer(text):
        stop = end.start()
        if text[stop] == "." and not text.startswith("..", stop) and _NO_END.search(text[:stop]):
            continue
        starts.append(end.end())
    return starts


def sentences(text: str) -> list[str]:
    """The sentences of `text`, in order. A text that ends in none (the item of a list, the row
    of a table) is one."""
    starts = sentence_starts(text)
    return [text[start:end].strip() for start, end in zip(starts, [*starts[1:], len(text)])]


def cut(blocks: list[Block]) -> list[Cut]:
    """The passages of a file's blocks, in the file's order. Raises Unreadable for a file that
    has nothing to read."""
    cuts: list[Cut] = []
    heading, texts, parts, size = "", [], [], 0
    on_page: Counter = Counter()

    def end() -> None:
        nonlocal texts, parts, size
        if texts:
            cuts.append(Cut(heading, "\n".join(texts), tuple(parts)))
        texts, parts, size = [], [], 0

    for block in blocks:
        under, text = clean(block.heading), clean(block.text)
        if not any(character.isalnum() for character in text):
            continue
        on_page[block.page] += 1
        number = on_page[block.page]
        lead = _lead(text)
        room = config.PASSAGE_CHARS - len(lead) - 1 if lead else config.PASSAGE_CHARS
        for piece, sentence in _pieces(text, room):
            if texts and (under != heading or size + len(piece) + 1 > config.PASSAGE_CHARS):
                end()
            heading = under
            if lead and not texts and sentence > 1:
                # A part of its own, so that the sentence is known for the paragraph's first.
                parts.append((size, block.page, number, 1))
                texts.append(lead)
                size += len(lead) + 1
            parts.append((size, block.page, number, sentence))
            texts.append(piece)
            size += len(piece) + 1
    end()
    if not cuts:
        raise Unreadable("there is no text in it")
    return cuts


def _lead(text: str) -> str:
    """What the later pieces of the paragraph `text` begin with: its first sentence, cut between
    words if it is long. "" for a paragraph that fits a passage, or is one sentence."""
    most = min(config.LEAD_CHARS, config.PASSAGE_CHARS // 4)
    if most <= 0 or len(text) <= config.PASSAGE_CHARS or len(sentence_starts(text)) < 2:
        return ""
    first = sentences(text)[0]
    if len(first) <= most:
        return first
    return first[:max(first.rfind(" ", 0, most - 4), 0)].rstrip(" ,;:") + " ..."


def _pieces(text: str, most: int) -> list[tuple[str, int]]:
    """`text` whole if it fits a passage; otherwise in pieces of `most` characters at the most,
    each with the number of the sentence of `text` it begins with (or begins inside). A piece
    ends where a sentence or a line does; a sentence that alone is too long is cut after a ";",
    and failing that between words."""
    if len(text) <= config.PASSAGE_CHARS:
        return [(text, 1)]
    begin = sentence_starts(text)
    pieces: list[tuple[str, int]] = []
    piece, began = "", 0                # the piece being made, and where in `text` it began

    def end() -> None:
        nonlocal piece
        if piece:
            pieces.append((piece, bisect.bisect_right(begin, began)))
        piece = ""

    for start, words in _fragments(text, begin, most):
        start, words = start + len(words) - len(words.lstrip()), words.strip()
        while len(words) > most:        # nowhere to cut it but between words
            at = words.rfind(" ", 0, most)
            at = at if at > 0 else most
            end()
            piece, began = words[:at], start
            end()
            rest = words[at:].strip()
            start, words = start + len(words) - len(rest), rest
        if piece and len(piece) + len(words) + 1 > most:
            end()
        if not piece:
            began = start
        piece = f"{piece} {words}".strip()
    end()
    return pieces


def _fragments(text: str, begin: list[int], most: int) -> list[tuple[int, str]]:
    """`text` in the smallest pieces it is cut into, each (where it begins, its words): a
    sentence, a line, and of a sentence longer than `most` what stands between two ";"."""
    edges = sorted({*begin, *(line.end() for line in re.finditer(r"\n", text))})
    found: list[tuple[int, str]] = []
    for start, end in zip(edges, [*edges[1:], len(text)]):
        if end - start > most:
            inside = [start, *(start + gap.end() for gap in re.finditer(r"(?<=;)\s+", text[start:end]))]
            found += [(at, text[at:until]) for at, until in zip(inside, [*inside[1:], end])]
        else:
            found.append((start, text[start:end]))
    return found
