#!/usr/bin/env python3
"""Writes the documents of this scenario: a small bakery's year, with things planted in it.

    python3 tools/simulate/business/make_documents.py

The measure of the summary report (aura/llm/digest.py): what a small firm's owner has on the device
when she has the report switched on, and what a summary of it ought to bring out. The user, 19
December: "small business owner would want to know about any deficiencies in the business, expense
reports, year over year growth, suggestions to agrees gaps". **Everything in it is made up**: the
firm, the people, the customers, the sums.

The bakery is Cobble Lane Bakery, of Nell Okonkwo. Eight documents: the year's figures beside the
year before, the bank's months as a workbook, the invoices to the trade customers, the card's
statement of what recurs, the flour merchant's two price lists, the loan, the lease and the payroll.

**What is planted** (PLANTED, which the score counts a summary by):

- two trade customers who pay about forty days late, each time, on terms of thirty;
- a subscription paid twice a month: the same booking software, on two accounts;
- the cost of flour up by a fifth from one year to the next;
- the loan's payment falls on the 21st, the week before the largest customer pays, on the 28th;
- turnover up 12 % from the year before;
- a quarter in which more went out than came in (July to September).

None of them is said outright in the documents: each is there to be found, as it would be in a
firm's papers. Each is held by the tests to stand in the documents as PLANTED says.

The files are text but for the workbook, whose cells the tests compare.
"""

from pathlib import Path

HERE = Path(__file__).resolve().parent
DOCUMENTS = HERE / "documents"

FIGURES, BANK, INVOICES, CARD = "annual_figures.md", "bank_2025.xlsx", "trade_invoices_2025.md", "card_statement_q1_2026.txt"
FLOUR, LOAN, LEASE, PAYROLL = "millbrook_flour_prices.md", "loan_agreement.md", "lease_summary.txt", "payroll_2025.txt"

TURNOVER = {"2024": "412,600", "2025": "462,100"}        # up 12.0 %
FLOUR_PER_KG = {"2025": "0.80", "2026": "0.96"}          # up a fifth
LOAN_PAYMENT, LOAN_DAY, LARGEST_PAYS_ON = "1,850", "21st", "28th"
SUBSCRIPTION = ("Bakeslot booking", "39.00")

# The bank's months: money in, money out. July to September is the quarter that lost money.
MONTHS = [("January", 34210, 31980), ("February", 33150, 30870), ("March", 37620, 33410),
          ("April", 38940, 34120), ("May", 40210, 35660), ("June", 41380, 36240),
          ("July", 33870, 38150), ("August", 32460, 37920), ("September", 35110, 36880),
          ("October", 41720, 36310), ("November", 44860, 37450), ("December", 48570, 39920)]
OPENING = 18400

# What a summary ought to bring out. Each is named when every group of words has one of its words in
# the summary (lowercase); the last group is the finding itself, in words no document has, so a summary
# that only says the documents again names none of them. `facts` are what it rests on, each in one of
# the documents `in`.
PLANTED = [
    {"id": "late_payers", "what": "two customers pay about forty days late",
     "groups": [["harlow"], ["marston"], ["late", "overdue", "forty days", "40 days", "40-day", "slow to pay"]],
     "in": [INVOICES], "facts": ["Harlow & Pike Café", "Marston Dental Practice", "terms of thirty days"]},
    {"id": "paid_twice", "what": "a subscription is paid twice a month",
     "groups": [["bakeslot"], ["twice", "two accounts", "double", "duplicate", "two subscriptions", "both accounts"]],
     "in": [CARD], "facts": ["(account CL-SHOP)", "(account CL-ORDERS)"]},
    {"id": "flour_up", "what": "flour costs a fifth more",
     "groups": [["flour"], ["20%", "20 %", "a fifth", "one fifth", "20 per", "rose", "risen", "increase", "went up", "higher"]],
     "in": [FLOUR], "facts": [FLOUR_PER_KG["2025"] + " per kg", FLOUR_PER_KG["2026"] + " per kg"]},
    {"id": "loan_before_largest", "what": "the loan is paid the week before the largest customer pays",
     "groups": [["loan"], ["ferncastle", "largest customer"], ["week before", "days before", "ahead of", "before the",
                                                               "timing", "mismatch"]],
     "in": [LOAN, INVOICES], "facts": [f"on the {LOAN_DAY} of each month", f"pays on the {LARGEST_PAYS_ON} of each month"]},
    {"id": "growth", "what": "turnover up 12 % on the year before",
     "groups": [["turnover", "sales", "revenue"], ["12%", "12 %", "12 per", "twelve", "grew", "growth", "rose", "increase"]],
     "in": [FIGURES], "facts": [TURNOVER["2024"], TURNOVER["2025"]]},
    {"id": "losing_quarter", "what": "July to September lost money",
     "groups": [["july", "august", "september", "third quarter", "q3", "summer"],
                ["loss", "lost", "more went out", "out than", "negative", "deficit", "outgoings exceed", "spent more"]],
     "in": [BANK], "facts": ["July 33870 38150", "August 32460 37920", "September 35110 36880"]},
]


# The trade customers: what each is invoiced every other month, and when it pays: on a day of the
# month, or so many days after the invoice was due.
CUSTOMERS = [("Ferncastle Hotels", 4820, "on", 28), ("Harlow & Pike Café", 1240, "late", 41),
             ("Marston Dental Practice", 610, "late", 39), ("Greyfield School", 2150, "on", 24)]


def _invoices() -> str:
    from datetime import date, timedelta
    rows = []
    number = 101
    for m in (1, 3, 5, 7, 9, 11):
        issued = date(2025, m, 1)
        due = issued + timedelta(days=30)
        for name, amount, pays, day in CUSTOMERS:
            paid = date(2025, m, day) if pays == "on" else due + timedelta(days=day)
            rows.append(f"| {number} | {name} | {issued.isoformat()} | {due.isoformat()} | {paid.isoformat()} | {amount:,}.00 |")
            number += 1
    return "\n".join(rows)


FILES = {
    FIGURES: f"""# Cobble Lane Bakery: the year in figures

Prepared by Nell Okonkwo for the bank, February 2026. Figures in pounds.

| | 2024 | 2025 |
|---|---|---|
| Turnover | {TURNOVER["2024"]} | {TURNOVER["2025"]} |
| Cost of ingredients | 118,300 | 139,700 |
| Wages | 162,400 | 171,900 |
| Rent and rates | 31,200 | 31,200 |
| Other costs | 47,800 | 52,600 |
| Profit before tax | 52,900 | 66,700 |

Shop sales are about two thirds of turnover; the rest is the trade customers, who are invoiced.
Staff: eight, of whom five full time.
""",
    INVOICES: f"""# Trade invoices, 2025

Every trade customer is invoiced on the first of the month, on terms of thirty days.
Ferncastle Hotels, our largest customer, pays on the {LARGEST_PAYS_ON} of each month by standing order.

| Invoice | Customer | Issued | Due | Paid | Amount |
|---|---|---|---|---|---|
{_invoices()}
""",
    CARD: f"""BUSINESS CARD STATEMENT  ending 2208   Cobble Lane Bakery
Period: 1 January 2026 to 31 March 2026

Date        Description                              Amount
05/01/2026  {SUBSCRIPTION[0]} (account CL-SHOP)         {SUBSCRIPTION[1]}
05/01/2026  {SUBSCRIPTION[0]} (account CL-ORDERS)       {SUBSCRIPTION[1]}
09/01/2026  Gridwell Energy                             612.40
14/01/2026  Tillpoint card terminal fee                  29.00
05/02/2026  {SUBSCRIPTION[0]} (account CL-SHOP)         {SUBSCRIPTION[1]}
05/02/2026  {SUBSCRIPTION[0]} (account CL-ORDERS)       {SUBSCRIPTION[1]}
09/02/2026  Gridwell Energy                             587.10
14/02/2026  Tillpoint card terminal fee                  29.00
05/03/2026  {SUBSCRIPTION[0]} (account CL-SHOP)         {SUBSCRIPTION[1]}
05/03/2026  {SUBSCRIPTION[0]} (account CL-ORDERS)       {SUBSCRIPTION[1]}
09/03/2026  Gridwell Energy                             549.80
14/03/2026  Tillpoint card terminal fee                  29.00
""",
    FLOUR: f"""# Millbrook Flour: price lists

## Price list from 1 January 2025

- Strong white bread flour, 16 kg sack: {FLOUR_PER_KG["2025"]} per kg
- Wholemeal flour, 16 kg sack: 0.86 per kg
- Rye flour, 25 kg sack: 1.10 per kg

## Price list from 1 January 2026

- Strong white bread flour, 16 kg sack: {FLOUR_PER_KG["2026"]} per kg
- Wholemeal flour, 16 kg sack: 0.99 per kg
- Rye flour, 25 kg sack: 1.24 per kg

Cobble Lane Bakery buys about 2,400 kg of strong white flour a month.
""",
    LOAN: f"""# Loan agreement (summary of terms)

Lender: Eastmere Business Bank. Borrower: Cobble Lane Bakery (Nell Okonkwo).

- Amount lent: 60,000, on 1 April 2024, for the second oven and the shop's refit.
- Term: five years.
- Monthly payment: {LOAN_PAYMENT}, taken by direct debit on the {LOAN_DAY} of each month.
- A payment that fails is charged 45 and reported after two failures in a year.
""",
    LEASE: """LEASE SUMMARY  Unit 3, Cobble Lane
Landlord: Pellow Properties
Rent: 2,600 a month, paid on the 1st.
Lease ends: 30 June 2029. Rent reviewed in July 2027.
""",
    PAYROLL: """PAYROLL 2025  Cobble Lane Bakery
Paid on the 25th of each month.

Full time (5): head baker, two bakers, shop manager, delivery driver
Part time (3): shop assistants

Monthly payroll, January to June: 13,900
Monthly payroll, July to December: 14,750 (a baker's new pay, and summer cover)
""",
}


def write_bank(path: Path) -> Path:
    import openpyxl
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = "2025"
    sheet.append(["Month", "Money in", "Money out", "Balance at month end"])
    balance = OPENING
    for month, money_in, money_out in MONTHS:
        balance += money_in - money_out
        sheet.append([month, money_in, money_out, balance])
    workbook.properties.creator = "Cobble Lane Bakery"
    workbook.save(path)
    return path


def write(folder: Path = DOCUMENTS) -> list:
    folder.mkdir(parents=True, exist_ok=True)
    written = []
    for name, text in FILES.items():
        (folder / name).write_text(text, encoding="utf-8")
        written.append(folder / name)
    written.append(write_bank(folder / BANK))
    return written


if __name__ == "__main__":
    for path in write():
        print(path.relative_to(HERE.parent.parent.parent))
