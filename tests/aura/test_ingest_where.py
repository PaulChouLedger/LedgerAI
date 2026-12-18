"""Tests for aura/ingest/where.py: where in a document a passage's words stand, and which of its
sentences an answer rests on.

The cases are those of tests/aura/test_rag_where.py, which the code before it was held to.

The embedding model is stood in for as in test_rag_index.py: a text's vector says which words it
has. How often the real model names the sentence a set of questions expects is measured with
tools/simulate/ask.py, not here.

Run:  .venv/bin/python -m pytest tests/aura/test_ingest_where.py -q
"""

import re
import sys
import zlib
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "aura"))

from ingest import where                    # noqa: E402
from ingest.records import Found            # noqa: E402
from ingest.where import Sentence           # noqa: E402


def words_vector(texts: list) -> np.ndarray:
    vectors = np.zeros((len(texts), 256), np.float32)
    for row, text in enumerate(texts):
        for word in re.findall(r"[a-z0-9]+", text.lower()):
            vectors[row, zlib.crc32(word.encode()) % 256] += 1
    return vectors / np.maximum(np.linalg.norm(vectors, axis=1, keepdims=True), 1e-9)


SUPPLY = Found("whitepaper.pdf", "Token supply",
               "The token is the mainstay of the ecosystem. It is built on ERC-20.\n"
               "● 2,718,281,828 tokens (a round number)\n"
               "Team allocation 12.25%", 0.71,
               parts=((0, 19, 1, 1), (67, 19, 2, 1), (107, 19, 3, 1)))
FOUNDER = Found("whitepaper.pdf", "Founders",
                "privately chartered exchange. Before that, he was a trader at Harbour Trust.\nHe gives talks.", 0.66,
                parts=((0, 23, 2, 4), (77, 24, 1, 1)))


def test_every_sentence_of_a_passage_has_its_page_its_paragraph_and_its_number():
    assert where.sentences(SUPPLY) == [
        Sentence("whitepaper.pdf", "Token supply", 19, 1, 1, "The token is the mainstay of the ecosystem."),
        Sentence("whitepaper.pdf", "Token supply", 19, 1, 2, "It is built on ERC-20."),
        Sentence("whitepaper.pdf", "Token supply", 19, 2, 1, "● 2,718,281,828 tokens (a round number)"),
        Sentence("whitepaper.pdf", "Token supply", 19, 3, 1, "Team allocation 12.25%")]


def test_a_passage_that_begins_inside_a_paragraph_counts_on_from_the_sentence_it_begins_with():
    """A long paragraph is cut into several passages; the second begins with, or inside, a later sentence."""
    assert [(sentence.page, sentence.paragraph, sentence.sentence) for sentence in where.sentences(FOUNDER)] == [
        (23, 2, 4), (23, 2, 5), (24, 1, 1)]


def test_a_sentence_says_its_place_in_words():
    assert where.sentences(SUPPLY)[2].place() == "page 19, paragraph 2, sentence 1"
    assert Sentence("notes.txt", "", None, 4, 2, "The code is 2749.").place() == "paragraph 4, sentence 2"


def test_where_a_passage_stands_is_said_in_a_few_words_for_the_log():
    assert where.span(SUPPLY) == "page 19, paragraphs 1 to 3"
    assert where.span(FOUNDER) == "pages 23 to 24"
    assert where.span(Found("notes.txt", "", "The code is 2749.", 0.5, parts=((0, None, 7, 1),))) == "paragraph 7"
    assert where.span(Found("policy.pdf", "", "The code is 2749.", 0.5, parts=((0, 2, 7, 1),))) == "page 2, paragraph 7"
    assert where.span(Found("old.txt", "", "The code is 2749.", 0.5)) == ""


def test_an_answer_rests_on_the_sentence_that_says_what_it_says():
    [(first, score), (second, lower)] = where.said_in("The total supply is 2,718,281,828 tokens.", [FOUNDER, SUPPLY],
                                                      words_vector, most=2)
    assert (first.page, first.paragraph, first.sentence) == (19, 2, 1) and first.file == "whitepaper.pdf"
    assert 0 < lower < score <= 1
    [(trader, _)] = where.said_in("He was a trader at Harbour Trust.", [SUPPLY, FOUNDER], words_vector, most=1)
    assert trader.place() == "page 23, paragraph 2, sentence 5"


NOEL = Found("whitepaper.pdf", "Founders",
             "Noel Barrow is a keen gardener. Born in the United Kingdom, he was a teacher. "
             "Noel Barrow is also an advisor to Noel Barrow Limited.", 0.68, parts=((0, 25, 3, 1),))


def test_what_the_answer_brought_counts_for_more_than_the_words_of_the_question():
    """She says the question again in her answer. The sentence with the name has more of the answer's
    words than the one with the country, which is what was asked for."""
    answer = "Noel Barrow is from the United Kingdom."
    [(without, _)] = where.said_in(answer, [NOEL], words_vector, most=1)
    assert without.sentence == 3, "the name twice, and nothing of what was asked"
    [(sentence, _)] = where.said_in(answer, [NOEL], words_vector, "Which country is Noel Barrow from?", most=1)
    assert sentence.place() == "page 25, paragraph 3, sentence 2"


def test_what_she_says_first_is_the_answer_and_what_she_adds_counts_for_less():
    """Each sentence of the answer is compared on its own, the first for most: "He is also ..." said
    after the answer is word for word a sentence of the document, and is not what answers the question."""
    given = where.said_in("It is built on ERC-20. Team allocation 12.25%", [SUPPLY], words_vector, most=2)
    assert [(sentence.paragraph, sentence.sentence) for sentence, _ in given] == [(1, 2), (3, 1)]
    assert [score for _, score in given] == pytest.approx([1.0, where.LATER_SENTENCE_COUNTS]), \
        "both are said word for word; the one said first is the answer"
    whole = where.said_in("He was a trader at Harbour Trust. The token is the mainstay of the ecosystem.",
                          [SUPPLY, FOUNDER], words_vector, most=2)
    assert [sentence.place() for sentence, _ in whole] == ["page 23, paragraph 2, sentence 5", "page 19, paragraph 1, sentence 1"]


def test_a_sentence_in_two_passages_is_one_with_what_both_have_of_it():
    def one(text, sentence=1):
        return Sentence("paper.pdf", "", 27, 6, sentence, text)
    assert where.each_once([one("Omar Lind is a leader in finance."), one("He founded it.", 2),
                            one("Omar Lind is a leader ...")]) == [one("Omar Lind is a leader in finance."), one("He founded it.", 2)]
    assert where.each_once([one("Omar Lind is a leader ..."), one("Omar Lind is a leader in finance.")]) == [
        one("Omar Lind is a leader in finance.")], "the start of it came first"
    assert where.each_once([one("The risks are: (1) a ruling;"), one("(2) the weather; (3) a deal."), one("The risks are ...")]) == [
        one("The risks are: (1) a ruling; (2) the weather; (3) a deal.")], "a sentence too long for one passage"
    other_file = Sentence("other.pdf", "", 27, 6, 1, "Omar Lind is a leader in finance.")
    assert len(where.each_once([one("Omar Lind is a leader in finance."), other_file])) == 2


def test_a_sentence_that_two_passages_have_is_named_once():
    """A later piece of a long paragraph begins with the paragraph's first sentence, which its first piece has too."""
    first = Found("whitepaper.pdf", "", "Omar Lind is a leader. He founded LedgerAI.", 0.8, parts=((0, 23, 2, 1),))
    later = Found("whitepaper.pdf", "", "Omar Lind is a leader.\nHe gives talks.", 0.7, parts=((0, 23, 2, 1), (23, 23, 2, 4)))
    given = where.said_in("Omar Lind is a leader.", [first, later], words_vector, most=5)
    assert [sentence.place() for sentence, _ in given] == [
        "page 23, paragraph 2, sentence 1", "page 23, paragraph 2, sentence 2", "page 23, paragraph 2, sentence 4"]


def test_a_figure_is_the_same_with_and_without_its_comma_and_an_empty_word_counts_for_nothing():
    assert where._words("It is 2,718,281,828 of the tokens, 12.25% for the team's U.S. arm.") == {
        "2718281828", "tokens", "12.25%", "team's", "u.s", "arm"}


def test_nothing_is_said_of_an_answer_without_words_or_of_passages_that_do_not_say_where_they_stand():
    assert where.said_in("", [SUPPLY], words_vector) == []
    assert where.said_in("It is 2749.", [], words_vector) == []
    assert where.said_in("It is 2749.", [Found("old.txt", "", "The code is 2749.", 0.5)], words_vector) == []
