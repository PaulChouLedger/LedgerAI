"""A start that is late, and a start without a model, on the screen run for real (Face.qml, TroublePage.qml,
face.py, screen.py).

Since 14 December the boot waits for both models, up to ten minutes (boot/orchestrator.py). It says
"boot.late" after the minute a start should take, and with "boot.complete" what she started without. The
user, shown what the screen could do with the two: "build all three". Late, the words under her name say so
and a control under them starts the board again at two taps; started without a model, the face says what she
cannot do where the day stands, and a tap on that opens a page with what she said and a restart.

The screen runs here as in the app, as test_screen.py runs it: in a process of its own with the environment
tools/ui/setup.sh makes, on Qt's "offscreen" platform, and is tapped where its controls are. Skipped where
that environment is not there.

Limit: a mouse, not a finger; and nothing here starts a board again. What the app does with what the screen
says ("restart.execute": aura.py; "restart.begin": dialog/shutdown.py) is theirs, and their own tests hold it.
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
import json, os, sys, traceback
sys.path.insert(0, sys.argv[1])                 # the app's folder, as aura.py has it
from PySide6.QtCore import QPointF, QTimer, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest
from core.bus import bus
from screen.screen import Screen

app = QGuiApplication([])
app.setQuitOnLastWindowClosed(False)

class Light:                                    # in the place of the panel's light, which is not there here
    lit = True
    def put(self, lit): pass
    def close(self): pass

shown = Screen(side=540, setup=False, backlight=Light())
face = shown.view.rootObject()
heard, result = [], {}
for event in ("restart.execute", "restart.begin", "shutdown.begin"):
    bus.on(event, lambda event=event, **_: heard.append(event))

def on_the_face(item=None):
    """Everything that is shown on the face now."""
    for child in QQuickItem.childItems(item or face):
        if child.property("visible"):
            yield child
            yield from on_the_face(child)

def there(name):
    return [item for item in on_the_face() if item.objectName() == name]

def words(name):
    return there(name)[0].property("text") if there(name) else None

def tap(name):
    assert there(name), f"there is no {name!r} on the face"
    item = there(name)[0]
    QTest.mouseClick(shown.view, Qt.LeftButton, Qt.NoModifier,
                     item.mapToScene(QPointF(item.property("width") / 2, item.property("height") / 2)).toPoint())

def look(name):
    control = there("startover")
    result[name] = {
        "mode": face.property("mode"), "page": face.property("page"), "under her name": words("status"),
        "the control": [control[0].property("label"), control[0].property("lit")] if control else None,
        "under the clock": words("cannot"), "the day": bool(there("day")),
        "title": words("title"), "says": words("says"), "rows": sorted(item.objectName() for item in on_the_face()
                                                                     if item.objectName() in ("restart", "back", "sleep", "shutdown")),
        "heard": list(heard)}

def take(steps):
    if not steps:
        print(json.dumps(result))
        return app.quit()
    (what, *about), *rest = steps
    wait = 250
    if what == "look":
        look(about[0])
        wait = 0
    elif what == "wait":
        wait = about[0]
    elif what == "tap":
        tap(*about)
    else:
        bus.emit(what, **(about[0] if about else {}))
    QTimer.singleShot(wait, lambda: step(rest))

def step(steps):
    try:                                        # Qt goes on after an error in what it called: it has to end the run here
        take(steps)
    except Exception:
        traceback.print_exc()
        print("seen so far:", ", ".join(result), "\nthe last:", json.dumps(list(result.values())[-1:]), file=sys.stderr)
        os._exit(1)

QTimer.singleShot(0, lambda: step(json.loads(sys.argv[2])))
app.exec()
'''
ASKED_FOR_MS = 5000                     # how long the control asks to be tapped again (RESTART_ASKED_FOR_S)
THE_FACE_COMES_MS = 1500                # from her start to the face, and from the face to a page and back
CANNOT_HEAR = "Something went wrong while I started, and I cannot hear what you say."
CANNOT_ANSWER = "Something went wrong while I started. I can hear you, but I cannot answer."


def run(steps) -> dict:
    done = subprocess.run([str(PYTHON), "-B", "-c", RUN, str(REPO / "aura"), json.dumps(steps)],
                          capture_output=True, text=True, timeout=120, env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout.splitlines()[-1])


@pytest.fixture(scope="module")
def late() -> dict:
    return run([["boot.service_up", {"name": "voice"}], ["look", "starting"],
                ["boot.late", {"names": ["whisper", "llm"]}], ["look", "late"],
                ["tap", "startover"], ["look", "tapped once"],
                ["wait", ASKED_FOR_MS + 600], ["look", "left alone"],
                ["boot.service_up", {"name": "whisper"}], ["look", "Whisper loaded meanwhile"],
                ["tap", "startover"], ["tap", "startover"], ["look", "tapped twice"]])


@pytest.fixture(scope="module")
def in_time() -> dict:
    return run([["boot.service_up", {"name": "voice"}], ["boot.late", {"names": ["llm"]}], ["tap", "startover"],
                ["boot.service_up", {"name": "whisper"}], ["boot.service_up", {"name": "llm"}], ["boot.complete"],
                ["wait", THE_FACE_COMES_MS], ["look", "started after all"]])


def without(name) -> dict:
    return run([["boot.service_up", {"name": "voice"}], ["boot.complete", {"without": [name]}],
                ["wait", THE_FACE_COMES_MS], ["look", "started"],
                ["tap", "trouble"], ["wait", THE_FACE_COMES_MS], ["look", "the page"],
                ["tap", "back"], ["wait", THE_FACE_COMES_MS], ["look", "back"],
                ["tap", "trouble"], ["wait", THE_FACE_COMES_MS], ["tap", "restart"], ["look", "restart tapped"]])


@pytest.fixture(scope="module")
def cannot_hear() -> dict:
    return without("whisper")


@pytest.fixture(scope="module")
def cannot_answer() -> dict:
    return without("llm")


def test_a_start_in_its_usual_time_has_its_words_and_nothing_to_tap(late):
    starting = late["starting"]
    assert (starting["mode"], starting["under her name"], starting["the control"]) == ("boot", "Getting ready to listen", None)


def test_a_late_start_says_so_under_her_name_and_has_a_restart_under_that(late):
    assert late["late"]["under her name"] == "Taking longer than usual"
    assert late["late"]["the control"] == ["Restart", False] and late["late"]["heard"] == []


def test_one_tap_on_it_asks_and_restarts_nothing(late):
    once = late["tapped once"]
    assert once["the control"] == ["Tap again to restart", True], "lit: it is the thing to do next"
    assert (once["mode"], once["heard"]) == ("boot", [])


def test_left_alone_for_five_seconds_it_is_the_restart_again(late):
    alone = late["left alone"]
    assert alone["the control"] == ["Restart", False] and alone["heard"] == []
    assert alone["under her name"] == "Taking longer than usual", "the ring's own words have not come back meanwhile"


def test_what_is_loaded_meanwhile_does_not_take_the_words_or_the_control_away(late):
    loaded = late["Whisper loaded meanwhile"]
    assert (loaded["under her name"], loaded["the control"]) == ("Taking longer than usual", ["Restart", False])


def test_two_taps_have_the_board_started_again(late):
    twice = late["tapped twice"]
    assert twice["heard"] == ["restart.execute"], "what aura.py hears from its own start on; no count, which is made later"
    assert (twice["mode"], twice["the control"]) == ("off", None), "the face is dark until the board is"


def test_a_late_start_that_comes_through_is_the_face_as_ever(in_time):
    started = in_time["started after all"]
    assert (started["mode"], started["the control"], started["under the clock"], started["the day"]) == ("rest", None, None, True)
    assert started["heard"] == [], "one tap on the restart, and then she had started: nothing came of it"


@pytest.mark.parametrize("which, line, says", [("cannot_hear", "Cannot hear you", CANNOT_HEAR),
                                              ("cannot_answer", "Cannot answer", CANNOT_ANSWER)])
def test_a_start_without_a_model_says_what_she_cannot_do_where_the_day_stands(which, line, says, request):
    seen = request.getfixturevalue(which)
    started = seen["started"]
    assert (started["mode"], started["page"], started["under the clock"], started["the day"]) == ("rest", "", line, False)


@pytest.mark.parametrize("which, line, says", [("cannot_hear", "Cannot hear you", CANNOT_HEAR),
                                              ("cannot_answer", "Cannot answer", CANNOT_ANSWER)])
def test_a_tap_on_it_opens_the_page_with_what_she_said_and_a_restart(which, line, says, request):
    page = request.getfixturevalue(which)["the page"]
    assert (page["page"], page["title"], " ".join(page["says"].split())) == ("trouble", line, says), \
        "her words, a sentence to a line"
    assert page["rows"] == ["back", "restart"] and page["heard"] == []
    back = request.getfixturevalue(which)["back"]
    assert (back["page"], back["under the clock"]) == ("", line), "back to the face, which still says it"


def test_the_pages_restart_is_the_one_that_is_counted_on_the_face(cannot_hear):
    assert cannot_hear["restart tapped"]["heard"] == ["restart.begin"], "ten seconds, and a tap calls it off (dialog/shutdown.py)"
