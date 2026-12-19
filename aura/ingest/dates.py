"""
ingest.dates -- Which day a date as written is, and how sure that is.

    dates.day_of("03/04/2026", day_first=True)                  (3 April 2026, 3 April 2026, 0.9)
    dates.day_of("Friday of next week", on=date(2026, 3, 9))    (20 March 2026, the same, 0.95)
    dates.day_of("next month", on=date(2026, 3, 9))             (1 April 2026, 30 April 2026, 1.0)
    dates.said(first, last)                                     "Friday 20 March 2026", "April 2026"

extract.py says that a date stands somewhere, as it is written. This says which day or days it
is, from how it is written and from the day it is said on (`on`), and nothing else: no model. A
date written out with its year is that day. The others take something they do not say:

- "03/04/2026" is the third of April where the day is written first, and the fourth of March
  where the month is. Which it is can only be told by the document's other dates (`day_first`;
  days.py); without that it is not worked out, and it is said how unsure that leaves it;
- "14 June" takes its year from the day nearest to `on`, and "Friday 16 October" the nearest
  year in which that day is a Friday;
- "Friday of next week", "three weeks from today", "tomorrow" are counted from `on`, which is
  the day the document was written and not the day somebody asks about it. A week begins on a
  Monday. "next Friday" is the Friday of the week after, and less sure while a Friday of this
  week is still to come, since people say it of either. "in six years" is as often how long
  something has lasted as when it will be, so it is worked out and not held to be sure.

What cannot be told comes back as (None, None, how sure): never a guess. A stretch of time (a
week, a month, a year, a weekend) is its first and last day.
"""

from __future__ import annotations

import calendar
import re
from datetime import date, timedelta
from typing import Optional

MONTHS = {name: number for number, name in enumerate(
    ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}
WEEKDAYS = {name: number for number, name in enumerate(("mon", "tue", "wed", "thu", "fri", "sat", "sun"))}
COUNTS = {name: number for number, name in enumerate(
    ("one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve"), 1)} | {"a": 1, "an": 1}

# How sure each way of writing a date leaves its day, when what it is counted from is sure.
WRITTEN_OUT = 1.0           # "14 March 2026", "2026-03-14", "March 2026"; and "03/04/2026" where 3 and 4 are one number, or one is over 12
BY_THE_OTHERS = 0.9         # "03/04/2026" by which of the two the document's other dates write first
EITHER_WAY = 0.5            # "03/04/2026" with nothing to tell by: not worked out
WITHOUT_ITS_YEAR = 0.9      # "14 June", with the year of the day it is nearest to
YEARS_TO_A_WEEKDAY = 3      # "Friday 16 October": a year in which it is a Friday, this near at the most
COUNTED = 1.0               # "three weeks from today", "tomorrow", "next month", "in two weeks' time"
IN_SO_LONG = 0.7            # "in six years": when it will be, or how long it has been
OF_A_WEEK = 0.95            # "Friday of next week", "the coming Friday"
NEXT_OR_THIS = 0.6          # "next Friday" said while this week's Friday is still to come

_NUMBERS = re.compile(r"(\d{1,2})([/.-])(\d{1,2})\2(\d{4}|\d{2})$")
_ISO = re.compile(r"(\d{4})-(\d{2})-(\d{2})$")
_WHICH = r"(next|this|last|the coming)"
_DAY_OF_A_WEEK = re.compile(rf"([a-z]+) (?:of )?{_WHICH} week$")
_NEXT = re.compile(rf"{_WHICH} ([a-z]+)$")
_FROM = re.compile(r"(in )?(\w+) (day|week|month|year)s?(?: (from today|from now|ago|from then|later)|' time)?$")
_ONE_DAY = {"today": 0, "tonight": 0, "tomorrow": 1, "yesterday": -1}


def day_of(written: str, on: Optional[date] = None, day_first: Optional[bool] = None,
           then: Optional[date] = None) -> tuple:
    """The first and the last day of a date as extract.py found it, and how sure that is (0 to 1);
    (None, None, how sure) when it cannot be told. `on`: the day it is said on; `then`: the day
    said before it, for "two weeks later"; `day_first`: whether the document writes a date in
    figures with the day first, None when its dates do not tell."""
    low = " ".join(written.lower().replace(",", " ").split())
    found = _in_figures(low, day_first) or _by_name(low, on) or _counted_from(low, on, then)
    return found if found else (None, None, 0.0)


def said(first: date, last: date) -> str:
    """A day or a stretch in words, as she is told it: "Friday 20 March 2026", "April 2026", "2027",
    "Monday 16 March 2026 to Sunday 22 March 2026"."""
    if first == last:
        return f"{first:%A} {first.day} {first:%B %Y}"
    if first.day == 1 and last == _end_of_month(first.year, first.month):
        return f"{first:%B %Y}"
    if (first.month, first.day, last.month, last.day) == (1, 1, 12, 31) and first.year == last.year:
        return str(first.year)
    return f"{said(first, first)} to {said(last, last)}"


def in_figures(written: str) -> Optional[tuple]:
    """The two numbers a date in figures begins with, and its year: ("03/04/2026" -> (3, 4, 2026));
    None of a date written another way."""
    match = _NUMBERS.match(written.strip())
    if not match:
        return None
    year = int(match.group(4))
    return int(match.group(1)), int(match.group(3)), year if year > 99 else (2000 if year < 70 else 1900) + year


def is_counted(written: str) -> bool:
    """Whether a date is said from another day ("tomorrow", "Friday of next week") and not written out."""
    low = " ".join(written.lower().replace(",", " ").split())
    return _counted_from(low, date(2000, 1, 1), date(2000, 1, 1)) is not None


def lacks_its_year(written: str) -> bool:
    """Whether a date is written with its month's name and a day, and without its year ("14 June")."""
    named = _named(" ".join(written.lower().replace(",", " ").split()))
    return named is not None and bool(named[2]) and not named[1]


def _day(year: int, month: int, day: int) -> Optional[date]:
    try:
        return date(year, month, day)
    except ValueError:          # the 31st of a month with thirty days, a thirteenth month
        return None


def _end_of_month(year: int, month: int) -> date:
    return date(year, month, calendar.monthrange(year, month)[1])


def _in_figures(low: str, day_first: Optional[bool]) -> Optional[tuple]:
    """A date in figures: "2026-03-14", "03/04/2026", "3.4.26"."""
    iso = _ISO.match(low)
    if iso:
        day = _day(*(int(part) for part in iso.groups()))
        return (day, day, WRITTEN_OUT) if day else (None, None, 0.0)
    figures = in_figures(low)
    if figures is None:
        return None
    one, two, year = figures
    ways = {day for day in (_day(year, two, one), _day(year, one, two)) if day}        # day first, month first
    if len(ways) == 1:
        day = ways.pop()
        return day, day, WRITTEN_OUT
    if not ways or day_first is None:
        return None, None, EITHER_WAY if ways else 0.0
    day = _day(year, two, one) if day_first else _day(year, one, two)
    return day, day, BY_THE_OTHERS


def _by_name(low: str, on: Optional[date]) -> Optional[tuple]:
    """A date with its month's name: "monday 9 march 2026", "march 14 2026", "14th of june", "march 2026"."""
    named = _named(low)
    if named is None:
        return None
    month, years, days, weekday = named
    if years and not days:
        return date(years[0], month, 1), _end_of_month(years[0], month), WRITTEN_OUT
    if not days:
        return None
    if years:
        day = _day(years[0], month, days[0])
        return (day, day, WRITTEN_OUT) if day else (None, None, 0.0)
    if on is None:
        return None, None, 0.0
    reach = YEARS_TO_A_WEEKDAY if weekday is not None else 1
    near = [day for day in (_day(year, month, days[0]) for year in range(on.year - reach, on.year + reach + 1))
            if day and weekday in (None, day.weekday())]
    if not near:
        return None, None, 0.0
    day = min(near, key=lambda one: abs((one - on).days))
    return day, day, WITHOUT_ITS_YEAR


def _named(low: str) -> Optional[tuple]:
    """Of a date with its month's name: the month, its years and its days as written, and the day
    of the week it names or None; None of a date with no month's name, or with two."""
    words = re.findall(r"[a-z]+|\d+", low)
    months = [MONTHS[word[:3]] for word in words if word[:3] in MONTHS]
    if len(months) != 1:
        return None
    return (months[0], [int(word) for word in words if word.isdigit() and len(word) == 4],
            [int(word) for word in words if word.isdigit() and len(word) <= 2],
            next((WEEKDAYS[word[:3]] for word in words if word[:3] in WEEKDAYS), None))


def _counted_from(low: str, on: Optional[date], then: Optional[date]) -> Optional[tuple]:
    """A date said from another day: "tomorrow", "friday of next week", "next month", "three weeks from today"."""
    if low in _ONE_DAY:
        return _one(on, _ONE_DAY[low], COUNTED)
    of_a_week = _DAY_OF_A_WEEK.match(low)
    if of_a_week and of_a_week.group(1)[:3] in WEEKDAYS:
        if on is None:
            return None, None, 0.0
        weeks = {"next": 1, "the coming": 1, "this": 0, "last": -1}[of_a_week.group(2)]
        monday = on - timedelta(days=on.weekday()) + timedelta(weeks=weeks)
        return _one(monday, WEEKDAYS[of_a_week.group(1)[:3]], OF_A_WEEK)
    next_one = _NEXT.match(low)
    if next_one:
        return _next(next_one.group(1), next_one.group(2), on)
    stretch = _FROM.match(low)
    if stretch and (stretch.group(1) or stretch.group(4)) and (stretch.group(2).isdigit() or stretch.group(2) in COUNTS):
        many = int(stretch.group(2)) if stretch.group(2).isdigit() else COUNTS[stretch.group(2)]
        how = stretch.group(4) or "from today"
        start = then if how in ("from then", "later") else on
        if start is None:
            return None, None, 0.0
        day = _moved(start, -many if how == "ago" else many, stretch.group(3))
        sure = COUNTED if stretch.group(4) or low.endswith("' time") else IN_SO_LONG
        return (day, day, sure) if day else (None, None, 0.0)
    return None


def _one(start: Optional[date], days: int, sure: float) -> tuple:
    if start is None:
        return None, None, 0.0
    day = start + timedelta(days=days)
    return day, day, sure


def _moved(start: date, many: int, what: str) -> Optional[date]:
    """`start` moved by so many days, weeks, months or years; the last day of the month where the
    month it comes to is shorter."""
    if what in ("day", "week"):
        return start + timedelta(days=many * (7 if what == "week" else 1))
    months = start.year * 12 + start.month - 1 + many * (12 if what == "year" else 1)
    year, month = divmod(months, 12)
    return _day(year, month + 1, min(start.day, calendar.monthrange(year, month + 1)[1]))


def _next(which: str, what: str, on: Optional[date]) -> Optional[tuple]:
    """"next week", "last month", "this year", "the coming weekend", "next friday"."""
    if what not in ("week", "month", "year", "weekend") and what[:3] not in WEEKDAYS:
        return None
    if on is None:
        return None, None, 0.0
    step = {"next": 1, "the coming": 1, "this": 0, "last": -1}[which]
    monday = on - timedelta(days=on.weekday())
    if what == "week":
        first = monday + timedelta(weeks=step)
        return first, first + timedelta(days=6), COUNTED
    if what == "weekend":
        # "this weekend" and "the coming weekend" are the one that is next, or is now
        first = monday + timedelta(days=5, weeks=step if which in ("next", "last") else 0)
        return first, first + timedelta(days=1), OF_A_WEEK if which != "next" or on.weekday() >= 5 else NEXT_OR_THIS
    if what == "month":
        first = _moved(on.replace(day=1), step, "month")
        return first, _end_of_month(first.year, first.month), COUNTED
    if what == "year":
        return date(on.year + step, 1, 1), date(on.year + step, 12, 31), COUNTED
    weekday = WEEKDAYS[what[:3]]
    ahead = (weekday - on.weekday() - 1) % 7 + 1            # days to the first such day after `on`
    if which == "the coming":
        return _one(on, ahead, OF_A_WEEK)
    if which == "last":
        return _one(on, ahead - 7 if ahead < 7 else -7, OF_A_WEEK)
    if which == "this":
        return _one(monday, weekday, OF_A_WEEK)
    # "next friday": the one of the week after; said of this week's too while that is still to come
    return _one(monday + timedelta(weeks=1), weekday, NEXT_OR_THIS if weekday > on.weekday() else OF_A_WEEK)
