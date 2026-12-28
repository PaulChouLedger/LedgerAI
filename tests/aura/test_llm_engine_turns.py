"""The state after the conversation so far is kept, and a reply reads on from it
(aura/llm/engine.py: KEEP_THE_CONVERSATION, `_put_the_conversation_back`).

The user, 28 December: a longer conversation, kept as read, so that what was asked and answered
before is not read again at every question. For that the time, his name and the limits stand at
the head of the last message, after the turns. The model and llama.cpp's state are stood in for
(tests/aura/test_llm_engine.py), with a tokenizer that gives each word a token of its own, so that
a prompt that does not begin as the kept one is seen not to.

Limit: whether the model answers as well from a state read on from is only shown with the model
(tools/simulate).

Run:  .venv/bin/python -m pytest tests/aura/test_llm_engine_turns.py -q
"""

import pytest

import test_llm_engine
from test_llm_engine import Search, engine_module, llama    # noqa: F401  (fixtures)

FIRST = [{"role": "user", "content": "Who built the boat?"}, {"role": "assistant", "content": "A yard in Saltby."}]
THEN = [*FIRST, {"role": "user", "content": "When?"}, {"role": "assistant", "content": "In 1962."}]


@pytest.fixture
def engine(engine_module, llama, monkeypatch):
    """A loaded engine whose model reads a token a word, the same word the same token."""
    vocabulary = {}

    def tokenize(model, text, add_bos, special):
        model.tokenized.append((text.decode("utf-8"), add_bos, special))
        return [1000 + vocabulary.setdefault(word, len(vocabulary)) for word in text.decode("utf-8").split()]

    monkeypatch.setattr(test_llm_engine.WithItsOwnTemplate, "tokenize", tokenize)
    llama.own_template = True
    engine = engine_module.LLMEngine()
    assert engine.load() is True
    engine._search = Search([])
    llama.state_asked.clear()
    return engine


def model(llama):
    [(_how, model)] = llama.loaded
    return model


def test_the_turns_are_read_once_and_a_reply_reads_on_from_them(engine, llama, capsys):
    instructions = len(engine._kept[0])
    llama.state_bytes = 700                     # the state after the turns, which differs from the instructions'
    assert list(engine.reply("When?", FIRST)) == ["Hello."]
    first = model(llama).read[-1]
    assert llama.state_put_back[-1] == ("llama.cpp's context", 1000, 640), "from the instructions' state"
    assert len(llama.state_asked) == 1 and len(engine._turns[0]) == instructions + len(first)
    assert model(llama).input_ids[:len(engine._turns[0])] == engine._turns[0]
    out = capsys.readouterr().out
    assert f"of which {len(first)} were read now, from the state after her instructions" in out

    assert list(engine.reply("And where?", THEN)) == ["Hello."]
    then = model(llama).read[-1]
    assert llama.state_put_back[-1] == ("llama.cpp's context", 1000, 700), "from the state after the turns before"
    assert len(then) < len(first) + 6, "only the last exchange is read"
    assert "from the state after the turns before" in capsys.readouterr().out
    [*_, (at, again)] = model(llama).was_at
    assert (at, again) == (len(engine._turns[0]), True), "llama-cpp-python reads the last message on from there"


def test_the_time_does_not_come_between_the_instructions_and_the_turns(engine_module, engine, llama):
    list(engine.reply("When?", FIRST))
    [*_, (messages, _settings)] = model(llama).asked
    day, _, clock = engine_module._now().partition(" The time is ")
    assert messages[0] == {"role": "system", "content": f"{engine_module.INSTRUCTIONS}\n\n{day}"}
    assert messages[1:3] == FIRST and messages[-1]["content"].startswith(f"(The time is {clock})")


def test_another_conversation_is_read_on_from_her_instructions(engine, llama):
    list(engine.reply("When?", FIRST))
    kept = engine._turns
    other = [{"role": "user", "content": "What is the capital of Norway?"}, {"role": "assistant", "content": "Oslo."}]
    list(engine.reply("And of Sweden?", other))
    assert llama.state_put_back[-1][2] == 640, "from the instructions' state"
    assert engine._turns is not kept and engine._turns[0][-3:] != kept[0][-3:]


def test_without_turns_the_instructions_are_put_back_as_before(engine, llama):
    list(engine.reply("Who built the boat?", []))
    assert engine._turns is None and llama.state_asked == []
    assert llama.state_put_back == [("llama.cpp's context", 1000, 640)]


def test_turns_asked_with_some_left_out_are_read_and_not_kept(engine_module, engine, llama):
    """As when she is asked without the passages, and without the answers that were read from them."""
    list(engine.reply("When?", THEN))
    kept = engine._turns
    messages = engine_module._build_messages("", FIRST, "And where?")
    list(engine._writes(messages, None, {"search_s": 0.0}, 0.0, keeps=False))
    assert engine._turns is kept, "a prompt with answers left out does not replace what is kept"
    assert llama.state_put_back[-1][2] == 640, "it is read on from her instructions"


@pytest.mark.parametrize("how", ["put_away", "forget_said"])
def test_what_is_kept_goes_with_the_conversation(engine, llama, how):
    list(engine.reply("When?", FIRST))
    assert engine._turns is not None
    getattr(engine, how)()
    assert engine._turns is None


def test_a_state_that_is_not_taken_is_given_up_and_the_prompt_is_read_as_before(engine, llama, capsys):
    list(engine.reply("When?", FIRST))
    llama.state_is_taken = False
    assert list(engine.reply("And where?", THEN)) == ["Hello."]
    out = capsys.readouterr().out
    assert "The conversation is read with the prompt: RuntimeError: llama.cpp did not take the kept state" in out
    assert engine._turns is None


def test_switched_off_nothing_but_the_instructions_is_kept(engine_module, engine, llama, monkeypatch):
    monkeypatch.setattr(engine_module, "KEEP_THE_CONVERSATION", False)
    list(engine.reply("When?", FIRST))
    assert engine._turns is None and llama.state_asked == []
    assert llama.state_put_back == [("llama.cpp's context", 1000, 640)]


def test_the_value_it_is_kept_by(engine_module):
    assert engine_module.KEEP_THE_CONVERSATION is True
