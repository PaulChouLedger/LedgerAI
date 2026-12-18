#!/usr/bin/env python3
"""Writes the documents of this scenario: seven short files about two firms and the people round them.

    python3 tools/simulate/things/make_documents.py

What a small firm's owner has on the device, and what she is then asked: for one thing in a document,
for a thing as a whole, by a date, and for two things side by side. **Everything in them is made up**:
the firms, the people, the places, the sums.

The owner is Hester Lindqvist of a joinery, Tidewater Joinery, and she is thinking of buying a bicycle
workshop, Brackenfield Cycles, whose owner has sent her its papers. So the device has

- **two firms with two documents each**: the joinery's own account of itself and one of its invoices;
  the bicycle workshop's account of itself and the lease of its workshop. Each firm's account says how
  many people work there, what it turned over, where it is and what it pays for its workshop: the same
  things in two places, of two firms, which is what "compare" asks for and what an answer about one of
  them must not take from the other;
- **one person named three ways in three documents**: the joinery's account calls its accountant
  "Margaret Oyelaran", her letter of engagement is signed "M. Oyelaran FCA", and her mail is from
  "Maggie". What she charges is in the letter and what she is waiting for is in the mail, and neither
  has the name the other has;
- **one document about both firms**: the agreement by which the one makes boxes for the other's
  cargo bikes;
- **dates that are not said outright**: the invoice writes its dates as 03/04/2026 and 03/05/2026, and
  only its other dates (27/03/2026, 14/02/2026) say that the day comes first; the mail is dated Monday
  9 March 2026 and says "by Friday of next week" and "three weeks from today".

The files are text, so every Python writes the same bytes.
"""

from pathlib import Path

HERE = Path(__file__).resolve().parent
DOCUMENTS = HERE / "documents"

ME = "Hester Lindqvist"
PROFILE, INVOICE = "tidewater_joinery_profile.md", "tidewater_invoice_2026-031.txt"
OVERVIEW, LEASE = "brackenfield_cycles_overview.md", "brackenfield_workshop_lease.md"
LETTER, MAIL = "engagement_letter_2026.txt", "mail_bank_statements.txt"
AGREEMENT = "cargo_box_agreement.md"

# What is said in two places of two firms, and of one person under three names: the questions are
# written from these (make_questions.py), and the tests hold the documents to them.
FIRMS = {
    "Tidewater Joinery": {"founded": 2014, "people": ("Seven", 7), "turnover": "612,400", "the_year_before": "548,900",
                          "profit": "71,900", "rent": "2,100", "lease_ends": "31 March 2031", "landlord": "Saltby Harbour Trust"},
    "Brackenfield Cycles": {"founded": 2019, "people": ("Four", 4), "turnover": "388,200", "the_year_before": "341,700",
                            "profit": "29,400", "rent": "1,450", "lease_ends": "31 August 2028", "landlord": "Corvane Estates"},
}
ACCOUNTANT = {PROFILE: "Margaret Oyelaran", LETTER: "M. Oyelaran FCA", MAIL: "Maggie"}
FEE, AN_HOUR = "2,400", "95"
BOX, BIKE, BOXES = "340", "2,950", "twenty"

_OURS, _THEIRS = FIRMS["Tidewater Joinery"], FIRMS["Brackenfield Cycles"]

FILES = {
    PROFILE: f"""# Tidewater Joinery: the firm in brief

Written by Hester Lindqvist in January 2026, for the bank and for anybody who asks what we are.

## Who we are

Tidewater Joinery was founded in {_OURS["founded"]} by Hester Lindqvist and Ravi Anand, who had worked side by side at a boatyard for nine years. Hester runs the workshop and draws every job. Ravi runs the fitting, the ordering and the books.

## What we make

Fitted kitchens are about two thirds of the work and staircases most of the rest. Now and then there is a shop counter, a run of sash windows or a boat's interior. Everything is made in the workshop from solid timber and birch plywood and fitted by our own people. We do not sell flat-pack and we do not fit other makers' kitchens.

## The people

{_OURS["people"][0]} people work at the firm: the two founders, three joiners, an apprentice in her second year, and Odile Brandt, who keeps the office three days a week.

## The workshop

The workshop is Unit 4, Fish Quay, Saltby. It is rented from the {_OURS["landlord"]} at {_OURS["rent"]} a month, on a lease that runs to {_OURS["lease_ends"]}. The spray booth and the extraction are ours and would move with us.

## The money

Turnover in 2025 was {_OURS["turnover"]}, up from {_OURS["the_year_before"]} in 2024. Profit before tax was {_OURS["profit"]}. The order book at the turn of the year held fourteen weeks of work. The firm has no borrowing but the van's finance, which ends in November 2026.

## Who advises us

Our accountant is {ACCOUNTANT[PROFILE]} of Oyelaran & Reed in Saltby, who has done the accounts since 2017. The bank is Northgate Mutual.

## What we plan for 2026

A CNC router, at about 48,000, to be bought in the autumn so that cabinet sides are cut overnight. A second apprentice from September. And a decision, by the summer, on whether to buy Brackenfield Cycles, whose owner wants to sell and with whom we already make cargo boxes.
""",
    INVOICE: """TIDEWATER JOINERY
Unit 4, Fish Quay, Saltby

INVOICE 2026-031

Invoice date:   03/04/2026
Payment due:    03/05/2026

To: Mr and Mrs Pemberton, 12 Larch Rise, Saltby

Oak staircase with a winder at the foot, made and fitted.
Survey 14/02/2026. Fitted 27/03/2026 to 30/03/2026.

Staircase, European oak, as drawing TJ-2291      6,200.00
Balustrade and handrail                          1,150.00
Fitting, two joiners, three days                   900.00
Subtotal                                         8,250.00
Tax at 20%                                       1,650.00
Total                                            9,900.00

Deposit received 20/01/2026                      2,500.00
Balance to pay                                   7,400.00

Payment by bank transfer to Tidewater Joinery, Northgate Mutual. Please give the invoice number.
The staircase is guaranteed for ten years from the day it was fitted.
""",
    OVERVIEW: f"""# Brackenfield Cycles: an overview for Hester

Tobias Wren, February 2026. You asked for the business on two pages; here it is.

## The business

Brackenfield Cycles was founded in {_THEIRS["founded"]} by Tobias Wren. It builds and sells cargo bikes and repairs bicycles of every kind, from a workshop with a small shop at the front on Mill Lane in Brackenfield. The cargo bike is our own long-john frame, welded for us in batches of thirty and built up here.

## The people

{_THEIRS["people"][0]} people work here: Tobias, two mechanics, Ines Calloway and Piotr Hale, and a Saturday assistant. Ines has built every cargo bike we have sold since 2022 and would stay on under a new owner. Piotr has said the same.

## The figures

Turnover in 2025 was {_THEIRS["turnover"]}; in 2024 it was {_THEIRS["the_year_before"]}. Profit before tax in 2025 was {_THEIRS["profit"]}. About three fifths of the turnover is cargo bikes and the rest is repairs and parts. We sold 71 cargo bikes in 2025.

## The workshop

The workshop is leased from {_THEIRS["landlord"]}. The lease is sent with this overview; it can pass to a buyer of the business.

## Why I am selling, and for what

My partner has taken a post abroad from 2027 and I am going with her. I am asking 165,000 for the business with its stock, its jigs and the drawings of the frame. I would stay for six months to hand over.
""",
    LEASE: f"""# Lease of the workshop at 9 Mill Lane, Brackenfield

Between {_THEIRS["landlord"]} Ltd, the landlord, and Tobias Wren trading as Brackenfield Cycles, the tenant.

## 1. Term

Five years from 1 September 2023, ending on {_THEIRS["lease_ends"]}.

## 2. Rent

{_THEIRS["rent"]} a month, payable on the first of each month. The rent is reviewed on 1 September 2026, and a rise at the review is capped at four per cent.

## 3. Deposit

4,350, which is three months' rent, held by the landlord and returned within a month of the lease's end, less the cost of any repair the tenant owes.

## 4. Break

Either party may end the lease on or after 1 September 2026 by six months' notice in writing.

## 5. Use

A workshop and shop for bicycles. No spraying of vehicles, and no work outside between eight in the evening and seven in the morning.

## 6. Repairs

The tenant keeps the inside in repair. The landlord keeps the roof, the walls and the yard.

## 7. Assignment

The tenant may assign the lease to a buyer of the business with the landlord's consent in writing, which is not to be unreasonably withheld.

Signed on 14 August 2023.
""",
    LETTER: f"""Oyelaran & Reed, Chartered Accountants
22 Custom House Street, Saltby

5 January 2026

Dear Hester and Ravi,

Our engagement for 2026

Thank you for asking us to act for the joinery again. This letter says what we will do this year and what it costs.

We will prepare the accounts for the year to 31 December 2025 and the company's tax return, and file both. Our fee for the annual accounts and the return is {FEE}, payable in two halves, in April and in October. Help with the bookkeeping, and any other work you ask of us, is charged at {AN_HOUR} an hour, and we will tell you before any such work passes ten hours.

We will need the year's records by the end of February: the bank statements, the sales and purchase ledgers, the payroll summaries and the stock count.

If you go ahead with the purchase you spoke of, looking through the seller's books is other work, and we would quote for it apart.

Yours sincerely,

{ACCOUNTANT[LETTER]}
Partner
""",
    MAIL: f"""From: {ACCOUNTANT[MAIL]} <maggie@oyelaran-reed.example>
To: Hester Lindqvist
Date: Monday 9 March 2026, 08:42
Subject: Bank statements and the return

Hi Hester,

Two things before I lose the week.

I still have no December bank statements for the Northgate account. Could you get them to me by Friday of next week? Without them I cannot close the year.

And the return has to be filed three weeks from today. That is the last day, and I need the accounts signed by both of you two days before it.

I am away the week after Easter, so if anything about the bicycle people's books is to be looked at, send it before then.

Thanks,
{ACCOUNTANT[MAIL]}
""",
    AGREEMENT: f"""# Agreement on the cargo boxes

Between Tidewater Joinery and Brackenfield Cycles, made on 16 March 2026.

## 1. What each firm does

Tidewater Joinery makes cargo boxes of ash and birch plywood to Brackenfield's drawing CB-3. Brackenfield Cycles fits them to its long-john cargo bike and sells the bike.

## 2. The price

Brackenfield Cycles pays Tidewater Joinery {BOX} for each box. The bike with the box is sold at {BIKE}.

## 3. The first batch

{BOXES.capitalize()} boxes, delivered to Mill Lane by 30 June 2026.

## 4. Payment

Brackenfield Cycles pays for each batch within thirty days of its delivery.

## 5. Faults

A box that splits or comes apart within two years is replaced by Tidewater Joinery at its own cost. Damage by a fall or a collision is not a fault.

## 6. Ending it

Either firm may end the agreement by three months' notice. It is looked at again in January 2027, whoever then owns either firm.

Signed: Hester Lindqvist for Tidewater Joinery, Tobias Wren for Brackenfield Cycles.
""",
}


def write(folder: Path = DOCUMENTS) -> list:
    folder.mkdir(parents=True, exist_ok=True)
    written = []
    for name, text in FILES.items():
        (folder / name).write_text(text, encoding="utf-8")
        written.append(folder / name)
    return written


if __name__ == "__main__":
    for path in write():
        print(path.relative_to(HERE.parent.parent.parent))
