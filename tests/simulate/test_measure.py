"""Tests for tools/simulate/measure/: the fifty questions, the follow-ups and the script that counts a run.

The measure is what the ingest is built again by, a step at a time, so these hold it still: the
fifty are fifty and are in their sets, the follow-ups are what their script writes and rest on what
the documents say, and score.py counts a run as its top says. They run no model.

Run:  .venv/bin/python -m pytest tests/simulate/test_measure.py -q

Limit: that run.sh asks everything is only shown by running it (an hour, with the models).
"""

import importlib
import json
import re
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SIMULATE = REPO / "tools" / "simulate"
MEASURE = SIMULATE / "measure"


@pytest.fixture
def measure(monkeypatch):
    monkeypatch.syspath_prepend(str(MEASURE))
    for name in ("score", "make_follow_ups", "make_recall"):
        monkeypatch.delitem(sys.modules, name, raising=False)
    return importlib.import_module("score"), importlib.import_module("make_follow_ups")


def test_the_fifty_are_fifty_and_each_is_in_its_set(measure):
    score, _ = measure
    chosen = json.loads((MEASURE / "evalset.json").read_text())
    how = []
    for name in ("household", "whole", "chat", "expenses"):
        asked = score.questions_of(name)
        for number, way in chosen[name].items():
            assert number in asked, f"{name} {number}"
            assert score.how_it_asks(name, number, asked[number], chosen) == way
            how.append(way)
            source = asked[number].get("source")
            assert source is None or source in chosen["kinds"], source
    assert len(how) == 25
    things = score.questions_of("things")
    how += [score.how_it_asks("things", number, question, chosen) for number, question in things.items()]
    assert len(how) == 50 and {way: how.count(way) for way in score.FIFTY} == \
        {"lookup": 16, "summary": 10, "date": 13, "compare": 6, "negative": 5}
    # a question of a set that is not chosen is no part of the measure
    assert score.how_it_asks("household", "1", score.questions_of("household")["1"], chosen) is None
    # every document a counted question is about has a kind
    for question in things.values():
        for file in question.get("needs") or ([question["source"]] if "source" in question else []):
            assert file in chosen["kinds"], file


def test_the_follow_ups_are_what_their_script_writes(measure):
    score, made = measure
    how = []
    for name, conversations in made.FILES.items():
        assert (MEASURE / name).read_text() == made.written(name), "run tools/simulate/measure/make_follow_ups.py"
        documents = SIMULATE / score.RUNS[name[:-len(".json")]] / "documents"
        for conversation in conversations:
            # a conversation begins with something that stands alone, and what hangs on it does not come first
            assert conversation[0]["asks"] == "opening" and all(entry["asks"] != "opening" for entry in conversation[1:])
            # other things are asked before the first follow-up, or it hangs on the opening itself
            assert any(entry["asks"] == "follow_up" for entry in conversation)
            for entry in conversation:
                how.append(entry["asks"])
                if entry["asks"] == "apart":
                    assert entry["no_passages"] and "source" not in entry
                    continue
                assert (documents / entry["source"]).is_file(), entry["source"]
                assert entry["expect"] and "did not find|not find it" in entry["never"], entry["ask"]
                # what the answer must say is in the document it names (those that are plain text)
                if entry["source"].endswith((".md", ".txt")):
                    text = (documents / entry["source"]).read_text(encoding="utf-8").lower()
                    for any_of in entry["expect"]:
                        assert any(way.lower() in text for way in any_of), (entry["ask"], any_of)
        assert all(entry.get("user") == made.HESTER for conversation in conversations for entry in conversation) == (name == "follow_things.json")
    counted = {way: how.count(way) for way in score.FOLLOW}
    assert counted == {"follow_up": 31, "new_subject": 9, "opening": 10, "apart": 3}
    # a follow-up says nothing of the thing it is about by its name: none names a firm, a person or a document's subject
    follow_ups = [entry["ask"] for conversations in made.FILES.values() for conversation in conversations
                  for entry in conversation if entry["asks"] == "follow_up"]
    assert not [ask for ask in follow_ups if re.search(r"plumber|mortgage|Biscuit|sofa|washing|Tidewater|accountant|Pemberton|cargo|box", ask)]
    # ... and two of them come straight after something that is not about the documents
    after_other = [conversation[at + 1]["asks"] for conversations in made.FILES.values() for conversation in conversations
                   for at, entry in enumerate(conversation[:-1]) if entry["asks"] == "apart" and conversation[at + 1]["asks"] != "apart"]
    assert after_other == ["follow_up", "follow_up"]


def _report(folder: Path, results: list) -> None:
    folder.mkdir(parents=True)
    (folder / "report.json").write_text(json.dumps({"questions": results}))


def _result(number: str, files: list, ok: bool = True, first: float = 2.0, more: list = ()) -> dict:
    return {"number": number, "asked": "?", "passages": {"found": [{"file": file} for file in files]},
            "answer": {"text": "", "first_sentence_s": first},
            "checks": [{"what": "the answer says something", "ok": ok}, *more]}


def test_a_run_is_counted_by_how_each_question_asks(measure, tmp_path, capsys):
    score, _ = measure
    _report(tmp_path / "things", [
        _result("1.1", ["tidewater_joinery_profile.md"]),                                  # one thing, found and right
        _result("19.1", ["brackenfield_cycles_overview.md"], ok=False),                    # compared: one of the two it needs
        _result("23.1", ["cargo_box_agreement.md"])])                                      # not there: no document to find
    _report(tmp_path / "household", [
        _result("14", ["car_insurance.pdf"], first=4.0),                                   # one of the fifty
        _result("1", ["home_insurance_policy.pdf"], ok=False)])                            # not one of them
    _report(tmp_path / "follow_household", [
        _result("1.3", ["household_notes.txt"]),
        _result("1.4", ["jury_summons.pdf"], ok=False),                                    # the follow-up that lost its subject
        _result("4.3", [])])
    rows, missing = score.rows_of(tmp_path)
    assert missing == ["whole", "chat", "expenses", "follow_things", "recall_things"] and len(rows) == 7
    made = score.figures(rows)["by how it asks"]
    assert made["the fifty"] == {"questions": 4, "found": 2, "of": 3, "right": 3, "first_s": 2.0, "first_p90_s": 4.0}
    assert (made["lookup"]["right"], made["compare"]["found"], made["compare"]["right"], made["negative"]["of"]) == (2, 0, 0, 0)
    assert made["follow_up"] == {"questions": 1, "found": 0, "of": 1, "right": 0, "first_s": 2.0, "first_p90_s": 2.0}
    assert (made["new_subject"]["found"], made["apart"]["of"], made["apart"]["right"]) == (1, 0, 1)
    assert score.figures(rows)["by the document's kind"]["policy"]["questions"] == 1
    # every question of a run counts for its whole set, the measure's or not
    assert score.whole_sets(tmp_path)["household"] == {"questions": 2, "right": 1}
    assert len(score.rows_of(tmp_path, everything=True)[0]) == 8
    # what was given every document its answer draws on and was not answered right, in every run: the answer
    # was in front of her and was missed (the compared one was given one of its two, and is not of them)
    assert score.given_and_missed(tmp_path) == {"household": ["1"]}
    # the words of a passage that the entry names count for "found"
    named = _result("1.1", ["tidewater_joinery_profile.md"], more=[{"what": 'a passage with "Seven people" was found', "ok": False}])
    assert score.row_of("things", named, score.questions_of("things")["1.1"], "lookup", {})["found"] is False

    assert score.main([str(tmp_path)]) == 0
    first = capsys.readouterr().out
    assert "follow_household 1.4 [follow_up, notes]  NOT FOUND" in first and "not run: whole, chat, expenses, follow_things, recall_things" in first
    assert "given the answer, and missed it: 1\n  household                      1\n" in first
    assert json.loads((tmp_path / "measure.json").read_text())["whole sets"]["things"] == {"questions": 3, "right": 2}
    # ... and a later run is shown with these beside it
    later = tmp_path / "later"
    _report(later / "follow_household", [_result("1.4", ["household_notes.txt"])])
    assert score.main([str(later), "--beside", str(tmp_path)]) == 0
    assert re.search(r"follow_up +1 +found +1 of 1 +right +1 .*before: found 0 of 1, right 0 of 1", capsys.readouterr().out)


def test_another_files_questions_are_asked_of_a_scenarios_documents(monkeypatch):
    monkeypatch.syspath_prepend(str(SIMULATE))
    ask = importlib.import_module("ask")
    asked = ask.entries_of(SIMULATE / "household", {1}, MEASURE / "follow_household.json")
    assert [number for number, _question, _begins in asked] == ["1.1", "1.2", "1.3", "1.4", "1.5"]
    assert asked[3][1]["ask"] == "What is his number?" and [begins for *_rest, begins in asked] == [True, False, False, False, False]
    # the script that asks everything names the runs score.py counts
    script = (MEASURE / "run.sh").read_text()
    for run in ("household", "whole", "chat", "expenses", "things"):
        assert run in script
    assert 'ask "follow_$set"' in script and "--questions" in script and "score.py" in script
    assert "ask recall_things tools/simulate/things --questions tools/simulate/measure/recall_things.json" in script


def test_the_earlier_conversations_are_what_their_script_writes_and_are_counted(measure, tmp_path):
    """Conversations of one day, and what is asked of them a week later (make_recall.py)."""
    score, _ = measure
    made = importlib.import_module("make_recall")
    assert (MEASURE / "recall_things.json").read_text() == made.written("recall_things.json"), "run tools/simulate/measure/make_recall.py"
    documents = SIMULATE / score.RUNS["recall_things"] / "documents"
    entries = [entry for conversation in made.RECALL for entry in conversation]
    assert {way: [entry["asks"] for entry in entries].count(way) for way in score.RECALL} == {
        "asks_back": 5, "never_said": 1, "as_before": 5, "first_day": 4}
    # the first day comes first, and everything after it is asked a week later
    days = [entry["on"] for entry in entries]
    assert days == sorted(days) and set(days) == {made.THEN, made.LATER}
    assert all((entry["asks"] == "first_day") == (entry["on"] == made.THEN) for entry in entries)
    for entry in entries:
        assert entry["user"] == made.HESTER
        # what asks back must be given something of an earlier conversation, and what does not, nothing
        assert entry.get("earlier") == {"asks_back": True, "as_before": False}.get(entry["asks"]), entry["ask"]
        if "source" in entry:       # what the answer must say is in the document it names
            text = (documents / entry["source"]).read_text(encoding="utf-8").lower()
            assert all(any(way.lower() in text for way in any_of) for any_of in entry["expect"]), entry["ask"]
    # a figure that was read from a document on the first day is asked back, and must be found in the document again
    assert [entry["source"] for entry in entries if entry["asks"] == "asks_back" and "source" in entry] == [made.LETTER]
    # a run of it is counted by itself, and is no part of the fifty or the follow-ups
    _report(tmp_path / "recall_things", [_result("1.1", [made.LETTER]), _result("5.1", []), _result("8.1", [], ok=False),
                                         _result("9.1", []), _result("10.1", [made.PROFILE])])
    figures = score.figures(score.rows_of(tmp_path)[0])["by how it asks"]
    assert (figures["earlier conversations"]["questions"], figures["earlier conversations"]["right"]) == (5, 4)
    assert (figures["asks_back"]["right"], figures["asks_back"]["found"], figures["asks_back"]["of"]) == (1, 0, 1)
    assert figures["the fifty"]["questions"] == 0 and figures["the follow-ups' conversations"]["questions"] == 0
