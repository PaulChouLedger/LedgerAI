"""Numbers written out in words for the voice (aura/speech/in_words.py).

The voice reads digits badly ("180 pounds" came out "80 pounds") and words
well, so no digit is given to it. tests/aura/test_speaker.py has whole
sentences as the voice is given them; here are the numbers alone.
"""

from __future__ import annotations

import random
import re
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture
def words(monkeypatch):
    monkeypatch.syspath_prepend(str(REPO / "aura"))
    for name in [name for name in sys.modules if name.split(".")[0] in ("core", "speech")]:
        monkeypatch.delitem(sys.modules, name)
    from speech import in_words
    return in_words


@pytest.mark.parametrize("number, said", [
    (0, "zero"), (7, "seven"), (13, "thirteen"), (20, "twenty"), (21, "twenty-one"), (99, "ninety-nine"),
    (100, "one hundred"), (101, "one hundred and one"), (180, "one hundred and eighty"), (999, "nine hundred and ninety-nine"),
    (1000, "one thousand"), (1001, "one thousand and one"), (1250, "one thousand two hundred and fifty"),
    (2005, "two thousand and five"), (10000, "ten thousand"), (21005, "twenty-one thousand and five"),
    (262400, "two hundred and sixty-two thousand four hundred"), (1000000, "one million"),
    (1000042, "one million and forty-two"), (1250000, "one million two hundred and fifty thousand"),
    (2000000001, "two billion and one"),
])
def test_a_quantity(words, number, said):
    assert words.quantity(number) == said


@pytest.mark.parametrize("number, said", [
    (1, "first"), (2, "second"), (3, "third"), (4, "fourth"), (5, "fifth"), (8, "eighth"), (9, "ninth"),
    (12, "twelfth"), (14, "fourteenth"), (20, "twentieth"), (21, "twenty-first"), (30, "thirtieth"),
    (31, "thirty-first"), (100, "one hundredth"), (101, "one hundred and first"), (21005, "twenty-one thousand and fifth"),
])
def test_a_place_in_a_row(words, number, said):
    assert words.place(number) == said


@pytest.mark.parametrize("number, said", [
    (1066, "one thousand and sixty-six"), (1100, "eleven hundred"), (1905, "nineteen oh five"),
    (1999, "nineteen ninety-nine"), (2000, "two thousand"), (2005, "two thousand and five"), (2010, "twenty ten"),
    (2027, "twenty twenty-seven"), (2099, "twenty ninety-nine"), (2100, "two thousand one hundred"),
])
def test_a_year(words, number, said):
    assert words.year(number) == said


@pytest.mark.parametrize("written, said", [
    # a quantity
    ("180", "one hundred and eighty"), ("1,250", "one thousand two hundred and fifty"), ("12,000.50", "twelve thousand point five zero"),
    ("3.14", "three point one four"), ("0.5", "zero point five"), ("2749", "two thousand seven hundred and forty-nine"),
    # four digits from 1100 to 2099 are a year, unless an amount's word follows
    ("in 2027", "in twenty twenty-seven"), ("1500 pounds", "one thousand five hundred pounds"),
    ("2000 dollars", "two thousand dollars"), ("1999 percent", "one thousand nine hundred and ninety-nine percent"),
    ("1,999", "one thousand nine hundred and ninety-nine"), ("1999.5", "one thousand nine hundred and ninety-nine point five"),
    # digit by digit: a nought in front, or more digits than anybody says as one number
    ("0143", "zero one four three"), ("007", "zero zero seven"), ("12345678901234567", "one two three four five six seven eight nine zero one two three four five six seven"),
    # places
    ("the 3rd", "the third"), ("21st", "twenty-first"), ("the 100th time", "the one hundredth time"),
    # a number that touches letters gets a space
    ("M25", "M twenty-five"), ("24kW", "twenty-four kW"), ("B2B", "B two B"),
    # times
    ("7:45", "seven forty-five"), ("9:00", "nine o'clock"), ("9:05", "nine oh five"), ("12:30pm", "twelve thirty pm"),
    ("9:00am", "nine am"), ("00:15", "zero fifteen"),
    # how long
    ("1:00:30", "one hour and thirty seconds"), ("2:15:01", "two hours, fifteen minutes and one second"), ("0:00:00", "no time"),
    # dates
    ("2026-11-09", "the ninth of November twenty twenty-six"),
    ("14 March", "the fourteenth of March"), ("the 14th of March 2027", "the fourteenth of March twenty twenty-seven"),
    ("March 14", "March fourteenth"), ("March 14, 2027", "March fourteenth, twenty twenty-seven"), ("May 2027", "May twenty twenty-seven"),
    ("14/03/2027", "fourteen, three, twenty twenty-seven"), ("1/9/25", "one, nine, twenty-five"),
    # from one to another
    ("2024-2025", "twenty twenty-four to twenty twenty-five"), ("10-12", "ten to twelve"), ("3 \u2013 5", "three to five"),
    ("1,250-2,000", "one thousand two hundred and fifty to two thousand"), ("2.5-3.5", "two point five to three point five"),
    # decades
    ("the 1990s", "the nineteen nineties"), ("the 90s", "the nineties"), ("the 2000s", "the two thousands"), ("the 1900s", "the nineteen hundreds"),
    # signs and parts
    ("-5", "minus five"), ("5%", "five percent"), ("5 %", "five percent"), ("1/2", "a half"), ("1/2 a mile", "half a mile"),
    ("1/4", "a quarter"), ("3/4", "three quarters"), ("2/3", "two thirds"), ("1/8", "an eighth"), ("3/10", "three tenths"),
    ("24/7", "twenty-four/seven"), ("3/2", "three/two"),
    # a version, or an address on the network
    ("3.5.1", "three point five point one"), ("192.168.1.10", "one hundred and ninety-two point one hundred and sixty-eight point one point ten"),
])
def test_how_a_number_is_said_goes_by_how_it_is_written(words, written, said):
    assert words.written_out(written) == said


def test_what_is_not_a_number_is_left_as_it_is(words):
    text = "Ring Dev Okafor, the plumber: he comes on Tuesday \u2014 or not at all."
    assert words.written_out(text) == text


def test_the_end_of_a_sentence_is_not_taken_for_a_point(words):
    assert words.written_out("It costs 180. The rest is 20.") == "It costs one hundred and eighty. The rest is twenty."
    assert words.written_out("On March 14. In 2027.") == "On March fourteenth. In twenty twenty-seven."


def test_no_digit_is_left_however_the_numbers_are_written(words):
    """Whatever is made of a number, it is made of words: a digit that
    reached the voice was said wrongly more often than not."""
    random.seed(7)
    digits = lambda most: str(random.randrange(10 ** random.randint(1, most)))
    shapes = [
        lambda: digits(9), lambda: f"{random.randrange(1000)},{random.randrange(1000):03d}", lambda: f"{digits(4)}.{digits(3)}",
        lambda: f"{digits(2)}:{random.randrange(100):02d}", lambda: f"{digits(4)}-{digits(4)}", lambda: f"{digits(2)}/{digits(2)}/{digits(4)}",
        lambda: f"{random.randint(1900, 2100)}-{random.randrange(20):02d}-{random.randrange(40):02d}", lambda: f"0{digits(5)}",
        lambda: f"{digits(2)}th", lambda: f"-{digits(3)}%", lambda: f"A{digits(3)}b", lambda: f"{digits(2)}.{digits(2)}.{digits(2)}",
        lambda: f"{digits(1)}/{digits(1)}", lambda: f"{digits(2)}:{digits(2)}:{digits(2)}", lambda: f"{digits(20)}",
    ]
    for _ in range(3000):
        text = " ".join(random.choice(shapes)() + random.choice(["", ",", ".", " March", "s"]) for _ in range(3))
        said = words.written_out(text)
        assert not re.search(r"\d", said), f"{text!r} was given as {said!r}"


def test_the_module_needs_nothing_of_the_app(words):
    """The tools that make recordings use it without the app."""
    source = Path(words.__file__).read_text()
    assert [line for line in source.splitlines() if line.startswith(("import ", "from "))] == ["from __future__ import annotations", "import re"]
