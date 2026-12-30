"""
The sum of a workbook's totals is worked out by the code (aura/llm/sums.py).

On the Orin NX on 14 December she was asked to summarize the user's expenses
and said 9,744 dollars where the three sheets come to 13,814.72; with every
sheet before it and told not to add up, the 4B said "$3,338.41" and
"$3,938.41" for 1154.91, 852.15 and 2731. So the model is given the sum.
Only what the rows themselves show to be a total is added.
"""

import importlib
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture
def sums(monkeypatch):
    monkeypatch.syspath_prepend(str(REPO / "aura"))
    monkeypatch.delitem(sys.modules, "llm.sums", raising=False)
    return importlib.import_module("llm.sums")


def under(heading, text, paragraph=1):
    return SimpleNamespace(heading=heading, text=text, parts=((0, None, paragraph, 0),))


MARCH = ("Item: Clay; Qty: 10; Subtotal (excl. tax): 139; Tax: 11.47; Total: 150.47\n"
         "Item: Glaze; Qty: 2; Subtotal (excl. tax): 71.80; Tax: 5.92; Total: 77.72\n"
         "Item: GRAND TOTAL; Subtotal (excl. tax): 210.80; Tax: 17.39; Total: 228.19")
APRIL = ("Item: Slab roller; Qty: 1; Total: 665.74\nItem: Wheel; Qty: 2; Total: 84.44\nItem: GRAND TOTAL; Total: 750.18")
MAY = ("Invoice number: 207-4481093-6625714; Cost: 184\nInvoice number: 88140277; Cost: 412\nInvoice number: Studio rent; "
       "Cost: 300\nCost: 896")


def test_a_headings_total_is_its_last_row_when_that_is_the_sum_of_the_rows_above(sums):
    found = [under("March", MARCH, 1), under("April", APRIL, 5), under("May-June", MAY, 9)]
    assert sums.totals(found) == [("March", "228.19", 228.19), ("April", "750.18", 750.18), ("May-June", "896", 896.0)]


def test_the_model_is_told_the_sum_of_them_and_what_was_added(sums):
    found = [under("March", MARCH, 1), under("April", APRIL, 5), under("May-June", MAY, 9)]
    assert sums.line(found) == ("[Worked out for you: the totals of March (228.19), April (750.18) and May-June (896) "
                                "add up to 1874.37.]")


def test_they_are_added_in_the_documents_order_however_they_were_found(sums):
    found = [under("May-June", MAY, 9), under("March", MARCH, 1), under("April", APRIL, 5)]
    assert [heading for heading, _written, _total in sums.totals(found)] == ["March", "April", "May-June"]


def test_a_sheet_that_is_in_two_passages_is_one_table(sums):
    first, second = MARCH.split("\n", 1)
    found = [under("March", first, 1), under("March", second, 2), under("April", APRIL, 5)]
    assert sums.totals(found) == [("March", "228.19", 228.19), ("April", "750.18", 750.18)]


def test_column_positions_are_not_prices_or_proof_of_a_financial_total(sums):
    unknown = under("Codes", "Column A: Blue valve; Column B: 20\nColumn A: Red valve; Column B: 30\n"
                             "Column A: Cable; Column B: 50")
    assert sums.totals([unknown]) == []
    assert sums.worked_out("How much did the valves cost?", [unknown]) == ""
    assert sums.totals([unknown, under("April", APRIL)]) == [("April", "750.18", 750.18)]


def test_nothing_is_a_total_by_its_name(sums):
    """A last row called "GRAND TOTAL" that is not the sum of the rows above it is not added: a sheet of
    which a part is missing, or a row that is something else."""
    wrong = APRIL.replace("750.18", "900")
    assert sums.totals([under("April", wrong)]) == []
    assert sums.line([under("March", MARCH, 1), under("April", wrong, 5)]) == "", "one total: nothing to add"


def test_whole_numbers_add_up_to_a_whole_number_and_thousands_are_read(sums):
    one = "Invoice number: 1; Cost: 1,200\nInvoice number: 2; Cost: 300\nCost: 1,500"
    two = "Invoice number: 3; Cost: $40\nInvoice number: 4; Cost: $60\nCost: $100"
    assert sums.line([under("One", one, 1), under("Two", two, 5)]) == \
        "[Worked out for you: the totals of One (1,500) and Two ($100) add up to 1600.]"


@pytest.mark.parametrize("first,second", [
    ("€{}", "£{}"), ("{} EUR", "{} GBP"), ("${}", "€{}"), ("{} CAD", "{} USD"),
])
def test_unlike_currencies_are_not_added_averaged_or_ranked(sums, first, second):
    def sheet(heading, item, unit):
        return under(heading, f"Item: {item}; Total: {unit.format(18)}\nItem: Bag; Total: {unit.format(12)}\n"
                     f"Total: {unit.format(30)}")

    found = [sheet("Winter", "Boots", first), sheet("Summer", "Shoes", second)]
    assert sums.line(found) == ""
    assert sums.sheets("What was the average per period?", found) == sums.SEPARATE_CURRENCIES
    assert sums.worked_out("How much did the boots and shoes cost?", found) == sums.SEPARATE_CURRENCIES
    assert sums.of_rows("How much did the bags cost?", found) == ""
    assert sums.worked_out("When did I buy my shoes?", found) == ""


def test_units_on_columns_and_currency_cells_count_but_not_item_names(sums):
    rows = [under("North", "Item: Brush; Cost (EUR): 2\nItem: Ink; Cost (EUR): 3\nCost (EUR): 5"),
            under("South", "Item: Brush; Cost: 8; Currency: GBP\nItem: Ink; Cost: 3; Currency: GBP\nCost: 11")]
    assert sums.worked_out("What's the total cost?", rows) == sums.SEPARATE_CURRENCIES
    same = [rows[0], under("South", "Item: GBP handbook; Cost: €8\nItem: Ink; Cost: €3\nCost: €11")]
    assert "together they come to 16" in sums.worked_out("What's the total cost?", same)


def test_a_table_without_a_total_cannot_lend_units_across_named_rows(sums):
    mixed = [under("Trip", "Item: Cab; Total: £8\nItem: Cab; Total: €10\nItem: Bus; Total: €2")]
    assert sums.of_rows("How much did I pay for cabs?", mixed) == ""
    assert sums.worked_out("How much did I pay for cabs?", mixed) == sums.SEPARATE_CURRENCIES


def test_mixed_prices_do_not_prevent_counting_units(sums):
    rows = [under("Orders", "Item: Cab; Qty: 2; Total: £8\nItem: Cab; Qty: 3; Total: €10\n"
                  "Item: Bus; Qty: 1; Total: €2")]
    assert "5 in all" in sums.worked_out("How many cabs in total?", rows)


def test_a_total_may_be_off_by_what_rounding_each_number_lost(sums):
    rows = "\n".join(f"Item: {number}; Total: 0.33" for number in range(3))
    assert sums.totals([under("Thirds", rows + "\nItem: all; Total: 1.00")]) == [("Thirds", "1.00", 1.0)]
    assert sums.totals([under("Thirds", rows + "\nItem: all; Total: 1.05")]) == []


@pytest.mark.parametrize("text", [
    "The plumber is Dev Okafor, 555 0177.\nThe electrician is Mara Lind, 555 0142.",
    "Date: 2026-03-01; Order: 207-4481093\nDate: 2026-03-02; Order: 207-9025517\nDate: 2026-03-03; Order: 414-9506610",
    "Item: Clay; Total: 150.47\nItem: GRAND TOTAL; Total: 150.47",          # one row above: nothing was added
    "",
])
def test_what_is_no_table_with_a_total_has_none(sums, text):
    assert sums.totals([under("Notes", text), under("More", text, 4)]) == []
    assert sums.line([under("Notes", text), under("More", text, 4)]) == ""


def test_nothing_found_is_nothing(sums):
    assert sums.totals([]) == [] and sums.line([]) == ""


ORDERS = ("Item: Acme Kestrel Board 16GB; Qty: 4; Total: 4884.2\n"
          "Item: Cable set; Qty: 2; Total: 31.5\n"
          "Item: Brand Kestrel Dev Kit 64GB; Qty: 1; Total: 2163.92\n"
          "Item: Waveline Kestrel Kit; Qty: 1; Total: 1199.4\n"
          "Item: Power supply; Qty: 1; Total: 40\n"
          "Qty: 9; Total: 8319.02")


def test_the_rows_it_asks_how_much_of_are_named_and_added_up(sums):
    """The Orin NX, 21 December: "How much did the Jetson boards cost?" was answered with the sum of
    three rows and the names of two."""
    said = sums.of_rows("How much did the Kestrel boards cost?", [under("Orders", ORDERS)])
    assert said == ('[Worked out for you: the 3 rows that have "kestrel" are Acme Kestrel Board 16GB (Orders, 4884.2), '
                    'Brand Kestrel Dev Kit 64GB (Orders, 2163.92) and Waveline Kestrel Kit (Orders, 1199.4), and they add up to 8247.52.]')


def test_they_are_added_up_from_every_sheet(sums):
    """The board's three were on two sheets, and the first sheet's two were all that were added."""
    august = under("August", "Item: Brand Kestrel Dev Kit; Total: 2163.92\nItem: Cable set; Total: 31.5\n"
                             "Item: Waveline Kestrel Kit; Total: 1199.4\nTotal: 3394.82", 1)
    september = under("September", "Item: Acme Kestrel Board; Total: 4884.2\nItem: Power supply; Total: 40\nTotal: 4924.2", 5)
    said = sums.of_rows("How much did the Kestrel boards cost?", [september, august])
    assert said == ('[Worked out for you: the 3 rows that have "kestrel" are Brand Kestrel Dev Kit (August, 2163.92), '
                    'Waveline Kestrel Kit (August, 1199.4) and Acme Kestrel Board (September, 4884.2), and they add up to 8247.52.]')


@pytest.mark.parametrize("asked", ["Who sold the Kestrel boards?",                 # not how much
                                   "How much did the power supply cost?",          # one row: it is written
                                   "How much did I spend on everything?",          # no word picks rows out
                                   "How much did the Falcon boards cost?"])        # no row has it
def test_nothing_is_added_up_that_is_not_asked_or_is_one_row(sums, asked):
    assert sums.of_rows(asked, [under("Orders", ORDERS)]) == ""


WITH_TAX_MARCH = ("Item: Clay; Qty: 10; Subtotal (excl. tax): 139; Tax: 11.47; Total: 150.47\n"
                  "Item: Glaze; Qty: 2; Subtotal (excl. tax): 71.80; Tax: 5.92; Total: 77.72\n"
                  "Item: GRAND TOTAL; Subtotal (excl. tax): 210.80; Tax: 17.39; Total: 228.19")
WITH_TAX_APRIL = ("Item: Slab roller; Qty: 1; Subtotal (excl. tax): 615; Tax: 50.74; Total: 665.74\n"
                  "Item: Glaze wheel; Qty: 2; Subtotal (excl. tax): 78; Tax: 6.44; Total: 84.44\n"
                  "Item: GRAND TOTAL; Subtotal (excl. tax): 693; Tax: 57.18; Total: 750.18")


def workbook():
    return [under("March", WITH_TAX_MARCH, 1), under("April", WITH_TAX_APRIL, 5)]


def test_what_asks_of_the_sheets_is_told_each_sheet_their_sum_average_most_and_least(sums):
    """The Mac with the Orin NX's index, 22 December: "How much did I spend in all three periods?", "What
    was the average per period?" and "What's the most I spent in one period?" were answered that it was
    not found, and six prices with what a row came to before tax."""
    said = sums.sheets("What was the average per period?", workbook())
    assert said.startswith("[Worked out for you: of all the workbook, of each sheet, March: 2 rows, 228.19 (tax 17.39); "
                           "April: 2 rows, 750.18 (tax 57.18); together they come to 978.37, 489.18 a sheet on average; "
                           "the most is April (750.18), the least March (228.19); their tax comes to 74.57")
    assert said.endswith('what a row came to is its "Total".]')


def test_two_sheets_it_names_are_added_and_set_against_each_other(sums):
    said = sums.sheets("How much more was April than March?", workbook())
    assert "March and April together come to 978.37, and April is 521.99 more than March" in said


def test_what_one_of_a_row_cost_is_worked_out_when_it_is_asked_for(sums):
    assert sums.of_rows("What did each clay cost?", workbook()) == \
        "[Worked out for you: Clay (March, 150.47, 10 of them at 15.05 each).]"


def test_the_share_of_the_rows_it_asks_after_is_worked_out_of_all_of_it(sums):
    said = sums.worked_out("What percentage of my spending was glaze?", workbook())
    assert ('the 2 rows that have "glaze" are Glaze (March, 77.72) and Glaze wheel (April, 84.44), and they add up '
            "to 162.16, which is 16.6 percent of all of it (978.37)" in said)


def test_three_letters_pick_out_rows(sums):
    """"How much did I spend on SSDs?" picked out nothing: four letters were the least."""
    rows = under("August", "Item: Samsung SSD 1TB; Total: 81.18\nItem: Samsung SSD 2TB; Total: 243.54\n"
                           "Item: Cable; Total: 10\nItem: GRAND TOTAL; Total: 334.72")
    assert "and they add up to 324.72" in sums.of_rows("How much did I spend on SSDs?", [rows])


@pytest.mark.parametrize("asked", ["Who sold the clay?", "What is the slab roller for?"])
def test_nothing_is_worked_out_for_what_asks_no_figure(sums, asked):
    assert sums.worked_out(asked, workbook()) == ""


def test_each_thing_it_names_apart_is_picked_out_by_its_own_words(sums):
    """The Mac with the Orin NX's index, 22 December: two boards named apart, both with a word that a third
    row has too, were added up as all three of those rows, and she added the two up wrongly herself."""
    said = sums.of_rows("How much did the clay and the glaze wheel cost together?", workbook())
    assert said == ('[Worked out for you: the 2 rows that have "clay glaze wheel" are Clay (March, 150.47) and '
                    "Glaze wheel (April, 84.44), and they add up to 234.91.]")


def test_the_name_of_a_column_picks_out_no_row_and_a_total_is_no_row(sums):
    """"tax" is in every row as its column's name, and was taken for a word of each, the grand total's too."""
    assert sums.of_rows("How much tax did I pay?", workbook()) == ""
    assert "GRAND TOTAL" not in sums.worked_out("How much did the clay and the glaze cost?", workbook())


def test_a_tax_column_the_last_row_does_not_add_up_is_added_up_of_the_rows(sums):
    """The September sheet's last row has its total and no tax: the tax asked of it was a sum of her own."""
    sheet = under("September", "Item: Board; Qty: 4; Tax: 372.24; Total: 4884.2\nItem: Adapter; Qty: 1; Tax: 2.37; "
                               "Total: 31.12\nItem: GRAND TOTAL; Total: 4915.32", 9)
    said = sums.sheets("What's the total tax for March and September?", workbook()[:1] + [sheet])
    assert "September: 2 rows, 4915.32 (tax 374.61)" in said
    assert "the tax of March and September together comes to 392.00" in said


def test_of_a_sheet_it_names_only_its_rows_and_its_share(sums):
    """"How much did the Jetson boards cost in August?" was given the boards of every sheet, and "What
    fraction of September was the Yahboom boards?" nothing, one row being no sum."""
    of_each = {"March": 228.19, "April": 750.18}
    assert "Glaze (March" not in sums.of_rows("How much did the glaze and the clay cost in April?", workbook(), 978.37, of_each)
    assert sums.of_rows("What fraction of April was the glaze wheel?", workbook(), 978.37, of_each) == \
        "[Worked out for you: Glaze wheel (April, 84.44), which is 11.3 percent of all of April (750.18).]"


def test_all_but_what_it_leaves_out(sums):
    assert sums.worked_out("How much was everything except the glaze wheel?", workbook()).endswith(
        "[Worked out for you: all of it but Glaze wheel (84.44) comes to 893.93.]")


def test_what_came_with_a_thing_does_not_pick_its_row(sums):
    """The Mac with the Orin NX's index, 24 December: "How much did I spend on cables?" was given a
    microphone sold with a cable among the cables, and said the sum it was given."""
    rows = under("August", "Item: Mic Array + Micro USB Cable; Total: 134.97\nItem: DC Power Cable 2pcs; Total: 9.2\n"
                           "Item: HDMI Cable; Total: 16.23\nItem: GRAND TOTAL; Total: 160.40")
    assert sums.of_rows("How much did I spend on cables?", [rows]) == (
        '[Worked out for you: the 2 rows that have "cable" are DC Power Cable 2pcs (August, 9.2) and '
        'HDMI Cable (August, 16.23), and they add up to 25.43.]')


def test_how_many_is_counted_of_the_quantity_and_a_short_name_in_capitals_picks_rows(sums):
    """"How many Orin NX boards did I buy in total?" was given what every Orin cost, "NX" being too short."""
    rows = under("Orders", "Item: Acme Kestrel NX 16GB; Qty: 4; Total: 4884.2\nItem: Brand Kestrel AGX Kit; Qty: 1; "
                           "Total: 2163.92\nItem: Waveline Kestrel NX Kit; Qty: 1; Total: 1199.4\nQty: 6; Total: 8247.52")
    assert sums.of_rows("How many Kestrel NX boards did I buy in total?", [rows]) == (
        '[Worked out for you: the 2 rows that have "kestrel nx" are Acme Kestrel NX 16GB (Orders, 4) and '
        'Waveline Kestrel NX Kit (Orders, 1), and they are 5 in all.]')


def test_the_rows_under_an_amount_are_added_up(sums):
    said = sums.of_rows("How much on things under 100 dollars in April?", workbook())
    assert said == "[Worked out for you: of all the rows of April only Glaze wheel (84.44) came to less than 100.]"
    assert "Clay" in sums.of_rows("How much did I spend on things over 100?", workbook())
