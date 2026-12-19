"""Tests for which day a date as written is (aura/ingest/dates.py), and for the days of one
document's dates, worked out from the document itself (aura/ingest/days.py).

No model and no file: texts of the test's own, cut and marked by the ingest's own code. The
people and the firms are made up.

Limit: what she makes of being told a day, no test here says; tools/simulate/things asks it.

Run:  .venv/bin/python -m pytest tests/aura/test_ingest_dates.py -q
"""

from datetime import date

import pytest

import ingest_stand_ins                                  # noqa: F401  (aura/ on the path)
from ingest import chunk, config, dates, days, extract   # noqa: E402
from ingest.records import Block                         # noqa: E402

MONDAY = date(2026, 3, 9)


def day(written, **known):
    first, last, sure = dates.day_of(written, **known)
    return (first.isoformat() if first else None, last.isoformat() if last else None, sure)


# --- One date ---------------------------------------------------------------------------------

@pytest.mark.parametrize("written, first", [
    ("14 March 2026", "2026-03-14"), ("Monday 9 March 2026", "2026-03-09"), ("Mon, the 9th of March, 2026", "2026-03-09"),
    ("March 14, 2026", "2026-03-14"), ("Sept. 3, 2025", "2025-09-03"), ("2026-03-14", "2026-03-14"),
    ("27/03/2026", "2026-03-27"), ("03/27/2026", "2026-03-27"), ("04/04/2026", "2026-04-04"), ("27.3.26", "2026-03-27"),
])
def test_a_date_written_out_is_that_day_whatever_else_is_known(written, first):
    assert day(written) == (first, first, 1.0)
    assert day(written, on=date(1999, 1, 1), day_first=False) == (first, first, 1.0)


def test_a_month_and_its_year_are_the_months_first_and_last_day():
    assert day("March 2026") == ("2026-03-01", "2026-03-31", 1.0)
    assert day("February, 2028") == ("2028-02-01", "2028-02-29", 1.0)


def test_a_date_in_figures_that_reads_two_ways_is_read_the_way_the_document_writes_its_others():
    assert day("03/04/2026", day_first=True) == ("2026-04-03", "2026-04-03", dates.BY_THE_OTHERS)
    assert day("03/04/2026", day_first=False) == ("2026-03-04", "2026-03-04", dates.BY_THE_OTHERS)
    assert day("3.4.26", day_first=True)[0] == "2026-04-03"
    # ... and with nothing to tell by it is not worked out: never a guess
    assert day("03/04/2026") == (None, None, dates.EITHER_WAY)
    assert dates.in_figures("03/04/2026") == (3, 4, 2026) and dates.in_figures("3.4.99") == (3, 4, 1999)
    assert dates.in_figures("14 March 2026") is None


def test_a_date_without_its_year_is_of_the_year_that_brings_it_nearest():
    assert day("14 June", on=date(2025, 6, 1)) == ("2025-06-14", "2025-06-14", dates.WITHOUT_ITS_YEAR)
    assert day("15 January", on=date(2026, 12, 10))[0] == "2027-01-15"
    assert day("20 December", on=date(2026, 1, 5))[0] == "2025-12-20"
    assert day("14 June") == (None, None, 0.0)
    # with the day of the week beside it, the nearest year in which it is that day
    assert day("Friday 16 October", on=date(2025, 11, 1))[0] == "2026-10-16"
    assert day("Friday 16 October", on=date(2021, 1, 1))[0] == "2020-10-16"


@pytest.mark.parametrize("written, first, last, sure", [
    ("today", "2026-03-09", "2026-03-09", 1.0), ("tonight", "2026-03-09", "2026-03-09", 1.0),
    ("tomorrow", "2026-03-10", "2026-03-10", 1.0), ("Yesterday", "2026-03-08", "2026-03-08", 1.0),
    ("Friday of next week", "2026-03-20", "2026-03-20", dates.OF_A_WEEK),
    ("Wednesday of this week", "2026-03-11", "2026-03-11", dates.OF_A_WEEK),
    ("Tuesday last week", "2026-03-03", "2026-03-03", dates.OF_A_WEEK),
    ("three weeks from today", "2026-03-30", "2026-03-30", 1.0), ("10 days from now", "2026-03-19", "2026-03-19", 1.0),
    ("2 days ago", "2026-03-07", "2026-03-07", 1.0), ("a year ago", "2025-03-09", "2025-03-09", 1.0),
    ("in two weeks' time", "2026-03-23", "2026-03-23", 1.0), ("in six years", "2032-03-09", "2032-03-09", dates.IN_SO_LONG),
    ("next week", "2026-03-16", "2026-03-22", 1.0), ("this week", "2026-03-09", "2026-03-15", 1.0),
    ("last month", "2026-02-01", "2026-02-28", 1.0), ("next month", "2026-04-01", "2026-04-30", 1.0),
    ("this year", "2026-01-01", "2026-12-31", 1.0), ("last year", "2025-01-01", "2025-12-31", 1.0),
    ("this weekend", "2026-03-14", "2026-03-15", dates.OF_A_WEEK), ("last weekend", "2026-03-07", "2026-03-08", dates.OF_A_WEEK),
    ("the coming Friday", "2026-03-13", "2026-03-13", dates.OF_A_WEEK), ("last Friday", "2026-03-06", "2026-03-06", dates.OF_A_WEEK),
    ("this Friday", "2026-03-13", "2026-03-13", dates.OF_A_WEEK),
])
def test_a_date_said_from_another_day_is_counted_from_that_day(written, first, last, sure):
    """A week begins on a Monday; 9 March 2026 is one."""
    assert day(written, on=MONDAY) == (first, last, sure)
    assert dates.is_counted(written)
    assert day(written) == (None, None, 0.0), "with no day to count from it is not worked out"


def test_next_friday_is_less_sure_while_this_weeks_friday_is_still_to_come():
    assert day("next Friday", on=MONDAY) == ("2026-03-20", "2026-03-20", dates.NEXT_OR_THIS)
    assert day("next Friday", on=date(2026, 3, 14)) == ("2026-03-20", "2026-03-20", dates.OF_A_WEEK)     # said on a Saturday
    assert day("next Monday", on=MONDAY) == ("2026-03-16", "2026-03-16", dates.OF_A_WEEK)


def test_so_long_later_is_counted_from_the_day_said_before_it():
    assert day("a month later", on=MONDAY, then=date(2026, 1, 31)) == ("2026-02-28", "2026-02-28", 1.0)
    assert day("two weeks from then", on=MONDAY, then=date(2026, 5, 1))[0] == "2026-05-15"
    assert day("two weeks later", on=MONDAY) == (None, None, 0.0)


def test_what_is_no_day_is_not_worked_out():
    assert day("31 June 2026") == (None, None, 0.0) and day("2026-02-30") == (None, None, 0.0)
    assert day("31/31/2026") == (None, None, 0.0)
    assert day("the week after Easter", on=MONDAY) == (None, None, 0.0)
    assert not dates.is_counted("14 March 2026") and not dates.is_counted("the week after Easter")
    assert dates.lacks_its_year("14 June") and dates.lacks_its_year("Friday, June 14th")
    assert not any(dates.lacks_its_year(one) for one in ("14 June 2026", "June 2026", "03/04/2026", "tomorrow"))


def test_a_day_is_said_in_words_as_she_is_told_it():
    assert dates.said(date(2026, 3, 20), date(2026, 3, 20)) == "Friday 20 March 2026"
    assert dates.said(date(2026, 4, 1), date(2026, 4, 30)) == "April 2026"
    assert dates.said(date(2027, 1, 1), date(2027, 12, 31)) == "2027"
    assert dates.said(date(2026, 3, 16), date(2026, 3, 22)) == "Monday 16 March 2026 to Sunday 22 March 2026"


# --- The dates of one document ----------------------------------------------------------------

def cut(*blocks):
    """The passages of a document with these blocks, each (heading, text), marked as the ingest marks them."""
    return extract.marked(chunk.cut([Block(text, heading) for heading, text in blocks]))


def days_of(cuts):
    """as written -> (first day, last day, how sure), of every date in the passages."""
    return {span.as_written: (span.from_day, span.to_day, span.sure)
            for passage in days.worked_out(cuts) for span in passage.spans if span.type == extract.DATE}


MAIL = ("", "From: Noor <noor@halden-books.example>\nTo: Willem Aster\nDate: Monday 9 March 2026, 08:42\n"
            "Subject: The receipts\nCould you send me the receipts by Friday of next week? The return is due "
            "three weeks from today, and I am away the week after Easter.")


def test_what_a_mail_says_from_its_own_day_is_counted_from_the_day_it_was_written():
    found = days_of(cut(MAIL))
    assert found["Monday 9 March 2026"] == ("2026-03-09", "2026-03-09", 1.0)
    assert found["Friday of next week"] == ("2026-03-20", "2026-03-20", 0.95)
    assert found["three weeks from today"] == ("2026-03-30", "2026-03-30", config.OWN_DAY_LABELLED)
    assert days.own_day(cut(MAIL), None) == (date(2026, 3, 9), config.OWN_DAY_LABELLED)


def test_a_document_with_no_date_at_its_beginning_has_no_day_of_its_own():
    note = cut(("", "Could you send me the receipts by Friday of next week? The return is due three weeks from today."))
    assert days.own_day(note, None) == (None, 0.0)
    assert days_of(note) == {"Friday of next week": (None, None, 0.0), "three weeks from today": (None, None, 0.0)}
    # ... and a date far down a long document is not its own day
    late = cut(("", "The hall is let by the evening. " * 20 + "It was painted on 3 May 2024. The roof is to be looked at next month."))
    assert days.own_day(late, None) == (None, 0.0) and days_of(late)["next month"] == (None, None, 0.0)


def test_the_first_date_of_a_document_that_does_not_stand_as_its_date_is_less_sure():
    lease = cut(("", "This lease is made on 1 September 2023 between Corvane Estates and the tenant. It is looked at again next year."))
    assert days.own_day(lease, None) == (date(2023, 9, 1), config.OWN_DAY_FIRST)
    assert days_of(lease)["next year"] == ("2024-01-01", "2024-12-31", config.OWN_DAY_FIRST)
    assert config.OWN_DAY_FIRST < config.DAY_SAID_FROM <= config.OWN_DAY_LABELLED, "so she is not told it"
    letter = cut(("", "Halden Books\n12 January 2026\nDear Willem, the stock is counted tomorrow."))
    assert days.own_day(letter, None) == (date(2026, 1, 12), config.OWN_DAY_LABELLED), "a line that is the date"
    assert days_of(letter)["tomorrow"][0] == "2026-01-13"


INVOICE = [("", "HALDEN BOOKS\nUnit 2, Mill Lane"),
           ("INVOICE 118", "Invoice date: 03/04/2026\nPayment due: 03/05/2026"),
           ("INVOICE 118", "Shelving made and fitted. Survey 14/02/2026. Fitted 27/03/2026.")]


def test_which_figure_is_the_day_is_told_by_the_documents_other_dates():
    assert days.day_first(cut(*INVOICE)) is True
    found = days_of(cut(*INVOICE))
    assert found["03/04/2026"] == ("2026-04-03", "2026-04-03", dates.BY_THE_OTHERS)
    assert found["03/05/2026"] == ("2026-05-03", "2026-05-03", dates.BY_THE_OTHERS)
    assert found["27/03/2026"] == ("2026-03-27", "2026-03-27", 1.0)
    american = cut(("Statement", "Opened 03/04/2026. Closed 03/27/2026."))
    assert days.day_first(american) is False
    assert days_of(american)["03/04/2026"] == ("2026-03-04", "2026-03-04", dates.BY_THE_OTHERS), "whatever the document's own day is"


def test_figures_that_do_not_tell_or_tell_both_ways_leave_the_date_not_worked_out():
    alone = cut(INVOICE[1])
    assert days.day_first(alone) is None
    assert days_of(alone) == {"03/04/2026": (None, None, dates.EITHER_WAY), "03/05/2026": (None, None, dates.EITHER_WAY)}
    both = cut(("", "Opened 03/04/2026. Surveyed 27/03/2026. Closed 03/27/2026."))
    assert days.day_first(both) is None and days_of(both)["03/04/2026"] == (None, None, dates.EITHER_WAY)


def test_a_line_that_begins_with_a_date_is_of_that_day_and_its_year_is_the_headings():
    """A conversation as the ingest reads one: a heading a month, a line a message."""
    talk = cut(("June 2025", "14 June, 18:02, Ilse Brandt: I paid the whole of it today.\n"
                             "14 June, 18:05, Jorn Vale: I will send my half tomorrow.\n"
                             "27 June, 09:10, Ilse Brandt: Are you at the boat next week?"),
               ("January 2026", "2 January, 10:00, Jorn Vale: The mast comes down in two weeks' time."))
    found = {(span.as_written, span.at): (span.from_day, span.to_day) for passage in days.worked_out(talk)
             for span in passage.spans}
    written = {written: days_ for (written, _at), days_ in found.items()}
    assert written["14 June"] == ("2025-06-14", "2025-06-14") and written["2 January"] == ("2026-01-02", "2026-01-02")
    assert written["today"] == ("2025-06-14", "2025-06-14") and written["tomorrow"] == ("2025-06-15", "2025-06-15")
    assert written["next week"] == ("2025-06-30", "2025-07-06"), "from 27 June, the day its line is of"
    assert written["in two weeks' time"] == ("2026-01-16", "2026-01-16")


def test_what_stands_under_a_heading_that_names_a_day_is_counted_from_that_day():
    minutes = cut(("Meeting of 14 January 2025", "Present: eight members. The gate is mended next month."),
                  ("Meeting of 11 March 2025", "Present: seven members. The gate is painted next month."),
                  ("The break-in", "Three sheds were forced on the night of 9 March. The police come next week."))
    done = days.worked_out(minutes)
    assert [(span.from_day, span.to_day, span.sure) for span in done[0].spans] == [("2025-02-01", "2025-02-28", config.OWN_DAY_LABELLED)]
    assert [(span.from_day, span.to_day) for span in done[1].spans] == [("2025-04-01", "2025-04-30")]
    # under a heading that names no day, the dated heading before it still says the year, less surely
    night, week = done[2].spans
    assert (night.from_day, week.from_day, week.to_day) == ("2025-03-09", "2025-03-17", "2025-03-23")
    assert week.sure == config.OWN_DAY_FIRST


def test_worked_out_again_the_days_are_the_same_and_nothing_else_of_a_passage_changes():
    cuts = cut(MAIL, *INVOICE)
    once = days.worked_out(cuts)
    assert days.worked_out(once) == once and [one.spans for one in days.worked_out(once)] == [one.spans for one in once]
    assert [(one.heading, one.text, one.parts) for one in once] == [(one.heading, one.text, one.parts) for one in cuts]
    assert [[(span.type, span.as_written, span.at) for span in one.spans] for one in once] == \
           [[(span.type, span.as_written, span.at) for span in one.spans] for one in cuts]


def test_the_two_modules_ask_no_model_and_are_short():
    for module in (dates, days):
        source = open(module.__file__).read()
        assert "llm" not in source and "embed" not in source and "print(" not in source
        assert source.count("\n") < 300
