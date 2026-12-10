"""From the LLM's stream to the sentences the speaker is given (aura/llm/client.py).

The client is run for real, on the real bus. The stand-in is the engine: it
replies to each question with the tokens a test gives it, in the form the real
engine streams them (<sentence_start>, words, <sentence_end>), and can wait in
the middle of a reply for the test to do something.

Limit: nothing here loads the model. That the real engine stops generating
when it is told to is not shown here.
"""

import importlib
import sys
import threading
import types
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]

START, END = "<sentence_start>", "<sentence_end>"


def sentence(text):
    return [START, *(word + " " for word in text.split()), END]


class Engine:
    """Stands in for llm.engine.llm_engine."""

    loaded = True

    def __init__(self):
        self.replies, self.asked = {}, []

    def generate_stream(self, prompt, turn_history, abort_event):
        self.asked.append((prompt, list(turn_history)))
        yield from self.replies[prompt](abort_event)


@pytest.fixture
def llm(monkeypatch):
    monkeypatch.syspath_prepend(str(REPO / "aura"))
    for name in ("llm.client", "core.bus"):
        monkeypatch.delitem(sys.modules, name, raising=False)
    engine = Engine()
    importlib.import_module("llm")
    monkeypatch.setitem(sys.modules, "llm.engine", types.SimpleNamespace(llm_engine=engine))
    module = importlib.import_module("llm.client")
    bus = importlib.import_module("core.bus").bus

    class LLM:
        client, events = module.LLMClient(), []

        def replies(self, question, tokens):
            engine.replies[question] = tokens if callable(tokens) else lambda cancelled: iter(tokens)

        def sentences(self):
            return [values["text"] for event, values in self.events if event == "llm.sentence"]

        def names(self):
            return [event for event, _ in self.events]

        def ask_in_the_background(self, question):
            thread = threading.Thread(target=self.client.stream_chat, args=(question,), daemon=True)
            thread.start()
            return thread

    llm = LLM()
    llm.engine, llm.bus = engine, bus
    for event in ("llm.started", "llm.sentence", "llm.finished", "llm.error"):
        bus.on(event, lambda event=event, **values: llm.events.append((event, values)))
    yield llm
    bus.clear()


def a_reply_that_waits(first, rest, fails=False):
    """A reply that gives `first`, then waits until the test lets it go on, and
    then does what the real engine does: if it was cancelled meanwhile it ends
    the sentence it was in, otherwise it gives `rest`. With `fails`, it breaks
    down instead of going on."""
    reached, go_on = threading.Event(), threading.Event()

    def tokens(cancelled):
        yield from sentence(first)
        yield START
        yield "And "
        reached.set()
        assert go_on.wait(5)
        tokens.was_told_to_stop = cancelled.is_set()
        if fails:
            raise RuntimeError("the model broke down")
        if not cancelled.is_set():
            yield from (word + " " for word in rest.split())
        yield END

    return tokens, reached, go_on


def test_a_reply_reaches_the_speaker_one_sentence_at_a_time(llm):
    llm.replies("When is the rubbish collected?", sentence("On Tuesday.") + sentence("Bins go out by seven."))
    llm.client.stream_chat("When is the rubbish collected?")
    assert llm.names() == ["llm.started", "llm.sentence", "llm.sentence", "llm.finished"]
    assert llm.sentences() == ["On Tuesday.", "Bins go out by seven."]


def test_the_next_question_is_given_the_turns_before_it(llm):
    llm.replies("When is the rubbish collected?", sentence("On Tuesday."))
    llm.replies("And the recycling?", sentence("On Friday."))
    llm.client.stream_chat("When is the rubbish collected?")
    llm.client.stream_chat("And the recycling?")
    assert llm.engine.asked[0] == ("When is the rubbish collected?", [])
    assert llm.engine.asked[1] == ("And the recycling?", [
        {"role": "user", "content": "When is the rubbish collected?"},
        {"role": "assistant", "content": "On Tuesday."}])


def test_a_cancelled_reply_sends_nothing_more_to_the_speaker(llm):
    """Not even the words it had of the sentence it was in."""
    tokens, reached, go_on = a_reply_that_waits("The deductible is 750 dollars.", "it renews in September.")
    llm.replies("Tell me about the policy.", tokens)
    thread = llm.ask_in_the_background("Tell me about the policy.")
    assert reached.wait(5)
    assert llm.client.abort() is True
    go_on.set()
    thread.join(5)
    assert tokens.was_told_to_stop, "the engine is told, so it stops generating"
    assert llm.sentences() == ["The deductible is 750 dollars."]
    assert llm.names()[-1] == "llm.finished" and "llm.error" not in llm.names()


def test_an_engine_that_breaks_down_is_reported_and_the_reply_ends(llm):
    tokens, reached, go_on = a_reply_that_waits("The deductible is 750 dollars.", "", fails=True)
    llm.replies("Tell me about the policy.", tokens)
    go_on.set()
    llm.client.stream_chat("Tell me about the policy.")
    assert llm.names() == ["llm.started", "llm.sentence", "llm.error", "llm.finished"]
    assert llm.events[2][1] == {"error": "the model broke down"}
    assert llm.client.abort() is False


def test_an_engine_that_breaks_down_after_it_was_cancelled_is_not_an_error(llm):
    tokens, reached, go_on = a_reply_that_waits("The deductible is 750 dollars.", "", fails=True)
    llm.replies("Tell me about the policy.", tokens)
    thread = llm.ask_in_the_background("Tell me about the policy.")
    assert reached.wait(5)
    llm.client.abort()
    go_on.set()
    thread.join(5)
    assert llm.names() == ["llm.started", "llm.sentence", "llm.finished"]


def test_a_reply_that_is_not_cancelled_is_spoken_to_the_end(llm):
    tokens, reached, go_on = a_reply_that_waits("The deductible is 750 dollars.", "it renews in September.")
    llm.replies("Tell me about the policy.", tokens)
    thread = llm.ask_in_the_background("Tell me about the policy.")
    assert reached.wait(5)
    go_on.set()
    thread.join(5)
    assert llm.sentences() == ["The deductible is 750 dollars.", "And it renews in September."]


def test_cancelling_says_whether_there_was_a_reply_to_cancel(llm):
    assert llm.client.abort() is False, "nothing has been asked"
    llm.replies("Hello.", sentence("Hey."))
    llm.client.stream_chat("Hello.")
    assert llm.client.abort() is False, "the reply is finished"
    tokens, reached, go_on = a_reply_that_waits("One.", "two.")
    llm.replies("Count.", tokens)
    thread = llm.ask_in_the_background("Count.")
    assert reached.wait(5)
    assert llm.client.abort() is True
    assert llm.client.abort() is False, "it is cancelled once"
    go_on.set()
    thread.join(5)


def test_the_next_question_cancels_the_reply_to_the_last_and_does_not_bring_it_back(llm):
    """Each reply has its own cancel. With one shared between them, starting
    the second reply cleared it, and the first went on speaking."""
    tokens, reached, go_on = a_reply_that_waits("The deductible is 750 dollars.", "it renews in September.")
    llm.replies("Tell me about the policy.", tokens)
    llm.replies("Actually, when is the rubbish collected?", sentence("On Tuesday."))
    first = llm.ask_in_the_background("Tell me about the policy.")
    assert reached.wait(5)
    llm.client.stream_chat("Actually, when is the rubbish collected?")
    go_on.set()
    first.join(5)
    assert llm.sentences() == ["The deductible is 750 dollars.", "On Tuesday."]
    assert llm.names().count("llm.started") == llm.names().count("llm.finished") == 2


def test_a_reply_that_finishes_does_not_take_the_next_ones_cancel_with_it(llm):
    """The first reply ends while the second is being generated; the second
    can still be cancelled."""
    first_tokens, first_reached, first_go_on = a_reply_that_waits("One.", "two.")
    second_tokens, second_reached, second_go_on = a_reply_that_waits("Three.", "four.")
    llm.replies("First.", first_tokens)
    llm.replies("Second.", second_tokens)
    first = llm.ask_in_the_background("First.")
    assert first_reached.wait(5)
    second = llm.ask_in_the_background("Second.")
    assert second_reached.wait(5)
    first_go_on.set()
    first.join(5)
    assert llm.client.abort() is True
    second_go_on.set()
    second.join(5)
    assert llm.sentences() == ["One.", "Three."]


def test_muting_cancels_the_reply_and_no_reply_is_started_while_muted(llm):
    tokens, reached, go_on = a_reply_that_waits("One.", "two.")
    llm.replies("Count.", tokens)
    thread = llm.ask_in_the_background("Count.")
    assert reached.wait(5)
    llm.bus.emit("mute.toggled", muted=True)
    go_on.set()
    thread.join(5)
    assert llm.sentences() == ["One."]
    llm.client.stream_chat("Count.")
    assert len(llm.engine.asked) == 1 and llm.sentences() == ["One."]


def test_without_the_model_there_is_an_error_and_no_reply(llm):
    llm.engine.loaded = False
    llm.client.stream_chat("Hello.")
    assert llm.names() == ["llm.started", "llm.error", "llm.finished"]
    assert llm.client.abort() is False
