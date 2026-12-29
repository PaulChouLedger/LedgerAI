"""The puck's files page has the documents in the folders the upload page has (FilesPage.qml, face.py,
screen.py): the lead's task of 28 December, 11:45, "On the puck's files page: the same folders as the
dashboard, a folder opened, and the way back up. A document keeps the state the page already says of it.
Removing, and choosing several, stay as they are." The app has listed the folders since `8e6dd3ae`
(files.listed's "folders", empty ones too).

The screen runs here as in the app, as test_screen_documents_chosen.py runs it: in a process of its own with
the environment tools/ui/setup.sh makes, on Qt's "offscreen" platform, and is tapped where its controls are.
The other end of the bus is the app's own (aura/device/upload.py's `tell_the_screen`), with a folder of
folders as the device's documents. Skipped where that environment is not there. The names are made up.

Limit: a mouse, not a finger.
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
for name in json.loads(sys.argv[4]):
    (input_dir / name).parent.mkdir(parents=True, exist_ok=True)
    (input_dir / name).write_text("a document")
for name in json.loads(sys.argv[5]):
    (input_dir / name).mkdir(parents=True, exist_ok=True)

LATER = json.loads(sys.argv[6]) if len(sys.argv) > 6 else []    # left to be read through while she is asleep
asked_now = []
bus.on("reading.go_on", lambda **_: asked_now.append(True))

def listing():
    return [{"name": name, "passages": 3, **({"read_through": 0.3, "ready_in_s": None} if name in LATER and not asked_now else {})}
            for name in (path.relative_to(input_dir).as_posix() for path in sorted(input_dir.rglob("*")) if path.is_file())]

app = QGuiApplication([])
app.setQuitOnLastWindowClosed(False)
upload.own_address = lambda: "192.168.1.20"
upload.tell_the_screen(listing, Pairing(folder / "upload_sessions.json"), input_dir)

class Light:                                    # in the place of the panel's light, which is not there here
    lit = True
    def put(self, lit): pass
    def close(self): pass

shown = Screen(side=540, setup=False, backlight=Light())
face = shown.view.rootObject()
heard, result = [], {}
bus.on("files.remove", lambda name="", **_: heard.append(name))

def on_the_face(item=None):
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
    item = the(name)
    QTest.mouseClick(shown.view, Qt.LeftButton, Qt.NoModifier,
                     item.mapToScene(QPointF(item.property("width") * right, item.property("height") / 2)).toPoint())

def picked():
    value = face.property("picked")
    return list(value.toVariant() if hasattr(value, "toVariant") else value)

def look(name):
    listed = [item for item in on_the_face() if item.objectName().startswith(("document ", "folder "))]
    result[name] = {
        "page": face.property("page"), "within": face.property("within"), "picking": face.property("picking"),
        "picked": picked(), "removing": face.property("removing"),
        "over the list": words("connected"), "later": words("later says"), "later why": words("later why"),
        "put off": face.property("putOff"), "asked now": len(asked_now), "none": words("none"), "its name": words("its name"),
        "rows": [[row.objectName(), row.property("label"), row.property("state"), row.property("says")]
                 for row in sorted(listed, key=lambda row: row.property("y"))],
        "marks": len(named("mark")), "chosen": len(named("chosen")), "not chosen": len(named("not chosen")),
        "bins": named("choose "),
        "controls": sorted(set(named("")) & {"back", "connect", "discard", "all", "forget", "remove", "confirm", "select"}),
        "heard": list(heard),
        "in the folder": sorted(path.relative_to(input_dir).as_posix() for path in input_dir.rglob("*") if path.is_file())}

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
DOCUMENTS = ["Home/Bills/power.pdf", "Home/Bills/water.pdf", "Home/lease.pdf", "Work/plan.docx", "notes.txt"]
EMPTY = ["Home/Old"]
GONE_WITHIN_MS = 2500                   # the app is asked every two seconds while the page is shown


@pytest.fixture(scope="module")
def seen(tmp_path_factory) -> dict:
    steps = [["boot.complete"], ["wait", 600],
             ["tap", "files"], ["wait", 800], ["tap", "list"], ["wait", 800], ["look", "the top"],
             ["tap", "folder Home", 0.5], ["look", "a folder opened"],
             ["tap", "folder Home/Old", 0.5], ["look", "an empty one"], ["tap", "back"],
             ["tap", "folder Home/Bills", 0.95], ["look", "a folder in it, tapped at its end"],
             ["tap", "document Home/Bills/water.pdf", 0.3], ["look", "a document alone"], ["tap", "back"],
             ["look", "back from the document"],
             ["tap", "select"], ["tap", "all"], ["look", "all of the folder chosen"],
             ["tap", "back"], ["look", "the choosing left"],
             ["tap", "choose Home/Bills/water.pdf"], ["tap", "discard"], ["wait", 400], ["tap", "remove"],
             ["wait", GONE_WITHIN_MS], ["look", "one removed in the folder"],
             ["tap", "back"], ["look", "up one"],
             ["tap", "select"], ["tap", "folder Home/Bills", 0.5], ["look", "a folder tapped while choosing"],
             ["tap", "back"], ["tap", "back"], ["look", "up to the top"],
             ["tap", "back"], ["look", "the page left"]]
    done = subprocess.run([str(PYTHON), "-B", "-c", RUN, str(REPO / "aura"), json.dumps(steps),
                           str(tmp_path_factory.mktemp("folders")), json.dumps(DOCUMENTS), json.dumps(EMPTY)],
                          capture_output=True, text=True, timeout=180, env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout.splitlines()[-1])


def test_the_top_has_the_folders_first_saying_what_is_in_them_then_its_own_documents(seen):
    top = seen["the top"]
    assert top["page"] == "files" and top["within"] == ""
    assert top["rows"] == [["folder Home", "Home", "folder", "2 folders and 3 documents"],
                           ["folder Work", "Work", "folder", "1 document"],
                           ["document notes.txt", "notes.txt", "ready", "Ready to be asked about"]]
    assert top["bins"] == ["choose notes.txt"], "a folder has no bin: it is not removed here"
    assert top["marks"] == 3 and top["controls"] == ["back", "connect", "select"]


def test_a_tap_on_a_folder_opens_it_and_the_line_over_the_list_names_it(seen):
    opened = seen["a folder opened"]
    assert opened["within"] == "Home" and opened["over the list"] == "Home" and opened["removing"] == ""
    assert opened["rows"] == [["folder Home/Bills", "Bills", "folder", "2 documents"],
                              ["folder Home/Old", "Old", "folder", "Empty"],
                              ["document Home/lease.pdf", "lease.pdf", "ready", "Ready to be asked about"]]
    empty = seen["an empty one"]
    assert empty["within"] == "Home/Old" and empty["rows"] == [] and empty["none"] == "This folder is empty"
    assert empty["over the list"] == "Home / Old" and empty["controls"] == ["back", "connect"]


def test_a_folder_opens_at_a_tap_anywhere_on_its_row(seen):
    inner = seen["a folder in it, tapped at its end"]
    assert inner["within"] == "Home/Bills" and [row[0] for row in inner["rows"]] == [
        "document Home/Bills/power.pdf", "document Home/Bills/water.pdf"]


def test_a_document_in_a_folder_is_shown_alone_by_its_own_name(seen):
    alone = seen["a document alone"]
    assert alone["removing"] == "Home/Bills/water.pdf" and alone["its name"] == "water.pdf"
    assert alone["controls"] == ["back", "remove"]
    assert seen["back from the document"]["within"] == "Home/Bills" and seen["back from the document"]["removing"] == ""


def test_all_chooses_the_documents_of_the_open_folder(seen):
    chosen = seen["all of the folder chosen"]
    assert chosen["picked"] == ["Home/Bills/power.pdf", "Home/Bills/water.pdf"] and chosen["over the list"] == "2 of 2 selected"
    left = seen["the choosing left"]
    assert not left["picking"] and left["within"] == "Home/Bills", "the way back ends the choosing first"


def test_a_document_in_a_folder_is_removed_and_the_page_stays_in_the_folder(seen):
    removed = seen["one removed in the folder"]
    assert removed["heard"] == ["Home/Bills/water.pdf"] and "Home/Bills/water.pdf" not in removed["in the folder"]
    assert removed["within"] == "Home/Bills" and [row[0] for row in removed["rows"]] == ["document Home/Bills/power.pdf"]
    assert seen["up one"]["within"] == "Home" and seen["up one"]["rows"][0][3] == "1 document"


def test_a_folder_is_not_chosen_and_not_opened_while_documents_are_chosen(seen):
    choosing = seen["a folder tapped while choosing"]
    assert choosing["picking"] and choosing["picked"] == [] and choosing["within"] == "Home"
    assert choosing["not chosen"] == 1, "a circle on the document's row, and none on a folder's"


def test_the_way_back_goes_up_to_the_top_and_then_leaves_the_page(seen):
    top = seen["up to the top"]
    assert top["within"] == "" and top["page"] == "files" and not top["picking"]
    assert top["over the list"] != "Home"
    assert seen["the page left"]["page"] == ""


# ----------------------------------------------------------------- documents left until she is asleep
@pytest.fixture(scope="module")
def later(tmp_path_factory) -> dict:
    steps = [["boot.complete"], ["wait", 600],
             ["tap", "files"], ["wait", 800], ["tap", "list"], ["wait", 800], ["look", "left for later"],
             ["tap", "folder Home", 0.5], ["look", "in a folder"], ["tap", "back"],
             ["tap", "select"], ["look", "while choosing"], ["tap", "back"],
             ["tap", "later", 0.5], ["look", "tapped"],
             ["wait", 2500], ["look", "read"]]
    done = subprocess.run([str(PYTHON), "-B", "-c", RUN, str(REPO / "aura"), json.dumps(steps),
                           str(tmp_path_factory.mktemp("later")), json.dumps(DOCUMENTS), json.dumps([]),
                           json.dumps(["Home/lease.pdf", "notes.txt"])],
                          capture_output=True, text=True, timeout=180, env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout.splitlines()[-1])


def test_the_list_begins_with_a_row_that_reads_the_documents_left_for_later_now(later):
    first = later["left for later"]
    assert first["put off"] == 2 and first["later"] == "Read 2 documents now" and first["later why"] == "Left for when Aura sleeps"
    assert first["rows"][0][0] == "folder Home", "the folders and documents follow it as before"
    assert later["in a folder"]["later"] is None and later["while choosing"]["later"] is None, "at the top, and not while choosing"


def test_a_tap_on_it_asks_her_and_it_says_so_until_they_are_read(later):
    tapped = later["tapped"]
    assert tapped["asked now"] == 1 and tapped["later"] == "Aura was asked to read them"
    assert tapped["later why"] == "She answers nothing while she reads" and tapped["removing"] == ""
    read = later["read"]
    assert read["put off"] == 0 and read["later"] is None and read["asked now"] == 1
