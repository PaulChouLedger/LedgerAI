"""A small light on the face's files control, and a line on the files page, when a summary report of the
documents is ready (Face.qml, FilesPage.qml, AuraKit/GlassButton.qml, face.py).

The user, 19 December, of the summary Aura writes of his documents overnight: she says that it is ready,
"and the page and the face show it". It is read on the upload page, on a phone or a computer; the files
page is where those are let in, so the light is on the control that opens it and the page says what the
light is for. Both go when the summary has been opened ("digest.seen") or removed unread.

The screen runs here as in the app, as test_screen.py runs it: in a process of its own with the environment
tools/ui/setup.sh makes, on Qt's "offscreen" platform, drawn by this machine's GPU. The app's part is what
the steps say in its place: nothing writes a summary yet. Skipped where that environment is not there.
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

def on_the_face(item):
    while item is not None:
        if not item.property("visible") or item.property("opacity") < 0.5:
            return False
        item = item.parentItem()
    return True

def words(name):
    """What the page's item of that name says, when it is seen: its words, and whether they are in the warm light."""
    for item in face.findChildren(QObject, name):
        if item.property("text") is not None and on_the_face(item):
            colour = item.property("color")
            return [item.property("text"), [colour.red(), colour.green(), colour.blue()],
                    round(item.property("width")), item.property("lineCount")]
    return None

def look(name):
    control = face.findChild(QObject, "files")
    mark = control.findChild(QObject, "mark")
    settings = face.findChild(QObject, "settings")
    shown.picture(sys.argv[3])
    picture = QImage(sys.argv[3])
    # Where the light is: on the control's upper right, its own width inside the edge.
    at = control.mapToItem(face, QPointF(mark.property("x") + mark.property("width") / 2,
                                         mark.property("y") + mark.property("height") / 2))
    colour = picture.pixelColor(round(at.x()), round(at.y()))
    row = control.parentItem()
    seen[name] = {"mark": control.property("mark"), "light": mark.property("visible"),
                  "the settings' light": settings.property("mark"),
                  "the controls are seen": bool(row.property("visible")) and row.property("opacity") > 0.99,
                  "colour": [colour.red(), colour.green(), colour.blue()],
                  "mode": face.property("mode"), "page": face.property("page"), "view": face.property("files"),
                  "way": face.property("way"),
                  "says": words("summary"), "over the documents": words("connected")}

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
        at = about[0]
        if isinstance(at, str):                 # a thing on the page, by its name
            item = next(item for item in face.findChildren(QObject, at) if on_the_face(item))
            at = item.mapToItem(face, QPointF(item.property("width") / 2, item.property("height") / 2))
            at = [at.x(), at.y()]
        QTest.mouseClick(shown.view, Qt.LeftButton, Qt.NoModifier, (QPointF(*at) / 2).toPoint())
    else:
        bus.emit(what, **(about[0] if about else {}))
    QTimer.singleShot(wait, lambda: step(steps[1:]))

QTimer.singleShot(0, lambda: step(json.loads(sys.argv[2])))
app.exec()
'''
THE_FILES_CONTROL = [292, 830]
WARM = lambda colour: colour[0] > 200 and 120 < colour[1] < 200 and colour[2] < 130      # noqa: E731  Look.light, #f2a25c
LOCKED = {"locked": True, "by": "voice", "passcode": True, "voice": True, "text": "", "refused": False}
ITS_NAME = "2026-12-20_0114"
# What the app says of the files page, as device/upload.py says it: the address, and nothing let in. The QR
# code is a toy and the digits are made up.
LISTED = {"link": "https://192.168.1.20:8080", "name": "", "qr": ["10101", "01010", "10101", "01010", "10101"], "code": "418205",
          "let_in": "", "paired": 0, "documents": []}
NO_NETWORK = {**LISTED, "link": "", "qr": [], "code": ""}


@pytest.fixture(scope="module")
def seen(tmp_path_factory) -> dict:
    steps = [["boot.complete"], ["wait", 800], ["look", "at rest"],
             ["digest.ready", {"id": ITS_NAME}], ["look", "ready"],
             ["tap", THE_FILES_CONTROL], ["files.listed", LISTED], ["wait", 600], ["look", "the files page"],
             ["tap", "phone"], ["wait", 400], ["look", "the way a phone is let in"],
             ["files.listed", {**LISTED, "let_in": "phone", "paired": 1}], ["look", "a phone was just let in"],
             ["tap", "connect"], ["files.listed", {**LISTED, "paired": 1}], ["wait", 400],
             ["tap", "list"], ["wait", 400], ["look", "the documents"],
             ["digest.seen", {"id": ITS_NAME}], ["look", "opened, on the documents"],
             ["tap", "connect"], ["wait", 400], ["look", "opened, on the files page"],
             ["digest.ready", {"id": ITS_NAME}], ["files.listed", NO_NETWORK], ["look", "ready, on no network"],
             ["files.listed", LISTED],
             ["tap", "back"], ["wait", 800], ["look", "ready again"],
             ["digest.remove", {"id": "2026-12-12_0103"}], ["look", "another was removed"],
             ["sleep.begin"], ["wait", 1600], ["look", "asleep"],
             ["sleep.wake"], ["wait", 800], ["look", "woken"],
             ["lock.state", LOCKED], ["wait", 1600],
             ["lock.state", {**LOCKED, "asked": True}], ["wait", 800], ["look", "at the lock"],
             ["lock.state", {**LOCKED, "locked": False}], ["wait", 2400], ["look", "opened again"],
             ["digest.remove", {"id": ITS_NAME}], ["look", "removed unread"]]
    done = subprocess.run([str(PYTHON), "-B", "-c", RUN, str(REPO / "aura"), json.dumps(steps),
                           str(tmp_path_factory.mktemp("summary") / "face.png")],
                          capture_output=True, text=True, timeout=120, env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout.splitlines()[-1])


def test_at_rest_the_files_control_has_no_light(seen):
    assert (seen["at rest"]["mark"], seen["at rest"]["light"]) == (False, False)
    assert not WARM(seen["at rest"]["colour"])


def test_a_summary_that_is_ready_puts_a_small_light_on_the_files_control(seen):
    ready = seen["ready"]
    assert (ready["mark"], ready["light"]) == (True, True)
    assert WARM(ready["colour"]), "drawn, in the one warm light, where the control says it is"
    assert ready["the controls are seen"] and (ready["page"], ready["mode"]) == ("", "rest"), "it opens nothing"
    assert ready["the settings' light"] is False, "that one is the update's"


def test_the_files_page_says_what_the_light_is_for_where_it_asks_how_files_are_sent(seen):
    """The summary is read where documents are sent from, and this is where a phone or a computer is let in."""
    page = seen["the files page"]
    assert (page["page"], page["view"], page["way"]) == ("files", "connect", "")
    words, colour, wide, lines = page["says"]
    assert words == "A summary report is ready to read on your phone or computer"
    assert WARM(colour) and lines == 2 and wide <= 560, "two lines, between the two ways and the controls"
    assert not page["the controls are seen"]


def test_it_is_not_said_beside_the_code_a_phone_is_let_in_with(seen):
    """That page is read by a camera, and has room for the code and the slide alone."""
    assert seen["the way a phone is let in"]["way"] == "phone"
    assert seen["the way a phone is let in"]["says"] is None


def test_over_the_documents_it_is_said_in_the_line_that_says_what_is_let_in(seen):
    """In place of "1 phone or computer can send documents", which is how it stands and not news."""
    assert seen["the documents"]["view"] == "documents"
    words, colour, _wide, lines = seen["the documents"]["over the documents"]
    assert (words, lines) == ("A summary report is ready to read", 1) and WARM(colour)


def test_a_phone_that_was_just_let_in_is_said_first(seen):
    """It answers what the user just did; the summary is said again when that has been."""
    assert seen["a phone was just let in"]["view"] == "documents", "the page goes to the documents, as they arrive from it"
    words, colour, _wide, _lines = seen["a phone was just let in"]["over the documents"]
    assert words == "A phone is connected" and not WARM(colour)


def test_opened_on_a_phone_or_a_computer_the_light_and_the_lines_are_gone(seen):
    opened = seen["opened, on the documents"]
    assert opened["mark"] is False
    assert opened["over the documents"][0] == "1 phone or computer can send documents" and not WARM(opened["over the documents"][1])
    assert seen["opened, on the files page"]["view"] == "connect" and seen["opened, on the files page"]["says"] is None


def test_on_no_network_the_page_does_not_send_him_to_a_phone(seen):
    """Nothing reaches her there: the page says to join a network, and that alone."""
    assert seen["ready, on no network"]["mark"] is True and seen["ready, on no network"]["says"] is None


def test_back_on_the_face_the_light_is_there_until_that_summary_is_opened_or_removed(seen):
    again = seen["ready again"]
    assert again["page"] == "" and (again["mark"], again["light"]) == (True, True) and WARM(again["colour"])
    assert seen["another was removed"]["mark"] is True, "an older one that was removed is not the one that is ready"
    assert (seen["removed unread"]["mark"], seen["removed unread"]["light"]) == (False, False)
    assert seen["removed unread"]["the controls are seen"] and not WARM(seen["removed unread"]["colour"])


def test_asleep_nothing_is_seen_of_it_and_woken_it_is_there_again(seen):
    assert seen["asleep"]["mode"] == "asleep" and not seen["asleep"]["the controls are seen"]
    assert not WARM(seen["asleep"]["colour"])
    assert seen["woken"]["mark"] is True and seen["woken"]["the controls are seen"] and WARM(seen["woken"]["colour"])


def test_the_locks_page_has_no_controls_and_so_nothing_of_a_summary(seen):
    """The user, 19 December: nothing of a summary is listed or shown while she is locked. Whoever is at the
    lock is not told that there is one; opened, the light is there again."""
    assert seen["at the lock"]["mode"] == "locked" and not seen["at the lock"]["the controls are seen"]
    assert not WARM(seen["at the lock"]["colour"]) and seen["at the lock"]["says"] is None
    assert seen["opened again"]["mark"] is True and seen["opened again"]["the controls are seen"]
