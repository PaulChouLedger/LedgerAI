"""
ingest.days -- The days of one document's dates, each worked out from the document itself.

    days.worked_out(cuts)       the passages of one document, in its order, each date with its
                                first and last day and how sure that is (dates.py)

What a date does not say of itself is taken from the document, and from nothing else:

- **which number of a date in figures is the day**: from the document's other dates in figures.
  One with a number over twelve ("27/03/2026") says which way the document writes them; when
  none does, or they say both, a date that can be read two ways is not worked out;
- **the day the document was written** (its own day), from which "Friday of next week" is
  counted: the first date near its beginning that says a whole day. It is surer when it stands
  as a document's date does, at the beginning of a line or after "Date:", "Dated" or "Sent";
- **the day a part of it is of**: a line that begins with a date is an entry of that day (a
  message of a conversation, a line of a log), and a heading that names a day is the day of
  what stands under it ("Meeting of 11 March 2025"). What is said there is counted from that
  day and not from the document's. Under a later heading that names no day it still is, less
  surely: that heading may be a part of the dated one, or something else;
- **the year of a date written without one**: that of the day nearest to the day its heading
  names, the day said before it, or the document's own, in that order.

No list of documents, of their kinds or of their words: a document that writes its date some
other way has no own day, and what is counted from it is then not worked out, which is said by
how sure it is (0).
"""

from __future__ import annotations

import re
from dataclasses import replace
from datetime import date
from typing import Optional

from ingest import config, dates, extract
from ingest.records import Cut, Span

_LABEL = re.compile(r"\b(?:date|dated|sent)\s*:?$", re.IGNORECASE)


def worked_out(cuts: list[Cut]) -> list[Cut]:
    """`cuts`, the passages of one document in its order, each date with its days."""
    first = day_first(cuts)
    own, own_sure = own_day(cuts, first)
    done, part = [], (None, None, 0.0)          # the last heading that named a date: its first and last day, how sure
    for cut in cuts:
        headed = _headed(cut.heading, own, first)
        part = headed if headed[0] is not None else (part[0], part[1], min(part[2], config.OWN_DAY_FIRST))
        done.append(replace(cut, spans=_of_a_passage(cut, part, (own, own_sure), first)))
    return done


def day_first(cuts: list[Cut]) -> Optional[bool]:
    """Whether the document writes a date in figures with the day first: True or False when its
    dates tell, None when none does or they tell both."""
    tells = set()
    for cut in cuts:
        for span in cut.spans:
            figures = dates.in_figures(span.as_written) if span.type == extract.DATE else None
            if figures and (figures[0] > 12) != (figures[1] > 12):
                tells.add(figures[0] > 12)
    return tells.pop() if len(tells) == 1 else None


def own_day(cuts: list[Cut], first: Optional[bool]) -> tuple:
    """The day the document was written, and how sure that is: (None, 0.0) when no date that says
    a whole day stands in its first config.OWN_DAY_WITHIN characters."""
    before = 0
    for cut in cuts:
        for text, spans in ((cut.heading, extract.spans(cut.heading)), (cut.text, cut.spans)):
            for span in spans:
                if before + span.at >= config.OWN_DAY_WITHIN:
                    return None, 0.0
                if span.type != extract.DATE:
                    continue
                day, last, sure = dates.day_of(span.as_written, day_first=first)
                if day is not None and day == last:
                    led = text[text.rfind("\n", 0, span.at) + 1:span.at].strip()
                    stands_so = not led or _LABEL.search(led)
                    return day, min(sure, config.OWN_DAY_LABELLED if stands_so else config.OWN_DAY_FIRST)
            before += len(text)
    return None, 0.0


def _of_a_passage(cut: Cut, part: tuple, document: tuple, first: Optional[bool]) -> tuple:
    """The spans of `cut`, each date with its days. `part`: the days its heading names, or the
    last heading before it that named some, and how sure; `document`: the document's own day."""
    (headed, headed_last, headed_sure), (own, own_sure) = part, document
    of_a_day = headed is not None and headed == headed_last         # the heading names one day, not a month
    then: Optional[date] = None                 # the day said before this one, for "two weeks later"
    entry = (-1, None, 0.0)                     # the line that begins with a date: where it begins, its day, how sure
    done = []
    for span in cut.spans:
        if span.type != extract.DATE:
            done.append(span)
            continue
        line = cut.text.rfind("\n", 0, span.at) + 1
        begins = not cut.text[line:span.at].strip()
        if dates.is_counted(span.as_written):
            # counted from the day its line is of, the day its heading names, or the document's own
            on, on_sure = ((entry[1], entry[2]) if entry[0] == line and entry[1] is not None
                           else (headed, headed_sure) if of_a_day else (own, own_sure))
        else:
            # the year of one written without: by its heading, the day before it, the document's own
            on, on_sure = next(((day, sure) for day, sure in ((headed, headed_sure), (then, 1.0), (own, own_sure))
                                if day is not None), (None, 0.0))
        day, last, sure = dates.day_of(span.as_written, on, first, then)
        if day is not None and (dates.is_counted(span.as_written) or dates.lacks_its_year(span.as_written)):
            sure = min(sure, on_sure)           # no surer than the day it is counted from, or takes its year from
        if begins:
            entry = (line, day if day == last else None, sure)
        if day is not None:
            then = day
        done.append(_with_days(span, day, last, sure))
    return tuple(done)


def _headed(heading: str, own: Optional[date], first: Optional[bool]) -> tuple:
    """The first and last day a heading names ("June 2025": the month's), and how sure it is that
    what stands under it is of then; (None, None, 0.0) of one that names none."""
    for span in extract.spans(heading):
        if span.type == extract.DATE and not dates.is_counted(span.as_written):
            day, last, sure = dates.day_of(span.as_written, own, first)
            if day is not None:
                return day, last, min(sure, config.OWN_DAY_LABELLED)
    return None, None, 0.0


def _with_days(span: Span, day: Optional[date], last: Optional[date], sure: float) -> Span:
    return replace(span, from_day=day.isoformat() if day else None, to_day=last.isoformat() if last else None,
                   sure=round(sure, 2))
