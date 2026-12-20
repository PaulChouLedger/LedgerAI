#!/usr/bin/env python3
"""Counts a run of the measure: the fifty questions of evalset.json, the follow-ups beside it, and what
is asked of the conversations of a week before.

    python3 tools/simulate/measure/score.py OUT                 # the folder run.sh wrote
    python3 tools/simulate/measure/score.py OUT --beside BEFORE # with the figures of an earlier run beside them
    python3 tools/simulate/measure/score.py OUT --all           # every question of the runs, not the measure's alone

OUT has a folder a run, each with the report.json that ask.py writes: `household`, `whole`, `chat`,
`expenses`, `things`, `follow_household` and `follow_things` (the follow-ups, asked of those two
sets' documents), and `recall_things` (conversations of one day and what is asked of them a week later).
A run that is not there is left out, and said.

For each question: whether **every document a right answer draws on** had a passage among those she
was given ("found": the entry's `needs`, or its `source`, and the words of its `passage` where it
names them), whether the answer passed **every check** of its entry ("right"), and how long the first
sentence took (the machine's time, not the board's). Counted by how the question asks: the fifty's
five ways (one thing, a summary, by a date, two things compared, what is not there), and the
follow-ups' four (`opening`, `follow_up`, `new_subject`, `apart`: make_follow_ups.py says what each
is), and the four of the earlier conversations (`asks_back`, `never_said`, `as_before`, `first_day`:
make_recall.py). Then by the kind of the document it is about, and every whole set's count.

The figures are written to OUT/measure.json too, which is what --beside reads of the earlier run.
The checks are of words: a right answer in other words fails them.
"""

from __future__ import annotations

import json
import statistics
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SIMULATE = HERE.parent
FIFTY = ["lookup", "summary", "date", "compare", "negative"]
FOLLOW = ["follow_up", "new_subject", "opening", "apart"]
RECALL = ["asks_back", "never_said", "as_before", "first_day"]
RUNS = {"household": "household", "whole": "whole", "chat": "chat", "expenses": "expenses", "things": "things",
        "follow_household": "household", "follow_things": "things", "recall_things": "things"}


def numbered(entries: list) -> dict:
    """Each question by the number ask.py gives it: "14" for an entry asked alone, "191.2" in a conversation."""
    by = {}
    for number, entry in enumerate(entries, 1):
        if isinstance(entry, list):
            by.update({f"{number}.{part}": question for part, question in enumerate(entry, 1)})
        else:
            by[str(number)] = entry
    return by


def questions_of(run: str) -> dict:
    file = HERE / f"{run}.json" if run.startswith(("follow_", "recall_")) else SIMULATE / run / "questions.json"
    return numbered(json.loads(file.read_text()))


def how_it_asks(run: str, number: str, question: dict, chosen: dict):
    """How a question of a run asks, by the measure; None for one that is no part of it."""
    if "asks" in question:
        return question["asks"]
    of_the_set = chosen.get(run)
    return of_the_set.get(number) if isinstance(of_the_set, dict) else None


def row_of(run: str, result: dict, question: dict, how, kinds: dict) -> dict:
    found = [passage["file"] for passage in (result.get("passages") or {}).get("found", [])]
    source = question.get("source")
    files = question.get("needs") or ([source] if isinstance(source, str) else source or [])
    if files:
        every = bool(question.get("needs")) or isinstance(source, str)
        recalled = (all if every else any)(file in found for file in files)
        recalled = recalled and all(check["ok"] for check in result["checks"] if check["what"].startswith("a passage with"))
    else:
        recalled = None
    answer = result.get("answer") or {}
    return {"run": run, "number": result["number"], "asks": how or "other", "kind": kinds.get(files[0], "other") if files else "none",
            "found": recalled, "right": all(check["ok"] for check in result["checks"]), "first_s": answer.get("first_sentence_s"),
            "failed": [check["what"] for check in result["checks"] if not check["ok"]]}


def rows_of(out: Path, everything: bool = False) -> tuple:
    """(a row for each question that counts, the runs that are not there)."""
    measure = json.loads((HERE / "evalset.json").read_text())
    rows, missing = [], []
    for run in RUNS:
        report = out / run / "report.json"
        if not report.exists():
            missing.append(run)
            continue
        asked = questions_of(run)
        for result in json.loads(report.read_text())["questions"]:
            question = asked[result["number"]]
            how = how_it_asks(run, result["number"], question, measure)
            if how or everything:
                rows.append(row_of(run, result, question, how, measure["kinds"]))
    return rows, missing


def figure(some: list) -> dict:
    with_a_source = [row for row in some if row["found"] is not None]
    first = sorted(row["first_s"] for row in some if row["first_s"])
    return {"questions": len(some), "found": sum(row["found"] for row in with_a_source), "of": len(with_a_source),
            "right": sum(row["right"] for row in some),
            "first_s": round(statistics.median(first), 1) if first else None,
            "first_p90_s": round(first[min(len(first) - 1, round(0.9 * (len(first) - 1)))], 1) if first else None}


def figures(rows: list) -> dict:
    fifty = [row for row in rows if row["asks"] in FIFTY]
    follow = [row for row in rows if row["asks"] in FOLLOW]
    recall = [row for row in rows if row["asks"] in RECALL]
    made = {"the fifty": figure(fifty), **{how: figure([row for row in fifty if row["asks"] == how]) for how in FIFTY},
            "the follow-ups' conversations": figure(follow), **{how: figure([row for row in follow if row["asks"] == how]) for how in FOLLOW},
            "earlier conversations": figure(recall), **{how: figure([row for row in recall if row["asks"] == how]) for how in RECALL}}
    kinds = sorted({row["kind"] for row in fifty + follow})
    return {"by how it asks": made, "by the document's kind": {kind: figure([row for row in fifty + follow if row["kind"] == kind]) for kind in kinds}}


def whole_sets(out: Path) -> dict:
    """Every question of each run that is there: how many came out as its entry expects."""
    counted = {}
    for run in RUNS:
        report = out / run / "report.json"
        if report.exists():
            results = json.loads(report.read_text())["questions"]
            counted[run] = {"questions": len(results), "right": sum(all(check["ok"] for check in result["checks"]) for result in results)}
    return counted


def given_and_missed(out: Path) -> dict:
    """Of every question of each run that is there, those that were given every document their right
    answer draws on (and the words of their `passage`) and were not answered right: the answer was in
    front of her and was missed. By run, the questions' numbers."""
    rows, _ = rows_of(out, everything=True)
    missed: dict = {}
    for row in rows:
        if row["found"] and not row["right"]:
            missed.setdefault(row["run"], []).append(row["number"])
    return missed


def line(name: str, now: dict, before=None) -> str:
    def said(one: dict) -> str:
        found = f"{one['found']:>3} of {one['of']:<3}" if one["of"] else " " * 10
        return f"{one['questions']:>4}   found {found}   right {one['right']:>3}"
    text = f"  {name:<30} {said(now)}"
    if now.get("first_s") is not None:
        text += f"   first sentence {now['first_s']:.1f} s (p90 {now['first_p90_s']:.1f})"
    if before is not None:
        text += f"      before: found {before['found']} of {before['of']}, right {before['right']} of {before['questions']}"
    return text


def main(arguments: list) -> int:
    out = Path(arguments[0])
    beside = Path(arguments[arguments.index("--beside") + 1]) if "--beside" in arguments else None
    rows, missing = rows_of(out, everything="--all" in arguments)
    made = {**figures(rows), "whole sets": whole_sets(out), "given and missed": given_and_missed(out), "not run": missing}
    before = json.loads((beside / "measure.json").read_text()) if beside else {}
    if "--all" not in arguments:
        (out / "measure.json").write_text(json.dumps(made, indent=1) + "\n")
    for title in ("by how it asks", "by the document's kind"):
        print(title)
        for name, now in made[title].items():
            if now["questions"]:
                print(line(name, now, before.get(title, {}).get(name) if before else None))
    print("every question of each run")
    for run, now in made["whole sets"].items():
        was = before.get("whole sets", {}).get(run)
        print(f"  {run:<30} {now['right']:>4} of {now['questions']}" + (f"      before: {was['right']} of {was['questions']}" if was else ""))
    if missing:
        print("not run: " + ", ".join(missing))
    was = before.get("given and missed") if before else None
    print(f"given the answer, and missed it: {sum(len(some) for some in made['given and missed'].values())}"
          + (f"      before: {sum(len(some) for some in was.values())}" if was is not None else ""))
    for run, some in made["given and missed"].items():
        print(f"  {run:<30} {', '.join(some)}")
    print("not right, or not found")
    for row in rows:
        if row["asks"] != "other" and (not row["right"] or row["found"] is False):
            print(f"  {row['run']} {row['number']} [{row['asks']}, {row['kind']}]" + ("  NOT FOUND" if row["found"] is False else "")
                  + "".join(f"\n      {what[:150]}" for what in row["failed"]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
