"""The time zone's page on the screen (aura/screen/ZonePage.qml, GeneralPage.qml, face.py, screen.py):
General's row, the regions and their places, and the step of the first setup.

The user, 14 December, asked who sets the time zone of a puck that is sent away: "The user, in the set-up on
the screen and later in Settings."

The screen runs here as in the app, as test_screen.py runs it: in a process of its own with the environment
tools/ui/setup.sh makes, on Qt's "offscreen" platform, and is tapped where its controls are. The other end
of the bus is the stand-in for the part of the app that keeps the zone (tools/ui/zone_stand_in.py), with
this machine's own list of zones: it answers from a thread of its own, a second after a zone is asked for,
refuses one, and sets the zone for that process alone. Skipped where the environment is not there.

Limit: a mouse, not a finger; and no board's zone is set by any of it. tests/aura/test_screen_zone.py has
every rule of the page without Qt.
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
import json, os, sys, time, traceback
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
sys.path.insert(0, sys.argv[1])                 # the app's folder, as aura.py has it
sys.path.insert(0, sys.argv[4])                 # and the tools', for the stand-in
import core.config
core.config.SETTINGS_FILE = Path(sys.argv[3]) / "app_settings.json"    # the settings of this run, not the repo's
from PySide6.QtCore import QPointF, QTimer, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest
from core.bus import bus
from core.state import state
import screen.face
from screen.screen import Screen
from zone_stand_in import Zones, zones

app = QGuiApplication([])
app.setQuitOnLastWindowClosed(False)
state.load()

class Light:                                    # in the place of the panel's light, which is not there here
    lit = True
    def put(self, lit): pass
    def close(self): pass

stand_in = Zones(bus, zone="America/Chicago", refuses=["Europe/Amsterdam"], slow=1.0, for_this_process=True)
shown = Screen(side=540, backlight=Light())     # set up or not as the settings say
face = shown.view.rootObject()
heard, result = [], {}
for event in ("zone.look", "zone.set", "security.look", "setup.done"):
    bus.on(event, lambda event=event, **said: heard.append([event, *said.values()]))

def on_the_face(item=None):
    """Everything that is shown on the face now."""
    for child in QQuickItem.childItems(item or face):
        if child.property("visible"):
            yield child
            yield from on_the_face(child)

def named(begins):
    return sorted(item.objectName() for item in on_the_face() if item.objectName().startswith(begins))

def the(name):
    there = [item for item in on_the_face() if item.objectName() == name]
    assert there, f"there is no {name!r} on the face"
    return there[0]

def words(name, within=None):
    there = [item for item in on_the_face(within) if item.objectName() == name]
    return there[0].property("text") if there else None

def tap(name):
    item = the(name)
    if name.startswith("place "):               # a row of the list is made before it is seen: tapped there, the tap is another's
        top = item.mapToItem(the("zones"), QPointF(0, 0)).y()
        assert 0 <= top <= the("zones").height() - item.height(), f"{name!r} is not in sight to be tapped"
    QTest.mouseClick(shown.view, Qt.LeftButton, Qt.NoModifier,
                     item.mapToScene(QPointF(item.property("width") / 2, item.property("height") / 2)).toPoint())

def rows():
    """The rows of the list that are seen, from the top: each what it says, how far it is from UTC, and
    the sign at its end."""
    if not named("zones"):
        return []
    seen = []
    for row in on_the_face(the("zones")):
        if row.objectName().startswith("place "):
            top = row.mapToItem(the("zones"), QPointF(0, 0)).y()
            if -row.height() / 2 < top < the("zones").height() - row.height() / 2:
                sign = next((item.property("name") for item in on_the_face(row) if item.objectName() == "mark"), "")
                says = next(item.property("text") for item in on_the_face(row) if item.property("text") is not None)
                seen.append((top, [says, words("offset", row) or "", sign, round(row.property("opacity"), 1)]))
    return [row for top, row in sorted(seen)]

def time_in(zone):
    """The time as the face shows it in that zone, a moment ago and now: the minute may turn between."""
    return [screen.face.clock(datetime.fromtimestamp(at, ZoneInfo(zone)).timetuple()) for at in (time.time() - 5, time.time())]

def look(name):
    general = {row: [the(row).property("y"), the(row).property("height"), words("detail", the(row))]
               for row in ("name", "user", "zone", "update", "report") if named(row) and face.property("page") == "general"}
    result[name] = {
        **{about: face.property(about) for about in ("page", "setup", "offered", "zone", "region", "naming", "whose")},
        "head": words("head"), "standing": words("standing"), "warm": named("standing") and the("standing").property("color").name(),
        "asked": words("asked"), "the place": words("offered"), "its offset": words("its offset"),
        "seek": face.property("seek"), "finds": words("finds"), "typed": words("sought"),
        "enters": the("key enter").property("opacity") == 1 if named("key enter") else None,
        "rows": rows(), "listed": len(face.property("places").toVariant() if hasattr(face.property("places"), "toVariant") else face.property("places")),
        "general": general,
        "glass": sorted(item.objectName() for item in on_the_face() if item.property("shaderStatus") is not None),
        "how far": round(the("how far").property("y")) if named("how far") else None,
        "at": round(the("zones").property("contentY") - the("zones").property("originY")) if named("zones") else None,
        "clock": face.property("clock"), "in chicago": time_in("America/Chicago"), "in berlin": time_in("Europe/Berlin"),
        "asked for": list(stand_in.asked), "this machine has": len(zones()),
        "kept": json.loads(core.config.SETTINGS_FILE.read_text()).get("setup_done") if core.config.SETTINGS_FILE.exists() else None,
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
        tap(about[0])
    elif what == "type":                        # with the keys that are shown
        for sign in about[0]:
            tap("key space" if sign == " " else "key " + sign)
    elif what == "bring":                       # the list moved so that a row of it is in its middle
        names = [row["name"] for row in face.property("places")]
        furthest = the("zones").property("contentHeight") - the("zones").height()
        the("zones").setProperty("contentY", the("zones").property("originY") + max(0, min(furthest, names.index(about[0]) * 80 - 160)))
    elif what == "move the list":               # a finger put on it, moved up, and lifted
        middle = the("zones").mapToScene(QPointF(360, 190)).toPoint()
        QTest.mousePress(shown.view, Qt.LeftButton, Qt.NoModifier, middle)
        for moved in range(4, 64, 4):
            QTest.mouseMove(shown.view, QPointF(middle.x(), middle.y() - moved).toPoint(), 10)
        QTest.mouseRelease(shown.view, Qt.LeftButton, Qt.NoModifier, QPointF(middle.x(), middle.y() - 60).toPoint(), 10)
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
OF_THE_ROW = "place "
STARTED = [["boot.complete"], ["wifi.networks", {"networks": [], "cable": True}], ["wait", 900]]
USER = "Elena Marsh"    # made up
# The ink of what went wrong (AuraKit's Look.warm), and of what is said about something (Look.dim).
WARM, DIM = "#ff8a70", "#a79f93"


def run(folder: Path, steps, kept=None) -> dict:
    """The screen started with the settings file `kept`, or with none as on a new device, and taken through `steps`."""
    if kept is not None:
        (folder / "app_settings.json").write_text(json.dumps(kept))
    ran = subprocess.run([str(PYTHON), "-B", "-c", RUN, str(REPO / "aura"), json.dumps(steps), str(folder), str(REPO / "tools" / "ui")],
                         capture_output=True, text=True, timeout=180,
                         env={**{name: value for name, value in os.environ.items() if name != "TZ"}, "QT_QPA_PLATFORM": "offscreen"})
    assert ran.returncode == 0, ran.stdout + ran.stderr
    assert USER not in "\n".join(ran.stdout.splitlines()[:-1]) + ran.stderr, "the user's name is not put in the log"
    return json.loads(ran.stdout.splitlines()[-1])


@pytest.fixture(scope="module")
def seen(tmp_path_factory) -> dict:
    """A device that was set up: Settings, General, and the time zone's page."""
    return run(tmp_path_factory.mktemp("zone"), kept={"setup_done": True}, steps=STARTED + [
        ["look", "at rest"],
        ["tap", "settings"], ["wait", 700], ["tap", "general"], ["wait", 800], ["look", "general"],
        ["tap", "zone"], ["wait", 800], ["look", "the regions"],
        ["tap", OF_THE_ROW + "America"], ["wait", 500], ["look", "the americas"],
        ["move the list"], ["wait", 600], ["look", "moved"],
        ["tap", "back"], ["wait", 400], ["look", "the regions again"],
        ["bring", "Europe"], ["wait", 300], ["tap", OF_THE_ROW + "Europe"], ["wait", 500], ["look", "europe"],
        # The stand-in refuses Amsterdam, a second after it is asked for. (A step that taps takes 0.3 s.)
        ["tap", OF_THE_ROW + "Europe/Amsterdam"], ["look", "asked for"],
        ["tap", OF_THE_ROW + "Europe/Andorra"], ["look", "another tapped meanwhile"],
        ["wait", 1000], ["look", "refused"],
        ["bring", "Europe/Berlin"], ["wait", 300], ["tap", OF_THE_ROW + "Europe/Berlin"], ["wait", 1600], ["look", "set"],
        ["tap", "zone"], ["wait", 800], ["look", "the regions after"],
        ["bring", "America"], ["wait", 300], ["look", "the americas brought"],
        ["bring", "Europe"], ["wait", 300], ["look", "europe brought"], ["tap", OF_THE_ROW + "Europe"], ["wait", 500], ["look", "europe after"],
        ["tap", "back"], ["wait", 400], ["tap", "back"], ["wait", 800], ["look", "back on general"],
        ["tap", "back"], ["wait", 800], ["tap", "back"], ["wait", 800], ["look", "on the face"],
    ])


def test_general_has_a_row_for_the_time_zone_that_says_where_the_board_is(seen):
    general = seen["general"]
    assert general["page"] == "general" and general["zone"] == "America/Chicago"
    assert general["general"]["zone"][2] == "Chicago"
    assert general["glass"] == ["back", "name", "report", "update", "user", "zone"]
    assert ["zone.look"] in general["heard"], "asked of the app, which is what the stand-in answered"


def test_with_the_zones_row_general_has_five_rows_each_under_the_one_before_and_over_the_way_back(seen):
    rows = seen["general"]["general"]
    assert list(rows) == ["name", "user", "zone", "update", "report"]
    tops = [rows[name][0] for name in rows]
    assert tops == [0, 98, 196, 294, 392] and {rows[name][1] for name in rows} == {88}
    assert 288 + tops[-1] + 88 < 828 - 40, "the last row ends well above the control that goes back"


def test_the_row_opens_the_page_which_lists_the_regions_with_the_boards_marked(seen):
    regions = seen["the regions"]
    assert (regions["page"], regions["head"], regions["standing"], regions["warm"]) == ("zone", "Time zone", "Chicago  ·  UTC−6", DIM)
    assert regions["rows"][:2] == [["Africa", "", "chevron-right", 1.0], ["Americas", "", "check", 1.0]]
    assert regions["listed"] == 11, "ten regions, and UTC"
    assert regions["glass"] == ["back", "places", "seek"], "the list, the way back, and the control that looks for a place by name"


def test_a_region_lists_its_places_and_opens_where_the_boards_is(seen):
    """Of 144 on this machine as on the board: a list that began at Adak would have Chicago thirty rows down."""
    americas = seen["the americas"]
    assert (americas["head"], americas["region"], americas["standing"]) == ("Americas", "America", "Chicago  ·  UTC−6")
    assert ["Chicago", "UTC−6", "check", 1.0] in americas["rows"]
    assert all(sign == "" for says, offset, sign, opacity in americas["rows"] if says != "Chicago")
    assert all(offset.startswith("UTC") for says, offset, sign, opacity in americas["rows"])
    assert americas["listed"] > 100 and americas["at"] > 1000
    assert americas["heard"] == [], "the app is asked nothing for a look at a list"


def test_the_bar_at_the_lists_edge_goes_down_as_the_list_is_moved(seen):
    americas, moved = seen["the americas"], seen["moved"]
    assert moved["at"] > americas["at"] + 20, "the list went up under the finger"
    assert moved["how far"] >= americas["how far"] and americas["how far"] > 40
    assert seen["the regions"]["how far"] == 40, "at its top while the list is"
    assert moved["page"] == "zone"


def test_back_from_the_places_lists_the_regions_again(seen):
    again = seen["the regions again"]
    assert (again["page"], again["region"], again["head"], again["listed"]) == ("zone", "", "Time zone", 11)
    assert again["rows"][:2] == [["Africa", "", "chevron-right", 1.0], ["Americas", "", "check", 1.0]] and again["at"] == 0


def test_a_place_that_is_tapped_is_asked_of_the_app_and_the_list_takes_no_tap_until_it_answers(seen):
    europe, asked, meanwhile = seen["europe"], seen["asked for"], seen["another tapped meanwhile"]
    assert europe["rows"][0] == ["Amsterdam", "UTC+1", "", 1.0] and europe["at"] == 0, "a region without the board's zone begins at its top"
    assert asked["heard"] == [["zone.set", "Europe/Amsterdam"]]
    assert asked["standing"] == "Setting Amsterdam" and {row[3] for row in asked["rows"]} == {0.5}
    assert meanwhile["heard"] == [] and meanwhile["asked for"] == ["Europe/Amsterdam"]


def test_a_zone_that_is_refused_is_said_why_in_the_ink_of_what_went_wrong(seen):
    refused = seen["refused"]
    assert (refused["page"], refused["region"], refused["zone"]) == ("zone", "Europe", "America/Chicago")
    assert (refused["standing"], refused["warm"]) == ("That time zone could not be set", WARM)
    assert {row[3] for row in refused["rows"]} == {1.0}, "and the list takes a tap again"


def test_when_the_zone_is_set_general_is_back_with_it_on_its_row_and_the_clock_on_the_face_is_that_zones(seen):
    """The screen has the process read the board's zone again when the app says it was changed. Chicago
    and Berlin are seven hours apart all year but for a few weeks in which they are six or eight."""
    was, now = seen["at rest"], seen["set"]
    assert was["clock"] in was["in chicago"]
    assert (now["page"], now["zone"], now["general"]["zone"][2]) == ("general", "Europe/Berlin", "Berlin")
    assert now["asked for"] == ["Europe/Amsterdam", "Europe/Berlin"]
    assert now["clock"] in now["in berlin"] and now["clock"] not in now["in chicago"]
    assert seen["on the face"]["page"] == "" and seen["on the face"]["clock"] in seen["on the face"]["in berlin"]


def test_opened_again_the_page_marks_the_new_zone_and_its_region_opens_where_it_is(seen):
    regions, brought, europe = seen["the regions after"], seen["europe brought"], seen["europe after"]
    assert regions["standing"] in ("Berlin  ·  UTC+1", "Berlin  ·  UTC+2")
    # The list is where the marked row is when the page is opened, as the page says of itself. (Until 1 January a
    # page was seen whole in the moment it was opened, before it had been given what it lists now, and this list
    # was at its top with the mark out of sight: a page comes in over frames since, "the face goes from one thing
    # to the next", and has its rows when it is first seen.)
    assert ["Europe", "", "check", 1.0] in regions["rows"]
    assert ["Europe", "", "check", 1.0] in brought["rows"]
    assert ["Americas", "", "chevron-right", 1.0] in seen["the americas brought"]["rows"], "where the board was: not marked any more"
    assert ["Berlin", europe["standing"].split("  ·  ")[1], "check", 1.0] in europe["rows"]
    assert europe["at"] > 0, "the list is where Berlin is, not at its top"


def test_back_goes_from_the_page_to_general_to_the_settings_and_to_the_face(seen):
    assert seen["back on general"]["page"] == "general"
    assert seen["on the face"]["page"] == ""


@pytest.fixture(scope="module")
def new_device(tmp_path_factory) -> dict:
    """A device with no settings yet: the two names, then the time zone, then the Security page."""
    return run(tmp_path_factory.mktemp("new"), steps=STARTED + [
        ["look", "the puck's name"],
        ["type", "kitchen"], ["tap", "key enter"], ["wait", 400],
        ["type", USER.lower()], ["tap", "key enter"], ["wait", 800], ["look", "offered"],
        ["listener.state", {"state": "listening"}], ["listener.wake"], ["listener.state", {"state": "waiting"}], ["look", "spoken to"],
        ["tap", "other"], ["wait", 500], ["look", "the regions"],
        ["bring", "Europe"], ["wait", 300], ["tap", OF_THE_ROW + "Europe"], ["wait", 500], ["look", "europe"],
        ["tap", "back"], ["wait", 400], ["tap", "back"], ["wait", 500], ["look", "offered again"],
        ["tap", "other"], ["wait", 500], ["bring", "Europe"], ["wait", 300], ["tap", OF_THE_ROW + "Europe"], ["wait", 500],
        ["bring", "Europe/Berlin"], ["wait", 300], ["tap", OF_THE_ROW + "Europe/Berlin"], ["wait", 1600], ["look", "chosen"],
    ])


@pytest.fixture(scope="module")
def kept_as_it_is(tmp_path_factory) -> dict:
    """And one whose owner is where the board was flashed: one tap."""
    return run(tmp_path_factory.mktemp("kept"), steps=STARTED + [
        ["type", "kitchen"], ["tap", "key enter"], ["wait", 400],
        ["tap", "next"], ["wait", 800], ["look", "offered"],            # no name for the user
        ["tap", "keep"], ["wait", 800], ["look", "kept"],
    ])


def test_the_setup_asks_for_the_zones_when_it_begins_and_the_names_come_first(new_device):
    first = new_device["the puck's name"]
    assert (first["page"], first["setup"], first["naming"], first["whose"]) == ("general", True, True, "puck")
    assert ["zone.look"] in first["heard"]


def test_after_the_names_the_setup_shows_the_zone_the_board_has_with_two_things_to_tap(new_device):
    offered = new_device["offered"]
    assert (offered["page"], offered["setup"], offered["offered"]) == ("zone", True, True)
    assert (offered["head"], offered["asked"], offered["the place"], offered["its offset"]) == (
        "Time zone", "This Aura's clock is set for", "Chicago", "UTC−6")
    assert offered["glass"] == ["keep", "other"], "and neither a way back nor a way on beside them"
    assert offered["rows"] == []
    assert new_device["spoken to"]["page"] == "zone", "the wake phrase does not take the setup's page"


def test_choose_another_lists_the_regions_and_back_returns_to_what_was_offered(new_device):
    regions, europe, again = new_device["the regions"], new_device["europe"], new_device["offered again"]
    assert (regions["offered"], regions["rows"][1], regions["glass"]) == (False, ["Americas", "", "check", 1.0], ["back", "places", "seek"])
    assert (europe["head"], europe["rows"][0][0]) == ("Europe", "Amsterdam")
    assert (again["page"], again["offered"], again["the place"]) == ("zone", True, "Chicago")


def test_a_zone_chosen_in_the_setup_is_asked_of_the_app_and_the_passcode_comes_when_it_is_set(new_device):
    chosen = new_device["chosen"]
    assert (chosen["page"], chosen["setup"], chosen["zone"]) == ("security", True, "Europe/Berlin")
    assert chosen["asked for"] == ["Europe/Berlin"]
    assert ["security.look"] in chosen["heard"] and not chosen["kept"], "the setup is not over: the passcode is next"


def test_the_boards_zone_is_kept_with_one_tap_and_the_app_is_asked_for_none(kept_as_it_is):
    offered, kept = kept_as_it_is["offered"], kept_as_it_is["kept"]
    assert (offered["page"], offered["offered"], offered["the place"]) == ("zone", True, "Chicago")
    assert (kept["page"], kept["setup"], kept["zone"], kept["asked for"]) == ("security", True, "America/Chicago", [])
    assert ["zone.set", "America/Chicago"] not in kept["heard"]


# --- A place looked for by its name -----------------------------------------------------

@pytest.fixture(scope="module")
def sought(tmp_path_factory) -> dict:
    """The user, 16 December, asked what the long lists should have: "A typed search with the panel's keyboard"."""
    return run(tmp_path_factory.mktemp("sought"), kept={"setup_done": True}, steps=STARTED + [
        ["tap", "settings"], ["wait", 700], ["tap", "general"], ["wait", 800], ["tap", "zone"], ["wait", 800],
        ["tap", OF_THE_ROW + "America"], ["wait", 500],
        ["tap", "seek"], ["wait", 400], ["look", "the keys"],
        ["type", "zzq"], ["look", "no such place"], ["tap", "key enter"], ["wait", 300], ["look", "entered for nothing"],
        ["tap", "key back"], ["tap", "key back"], ["tap", "key back"],
        ["type", "new y"], ["look", "typed"],
        ["tap", "key back"], ["tap", "key back"], ["look", "fewer letters"],
        ["tap", "key enter"], ["wait", 500], ["look", "found"],
        ["tap", "back"], ["wait", 400], ["look", "the keys again"],
        ["type", " y"], ["tap", "key enter"], ["wait", 500], ["look", "the one"],
        ["tap", OF_THE_ROW + "America/New_York"], ["look", "asked for"], ["wait", 1600], ["look", "set"],
        ["tap", "zone"], ["wait", 800], ["tap", "seek"], ["wait", 400], ["type", "b"], ["tap", "back"], ["wait", 400],
        ["look", "back from the keys"],
    ])


def test_the_control_beside_the_way_back_brings_the_keys_up_in_the_lists_place(sought):
    keys = sought["the keys"]
    assert (keys["page"], keys["seek"], keys["head"], keys["finds"], keys["typed"]) == ("zone", "typing", "Time zone", "Type a place's name", "")
    assert keys["glass"] == ["back"] and keys["rows"] == [] and keys["enters"] is False, "nothing is typed: the key that enters is dim"
    assert {said[0] for said in keys["heard"]} == {"zone.look", "security.look"}, "what General and the page ask as they open, and nothing for this"


def test_a_name_no_place_has_is_said_so_and_the_key_that_enters_does_nothing(sought):
    none, entered = sought["no such place"], sought["entered for nothing"]
    assert (none["typed"], none["finds"], none["enters"]) == ("Zzq", "No place of that name", False)
    assert (entered["seek"], entered["typed"]) == ("typing", "Zzq")


def test_as_a_name_is_typed_the_page_says_how_many_places_of_every_region_have_it(sought):
    typed, fewer = sought["typed"], sought["fewer letters"]
    assert (typed["typed"], typed["finds"], typed["enters"]) == ("New Y", "New York", True), "a word begins with a capital by itself"
    assert fewer["typed"] == "New" and fewer["finds"].endswith(" places") and int(fewer["finds"].split()[0]) > 1


def test_the_key_that_enters_lists_them_those_that_begin_with_it_first_under_what_was_typed(sought):
    found = sought["found"]
    assert (found["seek"], found["head"], found["region"]) == ("found", "Time zone", "America")
    assert found["standing"] == f'{found["listed"]} places with "New"' and found["warm"] == DIM
    assert found["rows"][0][0].startswith("New") and ["New York", "UTC−5", "", 1.0] in found["rows"] + sought["the one"]["rows"]
    assert all(offset.startswith("UTC") for says, offset, sign, opacity in found["rows"])
    assert found["glass"] == ["back", "places"] and found["at"] == 0, "no control to look again beside the way back; from its top"


def test_back_from_those_found_is_the_keys_with_what_was_typed(sought):
    again = sought["the keys again"]
    assert (again["seek"], again["typed"], again["finds"]) == ("typing", "New", sought["fewer letters"]["finds"])


def test_a_place_that_was_found_is_set_by_a_tap_as_one_in_a_regions_list_is(sought):
    one, asked, now = sought["the one"], sought["asked for"], sought["set"]
    assert one["standing"] == '1 place with "New Y"' and one["rows"] == [["New York", "UTC−5", "", 1.0]]
    assert asked["heard"] == [["zone.set", "America/New_York"]] and asked["standing"] == "Setting New York"
    assert (now["page"], now["zone"], now["general"]["zone"][2]) == ("general", "America/New_York", "New York")


def test_back_from_the_keys_is_the_list_that_was_there_and_nothing_is_looked_for(sought):
    back = sought["back from the keys"]
    assert (back["page"], back["seek"], back["head"], back["listed"]) == ("zone", "", "Time zone", 11)
    assert back["glass"] == ["back", "places", "seek"]
