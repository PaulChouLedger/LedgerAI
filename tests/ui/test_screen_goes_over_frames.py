"""The face goes from one thing to the next over frames, not at once: a page that is closed, one page to the
next, and the end of a reading (Face.qml: `pageShows`, `readOver`, `readRing`; face.py: `read_over`).

The user at the puck, 1 January: "UI flashes when switching screens ... for exmaple, after docuemnt was read,
screen flashed and went back to home screen". Until then a page that was closed was gone in the frame it was
closed in, and the face came back into the black after it; one page was cut to the next in one frame; and at a
reading's end the words went in one frame, over a control left with its moon alone, while the ring, which had
been a still bar, dimmed and then swelled with her voice as she said that she had read it. The screen runs here
as in the app, in a process of its own with the environment tools/ui/setup.sh makes, on Qt's "offscreen"
platform, and every frame is noted as it is drawn. Skipped where that environment is not there.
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
import json, sys, threading, time
sys.path.insert(0, sys.argv[1])                 # the app's folder, as aura.py has it
from PySide6.QtCore import QObject, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickItem
from core.bus import bus
from screen.screen import Screen

app = QGuiApplication([])
shown = Screen(side=540, setup=False)
face = shown.view.rootObject()
ring, reading = face.findChild(QObject, "ring"), face.findChild(QObject, "reading")
says, ready, later = (face.findChild(QObject, name) for name in ("reads", "ready in", "later"))
frames, at, t0 = [], {}, time.monotonic()

def every(item):
    for child in QQuickItem.childItems(item):
        yield child
        yield from every(child)

# The pages, by what they are: "Settings", "General" ... (a page has no name of its own on the face).
pages = {item.metaObject().className().split("Page_QMLTYPE")[0]: item for item in every(face)
         if "Page_QMLTYPE" in item.metaObject().className()}

def note():
    frames.append({"t": time.monotonic() - t0, "page": face.property("page"), "paging": face.property("paging"),
                   "pages": {name: round(page.property("opacity"), 3) for name, page in pages.items() if page.property("opacity") > 0},
                   "mode": face.property("mode"), "reads": face.property("reads"), "readShown": face.property("readShown"),
                   "thickness": ring.property("thickness"), "glow": ring.property("glow"),
                   "says": says.property("text"), "ready": ready.property("text"), "worded": reading.property("worded"),
                   "later": later.property("visible") and round(later.property("opacity"), 3)})

shown.view.frameSwapped.connect(note)

def on_qt(step, said):
    at.setdefault(step, []).append(len(frames))
    if step.startswith("tap "):
        getattr(face, step[4:] + "Tapped").emit()
    else:
        bus.emit(step, **said)

def the_app():
    for wait, step, said in json.loads(sys.argv[2]):
        time.sleep(wait)
        done = threading.Event()
        QTimer.singleShot(0, app, lambda step=step, said=said: (on_qt(step, said), done.set()))
        assert done.wait(10)
    time.sleep(1.5)
    QTimer.singleShot(0, app, lambda: (print(json.dumps({"frames": frames, "at": at})), app.quit()))

threading.Thread(target=the_app, daemon=True).start()
app.exec()
'''
START = [[0.5, "boot.complete", {}], [0.3, "listener.state", {"state": "waiting"}]]


def run(steps):
    ran = subprocess.run([str(PYTHON), "-B", "-c", RUN, str(REPO / "aura"), json.dumps(START + steps)], capture_output=True,
                         text=True, timeout=180, env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
    assert ran.returncode == 0, ran.stdout + ran.stderr
    return json.loads(ran.stdout.splitlines()[-1])


def one_after_the_other(frames):
    """Two frames drawn one after the other: not over 50 ms apart (a frame the machine did not draw is no move of the face's)."""
    return [(one, next_one) for one, next_one in zip(frames, frames[1:]) if next_one["t"] - one["t"] <= 0.05]


@pytest.fixture(scope="module")
def pages():
    return run([[0.8, "tap settings", {}], [1.0, "tap general", {}], [1.0, "tap back", {}], [1.0, "tap back", {}]])


def test_the_pages_are_drawn_frame_by_frame_often_enough_to_tell(pages):
    assert len(one_after_the_other(pages["frames"])) > 150
    assert [pages["frames"][n - 1]["page"] for n in pages["at"]["tap back"]] == ["general", "settings"]
    assert pages["frames"][-1]["page"] == "" and pages["frames"][-1]["pages"] == {}, "and the face is as it was"


def test_a_page_that_is_closed_goes_as_the_face_comes_back(pages):
    """It was gone in the frame it was closed in: the panel had the ring alone, and the face came into that."""
    closed = pages["frames"][pages["at"]["tap back"][1]:]
    going = [frame for frame in closed if frame["page"] == "" and frame["pages"]]
    assert len(going) >= 5, "it is seen for some frames after it is closed"
    assert all(list(frame["pages"]) == ["Settings"] for frame in going), "the page that was closed, and no other"
    for frame in going:
        assert abs(frame["pages"]["Settings"] - frame["paging"]) < 0.02, "as much of it as there is not of the face"


def test_nothing_of_a_page_comes_or_goes_by_more_than_a_third_in_one_frame(pages):
    """250 ms for a page to come or go is a fifth of it in a frame of 50 ms; cut, it was the whole of it."""
    for one, next_one in one_after_the_other(pages["frames"]):
        for name in set(one["pages"]) | set(next_one["pages"]):
            assert abs(next_one["pages"].get(name, 0) - one["pages"].get(name, 0)) <= 0.34, (name, one["t"])


@pytest.mark.parametrize("tap, goes, comes", [("tap general", "Settings", "General"), ("tap back", "General", "Settings")])
def test_one_page_gives_way_to_the_next(pages, tap, goes, comes):
    frames = pages["frames"][pages["at"][tap][0]:]
    both = [frame for frame in frames[:40] if goes in frame["pages"] and comes in frame["pages"]]
    assert len(both) >= 4, "for some frames both are seen"
    assert [frame["pages"][comes] for frame in both] == sorted(frame["pages"][comes] for frame in both), "the one comes"
    assert [frame["pages"][goes] for frame in both] == sorted((frame["pages"][goes] for frame in both), reverse=True), "as the other goes"
    # The one that goes is there longer than the other takes to come: two pages half there each are a face darker
    # than either, a dip between them.
    assert all(max(frame["pages"].values()) >= 0.7 for frame in both)
    assert all(frame["paging"] > 0.99 for frame in both), "and the face behind them does not come up between"
    assert frames[40]["pages"] == {comes: 1.0}


SHE_SAYS = "I've read your document."


@pytest.fixture(scope="module")
def read():
    """As the test puck's log of 1 January has it: she begins to say it in the moment the reading is over (the
    screen hears of the end first), her sound comes a third of a second later, and lasts two seconds."""
    return run([[0.5, "reading.begin", {"documents": 1, "parts": 3, "done": 0, "left_s": 60}],
                *[[0.3, "reading.progress", {"documents": 1, "parts": 3, "done": done, "left_s": 60 - 20 * done}] for done in (1, 2, 3)],
                [1.5, "reading.end", {"documents": 1, "stopped": False, "quiet": False, "took_s": 74.0}],
                [0.0, "tts.started", {}], [0.35, "tts.sentence", {"text": SHE_SAYS}],
                *[[0.05, "tts.amplitude", {"level": 0.25 + 0.5 * abs(((i * 37) % 20) - 10) / 10}] for i in range(36)],
                [0.05, "tts.finished", {}]])


def test_the_reading_is_drawn_frame_by_frame_often_enough_to_tell(read):
    frames, at = read["frames"], read["at"]
    assert at["tts.finished"][0] - at["reading.end"][0] > 60 and len(frames) - at["tts.finished"][0] > 40
    before = frames[at["reading.end"][0] - 1]
    assert before["readShown"] and before["says"] == "Reading your document" and before["later"] == 1


def test_when_she_has_read_it_the_face_says_so_while_she_does(read):
    frames, at = read["frames"], read["at"]
    hers = frames[at["reading.end"][0] + 1:at["tts.finished"][0]]
    assert all(frame["readShown"] and frame["reads"] > 0.99 for frame in hers), "where it said that she reads, and no clock grown between"
    assert all(frame["mode"] in ("rest", "speaking") for frame in hers)
    settled = [frame for frame in hers if frame["t"] - hers[0]["t"] > 0.6]
    assert {(frame["says"], frame["ready"]) for frame in settled} == {("I've read your document", "Ready")}
    assert all(frame["worded"] == 1 and not frame["later"] for frame in settled), "and nothing to put it off with"


def test_its_words_change_over_frames_and_its_control_goes_with_them(read):
    frames, at = read["frames"], read["at"]
    turn = [frame for frame in frames[at["reading.end"][0]:] if frame["t"] - frames[at["reading.end"][0]]["t"] <= 0.6]
    assert {frame["says"] for frame in turn} == {"Reading your document", "I've read your document"}, "no frame without words"
    assert len([frame for frame in turn if frame["worded"] < 0.9]) >= 5, "the old go and the new come"
    for frame in turn:
        if frame["says"] == "I've read your document" and frame["worded"] > 0.5:
            assert not frame["later"] or frame["later"] < 0.5, "the control is not left under the new words"
    for one, next_one in one_after_the_other(turn):
        assert abs((next_one["later"] or 0) - (one["later"] or 0)) <= 0.45, "nor does it go at once"


def test_the_ring_is_still_while_she_says_it(read):
    """It had been a still bar all through the reading, and swelled with her voice for this one line: the face grew
    twice as bright for two seconds, and that was the flash."""
    frames, at = read["frames"], read["at"]
    hers = frames[at["reading.end"][0]:at["tts.finished"][0]]
    assert max(frame["thickness"] for frame in hers) - min(frame["thickness"] for frame in hers) < 0.01
    assert max(frame["glow"] for frame in hers) - min(frame["glow"] for frame in hers) < 0.01


def test_when_she_has_said_it_it_goes_with_its_words_and_the_clock_comes(read):
    frames = read["frames"][read["at"]["tts.finished"][0]:]
    going = [frame for frame in frames if 0.05 < frame["reads"] < 0.95]
    assert len(going) >= 5, "over frames"
    assert all((frame["says"], frame["ready"]) == ("I've read your document", "Ready") for frame in frames if frame["reads"] > 0.01), \
        "its words are there until it has gone"
    assert frames[-1]["reads"] == 0 and frames[-1]["mode"] == "rest" and not frames[-1]["readShown"]
    assert abs(frames[-1]["thickness"] - 5) < 0.01, "and the ring is the thin one of the face at rest"
