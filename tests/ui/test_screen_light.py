"""The panel's light, as the screen switches it: out once the face is dark for good and the black has come
whole; lit at a tap or at what the app says when it has heard the wake phrase, with her face whole on the
screen before it; and lit when the screen is closed.

The screen runs here as in the app, with something in the light's place that notes each time it is put on or
out: what the face showed at that moment, how dark it was (Face.qml's `darkness`, 1 when the black is whole)
and how long after the last thing that was done. aura/screen/backlight.py itself, which asks the kernel for
the pin, is tested in tests/aura/test_backlight.py.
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
import json, sys, time
sys.path.insert(0, sys.argv[1])                 # the app's folder, as aura.py has it
from PySide6.QtCore import QPointF, QTimer, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest
from core.bus import bus
from screen.screen import Screen

noted, doing, done_at, said, frames = [], ["made"], [time.monotonic()], [], [0]
switched = json.loads(sys.argv[3])
class Light:
    """In the light's place: it notes what it is put at, and when. Not switched, it stays lit, as on a Mac."""
    lit = True
    def put(self, lit):
        if lit == self.lit or not switched:
            return
        self.lit = lit
        face = shown.view.rootObject()
        noted.append([doing[0], "lit" if lit else "out", face.property("mode"), face.property("page"),
                      round(face.property("darkness"), 2), round(time.monotonic() - done_at[0], 2), frames[0]])
    def close(self):
        self.put(True)
        noted.append([doing[0], "let go"])

for event in ("sleep.wake", "screen.touched"):
    bus.on(event, lambda event=event, **_: said.append([doing[0], event]))
app = QGuiApplication([])
app.setQuitOnLastWindowClosed(False)
shown = Screen(side=540, setup=False, backlight=Light())
def a_frame():
    frames[0] += 1
shown.view.frameSwapped.connect(a_frame, Qt.DirectConnection)      # counted on the thread that draws, as each is shown

def step(steps):
    if not steps:
        print(json.dumps({"noted": noted, "said": said}))
        return app.quit()
    what, *about = steps[0]
    wait = 400
    if what == "wait":
        wait = about[0]
    elif what == "how dark":
        noted.append([doing[0], "seen", round(shown.view.rootObject().property("darkness"), 2)])
        wait = 0
    else:
        doing[0], done_at[0], frames[0] = (what if what != "tap" else "a tap"), time.monotonic(), 0
        if what == "tap":
            QTest.mouseClick(shown.view, Qt.LeftButton, Qt.NoModifier, (QPointF(*about) / 2).toPoint())
        elif what == "the screen is closed":
            shown.close()
        else:
            bus.emit(what, **(about[0] if about else {}))
    QTimer.singleShot(wait, lambda: step(steps[1:]))

QTimer.singleShot(0, lambda: step(json.loads(sys.argv[2])))
app.exec()
'''
THE_SETTINGS_CONTROL = (788, 830)
THE_BLACK_COMES_OVER_MS = 1200          # Face.qml, `Behavior on darkness`
AT_ONCE_S = 0.25                        # two frames, or 0.15 s if none comes (screen.py); a busy Mac is slower
LOCKED = {"locked": True, "by": "voice", "passcode": True, "voice": True, "text": "", "refused": False}


def ran(steps, switched=True) -> dict:
    done = subprocess.run([str(PYTHON), "-B", "-c", RUN, str(REPO / "aura"), json.dumps(steps), json.dumps(switched)],
                          capture_output=True, text=True, timeout=120, env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout.splitlines()[-1])


@pytest.fixture(scope="module")
def asleep_and_woken():
    return ran([["boot.complete"], ["wait", 600],
                ["sleep.begin"], ["wait", THE_BLACK_COMES_OVER_MS + 600],
                ["tap", *THE_SETTINGS_CONTROL], ["wait", 600],
                ["sleep.begin"], ["wait", THE_BLACK_COMES_OVER_MS + 600],
                ["sleep.wake"], ["wait", 600]])


def test_the_light_goes_out_when_she_sleeps_once_the_black_has_come_whole(asleep_and_woken):
    """The user, 14 December, at the Orin NX: "screen remains lit despite going to sleep, possible for backlight
    to turn off?" The face goes dark over 1.2 s; the light that went out before would cut that off."""
    first = asleep_and_woken["noted"][0]
    assert first[:5] == ["sleep.begin", "out", "asleep", "", 1.0], "nothing before she slept: it was lit from the start"
    assert THE_BLACK_COMES_OVER_MS / 1000 - 0.1 <= first[5] <= THE_BLACK_COMES_OVER_MS / 1000 + 0.5


def test_a_tap_lights_it_with_her_face_on_the_screen_and_does_nothing_else(asleep_and_woken):
    """His word: "needs to happen quickly once tapped or wake word spoken". Nobody saw the picture while the
    light was out, so her face is drawn whole at once, and the light comes when that frame is there: neither
    a lit black nor the page of before is seen."""
    what, lit, mode, page, darkness, after, frames = asleep_and_woken["noted"][1]
    assert (what, lit, mode, page) == ("a tap", "lit", "rest", ""), "awake, and the control under the finger was not tapped"
    assert darkness == 0, "her face, whole: the black did not take its 1.2 s to go"
    assert frames >= 2, "one that was on its way when she was tapped, and one with her face"
    assert after <= AT_ONCE_S
    assert ["a tap", "sleep.wake"] in asleep_and_woken["said"]


def test_what_the_app_says_at_the_wake_phrase_lights_it_the_same_way(asleep_and_woken):
    out, lit = asleep_and_woken["noted"][2:4]
    assert out[:5] == ["sleep.begin", "out", "asleep", "", 1.0]
    assert lit[:5] == ["sleep.wake", "lit", "rest", "", 0] and lit[5] <= AT_ONCE_S and lit[6] >= 2
    assert len(asleep_and_woken["noted"]) == 4, "four times in all: out, lit, out, lit"


def test_asleep_again_with_the_light_out_the_black_is_there_at_once_and_goes_out_of_the_way_at_once():
    """The second sleep of the two above went dark over 1.2 s, as the first: the light was on, and it is seen."""
    noted = ran([["boot.complete"], ["wait", 600], ["sleep.begin"], ["wait", THE_BLACK_COMES_OVER_MS + 600],
                 ["lock.state", {**LOCKED, "asked": False}], ["wait", 300], ["how dark"],
                 ["lock.state", {**LOCKED, "asked": True}], ["wait", 300], ["how dark"]])["noted"]
    assert [line[:3] for line in noted] == [["sleep.begin", "out", "asleep"], ["lock.state", "seen", 1.0],
                                           ["lock.state", "lit", "locked"], ["lock.state", "seen", 0.0]]


def test_where_the_light_is_not_switched_the_black_comes_and_goes_over_its_time_as_it_did():
    """A Mac, a board without the pin: the panel is lit throughout, and what is seen is the black going."""
    noted = ran([["boot.complete"], ["wait", 600], ["sleep.begin"], ["wait", THE_BLACK_COMES_OVER_MS + 600], ["how dark"],
                 ["sleep.wake"], ["wait", 200], ["how dark"],        # 0.6 s after she was woken: an event is given 0.4 s
                 ["wait", THE_BLACK_COMES_OVER_MS], ["how dark"]], switched=False)["noted"]
    assert [line[:2] for line in noted] == [["sleep.begin", "seen"], ["sleep.wake", "seen"], ["sleep.wake", "seen"]]
    assert noted[0][2] == 1 and 0.1 < noted[1][2] < 0.9 and noted[2][2] == 0


def test_woken_while_the_black_is_still_coming_the_light_never_goes_out():
    noted = ran([["boot.complete"], ["wait", 600], ["sleep.begin"], ["wait", 500], ["sleep.wake"],
                 ["wait", THE_BLACK_COMES_OVER_MS + 600]])["noted"]
    assert noted == []


def test_locked_with_nobody_at_the_lock_it_is_out_and_lit_when_the_lock_asks():
    """She is locked after every sleep, and the lock's page is dark until somebody comes ("asked")."""
    noted = ran([["boot.complete"], ["wait", 600],
                 ["lock.state", {**LOCKED, "asked": False}], ["wait", THE_BLACK_COMES_OVER_MS + 600],
                 ["lock.state", {**LOCKED, "asked": True}], ["wait", 600],
                 ["lock.state", {**LOCKED, "asked": False}], ["wait", THE_BLACK_COMES_OVER_MS + 600],
                 ["lock.state", {**LOCKED, "locked": False, "asked": False}], ["wait", 600]])["noted"]
    assert [line[:4] for line in noted] == [["lock.state", "out", "locked", ""], ["lock.state", "lit", "locked", ""],
                                           ["lock.state", "out", "locked", ""], ["lock.state", "lit", "unlocking", ""]]
    assert noted[0][4] == 1.0 and noted[1][5] <= AT_ONCE_S and noted[3][5] <= AT_ONCE_S
    assert noted[1][4] == 0 and noted[3][4] == 0, "the lock's page, and her face being opened: whole when the light comes"


def test_it_stays_lit_while_she_counts_down_and_when_she_has_shut_down():
    """The app ends there, and what it leaves must be lit: a line that is let go keeps what it was put at."""
    noted = ran([["boot.complete"], ["wait", 600],
                 ["shutdown.tick", {"secs_left": 10, "of": 10}], ["wait", 600],
                 ["shutdown.execute"], ["wait", THE_BLACK_COMES_OVER_MS + 600]])["noted"]
    assert noted == [], "black, and lit"


def test_a_screen_closed_while_she_sleeps_leaves_the_light_on():
    """A deploy, an update, the unit stopped: the app ends whatever she was doing."""
    noted = ran([["boot.complete"], ["wait", 600],
                 ["sleep.begin"], ["wait", THE_BLACK_COMES_OVER_MS + 600],
                 ["the screen is closed"], ["wait", 300]])["noted"]
    assert [line[:2] for line in noted] == [["sleep.begin", "out"], ["the screen is closed", "lit"], ["the screen is closed", "let go"]]


def test_the_face_does_not_take_its_time_over_the_black_while_the_light_is_out():
    face = (REPO / "aura" / "screen" / "Face.qml").read_text()
    assert "    property bool unlit: false\n" in face
    assert "    Behavior on darkness { enabled: face.moving && !face.unlit; NumberAnimation { duration: 1200;" in face


def test_the_app_gives_the_screen_no_light_of_its_own_so_the_boards_is_taken():
    assert 'Screen(logs=True, keeps=os.path.expanduser("~/.cache/aura/first_picture.png"))' in (REPO / "aura" / "aura.py").read_text()
    screen = (REPO / "aura" / "screen" / "screen.py").read_text()
    assert "self._backlight = backlight or Backlight(logs=logs)     # lit, before there is a frame" in screen
    assert screen.index("self._backlight = backlight or Backlight(logs=logs)") < screen.index("self.view = QQuickView()")
    assert "self._backlight.close()         # lit: the line keeps what it was last put at" in screen.split("def close(self)")[1]
