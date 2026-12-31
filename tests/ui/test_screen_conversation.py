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
    hers = next((item for item in bubbles if item.objectName() == "answer"), None)
    seen[name] = {"mode": face.property("mode"), "rows": listed.property("count"),
                  "shown": listed.property("visible"), "at the end": listed.property("atYEnd"),
                  "at the top": listed.property("atYBeginning"), "y": round(listed.property("contentY")),
                  "more above": any(item.objectName() == "more above" for item in drawn()),
                  "words": sorted(item.property("shown") for item in bubbles if item.property("shown")),
                  "hers": hers and {"shown": hers.property("shown"), "more": hers.property("more"), "from": hers.property("from"),
                                    "height": round(hers.property("height")), "tallest": round(listed.property("height"))}}
    done.set()

def drag(done, way=(200, 340)):
    """A finger put on the list and drawn down (or up): the turns before come down into view."""
    at = lambda y: QPoint(270, y)               # the screen is drawn at half its size here
    begin, end = way
    QTest.mousePress(shown.view, Qt.LeftButton, Qt.NoModifier, at(begin))
    for y in range(begin, end, 5 if end > begin else -5):
        QTest.qWait(16)
        QTest.mouseMove(shown.view, at(y))
    QTest.mouseMove(shown.view, at(end))
    QTest.mouseRelease(shown.view, Qt.LeftButton, Qt.NoModifier, at(end))
    done.set()

def the_app():
    time.sleep(0.8)
    for step, said in json.loads(sys.argv[2]):
        if step in ("look", "drag"):
            time.sleep(0.8)                     # what was said has reached the face, and the list has moved
            done = threading.Event()
            QTimer.singleShot(0, app, (lambda: look(said, done)) if step == "look" else (lambda: drag(done, *([said] if said else []))))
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


def run(steps):
    ran = subprocess.run([str(PYTHON), "-B", "-c", RUN, str(REPO / "aura"), json.dumps(steps)], capture_output=True, text=True,
                         timeout=120, env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
    assert ran.returncode == 0, ran.stdout + ran.stderr
    return json.loads(ran.stdout.splitlines()[-1])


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
    return run(steps)


def test_every_turn_is_kept_and_the_newest_is_in_view(seen):
    both = seen["answered twice"]
    assert (both["shown"], both["rows"]) == (True, 4), "his two questions and her two answers"
    assert both["at the end"] and not both["at the top"] and both["more above"], "the start of it is above, faded"
    assert " ".join(CHARGED) in both["words"], "her last answer whole, sentence after sentence"


def test_a_finger_drags_back_up_through_the_turns_before(seen):
    before, dragged = seen["answered twice"], seen["dragged back"]
    assert dragged["y"] < before["y"] - 100 and not dragged["at the end"], (before, dragged)
    assert any(words.startswith(SAID[0]) for words in dragged["words"]), "her first answer is in view, from its beginning"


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


# An answer too long for the list's room: eleven sentences, made up.
LONG = ["The home insurance policy with Northgate Mutual renews on the fourteenth of September.",
        "The deductible for storm damage is five hundred dollars for the building.",
        "It is two hundred and fifty dollars for its contents.",
        "Damage to the roof, the fence or the garden shed needs a surveyor's report first.",
        "The claims line is open from eight in the morning until six in the evening on weekdays.",
        "On Saturdays it is open until noon.",
        "They will ask for the policy number, which is on the first page.",
        "A claim has to be made within thirty days of the damage.",
        "Photographs of the damage help, taken before anything is repaired.",
        "A hire car is covered for up to fourteen days.",
        "The last renewal cost four hundred and twelve dollars."]


@pytest.fixture(scope="module")
def full():
    """The user, 31 December: "should show initial text clearly with trailing text that does not fit with .....
    with user being able to scroll down to see remaining message. restore actively growing text bubble as more txt
    comes in, once maxed out, end with .... and user able to scroll to read the rest"."""
    steps = [["boot.complete", {}], ["listener.state", {"state": "waiting"}]] + asked(FIRST, LONG[:1]) + [["look", "growing"]]
    steps += [step for sentence in LONG[1:] for step in (["tts.started", {}], ["tts.sentence", {"text": sentence}], ["tts.finished", {}])]
    steps += [["llm.finished", {}], ["look", "full"],
              ["drag", [300, 150]], ["look", "read on"],
              ["drag", [300, 60]], ["drag", [300, 60]], ["drag", [300, 60]], ["look", "at its end"],
              ["drag", [180, 360]], ["drag", [180, 360]], ["drag", [180, 360]], ["drag", [180, 360]], ["look", "back"]]
    return run(steps)


def test_a_bubble_grows_with_the_words_until_it_is_as_tall_as_the_list(full):
    growing, done = full["growing"]["hers"], full["full"]["hers"]
    assert growing["shown"] == LONG[0] and not growing["more"], "a sentence fits: all of it, nothing cut"
    assert growing["height"] < done["height"] <= done["tallest"]


def test_full_it_shows_its_beginning_and_ends_in_an_ellipsis(full):
    hers = full["full"]["hers"]
    assert hers["more"] and hers["from"] == 0 and hers["shown"].endswith("\u2026")
    assert hers["shown"].startswith(LONG[0]), "the first words are in view, not scrolled away"
    assert full["full"]["at the end"], "the list is at its newest"


def test_a_finger_drawn_up_on_it_reads_it_on_to_its_end(full):
    on, end = full["read on"]["hers"], full["at its end"]["hers"]
    assert on["from"] > 0 and on["shown"].startswith("\u2026") and LONG[0] not in on["shown"]
    assert not end["more"] and end["shown"].endswith(LONG[-1]), "the last words, with nothing after them"


def test_drawn_down_it_goes_back_to_its_beginning_and_then_the_list_moves(full):
    back = full["back"]
    assert back["hers"]["from"] == 0 and back["hers"]["shown"].startswith(LONG[0])
    assert back["y"] < full["full"]["y"] and FIRST in back["words"], "his question above it comes into view"
