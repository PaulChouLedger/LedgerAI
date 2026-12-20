#!/usr/bin/env python3
"""Counts a summary report against what was planted in its documents.

    python3 tools/simulate/digest_score.py tools/simulate/business SUMMARY.json

The summary report (aura/llm/digest.py) is held to the two sets made for it, `business` and `case`,
each of which plants things in its documents (PLANTED in its make_documents.py). Of a summary this
says:

- **which of the planted things it names**: one is named when every group of words in PLANTED has
  one of its words in the summary's text (lowercase). A check of words: a summary that says it in
  other words is counted as not naming it, so the summaries are read as well;
- **which of its figures stand in no document**: a figure is a number with a decimal point, a
  thousands separator or three digits or more, or one followed by "%". It stands in a document when
  the same number is in one (4,820.00 and 4820 are the same), and it is let pass when it is one the
  summary says code worked out (`worked_out`). Any other is made up, or read wrongly;
- how long it took, as the summary says.

A summary is digest.json as the app keeps it: `sections` (each `title` and `text`), `worked_out`
(the figures code worked out) and `took_s`.

The writing is not built yet (19 December): this is ready for it, and is held by tests/simulate/.
"""

import importlib.util
import json
import re
import sys
from pathlib import Path

_NUMBER = re.compile(r"(?<![\w.])(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+\.\d+|\d+)(\s*%)?")


def planted_of(scenario: Path) -> list:
    """PLANTED of the scenario's make_documents.py."""
    spec = importlib.util.spec_from_file_location(f"made_{Path(scenario).name}", Path(scenario) / "make_documents.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.PLANTED


def text_of_documents(folder: Path) -> str:
    """Everything written in the documents: the text files, and the cells of a workbook."""
    parts = []
    for path in sorted(Path(folder).iterdir()):
        if path.suffix in (".txt", ".md"):
            parts.append(path.read_text(encoding="utf-8"))
        elif path.suffix == ".xlsx":
            import openpyxl
            workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)
            for sheet in workbook.worksheets:
                for row in sheet.iter_rows(values_only=True):
                    parts.append(" ".join("" if cell is None else str(cell) for cell in row))
            workbook.close()
    return "\n".join(parts)


def _plain(number: str) -> str:
    """4,820.00 -> 4820; 0.80 -> 0.8."""
    number = number.replace(",", "")
    if "." in number:
        number = number.rstrip("0").rstrip(".")
    return number or "0"


def figures(text: str) -> list:
    """The figures of a text, as written, in order."""
    found = []
    for match in _NUMBER.finditer(text):
        number, percent = match.group(1), match.group(2)
        if percent or "," in number or "." in number or len(number) >= 3:
            found.append(number + ("%" if percent else ""))
    return found


def named(text: str, planted: list) -> list:
    """The ids of the planted things the text names: every group's words in one sentence, so that
    words of two sentences about other things do not name it together."""
    sentences = [s.lower() for s in re.split(r"(?<=[.!?])\s+|\n+", text) if s.strip()]
    return [thing["id"] for thing in planted
            if any(all(any(word in one for word in group) for group in thing["groups"]) for one in sentences)]


def _key(number: str) -> str:
    """A figure as it is compared: the number, and whether it is a percentage."""
    return _plain(number.rstrip("%").strip()) + ("%" if number.endswith("%") else "")


def not_in_documents(text: str, documents: str, worked_out=()) -> list:
    """The figures of `text` that are in no document and were not worked out. A percentage is one
    only where a document has the same percentage: 12 % is not 12 days."""
    there = {_key(match.group(1) + ("%" if match.group(2) else "")) for match in _NUMBER.finditer(documents)}
    allowed = {_key(str(number)) for number in worked_out}
    return [number for number in figures(text) if _key(number) not in there | allowed]


def score(summary: dict, scenario: Path) -> dict:
    planted = planted_of(scenario)
    text = "\n".join(f"{s.get('title', '')}\n{s.get('text', '')}" for s in summary.get("sections") or [])
    made_up = not_in_documents(text, text_of_documents(Path(scenario) / "documents"), summary.get("worked_out") or ())
    names = named(text, planted)
    return {"named": names, "not_named": [thing["id"] for thing in planted if thing["id"] not in names],
            "planted": len(planted), "figures": len(figures(text)), "not_in_documents": made_up,
            "took_s": summary.get("took_s")}


def main(argv: list) -> int:
    scenario, summary = Path(argv[0]), json.loads(Path(argv[1]).read_text())
    counted = score(summary, scenario)
    print(f"Named {len(counted['named'])} of {counted['planted']} planted things: {', '.join(counted['named']) or 'none'}")
    if counted["not_named"]:
        print(f"Not named: {', '.join(counted['not_named'])}")
    print(f"Figures: {counted['figures']}, of which in no document and not worked out: "
          f"{', '.join(counted['not_in_documents']) or 'none'}")
    if counted["took_s"] is not None:
        print(f"Took {counted['took_s']:.0f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
