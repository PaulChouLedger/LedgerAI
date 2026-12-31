"""The whole conversation on the screen as it runs (aura/screen/screen.py and Face.qml's list): every turn kept,
the newest in view, a finger drags back up through the turns before, and it is cleared when she sleeps.

The user at the puck, 30 December: "conversation bubbles get cut off and not entire conversation is displayed".
What the face makes of each event is in tests/aura/test_screen_conversation_turns.py; here it is that the list
draws it and moves under a finger. The screen runs in a process of its own with the environment tools/ui/setup.sh
makes, on Qt's "offscreen" platform. Skipped where that environment is not there. Every word is made up.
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
from PySide6.QtCore import QObject, QPoint, Qt, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest
from core.bus import bus
from screen.screen import Screen

app = QGuiApplication([])
shown = Screen(side=540, setup=False)
face = shown.view.rootObject()
listed = face.findChild(QObject, "conversation")
seen = {}

def drawn(item=None):
    for child in QQuickItem.childItems(item or face):
        if child.property("visible"):
            yield child
            yield from drawn(child)

def look(name, done):
    bubbles = [item for item in drawn() if item.objectName() in ("heard", "answer", "before")]
    seen[name] = {"mode": face.property("mode"), "rows": listed.property("count"),
                  "shown": listed.property("visible"), "at the end": listed.property("atYEnd"),
                  "at the top": listed.property("atYBeginning"), "y": round(listed.property("contentY")),
                  "more above": any(item.objectName() == "more above" for item in drawn()),
                  "words": sorted(item.property("shown") for item in bubbles if item.property("shown"))}
    done.set()

def drag(done):
    """A finger put on the list and drawn down: the turns before come down into view."""
    at = lambda y: QPoint(270, y)               # the screen is drawn at half its size here
    QTest.mousePress(shown.view, Qt.LeftButton, Qt.NoModifier, at(200))
    for y in range(205, 340, 5):
        QTest.qWait(16)
        QTest.mouseMove(shown.view, at(y))
    QTest.mouseRelease(shown.view, Qt.LeftButton, Qt.NoModifier, at(340))
    done.set()

def the_app():
    time.sleep(0.8)
    for step, said in json.loads(sys.argv[2]):
        if step in ("look", "drag"):
            time.sleep(0.8)                     # what was said has reached the face, and the list has moved
            done = threading.Event()
            QTimer.singleShot(0, app, (lambda: look(said, done)) if step == "look" else (lambda: drag(done)))
            assert done.wait(10)
        else:
            bus.emit(step, **said)
            time.sleep(0.05)
    QTimer.singleShot(0, app, lambda: (print(json.dumps(seen)), app.quit()))

threading.Thread(target=the_app, daemon=True).start()
app.exec()
'''

FIRST, SECOND = "Who is the plumber?", "And what did he charge?"
SAID = ["The plumber is Dev Okafor.", "He came on the third of March to fix the kitchen sink, and stayed for two hours.",
        "His number is on the invoice, with the hours he answers on weekdays and on Saturdays."]
CHARGED = ["He charged one hundred and forty dollars for the visit and the parts.",
           "A visit on a Saturday costs fifty dollars more, the invoice says."]
LATER = "That was paid on the tenth of March."
THIRD = "When was the boat launched?"


def asked(question, sentences):
    return [["listener.state", {"state": "listening"}], ["listener.state", {"state": "transcribing"}],
            ["transcript.heard", {"text": question}], ["llm.started", {"text": question}],
            ["listener.state", {"state": "waiting"}]] + \
           [step for sentence in sentences for step in (["tts.started", {}], ["tts.sentence", {"text": sentence}], ["tts.finished", {}])]


@pytest.fixture(scope="module")
def seen():
    steps = [["boot.complete", {}], ["listener.state", {"state": "waiting"}]] + asked(FIRST, SAID) + [["llm.finished", {}]] + \
        asked(SECOND, CHARGED) + [
            ["look", "answered twice"],
            ["drag", None],
            ["look", "dragged back"],
            ["tts.started", {}], ["tts.sentence", {"text": LATER}], ["tts.finished", {}],
            ["look", "she goes on"],
            ["llm.finished", {}]] + asked(THIRD, ["She was launched in May."]) + [
            ["look", "asked again"],
            ["llm.finished", {}], ["sleep.begin", {}],
            ["look", "asleep"]]
    ran = subprocess.run([str(PYTHON), "-B", "-c", RUN, str(REPO / "aura"), json.dumps(steps)], capture_output=True, text=True,
                         timeout=120, env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
    assert ran.returncode == 0, ran.stdout + ran.stderr
    return json.loads(ran.stdout.splitlines()[-1])


def test_every_turn_is_kept_and_the_newest_is_in_view(seen):
    both = seen["answered twice"]
    assert (both["shown"], both["rows"]) == (True, 4), "his two questions and her two answers"
    assert both["at the end"] and not both["at the top"] and both["more above"], "the start of it is above, faded"
    assert " ".join(CHARGED) in both["words"], "her last answer whole, sentence after sentence"


def test_a_finger_drags_back_up_through_the_turns_before(seen):
    before, dragged = seen["answered twice"], seen["dragged back"]
    assert dragged["y"] < before["y"] - 100 and not dragged["at the end"], (before, dragged)
    assert " ".join(SAID) in dragged["words"], "her first answer, whole, is in view"


def test_where_the_finger_left_it_it_stays_while_she_goes_on(seen):
    dragged, on = seen["dragged back"], seen["she goes on"]
    assert on["y"] == dragged["y"] and on["rows"] == 4
    assert " ".join(CHARGED + [LATER]) in on["words"], "the new sentence is added to her answer below"


def test_asked_again_the_newest_words_come_back_into_view(seen):
    """The user, 30 December: a new question brings the list back after a finger has moved it."""
    again = seen["asked again"]
    assert again["rows"] == 6 and again["at the end"] and again["y"] > seen["she goes on"]["y"] + 100, again
    assert "She was launched in May." in again["words"]


def test_asleep_the_conversation_is_gone(seen):
    assert (seen["asleep"]["mode"], seen["asleep"]["rows"], seen["asleep"]["shown"]) == ("asleep", 0, False)
