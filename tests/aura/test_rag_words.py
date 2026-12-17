"""Tests for the search by a question's own words (aura/rag/words.py).

It is run for real: no model is in it. How much it finds that the embedding
model does not is measured with tools/simulate/ask.py, not here.

Run:  .venv/bin/python -m pytest tests/aura/test_rag_words.py -q
"""

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "aura"))

from rag import words as words_module       # noqa: E402
from rag.words import Words, words_of      # noqa: E402


def passage(text, heading=""):
    return {"file": "paper.pdf", "heading": heading, "text": text}


def test_a_word_is_looked_up_in_small_letters_without_its_ending_and_the_common_ones_are_left_out():
    assert words_of("Who are the co-founders of the company?") == ["co", "founder", "company"]
    assert words_of("What is the excess on my policies?") == ["excess", "policy"]
    assert words_of("Is the boiler serviced?") == ["boiler", "servic"]
    assert words_of("The glass, and the class.") == ["glass", "class"], "a word that ends in ss is not a plural"
    assert words_of("Who is it?") == []


def test_a_word_is_the_same_with_and_without_its_last_e_and_what_is_left_of_a_common_word_is_left_out():
    """ "What did I agree to do?" had no word in common with minutes that say what "was agreed"."""
    assert words_of("What did I agree to do?") == ["agre"] == words_of("It was agreed.")
    assert words_of("Is breakfast included?") == ["breakfast", "includ"]
    assert words_of("The price includes breakfast.") == ["pric", "includ", "breakfast"]
    assert words_of("the service of the boiler") == ["servic", "boiler"], "as in 'Is the boiler serviced?'"
    assert words_of("Whats the number?") == ["number"], "'whats', as Whisper writes it, is 'what'"
    assert words_of("What is its use?") == ["use"], "a word of three letters keeps its e"


def test_without_the_rule_a_word_keeps_its_last_e(monkeypatch):
    monkeypatch.setattr(words_module, "FINAL_E_OFF", False)
    assert words_of("What did I agree to do?") == ["agree"] and words_of("It was agreed.") == ["agre"]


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


def test_what_the_heading_has_of_the_question_is_added_to_the_best_sentence(monkeypatch):
    """What a sentence says of somebody and what the heading says they all are count together: of two
    passages with the same sentence, the one under the heading that has the question's words is first,
    and it scores more than its sentence or its heading alone."""
    sentence = "She keeps the books of Northwind."
    under, elsewhere, heading_alone = (passage(sentence, "The founders"), passage(sentence, "Offices"),
                                       passage("The weather was fine.", "The founders"))
    scores = Words([under, elsewhere, heading_alone]).scores("Which founders keep the books?")
    assert scores[0] > scores[1] > 0 and scores[0] > scores[2] > 0
    assert scores[0] == pytest.approx(scores[1] + scores[2])


FOUNDED = [
    passage("Ann Reed is a leader in finance. As Co-Founder and Chief Financial Officer of Northwind, she sets its budget."),
    passage("Dan Moss keeps the books. Before that he founded Southgate, which he sold in 2019."),
    passage("The token is the backbone of the system."),
]


@pytest.mark.parametrize("question", ["Who founded Northwind?", "Who co-founded Northwind?"])
def test_a_questions_verb_also_finds_the_one_who_does_it(question, monkeypatch):
    """Seen on the Orin NX on 14 December: "Who co-founded Ledger AI?" named three of the four. The paper
    says "Co-Founder" of each and "founded" of a company one of them had before, and to the words those
    were two words: the passage about the earlier company was the best one."""
    scores = Words(FOUNDED).scores(question)
    assert scores.argmax() == 0, "the co-founder of the company asked about, over whoever founded another"
    assert scores[1] > 0 and scores[2] == 0
    monkeypatch.setattr(words_module, "DOER_COUNTS", 0.0)
    assert Words(FOUNDED).scores("Who founded it?").argmax() == 1, "as it was: the word itself alone"


def test_the_one_who_does_it_also_finds_what_is_done_and_the_word_itself_counts_for_more():
    passages = [passage("Ben Ortiz advises Northwind on its works."), passage("Cara Lund is an advisor to Northwind."),
                passage("The boiler is in the cellar.")]
    scores = Words(passages).scores("Who is an advisor?")
    assert scores[1] > scores[0] > 0 and scores[2] == 0
    scores = Words(passages).scores("Who advises?")
    assert scores[0] > scores[1] > 0, "half as much for the other form (DOER_COUNTS)"
    assert words_module.DOER_COUNTS == 0.5


def test_a_short_word_is_not_taken_for_what_somebody_does():
    """ "use" and "user", "own" and "owner", "pay" and "paper" """
    passages = [passage("The user types a name."), passage("The owner has a key."), passage("The paper is long.")]
    assert Words(passages).scores("What do I use it for?").tolist() == [0, 0, 0]
    assert Words(passages).scores("Do I own it or pay for it?").tolist() == [0, 0, 0]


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



# --- how much of a question the passages have ------------------------------------

PAPER = [
    passage("Ann Reed is a leader in finance. She is a Co-Founder of Northwind and keeps its books. "
            "She studied in Leeds.", "Founders & Advisors"),
    passage("Ben Ortiz is an engineer of twenty years. He leads the engineering of Northwind as Head of Engineering.",
            "Founders & Advisors"),
    passage("The token is the backbone of the system. Its capital is raised in two rounds.", "Tokens"),
    passage("Northwind opened an office in Leeds.", "Offices"),
]


def test_a_passage_that_has_every_word_of_a_question_has_all_of_it():
    share = Words(PAPER).share("Who are the co-founders of Northwind?")
    assert share[0] == pytest.approx(1.0), "co, founder and the company's name, in its text"
    assert 0 < share[3] < share[1] < 1, "the company's name alone; with its heading's 'Founders', more"
    assert share[2] == 0
    assert Words(PAPER).share("How is the capital raised?")[2] == pytest.approx(1.0), "over two of its sentences"


def test_the_words_need_not_stand_in_one_sentence_and_the_heading_counts():
    """Unlike the score by words, which is of the best sentence: here it is whether the documents speak of
    the thing at all."""
    words = Words([passage("The fee is paid in March. Nothing else is due.", "Car insurance")])
    assert words.share("When is the car insurance fee due?")[0] == pytest.approx(1.0)


def test_a_word_no_passage_has_is_the_rarest_there_can_be():
    """ "capital" is in the paper, about money. That is little of a question about Australia."""
    share = Words(PAPER).share("What is the capital of Australia?")
    assert share.argmax() == 2 and 0 < share[2] < 0.5
    assert Words(PAPER).share("What is the capital of the token?")[2] == pytest.approx(1.0)


def test_what_is_said_with_no_word_of_the_documents_has_nothing_of_them():
    for said in ("Thank you.", "That's not very helpful.", "What's your favorite color?", "Who is it?", ""):
        assert Words(PAPER).share(said).tolist() == [0, 0, 0, 0], said
    assert Words([]).share("Who is the founder?").tolist() == []
    assert Words([passage("")]).share("Who is the founder?").tolist() == [0]


def test_the_one_who_does_it_counts_for_what_is_done():
    assert Words(PAPER).share("Who founded Northwind?")[0] == pytest.approx(1.0)


# --- whether a question's rare words stand together ------------------------------

def a_household():
    """Two hundred passages, every one with "paid" and "month" in it, and one about the television licence."""
    passages = [passage(f"The bill of month {number} was paid in full.", "Bills") for number in range(199)]
    passages.insert(57, passage("The television licence is 174 pounds 50 and is paid by direct debit.", "Licences"))
    return Words(passages)


def test_two_words_few_passages_have_standing_in_one_passage_are_counted():
    """Asked about that passage, whatever the embedding model makes of it."""
    assert a_household().rare_together("How much is the television licence?", 0.02, 3) == 2
    assert a_household().rare_together("How much is the television?", 0.02, 3) == 1


def test_a_word_many_passages_have_is_not_counted():
    """ "paid" and "month" are in every one: what anybody may say."""
    household = a_household()
    assert household.rare_together("Is it paid every month?", 0.02, 3) == 0
    assert household.rare_together("Is the licence paid every month?", 0.02, 3) == 1
    assert household.rare_together("Is it paid every month?", 1.0, 3) == 2, "with every passage counting as few"


def test_a_few_passages_always_count_as_few():
    """Among a dozen passages two in a hundred is none: `least` of them count as few all the same."""
    assert Words(PAPER).rare_together("Who founded Northwind in Leeds?", 0.02, 3) == 3, "the first has all three"
    assert Words(PAPER).rare_together("Who founded Northwind in Leeds?", 0.02, 1) == 0


def test_words_of_different_passages_are_not_together():
    assert Words(PAPER).rare_together("Is the engineer in Leeds?", 0.02, 3) == 1
    assert Words(PAPER).rare_together("Is the token raised in Leeds?", 0.02, 3) == 2, "the token and raised, in one"


def test_the_one_who_does_it_counts_for_what_is_done_among_the_rare_words_too():
    """ "founded" is in no passage, and "Co-Founder" and the heading's "Founders" are."""
    assert Words(PAPER).rare_together("Who founded it?", 0.02, 3) == 1
    assert Words(PAPER).rare_together("Who founded and engineered it?", 0.02, 3) == 2, "the second passage has both"


def test_nothing_is_rare_in_what_has_no_words_or_among_no_passages():
    for said in ("Thank you.", "Who is it?", "", "What is the boiling point of water?"):
        assert Words(PAPER).rare_together(said, 0.02, 3) == 0, said
    assert Words([]).rare_together("Who is the founder?", 0.02, 3) == 0
    assert Words([passage("")]).rare_together("Who is the founder?", 0.02, 3) == 0
