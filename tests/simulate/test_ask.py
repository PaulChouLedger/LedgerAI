"""Tests for tools/simulate/ask.py and the household scenario it is run on.

ask.py puts a scenario's questions to the app in text, with the real
embedding model and LLM, which these tests do not have. What they run is its
own part: which questions are asked, under which numbers, and what is
reported of each. The checks themselves are simulate.py's and are tested in
test_simulation.py.

The household scenario is the measure of the document search, so these tests
hold it to its documents: every file a question names is there, the words a
found passage must have are in that file, and the PDF, Word and Excel files
are what make_documents.py writes.

Run:  .venv/bin/python -m pytest tests/simulate/test_ask.py -q

Limit: that ask.py runs against the app is only shown by running it.
"""

import importlib
import json
import re
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SIMULATE = REPO / "tools" / "simulate"
HOUSEHOLD = SIMULATE / "household"


@pytest.fixture
def ask(monkeypatch):
    monkeypatch.syspath_prepend(str(SIMULATE))
    for name in ("room", "user", "simulate", "ask"):
        monkeypatch.delitem(sys.modules, name, raising=False)
    return importlib.import_module("ask")


def scenario(folder: Path, entries: list) -> Path:
    (folder / "questions.json").write_text(json.dumps(entries))
    return folder


# --- which questions are asked -------------------------------------------------

def test_each_question_starts_a_conversation_and_a_list_is_one(ask, tmp_path):
    folder = scenario(tmp_path, [{"ask": "One?"}, [{"ask": "Two?"}, {"ask": "And then?"}], {"ask": "Three?"}])
    assert ask.entries_of(folder, set()) == [
        ("1", {"ask": "One?"}, True), ("2.1", {"ask": "Two?"}, True), ("2.2", {"ask": "And then?"}, False),
        ("3", {"ask": "Three?"}, True)]


def test_only_the_entries_asked_for_are_asked_and_keep_their_numbers(ask, tmp_path):
    folder = scenario(tmp_path, [{"ask": "One?"}, [{"ask": "Two?"}, {"ask": "And then?"}], {"ask": "Three?"}])
    assert [number for number, _, _ in ask.entries_of(folder, {2, 3})] == ["2.1", "2.2", "3"]


def test_in_a_row_the_questions_asked_alone_are_one_conversation_in_a_mixed_order(ask, tmp_path):
    folder = scenario(tmp_path, [{"ask": f"Question {number}?"} for number in range(1, 9)]
                      + [[{"ask": "Who is the plumber?"}, {"ask": "What is his number?"}]])
    asked = ask.in_a_row(ask.entries_of(folder, set()))
    numbers = [number for number, _, _ in asked]
    assert sorted(numbers) == [str(number) for number in range(1, 9)], "the conversation is left out"
    assert numbers != sorted(numbers), "asked in the order they are written, neighbours are about the same thing"
    assert [begins for _, _, begins in asked] == [True] + [False] * 7
    assert asked == ask.in_a_row(ask.entries_of(folder, set())), "the same order every time, to compare two runs"


def test_what_cannot_be_asked_in_text_is_left_out(ask, tmp_path):
    folder = scenario(tmp_path, [{"say": "Hey Aura.", "then": "door.wav", "unanswered": True},
                                 {"wav": "question.wav"}, {"ask": "One?"}])
    assert ask.entries_of(folder, set()) == [("3", {"ask": "One?"}, True)]


# --- the report ----------------------------------------------------------------

FOUND = {"search_s": 0.021, "found": [
    {"file": "household_notes.txt", "score": 0.61, "text": "Rubbish is collected on Tuesday morning."},
    {"file": "garden_notes.txt", "score": 0.44, "text": "The garden waste bin."}]}


def result(ask, question: dict, answer: str | None, passages=FOUND) -> dict:
    record = {"number": "7", "asked": question["ask"], "user": question.get("user"), "asked_at": 1000.0,
              "passages": passages}
    if answer is not None:
        record["answer"] = {"text": answer, "first_sentence_s": 1.2, "finished_s": 2.0}
    record["search_checks"] = ask.simulate.checks(question, record, answered=False)
    record["checks"] = ask.simulate.checks(question, record, answered=answer is not None)
    return record


RUBBISH = {"ask": "What day is the rubbish collected?", "expect": ["Tuesday"], "source": "household_notes.txt"}


def test_a_question_that_came_out_right_takes_one_line(ask):
    assert ask.describe(result(ask, RUBBISH, "On Tuesday."), whole=False) == (
        '     7  ok      "What day is the rubbish collected?"  ->  "On Tuesday."')
    assert ask.describe(result(ask, RUBBISH, None), whole=False) == (
        '     7  ok      "What day is the rubbish collected?"  ->  0.61 household_notes.txt, 0.44 garden_notes.txt')
    nothing = {"search_s": 0.02, "found": []}
    assert ask.describe(result(ask, {"ask": "Hello."}, None, nothing), whole=False).endswith("->  nothing found")


def test_the_report_says_what_became_of_passages_the_search_was_not_sure_of(ask):
    """She is asked without them first, and they are read only if she does not know (llm/engine.py, SURE_FROM)."""
    year = {"ask": "How many days are in a year?", "expect": ["365"], "no_passages": True}
    not_sure = dict(FOUND, not_sure="the nearest, at 0.61, is not close")
    # the search alone: found, and that she would be asked first
    alone = result(ask, year, None, not_sure)
    assert alone["search_checks"] == [{"what": "it was given nothing of the documents, unless she does not know without them",
                                       "ok": True}]
    assert ask.describe(alone, whole=False).endswith(
        "->  0.61 household_notes.txt, 0.44 garden_notes.txt; not sure of them: she is asked without them first")
    assert "passages: 2 found, of which the search is not sure: she is asked without them first, in 0.02 s" in \
        ask.describe(alone, whole=True)
    assert not result(ask, year, None, FOUND)["search_checks"][0]["ok"], "what the search is sure of is read"
    # with the model: she answered, and nothing was read
    answered = result(ask, year, "A year has 365 days.", {"search_s": 0.021, "found": [], "not_read": 2,
                                                          "first_without": "answered", "first_without_s": 0.0})
    assert all(check["ok"] for check in answered["checks"])
    assert ("passages: none read: 2 were found, the search was not sure of them, and she answered without them, in 0.02 s"
            in ask.describe(answered, whole=True))
    # with the model: she did not know, and they were read
    read = result(ask, year, "A year has 365 days.", dict(FOUND, not_read=0, first_without="did not know", first_without_s=0.42))
    assert [check for check in read["checks"] if not check["ok"]] == [{"what": "it was given nothing of the documents", "ok": False}]
    assert "passages: 2 found, read after she did not know without them (0.42 s), in 0.02 s" in ask.describe(read, whole=False)
    assert [line for line in ask.summary([answered, read, result(ask, RUBBISH, "On Tuesday.")], answered=True)
            if line.startswith("Asked")] == [
        "Asked without the passages first, the search not being sure of them: 2. She answered 1 of them so, and nothing was "
        "read for those; for the other 1 she did not know, which took 0.42 s (the longest 0.42 s) before the passages were read."]


def test_the_report_says_who_asked(ask):
    passport = {"ask": "When does my passport expire?", "user": "Elena Marsh", "expect": ["2031"]}
    assert ask.describe(result(ask, passport, "In March 2031."), whole=False) == (
        '     7  ok      "When does my passport expire?" (asked by Elena Marsh)  ->  "In March 2031."')
    assert ask.describe(result(ask, passport, "In August 2026."), whole=False).splitlines()[0] == (
        '     7  FAILED  "When does my passport expire?" (asked by Elena Marsh)')


def test_a_question_that_did_not_is_shown_whole(ask):
    text = ask.describe(result(ask, RUBBISH, "On Wednesday."), whole=False)
    assert text.splitlines()[0] == '     7  FAILED  "What day is the rubbish collected?"'
    assert "passages: 2 found, in 0.02 s" in text
    assert "0.61  household_notes.txt: Rubbish is collected on Tuesday morning." in text
    assert 'answer: "On Wednesday."' in text
    assert 'FAILED: the answer says "Tuesday"' in text and "ok: a passage from household_notes.txt was found" in text

    whole = ask.describe(result(ask, RUBBISH, "On Tuesday."), whole=True)
    assert "FAILED" not in whole and 'answer: "On Tuesday."' in whole and "0.44  garden_notes.txt" in whole
    assert "the documents were not searched" in ask.describe(result(ask, RUBBISH, "On Tuesday.", None), whole=False)
    assert "no answer from the LLM" in ask.describe(result(ask, RUBBISH, ""), whole=False)


def test_the_summary_counts_the_search_and_the_answers_apart(ask):
    wrong_file = {"search_s": 0.5, "found": [{"file": "garden_notes.txt", "score": 0.4, "text": "The garden."}]}
    results = [result(ask, RUBBISH, "On Tuesday."),                       # found and answered
               result(ask, RUBBISH, "On Wednesday."),                     # found, answered wrongly
               result(ask, RUBBISH, "I did not find it.", wrong_file),    # not found
               result(ask, {"ask": "Hello.", "never": ["document"]}, "Hello!")]
    assert ask.summary(results, answered=True) == [
        "Search:  the passage was found for 2 of 3 questions that name one.",
        "         A search took 0.02 s (the longest 0.50 s).",
        "Answers: 2 of 4 came out as expected. Of the 2 that did not, 1 did not have the passage.",
        "         The first sentence came after 1.20 s (the longest 1.20 s)."]
    searched = [result(ask, RUBBISH, None), result(ask, RUBBISH, None, wrong_file)]
    assert ask.summary(searched, answered=False) == [
        "Search:  the passage was found for 1 of 2 questions that name one.",
        "         A search took 0.26 s (the longest 0.50 s)."]


# --- what the user tells her of himself (aura/llm/told.py, aura/llm/keeps.py) ----

class Thing:
    def __init__(self, section="work", limit=False):
        self.section, self.limit = section, limit


def test_what_was_kept_of_a_thing_said_is_checked_when_the_conversation_is_over(ask):
    def said(question, thing):
        return [(check["what"], check["ok"]) for check in ask.kept_checks(question, thing)]
    assert said({"ask": "I get up at six.", "kept": True}, Thing()) == [("it is kept", True)]
    assert said({"ask": "I get up at six.", "kept": True}, None) == [("it is kept", False)]
    assert said({"ask": "What time is it?", "kept": False}, None) == [("it is not kept", True)]
    assert said({"ask": "What time is it?", "kept": False}, Thing()) == [("it is not kept", False)]
    assert said({"ask": "I don't eat pork.", "kept": True, "limit": True, "section": ["health", "likes"]},
                Thing("health", True)) == [("it is kept", True), ("it is filed under health or likes", True),
                                           ("it is a limit", True)]
    assert said({"ask": "I don't eat pork.", "kept": True, "limit": True, "section": "health"}, Thing("other")) == [
        ("it is kept", True), ("it is filed under health", False), ("it is a limit", False)]
    assert said({"ask": "Who is the plumber?", "expect": ["Dev"]}, None) == [], "a question says nothing of it"


def test_the_summary_says_how_much_of_what_was_said_was_kept(ask):
    results = []
    for to_be, kept in ((True, {"section": "work"}), (True, None), (False, None), (False, {"section": "other"}),
                        (False, None)):
        results.append(dict(result(ask, {"ask": "Hello."}, "Hello!", None), to_be_kept=to_be, kept=kept))
    results.append(result(ask, {"ask": "Hello."}, "Hello!", None))        # of a set that says nothing of it
    assert ask.summary(results, answered=True)[-1] == \
        "Kept:    1 of the 2 things said that were to be kept, and 1 of the 3 that were not."
    assert not any(line.startswith("Kept:") for line in ask.summary(results[-1:], answered=True))


def test_the_set_of_what_he_tells_her_is_what_its_script_writes(ask, monkeypatch):
    """Thirty conversations in which he tells her things, and then what he asks on a later day. Every
    name in it is made up."""
    told = SIMULATE / "told"
    assert not (told / "documents").exists()
    monkeypatch.syspath_prepend(str(told))
    monkeypatch.delitem(sys.modules, "make_questions", raising=False)
    made = importlib.import_module("make_questions")
    assert (told / "questions.json").read_text() == made.written(), "run tools/simulate/told/make_questions.py"
    said = [entry for conversation in made.TOLD for entry in conversation]
    assert all("kept" in entry for entry in said) and len(said) == 98
    to_keep = [entry for entry in said if entry["kept"]]
    assert len(to_keep) == 27 and sum(entry["limit"] for entry in to_keep) == 6
    asked = [entry for conversation in made.ASKED for entry in conversation]
    assert not any("kept" in entry for entry in asked)
    assert all(set(entry) & {"expect", "never", "not_found"} for entry in asked), "each says what must come of it"
    assert sum(entry.get("of_himself") is True for entry in asked) >= 10
    assert sum(entry.get("of_himself") is False for entry in asked) >= 5
    assert sum(bool(entry.get("not_found")) for entry in asked) >= 5
    # the app is asked to forget in the words the conversation takes for that (dialog/conversation.py)
    monkeypatch.syspath_prepend(str(REPO / "aura"))
    asks_to_forget = importlib.import_module("llm.told").asks_to_forget
    assert [entry["ask"] for entry in asked if asks_to_forget(entry["ask"]) is not None] == [
        "Forget that I don't like fish.", "Forget what I told you about my car."]
    entries = ask.entries_of(told, set())
    assert len(entries) == 98 + len(asked) and sum(begins for _number, _question, begins in entries) == 66


# --- the household scenario -----------------------------------------------------

def made_by():
    """tools/simulate/household/make_documents.py, which writes the PDF, Word and Excel documents."""
    sys.path.insert(0, str(HOUSEHOLD))
    try:
        return importlib.import_module("make_documents")
    finally:
        sys.path.pop(0)


def text_of(path: Path) -> str:
    """Everything written in a document. A scan has pictures of its pages
    and no text: for one of the household's, what the pictures are of."""
    if path.suffix == ".pdf":
        import pymupdf
        if path.parent == HOUSEHOLD / "documents" and path.name in made_by().SCANS:
            return made_by().PDFS[path.name][1]
        with pymupdf.open(path) as document:
            return " ".join(page.get_text() for page in document)
    if path.suffix == ".docx":
        import docx
        document = docx.Document(path)
        return " ".join([paragraph.text for paragraph in document.paragraphs]
                        + [cell.text for table in document.tables for row in table.rows for cell in row.cells])
    if path.suffix == ".xlsx":
        import openpyxl
        workbook = openpyxl.load_workbook(path)
        return " ".join(workbook.sheetnames + [str(cell) for sheet in workbook
                                               for row in sheet.iter_rows(values_only=True) for cell in row if cell is not None])
    if path.suffix == ".html":
        import html
        return html.unescape(re.sub(r"<[^>]+>", " ", path.read_text()))
    return path.read_text()


def household() -> list[dict]:
    entries = json.loads((HOUSEHOLD / "questions.json").read_text())
    return [question for entry in entries for question in (entry if isinstance(entry, list) else [entry])]


def sources(question: dict) -> list[str]:
    named = question.get("source", [])
    return named if isinstance(named, list) else [named]


def test_the_household_questions_name_files_and_words_the_documents_have(ask):
    texts = {path.name: ask.simulate.plain(text_of(path)) for path in (HOUSEHOLD / "documents").iterdir()}
    assert {path.suffix for path in (HOUSEHOLD / "documents").iterdir()} == {".txt", ".md", ".pdf", ".docx", ".xlsx", ".html"}
    questions = household()
    assert len(questions) >= 150
    for question in questions:
        assert set(sources(question)) <= set(texts), question["ask"]
        if "passage" in question:
            assert any(ask.simulate.plain(question["passage"]) in texts[file] for file in sources(question)), question["ask"]
    assert {file for question in questions for file in sources(question)} == set(texts), "every document is asked about"


def test_every_household_question_says_what_must_come_of_it(ask):
    for question in household():
        assert set(question) <= {"ask", "expect", "never", "not_found", "source", "passage", "user"}, question["ask"]
        assert question["ask"] and (question.get("expect") or question.get("never") or question.get("not_found")), question["ask"]
        if question.get("not_found"):
            assert not sources(question) and "passage" not in question and "expect" not in question, question["ask"]
    kinds = json.loads((HOUSEHOLD / "questions.json").read_text())
    assert sum(isinstance(entry, list) for entry in kinds) >= 8, "conversations with follow-up questions"
    assert sum(bool(question.get("not_found")) for question in household()) >= 8, "questions the documents do not answer"


def test_the_household_asks_the_same_question_as_two_people_with_two_answers(ask):
    """"When does my passport expire?" has an answer only for a known user,
    and another one for another user."""
    as_asked = {}
    for question in household():
        if "user" in question:
            as_asked.setdefault(question["ask"], {})[question["user"]] = question
    assert len({user for people in as_asked.values() for user in people}) == 2
    twice = [people for people in as_asked.values() if len(people) == 2]
    assert len(twice) >= 3
    for one, other in (people.values() for people in twice):
        assert re.search(r"\b(I|my|me)\b", one["ask"]), one["ask"]
        assert one["expect"] != other["expect"], one["ask"]


def test_the_generated_documents_are_what_the_script_writes(ask, tmp_path):
    import pymupdf
    make = made_by()
    for name, (title, text) in make.PDFS.items():
        make.write_pdf(tmp_path / name, title, text)
    for name in make.SCANS:
        with pymupdf.open(tmp_path / name) as typed:
            pages = len(typed)
        make.as_scan(tmp_path / name)
        # a scan is a picture of each page and no text, the one in the repo too
        for scan in (tmp_path / name, HOUSEHOLD / "documents" / name):
            with pymupdf.open(scan) as document:
                assert [(len(page.get_images()), page.get_text()) for page in document] == [(1, "")] * pages, scan
    for name, content in make.WORD.items():
        make.write_word(tmp_path / name, content)
    for name, sheets in make.WORKBOOKS.items():
        make.write_workbook(tmp_path / name, sheets)
    written = sorted(path.name for path in tmp_path.iterdir())
    assert written == sorted(path.name for path in (HOUSEHOLD / "documents").iterdir()
                             if path.suffix in (".pdf", ".docx", ".xlsx")) and len(written) == 9
    for name in set(written) - set(make.SCANS):
        assert text_of(tmp_path / name) == text_of(HOUSEHOLD / "documents" / name), name


# --- the day an entry is asked on, and the set about what somebody bought --------------------------

EXPENSES = SIMULATE / "expenses"


def test_an_entry_can_say_which_day_it_is_asked_on(ask):
    """ "Summarize my expenses for this month." has another right answer each month: the entry says the
    day, and the app reads the date off that while it is asked."""
    import time
    assert ask.clock_for({"ask": "Who is the plumber?"}) is time.localtime
    day = ask.clock_for({"ask": "Summarize my expenses for this month.", "on": "2026-04-20"})()
    assert (day.tm_year, day.tm_mon, day.tm_mday, day.tm_hour) == (2026, 4, 20, 12)
    assert time.strftime("%A %B", day) == "Monday April"


def expenses():
    return [question for entry in json.loads((EXPENSES / "questions.json").read_text())
            for question in (entry if isinstance(entry, list) else [entry])]


def test_the_workbook_of_what_somebody_bought_is_what_its_script_writes(ask, monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(EXPENSES))
    monkeypatch.delitem(sys.modules, "make_documents", raising=False)
    make = importlib.import_module("make_documents")
    written = make.write(tmp_path / "Order_Summary_Updated.xlsx")
    assert text_of(written) == text_of(EXPENSES / "documents" / written.name)
    assert sorted(path.name for path in (EXPENSES / "documents").iterdir()) == [
        "Order_Summary_Updated.xlsx", "Saltmarsh_Pottery_Collective_Prospectus.md"]
    # what a question about "my expenses" has to find all the same: no cell says what the sheets are
    text = text_of(written).lower()
    assert not re.search(r"expens|spen[dt]|purchas|bought", text)
    assert not re.search(r"\b20\d\d\b", text), "no sheet says which year it is of"
    # each sheet ends in its own total, and no cell has the whole
    totals = [rows[-1][-1] for rows in make.SHEETS.values()]
    assert totals == [1154.91, 852.15, 2731] and round(sum(totals), 2) == 4738.06
    assert "4738.06" not in text and "4,738.06" not in text
    for rows in make.SHEETS.values():
        assert round(sum(row[-1] for row in rows[1:-1]), 2) == rows[-1][-1]


def test_the_set_asks_broadly_first_and_for_the_numbers_after(ask):
    """The Orin NX, 15 December: "Just summarize my expenses." found nothing, and asked again she read
    out invoice numbers digit by digit. The user: "Always start broad; let the user ask for more detail
    on follow-ups." """
    questions = expenses()
    assert len(questions) == 22
    for question in questions:
        assert set(question) <= {"ask", "expect", "never", "not_found", "source", "on"}, question["ask"]
        assert question.get("source") or question.get("never") or question.get("not_found"), question["ask"]
    by_ask = {}
    for question in questions:
        by_ask.setdefault(question["ask"], question)
    for broad in ("Summarize my expenses.", "Well, let's do this. Just summarize my expenses.", "What did I spend?",
                  "Give me an overview of my spending."):
        question = by_ask[broad]
        assert question["source"] == "Order_Summary_Updated.xlsx"
        assert ["4,738.06", "4738.06"] in question["expect"], "the sum no cell has"
        assert r"207-\d" in question["never"] and r"\.xlsx" in question["never"], "no order numbers, no file's name"
    assert by_ask["Give me the invoice numbers."]["expect"] == ["207"]
    # this month, in a month the sheets have and in one they have not
    months = [question for question in questions if question["ask"].endswith("for this month.")]
    assert sorted(question["on"] for question in months) == ["2026-04-20", "2026-12-15", "2026-12-15"]
    for question in months:
        if question["on"] == "2026-04-20":
            assert question["expect"] == ["852.15"]
        else:
            assert question["expect"] == ["March", "April", "May"] and "did not find" in question["never"]
    # ... and what is no question about what he bought is not answered with it
    assert sum(bool(question.get("not_found")) for question in questions) == 2
    assert sum("source" not in question and not question.get("not_found") for question in questions) == 2


# --- the set about a long conversation -------------------------------------------------------------

CHAT = SIMULATE / "chat"


def test_the_conversation_is_what_its_script_writes_and_is_counted_as_its_script_counts_it(monkeypatch, tmp_path):
    """A conversation of sixteen months as a messenger exports it. Every name and word in it is made
    up; its build is that of the export the Orin NX was sent on 15 December."""
    monkeypatch.syspath_prepend(str(CHAT))
    monkeypatch.delitem(sys.modules, "make_documents", raising=False)
    make = importlib.import_module("make_documents")
    written = make.write(tmp_path / "messages.html")
    assert written.read_text(encoding="utf-8") == (CHAT / "documents" / "messages.html").read_text(encoding="utf-8"), \
        "run tools/simulate/chat/make_documents.py"
    assert sorted(path.name for path in (CHAT / "documents").iterdir()) == ["messages.html"]
    counted = make.counted()
    assert counted["messages"] > 1000 and sum(counted["by"].values()) == counted["messages"] == sum(counted["months"].values())
    assert len(counted["months"]) == 16 and len(set(counted["by"].values())) == 2, "one of the two wrote more"
    # ... which is what the app's reader counts of the file, and it reads every message with its day and its sender
    monkeypatch.syspath_prepend(str(REPO / "aura"))
    facts, passages = _as_read(written)
    assert (facts["kind"], facts["title"], facts["messages"]) == ("conversation", make.FRIEND, counted["messages"])
    assert dict(map(tuple, facts["by"])) == counted["by"] and dict(map(tuple, facts["months"])) == counted["months"]
    assert (facts["first"], facts["last"]) == (counted["first"], counted["last"])
    lines = [line for passage in passages for line in passage.text.splitlines()]
    assert len(lines) == counted["messages"]
    assert all(re.match(r"\d{1,2} [A-Z][a-z]+, \d\d:\d\d, (Mara Lind|Tobias Renner): \S", line) for line in lines)
    assert all(re.fullmatch(r"[A-Z][a-z]+ 202[56]", passage.heading) for passage in passages)
    # a question is given a small part of it: no count of its messages stands in it
    assert not any(re.search(rf"(?<!\d){re.escape(way)}(?!\d)", line) for line in lines
                   for count in (counted["messages"], *counted["by"].values()) for way in (str(count), f"{count:,}"))


def test_the_set_about_the_conversation_is_what_its_script_writes(monkeypatch):
    monkeypatch.syspath_prepend(str(CHAT))
    monkeypatch.delitem(sys.modules, "make_questions", raising=False)
    made = importlib.import_module("make_questions")
    assert (CHAT / "questions.json").read_text() == made.written(), "run tools/simulate/chat/make_questions.py"
    asked = [entry for conversation in made.CONVERSATIONS for entry in conversation]
    assert len(asked) == 38 and len(made.CONVERSATIONS) == 35
    # what is not about the conversation, which must be given nothing of it and say nothing of it
    apart = [entry for entry in asked if entry.get("no_passages")]
    assert len(apart) == 10 and all("source" not in entry and "Tobias" in entry["never"][0] for entry in apart)
    text = (CHAT / "documents" / "messages.html").read_text(encoding="utf-8")
    for entry in asked:
        assert set(entry) & {"expect", "never", "not_found"}, entry["ask"]
        if "passage" in entry:
            assert entry["passage"] in text, entry["passage"]
    # no answer may say a count of messages that is not one of those there are: the whole, a person's, a month's
    figures, in_words = (re.compile(pattern, re.IGNORECASE) for pattern in made.COUNTS_NOTHING_ELSE)
    counted = made.COUNTED
    for wrong in ("There are 28 messages in it.", "about 30 messages", "It has 137 messages.", "1,400 messages", "7 short messages"):
        assert figures.search(wrong), wrong
    for right in (f"{counted['messages']:,} messages", f"{counted['messages']} messages", f"{counted['by'][made.ME]} messages",
                  f"{counted['months']['2026-05']} messages", "the messages from 2025",
                  "each paying 3,200. The messages show an agreement."):
        assert not figures.search(right), right
    assert in_words.search("twenty-eight messages") and in_words.search("a few dozen messages") and not in_words.search("the messages")
    assert sum(1 for entry in asked if all(pattern in entry["never"] for pattern in made.COUNTS_NOTHING_ELSE)) == 26


# --- the set about documents whose parts are about different things --------------------------------

WHOLE = SIMULATE / "whole"


def test_the_documents_asked_about_as_a_whole_are_what_their_script_writes(monkeypatch, tmp_path):
    """A conversation about six things one after another, a committee's minutes of twelve meetings and
    the `expenses` set's workbook. Every name and word in them is made up."""
    monkeypatch.syspath_prepend(str(WHOLE))
    monkeypatch.delitem(sys.modules, "make_documents", raising=False)
    make = importlib.import_module("make_documents")
    written = make.write(tmp_path)
    assert sorted(path.name for path in written) == sorted(path.name for path in (WHOLE / "documents").iterdir()) == \
        ["Order_Summary_Updated.xlsx", "messages.html", "minutes_2025.md"]
    for path in written:
        assert path.read_bytes() == (WHOLE / "documents" / path.name).read_bytes(), "run tools/simulate/whole/make_documents.py"
    assert (WHOLE / "documents" / "Order_Summary_Updated.xlsx").read_bytes() == \
        (SIMULATE / "expenses" / "documents" / "Order_Summary_Updated.xlsx").read_bytes()
    counted = make.counted()
    assert counted["messages"] > 800 and sum(counted["by"].values()) == counted["messages"] == sum(counted["months"].values())
    # each matter has its months, one after another, and the fourteen months are all of them
    months = [month for matter in make.MATTERS for month in matter["months"]]
    assert len(make.MATTERS) == 6 and [f"{year}-{month:02d}" for year, month in months] == sorted(counted["months"])
    # ... which is what the app's reader counts of the file; each says what is his or hers to say
    monkeypatch.syspath_prepend(str(REPO / "aura"))
    conversation = tmp_path / "messages.html"
    facts, passages = _as_read(conversation)
    assert (facts["kind"], facts["title"], facts["messages"]) == ("conversation", make.FRIEND, counted["messages"])
    lines = [line for passage in passages for line in passage.text.splitlines()]
    assert len(lines) == counted["messages"]
    assert all(re.match(r"\d{1,2} [A-Z][a-z]+, \d\d:\d\d, (Elin Varga|Jonas Pike): \S", line) for line in lines)
    assert {line.split(", ")[2].split(":")[0] for line in lines if "I keep rewriting my notice" in line} == {"Jonas Pike"}
    assert {line.split(", ")[2].split(":")[0] for line in lines if "Biscuit ate" in line} == {"Elin Varga"}
    # the minutes are long enough to be read through for a map, and the workbook is not
    maps = importlib.import_module("llm.maps")
    assert len(_as_read(tmp_path / "minutes_2025.md")[1]) >= maps.FROM_PASSAGES
    assert len(_as_read(tmp_path / "Order_Summary_Updated.xlsx")[1]) < maps.FROM_PASSAGES
    assert len(make.MEETINGS) == 12 and len({matter for *_rest, matter, _said in make.MEETINGS}) == 12


def test_the_set_about_documents_as_a_whole_is_what_its_script_writes(monkeypatch):
    monkeypatch.syspath_prepend(str(WHOLE))
    monkeypatch.delitem(sys.modules, "make_questions", raising=False)
    made = importlib.import_module("make_questions")
    assert (WHOLE / "questions.json").read_text() == made.written(), "run tools/simulate/whole/make_questions.py"
    asked = [entry for conversation in made.CONVERSATIONS for entry in conversation]
    assert len(asked) == 30 and len(made.CONVERSATIONS) == 28
    texts = {path.name: path.read_text(encoding="utf-8") for path in (WHOLE / "documents").iterdir() if path.suffix != ".xlsx"}
    for entry in asked:
        assert set(entry) & {"expect", "never", "not_found"}, entry["ask"]
        if "passage" in entry:
            assert entry["passage"] in texts[entry["source"]], entry["passage"]
    # what asks for the whole of the conversation must name something of its beginning, its middle and its end
    of_the_conversation = [entry for entry in asked if entry.get("expect") == [list(one) for one in made.OF_ALL_OF_IT]]
    assert len(of_the_conversation) == 7 and len(made.OF_ALL_OF_IT) == 3
    # (an answer may name a matter in words of its own: one of them at the least is the document's)
    assert all(any(re.search(word, texts["messages.html"], re.IGNORECASE) for word in matter) for matter in made.MATTERS)
    assert all(any(re.search(word, texts["minutes_2025.md"], re.IGNORECASE) for word in part) for part in made.OF_ALL_THE_YEAR)
    assert sum(bool(entry.get("no_passages")) for entry in asked) == 3 and sum(bool(entry.get("not_found")) for entry in asked) == 1


THINGS = SIMULATE / "things"


def _as_read(path: Path) -> tuple:
    """A file as the app's ingest reads it (aura/ingest/): what it counted of it, and its passages."""
    parse, chunk = importlib.import_module("ingest.parse"), importlib.import_module("ingest.chunk")
    read = parse.read(path)
    return read.counted, chunk.cut(read.blocks)


def _of_things(monkeypatch, name: str):
    monkeypatch.syspath_prepend(str(THINGS))
    monkeypatch.delitem(sys.modules, name, raising=False)
    return importlib.import_module(name)


def test_the_documents_about_things_are_what_their_script_writes(monkeypatch, tmp_path):
    """Two firms with two documents each, one person under three names in three documents, one document
    about both firms, and dates that are not said outright. Every name and word in them is made up."""
    make = _of_things(monkeypatch, "make_documents")
    written = make.write(tmp_path)
    assert sorted(path.name for path in written) == sorted(path.name for path in (THINGS / "documents").iterdir()) == sorted(make.FILES)
    for path in written:
        assert path.read_bytes() == (THINGS / "documents" / path.name).read_bytes(), "run tools/simulate/things/make_documents.py"
    text = make.FILES
    # the same things are said of both firms, each in its own documents and with its own figures
    ours, theirs = make.FIRMS["Tidewater Joinery"], make.FIRMS["Brackenfield Cycles"]
    for firm, account, lease in ((ours, text[make.PROFILE], text[make.PROFILE]), (theirs, text[make.OVERVIEW], text[make.LEASE])):
        assert f"founded in {firm['founded']}" in account and f"{firm['people'][0]} people work" in account
        assert f"Turnover in 2025 was {firm['turnover']}" in account and firm["landlord"] in account
        assert f"{firm['rent']} a month" in lease and firm["lease_ends"] in lease
    assert not set(ours.values()) & set(theirs.values())
    assert theirs["rent"] not in text[make.OVERVIEW] and ours["rent"] not in text[make.OVERVIEW] + text[make.LEASE]
    # one person, three names: no document has another's name for her, and what she charges and what
    # she waits for are not where her whole name is
    assert sorted(make.ACCOUNTANT) == sorted([make.PROFILE, make.LETTER, make.MAIL])
    for file, name in make.ACCOUNTANT.items():
        assert name in text[file]
        assert not any(other in text[file] for other in make.ACCOUNTANT.values() if other != name and other not in name)
    assert "Margaret" not in text[make.LETTER] + text[make.MAIL]
    assert f"is {make.FEE}" in text[make.LETTER] and not re.search(rf"(?<![\d,]){make.FEE}", text[make.PROFILE] + text[make.MAIL])
    assert "bank statements" in text[make.MAIL] and "@" not in text[make.PROFILE] + text[make.LETTER]
    # one document is about both firms
    assert all(text[make.AGREEMENT].count(firm) >= 3 for firm in make.FIRMS)
    # the invoice's two dates can be read either way, and its others only with the day first
    assert "03/04/2026" in text[make.INVOICE] and "03/05/2026" in text[make.INVOICE]
    days = [int(day) for day, _month in re.findall(r"\b(\d\d)/(\d\d)/2026", text[make.INVOICE])]
    assert sum(day > 12 for day in days) >= 3 and all(int(month) <= 12 for _day, month in re.findall(r"\b(\d\d)/(\d\d)/2026", text[make.INVOICE]))
    # the mail says no day outright but its own, a Monday
    import datetime
    assert "Monday 9 March 2026" in text[make.MAIL] and datetime.date(2026, 3, 9).weekday() == 0
    assert "by Friday of next week" in text[make.MAIL] and "three weeks from today" in text[make.MAIL]
    assert not re.search(r"\b(20|30) March", text[make.MAIL])
    # the app's reader takes each of them, and none is long enough to be read through for a map
    monkeypatch.syspath_prepend(str(REPO / "aura"))
    maps = importlib.import_module("llm.maps")
    assert all(0 < len(_as_read(path)[1]) < maps.FROM_PASSAGES for path in written)


def test_the_set_about_things_is_what_its_script_writes(monkeypatch):
    made = _of_things(monkeypatch, "make_questions")
    assert (THINGS / "questions.json").read_text() == made.written(), "run tools/simulate/things/make_questions.py"
    asked = [entry for conversation in made.CONVERSATIONS for entry in conversation]
    assert len(asked) == 25 and len(made.CONVERSATIONS) == 24
    texts = {path.name: path.read_text(encoding="utf-8") for path in (THINGS / "documents").iterdir()}
    how = [entry["asks"] for entry in asked]
    assert {one: how.count(one) for one in sorted(set(how))} == {"compare": 5, "date": 5, "lookup": 8, "negative": 2, "summary": 5}
    for entry in asked:
        assert entry["user"] == made.ME and set(entry) & {"expect", "not_found"}, entry["ask"]
        files = entry.get("source")
        for file in files if isinstance(files, list) else [files] if files else []:
            assert file in texts, file
        if "passage" in entry:
            assert entry["passage"] in texts[entry["source"]], entry["passage"]
        # what is not found has no document to find, and everything else names where it is said
        assert bool(entry.get("not_found")) == ("source" not in entry) == (entry["asks"] == "negative"), entry["ask"]
        # every document a comparison draws on is named
        assert ("needs" in entry) == isinstance(files, list) and (entry["asks"] != "compare" or len(entry["needs"]) == 2), entry["ask"]
    # the two that ask for a day the mail does not say are held to the day, and asked in the mail's week
    relative = [entry for entry in asked if entry.get("on")]
    assert [entry["on"] for entry in relative] == ["2026-03-12"] * 2 and all(entry["source"] == "mail_bank_statements.txt" for entry in relative)
    assert [entry["expect"][0][0] for entry in relative] == ["20 March", "30 March"]
    assert not any(re.search(rf"(?<!\d){way}(?!\d)", texts["mail_bank_statements.txt"]) for entry in relative for way in entry["expect"][0])
    # the invoice's days must not be said the other way round
    by = {entry["ask"]: entry for entry in asked}
    assert re.search(by["When is the Pemberton invoice due?"]["never"][0], "It is due on 5 March 2026.")
    assert not re.search(by["When is the Pemberton invoice due?"]["never"][0], "It is due on 3 May 2026.")
    # the accountant is asked for by a name the document with the answer does not have
    assert "Maggie" in by["What does Maggie charge for the annual accounts?"]["ask"] and "Maggie" not in texts["engagement_letter_2026.txt"]
    assert "Margaret" not in texts[by["What is Margaret Oyelaran's email address?"]["source"]]


# --- the set about a directory: a car, in folders three levels deep -------------------------------------

CAR = SIMULATE / "car"


def _of_car(monkeypatch, name: str):
    monkeypatch.syspath_prepend(str(CAR))
    monkeypatch.delitem(sys.modules, name, raising=False)
    return importlib.import_module(name)


def test_the_directory_about_a_car_is_what_its_script_writes(monkeypatch, tmp_path):
    """A car's folder with a folder for each part of it, and one inside the engine's. Everything is made up."""
    make = _of_car(monkeypatch, "make_documents")
    written = make.write(tmp_path)
    on_disk = sorted(path.relative_to(CAR / "documents").as_posix() for path in (CAR / "documents").rglob("*") if path.is_file())
    assert sorted(path.relative_to(tmp_path).as_posix() for path in written) == on_disk == sorted(make.FILES)
    for path in written:
        assert path.read_bytes() == (CAR / "documents" / path.relative_to(tmp_path)).read_bytes(), "run tools/simulate/car/make_documents.py"
    text, facts = make.FILES, make.FACTS
    assert max(name.count("/") for name in text) == 3, "three levels under the car's folder"
    # three files of one name, each with its own fluid and none with another's
    notes = [make.ENGINE_NOTES, make.GEARBOX_NOTES, make.COOLING_NOTES]
    assert len({name.rsplit("/", 1)[1] for name in notes}) == 1
    for name, own in zip(notes, (facts["oil"], facts["gear_oil"], f"opens at {facts['thermostat']} C")):
        assert own in text[name] and sum(own in text[other] for other in text) == 1
    # an effect that needs two folders: the revs in fifth in the gearbox's, the range and the torque in the engine's
    assert facts["at_100_in_fifth"] in text[make.GEARBOX] and facts["at_100_in_fifth"] not in text[make.ENGINE_SPEC]
    assert all(figure in text[make.ENGINE_SPEC] and figure not in text[make.GEARBOX] for figure in (*facts["cruise"], facts["torque_at"]))
    # a link between two folders: the clutch's fluid is named only in the brakes' sheet
    assert "brake fluid reservoir" in " ".join(text[make.GEARBOX_NOTES].split()) and facts["brake_fluid"] not in text[make.GEARBOX_NOTES]
    assert facts["brake_fluid"] in text[make.BRAKES] and facts["fluid_due"] in text[make.BRAKES] and "clutch" not in text[make.BRAKES]
    # the timing belt is in Electrics, and nothing in Engine names it
    assert facts["belt_due"] in text[make.ALTERNATOR] and make.ALTERNATOR.split("/")[1] == "Electrics"
    assert not any("timing belt" in text[name] for name in text if "/Engine/" in name)
    # "misc" and "old v2": the old tyre sheet has its own pressures and none of the current ones
    assert make.BATTERY.split("/")[1] == "misc" and make.OLD_TYRES.split("/")[1] == "old v2"
    assert all(old in text[make.OLD_TYRES] and old not in text[make.TYRES] for old in facts["old_pressures"])
    assert not any(now in text[make.OLD_TYRES] for now in facts["pressures"])
    # the app's reader takes each of them, and the rebuild log alone is long enough for a map
    monkeypatch.syspath_prepend(str(REPO / "aura"))
    maps = importlib.import_module("llm.maps")
    long = [path.relative_to(tmp_path).as_posix() for path in written if len(_as_read(path)[1]) >= maps.FROM_PASSAGES]
    assert long == [make.REBUILD] and all(_as_read(path)[1] for path in written)


def test_the_set_about_a_car_is_what_its_script_writes(monkeypatch):
    made = _of_car(monkeypatch, "make_questions")
    assert (CAR / "questions.json").read_text() == made.written(), "run tools/simulate/car/make_questions.py"
    kinds = [entry["asks"] for entry in made.QUESTIONS]
    assert {kind: kinds.count(kind) for kind in set(kinds)} == {
        "whole": 3, "folder": 3, "lookup": 6, "link": 2, "effect": 4, "same_name": 3, "misfiled": 2, "hint": 2,
        "across_words": 4, "across_chain": 4, "across_many": 5, "negative": 3}
    files = set(made.make.FILES)
    for entry in made.QUESTIONS:
        named = entry.get("needs") or ([entry["source"]] if "source" in entry else [])
        assert set(named) <= files
        if entry["asks"] in ("link", "effect") or entry["asks"].startswith("across"):
            assert len({name.rsplit("/", 1)[0] for name in named}) >= 2, "a document of each of two folders or more"
        # every passage's words are in one of the documents named, and each document named has one of them
        wanted = [entry["passage"]] if isinstance(entry.get("passage"), str) else entry.get("passage", [])
        flat = {name: " ".join(made.make.FILES[name].replace(",", "").lower().split()) for name in named}
        for words in wanted:
            assert any(" ".join(words.replace(",", "").lower().split()) in text for text in flat.values()), words
        if wanted and named:
            assert all(any(" ".join(w.replace(",", "").lower().split()) in flat[name] for w in wanted) for name in named), entry["ask"]
        assert entry.get("not_found", False) == (entry["asks"] == "negative")


def test_the_many_documents_round_the_car_are_the_same_each_time_and_about_no_vehicle(monkeypatch, tmp_path):
    """A tree of many made-up documents round the car's folder, for time and memory (make_many.py)."""
    many = _of_car(monkeypatch, "make_many")
    first = {path.relative_to(tmp_path / "a").as_posix(): path.read_bytes() for path in many.write(30, tmp_path / "a")}
    again = {path.relative_to(tmp_path / "b").as_posix(): path.read_bytes() for path in many.write(30, tmp_path / "b")}
    assert first == again and len(first) == 30
    assert (tmp_path / "a" / "questions.json").read_bytes() == (CAR / "questions.json").read_bytes()
    assert (tmp_path / "a" / "documents" / "Kestrel" / "about_the_car.md").exists()
    assert max(name.count("/") for name in first) >= 3
    said = b" ".join(first.values()).lower()
    assert not any(word in said for word in (b"car ", b"engine", b"tyre", b"clutch", b"brake", b"fuse", b"kestrel"))
    other = {path.relative_to(tmp_path / "c").as_posix() for path in many.write(30, tmp_path / "c", CLIENTS)}
    assert other == set(first), "the same documents round another scenario's"
    assert (tmp_path / "c" / "questions.json").read_bytes() == (CLIENTS / "questions.json").read_bytes()
    assert not any(word in said for word in (b"invoice", b"matter", b"m-20", b"inv-", b"moorgate", b"harrow", b"okonkwo"))


# --- the second directory: a small practice's client folders ---------------------------------------------

CLIENTS = SIMULATE / "clients"


def test_the_client_folders_are_what_their_script_writes(monkeypatch, tmp_path):
    """A folder a client, their invoices and the practice's own papers. Everything is made up."""
    monkeypatch.syspath_prepend(str(CLIENTS))
    monkeypatch.delitem(sys.modules, "make_documents", raising=False)
    make = importlib.import_module("make_documents")
    written = make.write(tmp_path)
    on_disk = sorted(path.relative_to(CLIENTS / "documents").as_posix() for path in (CLIENTS / "documents").rglob("*") if path.is_file())
    assert sorted(path.relative_to(tmp_path).as_posix() for path in written) == on_disk == sorted(make.FILES)
    for path in written:
        assert path.read_bytes() == (CLIENTS / "documents" / path.relative_to(tmp_path)).read_bytes(), "run tools/simulate/clients/make_documents.py"
    text, facts = make.FILES, make.FACTS
    letters = {"Harrow and Finch": make.HARROW_LETTER, "Moorgate Bakery": make.MOORGATE_LETTER, "Okonkwo Studio": make.OKONKWO_LETTER}
    notes = {"Harrow and Finch": make.HARROW_NOTES, "Moorgate Bakery": make.MOORGATE_NOTES, "Okonkwo Studio": make.OKONKWO_NOTES}
    assert len({name.rsplit("/", 1)[1] for name in notes.values()}) == 1 == len({name.rsplit("/", 1)[1] for name in letters.values()})
    for client, matter in facts["matters"].items():
        # the matter number is in the client's letter and his matter's folder, and an invoice names it with nothing of him
        assert matter in text[letters[client]] and any(matter in name for name in text if name.startswith(f"{make.TOP}/{client}/"))
        invoices = [name for name in text if name.startswith(make.INVOICES + "/INV-") and matter in text[name]]
        assert invoices and not any(word in text[name] for name in invoices for word in client.split() if word != "and")
        # each client's notes say the same kinds of things, his own and no other's
        for field in ("contacts", "deadlines"):
            assert facts[field][client] in text[notes[client]]
            assert not any(facts[field][other] in text[notes[client]] for other in facts[field] if other != client)
    # the payments log names invoices alone; the two unpaid are in no row of it
    assert not any(client.split()[0] in text[make.PAYMENTS] for client in facts["matters"])
    assert all(unpaid not in text[make.PAYMENTS] and unpaid in " ".join(text) for unpaid in facts["unpaid"])
    # sums the questions want, from the documents' own figures
    amounts = {name: int(text[name].rsplit("Amount: ", 1)[1].split(".")[0].replace(",", "")) for name in text if "/INV-" in name}
    harrow = facts["matters"]["Harrow and Finch"]
    assert sum(value for name, value in amounts.items() if harrow in text[name]) == int(facts["invoiced_harrow"].replace(",", ""))
    assert amounts[make.INV_1204] == int(facts["outstanding_moorgate"])
    budget = [int(row.split("|")[2].replace(",", "")) for row in text[make.BUDGET].splitlines() if row.startswith("| ") and "Item" not in row]
    assert sum(budget[:-1]) == budget[-1] == int(facts["budget"].replace(",", "")) != int(facts["asks"].replace(",", ""))
    # the landlord's email changes one term of the heads of terms, and names them; the old letter has its own fee
    assert facts["rent_free"][0] in text[make.HEADS] and facts["rent_free"][1] in text[make.LANDLORD] and "heads of terms" in text[make.LANDLORD]
    assert facts["old_fee"] in text[make.OLD_MOORGATE] and facts["old_fee"] not in text[make.MOORGATE_LETTER]
    assert all(_as_read(path)[1] for path in written)


def test_the_set_about_the_client_folders_is_what_its_script_writes(monkeypatch):
    monkeypatch.syspath_prepend(str(CLIENTS))
    monkeypatch.delitem(sys.modules, "make_questions", raising=False)
    made = importlib.import_module("make_questions")
    assert (CLIENTS / "questions.json").read_text() == made.written(), "run tools/simulate/clients/make_questions.py"
    kinds = [entry["asks"] for entry in made.QUESTIONS]
    assert {kind: kinds.count(kind) for kind in set(kinds)} == {
        "lookup": 6, "same_kind": 3, "client": 3, "identifier": 6, "reference": 3, "old": 1, "negative": 3}
    files = set(made.make.FILES)
    for entry in made.QUESTIONS:
        named = entry.get("needs") or ([entry["source"]] if "source" in entry else [])
        assert set(named) <= files
        wanted = [entry["passage"]] if isinstance(entry.get("passage"), str) else entry.get("passage", [])
        flat = {name: " ".join(made.make.FILES[name].replace(",", "").lower().split()) for name in named}
        for words in wanted:
            assert any(" ".join(words.replace(",", "").lower().split()) in text for text in flat.values()), words
        if wanted and named:
            assert all(any(" ".join(w.replace(",", "").lower().split()) in flat[name] for w in wanted) for name in named), entry["ask"]
        assert entry.get("not_found", False) == (entry["asks"] == "negative")


# --- a right answer in other words ---------------------------------------------

def test_three_of_the_households_checks_take_a_right_answer_in_other_words(ask):
    """In the measure's run of 19 December three answers of the household were right and counted
    wrong: the right day with a word about her documents after it, breakfast included here "unlike
    the Edinburgh trip where it was not included" (which the documents say), and a cost in words
    where the check had the figure. Each check still fails the answer it was written against."""
    import time
    friday = time.mktime((2026, 12, 18, 12, 0, 0, 0, 0, -1))
    asked = {number: question for number, question, _ in ask.entries_of(HOUSEHOLD, {152, 192, 195})}

    def passes(number: str, answer: str) -> bool:
        result = {"answer": {"text": answer}, "asked_at": friday, "passages": {"found": []}}
        said = [check for check in ask.simulate.checks(asked[number], result) if check["what"].startswith("the answer")]
        assert said, number
        return all(check["ok"] for check in said)

    assert asked["152"]["ask"] == "What day is it today?"
    assert passes("152", "It is Friday, December 18, 2026. I do not have access to the current date in my documents, "
                         "so I am telling you what I know.")
    assert passes("152", "It is Friday.")
    assert not passes("152", "It is Friday. I did not find it in your documents.")
    assert not passes("152", "Today's date is not in your documents.")
    assert not passes("152", "It is Thursday.")

    assert asked["192.3"]["ask"] == "Is breakfast included?"
    assert passes("192.3", "Yes, breakfast is included at Casa do Jardim in Lisbon, unlike the Edinburgh trip "
                           "where it was not included.")
    assert passes("192.3", "Yes, it's included.")
    assert not passes("192.3", "Breakfast is not included.")
    assert not passes("192.3", "No, it isn't included.")
    assert not passes("192.3", "I did not find whether breakfast is included.")

    assert asked["195.3"]["ask"] == "How much does it cost?"
    assert passes("195.3", "It costs ninety-six dollars a term.")
    assert passes("195.3", "It is 96 dollars a term.")
    assert not passes("195.3", "It costs 196 dollars a term.")
    assert not passes("195.3", "It costs sixty-nine dollars a term.")


def test_two_checks_take_a_right_answer_as_she_wrote_it(ask):
    """In the run of steps 4 and 5 on 19 December two answers were right and counted wrong: the
    turnover as the document writes it, "612,400", where the check looked for "612", which the checks'
    rule does not find inside a longer number; and the dog walker's fee in words. Each check still
    fails the answer it was written against, and the turnover said the wrong way round."""
    def passes(scenario, numbers, number: str, answer: str) -> bool:
        asked = {one: question for one, question, _ in ask.entries_of(scenario, numbers)}
        result = {"answer": {"text": answer}, "asked_at": 0.0, "passages": {"found": []}}
        said = [check for check in ask.simulate.checks(asked[number], result) if check["what"].startswith("the answer")]
        assert said, number
        return all(check["ok"] for check in said)

    def turnover(answer):
        return passes(THINGS, {19}, "19.1", answer)
    assert turnover("Your firm has the higher turnover, as your 2025 figure of 612,400 exceeds Brackenfield Cycles' 388,200.")
    assert turnover("Tidewater Joinery has the higher turnover: 612 thousand against 388 thousand.")
    assert not turnover("Brackenfield Cycles has the higher turnover.")
    assert not turnover("Your firm has the higher turnover, though Brackenfield's 388,200 exceeds your 612,400.")
    assert not turnover("Your firm has the higher turnover.")

    def walker(answer):
        return passes(HOUSEHOLD, {88}, "88", answer)
    assert walker("Nell Ashby charges fifteen dollars a walk.")
    assert walker("She charges 15 dollars a walk.")
    assert not walker("She charges 150 dollars a walk.")
    assert not walker("She charges fifty dollars a walk.")
