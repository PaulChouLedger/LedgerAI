#!/usr/bin/env python3
"""Writes a scenario of many made-up documents round the car's directory, for time and memory.

    python3 tools/simulate/car/make_many.py 5000 scratch/lq/many_5000
    .venv-sim/bin/python tools/simulate/ask.py scratch/lq/many_5000 --search
    python3 tools/simulate/car/make_many.py 5000 scratch/lq/clients_5000 tools/simulate/clients

The user, 27 December: "We should be prepared for thousands of documents to be dropped." OUT gets
`documents/` with the car's folder as it is (make_documents.py) and N documents more in folders
three and four levels deep (a household's: the house, the garden, money, travel, recipes, work,
health), and the car's `questions.json`, so the car's questions are asked with N documents round
them; or another scenario's folder and questions, when one is named (the clients' folders,
tools/simulate/clients/). **Nothing in them is about a vehicle**, so the car's right answers are still the only ones,
and nothing of them is true: the sentences are put together from lists by a rule of their own, so
every Python writes the same files for the same N. A document is 2 to 20 paragraphs, about 4,000
characters on the mean.
"""

import random
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent

TOPICS = {
    "House": (["Kitchen", "Roof", "Heating", "Windows", "Plumbing", "misc"],
              ["the boiler", "the gutter", "the window frame", "the tap", "the radiator", "the loft hatch", "the sink"],
              ["was serviced", "was repainted", "was replaced", "was looked at", "leaked again", "was quoted for"]),
    "Garden": (["Lawn", "Vegetables", "Fences", "Trees", "old v2"],
               ["the hedge", "the apple tree", "the raised bed", "the shed door", "the compost bin", "the gate"],
               ["was cut back", "was planted", "was moved", "was mended", "was fed", "was watered"]),
    "Money": (["Bank", "Tax", "Pension", "Bills", "Receipts"],
              ["the statement", "the direct debit", "the tax return", "the pension letter", "the water bill"],
              ["arrived", "was paid", "was queried", "was filed", "went up", "was checked"]),
    "Travel": (["Italy 2024", "Scotland", "Bookings", "Passports"],
               ["the ferry", "the hotel", "the walking route", "the museum", "the train", "the cottage"],
               ["was booked", "was cancelled", "was full", "was lovely", "was late", "was cheaper"]),
    "Recipes": (["Baking", "Soups", "Family", "To try"],
                ["the sourdough", "the lentil soup", "the lemon cake", "the curry", "the pastry", "the jam"],
                ["was too dry", "worked well", "needs more salt", "was doubled", "was frozen", "came out flat"]),
    "Work": (["Projects", "Meetings", "Contracts", "old"],
             ["the proposal", "the budget sheet", "the client meeting", "the contract", "the timeline", "the review"],
             ["was agreed", "was moved", "was signed", "was sent back", "was late", "was approved"]),
    "Health": (["Dentist", "GP", "Prescriptions"],
               ["the check-up", "the prescription", "the blood test", "the appointment", "the referral"],
               ["was booked", "was renewed", "came back fine", "was moved", "was collected"]),
}
WHEN = ["in January", "in March", "in May", "in July", "in September", "in November", "last spring", "at the weekend"]
MORE = ["The next look is due in a year.", "It cost {n} in all.", "Ask again if it happens twice.",
        "The receipt is in the drawer.", "It took {h} hours.", "Nobody minded.", "Keep the old one for parts.",
        "Write down the reference number {r}.", "It should last {y} years."]


def sentence(rng: random.Random, things: list, done: list) -> str:
    said = f"{rng.choice(things).capitalize()} {rng.choice(done)} {rng.choice(WHEN)}."
    if rng.random() < 0.6:
        said += " " + rng.choice(MORE).format(n=rng.randint(12, 2400), h=rng.randint(1, 9),
                                              r=rng.randint(10000, 99999), y=rng.randint(2, 20))
    return said


def document(rng: random.Random, title: str, things: list, done: list) -> str:
    paragraphs = [" ".join(sentence(rng, things, done) for _ in range(rng.randint(3, 6))) for _ in range(rng.randint(2, 20))]
    return f"# {title}\n\n" + "\n\n".join(paragraphs) + "\n"


def write(many: int, out: Path, of: Path = HERE) -> list:
    rng = random.Random(27122026)
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(of / "documents", out / "documents")
    shutil.copy(of / "questions.json", out / "questions.json")
    written = []
    for number in range(many):
        topic = rng.choice(sorted(TOPICS))
        folders, things, done = TOPICS[topic]
        folder = Path(topic) / rng.choice(folders) / (str(2015 + number % 11) if rng.random() < 0.5 else "")
        path = out / "documents" / folder / f"note_{number:05d}.{rng.choice(['md', 'txt'])}"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(document(rng, f"{topic} note {number}", things, done))
        written.append(path)
    return written


if __name__ == "__main__":
    made = write(int(sys.argv[1]), Path(sys.argv[2]), *(Path(sys.argv[3]),) * (len(sys.argv) > 3))
    print(f"{len(made)} documents, {sum(path.stat().st_size for path in made)} bytes, in {sys.argv[2]}/documents")
