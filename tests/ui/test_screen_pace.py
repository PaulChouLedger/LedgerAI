"""The screen tells the display driver how often the face is to be drawn (aura/screen/screen.py, pace.py).

Run as test_screen.py runs the screen: in a process of its own with the environment tools/ui/setup.sh makes,
on Qt's "offscreen" platform. Skipped where that environment is not there.

Limit: the driver is stood in for. That a board's driver takes what it is told (pace.py) was seen on an
earlier board and cannot be seen here: a Mac draws the face another way, at every refresh.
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
import json, sys
sys.path.insert(0, sys.argv[1])                 # the app's folder, as aura.py has it
from PySide6.QtCore import QPointF, QTimer, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest
from core.bus import bus
import screen.screen

told = []
class Driver:
    def __init__(self, window):
        told.append(["a window", window])
    def every(self, refreshes):
        told.append([shown.view.rootObject().property("mode"), shown.view.rootObject().property("page"), refreshes])

app = QGuiApplication([])
screen.screen.Pace = Driver
if json.loads(sys.argv[2]):
    screen.screen.PACED_ON = app.platformName()     # as if this window were one of the X server's
shown = screen.screen.Screen(side=540, setup=False)
window = int(shown.view.winId())

def step(steps):
    if not steps:
        print(json.dumps({"told": told, "window": window}))
        return app.quit()
    what, *about = steps[0]
    if what == "tap":
        QTest.mouseClick(shown.view, Qt.LeftButton, Qt.NoModifier, (QPointF(*about) / 2).toPoint())
    elif what == "a finger turns the face":         # put down at the top of the ring, and taken to the right
        QTest.mousePress(shown.view, Qt.LeftButton, Qt.NoModifier, (QPointF(540, 70) / 2).toPoint())
        for along in range(540, 700, 20):
            QTest.mouseMove(shown.view, (QPointF(along, 70) / 2).toPoint())
    elif what == "and is lifted":                   # after it has been still
        QTest.mouseRelease(shown.view, Qt.LeftButton, Qt.NoModifier, (QPointF(700, 70) / 2).toPoint())
    else:
        bus.emit(what, **(about[0] if about else {}))
    QTimer.singleShot(400, lambda: step(steps[1:]))

QTimer.singleShot(0, lambda: step(json.loads(sys.argv[3])))
app.exec()
'''
QUESTION = "Who is the plumber?"
THE_SETTINGS_CONTROL, BACK = (788, 830), (540, 830)
A_QUESTION_ASKED = [["boot.complete"], ["listener.state", {"state": "listening"}], ["transcript.heard", {"text": QUESTION}],
                    ["llm.started", {"text": QUESTION}], ["listener.state", {"state": "waiting"}]]
STEPS = [*A_QUESTION_ASKED,
         ["tap", *THE_SETTINGS_CONTROL], ["tap", *BACK],
         ["tts.started"], ["tts.sentence", {"text": "The plumber is Dev Okafor."}], ["llm.finished"], ["tts.finished"]]


# His words come into his bubble and hers comes under it, while she thinks: at every refresh until they have.
THE_BUBBLES_COME = [["thinking", "", 1], ["thinking", "", 2]]


def ran(paced: bool, steps=STEPS) -> dict:
    done = subprocess.run([str(PYTHON), "-B", "-c", RUN, str(REPO / "aura"), json.dumps(paced), json.dumps(steps)],
                          capture_output=True, text=True, timeout=120, env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
    assert done.returncode == 0, done.stderr[-2000:]
    return json.loads(done.stdout.strip().splitlines()[-1])


def test_the_driver_is_told_each_time_the_face_is_to_be_drawn_more_or_less_often():
    """Its own window, and a number only when the number changes: not at the start, when it is at every
    refresh as the driver has it, and not for each of the events in between."""
    screen = ran(paced=True)
    assert screen["told"] == [["a window", screen["window"]],
                              ["listening", "", 2],             # the wake phrase
                              *THE_BUBBLES_COME,
                              ["thinking", "settings", 1],      # a page opened while she thinks
                              ["thinking", "", 2],              # and closed
                              ["speaking", "", 1]]              # her first sentence sounds


def test_while_the_face_is_turned_it_is_drawn_at_every_refresh_whatever_she_is_doing():
    """Half as often, a face going round under a finger is seen to jump."""
    screen = ran(paced=True, steps=[*A_QUESTION_ASKED, ["a finger turns the face"], ["and is lifted"],
                                    ["tts.started"], ["tts.sentence", {"text": "The plumber is Dev Okafor."}],
                                    ["a finger turns the face"], ["and is lifted"]])
    assert screen["told"][1:] == [["listening", "", 2],
                                  *THE_BUBBLES_COME,
                                  ["thinking", "", 1],          # the finger has the ring
                                  ["thinking", "", 2],          # and has let it go
                                  ["speaking", "", 1]]          # at every refresh as it is: nothing to tell


def test_while_the_conversation_moves_it_is_drawn_at_every_refresh_though_she_listens_or_thinks():
    """The user at the puck, 1 January: "As for text bubbles, the dynamic growing and scrolling is choppy". His
    bubble gets its words and hers comes in under it while she listens and thinks, which is when the face is drawn
    at every second refresh: a bubble that grows over 350 ms was drawn ten times on its way. Now it is at every
    refresh from the moment a turn changes until the bubbles have come to rest (`flowing` in Face.qml), and at
    every second one again after, for as long as she thinks."""
    screen = ran(paced=True, steps=A_QUESTION_ASKED)
    assert screen["told"][1:] == [["listening", "", 2], *THE_BUBBLES_COME]


def test_where_the_window_is_not_the_x_servers_no_driver_is_asked():
    """On a Mac, and offscreen as here: there is no X server to connect to."""
    assert ran(paced=False, steps=A_QUESTION_ASKED)["told"] == []
