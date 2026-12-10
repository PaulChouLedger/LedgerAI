"""What the LLM is given for each question, and how its reply comes back
(aura/llm/engine.py).

The engine is run for real up to the model: the stand-ins are the model, which
notes what it is asked and replies with the pieces a test gives it, in the
form llama-cpp-python streams them, and the document search, which returns
fixed passages.

Why the layout matters: the model is loaded with llama-cpp-python's "qwen"
chat format, which puts the first system message in the prompt and drops every
other one. Passages sent as a second system message never reached the model,
and it made its answers up.

Limit: no test here loads the model or the chat format. What the model
answers, and how fast, is shown by running the simulation
(tools/simulate/simulate.py tools/simulate/example).
"""

import importlib
import sys
import threading
import time
import types
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]

PASSAGE = "The deductible is 750 dollars for every claim."
HISTORY = [{"role": "user", "content": "Hello."}, {"role": "assistant", "content": "Hello."}]


class Model:
    """Stands in for llama_cpp.Llama: notes what it is asked and streams
    `pieces` as the reply, ending the way `finish` says ("stop": the model was
    done, "length": it reached the token limit)."""

    def __init__(self, pieces=("It ", "is ", "750 ", "dollars."), finish="stop", gpu_lock=None, fails=False):
        self.pieces, self.finish, self.gpu_lock, self.fails = list(pieces), finish, gpu_lock, fails
        self.asked, self.given, self.cleared = [], 0, []
        self.lock_was_held = []
        self._ctx = types.SimpleNamespace(kv_cache_clear=lambda: self.cleared.append("kv_cache_clear"))

    def reset(self):
        self.cleared.append("reset")

    def create_chat_completion(self, messages, **settings):
        self.asked.append((messages, settings))
        if self.fails:
            raise RuntimeError("the model broke down")
        if not settings.get("stream"):
            self._note_the_lock()
            return {"choices": [{"message": {"content": "".join(self.pieces)}, "finish_reason": self.finish}]}
        return self._stream()

    def _note_the_lock(self):
        if self.gpu_lock is not None:
            self.lock_was_held.append(self.gpu_lock.locked())

    def _stream(self):
        yield {"choices": [{"delta": {"role": "assistant"}, "finish_reason": None}]}
        for piece in self.pieces:
            self._note_the_lock()
            self.given += 1
            yield {"choices": [{"delta": {"content": piece}, "finish_reason": None}]}
        yield {"choices": [{"delta": {}, "finish_reason": self.finish}]}


class Search:
    """Stands in for the RAG client: finds the same passages for every question."""

    def __init__(self, found):
        self.found, self.queries = found, []

    def search(self, query, **how):
        self.queries.append((query, how))
        return self.found


@pytest.fixture
def engine_module(monkeypatch):
    monkeypatch.syspath_prepend(str(REPO / "aura"))
    monkeypatch.delitem(sys.modules, "llm.engine", raising=False)
    return importlib.import_module("llm.engine")


def engine_with(module, model, found=()):
    engine = module.LLMEngine()
    engine._llm, engine._loaded = model, True
    engine._rag_client = Search(list(found))
    return engine


def ask(module, question, found, history=()):
    """The messages the model is given for `question` when the search finds `found`."""
    engine = engine_with(module, Model(), found)
    assert list(engine.reply(question, list(history))) == ["It is 750 dollars."]
    [(messages, _settings)] = engine._llm.asked
    return messages


def sentences(module, pieces, finish="stop"):
    """The reply as the engine gives it when the model streams `pieces`."""
    return list(engine_with(module, Model(pieces, finish)).reply("Why?", []))


def passage(text, file="home_insurance.txt", score=0.6):
    return {"text": text, "score": score, "metadata": {"document_name": file}}


# ── What the model is given ──────────────────────────────────────────────────

def test_the_system_message_is_the_instructions_and_then_the_time(engine_module, monkeypatch):
    monkeypatch.setattr(engine_module, "_now", lambda: "Today is Thursday 10 December 2026. The time is 3:42 PM.")
    messages = ask(engine_module, "What is the deductible on my home insurance?", [passage(PASSAGE)])
    assert [message["role"] for message in messages] == ["system", "user"]
    assert messages[0]["content"] == (engine_module.INSTRUCTIONS
                                      + "\n\nToday is Thursday 10 December 2026. The time is 3:42 PM.")


def test_every_prompt_starts_with_the_same_words_so_the_model_reads_them_once(engine_module, monkeypatch):
    """llama.cpp keeps what it has read of the last prompt and reads on from
    where the next one differs. Nothing that changes may come before the
    instructions, or inside them."""
    times = iter(["Today is Thursday. The time is 3:42 PM.", "Today is Friday. The time is 9:05 AM."])
    monkeypatch.setattr(engine_module, "_now", lambda: next(times))
    first = ask(engine_module, "What is the deductible?", [passage(PASSAGE)])[0]["content"]
    second = ask(engine_module, "Hello.", [], history=HISTORY)[0]["content"]
    assert first != second
    assert first.startswith(engine_module.INSTRUCTIONS) and second.startswith(engine_module.INSTRUCTIONS)
    assert PASSAGE not in first, "the passages are not in the system message"
    assert "{" not in engine_module.INSTRUCTIONS, "nothing is filled in"


def test_passages_come_with_the_question_and_after_it(engine_module):
    """Measured on the example documents: with the passages before the
    question the model often read the wrong entry of a list, or gave part of
    an answer."""
    question = "What is the deductible on my home insurance?"
    said = ask(engine_module, question, [passage(PASSAGE)])[-1]["content"]
    assert said.startswith(question + "\n\n")
    assert said.endswith("From home_insurance.txt:\n" + PASSAGE)
    assert engine_module.NO_PASSAGES not in said


def test_every_passage_found_is_given_to_the_model_best_first(engine_module):
    found = [passage(PASSAGE), passage("The policy renews on the first of September.", score=0.5),
             passage("Rubbish is collected on Tuesday.", file="household_notes.txt", score=0.4)]
    said = ask(engine_module, "Tell me about the policy.", found)[-1]["content"]
    places = [said.index(entry["text"]) for entry in found]
    assert places == sorted(places), "in the order they were found"
    assert said.count("From home_insurance.txt:") == 2 and said.count("From household_notes.txt:") == 1


def test_the_search_is_asked_for_the_best_few_passages_above_the_least_score(engine_module, monkeypatch):
    monkeypatch.setattr(engine_module, "PASSAGES", 2)
    monkeypatch.setattr(engine_module, "PASSAGE_MIN_SCORE", 0.5)
    engine = engine_with(engine_module, Model(), [passage(PASSAGE)])
    list(engine.reply("What is the deductible?", []))
    assert engine._rag_client.queries == [("What is the deductible?", {"k": 2, "threshold": 0.5})]


def test_with_nothing_found_the_model_is_told_so_before_the_question(engine_module):
    """Measured: told after the question, the model answered general knowledge
    and small talk with "I did not find it in your documents" too; told in the
    system message, it made facts up in follow-up questions."""
    for found in ([], [passage("   ")]):
        said = ask(engine_module, "Who is our dentist?", found)[-1]["content"]
        assert said == engine_module.NO_PASSAGES + "\n\nWho is our dentist?"


def test_earlier_turns_come_between_the_system_message_and_the_question(engine_module):
    messages = ask(engine_module, "And when does it renew?", [passage(PASSAGE)], history=HISTORY)
    assert [message["role"] for message in messages] == ["system", "user", "assistant", "user"]
    assert messages[1:3] == HISTORY
    assert messages[3]["content"].startswith("And when does it renew?")


def test_there_is_never_a_second_system_message(engine_module):
    for passages in ("", "Passages."):
        for history in ([], HISTORY):
            messages = engine_module._build_messages(passages, history, "Why?")
            assert [message["role"] for message in messages].count("system") == 1
            assert messages[0]["role"] == "system"


def test_the_model_is_loaded_with_the_chat_format_this_relies_on(engine_module):
    """If the format changes, check again where it puts system messages."""
    source = Path(engine_module.__file__).read_text()
    assert source.count("chat_format=") == 1 and 'chat_format="qwen"' in source


@pytest.mark.parametrize("clock, said", [
    ((2026, 12, 10, 15, 42), "Today is Thursday 10 December 2026. The time is 3:42 PM."),
    ((2026, 6, 1, 9, 5), "Today is Monday 1 June 2026. The time is 9:05 AM."),
    ((2027, 1, 2, 0, 7), "Today is Saturday 2 January 2027. The time is 12:07 AM."),
    ((2027, 1, 2, 12, 0), "Today is Saturday 2 January 2027. The time is 12:00 PM."),
    ((2027, 1, 2, 23, 59), "Today is Saturday 2 January 2027. The time is 11:59 PM."),
])
def test_the_model_is_told_the_date_and_time_in_the_words_it_should_say(engine_module, monkeypatch, clock, said):
    at = time.localtime(time.mktime((*clock, 0, 0, 0, -1)))
    monkeypatch.setattr(engine_module, "time", types.SimpleNamespace(localtime=lambda: at, strftime=time.strftime))
    assert engine_module._now() == said
    assert ask(engine_module, "What time is it?", [])[0]["content"].endswith("\n\n" + said)


def test_the_settings_at_the_top_of_the_file_are_the_ones_the_model_gets(engine_module, monkeypatch):
    monkeypatch.setattr(engine_module, "MAX_TOKENS", 77)
    monkeypatch.setattr(engine_module, "TEMPERATURE", 0.15)
    monkeypatch.setattr(engine_module, "TOP_P", 0.85)
    engine = engine_with(engine_module, Model())
    list(engine.reply("Why?", []))
    [(_messages, settings)] = engine._llm.asked
    assert settings == {"max_tokens": 77, "temperature": 0.15, "top_p": 0.85, "stream": True}


def test_what_the_model_has_read_is_kept_from_one_question_to_the_next(engine_module):
    """The engine used to clear it before every reply, and the model read the
    instructions again each time: seconds before the first word."""
    engine = engine_with(engine_module, Model())
    list(engine.reply("Why?", []))
    list(engine.reply("And then?", HISTORY))
    assert engine._llm.cleared == []


# ── The reply, one sentence at a time ────────────────────────────────────────

def words(text):
    """`text` in pieces the size the model streams: a word and the space before it."""
    first, *rest = text.split(" ")
    return [first, *(" " + word for word in rest)]


@pytest.mark.parametrize("reply, expected", [
    ("On Tuesday. Bins go out by seven.", ["On Tuesday.", "Bins go out by seven."]),
    ("Really? Yes! It is.", ["Really?", "Yes!", "It is."]),
    ("One. Two. Three. Four. Five.", ["One.", "Two.", "Three.", "Four.", "Five."]),
    ("The pressure should stay between 1.0 and 1.5 bar.", ["The pressure should stay between 1.0 and 1.5 bar."]),
    ("It costs 1,240.50 dollars. That is all.", ["It costs 1,240.50 dollars.", "That is all."]),
    ("The plumber is Dr. Okafor. Call him.", ["The plumber is Dr. Okafor.", "Call him."]),
    ("It leaves at 7 p.m. on Thursday.", ["It leaves at 7 p.m. on Thursday."]),
    ("Take a coat, e.g. the blue one.", ["Take a coat, e.g. the blue one."]),
    ('She said "no." Then she left.', ['She said "no."', "Then she left."]),
    ("Wait... it is here.", ["Wait...", "it is here."]),
    ("1. Loosen the nuts. 2. Lift the car.", ["1. Loosen the nuts.", "2. Lift the car."]),
    ("The first line\nThe second line", ["The first line", "The second line"]),
    ("It is the year 2026. Then 2027.", ["It is the year 2026.", "Then 2027."]),
    ("No full stop at the end", ["No full stop at the end"]),
    ("Okay.", ["Okay."]),
    ("  \n", []),
])
def test_the_reply_is_given_in_whole_sentences(engine_module, reply, expected):
    assert sentences(engine_module, words(reply)) == expected
    assert sentences(engine_module, [reply]) == expected, "however the model cuts it into pieces"
    assert sentences(engine_module, list(reply)) == expected


def test_a_sentence_is_given_as_soon_as_the_next_one_begins(engine_module):
    """The speaker starts on the first sentence while the model writes the second."""
    model = Model(["On", " Tuesday.", " Bins", " go", " out", " by", " seven."])
    reply = engine_with(engine_module, model).reply("When is the rubbish collected?", [])
    assert next(reply) == "On Tuesday."
    assert model.given == 3, "the model had only begun the second sentence"
    assert list(reply) == ["Bins go out by seven."]


def test_a_reply_cut_at_the_token_limit_loses_the_sentence_it_was_in(engine_module, capsys):
    """Half a sentence is not spoken; the log says what was left out."""
    pieces = words("The trip is in June. The outbound flight is on")
    assert sentences(engine_module, pieces, finish="length") == ["The trip is in June."]
    assert "not spoken: 'The outbound flight is on'" in capsys.readouterr().out
    assert sentences(engine_module, pieces, finish="stop") == ["The trip is in June.", "The outbound flight is on"]
    assert "not spoken" not in capsys.readouterr().out


def test_a_reply_that_ends_on_a_whole_sentence_at_the_limit_is_given_whole(engine_module):
    assert sentences(engine_module, words("The trip is in June. "), finish="length") == ["The trip is in June."]


# ── Stopping a reply, and the GPU ────────────────────────────────────────────

def test_a_cancelled_reply_gives_nothing_more_and_stops_the_model(engine_module):
    model = Model(words("One two. Three four. Five six. Seven eight."))
    cancelled = threading.Event()
    reply = engine_with(engine_module, model).reply("Count.", [], cancelled)
    assert next(reply) == "One two."
    given = model.given
    cancelled.set()
    assert list(reply) == []
    assert model.given == given + 1, "the model is asked for one more piece at the most"


def test_the_gpu_is_held_while_the_model_writes_and_let_go_afterwards(engine_module):
    """Whisper uses the same GPU; core.gpu.gpu_lock keeps the two apart."""
    lock = engine_module.gpu_lock
    model = Model(words("One two. Three four."), gpu_lock=lock)
    assert list(engine_with(engine_module, model).reply("Count.", [])) == ["One two.", "Three four."]
    assert model.lock_was_held == [True] * 4
    assert not lock.locked()


def test_the_gpu_is_let_go_when_the_reply_is_cancelled_abandoned_or_fails(engine_module):
    lock = engine_module.gpu_lock
    cancelled = threading.Event()
    reply = engine_with(engine_module, Model(words("One two. Three four. Five."))).reply("Count.", [], cancelled)
    next(reply)
    assert lock.locked()
    cancelled.set()
    list(reply)
    assert not lock.locked()

    reply = engine_with(engine_module, Model(words("One two. Three four. Five."))).reply("Count.", [])
    next(reply)
    reply.close()
    assert not lock.locked()

    with pytest.raises(RuntimeError, match="the model broke down"):
        list(engine_with(engine_module, Model(fails=True)).reply("Count.", []))
    assert not lock.locked()


# ── Loading ──────────────────────────────────────────────────────────────────

@pytest.fixture
def llama(engine_module, monkeypatch):
    """Stands in for the llama_cpp module; notes how the model is loaded."""
    loaded = []

    def Llama(**how):
        if llama.fails:
            raise ValueError("no such file")
        model = Model(["Hello."], gpu_lock=engine_module.gpu_lock)
        loaded.append((how, model))
        return model

    llama = types.SimpleNamespace(Llama=Llama, loaded=loaded, fails=False)
    monkeypatch.setitem(sys.modules, "llama_cpp", llama)
    return llama


def test_the_model_is_loaded_with_the_settings_at_the_top_of_the_file(engine_module, llama, monkeypatch, tmp_path):
    monkeypatch.setattr(engine_module, "MODELS_DIR", tmp_path)
    monkeypatch.setattr(engine_module, "N_CTX", 2048)
    monkeypatch.setattr(engine_module, "N_GPU_LAYERS", 20)
    engine = engine_module.LLMEngine()
    assert not engine.loaded
    assert engine.load() is True and engine.loaded
    [(how, _model)] = llama.loaded
    assert how["model_path"] == str(tmp_path / engine_module.LLM_MODEL_FILE)
    assert (how["n_ctx"], how["n_gpu_layers"], how["chat_format"]) == (2048, 20, "qwen")
    assert engine.load() is True and len(llama.loaded) == 1, "it is loaded once"


def test_the_model_chosen_at_install_is_the_one_loaded(engine_module, llama, monkeypatch, tmp_path):
    monkeypatch.setattr(engine_module, "MODELS_DIR", tmp_path)
    (tmp_path / engine_module.LLM_CHOICE_NAME).write_text(engine_module.LLM_MODEL_NANO_FILE + "\n")
    assert engine_module.LLMEngine().load() is True
    [(how, _model)] = llama.loaded
    assert how["model_path"] == str(tmp_path / engine_module.LLM_MODEL_NANO_FILE)


def test_an_unknown_model_choice_loads_the_nx_model(engine_module, llama, monkeypatch, tmp_path):
    monkeypatch.setattr(engine_module, "MODELS_DIR", tmp_path)
    (tmp_path / engine_module.LLM_CHOICE_NAME).write_text("../other.gguf\n")
    assert engine_module.LLMEngine().load() is True
    [(how, _model)] = llama.loaded
    assert how["model_path"] == str(tmp_path / engine_module.LLM_MODEL_FILE)


def test_every_layer_goes_on_the_gpu(engine_module):
    """Measured on the development machine: with some layers left on the CPU
    the first word of an answer came a second and a half later."""
    assert engine_module.N_GPU_LAYERS == -1


def test_loading_reads_the_instructions_so_the_first_question_does_not_wait_for_it(engine_module, llama):
    engine = engine_module.LLMEngine()
    engine.load()
    [(_how, model)] = llama.loaded
    [(messages, settings)] = model.asked
    assert messages[0]["role"] == "system" and messages[0]["content"].startswith(engine_module.INSTRUCTIONS)
    assert settings == {"max_tokens": 1}
    assert model.lock_was_held == [True] and not engine_module.gpu_lock.locked()


def test_a_model_that_cannot_be_loaded_is_reported(engine_module, llama, capsys):
    llama.fails = True
    engine = engine_module.LLMEngine()
    assert engine.load() is False and not engine.loaded
    assert "[llm_engine] Failed to load: no such file" in capsys.readouterr().out


# ── One reply to a prompt of the caller's own ────────────────────────────────

def test_a_direct_reply_uses_the_callers_prompt_alone(engine_module):
    engine = engine_with(engine_module, Model([" Welcome ", "back. "], gpu_lock=engine_module.gpu_lock), [passage(PASSAGE)])
    assert engine.chat_direct("Greet the user.", "Maya is home.", max_tokens=30, temperature=0.5) == "Welcome back."
    [(messages, settings)] = engine._llm.asked
    assert messages == [{"role": "system", "content": "Greet the user."}, {"role": "user", "content": "Maya is home."}]
    assert (settings["max_tokens"], settings["temperature"], settings["stream"]) == (30, 0.5, False)
    assert engine._rag_client.queries == [], "the documents are not searched"
    assert engine._llm.lock_was_held == [True] and not engine_module.gpu_lock.locked()


def test_a_direct_reply_is_empty_without_the_model_or_when_it_fails(engine_module):
    assert engine_module.LLMEngine().chat_direct("Greet the user.", "Maya is home.") == ""
    assert engine_with(engine_module, Model(fails=True)).chat_direct("Greet the user.", "Maya is home.") == ""
    assert not engine_module.gpu_lock.locked()
