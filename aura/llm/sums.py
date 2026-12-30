"""
llm.sums -- Adds up what the model would otherwise add up itself, and get wrong.

    sums.line(found)    # "[Worked out for you: the totals of March (1154.91), April (852.15) and
                        #   May-June (2731) add up to 4738.06.]", or ""

A workbook of what somebody bought has a sheet a period, and each sheet ends
in its own total. Asked to summarize it, the 4B gives the three totals as
they are written and then one for all of it, which no cell has: "$3,338.41"
and "$3,938.41" for 1154.91, 852.15 and 2731, and on the Orin NX on 14
December 9,744 dollars where the sheets said 13,814.72. Told not to add up,
it adds up.

So the sum is worked out here and given to the model with the passages. Only
what the passages themselves show to be totals is added: under a heading (a
sheet, a table) whose rows are written "Column: value; Column: value", the
last row's number in a column is that column's total when it is the sum of
the numbers above it. Nothing is taken for a total by its name ("GRAND
TOTAL", or a last row with no name at all). A heading's total is that of the
last such column, which is where a table has what a row comes to. With two
headings or more that have one, their totals are added; with fewer there is
nothing to add that is not written.

What the totals are of is not known here: two sheets that are not to be
added (what came in, what went out) are added all the same, and it is the
model that is told what was added, by the headings' names, and uses it or
does not.

No model, and nothing but the standard library.
"""

from __future__ import annotations

import re
from typing import Optional

# A number as a cell has it: 1154.91, 1,154.91, $2,731, 300.00 USD. Not an order number or a date.
_NUMBER = re.compile(r"^[^\d\-]{0,3}(-?\d{1,3}(?:,\d{3})+(?:\.\d+)?|-?\d+(?:\.\d+)?)(?:\s?[A-Za-z%€£$]{1,3})?$")
# Positional labels from ingest.parse.sheet preserve evidence, not its units.
# Two codes adding up to a third must not turn them into prices.
_POSITIONAL = re.compile(r"^Column [A-Z]{1,3}: ")
# How far a total may be from the sum of what is above it, for each number added: what is lost when
# each was rounded to a cent.
ROUNDED_BY = 0.006
# A heading's rows are a table when it has this many with numbers above the total.
ROWS_FROM = 2

WORKED_OUT = "[Worked out for you: the totals of {parts} add up to {whole}.]"

# The arithmetic below works on bare numbers. Never hand the model a sum,
# average or comparison across explicitly different currencies as a fact.
SEPARATE_CURRENCIES = ("[The amounts are in different currencies. Give only the original figures in their own "
                       "currencies. If asked to combine or compare them, say that requires an exchange rate. "
                       "For an average across currencies, give only that explanation, no numbers.]")
_CURRENCY = re.compile(r"[$£€¥₹]|(?<![a-z])(?:USD|CAD|AUD|NZD|HKD|SGD|EUR|GBP|JPY|CNY|INR|CHF|MXN|BRL|"
                       r"SEK|NOK|DKK|PLN|ZAR|KRW|AED|ILS|TWD|THB|PHP|CZK|TRY)(?![a-z])", re.I)
_SYMBOLS = {"£": "GBP", "€": "EUR", "₹": "INR"}
_NAMED_CURRENCY = re.compile(r"\b(?:dollars?|pounds?|euros?|yen|rupees?|pesos?|francs?)\b", re.I)


def mentions_currency(text: str) -> bool:
    """A cue to keep sources separate, not proof of the unit of any particular value."""
    return bool(_CURRENCY.search(text) or _NAMED_CURRENCY.search(text))


def _mixed_currencies(found: list) -> bool:
    """Look at numeric cells, their labels and explicit currency columns, not product descriptions.
    A bare dollar or yen sign does not identify a country, so do not equate it with an ISO code."""
    units = set()
    for passage in found:
        if not _CURRENCY.search(passage.heading) and not _CURRENCY.search(passage.text):
            continue
        for line in passage.text.splitlines():
            for cell in line.split("; "):
                column, _, value = cell.rpartition(": ")
                if _number(value) is None and column.lower() not in ("currency", "currency code"):
                    continue
                for unit in _CURRENCY.findall(f"{passage.heading} {cell}".upper()):
                    units.add(_SYMBOLS.get(unit, unit))
                    if len(units) > 1:
                        return True
    return False


# What asks how much something came to; its rows that have a word of it are added up (of_rows).
HOW_MUCH = re.compile(r"\b(how much|costs?|cost us|spen[dt]|paid|pay|total|sum|add(?:s|ed)? up|price)\b", re.IGNORECASE)
# A word of it that is this long and not one of these picks the rows out: three letters, since 22 December
# ("SSDs" had picked out nothing, the Mac with the Orin NX's index, of two rows).
ROW_WORDS_FROM = 3
NOT_OF_A_ROW = frozenset("""what much cost costs cost did does have spend spent paid total totals price sum
    they their them there were with that this these those from about item items many come came altogether
    together when which where would could should please tell know the and for how all any one two was are
    you get got buy our per its has had not but out own set each every""".split())

OF_ROWS = "[Worked out for you: the {count} rows that have \"{words}\" are {parts}, and they add up to {whole}.]"
OF_ROWS_MANY = "[Worked out for you: the {count} rows that have \"{words}\" are {parts}, and they are {many} in all.]"
OF_AMOUNT = "[Worked out for you: the {count} rows{of} that came to {what} are {parts}, and they add up to {whole}.]"
# What asks how many there were, which a QUANTITY column counts; what asks for the rows over or under an amount.
HOW_MANY = re.compile(r"\b(how many|quantity|number of)\b", re.IGNORECASE)
AMOUNT = re.compile(r"\b(under|below|less than|cheaper than|over|above|more than|dearer than)\s+\$?(\d+(?:\.\d+)?)\b",
                    re.IGNORECASE)
ONE_ROW = "[Worked out for you: {part}.]"
SHEETS = "[Worked out for you: of all the workbook, {what}.]"
# What asks what one of a row cost; how many a row is of, by its column's name; what asks for a share.
EACH = re.compile(r"\b(each|apiece|per (unit|piece|item|one)|a piece|one of them)\b", re.IGNORECASE)
QUANTITY = re.compile(r"\b(qty|quantity|units?|count|pcs|pieces)\b", re.IGNORECASE)
SHARE = re.compile(r"\b(percent\w*|%|fraction|share|proportion|part of)\b", re.IGNORECASE)
# What asks of the sheets of a workbook (sheets), and a column of tax.
ACROSS = re.compile(r"\b(how much|how many|total|totals|sum|altogether|in all|average|mean|most|least|highest|lowest|biggest"
                    r"|smallest|cheapest|more|less|difference|plus|percent\w*|fraction|share|periods?|sheets?|months?|spen[dt]"
                    r"|paid|pay|tax|taxes|cost|costs|summar\w*|overview|break\s*down)\b", re.IGNORECASE)
TOTAL_ROW = re.compile(r"^\W*(grand\s+|sub\s*)?totals?\b", re.IGNORECASE)
EXCEPT = re.compile(r"\b(?:except|excluding|other than|apart from|but not|not counting|without)\b(.+)$", re.IGNORECASE)
ALL_BUT = "[Worked out for you: all of {of} but {parts} comes to {whole}.]"
PARTS = re.compile(r"\band\b|\bplus\b|,|&", re.IGNORECASE)
TAX = re.compile(r"\W*(sales\s+)?(tax|taxes|vat|gst)(\s+(amount|paid))?\W*", re.IGNORECASE)


def _number(cell: str):
    found = _NUMBER.match(cell.strip())
    return float(found.group(1).replace(",", "")) if found else None


def _rows(text: str) -> list[dict]:
    """The rows of a passage's text, each as {column: number} for the cells that are numbers. A cell
    with no column's name before it has "" for one."""
    rows = []
    for line in text.split("\n"):
        if not line.strip() or line.endswith("...") or _POSITIONAL.match(line):
            continue
        row: dict = {}
        for cell in line.split("; "):
            column, colon, value = cell.rpartition(": ")
            number = _number(value)
            if number is not None:
                row[column if colon else ""] = (number, value.strip())
        rows.append(row)
    return rows


def totals(found: list) -> list[tuple]:
    """(heading, the total as it is written, the total) for each heading of `found` whose last row
    is the sum of the rows above it, in the document's order. `found` are passages of one
    document, with a `heading`, a `text` and where they stand (`parts`)."""
    by_heading: dict = {}
    if all(getattr(passage, "parts", ()) for passage in found):
        # in the document's order, whatever order they were found in: (page, paragraph) of where each begins
        found = sorted(found, key=lambda passage: (passage.parts[0][1] or 0, passage.parts[0][2]))
    for passage in found:
        by_heading.setdefault(passage.heading, []).extend(_rows(passage.text))
    result = []
    for heading, rows in by_heading.items():
        rows = [row for row in rows if row]
        if len(rows) <= ROWS_FROM:
            continue
        last = rows[-1]
        for column in reversed(list(last)):
            above = [row[column][0] for row in rows[:-1] if column in row]
            if len(above) >= ROWS_FROM and abs(sum(above) - last[column][0]) <= ROUNDED_BY * len(above):
                result.append((heading, last[column][1], last[column][0]))
                break
    return result


def line(found: list) -> str:
    """What the model is told of the sum of the totals in `found`, or "" when there are not two."""
    parts = totals(found)
    if len(parts) < 2 or _mixed_currencies(found):
        return ""
    whole = sum(total for _heading, _written, total in parts)
    cents = any("." in written for _heading, written, _total in parts)
    named = [f"{heading or 'one table'} ({written})" for heading, written, _total in parts]
    return WORKED_OUT.format(parts=", ".join(named[:-1]) + " and " + named[-1],
                             whole=f"{whole:.2f}" if cents else f"{whole:.0f}")


def _stems(text: str) -> set:
    return {word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith("ss") else word
            for word in re.findall(r"[a-z0-9]+", text.lower())}


def _named_rows(found: list) -> list:
    """(heading, name, what it came to as written, how many, its words) for each row of the tables in
    `found` that has a name and a number: what it came to is its last number, how many its QUANTITY
    column (None without one)."""
    if all(getattr(passage, "parts", ()) for passage in found):
        found = sorted(found, key=lambda passage: (passage.parts[0][1] or 0, passage.parts[0][2]))
    lines: list = []
    for passage in found:
        lines += [(passage.heading, line) for line in passage.text.split("\n")
                  if line.strip() and not line.endswith("...") and not _POSITIONAL.match(line)
                  and (passage.heading, line) not in lines]
    rows = []
    for heading, line in lines:
        cells = [cell.rpartition(": ") for cell in line.split("; ")]
        numbers = [value.strip() for _column, _colon, value in cells if _number(value) is not None]
        names = [value.strip() for _column, _colon, value in cells if _number(value) is None and value.strip()]
        how_many = next((_number(value) for column, _colon, value in cells
                         if QUANTITY.search(column) and _number(value) is not None), None)
        if numbers and names and not TOTAL_ROW.search(names[0]):
            # what comes after "+" in a name is what came with it ("Mic Array + USB Cable" is no cable bought)
            rows.append((heading, names[0], numbers[-1], how_many, _stems(" ".join(name.split(" + ")[0] for name in names))))
    return rows


def _of_each_part(said: str, rows: list) -> list:
    """The rows of each thing `said` names apart, by "and", "plus" or a comma ("the Waveshare and the AGX
    Orin"): of each part, the rows that have every word of it that any row has. [] unless two parts or
    more each name a row."""
    chosen: list = []
    named = 0
    for part in PARTS.split(said):
        words = {word for word in _stems(part) if len(word) >= ROW_WORDS_FROM and not word.isdigit()} - NOT_OF_A_ROW
        words = {word for word in words if any(word in row[4] for row in rows)}
        of_it = [row for row in rows if words and words <= row[4]]
        if of_it:
            named += 1
            chosen += [row for row in of_it if row not in chosen]
    return chosen if named >= 2 else []


def of_rows(said: str, found: list, whole: Optional[float] = None, of_each: Optional[dict] = None) -> str:
    """A row calculation safe to give on its own, outside a workbook summary."""
    rows = _row_calculation(said, found, whole, of_each)
    return "" if rows == SEPARATE_CURRENCIES else rows


def _row_calculation(said: str, found: list, whole: Optional[float], of_each: Optional[dict]) -> str:
    """What the model is told of the rows of the tables in `found` that have every word of `said` that
    two rows or more have, when `said` asks how much (HOW_MUCH) and they are two or more but not all:
    each by its first cell that is not a number, with its heading and its last number, and their sum.
    One row alone when it is asked what each of it cost (EACH) and it is more than one. With `whole`,
    what all of it came to, the share of that when it is asked for (SHARE). Or "". On the Orin NX on 21
    December "How much did the Jetson boards cost?" was answered with the sum of three rows, of two
    sheets, and the names of two."""
    if not HOW_MUCH.search(said) and not EACH.search(said) and not SHARE.search(said):
        return ""
    # ... and a short one written in capitals, a model's name ("Orin NX")
    asked = ({word for word in _stems(said) if len(word) >= ROW_WORDS_FROM and not word.isdigit()}
             | {word.lower() for word in re.findall(r"\b[A-Z]{2}\b", said)}) - NOT_OF_A_ROW
    if not asked:
        return ""
    rows = _named_rows(found)
    of_sheet = [heading for heading in dict.fromkeys(row[0] for row in rows)
             if heading and re.search(rf"\b{re.escape(heading)}\b", said, re.IGNORECASE)]
    if len(of_sheet) == 1:         # of one sheet it names: its rows, and the share of what it came to
        rows = [row for row in rows if row[0] == of_sheet[0]]
        whole = (of_each or {}).get(of_sheet[0], whole)
        asked -= _stems(of_sheet[0])
    but = EXCEPT.search(said)
    if but and whole:
        if _mixed_currencies(found):
            return SEPARATE_CURRENCIES
        left_out = {word for word in _stems(but.group(1)) if len(word) >= ROW_WORDS_FROM} - NOT_OF_A_ROW
        left_out = {word for word in left_out if any(word in row[4] for row in rows)}
        out = [row for row in rows if left_out and left_out <= row[4]]
        if out and len(out) < len(rows):
            return ALL_BUT.format(of=of_sheet[0] if len(of_sheet) == 1 else "it",
                                  parts=", ".join(f"{name} ({written})" for _heading, name, written, _many, _words in out),
                                  whole=_money(whole - sum(_number(row[2]) for row in out), True))
    amount = AMOUNT.search(said)
    if amount and HOW_MUCH.search(said):
        if _mixed_currencies(found):
            return SEPARATE_CURRENCIES
        return _of_an_amount(amount, rows, of_sheet[0] if len(of_sheet) == 1 else "")
    chosen = _of_each_part(said, rows)
    words = {word for word in asked if any(word in row[4] for row in chosen)} if chosen else set()
    if not chosen:
        words = {word for word in asked if sum(word in row[4] for row in rows) >= 2}
        chosen = [row for row in rows if words and words <= row[4]]
    if not words:       # a word of it that one row has, for what each of it cost
        words = {word for word in asked if sum(word in row[4] for row in rows) == 1}
        chosen = [row for row in rows if words and words <= row[4]]
    each = bool(EACH.search(said))
    share_of = bool(whole and SHARE.search(said))
    if not chosen or len(chosen) == len(rows) or (len(chosen) == 1 and not (each and (chosen[0][3] or 0) > 1) and not share_of):
        return ""

    def named(heading, name, written, how_many):
        apiece = f", {how_many:g} of them at {_number(written) / how_many:.2f} each" if each and how_many and how_many > 1 else ""
        return f"{name} ({f'{heading}, ' if heading else ''}{written}{apiece})"

    if HOW_MANY.search(said) and len(chosen) > 1 and all(how_many for *_rest, how_many, _words in chosen):
        parts = [f"{name} ({f'{heading}, ' if heading else ''}{how_many:g})" for heading, name, _written, how_many, _words in chosen]
        return OF_ROWS_MANY.format(count=len(chosen), words=" ".join(sorted(words)), parts=", ".join(parts[:-1]) + " and " + parts[-1],
                                   many=f"{sum(how_many for *_rest, how_many, _words in chosen):g}")
    if _mixed_currencies(found):
        return SEPARATE_CURRENCIES
    parts = [named(heading, name, written, how_many) for heading, name, written, how_many, _words in chosen]
    if len(chosen) == 1:
        alone = _number(chosen[0][2])
        return ONE_ROW.format(part=parts[0] + (f", which is {100 * alone / whole:.1f} percent of all of "
                                               f"{of_sheet[0] if len(of_sheet) == 1 else 'it'} ({whole:.2f})" if share_of else ""))
    total = sum(_number(written) for _heading, _name, written, _how_many, _words in chosen)
    cents = any("." in written for _heading, _name, written, _how_many, _words in chosen)
    said_whole = f"{total:.2f}" if cents else f"{total:.0f}"
    share = (f", which is {100 * total / whole:.1f} percent of all of it ({whole:.2f})"
             if whole and SHARE.search(said) else "")
    return OF_ROWS.format(count=len(chosen), words=" ".join(sorted(words)),
                          parts=", ".join(parts[:-1]) + " and " + parts[-1], whole=said_whole + share)


def _of_an_amount(amount, rows: list, sheet: str) -> str:
    """What the model is told of the rows (of `sheet`, when one is named) that came to less or more than
    what `amount` says ("How much on things under 50 dollars in August?"), and their sum, or ""."""
    limit, under = float(amount.group(2)), amount.group(1).lower() in ("under", "below", "less than", "cheaper than")
    chosen = [row for row in rows if (_number(row[2]) < limit if under else _number(row[2]) > limit)]
    if not chosen or len(chosen) == len(rows):
        return ""
    cents = any("." in row[2] for row in chosen)
    parts = [f"{name} ({f'{heading}, ' if heading and not sheet else ''}{written})" for heading, name, written, _many, _words in chosen]
    if len(chosen) == 1:
        return ONE_ROW.format(part=f"of all the rows{f' of {sheet}' if sheet else ''} only {parts[0]} came to "
                                   f"{'less' if under else 'more'} than {amount.group(2)}")
    return OF_AMOUNT.format(count=len(chosen), of=f" of {sheet}" if sheet else "",
                            what=f"{'less' if under else 'more'} than {amount.group(2)}",
                            parts=", ".join(parts[:-1]) + " and " + parts[-1],
                            whole=_money(sum(_number(row[2]) for row in chosen), cents))


def _tables(found: list) -> list:
    """(heading, rows above the total, {column: (total, as written)} of each column whose last row is
    the sum of the rows above it, the last such column) for each table of `found`, in the document's order."""
    by_heading: dict = {}
    if all(getattr(passage, "parts", ()) for passage in found):
        found = sorted(found, key=lambda passage: (passage.parts[0][1] or 0, passage.parts[0][2]))
    for passage in found:
        by_heading.setdefault(passage.heading, []).extend(_rows(passage.text))
    tables = []
    for heading, rows in by_heading.items():
        rows = [row for row in rows if row]
        if len(rows) <= ROWS_FROM:
            continue
        last, columns = rows[-1], {}
        for column in last:
            above = [row[column][0] for row in rows[:-1] if column in row]
            if len(above) >= ROWS_FROM and abs(sum(above) - last[column][0]) <= ROUNDED_BY * len(above):
                columns[column] = (last[column][0], last[column][1])
        if columns:
            last_column = list(columns)[-1]
            for column in {column for row in rows[:-1] for column in row if TAX.fullmatch(column)} - set(columns):
                above = [row[column][0] for row in rows[:-1] if column in row]
                if len(above) == len(rows) - 1 and len(above) >= ROWS_FROM:
                    columns[column] = (sum(above), f"{sum(above):.2f}")
            tables.append((heading, len(rows) - 1, columns, last_column))
    return tables


def _money(number: float, cents: bool) -> str:
    return f"{number:.2f}" if cents else f"{number:.0f}"


def sheets(said: str, found: list) -> str:
    """What the model is told of the tables of `found`, a workbook's every passage, when `said` asks how
    much, how many, the most, the least or an average of them (ACROSS): what each comes to and how many
    rows it has, what each column of tax comes to, and, with two or more, their sum, their average, which
    is the most and which the least, and, of two that it names, their sum and how far apart they are. And
    which column is what a row came to, when there is more than one that is added up. Or "". On the Mac
    with the Orin NX's index on 22 December, of sixty things asked of a workbook of three sheets, "How
    much did I spend in all three periods?", "What was the average per period?" and "What's the most I
    spent in one period?" were answered that it was not found, "How much tax did I pay in September?"
    with a sum of its own, and six prices with what a row came to before tax."""
    tables = _tables(found)
    if not tables or not ACROSS.search(said):
        return ""
    if _mixed_currencies(found):
        return SEPARATE_CURRENCIES
    cents = any("." in table[2][table[3]][1] for table in tables)
    each = []
    for heading, rows, columns, last in tables:
        taxes = [f"{column.lower()} {written}" for column, (_total, written) in columns.items() if TAX.fullmatch(column)]
        each.append(f"{heading or 'one table'}: {rows} rows, {columns[last][1]}" + (f" ({', '.join(taxes)})" if taxes else ""))
    said_of = [f"of each sheet, {'; '.join(each)}"]
    if len(tables) >= 2:
        totals = [(heading, columns[last][0]) for heading, _rows, columns, last in tables]
        whole = sum(total for _heading, total in totals)
        most, least = max(totals, key=lambda one: one[1]), min(totals, key=lambda one: one[1])
        said_of.append(f"together they come to {_money(whole, cents)}, {_money(whole / len(totals), True)} a sheet on average; "
                       f"the most is {most[0]} ({_money(most[1], cents)}), the least {least[0]} ({_money(least[1], cents)})")
        tax_columns = {column for _heading, _rows, columns, _last in tables for column in columns if TAX.fullmatch(column)}
        for column in sorted(tax_columns):
            of_it = [columns[column][0] for _heading, _rows, columns, _last in tables if column in columns]
            if len(of_it) >= 2:
                said_of.append(f"their {column.lower()} comes to {_money(sum(of_it), True)}")
        named = [(heading, total) for heading, total in totals
                 if heading and re.search(rf"\b{re.escape(heading)}\b", said, re.IGNORECASE)]
        if len(named) == 2:
            (one, first), (other, second) = named
            more, less = (named[0], named[1]) if first >= second else (named[1], named[0])
            said_of.append(f"{one} and {other} together come to {_money(first + second, cents)}, and {more[0]} is "
                           f"{_money(more[1] - less[1], cents)} more than {less[0]}")
            for column in sorted(tax_columns):
                of_two = [columns[column][0] for heading, _rows, columns, _last in tables
                          if column in columns and heading in (one, other)]
                if len(of_two) == 2:
                    said_of.append(f"the {column.lower()} of {one} and {other} together comes to {_money(sum(of_two), True)}")
    columns_added = {column for _heading, _rows, columns, _last in tables for column in columns}
    if len(columns_added) > 1:
        lasts = list(dict.fromkeys(last for _heading, _rows, _columns, last in tables))
        said_of.append(f"what a row came to is its \"{lasts[0]}\"" if len(lasts) == 1 else "")
    return SHEETS.format(what="; ".join(part for part in said_of if part))


def worked_out(said: str, found: list) -> str:
    """All that is worked out for `said` of `found`, a workbook's every passage: its sheets (`sheets`)
    and the rows it asks after (`of_rows`), with the share of all of it. Or ""."""
    tables = _tables(found)
    summary = sheets(said, found)
    of_each = {heading: columns[last][0] for heading, _rows, columns, last in tables}
    whole = sum(of_each.values()) if tables and summary != SEPARATE_CURRENCIES else None
    rows = _row_calculation(said, found, whole, of_each)
    if summary == SEPARATE_CURRENCIES and rows == SEPARATE_CURRENCIES:
        return summary
    return " ".join(part for part in (summary, rows) if part)
