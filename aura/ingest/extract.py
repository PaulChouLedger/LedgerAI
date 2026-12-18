"""
ingest.extract -- What in a passage is a date, an amount, a mail address or a number, as it is written.

    extract.spans(text)         the Spans of a text, in its order, each with where it begins
    extract.marked(cuts)        the passages, each with its spans

It is told by how a thing is written and by nothing else: no list of names,
of shops or of words a document might have. So it finds what is written the
way such things are written and misses what is not, and what it gives says
only that the thing stands there, not what it means:

- a date is kept as written. Which day "03/04/2026" is, or "Friday of next
  week", is the dates' own step, which goes by the rest of the document;
- an amount is a figure with a currency's sign, letters or word beside it;
- a number is one of an order, an account, a telephone: digits in groups, or
  digits and capital letters joined, long enough to be nothing one counts
  with. A year or a figure on its own is none.

A place in the text is given to the first of those that takes it, in that
order.
"""

from __future__ import annotations

import re
from dataclasses import replace

from ingest.records import Cut, Span

DATE, AMOUNT, MAIL, NUMBER = "date", "amount", "mail", "number"

_MONTH = (r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|"
          r"Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\.?")
_WEEKDAY = r"(?:Mon|Tues?|Wed(?:nes)?|Thu(?:rs)?|Fri|Sat(?:ur)?|Sun)(?:day)?"
_DAY = r"\d{1,2}(?:st|nd|rd|th)?"
_YEAR = r"(?:19|20)\d{2}"
_LED = rf"(?:{_WEEKDAY}\.?,? (?:the )?)?"           # "Monday 9 March 2026", "Mon, 9 March"
_COUNT = r"(?:\d{1,3}|an?|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)"
_STRETCH = r"(?:days?|weeks?|months?|years?)"

# Each way a date is written, the longest first: the first that takes a place has it.
_DATES = [re.compile(pattern) for pattern in (
    rf"\b{_LED}{_DAY} (?:of )?{_MONTH},? {_YEAR}\b",                # 14 March 2026
    rf"\b{_LED}{_MONTH} {_DAY},? {_YEAR}\b",                        # March 14, 2026
    r"\b\d{4}-\d{2}-\d{2}\b",                                       # 2026-03-14
    r"\b\d{1,2}([/.-])\d{1,2}\1(?:\d{4}|\d{2})\b",                  # 03/04/2026, 3.4.26: which is the day is not said here
    rf"\b{_LED}{_DAY} (?:of )?{_MONTH}(?![\w.])",                   # 14 March
    rf"\b{_LED}{_MONTH} {_DAY}\b(?![.,]?\d)",                       # March 14
    rf"\b{_MONTH},? {_YEAR}\b",                                     # March 2026
)] + [re.compile(pattern, re.IGNORECASE) for pattern in (           # and the ones that are said from another day
    rf"\b{_WEEKDAY} (?:of )?(?:next|this|last|the coming) week\b",              # Friday of next week
    rf"\b(?:next|last|this|the coming) (?:week|month|year|weekend|{_WEEKDAY})\b",
    rf"\b{_COUNT} {_STRETCH} (?:from (?:today|now)|ago|from then|later)\b",     # three weeks from today
    rf"\bin {_COUNT} {_STRETCH}(?:' time)?\b",
    r"\b(?:today|tomorrow|yesterday|tonight)\b",
)]

_FIGURE = r"\d{1,3}(?:,\d{3})+(?:\.\d{1,2})?|\d+(?:\.\d{1,2})?"
_SIGN = r"[$€£¥]"
_LETTERS = r"(?:USD|EUR|GBP|CHF|CAD|AUD|JPY)"
_MANY = r"(?: ?(?:thousand|million|billion|bn|k|m)\b)?"
_AMOUNTS = [re.compile(pattern) for pattern in (
    rf"(?:{_LETTERS} ?|(?:US)?{_SIGN} ?)(?:{_FIGURE}){_MANY}",                                  # $1,450.00, EUR 3 million
    rf"(?<![\w.,])(?:{_FIGURE}){_MANY} ?(?:{_SIGN}|(?:{_LETTERS}|dollars?|euros?|pounds?|cents?|francs?|yen)\b)",
)]

_MAILS = [re.compile(r"[\w.+-]*\w@\w[\w-]*(?:\.[\w-]+)+")]

# Digits in groups with a space or a hyphen between them (a telephone, an account), "#48213" and
# "No. 48213", and digits and capital letters, joined or not ("INV-2026-0417", "DE89370400440532013000").
_GROUPS = re.compile(r"(?<![\w.,/-])(?:\+?\d{2,}|[A-Z]{2}\d{2})(?:[ -]\d{2,})+(?![\w/-])")
_NAMED = re.compile(r"(?:#|\bNo\. ?|\bNr\. ?)\d{3,}\b")
_JOINED = re.compile(r"(?<![\w.,/-])[A-Z0-9]+(?:[-/][A-Z0-9]+)*(?![\w/-])")
GROUPS_DIGITS = 7           # "555 0177" is a number; "12 30" is not
JOINED_DIGITS = 4           # with a letter or a hyphen beside them; "C17" and "A4" are not
ALONE_DIGITS = 6            # with nothing beside them: a year or a postcode is not, "48213377" is

_TAKEN = "\x00"


def spans(text: str) -> tuple:
    """The Spans of `text`, in its order."""
    found: list[Span] = []
    left = text             # what no span has taken yet: a place that is taken is struck out, and no pattern reads over it

    def take(kind: str, patterns: list, holds=None) -> None:
        nonlocal left
        for pattern in patterns:
            for match in pattern.finditer(left):
                written = match.group()
                if holds is not None and not holds(written):
                    continue
                found.append(Span(kind, written, match.start()))
                left = left[:match.start()] + _TAKEN * len(written) + left[match.end():]

    take(MAIL, _MAILS)
    take(DATE, _DATES)
    take(AMOUNT, _AMOUNTS)
    take(NUMBER, [_GROUPS], lambda written: _digits(written) >= GROUPS_DIGITS)
    take(NUMBER, [_NAMED])
    take(NUMBER, [_JOINED], _is_a_number)
    return tuple(sorted(found, key=lambda span: span.at))


def marked(cuts: list) -> list:
    """`cuts` (Cuts), each with the spans of its text."""
    return [replace(cut, spans=spans(cut.text)) for cut in cuts]


def _digits(written: str) -> int:
    return sum(character.isdigit() for character in written)


def _is_a_number(written: str) -> bool:
    plain = written.isdigit()
    return _digits(written) >= (ALONE_DIGITS if plain else JOINED_DIGITS)
