"""The phrase she says while an answer is worked out, on the screen as it runs (aura/screen/screen.py): her
bubble has the phrase while she says it, and the dots again when she has said it and the answer is still
to come.

The user at a puck, 15 December: he asked for his expenses to be summarized, she said "Let me summarize
your expenses for this month." and the answer came eleven seconds later. The phrase stood in her bubble all
that time, where he expected the dots: it looked frozen, or finished.

What the face makes of each event is in tests/aura/test_screen_face.py; here it is that the screen is told
of the phrase (the app's client says "llm.filler" on the bus) and that the bubble shows what the face says.
The screen runs in a process of its own with the environment tools/ui/setup.sh makes, on Qt's "offscreen"
platform. Skipped where that environment is not there.
"""
import json
import os
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
PYTHON = REPO / ".venv-ui" / "bin" / "python"

pytestmark = pytest.mark.skipif(not PYTHON.exists(), reason="tools/ui/setup.sh has not been run here")

RUN = r'''
import json, sys, threading, time
sys.path.insert(0, sys.argv[1])                 # the app's folder, as aura.py has it
from PySide6.QtCore import QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickItem
from core.bus import bus
from screen.screen import Screen

app = QGuiApplication([])
shown = Screen(side=540, setup=False)
face = shown.view.rootObject()
seen = {}

def named(name, item=None):
    """A bubble of the conversation's list, whose rows are found by going through what is drawn."""
    for child in QQuickItem.childItems(item or face):
        if child.objectName() == name:
            return child
        if (found := named(name, child)) is not None:
            return found

def look(name, done):
    hers, his = named("answer"), named("heard")
    seen[name] = {"mode": face.property("mode"), "asked": his.property("shown"),
                  "in her bubble": hers.property("shown") if not hers.property("waiting") else "",
                  "the dots": hers.property("waiting"), "her bubble is there": hers.property("opacity") > 0.99,
                  "as wide as": round(hers.property("width"))}
    done.set()

def the_app():
    """The app's own threads say what happens; the screen hears it on Qt's."""
    time.sleep(0.8)
    for step, said in json.loads(sys.argv[2]):
        if step == "look":
            time.sleep(0.6)                     # what was said has reached the face, and the bubble has come or gone
            done = threading.Event()
            QTimer.singleShot(0, app, lambda: look(said, done))
            assert done.wait(10)
        else:
            bus.emit(step, **said)
            time.sleep(0.05)
    QTimer.singleShot(0, app, lambda: (print(json.dumps(seen)), app.quit()))

threading.Thread(target=the_app, daemon=True).start()
app.exec()
'''

QUESTION, PHRASE = "Summarize my expenses.", "Let me summarize your expenses for this month."
ANSWER = "You spent 412 dollars this month."
ASKED = [["boot.complete", {}], ["listener.state", {"state": "waiting"}], ["listener.state", {"state": "listening"}],
         ["listener.state", {"state": "transcribing"}], ["transcript.heard", {"text": QUESTION}],
         ["llm.started", {"text": QUESTION}], ["listener.state", {"state": "waiting"}]]


def run(steps):
    ran = subprocess.run([str(PYTHON), "-B", "-c", RUN, str(REPO / "aura"), json.dumps(steps)], capture_output=True, text=True,
                         timeout=120, env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
    assert ran.returncode == 0, ran.stdout + ran.stderr
    return json.loads(ran.stdout.splitlines()[-1])


@pytest.fixture(scope="module")
def seen():
    return run(ASKED + [
        ["look", "asked"],
        ["llm.filler", {"text": PHRASE}], ["tts.started", {}], ["tts.sentence", {"text": PHRASE}], ["tts.amplitude", {"level": 0.5}],
        ["look", "she says the phrase"],
        ["tts.finished", {}],
        ["look", "she has said it"],
        ["tts.started", {}],
        ["look", "the answer is made into sound"],
        ["tts.sentence", {"text": ANSWER}], ["tts.amplitude", {"level": 0.5}],
        ["look", "she says the answer"],
        ["tts.finished", {}],
        ["look", "between two sentences of the answer"],
        # The reply's last sentence is given to the speaker, and then the reply is all written.
        ["tts.started", {}], ["llm.finished", {}], ["tts.sentence", {"text": "That is 40 less than last month."}], ["tts.finished", {}],
        ["look", "after"]])


def test_asked_her_bubble_has_the_dots_and_the_phrase_while_she_says_it(seen):
    asked, phrase = seen["asked"], seen["she says the phrase"]
    assert (asked["mode"], asked["asked"], asked["the dots"], asked["her bubble is there"]) == ("thinking", QUESTION, True, True)
    assert (phrase["mode"], phrase["in her bubble"], phrase["the dots"]) == ("speaking", PHRASE, False), \
        "it is part of the conversation: shown as it is said"
    assert phrase["as wide as"] > 2 * asked["as wide as"]


def test_when_she_has_said_the_phrase_her_bubble_has_the_dots_until_the_answer_is_heard(seen):
    said, made = seen["she has said it"], seen["the answer is made into sound"]
    for then in (said, made):
        assert (then["mode"], then["in her bubble"], then["the dots"], then["her bubble is there"]) == ("thinking", "", True, True)
        assert then["asked"] == QUESTION, "what was asked stays over it"
        assert then["as wide as"] == seen["asked"]["as wide as"], "the bubble of the dots, as before the phrase"


def test_a_sentence_of_the_answer_stays_while_the_next_is_waited_for(seen):
    answer, between = seen["she says the answer"], seen["between two sentences of the answer"]
    assert (answer["mode"], answer["in her bubble"], answer["the dots"]) == ("speaking", ANSWER, False)
    assert (between["mode"], between["in her bubble"], between["the dots"]) == ("thinking", ANSWER, False)
    assert seen["after"]["in her bubble"] == ANSWER + " That is 40 less than last month." and seen["after"]["mode"] == "after", \
        "the whole of her answer, sentence after sentence (the user, 30 December)"


def test_a_question_with_no_phrase_is_shown_as_it_was():
    """Most questions have none: only one that is given passages gets a phrase (llm/client.py)."""
    seen = run(ASKED + [["tts.started", {}], ["tts.sentence", {"text": ANSWER}], ["tts.finished", {}], ["look", "between"]])
    assert (seen["between"]["mode"], seen["between"]["in her bubble"], seen["between"]["the dots"]) == ("thinking", ANSWER, False)
