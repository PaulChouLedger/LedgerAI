"""What the LLM is given for each question (aura/voice/llm_engine.py).

The engine is run for real up to the model: the stand-ins are the model, which
notes the messages it is given and replies with fixed words, and the document
search, which returns fixed passages.

Why this matters: the model is loaded with llama-cpp-python's "qwen" chat
format, which puts the first system message in the prompt and drops every
other one. Passages sent as a second system message never reached the model,
and it made its answers up.

Limit: no test here loads the model or the chat format. That the model's
answer uses the passages is shown by running the simulation
(tools/simulate/simulate.py tools/simulate/example).
"""

import importlib
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]

PASSAGE = "The deductible is 750 dollars for every claim."
HISTORY = [{"role": "user", "content": "Hello."}, {"role": "assistant", "content": "Hey."}]


class Model:
    """Stands in for llama_cpp.Llama: notes what it is asked, replies "It is 750 dollars." """

    def __init__(self):
        self.asked = []
        self._ctx = self

    def reset(self):
        pass

    def kv_cache_clear(self):
        pass

    def create_chat_completion(self, messages, **settings):
        self.asked.append(messages)
        return iter({"choices": [{"delta": {"content": word}}]} for word in ("It ", "is ", "750 ", "dollars."))


class Search:
    """Stands in for the RAG client: finds the same passages for every question."""

    def __init__(self, found):
        self.found, self.queries = found, []

    def search(self, query, k, threshold):
        self.queries.append(query)
        return self.found


@pytest.fixture
def engine_module(monkeypatch):
    monkeypatch.syspath_prepend(str(REPO / "aura"))
    monkeypatch.delitem(sys.modules, "voice.llm_engine", raising=False)
    return importlib.import_module("voice.llm_engine")


def ask(module, question, found, history=()):
    """The messages the model is given for `question` when the search finds `found`."""
    engine = module.LLMEngine()
    engine._llm, engine._loaded = Model(), True
    engine._rag_client = Search(found)
    reply = "".join(token for token in engine.generate_stream(question, list(history)) if not token.startswith("<"))
    assert reply.split() == ["It", "is", "750", "dollars."]
    assert engine._rag_client.queries == [question]
    [messages] = engine._llm.asked
    return messages


def passage(text, file="home_insurance.txt", score=0.6):
    return {"text": text, "score": score, "metadata": {"document_name": file}}


def test_passages_from_the_documents_are_in_the_one_system_message(engine_module):
    messages = ask(engine_module, "What is the deductible on my home insurance?", [passage(PASSAGE)])
    assert [message["role"] for message in messages] == ["system", "user"]
    system = messages[0]["content"]
    assert PASSAGE in system and "home_insurance.txt" in system
    assert system.startswith(engine_module._SYSTEM_SUBSTANTIVE), "the instructions come first, whole"
    assert messages[1]["content"] == "What is the deductible on my home insurance?"


def test_every_passage_found_is_given_to_the_model(engine_module):
    found = [passage(PASSAGE), passage("The policy renews on the first of September.", score=0.5),
             passage("Rubbish is collected on Tuesday.", file="household_notes.txt", score=0.4)]
    system = ask(engine_module, "Tell me about the policy.", found)[0]["content"]
    places = [system.index(entry["text"]) for entry in found]
    assert places == sorted(places), "in the order they were found, best first"
    assert "household_notes.txt" in system


def test_earlier_turns_come_between_the_system_message_and_the_question(engine_module):
    messages = ask(engine_module, "And when does it renew?", [passage(PASSAGE)], history=HISTORY)
    assert [message["role"] for message in messages] == ["system", "user", "assistant", "user"]
    assert messages[1:3] == HISTORY
    assert messages[3] == {"role": "user", "content": "And when does it renew?"}
    assert PASSAGE in messages[0]["content"]


def test_with_nothing_found_the_system_message_is_the_instructions_alone(engine_module):
    messages = ask(engine_module, "What is the capital of Portugal?", [])
    assert messages == [{"role": "system", "content": engine_module._SYSTEM_SUBSTANTIVE},
                        {"role": "user", "content": "What is the capital of Portugal?"}]


@pytest.mark.parametrize("question, prompt", [
    ("Thanks.", "_SYSTEM_CONVERSATIONAL"),
    ("Walk me through renewing the policy.", "_SYSTEM_INSTRUCTION"),
])
def test_passages_follow_whichever_instructions_the_question_gets(engine_module, question, prompt):
    system = ask(engine_module, question, [passage(PASSAGE)])[0]["content"]
    assert system.startswith(getattr(engine_module, prompt)) and PASSAGE in system


def test_there_is_never_a_second_system_message(engine_module):
    for found in ([], [passage(PASSAGE)]):
        for history in ([], HISTORY):
            messages = engine_module._build_messages("Instructions.", "Passages." if found else "", history, "Why?")
            assert [message["role"] for message in messages].count("system") == 1
            assert messages[0]["role"] == "system"


def test_the_model_is_loaded_with_the_chat_format_this_relies_on(engine_module):
    """If the format changes, check again where it puts system messages."""
    source = Path(engine_module.__file__).read_text()
    assert source.count("chat_format=") == 1 and 'chat_format="qwen"' in source
