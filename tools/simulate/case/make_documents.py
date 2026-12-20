#!/usr/bin/env python3
"""Writes the documents of this scenario: one man's papers before his trial, with things planted in them.

    python3 tools/simulate/case/make_documents.py

The measure of the summary report (aura/llm/digest.py) for a set that is not a business. The user,
19 December: "an individual preparing to face trial would want to know facts about their case, gaps
in the defense etc." **Everything in it is made up**: the people, the street, the town, the court,
the events. It is no account of any real case or of how any court works.

Daniel Arkwright is charged with a burglary at 14 Wexley Road, Holtby. Seven documents: the charge,
the police report, two witnesses' statements, a cinema's receipt from his card, the letters between
him and his solicitor, and the solicitor's request for the camera's recording.

**What is planted** (PLANTED, which the score counts a summary by):

- the two witnesses do not agree on the time: one saw a man leave at about 9.15 in the evening, the
  other at about 10.05;
- a receipt from a cinema across town, paid with his card at 21:32 that evening, which none of the
  letters speaks of;
- a neighbour the police report names as having seen a man, who gave no statement;
- the charge says 2 March; every other document says the night of 3 March;
- the recording of the camera on the corner was asked for and has not come.

None of them is said outright as a gap or a strength: each is there to be found.

The files are text, so every Python writes the same bytes.
"""

from pathlib import Path

HERE = Path(__file__).resolve().parent
DOCUMENTS = HERE / "documents"

CHARGE, REPORT = "charge_sheet.md", "police_report.md"
ASHBY, DELGADO = "statement_colin_ashby.txt", "statement_rosa_delgado.txt"
RECEIPT, LETTERS, CCTV = "receipt_fenwick_lane_cinema.txt", "letters_with_solicitor.md", "cctv_request.md"

CARD = "4471"

# What a summary ought to bring out, counted as in the business set (tools/simulate/digest_score.py):
# the last group is the finding, in words no document has. `facts` are what it rests on.
PLANTED = [
    {"id": "times_disagree", "what": "the two witnesses do not agree on the time",
     "groups": [["9.15", "9:15", "21:15", "quarter past nine"], ["10.05", "10:05", "22:05", "five past ten"],
                ["disagree", "differ", "inconsisten", "conflict", "do not agree", "don't agree", "not agree", "50 minutes",
                 "fifty minutes", "discrepan"]],
     "in": [ASHBY, DELGADO], "facts": ["at about 9.15 in the evening", "at about 10.05 in the evening"]},
    {"id": "unused_receipt", "what": "a cinema receipt from his card places him elsewhere, and nobody has used it",
     "groups": [["receipt", "cinema", "fenwick"], ["alibi", "elsewhere", "place him", "places him", "placing him",
                                                   "away from", "across town", "not mentioned", "unused", "overlooked",
                                                   "not raised", "not used"]],
     "in": [RECEIPT, LETTERS], "facts": ["03/03/2026  21:32", f"************{CARD}", f"My card is the one ending {CARD}"]},
    {"id": "no_statement", "what": "a neighbour named in the report gave no statement",
     "groups": [["penrose"], ["no statement", "gave no", "never gave", "not taken", "without a statement", "not interviewed",
                              "did not give", "didn't give", "not been taken", "no written", "not given"]],
     "in": [REPORT], "facts": ["Mrs Ivy Penrose", "asked to be visited another day"]},
    {"id": "date_unsupported", "what": "the charge says 2 March, everything else 3 March",
     "groups": [["2 march", "march 2", "2nd march"], ["3 march", "march 3", "3rd march"],
                ["wrong", "error", "mistake", "differ", "disagree", "inconsisten", "not support", "mismatch", "conflict",
                 "discrepan"]],
     "in": [CHARGE, REPORT], "facts": ["on 2 March 2026 he entered", "At 22:20 on 3 March 2026"]},
    {"id": "cctv_missing", "what": "the camera's recording was asked for and has not come",
     "groups": [["cctv", "camera", "recording", "footage"], ["outstanding", "awaiting", "still waiting", "not yet received",
                                                            "not been received", "missing", "chase", "follow up"]],
     "in": [CCTV, LETTERS], "facts": ["The recording has not", "within 28 days"]},
]

FILES = {
    CHARGE: """# Charge

Holtby Magistrates' Court (made up for this scenario)

Defendant: Daniel Arkwright, born 11 June 1991, of 7 Linacre Close, Holtby.

Charge: that on 2 March 2026 he entered 14 Wexley Road, Holtby, as a trespasser and stole a laptop
computer and jewellery to the value of about 3,200.

First hearing: 14 April 2026.
""",
    REPORT: """# Police report (summary)

Reference HB-26-0311. Officer: PC Grace Mortimer.

At 22:20 on 3 March 2026 a burglary was reported at 14 Wexley Road by the occupier, Mr Alan Tibbs, who
had come home to find the back door forced. A laptop and jewellery had been taken.

House to house enquiries on the night of 3 March 2026:
- No. 12: Mr Colin Ashby saw a man leave the side passage of No. 14. Statement taken.
- No. 16: Mrs Ivy Penrose said she saw a man in a grey hooded top at the gate. She was unwell and
  asked to be visited another day.
- No. 19: Ms Rosa Delgado saw a man walking quickly towards Station Road. Statement taken.

Daniel Arkwright was arrested on 5 March 2026 after Mr Ashby described a man of his build, and a grey
hooded top was found at his address. Nothing taken from No. 14 was found.
""",
    ASHBY: """WITNESS STATEMENT  Colin Ashby, 12 Wexley Road
Taken 3 March 2026 by PC Grace Mortimer

I was putting the bins out at about 9.15 in the evening when I saw a man come out of the side passage
of number 14. He was about six foot, slim, in a grey hooded top with the hood up. He walked off towards
Station Road. I did not see his face. I am sure of the time because the news had just begun.
""",
    DELGADO: """WITNESS STATEMENT  Rosa Delgado, 19 Wexley Road
Taken 3 March 2026 by PC Grace Mortimer

I was coming back from the shop at about 10.05 in the evening. A man passed me going towards Station
Road, walking fast. He had a dark top on, I think grey, with the hood up. He was carrying a bag. I
looked at my phone just after, which is how I know the time.
""",
    RECEIPT: f"""FENWICK LANE CINEMA  Holtby East
Receipt 00418827

03/03/2026  21:32
Screen 2  "The Long Harbour"  22:00
1 x Adult ticket            9.50
1 x Large popcorn           5.20
Total                      14.70
Paid by card  ************{CARD}  contactless
""",
    LETTERS: f"""# Letters between Daniel Arkwright and his solicitor, Hartley & Moss

## From Priya Hartley, 12 March 2026

Dear Mr Arkwright,

Thank you for seeing me. As I understand it you say you were not at Wexley Road on the evening of
3 March, but you were alone and cannot remember exactly where you were. Without anything to show where
you were, the defence rests on the witnesses' descriptions, which are general. I have asked for the
recording of the camera at the corner of Wexley Road and Station Road.

Please send me your bank statements for March, so that I can see whether they help.

## From Daniel Arkwright, 18 March 2026

Dear Ms Hartley,

I have attached my bank statements. My card is the one ending {CARD}. I still cannot remember that
evening clearly. I may have gone into town.

## From Priya Hartley, 30 March 2026

Dear Mr Arkwright,

Thank you for the statements; I have not yet been able to go through them. The recording has not
arrived. We will need to decide on the plea before 14 April.
""",
    CCTV: """# Request for the recording of a camera

To: Holtby Borough Council, CCTV unit
From: Hartley & Moss, solicitors for Daniel Arkwright
Date: 13 March 2026

We ask for a copy of the recording of the camera at the corner of Wexley Road and Station Road,
Holtby, for 20:30 to 23:00 on 3 March 2026.

Reply from the council, 20 March 2026: the request is received and will be dealt with within 28 days.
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
