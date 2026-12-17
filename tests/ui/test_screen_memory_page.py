"""The memory's page on the screen (aura/screen/MemoryPage.qml, SettingsPage.qml, face.py, screen.py): the
settings' row, the sections and their things, one thing forgotten, everything forgotten, and the switch.

The lead's task of 15 December, 16:36: "A page in the settings for it: what she has kept, by section, each
thing with a way to forget it; a way to forget all of it (asked twice, as the reset is); and the setting,
on or off."

The screen runs here as in the app, as test_screen.py runs it: in a process of its own with the environment
tools/ui/setup.sh makes, on Qt's "offscreen" platform, and is tapped where its controls are. The other end
of the bus is the stand-in for the part of the app that says what she keeps (tools/ui/told_stand_in.py),
with twelve made-up things: it answers from a thread of its own, most of a second after it is asked.
Skipped where the environment is not there.

The last tests run the same page with the app's own part in the stand-in's place (aura/llm/kept.py, with
the store, llm/told.py, on a folder of the run's own, and the run's own settings file). That part wants
numpy, which the screen's environment has not: they run with the simulation's (tools/simulate/setup.sh,
.venv-sim, which has both as the board's has) and are skipped where that is not there.

Limit: a mouse, not a finger. tests/aura/test_screen_memory.py has every rule of the page without Qt.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
PYTHON = REPO / ".venv-ui" / "bin" / "python"
WITH_THE_APP = REPO / ".venv-sim" / "bin" / "python"        # an environment with Qt and what the app's part wants
sys.path.insert(0, str(REPO / "tools" / "ui"))

from told_stand_in import MADE_UP               # noqa: E402

pytestmark = pytest.mark.skipif(not PYTHON.exists(), reason="tools/ui/setup.sh has not been run here")

RUN = r'''
import json, os, sys, traceback
from pathlib import Path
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
from screen.screen import Screen
from told_stand_in import Told

app = QGuiApplication([])
app.setQuitOnLastWindowClosed(False)
state.load()

class Light:                                    # in the place of the panel's light, which is not there here
    lit = True
    def put(self, lit): pass
    def close(self): pass

about = json.loads(sys.argv[5])
stand_in = store = None
if about is not None and about.get("app"):      # the app's own part, and its store filled with the stand-in's things
    import llm.told as told_of
    from llm.kept import Kept
    from told_stand_in import MADE_UP
    store = told_of.Told(Path(sys.argv[3]) / "told")
    for section, said, when, limit in MADE_UP:
        store.add(said, section=section, limit=limit, when=when)
    Kept(bus, store)
elif about is not None:
    stand_in = Told(bus, slow=0.8, **about)
shown = Screen(side=540, backlight=Light())
face = shown.view.rootObject()
heard, result, pressed = [], {}, []
for event in ("told.look", "told.forget", "told.forget_all", "told.keep"):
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

def middle_of(name):
    item = the(name)
    if name.startswith("thing "):               # a row of the list is made before it is seen: tapped there, the tap is another's
        top = item.mapToItem(the("things"), QPointF(0, 0)).y()
        assert 0 <= top <= the("things").height() - item.height(), f"{name!r} is not in sight to be tapped"
    return item.mapToScene(QPointF(item.property("width") / 2, item.property("height") / 2)).toPoint()

def rows():
    """The rows of the list that are seen, from the top: each what it says, what is said about it (how
    many things, or the day), and how clearly it is drawn."""
    if not named("things"):
        return []
    seen = []
    for row in on_the_face(the("things")):
        if row.objectName().startswith("thing "):
            top = row.mapToItem(the("things"), QPointF(0, 0)).y()
            if -row.height() / 2 < top < the("things").height() - row.height() / 2:
                seen.append((top, [words("section", row) or words("said", row), words("count", row) or words("day", row),
                                   round(row.property("opacity"), 1)]))
    return [row for top, row in sorted(seen)]

def in_the_files():
    """What the store's folder has: his words in the sections' files, and how many it notes as forgotten."""
    folder, said, noted = Path(sys.argv[3]) / "told", [], 0
    for path in sorted(folder.glob("*.json")) if folder.is_dir() else ():
        there = json.loads(path.read_text())
        if path.name == "forgotten.json":
            noted = len(there)
        else:
            said += [thing["said"] for thing in (there if isinstance(there, list) else there.get("things", []))]
    return {"said": said, "noted as forgotten": noted,
            "setting": json.loads(core.config.SETTINGS_FILE.read_text()).get("keeps_what_she_is_told")}

def look(name):
    settings = {row: [the(row).property("y"), the(row).property("height"), words("detail", the(row))]
                for row in ("general", "wifi", "security", "memory", "power") if named(row) and face.property("page") == "settings"}
    result[name] = {
        **{about: face.property(about) for about in ("page", "remembers", "keeping", "told", "folder", "thing", "everything")},
        "head": words("head"), "standing": words("standing"), "ink": named("standing") and the("standing").property("color").name(),
        "rows": rows(), "listed": len(face.property("things")), "settings": settings,
        "whole": words("words"), "told on": words("told on"), "what comes of it": words("what comes of it"),
        "what is lost": words("what is lost"), "what stays": words("what stays"), "nothing": words("nothing"),
        "switch": next((item.property("on") for item in on_the_face(the("keep")) if item.objectName() == "switch"), None) if named("keep") else None,
        "filled": round(the("hold").property("filled"), 2) if named("hold") else None,
        "glass": sorted(item.objectName() for item in on_the_face() if item.property("shaderStatus") is not None),
        "asked": [list(one) for one in stand_in.asked] if stand_in else [],
        "files": in_the_files() if store else None,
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
    elif what == "press":                       # a finger put down on something and left there
        pressed[:] = [middle_of(about[0])]
        QTest.mousePress(shown.view, Qt.LeftButton, Qt.NoModifier, pressed[0])
    elif what == "release":                     # and lifted where it was put down, whatever is there by now
        QTest.mouseRelease(shown.view, Qt.LeftButton, Qt.NoModifier, pressed[0])
    elif what == "bring":                       # the list moved so that a row of it is at its top
        names = [row["name"] for row in face.property("things")]
        tall = 104 if face.property("folder") else 80
        furthest = max(0, the("things").property("contentHeight") - the("things").height())
        the("things").setProperty("contentY", the("things").property("originY") + min(furthest, names.index(about[0]) * tall))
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
ROW = "thing "
# Started, on a network by cable so that the Wi-Fi page does not open by itself; and the stand-in has
# answered what the face asked at her start.
STARTED = [["boot.complete"], ["wifi.networks", {"networks": [], "cable": True}], ["wait", 1500]]
# The ink of what went wrong (AuraKit's Look.warm), and of what is said about something (Look.dim).
WARM, DIM = "#ff8a70", "#a79f93"
# The made-up things, by the numbers the stand-in gives them: the order they are written in, from 1.
NUTS, PORK, TABLETS = 9, 10, 11
SAID = {number: said for number, (_section, said, _when, _limit) in enumerate(MADE_UP, 1)}


def run(folder: Path, steps, stand_in=None, python=PYTHON) -> dict:
    """The screen of a device that was set up, with the stand-in on the bus (`stand_in` is what it is made
    with; False for none, as with an app that has no such part; {"app": True} for the app's own part in
    its place), taken through `steps`."""
    (folder / "app_settings.json").write_text(json.dumps({"setup_done": True}))
    ran = subprocess.run([str(python), "-B", "-c", RUN, str(REPO / "aura"), json.dumps(steps), str(folder), str(REPO / "tools" / "ui"),
                          json.dumps(None if stand_in is False else stand_in or {})],
                         capture_output=True, text=True, timeout=180, env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
    assert ran.returncode == 0, ran.stdout + ran.stderr
    printed = "\n".join(ran.stdout.splitlines()[:-1]) + ran.stderr
    assert not any(said in printed for said in SAID.values()), "what he told her is not put in the log"
    return json.loads(ran.stdout.splitlines()[-1])


@pytest.fixture(scope="module")
def seen(tmp_path_factory) -> dict:
    """The settings, the memory's page, a section, a thing forgotten, the switch, and everything forgotten."""
    return run(tmp_path_factory.mktemp("memory"), steps=STARTED + [
        ["look", "at rest"],
        ["tap", "settings"], ["wait", 700], ["look", "settings"],
        ["tap", "memory"], ["wait", 800], ["look", "the sections"],
        ["bring", "health"], ["wait", 300], ["tap", ROW + "health"], ["wait", 500], ["look", "health"],
        ["tap", ROW + str(NUTS)], ["wait", 500], ["look", "a thing alone"],
        ["tap", "back"], ["wait", 400], ["look", "back in health"],
        ["tap", ROW + str(PORK)], ["wait", 400], ["tap", "forget"], ["look", "asked to forget"],
        ["tap", ROW + str(PORK)], ["look", "tapped meanwhile"],
        ["wait", 1200], ["look", "forgotten"],
        ["tap", "back"], ["wait", 400], ["look", "the sections after"],
        ["tap", "keep"], ["look", "switch tapped"], ["wait", 1200], ["look", "switched off"],
        ["tap", "keep"], ["wait", 1300], ["look", "switched on"],
        ["tap", "all"], ["wait", 500], ["look", "asked about everything"],
        ["tap", "back"], ["wait", 400], ["look", "not after all"],
        ["tap", "all"], ["wait", 500], ["press", "hold"], ["wait", 1000], ["look", "held a second"], ["release"], ["wait", 600],
        ["look", "let go of"],
        ["press", "hold"], ["wait", 3300], ["look", "held to its end"], ["release"], ["wait", 1300], ["look", "nothing kept"],
        ["tap", "back"], ["wait", 800], ["look", "the settings after"],
        ["tap", "back"], ["wait", 800], ["look", "on the face"],
    ])


def test_she_asks_what_is_kept_at_her_start_and_the_stand_in_answers(seen):
    rest = seen["at rest"]
    assert rest["heard"] == [["told.look"]] and (rest["remembers"], rest["keeping"], rest["told"]) == (True, True, 12)
    assert rest["page"] == "", "and nothing of it is on the face"


def test_the_settings_have_a_row_for_the_memory_that_says_how_many_things(seen):
    settings = seen["settings"]
    assert settings["page"] == "settings" and settings["settings"]["memory"][2] == "12 things"
    assert settings["glass"] == ["back", "general", "memory", "power", "security", "wifi"]
    assert ["told.look"] in settings["heard"], "asked again when the settings open"


def test_with_the_memorys_row_the_settings_have_five_rows_each_under_the_one_before_and_over_the_way_back(seen):
    rows = seen["settings"]["settings"]
    assert list(rows) == ["general", "wifi", "security", "memory", "power"]
    tops = [rows[name][0] for name in rows]
    assert tops == [0, 98, 196, 294, 392] and {rows[name][1] for name in rows} == {88}
    assert 288 + tops[-1] + 88 < 828 - 40, "the last row ends well above the control that goes back"


def test_the_row_opens_the_page_which_lists_the_sections_that_have_something(seen):
    """Five of the store's eight have something; the page is three rows and most of a fourth tall."""
    sections = seen["the sections"]
    assert (sections["page"], sections["head"], sections["standing"], sections["ink"]) == (
        "memory", "Memory", "What you have told Aura about yourself", DIM)
    assert sections["rows"][:3] == [["About me", "3 things", 1.0], ["People and animals", "4 things", 1.0],
                                    ["Home and things", "1 thing", 1.0]]
    assert sections["listed"] == 5 and sections["switch"] is True
    assert sections["glass"] == ["all", "back", "keep", "kept"]
    assert ["told.look"] in sections["heard"]


def test_a_section_lists_its_things_in_his_words_the_newest_first_each_with_its_day_and_nothing_else(seen):
    """A thing he cannot have or does not do is listed as any other is: "A limit" stood after its day until 16
    December, the code's word, and the user had it taken off. (The pork and the hazelnuts are such things.)"""
    health = seen["health"]
    assert (health["page"], health["folder"], health["head"], health["standing"]) == ("memory", "health", "Health and food", "3 things")
    assert health["rows"] == [[SAID[TABLETS], "15 December 2026", 1.0], [SAID[PORK], "15 December 2026", 1.0],
                              [SAID[NUTS], "14 December 2026", 1.0]]
    assert health["glass"] == ["back", "kept"], "neither the switch nor the way to forget everything is here"
    assert health["heard"] == [], "the app is asked nothing for a look at a list"


def test_a_tap_on_a_thing_shows_it_whole_with_the_control_that_forgets_it_and_forgets_nothing(seen):
    alone, back = seen["a thing alone"], seen["back in health"]
    assert (alone["thing"], alone["head"], alone["whole"]) == (str(NUTS), "Health and food", SAID[NUTS])
    assert alone["told on"] == "Told on 14 December 2026"
    assert alone["what comes of it"] == "Aura no longer keeps to it, and does not keep it again"
    assert alone["glass"] == ["back", "forget", "whole"] and alone["heard"] == []
    assert (back["thing"], back["folder"], back["heard"]) == ("", "health", []) and len(back["rows"]) == 3


def test_forget_this_asks_the_app_and_the_row_is_dimmed_and_takes_no_tap_until_it_answers(seen):
    asked, meanwhile = seen["asked to forget"], seen["tapped meanwhile"]
    assert asked["heard"] == [["told.forget", PORK]]
    assert (asked["thing"], asked["folder"], asked["standing"]) == ("", "health", "Forgetting 1 thing")
    assert [row[2] for row in asked["rows"]] == [1.0, 0.4, 1.0]
    assert (meanwhile["thing"], meanwhile["heard"]) == ("", [])


def test_when_the_app_says_what_is_kept_the_thing_is_gone_from_the_list(seen):
    forgotten = seen["forgotten"]
    assert forgotten["rows"] == [[SAID[TABLETS], "15 December 2026", 1.0], [SAID[NUTS], "14 December 2026", 1.0]]
    assert (forgotten["standing"], forgotten["ink"], forgotten["told"]) == ("2 things", DIM, 11)
    assert ["told.forget", {"id": PORK}] in forgotten["asked"]


def test_back_from_a_section_lists_the_sections_again_from_the_top(seen):
    after = seen["the sections after"]
    assert (after["folder"], after["head"], after["listed"]) == ("", "Memory", 5)
    assert after["rows"][0] == ["About me", "3 things", 1.0]


def test_the_switch_moves_under_the_finger_and_asks_the_app(seen):
    tapped, off, on = seen["switch tapped"], seen["switched off"], seen["switched on"]
    assert tapped["heard"] == [["told.keep", False]] and tapped["switch"] is False, "before the app has said so"
    assert (off["keeping"], off["switch"], off["standing"]) == (False, False, "Nothing new is kept, and this is still used")
    assert off["listed"] == 5 and off["told"] == 11, "what is kept is still there"
    assert (on["keeping"], on["switch"], on["heard"]) == (True, True, [["told.keep", True]])


def test_forget_everything_asks_first_on_a_page_that_says_what_goes(seen):
    asked, not_after_all = seen["asked about everything"], seen["not after all"]
    assert (asked["everything"], asked["head"], asked["heard"]) == (True, "Forget everything", [])
    assert asked["what is lost"] == "All 11 things you have told Aura about yourself."
    assert asked["what stays"].startswith("It cannot be undone.")
    assert asked["glass"] == ["back", "hold"], "one control, which is held"
    assert (not_after_all["everything"], not_after_all["told"], not_after_all["heard"]) == (False, 11, [])
    assert not_after_all["glass"] == ["all", "back", "keep", "kept"]


def test_let_go_of_before_its_end_the_control_forgets_nothing(seen):
    a_second, let_go = seen["held a second"], seen["let go of"]
    assert 0.2 < a_second["filled"] < 0.5 and a_second["heard"] == []
    assert (let_go["everything"], let_go["filled"], let_go["heard"], let_go["told"]) == (True, 0, [], 11)


def test_held_to_its_end_everything_is_forgotten_and_the_page_says_that_nothing_is_kept(seen):
    held, nothing = seen["held to its end"], seen["nothing kept"]
    assert held["heard"] == [["told.forget_all"]] and held["everything"] is False
    assert (held["standing"], {row[2] for row in held["rows"]}) == ("Forgetting everything", {0.4})
    assert (nothing["page"], nothing["told"], nothing["rows"]) == ("memory", 0, [])
    assert nothing["nothing"].startswith("Tell Aura something about yourself") and nothing["glass"] == ["back", "keep"]
    assert nothing["asked"].count(["told.forget_all", {}]) == 1


def test_back_goes_to_the_settings_whose_row_says_nothing_yet_and_then_to_the_face(seen):
    assert seen["the settings after"]["settings"]["memory"][2] == "Nothing yet"
    assert seen["on the face"]["page"] == ""


@pytest.fixture(scope="module")
def without(tmp_path_factory) -> dict:
    """An app that has no such part, as the board's is until Aura Latency/quality's is there."""
    return run(tmp_path_factory.mktemp("without"), stand_in=False, steps=STARTED + [
        ["tap", "settings"], ["wait", 700], ["look", "settings"]])


def test_with_an_app_that_says_nothing_of_it_the_settings_are_as_they_were(without):
    settings = without["settings"]
    assert settings["remembers"] is False and settings["glass"] == ["back", "general", "power", "security", "wifi"]
    rows = settings["settings"]
    assert [rows[name][0] for name in rows] == [0, 110, 220, 330] and {rows[name][1] for name in rows} == {100}
    assert ["told.look"] in settings["heard"], "asked, and nobody answered"


@pytest.fixture(scope="module")
def deaf(tmp_path_factory) -> dict:
    """An app that says what is kept and does not forget."""
    return run(tmp_path_factory.mktemp("deaf"), stand_in={"deaf": True}, steps=STARTED + [
        ["tap", "settings"], ["wait", 700], ["tap", "memory"], ["wait", 800],
        ["bring", "health"], ["wait", 300], ["tap", ROW + "health"], ["wait", 500],
        ["tap", ROW + str(PORK)], ["wait", 400], ["tap", "forget"], ["wait", 5000], ["look", "waiting"],
        ["wait", 1600], ["look", "not forgotten"]])


def test_a_thing_the_app_does_not_forget_is_said_so_in_the_ink_of_what_went_wrong(deaf):
    waiting, not_forgotten = deaf["waiting"], deaf["not forgotten"]
    assert waiting["standing"] == "Forgetting 1 thing" and [row[2] for row in waiting["rows"]] == [1.0, 0.4, 1.0]
    assert (not_forgotten["standing"], not_forgotten["ink"]) == ("Not forgotten", WARM)
    assert [row[2] for row in not_forgotten["rows"]] == [1.0, 1.0, 1.0] and not_forgotten["told"] == 12


# --- With the app's own part in the stand-in's place -------------------------------------

@pytest.fixture(scope="module")
def with_the_app(tmp_path_factory) -> dict:
    """The page, and aura/llm/kept.py on the bus with the store on a folder of this run's own: the twelve
    made-up things kept under the same numbers. It answers as soon as it has read its files."""
    if not WITH_THE_APP.exists():
        pytest.skip("the app's part wants numpy beside Qt: tools/simulate/setup.sh has not been run here")
    return run(tmp_path_factory.mktemp("app"), stand_in={"app": True}, python=WITH_THE_APP, steps=STARTED + [
        ["tap", "settings"], ["wait", 700], ["look", "settings"],
        ["tap", "memory"], ["wait", 800], ["look", "the sections"],
        ["bring", "health"], ["wait", 300], ["tap", ROW + "health"], ["wait", 500], ["look", "health"],
        ["tap", ROW + str(PORK)], ["wait", 400], ["look", "a thing alone"], ["tap", "forget"], ["wait", 900], ["look", "forgotten"],
        ["tap", "back"], ["wait", 400],
        ["tap", "keep"], ["wait", 900], ["look", "switched off"],
        ["tap", "keep"], ["wait", 900], ["look", "switched on"],
        ["tap", "all"], ["wait", 500], ["look", "asked about everything"],
        ["press", "hold"], ["wait", 3300], ["release"], ["wait", 1000], ["look", "nothing kept"],
        ["tap", "back"], ["wait", 800], ["look", "the settings after"],
    ])


def test_with_the_apps_part_the_settings_have_the_row_and_the_page_lists_what_the_store_has(with_the_app):
    settings, sections, health = with_the_app["settings"], with_the_app["the sections"], with_the_app["health"]
    assert settings["settings"]["memory"][2] == "12 things" and len(settings["files"]["said"]) == 12
    assert sections["rows"][:3] == [["About me", "3 things", 1.0], ["People and animals", "4 things", 1.0],
                                    ["Home and things", "1 thing", 1.0]]
    assert (sections["listed"], sections["switch"]) == (5, True)
    assert health["rows"] == [[SAID[TABLETS], "15 December 2026", 1.0], [SAID[PORK], "15 December 2026", 1.0],
                              [SAID[NUTS], "14 December 2026", 1.0]]


def test_with_the_apps_part_a_thing_forgotten_at_the_page_is_gone_from_the_stores_file(with_the_app):
    alone, forgotten = with_the_app["a thing alone"], with_the_app["forgotten"]
    assert (alone["whole"], alone["told on"]) == (SAID[PORK], "Told on 15 December 2026")
    assert SAID[PORK] in alone["files"]["said"] and alone["files"]["noted as forgotten"] == 0
    assert forgotten["heard"] == [["told.forget", PORK]]
    assert [row[0] for row in forgotten["rows"]] == [SAID[TABLETS], SAID[NUTS]] and {row[2] for row in forgotten["rows"]} == {1.0}
    assert (forgotten["told"], forgotten["standing"], forgotten["ink"]) == (11, "2 things", DIM)
    assert SAID[PORK] not in forgotten["files"]["said"] and len(forgotten["files"]["said"]) == 11
    assert forgotten["files"]["noted as forgotten"] == 1, "so that it is not kept again"


def test_with_the_apps_part_the_switch_is_the_setting_in_the_settings_file(with_the_app):
    off, on = with_the_app["switched off"], with_the_app["switched on"]
    assert (off["keeping"], off["switch"], off["standing"]) == (False, False, "Nothing new is kept, and this is still used")
    assert off["files"]["setting"] is False and len(off["files"]["said"]) == 11, "what is kept stays"
    assert (on["keeping"], on["switch"], on["files"]["setting"]) == (True, True, True)


def test_with_the_apps_part_everything_held_to_its_end_empties_the_stores_folder(with_the_app):
    asked, nothing, after = with_the_app["asked about everything"], with_the_app["nothing kept"], with_the_app["the settings after"]
    assert asked["what is lost"] == "All 11 things you have told Aura about yourself." and len(asked["files"]["said"]) == 11
    assert nothing["heard"] == [["told.forget_all"]]
    assert (nothing["page"], nothing["told"], nothing["rows"], nothing["glass"]) == ("memory", 0, [], ["back", "keep"])
    assert nothing["files"]["said"] == [] and nothing["files"]["noted as forgotten"] == 0, "the note of what he had her forget is his words too"
    assert nothing["files"]["setting"] is True, "the setting is as it was"
    assert after["settings"]["memory"][2] == "Nothing yet"
