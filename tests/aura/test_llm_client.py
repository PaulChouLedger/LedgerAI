"""From the engine's reply to the sentences the speaker is given, and the
conversation so far (aura/llm/client.py).

The client is run for real, on the real bus. The stand-in is the engine: it
replies to each question with the sentences a test gives it, and can wait in
the middle of a reply for the test to do something. The small model that
writes the phrase said meanwhile is a stand-in too: a test gives it the
phrase (its own tests are tests/aura/test_llm_filler.py).

Limit: nothing here loads the model. That the real engine stops generating
when it is told to is in tests/aura/test_llm_engine.py.
"""

import importlib
import sys
import threading
import time
import types
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]

class Engine:
    """Stands in for llm.engine.llm_engine."""

    loaded = True

    def __init__(self):
        self.replies, self.asked, self.passages = {}, [], {}
        self.put_away_calls, self.forgotten = [], []        # the conversations that have ended (RECALLED)

    def put_away(self, findable=False):
        self.put_away_calls.append(findable)
        return 0

    def forget_said(self, what=None):
        self.forgotten.append(what)
        return 0

    def reply(self, prompt, turn_history, abort_event, given=None):
        self.asked.append((prompt, list(turn_history)))
        if given is not None:
            given(self.passages.get(prompt, []))            # what the search found for it: nothing, unless a test says
        yield from self.replies[prompt](abort_event)


class Filler:
    """Stands in for llm.filler.filler: a test writes the phrase itself."""

    def __init__(self):
        self.started, self.asked = 0, []                    # asked: (the question, what to call with the phrase)
        self.there = True                                   # False: there is no small model to ask
        self.plain_one = "Let me look into that."           # "": no phrase is ever said
        self.thinks_one = "One moment."                     # while the conversation so far is read

    def start(self):
        self.started += 1
        return True

    def ask(self, question, then):
        if self.there:
            self.asked.append((question, then))
        return self.there

    def plain(self):
        return self.plain_one

    def thinks(self):
        return self.thinks_one

    def writes(self, phrase, why="", took_s=0.7):
        """The phrase for the question asked last is written."""
        self.asked[-1][1](phrase, why, took_s)


@pytest.fixture
def llm(monkeypatch):
    monkeypatch.syspath_prepend(str(REPO / "aura"))
    for name in ("llm.client", "core.bus"):
        monkeypatch.delitem(sys.modules, name, raising=False)
    engine, filler = Engine(), Filler()
    # The reading of documents through (llm/reads.py, with tests of its own): the client starts it and no more.
    reader = types.SimpleNamespace(started=0, reading=False)
    reader.start = lambda: setattr(reader, "started", reader.started + 1)
    package = importlib.import_module("llm")
    for name, stand_in in (("engine", types.SimpleNamespace(llm_engine=engine)),
                           ("filler", types.SimpleNamespace(filler=filler)),
                           ("reads", types.SimpleNamespace(reader=reader))):
        monkeypatch.setitem(sys.modules, "llm." + name, stand_in)
        monkeypatch.setattr(package, name, stand_in, raising=False)
    module = importlib.import_module("llm.client")
    bus = importlib.import_module("core.bus").bus
    monkeypatch.setattr(module, "PHRASE_NOT_BEFORE_S", 0)    # held: the tests of the delay set it

    clock = types.SimpleNamespace(now=1000.0)
    monkeypatch.setattr(module.time, "monotonic", lambda: clock.now)

    class LLM:
        client, events = module.LLMClient(), []

        def later(self, seconds):
            clock.now += seconds

        def replies(self, question, sentences):
            engine.replies[question] = sentences if callable(sentences) else lambda cancelled: iter(sentences)

        def sentences(self):
            return [values["text"] for event, values in self.events if event == "llm.sentence"]

        def names(self):
            return [event for event, _ in self.events]

        def ask_in_the_background(self, question):
            thread = threading.Thread(target=self.client.stream_chat, args=(question,), daemon=True)
            thread.start()
            return thread

    llm = LLM()
    llm.engine, llm.bus, llm.filler, llm.reader, llm.client_module = engine, bus, filler, reader, module
    # No thread of the keeper's looks whether the conversation is over (it would go on looking after
    # the test, and keep with another test's engine 45 s later): a test says when it is.
    llm.client.keeper.stop()
    for event in ("llm.started", "llm.filler", "llm.sentence", "llm.finished", "llm.error"):
        bus.on(event, lambda event=event, **values: llm.events.append((event, values)))
    yield llm
    bus.clear()


def a_reply_that_waits(first, rest, fails=False):
    """A reply that gives the sentence `first`, then waits until the test lets
    it go on, and then gives the sentence `rest` whether or not it was
    cancelled meanwhile: the engine had the sentence ready when the cancel
    came. With `fails`, it breaks down instead of going on."""
    reached, go_on = threading.Event(), threading.Event()

    def tokens(cancelled):
        yield first
        reached.set()
        assert go_on.wait(5)
        tokens.was_told_to_stop = cancelled.is_set()
        if fails:
            raise RuntimeError("the model broke down")
        yield rest

    return tokens, reached, go_on


def test_a_reply_reaches_the_speaker_one_sentence_at_a_time(llm):
    llm.replies("When is the rubbish collected?", ["On Tuesday.", "Bins go out by seven."])
    llm.client.stream_chat("When is the rubbish collected?")
    assert llm.events == [("llm.started", {"text": "When is the rubbish collected?"}),
                          ("llm.sentence", {"text": "On Tuesday."}),
                          ("llm.sentence", {"text": "Bins go out by seven."}),
                          ("llm.finished", {})]


def test_the_last_sentence_given_to_the_speaker_is_noted_for_the_conversation(llm):
    """When she ended with a question of her own, the conversation listens for the reply to it
    (dialog/conversation.py); a reply that had no sentence has none."""
    assert llm.client.last_sentence == ""
    llm.replies("Who is that?", ["I don't know who you mean.", "Can you describe the person?"])
    llm.replies("Hello.", ["Hello."])
    llm.replies("Hm.", [])
    llm.client.stream_chat("Who is that?")
    assert llm.client.last_sentence == "Can you describe the person?"
    llm.client.stream_chat("Hello.")
    assert llm.client.last_sentence == "Hello."
    llm.client.stream_chat("Hm.")
    assert llm.client.last_sentence == ""


def test_the_log_says_how_long_the_first_thing_for_the_speaker_is_and_whether_it_is_a_whole_sentence(llm, capsys):
    """The wait for an answer is read from this line: when it was written, and how much the model had to write first."""
    llm.replies("Who is the plumber?", ["The plumber is Dev Okafor of Mill Lane,", "whose number is on the fridge.", "He comes on Tuesday."])
    llm.replies("When?", ["On Tuesday.", "At nine, if he is on time."])
    llm.client.stream_chat("Who is the plumber?")
    llm.client.stream_chat("When?")
    assert [line for line in capsys.readouterr().out.splitlines() if "first sentence" in line] == [
        "[llm_client] first sentence to TTS, as far as its first comma (39 chars)",
        "[llm_client] first sentence to TTS (11 chars)"]


def test_a_sentence_that_came_in_two_parts_is_remembered_as_one(llm):
    llm.replies("Who is the plumber?", ["The plumber is Dev Okafor of Mill Lane,", "whose number is on the fridge.", "He comes on Tuesday."])
    llm.replies("When?", ["On Tuesday."])
    llm.client.stream_chat("Who is the plumber?")
    llm.client.stream_chat("When?")
    assert llm.engine.asked[1][1][-1] == {
        "role": "assistant", "content": "The plumber is Dev Okafor of Mill Lane, whose number is on the fridge. He comes on Tuesday."}


def test_the_next_question_is_given_the_turns_before_it(llm):
    llm.replies("When is the rubbish collected?", ["On Tuesday.", "Bins go out by seven."])
    llm.replies("And the recycling?", ["On Friday."])
    llm.client.stream_chat("When is the rubbish collected?")
    llm.client.stream_chat("And the recycling?")
    assert llm.engine.asked[0] == ("When is the rubbish collected?", [])
    assert llm.engine.asked[1] == ("And the recycling?", [
        {"role": "user", "content": "When is the rubbish collected?"},
        {"role": "assistant", "content": "On Tuesday. Bins go out by seven."}])


def rewrites(llm, question, written, sentences):
    """A reply to `question`, which the engine searched for as `written` (a name heard a sound off of
    the documents' own, ingest/named.py), or as it was when `written` is the same."""
    def tokens(cancelled):
        llm.engine.as_heard = [("heard", "written")] if written != question else []
        llm.engine.as_written = written
        yield from sentences
    llm.engine.replies[question] = tokens


def test_the_question_is_kept_in_the_history_as_he_said_it_and_not_as_the_documents_write_it(llm):
    rewrites(llm, "Summarize the investor white paper.", "Summarize the investor Whitepaper.", ["It is about a device."])
    llm.replies("Who is the CEO?", ["It does not say."])
    llm.client.stream_chat("Summarize the investor white paper.")
    llm.client.stream_chat("Who is the CEO?")
    assert llm.engine.asked[1][1][0] == {"role": "user", "content": "Summarize the investor white paper."}


@pytest.mark.parametrize("said, written", [
    ("Summarize the investor white paper.", "Summarize the investor Whitepaper."),
    ("Summarize the investor Whitepaper.", "Summarize the investor Whitepaper.")])
def test_a_follow_up_after_a_summary_keeps_to_its_document_however_the_name_was_heard(llm, said, written):
    """The thread (ingest/memory/thread.py) knows a question as the engine was asked it, and goes on
    from it only while the turns before have it: until 29 December the history had the question as
    the documents write it, the thread dropped the document after the first answer, and the follow-ups
    of a summary of the white paper were given the passages of a conversation."""
    thread = importlib.import_module("ingest.memory.thread").Thread()
    found = importlib.import_module("ingest.records").Found
    paper = found("paper.pdf", "", "It is about a device.", 0.8, id=7)
    replying = llm.engine.reply

    def reply(prompt, turn_history, abort_event, given=None):
        thread.keep_to([turn["content"] for turn in turn_history if turn["role"] == "user"])
        yield from replying(prompt, turn_history, abort_event, given)
        thread.read(prompt, [paper])

    llm.engine.reply = reply
    rewrites(llm, said, written, ["It is about a device."])
    llm.replies("Who is the CEO?", ["It does not say."])
    llm.replies("Does it say who the CEO is?", ["It does not."])
    llm.client.stream_chat(said)
    llm.client.stream_chat("Who is the CEO?")
    llm.client.stream_chat("Does it say who the CEO is?")
    assert thread.subject is not None and thread.subject.files == ("paper.pdf",)
    assert thread.subject.questions == [said, "Who is the CEO?", "Does it say who the CEO is?"]


def test_the_model_is_shown_the_last_turns_and_the_oldest_go_ten_at_a_time(llm):
    """So that what is kept of the conversation as read (llm/engine.py, KEEP_THE_CONVERSATION) is the
    beginning of the next prompt for ten questions in a row, and not read whole at every one."""
    module = sys.modules["llm.client"]
    assert (module.MAX_TURNS, module.DROP_TURNS) == (20, 10)
    shown_at = []
    for number in range(module.MAX_TURNS + module.DROP_TURNS + 2):
        llm.replies(f"Question {number}.", [f"Answer {number}."])
        llm.client.stream_chat(f"Question {number}.")
        shown_at.append([turn["content"] for turn in llm.engine.asked[-1][1]])
    assert len(shown_at[module.MAX_TURNS]) == 2 * module.MAX_TURNS, "twenty turns are shown"
    assert shown_at[module.MAX_TURNS][:2] == ["Question 0.", "Answer 0."]
    after = shown_at[module.MAX_TURNS + 1]
    assert len(after) == 2 * (module.MAX_TURNS + 1 - module.DROP_TURNS), "the oldest ten go at once"
    assert after[:2] == [f"Question {module.DROP_TURNS}.", f"Answer {module.DROP_TURNS}."]
    between = shown_at[module.MAX_TURNS + 1:module.MAX_TURNS + module.DROP_TURNS + 1]
    for one, then in zip(between, between[1:]):
        assert then[:len(one)] == one, "each prompt begins with the turns of the one before"
    assert shown_at[module.MAX_TURNS + module.DROP_TURNS + 1][:1] == [f"Question {2 * module.DROP_TURNS}."], "and ten go again"


def test_with_one_dropped_at_a_time_the_last_few_turns_are_shown_as_before(llm, monkeypatch):
    module = sys.modules["llm.client"]
    monkeypatch.setattr(module, "MAX_TURNS", 4)
    monkeypatch.setattr(module, "DROP_TURNS", 1)
    for number in range(6):
        llm.replies(f"Question {number}.", [f"Answer {number}."])
        llm.client.stream_chat(f"Question {number}.")
    shown = [turn["content"] for turn in llm.engine.asked[-1][1]]
    assert len(shown) == 8 and shown[:2] == ["Question 1.", "Answer 1."] and shown[-2:] == ["Question 4.", "Answer 4."]


def test_a_question_asked_soon_after_the_last_reply_belongs_to_the_conversation(llm):
    module = sys.modules["llm.client"]
    llm.replies("Who is the plumber?", ["Dev Okafor."])
    llm.replies("What is his number?", ["555 0127."])
    llm.client.stream_chat("Who is the plumber?")
    llm.later(module.CONVERSATION_ENDS_AFTER_S)
    llm.client.stream_chat("What is his number?")
    assert [turn["content"] for turn in llm.engine.asked[1][1]] == ["Who is the plumber?", "Dev Okafor."]


def test_a_question_asked_long_after_the_last_reply_begins_a_new_conversation(llm):
    module = sys.modules["llm.client"]
    for question in ("Who is the plumber?", "What is his number?", "And the electrician's?"):
        llm.replies(question, ["An answer."])
    llm.client.stream_chat("Who is the plumber?")
    llm.later(module.CONVERSATION_ENDS_AFTER_S + 1)
    llm.client.stream_chat("What is his number?")
    assert llm.engine.asked[1] == ("What is his number?", [])
    # ... and the new conversation is kept like any other
    llm.later(10)
    llm.client.stream_chat("And the electrician's?")
    assert [turn["content"] for turn in llm.engine.asked[2][1]] == ["What is his number?", "An answer."]


def test_the_time_is_counted_from_the_last_reply_not_from_the_first(llm):
    module = sys.modules["llm.client"]
    for number in range(4):
        llm.replies(f"Question {number}.", [f"Answer {number}."])
        llm.client.stream_chat(f"Question {number}.")
        llm.later(module.CONVERSATION_ENDS_AFTER_S - 1)
    assert len(llm.engine.asked[3][1]) == 2 * 3, "three turns, each within the time of the one before"


def test_a_reply_cut_short_is_remembered_as_far_as_it_was_spoken(llm):
    tokens, reached, go_on = a_reply_that_waits("The deductible is 750 dollars.", "It renews in September.")
    llm.replies("Tell me about the policy.", tokens)
    llm.replies("Go on.", ["It renews in September."])
    thread = llm.ask_in_the_background("Tell me about the policy.")
    assert reached.wait(5)
    llm.client.abort()
    go_on.set()
    thread.join(5)
    llm.client.stream_chat("Go on.")
    assert llm.engine.asked[1] == ("Go on.", [
        {"role": "user", "content": "Tell me about the policy."},
        {"role": "assistant", "content": "The deductible is 750 dollars."}])


def test_a_question_that_got_no_reply_is_not_remembered(llm):
    llm.replies("Tell me about the policy.", [])
    llm.replies("Hello.", ["Hello."])
    llm.client.stream_chat("Tell me about the policy.")
    llm.client.stream_chat("Hello.")
    assert llm.engine.asked[1] == ("Hello.", [])


def test_a_cancelled_reply_sends_nothing_more_to_the_speaker(llm):
    """Not even a sentence the engine had ready when the cancel came."""
    tokens, reached, go_on = a_reply_that_waits("The deductible is 750 dollars.", "It renews in September.")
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
    tokens, reached, go_on = a_reply_that_waits("The deductible is 750 dollars.", "It renews in September.")
    llm.replies("Tell me about the policy.", tokens)
    thread = llm.ask_in_the_background("Tell me about the policy.")
    assert reached.wait(5)
    go_on.set()
    thread.join(5)
    assert llm.sentences() == ["The deductible is 750 dollars.", "It renews in September."]


def test_cancelling_says_whether_there_was_a_reply_to_cancel(llm):
    assert llm.client.abort() is False, "nothing has been asked"
    llm.replies("Hello.", ["Hello."])
    llm.client.stream_chat("Hello.")
    assert llm.client.abort() is False, "the reply is finished"
    tokens, reached, go_on = a_reply_that_waits("One.", "Two.")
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
    tokens, reached, go_on = a_reply_that_waits("The deductible is 750 dollars.", "It renews in September.")
    llm.replies("Tell me about the policy.", tokens)
    llm.replies("Actually, when is the rubbish collected?", ["On Tuesday."])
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
    first_tokens, first_reached, first_go_on = a_reply_that_waits("One.", "Two.")
    second_tokens, second_reached, second_go_on = a_reply_that_waits("Three.", "Four.")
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
    tokens, reached, go_on = a_reply_that_waits("One.", "Two.")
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


# ----- The phrase said while an answer is worked out -----

PASSAGES = ["a passage of the lease"]


def a_reply_that_reads_first(sentences):
    """A reply whose first sentence comes only when the test lets it: the model is reading the passages."""
    reading, go_on = threading.Event(), threading.Event()

    def tokens(cancelled):
        reading.set()
        assert go_on.wait(5)
        yield from sentences

    return tokens, reading, go_on


def test_a_question_that_is_given_passages_has_a_phrase_said_before_its_answer(llm, capsys):
    """The user, 14 December: a phrase only for a question that is given passages, written from the question
    while the model reads them, and the answer after it."""
    tokens, reading, go_on = a_reply_that_reads_first(["Mara Voss signed it.", "In March."])
    llm.replies("Who signed the lease?", tokens)
    llm.engine.passages["Who signed the lease?"] = PASSAGES
    asking = llm.ask_in_the_background("Who signed the lease?")
    assert reading.wait(5)
    assert [question for question, _ in llm.filler.asked] == ["Who signed the lease?"]
    llm.filler.writes("Let me check the lease.")
    go_on.set()
    asking.join(5)
    assert llm.events == [("llm.started", {"text": "Who signed the lease?"}),
                          ("llm.filler", {"text": "Let me check the lease."}),
                          ("llm.sentence", {"text": "Mara Voss signed it."}),
                          ("llm.sentence", {"text": "In March."}),
                          ("llm.finished", {})]
    assert '[llm_client] While the answer is worked out: "Let me check the lease." (written in 0.70 s)' \
        in capsys.readouterr().out


def test_a_question_that_is_given_no_passages_has_no_phrase(llm):
    """General knowledge, a remark, a question about herself: the answer's first sentence is there in a second,
    and the small model is not asked."""
    llm.replies("What is the capital of France?", ["Paris."])
    llm.client.stream_chat("What is the capital of France?")
    assert llm.filler.asked == []
    assert llm.names() == ["llm.started", "llm.sentence", "llm.finished"]


def test_a_reply_given_no_passages_that_reads_the_conversation_so_far_has_a_phrase_at_once(llm, monkeypatch, capsys):
    """The user, 23 December: the turns of the conversation so far are a wait as the passages are, and the phrase
    is not held for them, nor of looking something up, nor the small model's."""
    monkeypatch.setattr(llm.client_module, "PHRASE_NOT_BEFORE_S", 1.2)
    llm.replies("What is the capital of France?", ["Paris."])
    llm.client.stream_chat("What is the capital of France?")
    assert "llm.filler" not in llm.names(), "the first of a conversation reads nothing before"
    llm.events.clear()
    llm.replies("And of Spain?", ["Madrid."])
    llm.client.stream_chat("And of Spain?")
    assert llm.events == [("llm.started", {"text": "And of Spain?"}), ("llm.filler", {"text": "One moment."}),
                          ("llm.sentence", {"text": "Madrid."}), ("llm.finished", {})]
    assert llm.filler.asked == []
    assert '[llm_client] While the answer is worked out: "One moment." (1 turn(s) of the conversation are read first)' \
        in capsys.readouterr().out


@pytest.mark.parametrize("said, phrases", [
    ("Okay, thank you. Bye.", 0), ("No, thank you. That's all.", 0), ("Never mind.", 0),
    ("Thank you. And of Spain?", 1), ("Why is that?", 1)])
def test_what_ends_the_conversation_has_no_phrase_and_a_follow_up_has(llm, said, phrases):
    """The Orin NX, 30 December: "Give me a moment." was said to "Okay, thank you. Bye." after seven turns."""
    for question in ("What is the capital of France?", "And of Italy?", "And of Norway?"):
        llm.replies(question, ["Paris."])
        llm.client.stream_chat(question)
    llm.events.clear()
    llm.replies(said, ["You're welcome.", "Goodbye."])
    llm.client.stream_chat(said)
    assert len([event for event, _values in llm.events if event == "llm.filler"]) == phrases
    assert [values["text"] for event, values in llm.events if event == "llm.sentence"] == ["You're welcome.", "Goodbye."]


@pytest.mark.parametrize("said, simple", [
    ("What year is it?", True), ("What day is it today?", True), ("And what time is it?", True),      # the test puck, 31 December
    ("Okay. What's the date?", True), ("Can you tell me what time it is?", True), ("Who wrote Hamlet?", True),
    ("How far is the moon?", True), ("Is Sunday the third?", True),
    ("Why is that?", False), ("And of Spain?", False), ("How do I bake bread?", False), ("What should I cook tonight?", False),
    ("What do you think of it?", False), ("What's the difference between a lake and a pond?", False),
    ("What is the plan for tomorrow?", False), ("What time is it? And what day?", False), ("I'm tired.", False),
    ("What is the name of the long river that runs through the middle of Paris?", False),
])
def test_one_simple_thing_asked_outright_has_no_phrase_and_what_is_to_be_thought_about_has(llm, said, simple):
    """The user, 31 December: "simple direct questions should not trigger filler phrases"; "One moment." was said
    before the year, and "Let me think." before the day."""
    llm.replies("What is the capital of France?", ["Paris."])
    llm.client.stream_chat("What is the capital of France?")
    llm.events.clear()
    llm.replies(said, ["It is."])
    llm.client.stream_chat(said)
    assert ("llm.filler" not in llm.names()) == simple


@pytest.mark.parametrize("said, thanks", [("Okay, thank you.", True), ("Thanks a lot.", True), ("Yes, thank you.", False),
                                          ("Thank you. Why is that so?", False)])
def test_thanks_alone_has_no_phrase_after_a_conversation(llm, said, thanks):
    """The Orin NX, 1 January: "One moment." before the answer to "Okay, thank you.\""""
    llm.replies("What is the capital of France?", ["Paris."])
    llm.client.stream_chat("What is the capital of France?")
    llm.events.clear()
    llm.replies(said, ["You're welcome."])
    llm.client.stream_chat(said)
    assert ("llm.filler" not in llm.names()) == thanks


def test_one_simple_thing_that_is_given_passages_keeps_its_phrase_of_looking(llm):
    llm.replies("Hello there.", ["Hello."])
    llm.client.stream_chat("Hello there.")
    llm.replies("Who signed the lease?", ["Mara Voss."])
    llm.engine.passages["Who signed the lease?"] = PASSAGES
    llm.client.stream_chat("Who signed the lease?")
    assert [question for question, _ in llm.filler.asked] == ["Who signed the lease?"]


def test_what_ends_the_conversation_has_no_phrase_while_a_look_for_memory_has_the_model(llm):
    llm.client.keeper._working.acquire()
    try:
        llm.replies("Never mind.", ["Okay."])
        llm.client.stream_chat("Never mind.")
    finally:
        llm.client.keeper._working.release()
    assert "llm.filler" not in llm.names()


def test_a_reply_that_waits_for_a_look_for_memory_has_a_phrase_at_once(llm):
    """The look has the model until its next token is written: the first question of a conversation waits for it."""
    llm.client.keeper._working.acquire()
    try:
        llm.replies("What is the capital of France?", ["Paris."])
        llm.client.stream_chat("What is the capital of France?")
    finally:
        llm.client.keeper._working.release()
    assert ("llm.filler", {"text": "One moment."}) in llm.events


def test_a_reply_that_is_given_passages_after_it_was_given_none_has_one_phrase(llm):
    """What the search is not sure of is asked without it first, and read when she does not know: the phrase
    said for the first wait stands for the second, and the reply was given passages."""
    def given_none_then_passages(prompt, turn_history, abort_event, given=None):
        given([])
        given(PASSAGES)
        yield "Mara Voss signed it."
    llm.replies("Hello there.", ["Hello."])
    llm.client.stream_chat("Hello there.")
    llm.events.clear()
    llm.engine.reply = given_none_then_passages
    llm.client.stream_chat("Why was it signed?")
    assert [values["text"] for event, values in llm.events if event == "llm.filler"] == ["One moment."]
    assert llm.filler.asked == [] and llm.client.gave_passages is True


def test_a_reply_given_no_passages_has_no_phrase_of_the_other_kind_when_there_is_none(llm):
    llm.filler.thinks_one = ""
    for question in ("Hello there.", "And of Spain?"):
        llm.replies(question, ["Okay."])
        llm.client.stream_chat(question)
    assert "llm.filler" not in llm.names()


def test_the_client_says_whether_the_reply_asked_for_last_was_given_passages(llm):
    """The conversation listens for a reply to what was answered from the documents, whatever its words."""
    assert llm.client.gave_passages is False
    llm.replies("The boiler says F2.", ["That is low pressure."])
    llm.engine.passages["The boiler says F2."] = PASSAGES
    llm.client.stream_chat("The boiler says F2.")
    assert llm.client.gave_passages is True
    llm.replies("Good to know.", ["Okay."])
    llm.client.stream_chat("Good to know.")
    assert llm.client.gave_passages is False, "it is of the last reply, not of any before"


# ── What the user tells her of himself (llm/keeps.py) ───────────────────────

def test_what_the_user_says_waits_with_the_keeper_until_the_conversation_has_ended(llm):
    heard = []
    llm.client.keeper.heard = heard.append
    for question in ("I get up at six every day.", "What time is it?"):
        llm.replies(question, ["Noted."])
        llm.client.stream_chat(question)
    assert heard == ["I get up at six every day.", "What time is it?"]


def test_what_is_said_while_she_is_muted_or_has_no_model_is_not_kept(llm):
    heard = []
    llm.client.keeper.heard = heard.append
    llm.bus.emit("mute.toggled", muted=True)
    llm.client.stream_chat("I get up at six every day.")
    llm.bus.emit("mute.toggled", muted=False)
    llm.engine.loaded = False
    llm.client.stream_chat("I get up at six every day.")
    assert heard == []


@pytest.mark.parametrize("event", ["sleep.begin", "shutdown.begin", "restart.begin"])
def test_put_to_sleep_or_shut_down_the_conversation_is_over_at_once(llm, event):
    """The 45 seconds are not waited for: the power may go."""
    over = threading.Event()
    llm.client.keeper.over = over.set
    llm.bus.emit(event)
    assert over.wait(2)
    # ... and what was asked and answered is put away, findable at once (llm/engine.py, RECALLED)
    for _ in range(100):
        if llm.engine.put_away_calls:
            break
        time.sleep(0.02)
    assert llm.engine.put_away_calls == [True]


def test_told_to_forget_something_the_conversation_so_far_is_not_answered_from_or_kept(llm):
    llm.client.keeper._stop.set()
    for said in ("My car is a red Volvo.", "I get up at six every day."):
        llm.replies(said, ["Noted."])
        llm.client.stream_chat(said)
    assert llm.client.forgot("my car") == ["My car is a red Volvo."]
    assert llm.client.keeper._said == ["I get up at six every day."]
    assert llm.engine.forgotten == ["my car"], "and the engine is told: nothing of it is put away or recalled"
    llm.replies("What car do I drive?", ["I did not find it."])
    llm.client.stream_chat("What car do I drive?")
    assert llm.engine.asked[-1] == ("What car do I drive?", []), "the turns before it are not shown"
    assert llm.client.forgot("my boat") == []


def test_the_keeper_asks_the_engine_and_keeps_nothing_while_a_reply_is_worked_out(llm):
    asked = []
    llm.engine.chat_direct = lambda *said, **how: asked.append((said, how)) or "none"
    llm.engine.instructions_again = lambda: asked.append("again")
    keeper = llm.client.keeper
    keeper._stop.set()                      # no thread looks: the test says when the conversation is over
    assert keeper._busy() is False
    llm.replies("I get up at six every day.", ["Noted."])
    llm.client.stream_chat("I get up at six every day.")
    assert keeper.over() == []
    (said, how), again = asked
    assert said[1] == "1. I get up at six every day." and how["again"] is False and again == "again"
    llm.client._reply = object()
    assert keeper._busy() is True


def test_the_small_model_is_started_with_the_client_and_not_at_the_first_question(llm):
    assert llm.filler.started == 1 and llm.filler.asked == []


def test_documents_are_read_through_from_when_there_is_a_client_and_the_conversation_finds_the_reader_on_it(llm):
    assert llm.reader.started == 1 and llm.client.reader is llm.reader


def test_a_phrase_that_fails_its_test_is_not_said_and_a_plain_one_is_said_in_its_place(llm, capsys):
    """The user, 16 December: "if RAG is engaged in anyway, filler phrase should be used". On the Orin NX a
    reply to her answer waited nine seconds in silence: the small model had written "she's" for a name."""
    tokens, reading, go_on = a_reply_that_reads_first(["In May."])
    llm.replies("When does the lease end?", tokens)
    llm.engine.passages["When does the lease end?"] = PASSAGES
    asking = llm.ask_in_the_background("When does the lease end?")
    assert reading.wait(5)
    llm.filler.writes("Let me check the renewal fee.", why="words of its own: renewal fee", took_s=0.81)
    go_on.set()
    asking.join(5)
    assert llm.events == [("llm.started", {"text": "When does the lease end?"}),
                          ("llm.filler", {"text": "Let me look into that."}),
                          ("llm.sentence", {"text": "In May."}),
                          ("llm.finished", {})]
    said = capsys.readouterr().out
    assert ('[llm_client] The small model\'s phrase is not said: "Let me check the renewal fee." '
            "(words of its own: renewal fee); written in 0.81 s") in said
    assert '[llm_client] While the answer is worked out: "Let me look into that." (in its place)' in said


def test_with_no_small_model_to_ask_the_plain_phrase_is_said_at_once(llm, capsys):
    """Its file is not there, or its process has ended too often: the documents are read all the same."""
    llm.filler.there = False
    llm.replies("Who signed the lease?", ["Mara Voss signed it."])
    llm.engine.passages["Who signed the lease?"] = PASSAGES
    llm.client.stream_chat("Who signed the lease?")
    assert llm.names() == ["llm.started", "llm.filler", "llm.sentence", "llm.finished"]
    assert ('[llm_client] While the answer is worked out: "Let me look into that." '
            "(there is no small model to write one)") in capsys.readouterr().out


def test_with_the_phrases_switched_off_nothing_is_said_in_place_of_one(llm):
    """`ENABLED` and `PLAIN` in llm/filler.py: the filler has no plain phrase to give then."""
    llm.filler.there, llm.filler.plain_one = False, ""
    llm.replies("Who signed the lease?", ["Mara Voss signed it."])
    llm.engine.passages["Who signed the lease?"] = PASSAGES
    llm.client.stream_chat("Who signed the lease?")
    assert llm.names() == ["llm.started", "llm.sentence", "llm.finished"]


def test_a_plain_phrase_is_not_said_after_the_answers_first_sentence_or_for_a_reply_called_off(llm):
    """As the small model's own is not: it would be said in the middle of the answer, or after "Stop."."""
    tokens, reached, go_on = a_reply_that_waits("Mara Voss signed it.", "In March.")
    llm.replies("Who signed the lease?", tokens)
    llm.engine.passages["Who signed the lease?"] = PASSAGES
    asking = llm.ask_in_the_background("Who signed the lease?")
    assert reached.wait(5)
    llm.filler.writes("Let me check the landlord.", why="words of its own: landlord", took_s=2.5)
    go_on.set()
    asking.join(5)
    assert "llm.filler" not in llm.names()

    tokens, reading, go_on = a_reply_that_reads_first(["Dev Okafor."])
    llm.replies("Who is the plumber?", tokens)
    llm.engine.passages["Who is the plumber?"] = PASSAGES
    asking = llm.ask_in_the_background("Who is the plumber?")
    assert reading.wait(5)
    assert llm.client.abort()
    llm.filler.writes("Let me check the heating.", why="words of its own: heating")
    go_on.set()
    asking.join(5)
    assert "llm.filler" not in llm.names()


def test_a_reply_that_is_given_no_passages_has_no_plain_phrase_either(llm):
    llm.filler.there = False
    llm.replies("What is the capital of France?", ["Paris."])
    llm.client.stream_chat("What is the capital of France?")
    assert llm.names() == ["llm.started", "llm.sentence", "llm.finished"]


def test_a_phrase_that_comes_after_the_answers_first_sentence_is_not_said(llm, capsys):
    """It would be said in the middle of the answer."""
    tokens, reached, go_on = a_reply_that_waits("Mara Voss signed it.", "In March.")
    llm.replies("Who signed the lease?", tokens)
    llm.engine.passages["Who signed the lease?"] = PASSAGES
    asking = llm.ask_in_the_background("Who signed the lease?")
    assert reached.wait(5)
    llm.filler.writes("Let me check the lease.", took_s=2.5)
    go_on.set()
    asking.join(5)
    assert llm.names() == ["llm.started", "llm.sentence", "llm.sentence", "llm.finished"]
    assert "it was written in 2.50 s, and the answer was there first or was called off" in capsys.readouterr().out


def test_a_phrase_that_comes_when_the_reply_is_over_is_not_said(llm):
    """A reply that broke down or said nothing: a phrase alone would promise an answer that does not come."""
    llm.replies("Who signed the lease?", [])
    llm.engine.passages["Who signed the lease?"] = PASSAGES
    llm.client.stream_chat("Who signed the lease?")
    llm.filler.writes("Let me check the lease.")
    assert llm.names() == ["llm.started", "llm.finished"]


def test_a_phrase_for_a_question_that_was_called_off_is_not_said(llm):
    """"Stop.", or the next question: nothing more of that reply reaches the speaker, its phrase included."""
    tokens, reading, go_on = a_reply_that_reads_first(["Mara Voss signed it."])
    llm.replies("Who signed the lease?", tokens)
    llm.engine.passages["Who signed the lease?"] = PASSAGES
    asking = llm.ask_in_the_background("Who signed the lease?")
    assert reading.wait(5)
    assert llm.client.abort()
    llm.filler.writes("Let me check the lease.")
    go_on.set()
    asking.join(5)
    assert llm.names() == ["llm.started", "llm.finished"]


def test_the_phrase_of_the_question_before_is_not_said_for_the_next(llm):
    tokens, reading, go_on = a_reply_that_reads_first(["Mara Voss signed it."])
    llm.replies("Who signed the lease?", tokens)
    llm.replies("And who is the plumber?", ["Dev Okafor."])
    llm.engine.passages["Who signed the lease?"] = PASSAGES
    first = llm.ask_in_the_background("Who signed the lease?")
    assert reading.wait(5)
    llm.client.stream_chat("And who is the plumber?")       # which cancels the first
    llm.filler.asked[0][1]("Let me check the lease.", "", 0.7)
    go_on.set()
    first.join(5)
    assert "llm.filler" not in llm.names()


def held_for(llm, monkeypatch, seconds):
    monkeypatch.setattr(sys.modules["llm.client"], "PHRASE_NOT_BEFORE_S", seconds)


def until(happened, within=3.0):
    deadline = time.perf_counter() + within         # (time.monotonic is the test's clock, which stands still)
    while not happened():
        assert time.perf_counter() < deadline
        time.sleep(0.01)


def test_a_phrase_written_at_once_waits_until_it_is_time_and_is_said_before_the_answer(llm, monkeypatch, capsys):
    """The user, 20 December: the phrase came the instant he stopped talking, and the silence was all after it."""
    held_for(llm, monkeypatch, 0.3)
    tokens, reading, go_on = a_reply_that_reads_first(["Mara Voss signed it."])
    llm.replies("Who signed the lease?", tokens)
    llm.engine.passages["Who signed the lease?"] = PASSAGES
    asking = llm.ask_in_the_background("Who signed the lease?")
    assert reading.wait(5)
    llm.filler.writes("Let me check the lease.")
    assert "llm.filler" not in llm.names(), "not yet"
    until(lambda: "llm.filler" in llm.names())
    go_on.set()
    asking.join(5)
    assert llm.names() == ["llm.started", "llm.filler", "llm.sentence", "llm.finished"]
    assert '"Let me check the lease." (written in 0.70 s; held 0.30 s)' in capsys.readouterr().out


def test_a_phrase_still_held_when_the_answer_begins_is_not_said(llm, monkeypatch, capsys):
    held_for(llm, monkeypatch, 0.3)
    tokens, reading, go_on = a_reply_that_reads_first(["Mara Voss signed it."])
    llm.replies("Who signed the lease?", tokens)
    llm.engine.passages["Who signed the lease?"] = PASSAGES
    asking = llm.ask_in_the_background("Who signed the lease?")
    assert reading.wait(5)
    llm.filler.writes("Let me check the lease.")
    go_on.set()
    asking.join(5)
    until(lambda: "was held 0.30 s, and the answer was there first" in capsys.readouterr().out)
    assert llm.names() == ["llm.started", "llm.sentence", "llm.finished"]


def test_a_phrase_held_for_a_reply_that_is_called_off_is_not_said(llm, monkeypatch):
    held_for(llm, monkeypatch, 0.3)
    tokens, reading, go_on = a_reply_that_reads_first(["Mara Voss signed it."])
    llm.replies("Who signed the lease?", tokens)
    llm.engine.passages["Who signed the lease?"] = PASSAGES
    asking = llm.ask_in_the_background("Who signed the lease?")
    assert reading.wait(5)
    llm.filler.writes("Let me check the lease.")
    assert llm.client.abort()
    time.sleep(0.5)
    go_on.set()
    asking.join(5)
    assert "llm.filler" not in llm.names()


def test_a_phrase_written_when_it_is_time_already_is_said_at_once(llm, monkeypatch):
    """The time is counted from the question: what waited for her answer without the passages first
    (llm/engine.py, SURE_FROM) waits no longer for its phrase."""
    held_for(llm, monkeypatch, 1.2)
    tokens, reading, go_on = a_reply_that_reads_first(["Mara Voss signed it."])
    llm.replies("Who signed the lease?", tokens)
    llm.engine.passages["Who signed the lease?"] = PASSAGES
    asking = llm.ask_in_the_background("Who signed the lease?")
    assert reading.wait(5)
    llm.later(1.5)
    llm.filler.writes("Let me check the lease.")
    assert llm.names() == ["llm.started", "llm.filler"]
    go_on.set()
    asking.join(5)


def test_the_plain_phrase_waits_as_the_small_models_does(llm, monkeypatch):
    held_for(llm, monkeypatch, 0.3)
    llm.filler.there = False
    tokens, reading, go_on = a_reply_that_reads_first(["Mara Voss signed it."])
    llm.replies("Who signed the lease?", tokens)
    llm.engine.passages["Who signed the lease?"] = PASSAGES
    asking = llm.ask_in_the_background("Who signed the lease?")
    assert reading.wait(5)
    assert "llm.filler" not in llm.names()
    until(lambda: "llm.filler" in llm.names())
    go_on.set()
    asking.join(5)
    assert llm.names() == ["llm.started", "llm.filler", "llm.sentence", "llm.finished"]


def test_the_phrase_is_no_part_of_the_turn_the_model_is_shown(llm):
    """It is not the model's own: shown it as its answer's beginning, it would begin every answer so."""
    tokens, reading, go_on = a_reply_that_reads_first(["Mara Voss signed it."])
    llm.replies("Who signed the lease?", tokens)
    llm.replies("When?", ["In March."])
    llm.engine.passages["Who signed the lease?"] = PASSAGES
    asking = llm.ask_in_the_background("Who signed the lease?")
    assert reading.wait(5)
    llm.filler.writes("Let me check the lease.")
    go_on.set()
    asking.join(5)
    llm.client.stream_chat("When?")
    assert llm.engine.asked[1] == ("When?", [{"role": "user", "content": "Who signed the lease?"},
                                             {"role": "assistant", "content": "Mara Voss signed it."}])


def test_the_client_says_whether_there_was_an_answer(llm):
    """The conversation listens for a reply after an answer, and a phrase alone is none."""
    llm.replies("Who signed the lease?", ["Mara Voss signed it."])
    llm.replies("Who is the plumber?", [])
    assert llm.client.stream_chat("Who signed the lease?") is True
    assert llm.client.stream_chat("Who is the plumber?") is False
    llm.bus.emit("mute.toggled", muted=True)
    assert llm.client.stream_chat("Who signed the lease?") is False
