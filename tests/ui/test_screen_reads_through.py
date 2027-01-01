"""The face and the files page while she reads documents through and answers nothing (Face.qml, FilesPage.qml,
face.py, screen.py).

The user, 16 and 17 December: "Aura should be suspended while ingestion takes place and user should be warned
aura cannot be used during that time with approximate time needed". The app's part is aura/llm/reads.py: it
says on the bus that she begins, how far she is after each part, and that she has ended, and takes
"reading.stop" for "the rest when she is asleep".

The screen runs here as in the app, as test_screen.py runs it: in a process of its own, on Qt's "offscreen"
platform, and is tapped where its controls are. Twice:

  - with the reader's events said by the test, as the reader says them (how far before that she begins), and
    a stand-in that says the end a moment after it is told to stop, from a thread of its own, or never;
  - **with the app's own reader on the bus**, over an index of made-up documents in a folder of the run's
    own, the app's own listing of them, and the app's own part that tells the screen of the documents
    (aura/device/upload.py). Only the model is stood in for: it writes a line after a moment and gives way
    when it is asked to. That wants numpy beside Qt, which the simulation's environment has; skipped where
    tools/simulate/setup.sh has not been run.

Limit: a mouse, not a finger; no model, so the times she says are what the reader works out for a board and
what this machine's stand-in then takes. tests/aura/test_screen_reading_through.py has every rule of it
without Qt.
"""
import json
import os
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
PYTHON = REPO / ".venv-ui" / "bin" / "python"
WITH_THE_APP = REPO / ".venv-sim" / "bin" / "python"        # an environment with Qt and what the app's part wants

pytestmark = pytest.mark.skipif(not PYTHON.exists(), reason="tools/ui/setup.sh has not been run here")

RUN = r'''
import json, os, sys, threading, time, traceback
from pathlib import Path
sys.path.insert(0, sys.argv[1])                 # the app's folder, as aura.py has it
from PySide6.QtCore import QObject, QPointF, QTimer, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest
from core.bus import bus
from device import upload
from device.pairing import Pairing
from screen.screen import Screen

folder, how = Path(sys.argv[3]), json.loads(sys.argv[4])
input_dir = folder / "input"
input_dir.mkdir()
app = QGuiApplication([])
app.setQuitOnLastWindowClosed(False)
upload.own_address = lambda: "192.168.1.20"
listed = []                                     # what the stand-in's listing has: a step says
reader = None

if how.get("app"):
    # The app's own reader, over made-up documents as the ingest keeps them (aura/ingest/); the model
    # alone is stood in for.
    import numpy
    from ingest import store
    from ingest.records import READY, Cut
    from llm import reads
    from llm.library import listing
    kept = store.Store(folder)
    for name, count in how["app"]:
        file = input_dir / name
        file.write_text("a document " * count)
        document = store.documents.add(kept, name, name, file.stat().st_size, file.stat().st_mtime_ns)
        store.passages.put(kept, document.id, [
            Cut(f"Chapter {number // 6 + 1}", (f"Bay {number} of the pump is looked at in May. " * 40)[:899].strip())
            for number in range(count)])
        store.passages.put_vectors(kept, {passage.id: numpy.zeros(384, numpy.float32)
                                          for passage in store.passages.of(kept, document.id)})
        store.documents.note(kept, document.id, state=READY)
    kept.close()

    def model(system, user, max_tokens=0, temperature=None, again=None, until=None):
        ends = time.monotonic() + how["a part takes"]
        while time.monotonic() < ends:
            if until():
                return ""
            time.sleep(0.02)
        return {reads.OF_A_PART: "It is about a pump. The seal is changed in May.", reads.OF_THE_WHOLE: "A manual of pumps.",
                reads.FILED_UNDER: "home"}[system]

    # Nobody has to have been silent for eight seconds here, and she looks more often than every two.
    reads.QUIET_BEFORE_S, reads.LOOKS_EVERY_S, reads.SETTLES_S = 0.3, 0.2, 0.1
    reader = reads.Reader(model, data_dir=folder)
    lists = lambda: listing(folder)
else:
    lists = lambda: list(listed)

    def told_to_stop(**_said):                  # as the reader: the end is said from its thread, when the model has given way
        if not how.get("deaf"):
            threading.Timer(0.4, lambda: bus.emit("reading.end", documents=0, stopped=True, quiet=False, took_s=1.0)).start()
    bus.on("reading.stop", told_to_stop)

upload.tell_the_screen(lists, Pairing(folder / "upload_sessions.json"), input_dir)

class Light:                                    # in the place of the panel's light, which is not there here
    lit = True
    def put(self, lit): pass
    def close(self): pass

shown = Screen(side=540, setup=False, backlight=Light())
face = shown.view.rootObject()
heard, said, result = [], [], {}
bus.on("reading.stop", lambda **_said: heard.append("reading.stop"))
for event in ("reading.begin", "reading.progress", "reading.end"):
    bus.on(event, lambda event=event, **about: said.append([event, about]))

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

def tap(name):
    item = the(name)
    QTest.mouseClick(shown.view, Qt.LeftButton, Qt.NoModifier,
                     item.mapToScene(QPointF(item.property("width") / 2, item.property("height") / 2)).toPoint())

def look(name):
    rows = [item for item in on_the_face() if item.objectName().startswith("document ")]
    control = the("later") if named("later") else None
    result[name] = {
        "page": face.property("page"), "mode": face.property("mode"), "reading": face.property("reading"),
        "says": words("reads"), "ready in": words("ready in"),
        "shown": round(the("reading").property("opacity"), 2) if named("reading") else 0.0,
        "control": control and [control.property("label"), control.property("icon"), control.property("enabled"),
                                round(control.property("opacity"), 1)],
        # The middle of the control and of the words, on a face 1080 across, and how wide the words are.
        "where": control and [round(2 * control.mapToScene(QPointF(control.width() / 2, control.height() / 2)).x()),
                              round(2 * control.mapToScene(QPointF(0, 0)).y()), round(control.height())],
        "widest": max([round(the(one).property("width")) for one in ("reads", "ready in") if named(one)] or [0]),
        "far": round(face.property("readFar"), 3), "round": round(face.property("drawnRound"), 3),
        "the ring's sweep": round(face.findChild(QObject, "ring").property("sweep")), "track": round(face.property("track"), 2),
        "the ring is seen": "ring" in named("ring"),
        "the time is small": round(face.property("small"), 2),
        "glass": sorted(item.objectName() for item in on_the_face() if item.property("shaderStatus") is not None),
        "over the list": words("connected"),
        "rows": [[row.objectName()[len("document "):], row.property("state"), row.property("says")]
                 for row in sorted(rows, key=lambda row: row.property("y"))],
        "heard": list(heard), "said": list(said),
        "listing": [{key: value for key, value in document.items() if key != "passages"} for document in lists()]}
    heard.clear()
    said.clear()

def take(steps):
    if not steps:
        print(json.dumps(result))
        if reader:
            reader.stop()
        return app.quit()
    (what, *about), *rest = steps
    wait = 250
    if what == "look":
        look(about[0])
        wait = 0
    elif what == "wait":
        wait = about[0]
    elif what == "until":                       # until the reader has said that, and for so long at the most
        if not any(event == about[0] and all(told.get(key) == value for key, value in about[1].items()) for event, told in said):
            assert about[2] > 0, f"the reader never said {about[0]} with {about[1]}: {said}"
            rest, wait = [["until", about[0], about[1], about[2] - 50]] + rest, 50
        else:
            wait = 0
    elif what == "tap":
        tap(about[0])
    elif what == "lists":
        listed[:] = about[0]
    elif what == "the reader starts":
        reader.start()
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
STARTED = [["boot.complete"], ["wifi.networks", {"networks": [], "cable": True}], ["wait", 900]]
AT_REST = ["files", "mute", "settings", "sound"]
# Made up, all of them.
LONG, WAITS, SHORT = "pump_manual.pdf", "lease_2026.pdf", "bin_days.txt"
# One document of 23 parts, six minutes: what the reader says as it begins and after nine parts.
BEGINS = {"documents": 1, "parts": 23, "left_s": 324.0, "quiet": False}
NINE_READ = {**BEGINS, "done": 9, "left_s": 228.0}
ROW = "document "


def run(folder: Path, steps, python=PYTHON, **how) -> dict:
    ran = subprocess.run([str(python), "-B", "-c", RUN, str(REPO / "aura"), json.dumps(steps), str(folder), json.dumps(how)],
                         capture_output=True, text=True, timeout=180, env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
    assert ran.returncode == 0, ran.stdout + ran.stderr
    seen = json.loads(ran.stdout.splitlines()[-1])
    seen["log"] = "\n".join(ran.stdout.splitlines()[:-1]) + ran.stderr
    for name in (LONG, WAITS, SHORT):
        assert name not in seen["log"], "nothing of a document is put in the log, its name neither"
    return seen


@pytest.fixture(scope="module")
def seen(tmp_path_factory) -> dict:
    """The reader's events as it says them, and a tap on the control."""
    return run(tmp_path_factory.mktemp("reads"), steps=STARTED + [
        ["look", "at rest"],
        ["reading.progress", {**BEGINS, "done": 0}], ["reading.begin", BEGINS], ["wait", 1200], ["look", "begun"],
        ["reading.progress", NINE_READ], ["wait", 1500], ["look", "nine parts read"],
        # Spoken to: the conversation is in its place, and it is back when she has said her line.
        ["listener.state", {"state": "listening"}], ["wait", 900], ["look", "spoken to"],
        ["listener.state", {"state": "waiting"}], ["wait", 1200], ["look", "at rest again"],
        ["tap", "settings"], ["wait", 800], ["look", "the settings over it"],
        ["tap", "back"], ["wait", 900],
        ["lists", [{"name": SHORT, "passages": 2}, {"name": WAITS, "passages": 14, "read_through": 0.0, "ready_in_s": 420},
                   {"name": LONG, "passages": 140, "read_through": 0.391, "ready_in_s": 228}]],
        ["tap", "files"], ["wait", 800], ["tap", "list"], ["wait", 1200], ["look", "the files page"],
        ["tap", "back"], ["wait", 900], ["look", "back from the files"],
        ["tap", "later"], ["look", "tapped"],
        ["tap", "later"], ["wait", 700], ["look", "ended"],
        ["wait", 3000], ["look", "a while after"],
        ["reading.progress", {**BEGINS, "documents": 2, "parts": 26, "done": 0, "left_s": 700.0}],
        ["reading.begin", {**BEGINS, "documents": 2, "parts": 26, "left_s": 700.0}], ["wait", 1200], ["look", "two documents"],
        ["reading.progress", {**BEGINS, "done": 4, "quiet": True}], ["wait", 900], ["look", "read while she is asleep"],
    ])


def test_until_she_reads_the_face_is_as_it_was(seen):
    at_rest = seen["at rest"]
    assert (at_rest["reading"], at_rest["shown"], at_rest["control"], at_rest["glass"]) == (False, 0.0, None, AT_REST)
    assert (at_rest["track"], at_rest["the time is small"]) == (0.0, 0.0)


def test_when_she_begins_the_face_says_what_she_reads_when_she_is_ready_and_has_a_control(seen):
    begun = seen["begun"]
    assert (begun["reading"], begun["shown"], begun["mode"], begun["page"]) == (True, 1.0, "rest", "")
    assert (begun["says"], begun["ready in"]) == ("Reading your document", "Ready in about 5 minutes")
    assert begun["control"] == ["Read it later", "moon", True, 1.0]
    assert begun["glass"] == sorted(AT_REST + ["later"]), "a piece of glass of its own, and the four as they were"
    assert begun["the time is small"] == 1.0, "the time gives it its place, as it does to a conversation"


def test_the_words_and_the_control_are_in_the_middle_of_the_round_face_and_inside_it(seen):
    begun = seen["begun"]
    middle, top, height = begun["where"]
    assert (middle, top, height) == (540, 540, 100) and begun["widest"] < 700
    # The control's corners, 220 either side of the middle and 0 to 100 above the face's own, are well
    # inside a face 540 in radius.
    assert (220 ** 2 + (top + height - 540) ** 2) ** 0.5 < 448


def test_the_ring_is_as_far_round_as_she_has_read_over_a_faint_track(seen):
    begun, nine = seen["begun"], seen["nine parts read"]
    assert (begun["far"], begun["round"], begun["the ring's sweep"], begun["track"]) == (0.0, 0.0, 0, 1.0)
    assert not begun["the ring is seen"], \
        "run back to the top and gone, over the faint track: a stub left breathing there looked warped (the user, 31 December)"
    assert (nine["far"], nine["round"], nine["the ring's sweep"], nine["the ring is seen"]) == (0.375, 0.375, 135, True)
    assert nine["ready in"] == "Ready in about 4 minutes"


def test_spoken_to_the_conversation_is_in_its_place_and_the_ring_stays(seen):
    spoken_to, again = seen["spoken to"], seen["at rest again"]
    assert (spoken_to["mode"], spoken_to["reading"], spoken_to["shown"], spoken_to["control"]) == ("listening", True, 0.0, None)
    assert spoken_to["track"] == 1.0 and spoken_to["glass"] == sorted(AT_REST + ["heard"]), "what he says is where it ever is"
    assert (again["mode"], again["shown"], again["control"]) == ("rest", 1.0, ["Read it later", "moon", True, 1.0])


def test_a_page_over_it_has_the_ring_and_not_the_words(seen):
    settings = seen["the settings over it"]
    assert (settings["page"], settings["shown"], settings["control"]) == ("settings", 0.0, None)
    assert (settings["round"], settings["track"]) == (0.375, 1.0)


def test_the_files_page_says_which_document_is_read_through_which_waits_and_when_she_is_ready(seen):
    files = seen["the files page"]
    assert files["page"] == "files" and files["over the list"] == "Aura is ready in about 4 minutes"
    assert seen["back from the files"]["page"] == "" and seen["back from the files"]["shown"] == 1.0
    assert files["rows"] == [[SHORT, "ready", "Ready to be asked about"], [WAITS, "through", "Waiting to be read through"],
                             [LONG, "through", "Being read through, 39%"]]


def test_a_tap_on_the_control_asks_the_app_once_and_the_control_says_that_she_stops(seen):
    tapped = seen["tapped"]
    assert tapped["heard"] == ["reading.stop"]
    assert tapped["control"] == ["Stopping", "moon", False, 0.6] and tapped["reading"] is True, "until the app says that she has"


def test_when_the_app_says_she_has_stopped_the_face_is_at_rest_as_it_was(seen):
    ended = seen["ended"]
    assert ended["heard"] == [], "the second tap, on a control that says Stopping, asked nothing"
    assert (ended["reading"], ended["shown"], ended["control"], ended["glass"]) == (False, 0.0, None, AT_REST)
    assert (ended["track"], ended["the time is small"]) == (0.0, 0.0)
    # The ring goes the rest of the way round, a quarter of it a second, and is whole as at rest.
    assert 135 < ended["the ring's sweep"] < 360 and seen["a while after"]["the ring's sweep"] == 360


def test_several_documents_are_said_as_several(seen):
    two = seen["two documents"]
    assert (two["says"], two["ready in"], two["control"]) == (
        "Reading your documents", "Ready in about 12 minutes", ["Read them later", "moon", True, 1.0])


def test_what_she_reads_while_she_is_asleep_is_not_on_the_face(seen):
    quiet = seen["read while she is asleep"]
    assert (quiet["reading"], quiet["shown"], quiet["control"], quiet["track"]) == (False, 0.0, None, 0.0)


@pytest.fixture(scope="module")
def deaf(tmp_path_factory) -> dict:
    """An app that is told to stop and says nothing."""
    return run(tmp_path_factory.mktemp("deaf"), deaf=True, steps=STARTED + [
        ["reading.begin", BEGINS], ["wait", 1200], ["tap", "later"], ["wait", 3000], ["look", "three seconds on"]])


def test_with_an_app_that_does_not_answer_the_control_goes_on_saying_that_she_stops(deaf):
    """For twenty seconds (READING_STOPS_WITHIN_S; tests/aura/test_screen_reading_through.py has the end of them)."""
    on = deaf["three seconds on"]
    assert on["control"] == ["Stopping", "moon", False, 0.6] and on["heard"] == ["reading.stop"]


# --- With the app's own reader in the stand-in's place -----------------------------------

@pytest.fixture(scope="module")
def with_the_app(tmp_path_factory) -> dict:
    """Two documents long enough to be read through (seven parts and three; with what she writes of each as
    a whole, twelve things to write, half a second each here) and a short one."""
    if not WITH_THE_APP.exists():
        pytest.skip("the app's part wants numpy beside Qt: tools/simulate/setup.sh has not been run here")
    return run(tmp_path_factory.mktemp("app"), python=WITH_THE_APP, app=[[LONG, 40], [WAITS, 14], [SHORT, 3]],
               **{"a part takes": 0.7}, steps=STARTED + [
        ["tap", "files"], ["wait", 800], ["tap", "list"], ["wait", 1200], ["look", "the files before"], ["tap", "back"], ["wait", 900],
        ["the reader starts"], ["until", "reading.begin", {}, 5000], ["wait", 1200], ["look", "begun"],
        ["until", "reading.progress", {"done": 4}, 9000],
        ["tap", "files"], ["wait", 800], ["tap", "list"], ["wait", 1200], ["look", "the files meanwhile"],
        ["tap", "back"], ["until", "reading.end", {}, 15000], ["wait", 4200], ["look", "read through"],
        ["tap", "files"], ["wait", 800], ["tap", "list"], ["wait", 1200], ["look", "the files after"],
    ])


def test_with_the_apps_reader_the_face_says_that_she_reads_as_soon_as_she_begins(with_the_app):
    before, begun = with_the_app["the files before"], with_the_app["begun"]
    assert [row[1:] for row in before["rows"]] == [["ready", "Ready to be asked about"]] * 3 and before["reading"] is False
    assert [event for event, _about in begun["said"]][:2] == ["reading.progress", "reading.begin"]
    assert (begun["reading"], begun["shown"], begun["says"]) == (True, 1.0, "Reading your documents")
    assert begun["ready in"].startswith("Ready in ") and begun["control"] == ["Read them later", "moon", True, 1.0]
    assert begun["track"] == 1.0 and begun["the ring's sweep"] < 120


def test_with_the_apps_reader_the_files_page_has_the_listings_own_rows(with_the_app):
    """The one she reads is the one that is ready first; the other waits; the short one is ready."""
    meanwhile = with_the_app["the files meanwhile"]
    assert meanwhile["over the list"].startswith("Aura is ready in ")
    rows = {row[0]: row[1:] for row in meanwhile["rows"]}
    assert rows[SHORT] == ["ready", "Ready to be asked about"]
    assert rows[LONG][0] == "through" and rows[LONG][1].startswith("Being read through, ") and rows[LONG][1].endswith("%")
    assert not (0.0 < {document["name"]: document for document in meanwhile["listing"]}[LONG].get("read_through", 0) < 0.01)
    assert WAITS not in rows or rows[WAITS] == ["ready", "Ready to be asked about"], "read through before, being the shorter"


def test_with_the_apps_reader_the_face_is_at_rest_when_all_is_read_through(with_the_app):
    read, after = with_the_app["read through"], with_the_app["the files after"]
    ends = [about for event, about in read["said"] if event == "reading.end"]
    assert ends and ends[-1]["stopped"] is False and ends[-1]["documents"] == 2
    assert (read["reading"], read["shown"], read["control"], read["glass"]) == (False, 0.0, None, AT_REST)
    assert (read["the ring's sweep"], read["track"]) == (360, 0.0)
    assert [row[1:] for row in after["rows"]] == [["ready", "Ready to be asked about"]] * 3
    assert after["over the list"] == "No phone or computer is connected", "as the page ever says there"
    assert "[reads] Read through: 2 document(s)" in with_the_app["log"]


@pytest.fixture(scope="module")
def told_to_stop(tmp_path_factory) -> dict:
    """The app's reader, told at the face to read it later."""
    if not WITH_THE_APP.exists():
        pytest.skip("the app's part wants numpy beside Qt: tools/simulate/setup.sh has not been run here")
    return run(tmp_path_factory.mktemp("stop"), python=WITH_THE_APP, app=[[LONG, 40], [SHORT, 3]],
               **{"a part takes": 0.8}, steps=STARTED + [
        ["the reader starts"], ["until", "reading.progress", {"done": 2}, 8000], ["wait", 300], ["look", "two parts read"],
        ["tap", "later"], ["wait", 1500], ["look", "stopped"],
        ["wait", 2500], ["tap", "files"], ["wait", 800], ["tap", "list"], ["wait", 1200], ["look", "a while on"],
    ])


def test_with_the_apps_reader_a_tap_has_her_stop_and_she_does_not_begin_again(told_to_stop):
    two, stopped, on = told_to_stop["two parts read"], told_to_stop["stopped"], told_to_stop["a while on"]
    assert two["says"] == "Reading your document" and two["control"] == ["Read it later", "moon", True, 1.0]
    assert stopped["heard"] == ["reading.stop"]
    ends = [about for event, about in stopped["said"] if event == "reading.end"]
    assert len(ends) == 1 and ends[0]["stopped"] is True
    assert (stopped["reading"], stopped["shown"], stopped["control"], stopped["track"]) == (False, 0.0, None, 0.0)
    assert on["the ring's sweep"] == 360
    assert "[reads] Told to stop: 1 document(s) are read when she is asleep" in told_to_stop["log"]
    assert on["said"] == [] and on["reading"] is False, "not begun again while she is awake"
    assert [row[1:] for row in on["rows"]] == [["ready", "Ready to be asked about"]] * 2, "and asked about as it is meanwhile"
