"""A small light on the face's settings control while a pack of the update is on its way (Face.qml,
AuraKit/GlassButton.qml, face.py).

The user, 14 December, asked whether the face should say that an update is on its way: "Yes, a small mark on
the settings control". A pack is fetched and put in place while the puck is used, and then she starts again
by herself; with no page open nothing on the face said so.

The screen runs here as in the app, as test_screen.py runs it: in a process of its own with the environment
tools/ui/setup.sh makes, on Qt's "offscreen" platform, drawn by this machine's GPU. Skipped where that
environment is not there.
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
from PySide6.QtCore import QObject, QPointF, QTimer, Qt
from PySide6.QtGui import QGuiApplication, QImage
from PySide6.QtTest import QTest
from core.bus import bus
from screen.screen import Screen

class Light:                                    # in the place of the panel's light, which is not there here
    lit = True
    def put(self, lit): pass
    def close(self): pass

app = QGuiApplication([])
app.setQuitOnLastWindowClosed(False)
shown = Screen(side=540, setup=False, backlight=Light())
face = shown.view.rootObject()
seen = {}

def look(name):
    control = face.findChild(QObject, "settings")
    mark = control.findChild(QObject, "mark")
    shown.picture(sys.argv[3])
    picture = QImage(sys.argv[3])
    # Where the light is: on the control's upper right, its own width inside the edge.
    at = control.mapToItem(face, QPointF(mark.property("x") + mark.property("width") / 2,
                                         mark.property("y") + mark.property("height") / 2))
    colour = picture.pixelColor(round(at.x()), round(at.y()))
    row = control.parentItem()
    seen[name] = {"mark": control.property("mark"), "light": mark.property("visible"),
                  "across": mark.property("width"), "of": control.property("width"),
                  "from the middle of the control": round(((mark.property("x") + mark.property("width") / 2 - control.property("width") / 2) ** 2
                                                           + (mark.property("y") + mark.property("height") / 2 - control.property("height") / 2) ** 2) ** 0.5
                                                          + mark.property("width") / 2, 1),
                  "right of its middle": mark.property("x") > control.property("width") / 2,
                  "above its middle": mark.property("y") + mark.property("height") < control.property("height") / 2,
                  "the controls are seen": bool(row.property("visible")) and row.property("opacity") > 0.99,
                  "colour": [colour.red(), colour.green(), colour.blue()],
                  "mode": face.property("mode"), "page": face.property("page"),
                  "general says": next(row.findChild(QObject, "detail").property("text") for row in face.findChildren(QObject, "general")
                                       if row.findChild(QObject, "detail") is not None)}

def step(steps):
    if not steps:
        print(json.dumps(seen))
        return app.quit()
    what, *about = steps[0]
    wait = 500
    if what == "look":
        look(about[0])
        wait = 0
    elif what == "wait":
        wait = about[0]
    elif what == "tap":
        QTest.mouseClick(shown.view, Qt.LeftButton, Qt.NoModifier, (QPointF(*about) / 2).toPoint())
    else:
        bus.emit(what, **(about[0] if about else {}))
    QTimer.singleShot(wait, lambda: step(steps[1:]))

QTimer.singleShot(0, lambda: step(json.loads(sys.argv[2])))
app.exec()
'''
THE_SETTINGS_CONTROL = (788, 830)
WARM = lambda colour: colour[0] > 200 and 120 < colour[1] < 200 and colour[2] < 130      # noqa: E731  Look.light, #f2a25c
LOCKED = {"locked": True, "by": "voice", "passcode": True, "voice": True, "text": "", "refused": False}


@pytest.fixture(scope="module")
def seen(tmp_path_factory) -> dict:
    steps = [["boot.complete"], ["wait", 800], ["look", "at rest"],
             ["update.status", {"state": "ready", "commit": "abcdef1234567890"}], ["look", "a pack is ready"],
             ["update.status", {"state": "downloading", "done": 1, "of": 48_000_000}], ["look", "fetched"],
             ["update.status", {"state": "installing"}], ["look", "put in place"],
             ["tap", *THE_SETTINGS_CONTROL], ["wait", 600], ["look", "the settings are open"],
             ["update.status", {"state": "restarting"}], ["look", "about to start again"],
             ["update.status", {"state": "failed"}], ["look", "it failed"],
             ["update.status", {"state": "downloading", "done": 1, "of": 48_000_000}],
             ["sleep.begin"], ["wait", 1600], ["look", "asleep"],
             ["sleep.wake"], ["wait", 800], ["look", "woken"],
             ["update.status", {"state": "refused", "put_back": True}], ["look", "put back"],
             ["update.status", {"state": "installing"}], ["lock.state", LOCKED], ["wait", 1600],
             ["lock.state", {**LOCKED, "asked": True}], ["wait", 800], ["look", "at the lock"]]
    done = subprocess.run([str(PYTHON), "-B", "-c", RUN, str(REPO / "aura"), json.dumps(steps),
                           str(tmp_path_factory.mktemp("mark") / "face.png")],
                          capture_output=True, text=True, timeout=120, env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout.splitlines()[-1])


def test_at_rest_and_with_a_pack_that_is_only_ready_the_control_has_no_light(seen):
    """Ready, a pack waits for a tap on its row, and the settings say "Ready to install" there."""
    for when in ("at rest", "a pack is ready"):
        assert (seen[when]["mark"], seen[when]["light"]) == (False, False), when
        assert not WARM(seen[when]["colour"]), when


@pytest.mark.parametrize("when", ["fetched", "put in place"])
def test_while_a_pack_is_fetched_and_put_in_place_the_settings_control_has_a_small_light(seen, when):
    assert (seen[when]["mark"], seen[when]["light"]) == (True, True)
    assert seen[when]["the controls are seen"] and seen[when]["page"] == "", "it opens nothing"
    assert WARM(seen[when]["colour"]), "drawn, in the one warm light, where the control says it is"


def test_the_light_is_small_and_inside_the_controls_edge_on_its_upper_right(seen):
    """The control is a circle of glass: a light on the corner of its square would hang beside it."""
    light = seen["fetched"]
    assert 0.12 * light["of"] <= light["across"] <= 0.2 * light["of"]
    assert light["right of its middle"] and light["above its middle"]
    assert light["from the middle of the control"] <= light["of"] / 2 - light["across"] / 2


def test_a_tap_on_the_control_opens_the_settings_as_ever_and_the_page_has_no_controls(seen):
    """The row of the update is in there, under General, and says how far it is."""
    assert seen["the settings are open"]["page"] == "settings"
    assert not seen["the settings are open"]["the controls are seen"]
    assert seen["about to start again"]["mark"] is True, "to the moment the app is ended for the new start"


def test_the_settings_general_row_says_how_the_update_stands_in_the_general_pages_words(seen):
    """The user, 26 December, at the test puck while a pack was put in place: the row said "Update ready"
    throughout. It says what General's Update row says, while there is something to do or to wait for."""
    says = {when: seen[when]["general says"] for when in
            ("at rest", "a pack is ready", "fetched", "put in place", "about to start again", "it failed")}
    assert says == {"at rest": "", "a pack is ready": "Ready to install", "fetched": "Downloading 0%",
                    "put in place": "Installing", "about to start again": "Restarting", "it failed": "Did not install"}


def test_the_light_goes_when_the_update_has_ended_however_it_ended(seen):
    assert (seen["it failed"]["mark"], seen["it failed"]["light"]) == (False, False)
    assert (seen["put back"]["mark"], seen["put back"]["light"]) == (False, False)
    assert not WARM(seen["put back"]["colour"])


def test_asleep_nothing_is_seen_of_it_and_woken_it_is_there_again(seen):
    """The face is black while she sleeps, and the panel's light is out: a pack that is fetched meanwhile
    shows when she is woken."""
    assert seen["asleep"]["mode"] == "asleep" and not seen["asleep"]["the controls are seen"]
    assert not WARM(seen["asleep"]["colour"])
    assert seen["woken"]["mark"] is True and seen["woken"]["the controls are seen"]
    assert WARM(seen["woken"]["colour"])


def test_the_locks_page_has_no_controls_and_so_no_light(seen):
    """Whoever is at the lock has not been let in: what the puck is doing is not theirs to be told."""
    assert seen["at the lock"]["mode"] == "locked" and not seen["at the lock"]["the controls are seen"]
    assert not WARM(seen["at the lock"]["colour"])
