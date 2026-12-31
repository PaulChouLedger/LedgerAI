"""A small light on the face's settings control when an update is ready to be installed, and a small wheel in
its place, turning, while it is fetched and put in place (Face.qml, AuraKit/GlassButton.qml, face.py).

The user, 14 December, asked whether the face should say that an update is on its way: "Yes, a small mark on
the settings control". A pack is fetched and put in place while the puck is used, and then she starts again
by herself; with no page open nothing on the face said so. On 27 December, 03:07: "Change badge in home
screen for when update is installing to when update is available and add an alternate badge that symbolizes
an update is installing, maybe a spinning wheel where yellow dot would be".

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
    wheel = control.findChild(QObject, "busy")
    shown.picture(sys.argv[3])
    picture = QImage(sys.argv[3])
    # The warm pixels in the square the light and the wheel are drawn in.
    corner = control.mapToItem(face, QPointF(wheel.property("x"), wheel.property("y")))
    side = round(wheel.property("width"))
    warm = [[x, y] for x in range(round(corner.x()), round(corner.x()) + side) for y in range(round(corner.y()), round(corner.y()) + side)
            if (lambda c: c.red() > 200 and 120 < c.green() < 200 and c.blue() < 130)(picture.pixelColor(x, y))]
    # Where the light is: on the control's upper right, its own width inside the edge.
    at = control.mapToItem(face, QPointF(mark.property("x") + mark.property("width") / 2,
                                         mark.property("y") + mark.property("height") / 2))
    colour = picture.pixelColor(round(at.x()), round(at.y()))
    row = control.parentItem()
    seen[name] = {"mark": control.property("mark"), "light": mark.property("visible"),
                  "wheel across": wheel.property("width"),
                  "wheel's middle from the light's": abs(wheel.property("x") + wheel.property("width") / 2 - mark.property("x") - mark.property("width") / 2)
                                                     + abs(wheel.property("y") + wheel.property("height") / 2 - mark.property("y") - mark.property("height") / 2),
                  "wheel reaches from the middle of the control": ((wheel.property("x") + wheel.property("width") / 2 - control.property("width") / 2) ** 2
                                                                   + (wheel.property("y") + wheel.property("height") / 2 - control.property("height") / 2) ** 2) ** 0.5
                                                                  + wheel.property("width") / 2,
                  "busy": control.property("busy"), "wheel": wheel.property("visible"), "turned": wheel.property("rotation") % 360,
                  "warm": len(warm), "warm in the middle": [side // 2 + round(corner.x()), side // 2 + round(corner.y())] in warm,
                  "across": mark.property("width"), "of": control.property("width"),
                  "from the middle of the control": round(((mark.property("x") + mark.property("width") / 2 - control.property("width") / 2) ** 2
                                                           + (mark.property("y") + mark.property("height") / 2 - control.property("height") / 2) ** 2) ** 0.5
                                                          + mark.property("width") / 2, 1),
                  "right of its middle": mark.property("x") > control.property("width") / 2,
                  "above its middle": mark.property("y") + mark.property("height") < control.property("height") / 2,
                  "the controls are seen": bool(row.property("visible")) and row.property("opacity") > 0.99,
                  "colour": [colour.red(), colour.green(), colour.blue()],
                  "mode": face.property("mode"), "page": face.property("page"),
                  "update row": [(r.property("detail"), r.property("busy"), r.property("visible"))
                                 for r in face.findChildren(QObject, "update") if r.property("label") == "Update"],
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
    elif what == "back":                        # the page's back control, as its tap does
        shown._turn(shown._face.back)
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
             ["update.status", {"state": "downloading", "done": 1, "of": 48_000_000}], ["wait", 600], ["look", "it began"],
             ["back"], ["back"], ["wait", 600], ["look", "fetched"],
             ["update.status", {"state": "installing"}], ["look", "put in place"], ["wait", 300], ["look", "a moment later"],
             ["tap", *THE_SETTINGS_CONTROL], ["wait", 600], ["look", "the settings are open"],
             ["update.status", {"state": "restarting"}], ["look", "about to start again"],
             ["update.status", {"state": "failed"}], ["look", "it failed"],
             ["update.status", {"state": "downloading", "done": 1, "of": 48_000_000}], ["wait", 600], ["back"], ["back"],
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


def test_a_pack_that_begins_opens_general_whose_update_row_says_how_far_it_is(seen):
    """The user, 31 December: "updated starting should be announced and screen switched to general where where
    active update is visualized". Begun by a tap or by itself, after an hour unused."""
    began = seen["it began"]
    assert began["page"] == "general" and not began["the controls are seen"]
    assert began["update row"] == [["Downloading 0%", True, True]], "its words, and its ring turning"



def test_at_rest_the_control_has_neither(seen):
    assert (seen["at rest"]["mark"], seen["at rest"]["light"], seen["at rest"]["wheel"]) == (False, False, False)
    assert seen["at rest"]["warm"] == 0


def test_a_pack_that_is_ready_puts_the_light_on_the_control(seen):
    """Ready, a pack waits for a tap on its row, and the settings say "Ready to install" there."""
    ready = seen["a pack is ready"]
    assert (ready["mark"], ready["light"], ready["busy"], ready["wheel"]) == (True, True, False, False)
    assert ready["the controls are seen"] and ready["page"] == "", "it opens nothing"
    assert WARM(ready["colour"]), "drawn, in the one warm light, where the control says it is"


@pytest.mark.parametrize("when", ["fetched", "put in place"])
def test_while_a_pack_is_fetched_and_put_in_place_a_wheel_turns_where_the_light_was(seen, when):
    busy = seen[when]
    assert (busy["busy"], busy["wheel"], busy["light"]) == (True, True, False), "the wheel, and not the light as well"
    assert busy["warm"] > 6 and not busy["warm in the middle"], "a ring in the warm light, open in its middle"


def test_the_wheel_turns(seen):
    assert seen["put in place"]["turned"] != seen["a moment later"]["turned"]


def test_the_wheel_is_on_the_lights_middle_and_inside_the_controls_edge(seen):
    wheel = seen["put in place"]
    assert wheel["across"] < wheel["wheel across"] <= 1.4 * wheel["across"]
    assert wheel["wheel's middle from the light's"] < 1
    assert wheel["wheel reaches from the middle of the control"] <= wheel["of"] / 2 - 2


def test_the_light_is_small_and_inside_the_controls_edge_on_its_upper_right(seen):
    """The control is a circle of glass: a light on the corner of its square would hang beside it."""
    light = seen["a pack is ready"]
    assert 0.12 * light["of"] <= light["across"] <= 0.2 * light["of"]
    assert light["right of its middle"] and light["above its middle"]
    assert light["from the middle of the control"] <= light["of"] / 2 - light["across"] / 2


def test_a_tap_on_the_control_opens_the_settings_as_ever_and_the_page_has_no_controls(seen):
    """The row of the update is in there, under General, and says how far it is."""
    assert seen["the settings are open"]["page"] == "settings"
    assert not seen["the settings are open"]["the controls are seen"]
    assert seen["about to start again"]["busy"] is True, "to the moment the app is ended for the new start"


def test_the_settings_general_row_says_how_the_update_stands_in_the_general_pages_words(seen):
    """The user, 26 December, at the test puck while a pack was put in place: the row said "Update ready"
    throughout. It says what General's Update row says, while there is something to do or to wait for."""
    says = {when: seen[when]["general says"] for when in
            ("at rest", "a pack is ready", "fetched", "put in place", "about to start again", "it failed")}
    assert says == {"at rest": "", "a pack is ready": "Ready to install", "fetched": "Downloading 0%",
                    "put in place": "Installing", "about to start again": "Restarting", "it failed": "Did not install"}


def test_when_it_failed_the_pack_is_still_there_to_install_and_the_light_is_back(seen):
    failed = seen["it failed"]                      # the settings are open here: what the control is to show
    assert (failed["busy"], failed["mark"]) == (False, True)


def test_put_back_there_is_nothing_to_install_and_neither_is_there(seen):
    back = seen["put back"]
    assert (back["mark"], back["light"], back["wheel"]) == (False, False, False)
    assert back["warm"] == 0


def test_asleep_nothing_is_seen_of_it_and_woken_it_is_there_again(seen):
    """The face is black while she sleeps, and the panel's light is out: a pack that is fetched meanwhile
    shows when she is woken."""
    assert seen["asleep"]["mode"] == "asleep" and not seen["asleep"]["the controls are seen"]
    assert seen["asleep"]["warm"] == 0
    assert seen["woken"]["wheel"] is True and seen["woken"]["the controls are seen"]
    assert seen["woken"]["warm"] > 6


def test_the_locks_page_has_no_controls_and_so_neither(seen):
    """Whoever is at the lock has not been let in: what the puck is doing is not theirs to be told."""
    assert seen["at the lock"]["mode"] == "locked" and not seen["at the lock"]["the controls are seen"]
    assert seen["at the lock"]["warm"] == 0
