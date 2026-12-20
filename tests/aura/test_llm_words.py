"""Tests for the words of what was said, as what she was told is looked up by them (aura/llm/words.py).

These are the cases of `words_of` in tests/aura/test_rag_words.py, which went with the code on
19 December when aura/rag/ was deleted.

Run:  .venv/bin/python -m pytest tests/aura/test_llm_words.py -q
"""

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "aura"))

from llm import words as words_module       # noqa: E402
from llm.words import words_of             # noqa: E402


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
