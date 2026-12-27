#!/usr/bin/env python3
"""Writes the documents of this scenario: a small practice's folders, a folder for each client.

    python3 tools/simulate/clients/make_documents.py

What somebody who keeps the books and the paperwork of a few small firms drops on the device when he
drops his whole work folder. **Everything in them is made up**: the clients, the people, the firms,
the figures. It is the second directory the folder layers are measured by (the lead's task of 27
December, 15:33), of another shape than the car's (tools/simulate/car/), so it has

- **clients that say the same kinds of things**: each has an engagement letter (its matter number,
  its fee, when it began) and a `notes.txt` (who to speak to, how, and the deadline), so an answer
  about one client must not take another's;
- **identifiers that recur across documents and folders**: a matter number is in the engagement
  letter and the name of the matter's folder; an invoice names the matter number and nothing else of
  the client; the payments log names the invoice number and nothing else. What a client was invoiced,
  and whether he paid, is a chain of two or three documents tied by those numbers alone;
- **documents that refer to one another by name**: the landlord's email changes what the heads of
  terms say, and the grant's budget is to add up to what the application asks for, which it does not;
- **an old copy**: last year's engagement letter of one client, in `Archive`, with its old fee and
  its old matter number;
- **files of the same kinds at the top**: the practice's own insurance and rates in `Admin`.

The files are text, so every Python writes the same bytes.
"""

from pathlib import Path

HERE = Path(__file__).resolve().parent
DOCUMENTS = HERE / "documents"

TOP = "Clients"
HARROW, MOORGATE, OKONKWO = f"{TOP}/Harrow and Finch", f"{TOP}/Moorgate Bakery", f"{TOP}/Okonkwo Studio"
HARROW_LETTER, HARROW_NOTES = f"{HARROW}/engagement_letter.md", f"{HARROW}/notes.txt"
HEADS, LANDLORD = f"{HARROW}/Lease review M-2041/heads_of_terms.md", f"{HARROW}/Lease review M-2041/landlord_email.txt"
MOORGATE_LETTER, MOORGATE_NOTES = f"{MOORGATE}/engagement_letter.md", f"{MOORGATE}/notes.txt"
VAT, TAX_LETTER = f"{MOORGATE}/VAT M-2057/vat_return_q1.md", f"{MOORGATE}/VAT M-2057/tax_office_letter.txt"
OKONKWO_LETTER, OKONKWO_NOTES = f"{OKONKWO}/engagement_letter.md", f"{OKONKWO}/notes.txt"
APPLICATION, BUDGET = f"{OKONKWO}/Grant application M-2063/application_draft.md", f"{OKONKWO}/Grant application M-2063/budget.md"
INVOICES = f"{TOP}/Invoices 2026"
INV_1187, INV_1192, INV_1195, INV_1201, INV_1204 = (f"{INVOICES}/INV-{number}.txt" for number in (1187, 1192, 1195, 1201, 1204))
PAYMENTS = f"{INVOICES}/payments_2026.md"
INSURANCE, RATES = f"{TOP}/Admin/indemnity_insurance.txt", f"{TOP}/Admin/rates.md"
OLD_MOORGATE = f"{TOP}/Archive/Moorgate Bakery 2024/engagement_letter.md"

# The figures the questions are written from (make_questions.py), and the tests hold the documents to.
FACTS = {
    "matters": {"Harrow and Finch": "M-2041", "Moorgate Bakery": "M-2057", "Okonkwo Studio": "M-2063"},
    "fees": {"Harrow and Finch": "2,400", "Moorgate Bakery": "1,800", "Okonkwo Studio": "1,450"},
    "old_fee": "1,500", "old_matter": "M-1933",
    "contacts": {"Harrow and Finch": "Nadia Ferro", "Moorgate Bakery": "Sam Ruddock", "Okonkwo Studio": "Tilly Okonkwo"},
    "deadlines": {"Harrow and Finch": "30 June 2026", "Moorgate Bakery": "7 May 2026", "Okonkwo Studio": "15 May 2026"},
    "rent": "38,500", "rent_free": ("six months", "three months"), "break": "1 July 2031",
    "asks": "19,200", "budget": "18,400", "invoiced_harrow": "1,800", "outstanding_moorgate": "425",
    "unpaid": ("INV-1195", "INV-1204"), "indemnity_renews": "1 September 2026", "rate": "95",
}
M = FACTS["matters"]

FILES = {
    HARROW_LETTER: f"""# Engagement letter: Harrow and Finch

Harrow and Finch, architects, of 14 Quayside Row.
Matter: {M['Harrow and Finch']}, the review of the lease of their new studio.
Fixed fee: {FACTS['fees']['Harrow and Finch']}, invoiced in two parts. Work began on 12 January 2026.
""",
    HARROW_NOTES: f"""Harrow and Finch

Contact: {FACTS['contacts']['Harrow and Finch']}, the practice manager.
Prefers: email, never before ten.
Deadline: the lease to be signed by {FACTS['deadlines']['Harrow and Finch']}.
""",
    HEADS: f"""# Heads of terms: Unit 3, Tanner's Yard

Tenant: Harrow and Finch. Landlord: Brightwell Estates.
Term: ten years from 1 July 2026, with a tenant's break on {FACTS['break']}.
Rent: {FACTS['rent']} a year, reviewed every five years.
Rent-free period: {FACTS['rent_free'][0]} from the start of the term.
Deposit: three months' rent.
""",
    LANDLORD: f"""From: Brightwell Estates
Sent: 9 March 2026
Subject: Unit 3, Tanner's Yard

We have looked again at the heads of terms. We can agree everything in them but the rent-free
period, which we can offer at {FACTS['rent_free'][1]} and not {FACTS['rent_free'][0]}. The rent and the break stay as
the heads of terms have them.
""",
    MOORGATE_LETTER: f"""# Engagement letter: Moorgate Bakery

Moorgate Bakery, of 2 Mill Street.
Matter: {M['Moorgate Bakery']}, the bookkeeping and the quarterly VAT returns for 2026.
Fixed fee: {FACTS['fees']['Moorgate Bakery']} a year, invoiced quarterly. Work began on 6 January 2026.
This letter replaces the one of 2024.
""",
    MOORGATE_NOTES: f"""Moorgate Bakery

Contact: {FACTS['contacts']['Moorgate Bakery']}, who owns it.
Prefers: a phone call after the lunch rush, around three.
Deadline: the first quarter's VAT return by {FACTS['deadlines']['Moorgate Bakery']}.
""",
    VAT: f"""# VAT return, first quarter of 2026

For the quarter to 31 March 2026. Sales 41,260, purchases 17,940.
VAT on sales 6,877, VAT on purchases 2,990, so 3,887 is to be paid.
Due by {FACTS['deadlines']['Moorgate Bakery']}.
""",
    TAX_LETTER: """From the tax office, 2 April 2026

About the return for the quarter to 31 March 2026: before it is accepted, please send copies of the
purchase invoices for January, which do not match the bank statements.
""",
    OKONKWO_LETTER: f"""# Engagement letter: Okonkwo Studio

Okonkwo Studio, ceramics, of Unit 9, Kilnworks.
Matter: {M['Okonkwo Studio']}, writing the application for the Makers' Fund grant.
Fixed fee: {FACTS['fees']['Okonkwo Studio']}. Work began on 2 March 2026.
""",
    OKONKWO_NOTES: f"""Okonkwo Studio

Contact: {FACTS['contacts']['Okonkwo Studio']}, who runs the studio.
Prefers: text messages; she is at the wheel most mornings.
Deadline: the grant application by {FACTS['deadlines']['Okonkwo Studio']}.
""",
    APPLICATION: f"""# Makers' Fund application: Okonkwo Studio

1. The studio: one potter and two part-time assistants, selling to shops and at fairs.
2. The project: a second kiln, so that the studio can take larger orders.
3. What it will do: double what the studio can fire in a week.
4. The amount asked for: {FACTS['asks']}, as set out in the budget.
""",
    BUDGET: f"""# Budget for the grant application

The total must match section 4 of the application draft.

| Item | Cost |
|---|---|
| Kiln | 12,600 |
| Electrical work | 3,200 |
| Ventilation | 1,800 |
| Shelving and furniture | 800 |
| Total | {FACTS['budget']} |
""",
    INV_1187: f"""Invoice INV-1187, 3 February 2026

Matter {M['Harrow and Finch']}: lease review, first part of the fixed fee. Amount: 1,200.
""",
    INV_1192: f"""Invoice INV-1192, 31 March 2026

Matter {M['Moorgate Bakery']}: bookkeeping and VAT, first quarter. Amount: 450.
""",
    INV_1195: f"""Invoice INV-1195, 10 April 2026

Matter {M['Harrow and Finch']}: lease review, second part of the fixed fee. Amount: 600.
""",
    INV_1201: f"""Invoice INV-1201, 20 April 2026

Matter {M['Okonkwo Studio']}: grant application, the fixed fee. Amount: 1,450.
""",
    INV_1204: f"""Invoice INV-1204, 30 April 2026

Matter {M['Moorgate Bakery']}: extra work on the tax office's query. Amount: 425.
""",
    PAYMENTS: """# Payments received, 2026

| Invoice | Paid on | Amount |
|---|---|---|
| INV-1187 | 20 February 2026 | 1,200 |
| INV-1192 | 14 April 2026 | 450 |
| INV-1201 | 2 May 2026 | 1,450 |

Nothing else has been paid.
""",
    INSURANCE: f"""Professional indemnity insurance

Insurer: Calder Mutual. Cover: 250,000 for any one claim. Premium: 310 a year.
The policy renews on {FACTS['indemnity_renews']}.
""",
    RATES: f"""# Rates

Hourly rate: {FACTS['rate']}, for work outside a fixed fee.
Invoices are due thirty days after their date.
""",
    OLD_MOORGATE: f"""# Engagement letter: Moorgate Bakery

Moorgate Bakery, of 2 Mill Street.
Matter: {FACTS['old_matter']}, the bookkeeping for 2024.
Fixed fee: {FACTS['old_fee']} a year, invoiced quarterly. Work began on 8 January 2024.
""",
}


def write(folder: Path = DOCUMENTS) -> list:
    written = []
    for name, text in FILES.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        written.append(path)
    return written


if __name__ == "__main__":
    write()
