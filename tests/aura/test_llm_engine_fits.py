"""A prompt the model has no room for is given without the last of its passages
(aura/llm/engine.py, `_that_fit`).

Until 19 December nothing looked how long a prompt was. llama-cpp-python refuses one of N_CTX tokens
and more, and she said nothing; one just under it leaves the answer the few tokens that remain, and
it is cut. The engine is run for real up to the model and the search, which are the stand-ins of
tests/aura/test_llm_engine.py; the model here counts a token for every word and refuses a prompt as
llama-cpp-python does. The documents are made up.

Limit: that the count here is the count llama.cpp makes of the same prompt is only shown with the
model (tools/simulate).

Run:  .venv/bin/python -m pytest tests/aura/test_llm_engine_fits.py -q
"""

import pytest

import ingest_stand_ins                                  # noqa: F401  (aura/ on the path)
from ingest.records import Found                        # noqa: E402
from test_llm_engine import Model, engine_module, engine_with, last_of, rule    # noqa: E402, F401

ASKED = "What does the lease of the workshop say?"
THINGS = ("rent", "deposit", "notice", "repairs", "insurance", "parking")
# six passages of one document, each under a heading of its own and forty-odd words long
PASSAGES = [Found("lease.txt", thing.title(), f"The {thing} of the workshop is set out here. "
                  + " ".join(f"Clause {number} of the {thing} holds as the two sides agreed." for number in range(1, 5)),
                  0.8, id=number)
            for number, thing in enumerate(THINGS, 1)]


class Counts(Model):
    """A model that says how many tokens a text is, one for every word, and that refuses a prompt of
    `module.N_CTX` tokens and more as llama-cpp-python does."""

    def __init__(self, module):
        super().__init__()
        self.module = module

    def tokenize(self, text: bytes, add_bos: bool = True, special: bool = False) -> list:
        return list(range(len(text.decode("utf-8").split())))

    def create_chat_completion(self, messages, **settings):
        tokens = sum(len(turn["content"].split()) for turn in messages)
        if tokens >= self.module.N_CTX:
            raise ValueError(f"Requested tokens ({tokens}) exceed context window of {self.module.N_CTX}")
        return super().create_chat_completion(messages, **settings)


def asked_with(module, passages, given=None):
    """She is asked with the search finding `passages`: the engine, and the prompt's last message."""
    engine = engine_with(module, Counts(module), list(passages))
    assert list(engine.reply(ASKED, [], given=given)) == ["It is 750 dollars."]
    [(messages, _settings)] = engine._llm.asked
    return engine, messages


def has(messages, passage) -> bool:
    return passage.text in last_of(messages)


def room_for(module, monkeypatch, passages, beside=10):
    """The model's room is made what a prompt with `passages` and her answer take, and a little more."""
    monkeypatch.setattr(module, "N_CTX", 10 ** 6)
    engine, messages = asked_with(module, passages)
    monkeypatch.setattr(module, "N_CTX", engine._tokens_of(messages) + module.MAX_TOKENS + beside)


def test_a_prompt_the_model_has_room_for_is_given_whole(rule, monkeypatch, capsys):
    room_for(rule, monkeypatch, PASSAGES)
    capsys.readouterr()
    given = []
    engine, messages = asked_with(rule, PASSAGES, given.append)
    assert all(has(messages, passage) for passage in PASSAGES)
    assert engine.gave == PASSAGES and given == [PASSAGES]
    assert "left out" not in capsys.readouterr().out


def test_a_prompt_that_is_too_long_is_given_without_the_last_of_its_passages(rule, monkeypatch, capsys):
    """As it was, the model refused it ("Requested tokens (...) exceed context window") and she
    said nothing."""
    room_for(rule, monkeypatch, PASSAGES[:3])
    capsys.readouterr()
    given = []
    engine, messages = asked_with(rule, PASSAGES, given.append)
    assert [has(messages, passage) for passage in PASSAGES] == [True, True, True, False, False, False]
    # what she is said to have been given is what she was given
    assert engine.gave == PASSAGES[:3] and given == [PASSAGES[:3]]
    said = [line for line in capsys.readouterr().out.splitlines() if "left out" in line]
    assert len(said) == 1 and "the last 3 of the 6 passage(s) are left out" in said[0]
    assert said[0].startswith("[llm_engine] The prompt would be ") and "still too long" not in said[0]
    # nothing of a document is in that line: no file's name and no word of a passage
    assert "lease" not in said[0] and not any(thing in said[0] for thing in THINGS)


def test_room_is_left_for_her_answer(rule, monkeypatch):
    """A prompt a few tokens under the model's room is read, and what is left for the answer is
    those few tokens: it is cut in its first sentence."""
    room_for(rule, monkeypatch, PASSAGES[:4])
    engine, messages = asked_with(rule, PASSAGES)
    assert engine._tokens_of(messages) < rule.N_CTX - rule.MAX_TOKENS
    assert len(engine.gave) == 4
    # ... and as it was, the six went in, with room for 150 tokens less what the two more took
    monkeypatch.setattr(engine, "_tokens_of", lambda messages: None)
    assert list(engine.reply(ASKED, [])) and engine.gave == PASSAGES


def test_the_first_passage_is_never_left_out(rule, monkeypatch, capsys):
    monkeypatch.setattr(rule, "N_CTX", 10 ** 6)
    engine, messages = asked_with(rule, [])
    monkeypatch.setattr(rule, "N_CTX", engine._tokens_of(messages) + rule.MAX_TOKENS + 10)    # room for none of them
    capsys.readouterr()
    engine, messages = asked_with(rule, PASSAGES)
    assert [has(messages, passage) for passage in PASSAGES] == [True] + [False] * 5 and engine.gave == PASSAGES[:1]
    said = capsys.readouterr().out
    assert "the last 5 of the 6 passage(s) are left out" in said
    assert "which is still too long: nothing more can be left out" in said


def test_a_model_that_cannot_count_is_given_the_prompt_as_it_is(rule, capsys):
    """The stand-in of the other tests says no count, and a count that fails is said once in the log."""
    engine = engine_with(rule, Model(), list(PASSAGES))
    assert list(engine.reply(ASKED, [])) == ["It is 750 dollars."] and engine.gave == PASSAGES

    class Breaks(Counts):
        def tokenize(self, *args, **kwargs):
            raise RuntimeError("no vocabulary")

    engine = engine_with(rule, Breaks(rule), list(PASSAGES))
    capsys.readouterr()
    assert list(engine.reply(ASKED, [])) == ["It is 750 dollars."] and engine.gave == PASSAGES
    assert capsys.readouterr().out.count("[llm_engine] The prompt's tokens were not counted, and it is given as it is: no vocabulary") == 1


def test_the_conversation_is_about_what_she_was_given_and_not_what_was_left_out(rule, monkeypatch):
    """What her answer rests on (ingest/memory/thread.py) is looked for among the passages she read."""
    room_for(rule, monkeypatch, PASSAGES[:2])
    engine = engine_with(rule, Counts(rule), list(PASSAGES))
    asked_of = []
    close_to = engine._search.close_to
    monkeypatch.setattr(engine._search, "close_to", lambda text, found: asked_of.append(list(found)) or close_to(text, found))
    assert list(engine.reply(ASKED, []))
    assert asked_of == [PASSAGES[:2]]
    assert set(engine._thread.subject.passages) <= {1, 2}
