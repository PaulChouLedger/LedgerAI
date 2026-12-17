"""General's row that holds what is said to her, open, to her owner's voice, on the screen
(aura/screen/GeneralPage.qml, Face.qml, face.py, screen.py).

The user, 16 December, 19:35, of the voice gate: "I would like to get voice gating activated. this should
also be a toggel in settings menu, myabe under general?", and four minutes on: "leave gate swithed off for
now". The setting is the lock's (aura/boot/lock.py, Aura sound's), in the names the lead passed on at 20:15.

The screen runs here as in the app, as test_screen.py runs it: in a process of its own with the environment
tools/ui/setup.sh makes, on Qt's "offscreen" platform, and is tapped where its controls are. The other end
of the bus stands in for the lock as Aura sound said it will answer: it says how things stand when it is
asked ("security.look"), and most of a second after "security.owner_only" it says how they stand then; one
that has learned no voice says they are as they were. Skipped where the environment is not there.

Limit: a mouse, not a finger; and the lock's own part was not built when this was written.
tests/aura/test_screen_owner_only.py has every rule of the row without Qt.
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
import json, math, os, sys, traceback
from pathlib import Path
sys.path.insert(0, sys.argv[1])                 # the app's folder, as aura.py has it
import core.config
core.config.SETTINGS_FILE = Path(sys.argv[3]) / "app_settings.json"    # the settings of this run, not the repo's
from PySide6.QtCore import QPointF, QTimer, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest
from core.bus import bus
from core.state import state
from screen.screen import Screen

app = QGuiApplication([])
app.setQuitOnLastWindowClosed(False)
state.load()

class Light:                                    # in the place of the panel's light, which is not there here
    lit = True
    def put(self, lit): pass
    def close(self): pass

lock = json.loads(sys.argv[4])                  # what the lock says of how things stand; "deaf": it does not answer the switch
deaf = lock.pop("deaf", False)
heard, result = [], {}

def says_how_things_stand(**_said):
    bus.emit("security.state", **lock)

def switched(on=False, **_said):
    if deaf:
        return
    def answer():
        if lock.get("voice") and "owner_only" in lock:
            lock["owner_only"] = bool(on)
            print(f"[lock] Her owner's voice only, where she is open: {'on' if on else 'off'}", flush=True)
        says_how_things_stand()                 # as it was, where there is no voice to hold her to
    QTimer.singleShot(800, answer)

bus.on("security.look", says_how_things_stand)
bus.on("security.owner_only", switched)
for event in ("security.look", "security.owner_only", "zone.look", "update.look"):
    bus.on(event, lambda event=event, **said: heard.append([event, *said.values()]))
shown = Screen(side=540, backlight=Light())
face = shown.view.rootObject()

def on_the_face(item=None):
    """Everything that is shown on the face now."""
    for child in QQuickItem.childItems(item or face):
        if child.property("visible"):
            yield child
            yield from on_the_face(child)

def named(name):
    return [item for item in on_the_face() if item.objectName() == name]

def the(name):
    there = named(name)
    assert there, f"there is no {name!r} on the face"
    return there[0]

def words(name, within=None):
    there = [item for item in on_the_face(within) if item.objectName() == name]
    return there[0].property("text") if there else None

def middle_of(name):
    item = the(name)
    return item.mapToScene(QPointF(item.property("width") / 2, item.property("height") / 2)).toPoint()

def row(name):
    """A row of General: where it is on the face (of 1080), how tall, what it says of how things stand, its
    switch (None for a row with none), and how far from the face's middle its furthest corner is."""
    item = the(name)
    at = item.mapToItem(face, QPointF(0, 0))
    wide, tall = item.property("width"), item.property("height")
    switch = [part for part in on_the_face(item) if part.objectName() == "switch"]
    reach = max(math.hypot(x - 540, y - 540) for x in (at.x(), at.x() + wide) for y in (at.y(), at.y() + tall))
    return [round(at.y()), round(tall), words("detail", item), switch[0].property("on") if switch else None, round(reach)]

def look(name):
    general = face.property("page") == "general"
    result[name] = {
        **{about: face.property(about) for about in ("page", "gated", "ownerOnly", "ownerWhy", "voiced")},
        "rows": {one: row(one) for one in ("name", "user", "owner", "zone", "update", "report") if general and named(one)},
        "back": round(the("back").mapToItem(face, QPointF(0, 0)).y()) if general else None,
        "why": words("why"), "ink": the("why").property("color").name() if named("why") else None,
        "heard": list(heard)}
    heard.clear()

def take(steps):
    if not steps:
        print(json.dumps(result))
        return app.quit()
    (what, *about), *rest = steps
    wait = 300
    if what == "look":
        look(about[0])
        wait = 0
    elif what == "wait":
        wait = about[0]
    elif what == "tap":
        QTest.mouseClick(shown.view, Qt.LeftButton, Qt.NoModifier, middle_of(about[0]))
    elif what == "the lock learns a voice":
        lock["voice"] = True
        says_how_things_stand()
    else:
        bus.emit(what, **(about[0] if about else {}))
    QTimer.singleShot(wait, lambda: step(rest))

def step(steps):
    try:                                        # Qt goes on after an error in what it called: it has to end the run here
        take(steps)
    except Exception:
        traceback.print_exc()
        print("seen so far:", ", ".join(result), file=sys.stderr)
        os._exit(1)

QTimer.singleShot(0, lambda: step(json.loads(sys.argv[2])))
app.exec()
'''
# What the lock says: of a device whose owner's voice it has learned, of one that has learned none, and as
# a lock says it that has no such setting.
LEARNED = {"lock": True, "unlocks": "voice", "passcode": True, "voice": True, "owner_only": False}
NO_VOICE = {"lock": False, "unlocks": "passcode", "passcode": True, "voice": False, "owner_only": False}
BEFORE = {"lock": True, "unlocks": "voice", "passcode": True, "voice": True}
CHICAGO = ["zone.zones", {"zone": "America/Chicago", "offset": -360, "zones": [["America/Chicago", -360], ["Europe/Paris", 60]]}]
# Started, on a network by cable so that the Wi-Fi page does not open by itself, and General opened from the settings.
STARTED = [["boot.complete"], ["wifi.networks", {"networks": [], "cable": True}], ["wait", 1200]]
ON_GENERAL = [["tap", "settings"], ["wait", 700], ["tap", "general"], ["wait", 800]]
WARM = "#ff8a70"            # the ink of what went wrong (AuraKit's Look.warm)
SIX = ["name", "user", "owner", "zone", "update", "report"]


def run(folder: Path, steps, lock) -> tuple:
    """The screen of a device that was set up, with a stand-in for the lock on the bus that says `lock`,
    taken through `steps`: what was seen, and what was printed."""
    (folder / "app_settings.json").write_text(json.dumps({"setup_done": True}))
    ran = subprocess.run([str(PYTHON), "-B", "-c", RUN, str(REPO / "aura"), json.dumps(steps), str(folder), json.dumps(lock)],
                         capture_output=True, text=True, timeout=180, env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
    assert ran.returncode == 0, ran.stdout + ran.stderr
    return json.loads(ran.stdout.splitlines()[-1]), ran.stdout.splitlines()[:-1]


@pytest.fixture(scope="module")
def ran(tmp_path_factory) -> tuple:
    """General with the zone's row and the lock's: looked at, switched on, and switched off again."""
    return run(tmp_path_factory.mktemp("owner"), lock=dict(LEARNED), steps=STARTED + [CHICAGO] + ON_GENERAL + [
        ["look", "general"],
        ["tap", "owner"], ["look", "tapped"], ["wait", 1300], ["look", "on"],
        ["tap", "owner"], ["look", "tapped again"], ["wait", 1300], ["look", "off"],
        ["tap", "back"], ["wait", 700], ["tap", "general"], ["wait", 800], ["tap", "owner"], ["wait", 1300],
        ["tap", "back"], ["wait", 700], ["tap", "back"], ["wait", 800],
        ["tap", "settings"], ["wait", 700], ["tap", "general"], ["wait", 800], ["look", "opened again"],
    ])


@pytest.fixture(scope="module")
def seen(ran) -> dict:
    return ran[0]


def test_general_asks_the_lock_and_has_a_row_with_a_switch_that_is_off_to_begin_with(seen):
    general = seen["general"]
    assert ["security.look"] in general["heard"], "how do things stand"
    assert (general["page"], general["gated"], general["ownerOnly"], general["voiced"]) == ("general", True, False, True)
    assert list(general["rows"]) == SIX and general["rows"]["owner"][2:4] == ["", False]


def test_six_rows_are_each_as_tall_stand_apart_alike_end_above_the_way_back_and_are_inside_the_ring(seen):
    rows = seen["general"]["rows"]
    assert {rows[name][1] for name in SIX} == {78}
    assert [rows[name][0] for name in SIX] == [288 + 88 * at for at in range(6)]
    assert rows["report"][0] + rows["report"][1] < seen["general"]["back"] - 16
    assert max(rows[name][4] for name in SIX) < 448


def test_the_switch_moves_under_the_finger_and_asks_the_lock(seen):
    tapped, on = seen["tapped"], seen["on"]
    assert tapped["heard"] == [["security.owner_only", True]]
    assert (tapped["ownerOnly"], tapped["rows"]["owner"][3]) == (True, True), "before the lock has said so"
    assert (on["ownerOnly"], on["rows"]["owner"][3], on["why"], on["heard"]) == (True, True, None, [])


def test_tapped_again_it_is_off_again(seen):
    tapped, off = seen["tapped again"], seen["off"]
    assert tapped["heard"] == [["security.owner_only", False]] and tapped["rows"]["owner"][3] is False
    assert (off["ownerOnly"], off["rows"]["owner"][3], off["why"]) == (False, False, None)


def test_the_page_opened_again_shows_what_the_lock_keeps(seen):
    again = seen["opened again"]
    assert ["security.look"] in again["heard"] and (again["ownerOnly"], again["rows"]["owner"][3]) == (True, True)


def test_the_stand_in_says_the_locks_line_each_time_and_the_screen_prints_nothing_of_it(ran):
    printed = ran[1]
    assert [line for line in printed if "owner" in line.lower()] == [
        "[lock] Her owner's voice only, where she is open: on", "[lock] Her owner's voice only, where she is open: off",
        "[lock] Her owner's voice only, where she is open: on"]


@pytest.fixture(scope="module")
def deaf(tmp_path_factory) -> dict:
    """A lock that says how things stand and does not answer the switch."""
    return run(tmp_path_factory.mktemp("deaf"), lock={**LEARNED, "deaf": True}, steps=STARTED + ON_GENERAL + [
        ["tap", "owner"], ["wait", 5000], ["look", "waiting"], ["wait", 1600], ["look", "went back"]])[0]


def test_a_switch_the_lock_says_nothing_of_goes_back_and_the_page_says_so_in_the_ink_of_what_went_wrong(deaf):
    waiting, back = deaf["waiting"], deaf["went back"]
    assert (waiting["ownerOnly"], waiting["rows"]["owner"][3], waiting["why"]) == (True, True, None)
    assert (back["ownerOnly"], back["rows"]["owner"][3], back["why"], back["ink"]) == (False, False, "Not changed", WARM)
    assert back["page"] == "general", "the tap kept the page"


def test_without_the_zones_row_there_are_five_as_tall_as_five_were(deaf):
    rows = deaf["waiting"]["rows"]
    assert list(rows) == ["name", "user", "owner", "update", "report"] and {row[1] for row in rows.values()} == {88}
    assert [row[0] for row in rows.values()] == [288 + 98 * at for at in range(5)]


@pytest.fixture(scope="module")
def no_voice(tmp_path_factory) -> dict:
    """A device that has learned no voice, which then learns one."""
    return run(tmp_path_factory.mktemp("no_voice"), lock=dict(NO_VOICE), steps=STARTED + ON_GENERAL + [
        ["look", "general"], ["tap", "owner"], ["wait", 1200], ["look", "tapped"],
        ["the lock learns a voice"], ["wait", 300], ["look", "learned"],
        ["tap", "owner"], ["wait", 1300], ["look", "on"]])[0]


def test_with_no_voice_learned_the_row_says_so_has_no_switch_and_a_tap_asks_for_nothing(no_voice):
    general, tapped = no_voice["general"], no_voice["tapped"]
    assert (general["gated"], general["voiced"]) == (True, False)
    assert general["rows"]["owner"][2:4] == ["Not recorded", None], "the Security page's words for a voice that is not there"
    assert tapped["heard"] == [] and (tapped["ownerOnly"], tapped["why"]) == (False, None)


def test_once_a_voice_is_learned_the_row_has_its_switch(no_voice):
    learned, on = no_voice["learned"], no_voice["on"]
    assert learned["rows"]["owner"][2:4] == ["", False]
    assert on["heard"] == [["security.owner_only", True]] and on["rows"]["owner"][3] is True


def test_with_a_lock_that_has_no_such_setting_general_is_as_it_was(tmp_path):
    seen = run(tmp_path, lock=dict(BEFORE), steps=STARTED + [CHICAGO] + ON_GENERAL + [["look", "general"]])[0]["general"]
    assert seen["gated"] is False and list(seen["rows"]) == ["name", "user", "zone", "update", "report"]
    assert {row[1] for row in seen["rows"].values()} == {88} and [row[0] for row in seen["rows"].values()] == [288 + 98 * at for at in range(5)]
