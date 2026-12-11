"""
speech.in_words -- Numbers written out in words, as the voice is given them.

The voice (Pocket TTS) reads words well and digits badly: "180 pounds" came
out as "80 pounds", "4471902" lost a digit, "$1,250.75" was said "150.75".
Written in words every one of them came out right. So no digit reaches the
voice: `written_out` puts words in place of every number left in a text.

What a number is said as is decided by how it is written:

    180, 1,250          a quantity         one hundred and eighty
    3.5                 with a point       three point five
    14th                a place in a row   fourteenth
    2027                a year             twenty twenty-seven
    0143, 0 2 0         digit by digit     zero one four three
    7:45                a time             seven forty-five
    1:00:30             how long           one hour and thirty seconds
    2026-11-09          a date             the ninth of November twenty twenty-six
    14 March, March 14  a day              the fourteenth of March, March fourteenth
    10-12               from one to other  ten to twelve
    5%                  a share            five percent
    3/4                 a part             three quarters
    3.5.1               a version          three point five point one
    14/03/2027          a date, as written fourteen, three, twenty twenty-seven

Four digits from 1100 to 2099 are a year unless an amount's word follows
("1500 pounds"): "The alarm code is 2749" is a quantity, and "1500 kWh" is
said "fifteen hundred", which is English too. Zero Qt imports, and nothing
of the app's.
"""

from __future__ import annotations

import re

_ONES = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
         "sixteen seventeen eighteen nineteen").split()
_TENS = "- - twenty thirty forty fifty sixty seventy eighty ninety".split()
_THOUSANDS = ("", " thousand", " million", " billion", " trillion")
_PLACES = {"one": "first", "two": "second", "three": "third", "five": "fifth", "eight": "eighth",
           "nine": "ninth", "twelve": "twelfth"}
_MONTHS = ("January February March April May June July August September October November December").split()

# A number longer than this is not a quantity anybody says; it is read out
# digit by digit.
_MOST_DIGITS = 15


def _under_a_thousand(number: int) -> str:
    hundreds, rest = divmod(number, 100)
    words = []
    if hundreds:
        words.append(f"{_ONES[hundreds]} hundred")
    if rest >= 20:
        tens, ones = divmod(rest, 10)
        words.append(_TENS[tens] + (f"-{_ONES[ones]}" if ones else ""))
    elif rest or not hundreds:
        words.append(_ONES[rest])
    return " and ".join(words)


def quantity(number: int) -> str:
    """180 as "one hundred and eighty", 2005 as "two thousand and five"."""
    if number < 1000:
        return _under_a_thousand(number)
    groups = []
    while number:
        number, group = divmod(number, 1000)
        groups.append(group)
    words = [_under_a_thousand(group) + _THOUSANDS[place]
             for place, group in reversed(list(enumerate(groups))) if group]
    if 0 < groups[0] < 100:                                 # "two thousand and five"
        words[-1] = "and " + words[-1]
    return " ".join(words)


def digit_by_digit(digits: str) -> str:
    """"0143" as "zero one four three"."""
    return " ".join(_ONES[int(digit)] for digit in digits)


def place(number: int) -> str:
    """14 as "fourteenth", 21 as "twenty-first"."""
    before, last = re.fullmatch(r"(.*[ -])?(\w+)", quantity(number)).groups()
    if last in _PLACES:
        last = _PLACES[last]
    else:
        last = (last[:-1] + "ie" if last.endswith("y") else last) + "th"
    return (before or "") + last


def year(number: int) -> str:
    """1999 as "nineteen ninety-nine", 2005 as "two thousand and five", 2027
    as "twenty twenty-seven"."""
    century, rest = divmod(number, 100)
    if 2000 <= number <= 2009 or not 1100 <= number <= 2099:
        return quantity(number)
    if not rest:
        return f"{quantity(century)} hundred"
    return f"{quantity(century)} {'oh ' if rest < 10 else ''}{quantity(rest)}"


def _is_a_year(digits: str) -> bool:
    return len(digits) == 4 and 1100 <= int(digits) <= 2099


def _date(found: re.Match) -> str:
    in_year, month, day = (int(part) for part in found.groups())
    if not (1 <= month <= 12 and 1 <= day <= 31):
        return found.group(0)
    return f"the {place(day)} of {_MONTHS[month - 1]} {year(in_year)}"


def _decade(found: re.Match) -> str:
    century, tens = found.group(1), int(found.group(2))
    said = _TENS[tens][:-1] + "ies" if tens >= 2 else "tens" if tens else "hundreds"
    if not century:
        return said
    if not tens:
        return f"{quantity(int(century))} hundreds" if century != "20" else "two thousands"
    return f"{quantity(int(century))} {said}"


def _how_long(found: re.Match) -> str:
    parts = [f"{quantity(int(count))} {name}{'' if int(count) == 1 else 's'}"
             for count, name in zip(found.groups(), ("hour", "minute", "second")) if int(count)]
    if not parts:
        return "no time"
    return ", ".join(parts[:-1]) + (" and " if parts[:-1] else "") + parts[-1]


def _time(found: re.Match) -> str:
    hour, minutes = int(found.group(1)), int(found.group(2))
    if hour > 24 or minutes > 59:
        return found.group(0)
    letters_follow = found.end() < len(found.string) and found.string[found.end()].isalpha()
    if not minutes:
        said = quantity(hour) if letters_follow else f"{quantity(hour)} o'clock"
    else:
        said = f"{quantity(hour)} {'oh ' if minutes < 10 else ''}{quantity(minutes)}"
    return said + (" " if letters_follow else "")


def _part(found: re.Match) -> str:
    """1/2 as "a half", 2/3 as "two thirds", 3/4 as "three quarters"."""
    parts, of = int(found.group(1)), int(found.group(2))
    if not 0 < parts < of:
        return found.group(0)
    name = {2: "half", 4: "quarter"}.get(of) or place(of)
    if parts == 1:
        return f"{'an' if of == 8 else 'a'} {name}"
    return f"{quantity(parts)} {'halves' if of == 2 else name + 's'}"


# An amount's word after four digits: they are a quantity then, not a year.
_AMOUNT_FOLLOWS = re.compile(r"\s*(?:dollars?|pounds?|euros?|pence|cents?|percent|%)\b|\s*%")

_NUMBER = re.compile(r"(?<!\d)(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d+))?(st|nd|rd|th)?(?![\d])")


def _number(found: re.Match) -> str:
    whole, after_point, place_ending = found.groups()
    text, start, end = found.string, found.start(), found.end()
    digits = whole.replace(",", "")
    if place_ending and not after_point:
        said = place(int(digits))
    elif len(digits) > _MOST_DIGITS or (len(digits) > 1 and digits[0] == "0" and "," not in whole):
        said = digit_by_digit(digits)
    elif "," not in whole and not after_point and _is_a_year(digits) and not _AMOUNT_FOLLOWS.match(text, end):
        said = year(int(digits))
    else:
        said = quantity(int(digits))
    if after_point:
        said += " point " + digit_by_digit(after_point) + (place_ending or "")
    # "M25" is "M twenty-five", and "24kW" "twenty-four kW"
    before = " " if start and text[start - 1].isalpha() else ""
    after = " " if end < len(text) and text[end].isalpha() else ""
    return before + said + after


_MONTH = "(" + "|".join(_MONTHS) + ")"

_RULES = [
    (re.compile(r"(?<![\w-])(\d{4})-(\d\d)-(\d\d)(?![\w-])"), _date),
    (re.compile(r"(?:\b[Tt]he )?(?<![\w.,/-])(\d{1,2})(?:st|nd|rd|th)? (?:of )?" + _MONTH + r"\b"),
     lambda found: f"the {place(int(found.group(1)))} of {found.group(2)}"),
    (re.compile(r"\b" + _MONTH + r" (\d{1,2})(?:st|nd|rd|th)?(?![\w-]|[.,]\d)"),
     lambda found: f"{found.group(1)} {place(int(found.group(2)))}"),
    # the years 2024-2025, and the 1990s
    (re.compile(r"(?<![\w-])((?:1[1-9]|20)\d\d)\s?[-–]\s?((?:1[1-9]|20)\d\d)(?![\w-])"),
     lambda found: f"{year(int(found.group(1)))} to {year(int(found.group(2)))}"),
    (re.compile(r"(?<![\w.,-])(1[1-9]|20)?(\d)0s\b"), _decade),
    (re.compile(r"(?<![\w:.])(\d{1,2}):(\d\d):(\d\d)(?![\w:])"), _how_long),
    (re.compile(r"(?<![\w:.])(\d{1,2}):(\d\d)(?![\d:])"), _time),
    # 10-12 is "ten to twelve"; -5 is "minus five"
    (re.compile(r"(?<![\w.,-])(_N_)\s?[-–]\s?(_N_)(?![\w-]|[.,]\d)".replace("_N_", r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?")),
     r"\1 to \2"),
    (re.compile(r"(?<![\w.,)])-(?=\d)"), "minus "),
    (re.compile(r"(?<=\d)\s?%"), " percent"),
    # a date with slashes says the numbers in the order they are written:
    # whether 03/04 is March or April is not for the voice to decide
    (re.compile(r"(?<![\w/.])(\d{1,2})/(\d{1,2})/(\d{4}|\d\d)(?![\w/]|\.\d)"),
     lambda found: ", ".join(str(int(part)) if len(part) < 4 else part for part in found.groups())),
    (re.compile(r"(?<![\w.,])\d+(?:\.\d+){2,}(?![\w,]|\.\d)"),
     lambda found: " point ".join(quantity(int(part)) for part in found.group(0).split("."))),
    (re.compile(r"(?<![\w/.])1/2(?= an? )"), "half"),
    (re.compile(r"(?<![\w/.,])(\d)/(\d|10)(?![\w/]|[.,]\d)"), _part),
    (_NUMBER, _number),
]


def written_out(text: str) -> str:
    """`text` with every number in it written in words."""
    for pattern, instead in _RULES:
        text = pattern.sub(instead, text)
    return text
