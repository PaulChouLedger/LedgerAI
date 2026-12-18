"""Tests for aura/ingest/extract.py: what in a passage is a date, an amount, a mail address or a
number, as it is written.

Every name and number in them is made up.

Run:  .venv/bin/python -m pytest tests/aura/test_ingest_extract.py -q
"""

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "aura"))

from ingest import extract                                      # noqa: E402
from ingest.extract import AMOUNT, DATE, MAIL, NUMBER           # noqa: E402
from ingest.records import Cut                                  # noqa: E402


def found(text: str) -> list:
    return [(span.type, span.as_written) for span in extract.spans(text)]


def test_each_thing_is_kept_as_it_is_written_with_where_it_begins():
    text = "Paid on 14 March 2026: $1,450.00 to Dev Okafor (dev@okafor-plumbing.example), invoice INV-2026-0417, call 555 0177."
    spans = extract.spans(text)
    assert [(span.type, span.as_written) for span in spans] == [
        (DATE, "14 March 2026"), (AMOUNT, "$1,450.00"), (MAIL, "dev@okafor-plumbing.example"),
        (NUMBER, "INV-2026-0417"), (NUMBER, "555 0177")]
    assert all(text[span.at:span.at + len(span.as_written)] == span.as_written for span in spans)
    assert [span.at for span in spans] == sorted(span.at for span in spans)
    # Which day a date is, is another step's: nothing is said of it here.
    assert all(span.from_day is None and span.to_day is None for span in spans)


@pytest.mark.parametrize("written", [
    "14 March 2026", "14th of March 2026", "March 14, 2026", "Mar. 14, 2026", "Monday 9 March 2026", "Mon, 9 March 2026",
    "2026-03-14", "03/04/2026", "3.4.26", "14-03-2026", "14 March", "March 14", "March 2026", "Sept 2026",
    "Friday of next week", "next Friday", "last month", "this year", "three weeks from today", "10 days ago", "in two weeks",
    "tomorrow", "Yesterday",
])
def test_the_ways_a_date_is_written(written):
    assert found(f"It was moved to {written}, as agreed.") == [(DATE, written)]


@pytest.mark.parametrize("text", [
    "May I ask what you may need?",             # a month's name that is a word
    "They march in step.",
    "It is version 1.2.3 of the plan.",
    "The bins are collected on Tuesday morning.",      # a day of every week is no date
    "Chapter 14 of 20, at 18:02.",
    "In 2026 there were 12 of them.",           # a year alone is a figure
])
def test_what_is_no_date(text):
    assert DATE not in [kind for kind, _written in found(text)]


@pytest.mark.parametrize("written", [
    "$1,450.00", "$ 80", "US$40", "€1,200", "£55", "EUR 3 million", "USD 1,450", "$2.5 billion", "$40k",
    "1,450 dollars", "64.95 dollars", "31 cents", "420,000 pounds", "3 million euros", "1 dollar", "80 €", "1,450 USD",
])
def test_the_ways_an_amount_is_written(written):
    assert found(f"The cost is {written} in all.") == [(AMOUNT, written)]


@pytest.mark.parametrize("text", [
    "There are 1,450 members and 12.5 km of path.",
    "The deductible is 750 for every claim.",           # a figure with no currency beside it is not known to be money
    "It rose by 4.5 percent.",
])
def test_a_figure_with_no_currency_is_no_amount(text):
    assert found(text) == []


@pytest.mark.parametrize("written", [
    "INV-2026-0417", "114-3920441-7719", "555 0177", "0800 555 0199", "+44 20 7946 0958", "48213377", "#48213", "No. 5521",
    "DE89 3704 0044 0532 0130 00", "DE89370400440532013000", "AB/2291/77", "TJ-2291",
])
def test_the_ways_a_number_of_an_order_or_an_account_is_written(written):
    assert found(f"See {written} for it.") == [(NUMBER, written)]


@pytest.mark.parametrize("text", [
    "In 2026 the 12 members met in room C17.",          # a year, a count, a room
    "Print it on A4, pages 3 to 9.",
    "The postcode is 48213.",
    "It weighs 1,500 grams at 08:30.",
    "Vitamin B12 and an MP3 player.",
])
def test_a_figure_one_counts_with_is_no_number(text):
    assert found(text) == []


@pytest.mark.parametrize("written", ["dev@okafor-plumbing.example", "m.lind+boat@mail.example.org", "A_B@x-y.example"])
def test_a_mail_address(written):
    assert found(f"Write to {written}.") == [(MAIL, written)]
    assert found(f"({written})") == [(MAIL, written)]


def test_a_place_is_given_to_one_kind_only():
    """A date with slashes is not also a number, the figures of an amount are not one, and an
    address with digits in it is an address."""
    assert found("Order 20260314 of 03/04/2026 for $1,450,000 by lind1984@mail.example") == [
        (NUMBER, "20260314"), (DATE, "03/04/2026"), (AMOUNT, "$1,450,000"), (MAIL, "lind1984@mail.example")]


def test_the_same_thing_twice_is_two_spans():
    assert found("Call 555 0177. If nobody answers, call 555 0177 again.") == [(NUMBER, "555 0177")] * 2


def test_passages_are_given_their_spans_and_are_otherwise_as_they_were():
    cuts = [Cut("Tradespeople", "The plumber is Dev Okafor, 555 0177.", ((0, None, 3, 1),)),
            Cut("", "Nothing of the kind here.")]
    marked = extract.marked(cuts)
    assert marked == cuts and [cut.parts for cut in marked] == [cut.parts for cut in cuts]
    assert [[(span.type, span.as_written, span.at) for span in cut.spans] for cut in marked] == [[(NUMBER, "555 0177", 27)], []]
    assert extract.spans("") == ()

