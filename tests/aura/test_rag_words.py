"""Tests for the search by a question's own words (aura/rag/words.py).

It is run for real: no model is in it. How much it finds that the embedding
model does not is measured with tools/simulate/ask.py, not here.

Run:  .venv/bin/python -m pytest tests/aura/test_rag_words.py -q
"""

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "aura"))

from rag.words import Words, words_of      # noqa: E402


def passage(text, heading=""):
    return {"file": "paper.pdf", "heading": heading, "text": text}


def test_a_word_is_looked_up_in_small_letters_without_its_ending_and_the_common_ones_are_left_out():
    assert words_of("Who are the co-founders of the company?") == ["co", "founder", "company"]
    assert words_of("What is the excess on my policies?") == ["excess", "policy"]
    assert words_of("Is the boiler serviced?") == ["boiler", "servic"]
    assert words_of("The glass, and the class.") == ["glass", "class"], "a word that ends in ss is not a plural"
    assert words_of("Who is it?") == []


def test_a_name_written_as_one_word_is_looked_up_by_its_parts_as_well():
    assert sorted(words_of("LedgerAI")) == ["ai", "ledger", "ledgerai"]
    assert sorted(words_of("an ERC20 token")) == ["20", "erc", "erc20", "token"]
    assert words_of("Paris") == ["pari"] and words_of("paris") == ["pari"], "the same for the passage and the question"


def test_a_number_is_a_word_and_a_single_letter_is_not():
    assert words_of("Flat 4 b, 2749") == ["flat", "4", "2749"]


BIOGRAPHIES = [
    passage("Ann Reed is a leader in finance. As Co-Founder and Chief Financial Officer of Northwind, she sets its budget. "
            "She studied in Leeds.", "Founders & Advisors"),
    passage("Ann Reed is a leader in finance ...\nShe teaches at the university and holds two degrees.", "Founders & Advisors"),
    passage("Ben Ortiz is an engineer of twenty years. He leads the engineering of Northwind as Head of Engineering.",
            "Founders & Advisors"),
    passage("The token is the backbone of the system.", "Tokens"),
]


def test_a_passage_scores_by_its_best_sentence():
    scores = Words(BIOGRAPHIES).scores("Who are the co-founders of Northwind?")
    assert scores.argmax() == 0, "the one sentence that has co-founder and the company's name"
    assert scores[0] > scores[2] > 0, "the company's name alone counts for less"
    assert scores[3] == 0, "none of the question's words"


def test_a_sentence_with_the_words_counts_the_same_in_a_long_passage_as_in_a_short_one():
    sentence = "As Co-Founder and Chief Financial Officer of Northwind, she sets its budget."
    filler = " ".join(f"Sentence number {number} is about something else entirely." for number in range(30))
    scores = Words([passage(sentence), passage(f"{filler} {sentence} {filler}")]).scores("Who is the co-founder of Northwind?")
    assert scores[0] == scores[1] > 0


def test_the_heading_a_passage_stands_under_counts_as_one_of_its_sentences():
    """A list under a heading: the items have the answer and the heading has the question's words."""
    listed = passage("Financial modelling\nRisk forecasting\nMarket intelligence", "Management Applications")
    scores = Words([listed, passage("The system is used by many.", "Overview")]).scores("What are the management applications?")
    assert scores[0] > 0 and scores[1] == 0


def test_the_first_sentence_of_a_paragraph_at_the_head_of_its_later_piece_is_not_counted_twice():
    """A later piece of a long paragraph begins with the paragraph's first sentence, cut short: that
    sentence is the first piece's, and the later piece is not found for its words."""
    scores = Words(BIOGRAPHIES).scores("Who is a leader in finance?")
    assert scores[0] > 0 and scores[1] == 0


def test_a_name_said_as_two_words_finds_it_written_as_one_and_the_other_way():
    written_as_one = [passage("NorthWind was founded in Leeds."), passage("The wind blew from the north.")]
    scores = Words(written_as_one).scores("Where was North Wind founded?")
    assert scores[0] > scores[1]
    written_as_two = [passage("North Wind makes boilers."), passage("The boiler is in the cellar.")]
    assert Words(written_as_two).scores("What does NorthWind make?")[0] > 0


def test_a_rare_word_counts_for_more_than_one_every_passage_has():
    passages = [passage(f"Northwind opened office number {number}.") for number in range(8)] + [passage("The founder of it left.")]
    scores = Words(passages).scores("Who is the founder of Northwind?")
    assert scores.argmax() == 8


def test_nothing_is_found_for_a_question_without_words_or_among_no_passages():
    assert Words(BIOGRAPHIES).scores("Who is it?").tolist() == [0, 0, 0, 0]
    assert Words([]).scores("Who is the founder?").tolist() == []
    assert Words([passage("")]).scores("Who is the founder?").tolist() == [0]
