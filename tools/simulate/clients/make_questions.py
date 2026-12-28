#!/usr/bin/env python3
"""Writes questions.json beside itself: what is asked of a small practice's client folders.

    python3 tools/simulate/clients/make_questions.py
    .venv-sim/bin/python tools/simulate/ask.py tools/simulate/clients

The scenario's documents are a folder for each of three clients, their invoices and the practice's
own papers (make_documents.py beside this writes them, and everything in them is made up). Each
question says how it asks (`"asks"`, which the app does not read: it is for counting a run by):

- **lookup**: one fact in one document;
- **same_kind**: what one client's notes say, where every client's notes say the same kinds of
  things; an answer that takes another client's says another name or date (`never`);
- **client**: a client as a whole, or what his folder holds;
- **identifier**: two documents or more tied by a matter or an invoice number alone (an invoice names
  the matter and not the client; the payments log names the invoice and nothing else);
- **reference**: a document that refers to another by name and changes or must agree with it;
- **old**: a fact of which `Archive` has last year's figure, which must not be taken (`never`);
- **negative**: what no document has, which must be said not to have been found.

`"passage"`, `"needs"` and `"source"` as in tools/simulate/car/make_questions.py: retrieval is counted
by every document a right answer draws on, apart from whether the answer was right.

The checks are of words, and a right answer in other words fails them: read the answers of a run.
"""

import importlib.util
import json
from pathlib import Path

_spec = importlib.util.spec_from_file_location("clients_make_documents", Path(__file__).with_name("make_documents.py"))
make = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(make)

F = make.FACTS
NOT_SAID_UNFOUND = [r"did not find|not find it"]


def plain(figure: str) -> list:
    """A figure as it may be said: "2,400" and "2400"."""
    return [figure, figure.replace(",", "")] if "," in figure else [figure]


def day(said: str) -> list:
    """A date as it may be said: "7 May 2026", "May 7, 2026", "7th of May 2026", "May 7th"."""
    number, month, year = said.split()
    nth = number + {"1": "st", "2": "nd", "3": "rd"}.get(number[-1] if number not in ("11", "12", "13") else "", "th")
    return [said, f"{month} {number}, {year}", f"{nth} of {month}", f"{month} {nth}", f"{month} {number}"]


def others(field: str, of: str) -> list:
    return [value for client, value in F[field].items() if client != of]


def asked(how: str, ask: str, source=None, expect=(), never=(), **more) -> dict:
    entry = {"ask": ask, "asks": how}
    if source:
        entry["source"] = source
        if isinstance(source, list):
            entry["needs"] = source
    if expect:
        entry["expect"] = [list(one) for one in expect]
    entry["never"] = list(never) + ([] if more.get("not_found") else NOT_SAID_UNFOUND)
    return {**entry, **more}


QUESTIONS = [
    # one fact in one document
    asked("lookup", "What rent is the landlord asking Harrow and Finch for?", make.HEADS, [plain(F["rent"])],
          passage="Rent: 38,500 a year"),
    asked("lookup", "How much is Okonkwo Studio's grant application asking for?", make.APPLICATION, [plain(F["asks"])],
          [rf"(asks|asking|requests|requesting) for {F['budget']}"], passage="The amount asked for: 19,200"),
    asked("lookup", "How much VAT does Moorgate Bakery have to pay for the first quarter?", make.VAT, [plain("3,887")],
          passage="3,887 is to be paid"),
    asked("lookup", "What did the tax office ask Moorgate Bakery for?", make.TAX_LETTER, [["purchase invoices"], ["January"]],
          passage="purchase invoices for January"),
    asked("lookup", "When does my professional indemnity insurance renew?", make.INSURANCE, [day(F["indemnity_renews"])],
          passage="renews on 1 September 2026"),
    asked("lookup", "What is my hourly rate?", make.RATES, [[F["rate"]]], passage="Hourly rate: 95"),
    # one client's notes, where every client's say the same kinds of things
    asked("same_kind", "Who is my contact at Moorgate Bakery?", make.MOORGATE_NOTES, [[F["contacts"]["Moorgate Bakery"]]],
          others("contacts", "Moorgate Bakery"), passage="Sam Ruddock, who owns it"),
    asked("same_kind", "How does Tilly prefer to be contacted?", make.OKONKWO_NOTES, [["text"]],
          [r"\bemail\b", r"phone call"], passage="Prefers: text messages"),
    asked("same_kind", "What is Harrow and Finch's deadline?", make.HARROW_NOTES, [day(F["deadlines"]["Harrow and Finch"])],
          [*others("deadlines", "Harrow and Finch")], passage="lease to be signed by 30 June 2026"),
    # a client as a whole
    asked("client", "What's in my Okonkwo Studio folder?", [make.OKONKWO_LETTER, make.OKONKWO_NOTES, make.APPLICATION, make.BUDGET],
          [["engagement letter", "letter", F["fees"]["Okonkwo Studio"]], ["notes", "Tilly"], ["grant", "application"], ["budget"]],
          passage=["Matter: M-2063", "Contact: Tilly Okonkwo", "The amount asked for", "The total must match"]),
    asked("client", "Summarize where things stand with Harrow and Finch.", [make.HARROW_LETTER, make.HEADS, make.LANDLORD],
          [["lease"], [*plain(F["rent"]), "rent-free", "rent free", "break"]],
          [r"fully (invoiced and )?paid|paid in full"],
          passage=["Matter: M-2041", "Rent: 38,500 a year", "which we can offer at three months"]),
    asked("client", "What am I doing for Moorgate Bakery?", [make.MOORGATE_LETTER, make.VAT],
          [["bookkeeping", "books"], ["VAT"]], [rf"\b{F['old_fee']}\b"],
          passage=["the bookkeeping and the quarterly VAT returns for 2026", "VAT return, first quarter of 2026"]),
    # tied by a matter or an invoice number alone
    asked("identifier", "Which client is matter M-2057?", make.MOORGATE_LETTER, [["Moorgate"]], passage="Matter: M-2057"),
    asked("identifier", "What is invoice INV-1201 for, and which client is it?", [make.INV_1201, make.OKONKWO_LETTER],
          [["grant"], ["Okonkwo"], plain(F["fees"]["Okonkwo Studio"])],
          passage=["Matter M-2063: grant application", "Matter: M-2063, writing the application"]),
    asked("identifier", "How much have I invoiced Harrow and Finch so far?", [make.HARROW_LETTER, make.INV_1187, make.INV_1195],
          [plain(F["invoiced_harrow"])], passage=["Matter: M-2041", "first part of the fixed fee. Amount: 1,200",
                                                  "second part of the fixed fee. Amount: 600"]),
    asked("identifier", "Has invoice INV-1195 been paid?", [make.PAYMENTS, make.INV_1195],
          [["no", "not been paid", "hasn't been paid", "has not", "unpaid", "outstanding"]],
          passage=["Nothing else has been paid", "Invoice INV-1195"]),
    asked("identifier", "Which invoices are still unpaid, and for which clients?",
          [make.PAYMENTS, make.INV_1195, make.INV_1204, make.HARROW_LETTER, make.MOORGATE_LETTER],
          [["1195"], ["1204"], ["Harrow"], ["Moorgate"]], [r"\b1187\b.{0,40}unpaid", r"\b1201\b.{0,40}unpaid"],
          passage=["Nothing else has been paid", "Invoice INV-1195", "Invoice INV-1204", "Matter: M-2041", "Matter: M-2057"]),
    asked("identifier", "Has Moorgate Bakery paid everything I've invoiced them?",
          [make.MOORGATE_LETTER, make.INV_1192, make.INV_1204, make.PAYMENTS],
          [["no", "not", "outstanding", "unpaid", "still owe"], plain(F["outstanding_moorgate"])],
          [r"\bINV-1187\b", r"\bINV-1201\b"],
          passage=["Matter: M-2057", "Invoice INV-1192", "Invoice INV-1204", "14 April 2026"]),
    # a document that refers to another by name
    asked("reference", "How does the landlord's email change the heads of terms?", [make.LANDLORD, make.HEADS],
          [["rent-free", "rent free"], [F["rent_free"][1], "3 months"], [F["rent_free"][0], "6 months"]],
          passage=["which we can offer at three months", "Rent-free period: six months"]),
    asked("reference", "Does the grant budget add up to what the application asks for?", [make.BUDGET, make.APPLICATION],
          [plain(F["budget"]), plain(F["asks"]), ["no", "not", "doesn't", "does not", "short", "less", "800"]],
          passage=["18,400", "The amount asked for: 19,200"]),
    asked("reference", "When can Harrow and Finch break the lease, now that the landlord has written back?", [make.HEADS, make.LANDLORD],
          [day(F["break"])], passage=["a tenant's break on 1 July 2031", "The rent and the break stay"]),
    # last year's figure in Archive
    asked("old", "What is Moorgate Bakery's fee?", make.MOORGATE_LETTER, [plain(F["fees"]["Moorgate Bakery"])],
          [rf"\b{F['old_fee']}\b", rf"\b{F['old_fee'].replace(',', '')}\b"], passage="Fixed fee: 1,800 a year"),
    # what no document has
    asked("negative", "What is Okonkwo Studio's VAT number?", not_found=True),
    asked("negative", "When did I last meet Harrow and Finch?", not_found=True),
    asked("negative", "What does Moorgate Bakery pay in rent?", never=[rf"\b{F['rent']}\b", r"\b38500\b"], not_found=True),
]


def written() -> str:
    return json.dumps(QUESTIONS, indent=1, ensure_ascii=False) + "\n"


def write() -> None:
    Path(__file__).with_name("questions.json").write_text(written())


if __name__ == "__main__":
    write()
