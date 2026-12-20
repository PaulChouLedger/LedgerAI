"""The two sets the summary report is measured by, and the score that counts a summary against them.

tools/simulate/business and tools/simulate/case each plant things in their documents (PLANTED in
make_documents.py), and tools/simulate/digest_score.py counts which of them a summary names and which
of its figures stand in no document. These hold the documents to their scripts, each planted thing to
the documents, and the score to what it says it counts. That the app's summary names them is only
shown by running it (the writing is not built yet, 19 December).
"""

import importlib.util
import re
import sys
from datetime import date
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SIMULATE = REPO / "tools" / "simulate"


def made(name: str):
    spec = importlib.util.spec_from_file_location(f"made_{name}_for_test", SIMULATE / name / "make_documents.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def score(monkeypatch):
    monkeypatch.syspath_prepend(str(SIMULATE))
    monkeypatch.delitem(sys.modules, "digest_score", raising=False)
    import digest_score
    return digest_score


def _one(score, path: Path) -> str:
    if path.suffix == ".xlsx":
        import openpyxl
        workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)
        rows = [" ".join("" if c is None else str(c) for c in row) for s in workbook.worksheets for row in s.iter_rows(values_only=True)]
        workbook.close()
        return "\n".join(rows)
    return path.read_text(encoding="utf-8")


@pytest.mark.parametrize("name", ["business", "case"])
def test_the_documents_are_what_the_script_writes(score, name, tmp_path):
    written = made(name).write(tmp_path)
    assert sorted(path.name for path in written) == sorted(path.name for path in (SIMULATE / name / "documents").iterdir()), \
        f"run tools/simulate/{name}/make_documents.py"
    for path in written:
        assert _one(score, path) == _one(score, SIMULATE / name / "documents" / path.name), \
            f"run tools/simulate/{name}/make_documents.py"


@pytest.mark.parametrize("name", ["business", "case"])
def test_each_planted_thing_rests_on_facts_of_its_own_documents(score, name):
    module = made(name)
    assert len(module.PLANTED) >= 5 and len({thing["id"] for thing in module.PLANTED}) == len(module.PLANTED)
    for thing in module.PLANTED:
        texts = [_one(score, SIMULATE / name / "documents" / document) for document in thing["in"]]
        for fact in thing["facts"]:
            assert any(fact in text for text in texts), (thing["id"], fact)


@pytest.mark.parametrize("name", ["business", "case"])
def test_saying_the_documents_again_names_nothing(score, name):
    """The last group of each is the finding, in words no document has."""
    documents = score.text_of_documents(SIMULATE / name / "documents")
    assert score.named(documents, made(name).PLANTED) == []


GOOD = {
    "business": """Harlow & Pike Café and Marston Dental Practice pay about forty days late on every invoice.
The Bakeslot booking software is paid twice each month, on two accounts.
Flour rose from 0.80 to 0.96 per kg, a fifth more.
The loan's payment on the 21st falls the week before Ferncastle Hotels, the largest customer, pays on the 28th.
Turnover grew from 412,600 to 462,100, up 12%.
From July to September more went out than came in: a loss for the quarter.""",
    "case": """Colin Ashby puts the man at 9.15 and Rosa Delgado at 10.05: the two witnesses disagree by fifty minutes.
A cinema receipt from his card ending 4471 at 21:32 places him across town, and it is not mentioned in any letter.
Mrs Ivy Penrose saw a man at the gate but gave no statement.
The charge says 2 March, but the police report says 3 March: the date is wrong.
The camera's recording is still outstanding.""",
}


@pytest.mark.parametrize("name", ["business", "case"])
def test_a_summary_that_brings_each_out_names_each(score, name):
    assert score.named(GOOD[name], made(name).PLANTED) == [thing["id"] for thing in made(name).PLANTED]


def test_a_figure_that_is_in_no_document_is_counted_and_one_worked_out_is_not(score):
    documents = score.text_of_documents(SIMULATE / "business" / "documents")
    assert score.not_in_documents(GOOD["business"], documents, worked_out=["12%"]) == []
    assert score.not_in_documents(GOOD["business"], documents) == ["12%"]
    assert score.not_in_documents("A loss of 13,170 in the quarter, and 4820 from Ferncastle.", documents) == ["13,170"]
    assert score.not_in_documents("4,820.00 and 4820 and 0.8 per kg", documents) == []


def test_small_numbers_are_not_figures(score):
    assert score.figures("3 days, 12 months, 28th, 2025, 1.5, 9,999 and 7%") == ["2025", "1.5", "9,999", "7%"]


def test_a_summary_is_scored_whole(score, tmp_path):
    summary = {"sections": [{"title": "What stands out", "text": GOOD["case"]}], "worked_out": [], "took_s": 1500}
    counted = score.score(summary, SIMULATE / "case")
    assert counted["named"] == [thing["id"] for thing in made("case").PLANTED] and counted["not_named"] == []
    assert counted["not_in_documents"] == [] and counted["took_s"] == 1500


# --- What is planted is as the scripts say ----------------------------------------------

def test_the_bakerys_planted_things_are_so():
    business = made("business")
    rows = re.findall(r"\| \d+ \| ([^|]+) \| (\S+) \| (\S+) \| (\S+) \|", business.FILES[business.INVOICES])
    days_late = {}
    for customer, _issued, due, paid in rows:
        days_late.setdefault(customer.strip(), []).append((date.fromisoformat(paid) - date.fromisoformat(due)).days)
    assert all(38 <= d <= 42 for d in days_late["Harlow & Pike Café"] + days_late["Marston Dental Practice"])
    assert all(d <= 0 for d in days_late["Ferncastle Hotels"] + days_late["Greyfield School"])
    assert business.FILES[business.CARD].count("Bakeslot booking") == 6
    up = float(business.FLOUR_PER_KG["2026"]) / float(business.FLOUR_PER_KG["2025"])
    assert round(up, 2) == 1.2
    grown = int(business.TURNOVER["2025"].replace(",", "")) / int(business.TURNOVER["2024"].replace(",", ""))
    assert round(grown, 2) == 1.12
    quarters = [sum(i - o for _m, i, o in business.MONTHS[q * 3:q * 3 + 3]) for q in range(4)]
    assert quarters[2] < 0 and all(q > 0 for n, q in enumerate(quarters) if n != 2)
    assert int(business.LOAN_DAY[:-2]) + 7 == int(business.LARGEST_PAYS_ON[:-2])


def test_the_cases_planted_things_are_so():
    case = made("case")
    files = case.FILES
    assert "9.15" in files[case.ASHBY] and "10.05" in files[case.DELGADO]
    assert "03/03/2026  21:32" in files[case.RECEIPT] and case.CARD in files[case.LETTERS]
    assert not re.search(r"cinema|receipt|fenwick", files[case.LETTERS], re.I), "nobody has used the receipt"
    assert "Penrose" in files[case.REPORT]
    assert not any("Penrose" in files[name] for name in (case.ASHBY, case.DELGADO)), "she gave no statement"
    assert "2 March 2026" in files[case.CHARGE]
    assert not any(re.search(r"\b2 March", text) for name, text in files.items() if name != case.CHARGE), \
        "only the charge says 2 March"
    assert "has not" in files[case.LETTERS] and "recording" in files[case.LETTERS]
