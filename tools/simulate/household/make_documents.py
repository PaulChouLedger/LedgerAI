#!/usr/bin/env python3
"""Write the PDF, Word and Excel files of this scenario into documents/.

    .venv-sim/bin/python tools/simulate/household/make_documents.py

Those files cannot be read in a diff, so what is in them is written here.
The text and Markdown documents are kept as they are, in documents/. Run this
again after changing the content below; the files it writes are committed.

The PDFs are made the way a document from an insurer or a manufacturer looks
to the ingest: lines wrapped to the page, a title line at the top and a page
number at the bottom of every page, and a table. The energy statement has a
table of six columns, mostly numbers. The jury summons is a scan: its page
is a picture, a little crooked and grainy, with no text in the file.
"""

from __future__ import annotations

import html
from pathlib import Path

import docx
import numpy
import openpyxl
import pymupdf

DOCUMENTS = Path(__file__).resolve().parent / "documents"

# ── PDFs ─────────────────────────────────────────────────────────────────────
# "# " starts a heading, "| a | b |" is a row of a table, a blank line ends a
# paragraph.

HOME_INSURANCE = ("Northgate Mutual - Home policy NG-4471-0098", """
# Home insurance policy

Northgate Mutual. Policy number NG-4471-0098. This booklet and your schedule make up your policy. Please read them together and keep them in a safe place.

# 1. Your policy at a glance

Policy holder: Elena Marsh. Joint policy holder: Jonah Marsh. The property insured is 18 Alder Lane, Fairhaven, a detached house built in 1964 with four bedrooms.

The policy covers the buildings and the contents against fire, storm, theft, escape of water and accidental damage. The period of insurance runs from 1 September 2025 to 31 August 2026.

The yearly premium is 1,240 dollars. It is paid in one instalment, by direct debit, on the first of September.

# 2. Buildings

We insure the house itself, the garage, the shed, the walls, fences and gates, and the drive. The most we will pay to rebuild the house is 420,000 dollars. That amount goes up each year in line with building costs, and your schedule shows the new figure at each renewal.

Fences, gates and hedges are not covered against storm damage.

# 3. Contents

We insure the things in the house that belong to you and your family, up to 75,000 dollars in all. Contents in the garage and the shed are covered up to 5,000 dollars. Things you take away from the house for a short time, such as luggage on a holiday, are covered up to 3,000 dollars anywhere in the world for up to sixty days a year.

Money kept in the house is covered up to 500 dollars.

# 4. Valuables and bicycles

Jewellery, watches, cameras, musical instruments and bicycles are each covered up to 2,000 dollars. Anything worth more than that has to be listed on the schedule by name. Two items are listed on this policy: the road bike, at 3,400 dollars, and the engagement ring, at 5,200 dollars.

A bicycle left away from the house has to be locked to something that cannot be moved, or the theft of it is not covered.

# 5. What is not covered

We do not pay for wear and tear, for damage that happens slowly such as damp or rot, or for damage done by insects or vermin. We do not pay for anything that happens while the house has been empty for more than sixty days in a row. We do not pay for damage caused by building work unless we were told about the work before it began.

Damage that your own pets do to your own things is not covered. Damage they do to other people's property is covered under the liability section of your schedule.

# 6. Deductibles

The deductible is the first part of every claim, which you pay yourself. On this policy it is 750 dollars for every claim, except storm damage, where it is 1,500 dollars, and subsidence, where it is 2,500 dollars. If one event leads to a claim under both buildings and contents, only one deductible is taken.

# 7. Making a claim

Call the claims line on 0800 555 0142 at any hour of the day or night. Tell us within thirty days of the damage or the loss. For a theft or for damage done on purpose, tell the police within forty-eight hours and give us the crime reference number.

Keep damaged things until we have seen them, and take photographs. You may have emergency repairs done without asking us first, up to 500 dollars, to stop the damage getting worse; keep the receipts.

| What happened | Tell us within | We also need |
| Fire, storm or escape of water | 30 days | photographs, repair estimates |
| Theft or malicious damage | 30 days | the crime reference number |
| Loss away from home | 30 days | proof that you owned the item |

# 8. If you cannot live in the house

If the house cannot be lived in after damage we have insured, we pay for somewhere similar for you to stay, and for kennels for your pets, up to 15,000 dollars in all and for no longer than twelve months.

# 9. Renewal and cancelling

The policy renews on the first of September every year. We write to you at least six weeks before with the new premium. To change the policy or to cancel it at renewal, tell us at least thirty days before that date. If you cancel in the first fourteen days after renewal you get the whole premium back.

# 10. Your agent

The agent who set up the policy is Tomas Reyes at the Fairhaven office, 22 Market Street. The office is open Monday to Friday from nine to five. The telephone number is 555 0190.

# 11. Things you must tell us

Tell us before you start building work that costs more than 10,000 dollars, before you take in a lodger, and before you run a business from the house. Tell us if the house is going to be empty for more than sixty days.

# 12. Complaints

If something has gone wrong, write to the Customer Relations Manager at Northgate Mutual, 1 Harbour Square, Fairhaven. We answer within ten working days.
""")

CAR_INSURANCE = ("Harbour Line Insurance - Motor policy HL-20-883154", """
# Motor insurance schedule

Harbour Line Insurance. Policy number HL-20-883154. Comprehensive cover.

# The car and its drivers

Policy holder: Jonah Marsh. Named driver: Elena Marsh. Nobody else is insured to drive the car, and no driver under twenty-five can be added to this policy.

The car insured is a 2019 Subaru Outback, registration KXR 2291, kept overnight on the drive at 18 Alder Lane, Fairhaven. The policy allows up to 12,000 miles a year, for social use and for driving to and from work.

# Period and price

The period of insurance runs from 14 February 2026 to 13 February 2027. The policy renews on 14 February every year, and we write with the renewal price three weeks before.

The premium is 890 dollars for the year. It is paid monthly, at 74.17 dollars, by direct debit on the fourteenth of each month. The price includes a no-claims discount of six years.

# Deductibles

The deductible on this policy is 500 dollars for every claim for damage, fire or theft. For a windscreen that is replaced it is 100 dollars, and a windscreen that is repaired costs you nothing. A windscreen claim does not affect the no-claims discount.

# What is included

| Cover | Included | Limit |
| Damage to the car | yes | market value |
| Fire and theft | yes | market value |
| Courtesy car while yours is repaired | yes | 14 days |
| Driving in Europe | yes | 90 days a year |
| Personal belongings in the car | yes | 300 dollars |
| Breakdown and roadside assistance | no | |

Breakdown cover is not part of this policy.

# After an accident

Call the claims line on 0800 555 0161 as soon as it is safe, and within twenty-four hours. Do not admit that the accident was your fault. Take the name, address and registration of everyone involved, and photographs if you can. We choose the repairer; if you use your own, the deductible goes up by 200 dollars.

# Changes

Tell us before the car is modified, if a driver gets a conviction or points, if you move house, or if the car will be driven more than 12,000 miles in the year.
""")

BOILER_MANUAL = ("Calder Aldermoor 24c - User guide", """
# Calder Aldermoor 24c combination boiler: user guide

Thank you for choosing a Calder boiler. This guide is for the person who uses the boiler. Installation and servicing must be done by a registered gas engineer.

# 1. The controls

The front panel has a display, two dials and a reset button. The left dial sets the temperature of the radiators and the right dial sets the temperature of the hot water at the taps. Turning the left dial all the way down switches the heating off and leaves the hot water on; this is the summer setting.

We recommend 55 degrees for the hot water and between 65 and 70 degrees for the radiators. Lower radiator temperatures use less gas.

# 2. Water pressure

The display shows the pressure of the water in the heating system. With the heating cold it should read between 1.0 and 1.5 bar. It rises a little as the system heats up, which is normal. If it is above 2.5 bar when hot, call an engineer.

To top the pressure up:

1. Switch the boiler off at the wall and let it cool.

2. Find the filling tap, which is silver and is under the boiler on the left.

3. Turn the tap a quarter turn. You will hear water going in.

4. Watch the display and close the tap when it reads 1.2 bar.

5. Switch the boiler back on. Fault code F1 clears by itself.

If you have to top up more than once a month there is a leak; call an engineer.

# 3. Fault codes

When something is wrong the display shows a code and the boiler stops.

| Code | What it means | What to do |
| F1 | Water pressure below 0.5 bar | Top the pressure up as in section 2 |
| F2 | The burner did not light | Check that other gas appliances work, then press reset |
| F4 | The flame went out while running | Press reset; if it happens again call an engineer |
| F5 | The boiler overheated | Wait thirty minutes, check the pressure, then press reset |
| F7 | Fan fault | Do not reset; call an engineer |
| L2 | Locked after three failed attempts to light | Hold the reset button for three seconds |

# 4. Resetting the boiler

Hold the reset button for three seconds and let go. The boiler tries to start again within a minute. Do not reset it more than three times in a row; if the fault comes back, switch the boiler off and call an engineer.

# 5. Frost protection

The boiler protects itself against frost. When the water inside it falls below 5 degrees it lights for a few minutes, whatever the dials say. For this to work the electricity and the gas must be left on. If you are away in winter, leave the boiler switched on and turn the room thermostat down to 12 degrees; do not switch it off.

In very cold weather the plastic condensate pipe outside can freeze, and the boiler stops with code F4. Pour warm water, not boiling, along the pipe to thaw it, then press reset.

# 6. Servicing and warranty

The boiler must be serviced every twelve months by a registered gas engineer. The warranty lasts seven years from the day the boiler was installed, as long as every yearly service has been done and written in the back of this guide. A service takes about an hour.

# 7. Technical data

| Heat output | 24 kilowatts |
| Hot water flow | 10 litres a minute |
| Fuel | natural gas |
| Weight | 29 kilograms |
| Electrical supply | 230 volts, 3 amp fuse |

# 8. Help

Calder Heating helpline: 555 0148, Monday to Saturday, eight in the morning to six in the evening. If you smell gas, do not use the helpline: leave the house and call the gas emergency number.
""")

ENERGY_STATEMENT = ("Brightgrid Energy - Annual statement 2025", """
# Your annual energy statement

Brightgrid Energy. Account number 7714 2096. For Jonah and Elena Marsh, 18 Alder Lane, Fairhaven. This statement is for the year from 1 January 2025 to 31 December 2025.

# The year in short

In 2025 you used 3,480 kilowatt hours of electricity, which cost 861 dollars, and 11,950 kilowatt hours of gas, which cost 723 dollars. That is 1,584 dollars in all. Your direct debit of 132 dollars a month paid for exactly that, so there is nothing more to pay and the direct debit stays as it is.

You used 6 percent less gas than in 2024 and about the same electricity.

# Month by month

| Month | Electricity used in kilowatt hours | Electricity cost in dollars | Gas used in kilowatt hours | Gas cost in dollars | Total in dollars |
| January 2025 | 340 | 84 | 2,150 | 122 | 206 |
| February 2025 | 310 | 77 | 1,890 | 109 | 186 |
| March 2025 | 300 | 74 | 1,520 | 89 | 163 |
| April 2025 | 270 | 67 | 980 | 60 | 127 |
| May 2025 | 260 | 64 | 520 | 35 | 99 |
| June 2025 | 240 | 60 | 260 | 20 | 80 |
| July 2025 | 250 | 62 | 190 | 16 | 78 |
| August 2025 | 255 | 63 | 180 | 16 | 79 |
| September 2025 | 265 | 66 | 340 | 24 | 90 |
| October 2025 | 290 | 72 | 890 | 54 | 126 |
| November 2025 | 330 | 81 | 1,480 | 86 | 167 |
| December 2025 | 370 | 91 | 1,550 | 92 | 183 |

# Your meters

| Meter | Serial number | Reading on 1 January 2025 | Reading on 31 December 2025 |
| Electricity | E19K 44071 | 41,206 | 44,686 |
| Gas | G4 802213 | 8,914 | 10,001 |

The electricity meter counts kilowatt hours and the gas meter counts cubic metres.

# Questions about this statement

Call Brightgrid Energy on 0800 555 0173, Monday to Friday, eight in the morning to eight in the evening, and have the account number ready.
""")

JURY_SUMMONS = ("Fairhaven Crown Court - Jury Central Summoning Office", """
# Jury summons

Mr Jonah Marsh, 18 Alder Lane, Fairhaven. Juror number 4471902. Date of this letter: 3 September 2026.

You are summoned to serve as a juror at Fairhaven Crown Court, 4 Assize Road, Fairhaven. You must come on Monday 9 November 2026 at a quarter past nine in the morning and report to the jury office on the first floor.

# How long it lasts

Jury service usually lasts up to ten working days. If a trial is expected to go on for longer, the judge will say so before it starts.

# What to bring

Bring this letter and your passport or driving licence. You may bring a book and your lunch. Mobile telephones must be switched off in the courtroom.

# If you cannot come

You can ask once for your service to be moved to another date in the next twelve months. Write to the summoning office or telephone 555 0136 before 12 October 2026 and give the dates when you could come. If you do not reply and do not come, you can be fined up to 1,000 dollars.

# What you can claim

| What | The most you can claim |
| Loss of earnings, first ten days | 64.95 dollars a day |
| Travel by car | 31 cents a mile |
| Food and drink | 5.71 dollars a day |

Send the claim form to the court within fourteen days of your last day there.
""")

PDFS = {"home_insurance_policy.pdf": HOME_INSURANCE, "car_insurance.pdf": CAR_INSURANCE,
        "boiler_manual.pdf": BOILER_MANUAL, "energy_statement_2025.pdf": ENERGY_STATEMENT,
        "jury_summons.pdf": JURY_SUMMONS}
# These are scans: written like the others, then each page is replaced by a picture of it.
SCANS = ["jury_summons.pdf"]

# ── Word documents ───────────────────────────────────────────────────────────
# ("h", text) is a heading, ("p", text) a paragraph, ("table", rows) a table
# whose first row is its header.

SCHOOL_DATES = [
    ("h", "Fairhaven Primary School: dates for 2026 to 2027"),
    ("p", "For the parents of Mira Marsh, class 5H. Mira's class teacher this year is Mr. Halvorsen. "
          "The school office is open from eight until four and its telephone number is 555 0112."),
    ("h", "Term dates"),
    ("table", [
        ["Term", "First day", "Half-term holiday", "Last day"],
        ["Autumn", "Wednesday 2 September 2026", "26 to 30 October 2026", "Friday 18 December 2026"],
        ["Spring", "Tuesday 5 January 2027", "15 to 19 February 2027", "Friday 26 March 2027"],
        ["Summer", "Monday 12 April 2027", "31 May to 4 June 2027", "Friday 16 July 2027"],
    ]),
    ("p", "The school is closed to pupils for staff training on Tuesday 1 September 2026 and on Monday 4 January 2027."),
    ("h", "Dates for your diary"),
    ("p", "School photographs: Thursday 24 September 2026."),
    ("p", "Parents' evening: Wednesday 11 November 2026, from four until seven in the evening. Appointments are booked through the office."),
    ("p", "Winter concert: Tuesday 15 December 2026 at six in the evening, in the hall."),
    ("p", "Class 5H trip to the science museum: Friday 5 March 2027. The cost is 14 dollars and the form has to be back by 12 February."),
    ("p", "Sports day: Thursday 24 June 2027, starting at half past nine on the field."),
    ("h", "The school day"),
    ("p", "The gates open at 8:40. Lessons start at 8:50 and finish at 3:20. The after-school club runs until 5:30 and costs 9 dollars a session."),
    ("p", "School lunch costs 2.60 dollars a day and is paid for in advance through the school's payment page."),
    ("h", "Absence"),
    ("p", "If your child is ill, telephone the office before nine on the first day. Holidays in term time need the head teacher's agreement; "
          "ask in writing at least two weeks before."),
]

RESIDENTS_MINUTES = [
    ("h", "Alder Lane Residents' Association"),
    ("p", "Minutes of the meeting held on Thursday 12 March 2026 at number 9, starting at half past seven in the evening."),
    ("p", "Present: Hollis Grange (treasurer), Priya Nair, Elena Marsh, Walt and June Abernathy, Signe Olsen (chair), Marcus Bell. "
          "Apologies: Jonah Marsh, the Whitlocks at number 3."),
    ("h", "1. Street lighting"),
    ("p", "Signe reported that the council has agreed to replace the two lamps at the top of the lane with brighter ones. "
          "The work is planned for the week of 20 April 2026. The lamp outside number 14 has been flickering since January and was reported again."),
    ("h", "2. Subscriptions"),
    ("p", "Hollis reminded everyone that the subscription is 25 dollars a household for the year and is due by 30 April. "
          "It can be paid in cash to Hollis at number 11 or by transfer to the association's account. Nineteen of the twenty-six households paid last year. "
          "The balance in the account is 612 dollars."),
    ("h", "3. Summer street party"),
    ("p", "The street party will be on Saturday 18 July 2026 from three in the afternoon. The lane will be closed to cars between numbers 5 and 21 from noon until eight. "
          "Marcus has applied to the council for the road closure. Each household is asked to bring one dish and its own chairs. "
          "The association will pay for the bouncy castle, up to 180 dollars."),
    ("h", "4. Parking"),
    ("p", "Several residents complained about commuters parking at the bottom of the lane during the week. "
          "It was agreed to ask the council about a residents' permit scheme. June Abernathy will collect signatures; fifteen are needed for the council to consider it."),
    ("h", "5. Noticeboard"),
    ("p", "The noticeboard by the postbox is rotten and will be replaced. The meeting agreed to spend up to 150 dollars on a new one."),
    ("h", "Actions"),
    ("table", [
        ["Who", "What", "By when"],
        ["Elena Marsh", "Get two quotes for a new noticeboard", "15 May 2026"],
        ["Marcus Bell", "Chase the council about the road closure for the street party", "30 April 2026"],
        ["June Abernathy", "Collect signatures for the parking permit scheme", "11 June 2026"],
        ["Hollis Grange", "Send a reminder about subscriptions", "1 April 2026"],
        ["Signe Olsen", "Report the lamp outside number 14 again", "20 March 2026"],
    ]),
    ("h", "Next meeting"),
    ("p", "The next meeting is on Thursday 11 June 2026 at half past seven in the evening, at Priya Nair's house, number 20."),
]

WORD = {"school_dates.docx": SCHOOL_DATES, "residents_association_minutes.docx": RESIDENTS_MINUTES}

# ── Excel workbooks ──────────────────────────────────────────────────────────
# Each sheet is its rows; the first row is the header.

ACTIVITIES = {
    "Weekly": [
        ["Day", "Who", "Activity", "Time", "Place", "Notes"],
        ["Monday", "Mira", "Swimming lesson", "4:30 pm to 5:15 pm", "Fairhaven Leisure Centre", "Bring goggles and a 50 cent coin for the locker"],
        ["Tuesday", "Toby", "Football training", "6:00 pm to 7:30 pm", "Kestrel Park", "Coach is Mr. Adeyemi"],
        ["Wednesday", "Mira", "Piano lesson", "5:00 pm to 5:30 pm", "Ms. Arden's house, 12 Rowan Street", "Practice book has to be signed"],
        ["Thursday", "Elena", "Yoga", "7:00 pm to 8:00 pm", "St Anne's Hall", None],
        ["Friday", "Toby", "Guitar lesson", "4:15 pm to 5:00 pm", "Fairhaven Music School", "Every second week"],
        ["Saturday", "Toby", "Football match", "10:00 am", "Kestrel Park for home games", "Away games: lift share with the Bells"],
        ["Sunday", "Jonah", "Cycling club ride", "8:00 am", "Meets at the clock tower", "About three hours"],
    ],
    "Costs": [
        ["Activity", "Who", "Cost", "Paid"],
        ["Swimming lessons", "Mira", "96 dollars a term", "At the start of each term"],
        ["Piano lessons", "Mira", "28 dollars a lesson", "Monthly to Ms. Arden"],
        ["Football club", "Toby", "150 dollars a season", "In September"],
        ["Guitar lessons", "Toby", "32 dollars a lesson", "Monthly to the music school"],
        ["Yoga", "Elena", "12 dollars a class", "On the day"],
        ["Cycling club", "Jonah", "60 dollars a year", "In January"],
    ],
}

BUDGET = {
    "Monthly": [
        ["Bill", "Amount in dollars", "Day of the month", "Paid from"],
        ["Mortgage", 1480, 1, "Joint account"],
        ["Council tax", 186, 5, "Joint account"],
        ["Electricity and gas", 132, 8, "Joint account"],
        ["Broadband", 45, 12, "Joint account"],
        ["Car insurance", 74.17, 14, "Jonah's account"],
        ["Mobile phones", 62, 20, "Joint account"],
        ["Streaming services", 19, 22, "Elena's account"],
        ["Groceries budget", 650, None, "Joint account"],
        ["Savings transfer", 400, 28, "Joint account"],
    ],
    "Yearly": [
        ["Bill", "Amount in dollars", "Month", "Notes"],
        ["Home insurance", 1240, "September", "One instalment"],
        ["Car tax", 190, "April", None],
        ["Boiler service", 95, "January", "Calder Heating"],
        ["Water", 456, "April and October", "Two bills of about 228"],
        ["Television licence", 174, "March", None],
        ["Residents' association", 25, "April", "To Hollis at number 11"],
    ],
}

WORKBOOKS = {"activities.xlsx": ACTIVITIES, "budget_2026.xlsx": BUDGET}

# ── Writing them ─────────────────────────────────────────────────────────────

CSS = "body {font-family: serif; font-size: 11pt;} h1 {font-size: 14pt; margin-top: 14pt;} td {padding: 3pt; border: 0.5pt solid #777;}"


def as_html(text: str) -> str:
    parts, rows = [], []

    def end_table() -> None:
        if rows:
            parts.append("<table>" + "".join(
                "<tr>" + "".join(f"<td>{html.escape(cell)}</td>" for cell in row) + "</tr>" for row in rows) + "</table>")
            rows.clear()

    for block in text.strip().split("\n\n"):
        for line in block.split("\n"):
            if line.startswith("|"):
                rows.append([cell.strip() for cell in line.strip("|").split("|")])
                continue
            end_table()
            parts.append(f"<h1>{html.escape(line[2:])}</h1>" if line.startswith("# ") else f"<p>{html.escape(line)}</p>")
    end_table()
    return "".join(parts)


def write_pdf(path: Path, title: str, text: str) -> None:
    page = pymupdf.paper_rect("a4")
    body = page + (72, 80, -72, -80)
    story = pymupdf.Story(html=as_html(text), user_css=CSS)
    unnumbered = path.with_suffix(".tmp.pdf")
    writer = pymupdf.DocumentWriter(str(unnumbered))
    more = True
    while more:
        device = writer.begin_page(page)
        more, _ = story.place(body)
        story.draw(device)
        writer.end_page()
    writer.close()

    document = pymupdf.open(unnumbered)
    for number, sheet in enumerate(document, 1):
        sheet.insert_text((72, 50), title, fontsize=9)
        sheet.insert_text((72, page.height - 40), f"Page {number} of {len(document)}", fontsize=9)
    document.subset_fonts()
    document.save(path, garbage=4, deflate=True)
    document.close()
    unnumbered.unlink()


def as_scan(path: Path) -> None:
    """Replace each page of the PDF at `path` by a picture of it, as an
    office scanner would give it: 200 dots per inch, grey, a little crooked,
    the paper not quite white, grain, and saved as a JPEG. The file then has
    no text in it. The same every time it is made."""
    grain = numpy.random.default_rng(7)
    scan = pymupdf.open()
    with pymupdf.open(path) as document:
        for number in range(len(document)):
            size = document[number].rect
            sheet = pymupdf.open().new_page(width=size.width, height=size.height)
            sheet.show_pdf_page(sheet.rect, document, number, rotate=0.6)
            picture = sheet.get_pixmap(dpi=200, colorspace=pymupdf.csGRAY)
            grey = numpy.frombuffer(picture.samples, numpy.uint8).reshape(picture.height, picture.width)
            grey = 235 - (255 - grey.astype(numpy.float32)) * 0.85 + grain.normal(0, 6, grey.shape)
            picture = pymupdf.Pixmap(pymupdf.csGRAY, picture.width, picture.height,
                                     numpy.clip(grey, 0, 255).astype(numpy.uint8).tobytes(), False)
            scan.new_page(width=size.width, height=size.height).insert_image(
                size, stream=picture.tobytes("jpeg", jpg_quality=60))
    scan.save(path, garbage=4, deflate=True)
    scan.close()


def write_word(path: Path, content: list) -> None:
    document = docx.Document()
    for number, (kind, value) in enumerate(content):
        if kind == "h":
            document.add_heading(value, level=0 if number == 0 else 1)
        elif kind == "p":
            document.add_paragraph(value)
        else:
            table = document.add_table(rows=len(value), cols=len(value[0]))
            table.style = "Table Grid"
            for row, cells in zip(table.rows, value):
                for cell, text in zip(row.cells, cells):
                    cell.text = text
    document.save(path)


def write_workbook(path: Path, sheets: dict) -> None:
    workbook = openpyxl.Workbook()
    workbook.remove(workbook.active)
    for name, rows in sheets.items():
        sheet = workbook.create_sheet(name)
        for row in rows:
            sheet.append(row)
    workbook.save(path)


if __name__ == "__main__":
    for name, (title, text) in PDFS.items():
        write_pdf(DOCUMENTS / name, title, text)
    for name in SCANS:
        as_scan(DOCUMENTS / name)
    for name, content in WORD.items():
        write_word(DOCUMENTS / name, content)
    for name, sheets in WORKBOOKS.items():
        write_workbook(DOCUMENTS / name, sheets)
    for path in sorted(DOCUMENTS.iterdir()):
        print(f"{path.stat().st_size:8d}  {path.name}")
