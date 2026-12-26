"""A thought that runs out of its tokens (llm/engine.py, `_thought`) is ended at a whole line, so that the
answer does not go on with a sentence of the thought."""

import importlib
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
OUT = ("\n\nConsidering the limited time by the user, I have to give the solution based on the thinking directly "
       "now.\n</think>\n\n")


class Completions:
    def __init__(self, *replies):
        self.replies, self.prompts = list(replies), []

    def tokenize(self, text, special=True):
        return [0] * (len(text) // 4)

    def create_completion(self, prompt, max_tokens, temperature, top_p, stop, stream):
        self.prompts.append(prompt)
        pieces, finish = self.replies.pop(0)
        for n, piece in enumerate(pieces):
            yield {"choices": [{"text": piece, "finish_reason": finish if n == len(pieces) - 1 else None}]}


@pytest.fixture
def engine(monkeypatch):
    monkeypatch.syspath_prepend(str(REPO / "aura"))
    monkeypatch.delitem(sys.modules, "llm.engine", raising=False)
    module = importlib.import_module("llm.engine")

    def made(*replies):
        one = module.LLMEngine()
        one._llm, one._loaded = Completions(*replies), True
        one._formatter = lambda messages: type("Made", (), {"prompt": "<|im_start|>assistant\n<think>\n\n</think>\n\n"})()
        one._instructions_again = lambda: None
        return one
    return made


def test_a_thought_that_runs_out_mid_sentence_is_ended_at_its_last_whole_line(engine):
    one = engine((["* The workbook has three sheets.\n", "* Each ends in a total.\n", "* Draft: Your costs were"], "length"),
                 (["Your costs come to three totals."], "stop"))
    assert one.chat_direct("Plan.", "The list.", thinking=200) == "Your costs come to three totals."
    assert one._llm.prompts[1].endswith("* Each ends in a total." + OUT), "the half line of the draft is left out"


def test_without_a_line_it_is_ended_at_its_last_sentence_and_a_thought_that_ended_is_kept_whole(engine):
    one = engine((["It has three sheets. Each ends in a total. Draft: Your"], "length"), (["Three."], "stop"),
                 (["It has three sheets. Each ends"], "stop"), (["Three."], "stop"))
    one.chat_direct("Plan.", "The list.", thinking=200)
    assert one._llm.prompts[1].endswith("Each ends in a total." + OUT)
    one.chat_direct("Plan.", "The list.", thinking=200)
    assert one._llm.prompts[3].endswith("Each ends\n</think>\n\n")


def test_a_cut_that_would_lose_more_than_half_of_the_thought_is_not_made(engine):
    one = engine((["Short.\nthen a long line that runs on and on and on without ever coming to its end"], "length"),
                 (["Yes."], "stop"))
    one.chat_direct("Plan.", "The list.", thinking=200)
    assert one._llm.prompts[1].endswith("coming to its end" + OUT)


def test_what_the_answer_writes_up_to_a_close_of_its_own_is_left_out(engine):
    one = engine((["Hm, and"], "length"), (["Wait, the sentence count is 6. Let me redo it.\n</think>\n\nThree totals."], "stop"))
    assert one.chat_direct("Plan.", "The list.", thinking=200) == "Three totals."
