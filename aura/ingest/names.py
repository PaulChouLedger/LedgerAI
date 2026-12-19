"""
ingest.names -- Which names a document has, as they are written.

    names.of(cuts)              for each passage, the Names in it: (as written, where it begins)
    names.runs(text)            the words of a text that are written as a name is, in runs
    names.words_of(name)        the words a name is told by: ("m.", "oyelaran") of "M. Oyelaran FCA"

A name is told by how it is written and by nothing else: words that begin
with a capital, one after another ("Tidewater Joinery", "M. Oyelaran",
"Oyelaran & Reed"). There is no list of names, of firms or of places here,
and no model is asked. So it takes what is written as a name is and misses
what is not, and it does not say what kind of thing a name is of.

A capital also begins a sentence and a line. A word there is taken for a
name only by the rest of the document:

- a word the document also writes small ("Bank statements" where it says
  "the bank statements") is no name, wherever it stands;
- a run that begins a sentence loses its first word when that is a word
  sentences begin with or one the document writes small ("Dear Hester");
- one word alone at the beginning of a sentence is a name only when the
  document has it as a name somewhere else ("Hester runs the workshop.",
  beside "Hester Lindqvist"), or when it is all its line or its field has
  (a letter's "Maggie" under "Thanks,"; "Who: Mira;" in a table's row);
- one word before a colon is what the field is called ("Activity:"), and a
  name only when the document has it as one somewhere else.

What follows a colon or a semicolon begins as a sentence does: a table's
row is written "Who: Mira; Activity: Swimming lesson", and a conversation's
line "Elin Varga: Keep looking."

A heading makes no name: what is written there with capitals is often every
word of it. A mail address is a name as it stands.

A date's month and weekday are not names (the calendar's own words), and
nothing a date, an amount or a number has taken is read (extract.py).
"""

from __future__ import annotations

import re
from typing import NamedTuple

from ingest import extract
from ingest.words import COMMON

ADDRESS = "address"         # the kind of a name that is a mail address; of every other, "" (it is not told)


class Name(NamedTuple):
    as_written: str
    at: int                 # where in the passage's text it begins
    kind: str = ""


# A word written as a name's is: a capital and small letters ("Oyelaran", "O'Brien", "McAdam",
# "Anne-Marie"), one capital and a full stop ("M."), or a title ("Dr."), which is then left out.
# Capitals alone are none ("FCA", "INVOICE"), and "I'll" is none.
_TITLE = r"(?:Mr|Mrs|Ms|Miss|Mx|Dr|Prof|Sir|Dame)\b\.?"
_WORD = rf"(?:{_TITLE}|[A-Z](?:['’][A-Z])?[a-z]+(?:['’]?[A-Za-z]+)*(?:-[A-Z][a-z]+)*|[A-Z]\.)"
_RUN = re.compile(rf"(?<![\w.@-]){_WORD}(?:(?: & | ){_WORD})*")
_SMALL = re.compile(r"(?<![\w'’])[a-z][a-z'’]+")
_OWNS = re.compile(r"['’]s?$")
_SHORTENED = re.compile(r"(?:n['’]t|['’](?:s|m|ll|re|ve|d))$")      # "I'll", "They're", "Don't"
# What a sentence ends with, before the next begins; a line's beginning is one too, and a field's.
_BEGINS = re.compile(r"(?:^|[.!?]['\"”’)]*\s+|[:;]\s+|\n\s*|^\W+)$")
# What may stand after a word that is all its line or its field has: an address, and nothing else.
_ALONE = re.compile(r"\s*(?:[<(]?\x00+[>)]?)?[ \t]*(?:[;\n]|$)")
# Before a name, and no part of it.
TITLES = frozenset("mr mrs ms miss mx dr prof sir dame".split())
# The calendar's words, and what letters, mails and sentences begin with: never a name alone, and
# never the first word of one that begins a sentence.
_CALENDAR = frozenset("""january february march april may june july august september october november december
monday tuesday wednesday thursday friday saturday sunday""".split())
_OPENERS = frozenset("""dear hi hello hey thanks thank regards yours sincerely best kind please note re also however
yes no not now here there then today tomorrow yesterday some many most every both either neither once twice after
before since because although though while until unless without within during between under over again still only
just even total subject date sent from to cc attached see per via let
one two three four five six seven eight nine ten first second third last next new old other""".split())


def words_of(name: str) -> tuple:
    """The words `name` is told by, small: without a title before it, without "'s", and an
    initial with its full stop ("m."). Of a mail address, the address small, as one word."""
    if "@" in name:
        return (name.lower(),)
    found = []
    for word in name.replace("&", " ").split():
        word = _OWNS.sub("", word).lower()
        if word and not (word.rstrip(".") in TITLES and not found):
            found.append(word)
    return tuple(found)


def runs(text: str, small: frozenset = frozenset()) -> list[tuple]:
    """The runs of words in `text` that are written as a name is: (the run, where it begins,
    whether it begins a sentence), each without a word at a sentence's beginning that is no
    name's (the top of this file); `small` has the words the document writes small."""
    found = []
    for match in _RUN.finditer(text):
        written, at = match.group(), match.start()
        begins = bool(_BEGINS.search(text[:at])) or not at
        if begins:
            while written:
                first = written.split(" ", 1)[0]
                if not _is_no_name(first, small):
                    break
                written = written[len(first) + 1:].removeprefix("& ")
                at, begins = match.end() - len(written), False      # what follows it begins no sentence
        written = _OWNS.sub("", written)
        while " " in written and written.split(" ", 1)[0].rstrip(".").lower() in TITLES:        # "Mr Jonah Marsh"
            written = written.split(" ", 1)[1]
            at, begins = match.start() + match.group().index(written), False       # (after a title stands a name)
        while written and written.rsplit(" ", 1)[-1].rstrip(".").lower() in TITLES:        # "Mr" before "and Mrs Pemberton"
            written = written.rsplit(" ", 1)[0] if " " in written else ""
        if written:
            found.append((written, at, begins))
    return found


def _is_no_name(word: str, small: frozenset) -> bool:
    low = _SHORTENED.sub("", word).lower()
    return low in COMMON or low in _OPENERS or low in _CALENDAR or low in small


def of(cuts: list) -> list[tuple]:
    """For each of a document's passages (Cuts, with their spans), the Names in its text, in its
    order."""
    texts = [_without_spans(cut) for cut in cuts]
    small = frozenset(word for cut, text in zip(cuts, texts) for word in _SMALL.findall(f"{cut.heading}\n{text}"))
    # every run of each passage, but one word alone that is no name's
    taken = [[(written, at, begins) for written, at, begins in runs(text, small)
              if not (" " not in written and _is_no_name(written, small))] for text in texts]
    # one word alone where a sentence begins, or before a colon, is a name only when the document
    # has it as one elsewhere, or when it is all its line has
    surely = [[" " in written or not (begins or text[at + len(written):at + len(written) + 1] == ":")
               for written, at, begins in its] for text, its in zip(texts, taken)]
    known = {word for its, sure in zip(taken, surely) for (written, _, _), is_one in zip(its, sure) if is_one
             for word in words_of(written) if not word.endswith(".")}
    found = []
    for cut, text, its, sure in zip(cuts, texts, taken, surely):
        here = [Name(written, at) for (written, at, _), is_one in zip(its, sure)
                if is_one or words_of(written)[:1] and words_of(written)[0] in known
                or _ALONE.match(text, at + len(written))]
        here += [Name(span.as_written, span.at, ADDRESS) for span in cut.spans if span.type == extract.MAIL]
        found.append(tuple(sorted(here, key=lambda name: name.at)))
    return found


def _without_spans(cut) -> str:
    """The passage's text with what a date, an amount, a number or an address has taken struck out."""
    text = cut.text
    for span in cut.spans:
        text = text[:span.at] + "\x00" * len(span.as_written) + text[span.at + len(span.as_written):]
    return text
