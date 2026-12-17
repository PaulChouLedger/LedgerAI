"""Several documents are chosen on the puck's files page and removed at one confirmation (FilesPage.qml,
face.py, screen.py).

The user, 14 December, with 23 documents on the Orin NX, 20 of them receipts whose names differ in a number:
"we need an easier way to delete multiple files on both puck and dashboard. add a select multiple and detele
feature". On the puck it was three taps for each. And on 15 December, with that on the board: "I still cant
delete multiple files at once on puck. no select feature yet". The only way in was the bin at a row's end,
which he did not take for one; since then the list has "Select" under it, in a word.

The screen runs here as in the app, as test_screen.py runs it: in a process of its own with the environment
tools/ui/setup.sh makes, on Qt's "offscreen" platform, and is tapped where its controls are. The other end
of the bus is the app's own (aura/device/upload.py's `tell_the_screen`), with a folder of files as the
device's documents: a document is removed when its file is gone. Skipped where that environment is not there.

Limit: a mouse, not a finger. The function that deletes a file is the app's behind a stand-in that takes
0.8 s over each (on the Mac a file is gone before the page can be looked at) and refuses one, with the words
the app's own has for a file the disk will not let go; what the app then says and does is its own.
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
from pathlib import Path
sys.path.insert(0, sys.argv[1])                 # the app's folder, as aura.py has it
from PySide6.QtCore import QPointF, QTimer, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest
from core.bus import bus
from device import upload
from device.pairing import Pairing
from screen.screen import Screen

folder = Path(sys.argv[3])
input_dir = folder / "input"
input_dir.mkdir()
NAMES = json.loads(sys.argv[4])
for name in NAMES:
    (input_dir / name).write_text("a document")

app = QGuiApplication([])
app.setQuitOnLastWindowClosed(False)
upload.own_address = lambda: "192.168.1.20"
# The disk takes its time over each, and will not let one of them go: what the app's own function says of
# such a file.
deletes = upload.remove_document
def remove_document(where, name):
    time.sleep(0.8)
    return "it could not be deleted (Operation not permitted)" if name == "stuck.pdf" else deletes(where, name)
upload.remove_document = remove_document
upload.tell_the_screen(lambda: [{"name": name, "passages": 3} for name in NAMES if (input_dir / name).is_file()],
                       Pairing(folder / "upload_sessions.json"), input_dir)

class Light:                                    # in the place of the panel's light, which is not there here
    lit = True
    def put(self, lit): pass
    def close(self): pass

shown = Screen(side=540, setup=False, backlight=Light())
face = shown.view.rootObject()
heard, result = [], {}
bus.on("files.remove", lambda name="", **_: heard.append(name))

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

def words(name):
    there = [item for item in on_the_face() if item.objectName() == name]
    return there[0].property("text") if there else None

def tap(name, right=0.5):
    """A tap on the thing of that name, in its middle, or so far along it."""
    item = the(name)
    QTest.mouseClick(shown.view, Qt.LeftButton, Qt.NoModifier,
                     item.mapToScene(QPointF(item.property("width") * right, item.property("height") / 2)).toPoint())

def look(name):
    listed = [item for item in on_the_face() if item.objectName().startswith("document ")]
    result[name] = {
        "page": face.property("page"), "picking": face.property("picking"), "many": face.property("many"),
        "picked": list(face.property("picked").toVariant() if hasattr(face.property("picked"), "toVariant") else face.property("picked")),
        "removing": face.property("removing"),
        "over the list": words("connected"), "asks": words("how many"), "its name": words("its name"),
        "rows": [[row.objectName()[len("document "):], row.property("state"), row.property("says")]
                 for row in sorted(listed, key=lambda row: row.property("y"))],
        "chosen": len(named("chosen")), "not chosen": len(named("not chosen")), "bins": len(named("choose ")),
        "controls": sorted(set(named("")) & {"back", "connect", "discard", "all", "forget", "remove", "confirm", "select"}),
        "the bin control is lit": the("discard").property("lit") if named("discard") else None,
        "heard": list(heard), "in the folder": sorted(path.name for path in input_dir.iterdir())}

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
NAMES = ["receipt_0412.pdf", "receipt_0413.pdf", "receipt_0414.pdf", "stuck.pdf", "receipt_0415.pdf", "car_insurance.pdf"]
OF_THE_ROW = "document "
GONE_WITHIN_MS = 2500                   # the app is asked every two seconds while the page is shown
KEPT_AFTER_MS = 7000                    # still listed six seconds after it was asked for (FILES_GO_WITHIN_S)


@pytest.fixture(scope="module")
def seen(tmp_path_factory) -> dict:
    steps = [["boot.complete"], ["wait", 600],
             ["tap", "files"], ["wait", 800], ["tap", "list"], ["wait", 800], ["look", "the list"],
             # A tap on a row, as ever: that document alone. And back.
             ["tap", OF_THE_ROW + "receipt_0413.pdf", 0.3], ["look", "a row tapped"], ["tap", "back"],
             # The bin at the end of a row.
             ["tap", "choose receipt_0413.pdf"], ["look", "a bin tapped"],
             ["tap", OF_THE_ROW + "receipt_0412.pdf", 0.3], ["look", "another row tapped"],
             ["tap", OF_THE_ROW + "receipt_0412.pdf", 0.95], ["look", "tapped again where its bin was"],
             ["tap", "all"], ["look", "all chosen"],
             ["tap", "all"], ["look", "none chosen"], ["tap", "discard"], ["look", "the bin control with none chosen"],
             ["tap", "all"], ["tap", OF_THE_ROW + "stuck.pdf", 0.3], ["tap", "discard"], ["wait", 400], ["look", "asked"],
             ["tap", "back"], ["look", "back from the question"],
             ["tap", "discard"], ["wait", 400], ["tap", "confirm"], ["look", "as they are removed"],
             ["wait", GONE_WITHIN_MS], ["look", "removed"],
             # The one the disk will not let go, with the last of the others.
             ["tap", "choose stuck.pdf"], ["tap", "discard"], ["wait", 400], ["look", "one chosen and asked about"],
             ["tap", "remove"], ["wait", GONE_WITHIN_MS], ["look", "while it should be going"],
             ["wait", KEPT_AFTER_MS - GONE_WITHIN_MS], ["look", "it could not be removed"],
             ["tap", "back"], ["look", "the page left"]]
    done = subprocess.run([str(PYTHON), "-B", "-c", RUN, str(REPO / "aura"), json.dumps(steps),
                           str(tmp_path_factory.mktemp("documents")), json.dumps(NAMES)],
                          capture_output=True, text=True, timeout=180, env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout.splitlines()[-1])


def test_the_list_is_as_ever_with_a_bin_at_the_end_of_each_row(seen):
    listed = seen["the list"]
    assert listed["page"] == "files" and not listed["picking"] and listed["picked"] == []
    assert listed["bins"] == len(listed["rows"]) >= 4 and listed["chosen"] + listed["not chosen"] == 0
    assert listed["controls"] == ["back", "connect", "select"], "of the choosing, the control that begins it and no more"
    assert listed["in the folder"] == sorted(NAMES)


def test_a_tap_on_a_row_still_shows_that_document_alone(seen):
    """The lead's task: "how rows are chosen with a finger without losing the tap that opens one document"."""
    alone = seen["a row tapped"]
    assert alone["removing"] == alone["its name"] == "receipt_0413.pdf" and not alone["picking"]
    assert alone["controls"] == ["back", "remove"] and alone["heard"] == []


def test_a_tap_on_the_bin_of_a_row_chooses_that_document_and_the_page_is_one_for_choosing(seen):
    chosen = seen["a bin tapped"]
    assert chosen["picking"] and chosen["picked"] == ["receipt_0413.pdf"] and chosen["removing"] == ""
    assert chosen["over the list"] == "1 of 6 selected"
    assert chosen["chosen"] == 1 and chosen["not chosen"] == len(chosen["rows"]) - 1, "a circle on each row, one filled"
    assert chosen["bins"] == 0, "the bins have gone: the whole row chooses now"
    assert chosen["controls"] == ["all", "back", "discard"], "and no phone is let in from here"
    assert chosen["the bin control is lit"] is True
    assert chosen["heard"] == [] and len(chosen["in the folder"]) == 6


def test_then_a_tap_anywhere_on_a_row_chooses_it_or_lets_it_go(seen):
    assert seen["another row tapped"]["picked"] == ["receipt_0412.pdf", "receipt_0413.pdf"]
    assert seen["another row tapped"]["over the list"] == "2 of 6 selected" and seen["another row tapped"]["removing"] == ""
    assert seen["tapped again where its bin was"]["picked"] == ["receipt_0413.pdf"], "at the row's end too"


def test_all_are_chosen_at_one_tap_and_none_at_the_next(seen):
    assert seen["all chosen"]["picked"] == NAMES and seen["all chosen"]["over the list"] == "6 of 6 selected"
    none = seen["none chosen"]
    assert none["picked"] == [] and none["picking"] and none["over the list"] == "Tap the ones to remove"
    assert none["the bin control is lit"] is False
    after = seen["the bin control with none chosen"]
    assert not after["many"] and after["removing"] == "" and after["heard"] == [], "a tap on it does nothing"


def test_the_bin_control_asks_first_and_says_how_many(seen):
    """ "Nothing is removed by one tap, as now." """
    asked = seen["asked"]
    assert asked["many"] and asked["asks"] == "Remove 5 documents?"
    assert asked["controls"] == ["back", "confirm"] and asked["rows"] == [], "the list is not on the page"
    assert asked["heard"] == [] and len(asked["in the folder"]) == 6


def test_back_from_the_question_leaves_them_all_and_still_chosen(seen):
    back = seen["back from the question"]
    assert not back["many"] and back["picking"] and len(back["picked"]) == 5 and "stuck.pdf" not in back["picked"]
    assert back["heard"] == [] and len(back["in the folder"]) == 6


def test_confirmed_the_app_is_asked_for_each_one_and_their_rows_say_that_they_are_going(seen):
    at_once = seen["as they are removed"]
    assert at_once["heard"] == [name for name in NAMES if name != "stuck.pdf"], "one `files.remove` each, in the list's order"
    assert not at_once["picking"] and at_once["picked"] == [] and at_once["controls"] == ["back", "connect", "select"]
    assert at_once["over the list"] == "Removing 5 documents"
    going = [row for row in at_once["rows"] if row[1] == "going"]
    assert going and all(row[2] == "Being removed" for row in going)
    assert ["stuck.pdf", "ready", "Ready to be asked about"] in at_once["rows"]


def test_they_are_gone_from_the_device_and_the_page_says_how_many(seen):
    removed = seen["removed"]
    assert removed["in the folder"] == ["stuck.pdf"]
    assert removed["rows"] == [["stuck.pdf", "ready", "Ready to be asked about"]]
    assert removed["over the list"] == "5 documents removed"
    assert len(removed["heard"]) == 5, "once each"


def test_one_chosen_is_asked_about_by_its_name(seen):
    one = seen["one chosen and asked about"]
    assert one["removing"] == one["its name"] == "stuck.pdf" and not one["many"] and one["controls"] == ["back", "remove"]


def test_a_document_that_could_not_be_removed_stays_and_the_page_says_which(seen):
    """The lead's task: "when one could not be removed (the others still go; it is said which)". The app says
    why in its log and nothing to the screen, which knows it by the document still being listed."""
    meanwhile, kept = seen["while it should be going"], seen["it could not be removed"]
    assert meanwhile["over the list"] == "Removing 1 document" and meanwhile["rows"] == [["stuck.pdf", "going", "Being removed"]]
    assert kept["rows"] == [["stuck.pdf", "kept", "Could not be removed"]]
    assert kept["over the list"] == "0 removed, 1 could not be"
    assert kept["heard"].count("stuck.pdf") == 1, "it is asked for once, and not again by itself"
    assert kept["in the folder"] == ["stuck.pdf"] and kept["bins"] == 1, "and it can be chosen again"


def test_the_way_back_from_the_list_is_to_the_face(seen):
    assert seen["the page left"]["page"] == ""


# ----------------------------------------------------------------- from "Select", under the list
@pytest.fixture(scope="module")
def selected(tmp_path_factory) -> dict:
    steps = [["boot.complete"], ["wait", 600],
             ["tap", "files"], ["wait", 800], ["tap", "list"], ["wait", 800],
             ["tap", "select"], ["look", "select tapped"],
             ["tap", OF_THE_ROW + "receipt_0413.pdf", 0.3], ["tap", OF_THE_ROW + "receipt_0412.pdf", 0.95], ["look", "two chosen"],
             ["tap", "discard"], ["wait", 400], ["look", "asked"],
             ["tap", "back"], ["look", "not removed after all"],
             ["tap", "back"], ["look", "back at the list"],
             ["tap", "select"], ["tap", OF_THE_ROW + "receipt_0414.pdf", 0.5], ["tap", OF_THE_ROW + "receipt_0412.pdf", 0.5],
             ["tap", "discard"], ["wait", 400], ["tap", "confirm"], ["look", "as they are removed"],
             ["wait", GONE_WITHIN_MS], ["look", "removed"],
             # With one document left it is still there; with none it is not. (One chosen is shown alone.)
             ["tap", "select"], ["tap", "all"], ["tap", "discard"], ["wait", 400], ["tap", "remove"],
             ["wait", GONE_WITHIN_MS], ["look", "none left"]]
    names = ["receipt_0412.pdf", "receipt_0413.pdf", "receipt_0414.pdf"]
    done = subprocess.run([str(PYTHON), "-B", "-c", RUN, str(REPO / "aura"), json.dumps(steps),
                           str(tmp_path_factory.mktemp("selected")), json.dumps(names)],
                          capture_output=True, text=True, timeout=180, env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout.splitlines()[-1])


def test_select_under_the_list_makes_the_page_one_for_choosing_with_none_chosen(selected):
    """The lead's task: "a control that starts picking ... not only the bin on the row"."""
    begun = selected["select tapped"]
    assert begun["picking"] and begun["picked"] == [] and begun["removing"] == ""
    assert begun["over the list"] == "Tap the ones to remove"
    assert begun["chosen"] == 0 and begun["not chosen"] == len(begun["rows"]) == 3, "a circle on each row, none filled"
    assert begun["bins"] == 0 and begun["controls"] == ["all", "back", "discard"], "\"Select\" has given way to \"Select all\""
    assert begun["the bin control is lit"] is False
    assert begun["heard"] == [] and len(begun["in the folder"]) == 3


def test_then_two_are_chosen_by_a_tap_on_their_rows(selected):
    two = selected["two chosen"]
    assert two["picked"] == ["receipt_0412.pdf", "receipt_0413.pdf"] and two["over the list"] == "2 of 3 selected"
    assert two["chosen"] == 2 and two["the bin control is lit"] is True and two["removing"] == ""


def test_asked_how_many_and_the_way_back_removes_nothing(selected):
    asked, back, again = selected["asked"], selected["not removed after all"], selected["back at the list"]
    assert asked["many"] and asked["asks"] == "Remove 2 documents?" and asked["controls"] == ["back", "confirm"]
    assert back["picking"] and not back["many"] and len(back["picked"]) == 2, "to the choosing, with the same two"
    assert not again["picking"] and again["picked"] == [] and again["controls"] == ["back", "connect", "select"]
    assert again["heard"] == [] and len(again["in the folder"]) == 3, "and from there to the list, with all of them"


def test_chosen_again_and_confirmed_they_go(selected):
    going, gone = selected["as they are removed"], selected["removed"]
    assert going["heard"] == ["receipt_0412.pdf", "receipt_0414.pdf"] and going["over the list"] == "Removing 2 documents"
    assert gone["in the folder"] == ["receipt_0413.pdf"] and gone["over the list"] == "2 documents removed"
    assert gone["controls"] == ["back", "connect", "select"], "one is left, and can be chosen"


def test_with_no_document_left_there_is_no_select(selected):
    none = selected["none left"]
    assert none["rows"] == [] and none["in the folder"] == [] and none["over the list"] == "1 document removed"
    assert none["controls"] == ["back", "connect"], "there is nothing to choose"
