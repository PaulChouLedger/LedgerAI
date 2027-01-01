"""A line typed on the dashboard is answered in text only, in the same conversation as what is said
to her (aura/dialog/conversation.py, aura/llm/client.py).

The user, 31 December: "one turn can be spoken then written on dashbaord. both run the same" and "if
typed, reponse should be text only in the dashboard. puck only reponsds when spoken to".

Both modules are run for real, each with the stand-ins of its own tests. Limit: no model, and not the
page's server (aura/device/upload.py), whose tests are its own.
"""

import time

import pytest
from test_conversation import app                                    # noqa: F401  (fixtures)
from test_llm_client import PASSAGES, a_reply_that_waits, llm       # noqa: F401


def until(true):
    for _ in range(200):
        if true():
            return True
        time.sleep(0.01)
    return False


@pytest.fixture
def typed(llm):                                                     # noqa: F811
    """The client, and everything said on the bus of a turn, spoken or typed, in order."""
    llm.all = []
    for event in ("llm.started", "llm.filler", "llm.sentence", "llm.finished", "llm.error",
                  "chat.started", "chat.sentence", "chat.finished", "chat.refused"):
        llm.bus.on(event, lambda event=event, **values: llm.all.append((event, values)))
    return llm


# ----- The client -----

def test_a_typed_line_is_answered_on_the_dashboards_events_and_on_none_the_speaker_hears(typed):
    typed.replies("When is the rubbish collected?", ["On Tuesday.", "Bins go out by seven."])
    typed.client.answer_typed(7, "When is the rubbish collected?")
    assert typed.all == [("chat.started", {"id": 7, "text": "When is the rubbish collected?"}),
                         ("chat.sentence", {"id": 7, "text": "On Tuesday."}),
                         ("chat.sentence", {"id": 7, "text": "Bins go out by seven."}),
                         ("chat.finished", {"id": 7})]


def test_a_spoken_turn_and_a_typed_one_are_one_conversation(typed):
    for asked, answer in (("Who is the plumber?", "Dev Okafor."), ("What is his number?", "It is on the fridge."), ("And his street?", "Mill Lane.")):
        typed.replies(asked, [answer])
    typed.client.stream_chat("Who is the plumber?")
    typed.client.answer_typed(2, "What is his number?")
    typed.client.stream_chat("And his street?")
    assert [turn["content"] for turn in typed.engine.asked[1][1]] == ["Who is the plumber?", "Dev Okafor."]
    assert [turn["content"] for turn in typed.engine.asked[2][1]] == [
        "Who is the plumber?", "Dev Okafor.", "What is his number?", "It is on the fridge."]


def test_no_phrase_is_said_while_a_typed_line_is_answered_whatever_it_is_given(typed):
    typed.replies("Hello.", ["Hello."])
    typed.client.stream_chat("Hello.")
    typed.replies("Who signed the lease?", ["Mara Voss."])
    typed.engine.passages["Who signed the lease?"] = PASSAGES
    typed.replies("Why was it signed?", ["He moved."])
    typed.client.answer_typed(2, "Who signed the lease?")
    typed.client.answer_typed(3, "Why was it signed?")
    assert typed.filler.asked == [] and "llm.filler" not in typed.names()


def test_what_the_conversation_asks_of_the_last_spoken_answer_is_not_changed_by_a_typed_one(typed):
    typed.replies("Who is that?", ["Can you describe the person?"])
    typed.client.stream_chat("Who is that?")
    typed.replies("Who signed the lease?", ["Mara Voss."])
    typed.engine.passages["Who signed the lease?"] = PASSAGES
    typed.client.answer_typed(2, "Who signed the lease?")
    assert typed.client.last_sentence == "Can you describe the person?" and typed.client.gave_passages is False


def test_a_typed_line_is_refused_while_another_answer_is_written_and_that_answer_goes_on(typed):
    tokens, reached, go_on = a_reply_that_waits("On Tuesday.", "By seven.")
    typed.replies("When?", tokens)
    thread = typed.ask_in_the_background("When?")
    assert reached.wait(5)
    typed.client.answer_typed(2, "And where?")
    go_on.set()
    thread.join(5)
    assert ("chat.refused", {"id": 2, "why": typed.client_module.TYPED_ANSWERING}) in typed.all
    assert "chat.started" not in [event for event, _ in typed.all]
    assert typed.sentences() == ["On Tuesday.", "By seven."] and len(typed.engine.asked) == 1


def test_something_said_to_her_ends_the_typed_answer_before_its_own_begins(typed):
    """In this order, or the page would take the end of the one for the end of the other."""
    import threading
    tokens, reached, go_on = a_reply_that_waits("On Tuesday.", "By seven.")
    typed.replies("When?", tokens)
    typed.replies("What time is it?", ["Noon."])
    thread = threading.Thread(target=typed.client.answer_typed, args=(1, "When?"), daemon=True)
    thread.start()
    assert reached.wait(5)
    typed.client.stream_chat("What time is it?")
    go_on.set()
    thread.join(5)
    assert [event for event, _ in typed.all] == ["chat.started", "chat.sentence", "chat.finished",
                                                 "llm.started", "llm.sentence", "llm.finished"]


@pytest.mark.parametrize("broken", ["muted", "no model", "breaks down", "nothing written"])
def test_a_typed_line_that_gets_no_answer_says_why_and_nothing_is_said_aloud(typed, broken):
    module = typed.client_module

    def breaks(cancelled):
        raise RuntimeError("the model broke down")
        yield
    typed.replies("When?", breaks if broken == "breaks down" else [])
    if broken == "muted":
        typed.bus.emit("mute.toggled", muted=True)
    typed.engine.loaded = broken != "no model"
    typed.client.answer_typed(4, "When?")
    assert ("chat.refused", {"id": 4, "why": module.TYPED_MUTED if broken == "muted" else module.TYPED_NO_ANSWER}) in typed.all
    assert not [event for event, _ in typed.all if event.startswith("llm.")]
    typed.engine.loaded = True
    typed.bus.emit("mute.toggled", muted=False)
    typed.replies("And now?", ["Now."])
    typed.client.answer_typed(5, "And now?")
    assert typed.all[-1] == ("chat.finished", {"id": 5}), "and the next line is answered"


def test_a_typed_answer_stopped_at_the_device_before_its_first_sentence_says_so(typed):
    typed.replies("When?", lambda cancelled: iter(["On Tuesday."] if not typed.client.abort() else ["Too late."]))
    typed.client.answer_typed(1, "When?")
    assert typed.all[1:] == [("chat.refused", {"id": 1, "why": typed.client_module.TYPED_STOPPED}), ("chat.finished", {"id": 1})]


def test_no_word_of_a_typed_line_or_its_answer_is_in_the_log(typed, capsys):
    typed.replies("When is the biopsy?", ["On Tuesday at the clinic."])
    typed.client.answer_typed(1, "When is the biopsy?")
    log = capsys.readouterr().out
    assert "biopsy" not in log and "clinic" not in log


# ----- The conversation -----

@pytest.fixture
def desk(app):                                                      # noqa: F811
    from core.bus import bus
    app.lines, app.refused = [], []
    app.llm.answer_typed = lambda id, text, says=None: app.lines.append((id, text, says() if says else None))
    bus.on("chat.refused", lambda id, why, **_kw: app.refused.append((id, why)))
    app.types = lambda text, id=1: bus.emit("chat.typed", id=id, text=text)
    return app


def test_a_typed_line_goes_to_the_model_and_nothing_is_said_or_stopped_at_the_device(desk):
    desk.speaker.playing = True
    desk.types("What is the deductible?")
    assert until(lambda: desk.lines == [(1, "What is the deductible?", None)])
    assert desk.speaker.said == [] and desk.speaker.interrupted == 0 and desk.llm.aborted == 0 and desk.refused == []


@pytest.mark.parametrize("line", ["Aura, shut down.", "Go to sleep.", "Stop."])
def test_a_typed_line_is_no_command(desk, line):
    desk.types(line)
    assert until(lambda: desk.lines == [(1, line, None)])
    assert desk.events == [] and desk.speaker.said == []


def test_what_a_typed_line_asks_her_to_forget_is_forgotten_and_answered_in_text(desk):
    desk.llm.waiting = ["I get up at six."]
    desk.types("Forget that I get up at six.")
    assert until(lambda: desk.lines)
    assert desk.llm.forgotten and "I get up at six" in desk.lines[0][2] and desk.speaker.said == []


@pytest.mark.parametrize("event, values", [("lock.state", {"locked": True}), ("sleep.ask", {})])
def test_a_typed_line_is_answered_while_she_is_locked_or_asleep_and_she_stays_so(desk, event, values):
    """The user, 31 December, 21:50: whoever types is not at the device, and after a quarter of an hour with
    nobody there she is asleep, and locked when the lock is on."""
    desk.says(event, **values)
    said_before, events_before = list(desk.speaker.said), list(desk.events)
    desk.types("What is the deductible?", id=9)
    assert until(lambda: desk.lines == [(9, "What is the deductible?", None)]) and desk.refused == []
    assert desk.speaker.said == said_before and desk.events == events_before, "not woken, nothing said"
    assert desk.conversation._locked == (event == "lock.state") and desk.conversation._asleep == (event == "sleep.ask")


def test_a_typed_line_is_refused_in_the_first_setup_and_while_she_reads(desk):
    import types
    desk.conversation._in_setup = True
    desk.types("Hello?", id=1)
    desk.says("setup.done")
    desk.llm.reader = types.SimpleNamespace(reading=True, documents=1, left_s=60)
    desk.types("Hello?", id=2)
    assert desk.refused == [(1, desk.module.TYPED_IN_SETUP), (2, desk.module.TYPED_READING)] and desk.lines == []
    desk.conversation._answers_while_reading = True
    desk.types("Hello?", id=3)
    assert until(lambda: desk.lines == [(3, "Hello?", None)])


def test_a_typed_line_does_not_keep_her_awake_but_she_does_not_sleep_in_the_middle_of_answering_it(desk):
    minutes = desk.state.asleep_after_min
    desk.minutes_pass(minutes - 1)
    desk.says("chat.started", id=1, text="Hello?")
    assert not desk.minutes_pass(2).asleep()
    desk.says("chat.finished", id=1)
    assert desk.minutes_pass(0).asleep()


def test_a_typed_line_leaves_her_listening_after_the_spoken_answer_before_it(desk):
    desk.speaker_speaks()
    desk.hears("What is the deductible?")
    desk.answer_is_written()
    desk.types("And the premium?")
    assert until(lambda: desk.lines)
    at = desk.she_has_said_it()
    assert desk.listens_on == [at]


@pytest.mark.parametrize("module", ["llm.reads", "llm.digest_writer"])
def test_what_reads_or_writes_in_the_background_gives_way_to_a_typed_line(module):
    from pathlib import Path
    source = (Path(__file__).resolve().parents[2] / "aura" / (module.replace(".", "/") + ".py")).read_text()
    for event, answering in (("chat.started", "True"), ("chat.finished", "False")):
        assert any(f'bus.on("{event}"' in line and f"answering={answering}" in line for line in source.splitlines())
