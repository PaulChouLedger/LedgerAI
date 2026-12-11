"""The screen run for real (aura/screen/screen.py): the watch face in Qt Quick, told what the app does over
the bus from another thread, and tapped.

It runs in a process of its own with the environment tools/ui/setup.sh makes (PySide6; the tests' own
environment has no Qt), on Qt's "offscreen" platform, so no window appears. Skipped where that environment
is not there. What the face looks like in each state is in test_ui_tools.py, and what it shows after each
event in tests/aura/test_screen_face.py; here it is that the three are connected.

Limit: offscreen there is no display to wait for, so the frames counted here say that the counting works,
not how smoothly the face is drawn. The simulation measures that (tools/simulate/simulate.py --screen).
"""
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
PYTHON = REPO / ".venv-ui" / "bin" / "python"

pytestmark = pytest.mark.skipif(not PYTHON.exists(), reason="tools/ui/setup.sh has not been run here")

RUN = r'''
import json, sys, threading, time
sys.path.insert(0, sys.argv[1])                 # the app's folder, as aura.py has it
from PySide6.QtCore import QPointF, QTimer, Qt
from PySide6.QtGui import QGuiApplication, QImage
from PySide6.QtTest import QTest
from core.bus import bus
import screen.face
from screen.screen import Screen

app = QGuiApplication([])
app.setQuitOnLastWindowClosed(False)        # the test goes on after the screen is closed
on, on_qts_thread = screen.face.Face.on, []
def noted(self, event, **said):
    on_qts_thread.append(threading.current_thread() is threading.main_thread())
    return on(self, event, **said)
screen.face.Face.on = noted

shown = Screen(side=540)
face = shown.view.rootObject()
seen, ring, words, toggled, result = [], [], [], [], {}
result["at_first"] = [face.property(name) for name in ("mode", "progress", "status")]
face.progressChanged.connect(lambda: ring.append([face.property("mode"), face.property("progress")]))
face.statusChanged.connect(lambda: words.append(face.property("status")))
def note():
    seen.append([face.property(name) for name in ("mode", "heard", "answer", "muted")])
for name in ("mode", "heard", "answer", "muted"):
    getattr(face, name + "Changed").connect(note)
bus.on("mute.toggled", lambda muted=None, **_: toggled.append(muted))

def tap(x, y):
    """A tap at a place on the face; the window is half the face's size."""
    QTest.mouseClick(shown.view, Qt.LeftButton, Qt.NoModifier, (QPointF(x, y) / 2).toPoint())

def the_app():
    for event, said in json.loads(sys.argv[2]):
        bus.emit(event, **said)
        time.sleep(0.05)
    time.sleep(0.3)
    QTimer.singleShot(0, app, after_the_events)

def after_the_events():
    result["seen"], result["ring"], result["words"] = list(seen), list(ring), list(words)
    result["on_qts_thread"] = sorted(set(on_qts_thread))
    result["level"] = face.property("level")
    result["clock"] = [face.property("clock"), face.property("day")]
    result["now"] = [screen.face.clock(time.localtime()), screen.face.day(time.localtime())]
    result["shows"] = shown.shows()
    result["drawn"], result["drawn_again"] = shown.drawn(), shown.drawn()
    shown.picture(sys.argv[3])
    picture = QImage(sys.argv[3])
    result["picture"] = [picture.width(), picture.height(), face.property("lastFrame")]
    tap(540, 830)                                # the mute control
    tap(540, 500)                                # no control
    tap(358, 830)                                # files
    tap(722, 830)                                # settings
    QTimer.singleShot(300, after_a_tap)

def after_a_tap():
    result["toggled"] = list(toggled)
    result["muted"] = [face.property("muted"), face.property("mode"), face.property("heard")]
    tap(540, 830)
    QTimer.singleShot(300, after_another)

def after_another():
    result["toggled_again"] = list(toggled)
    result["unmuted"] = face.property("muted")
    shown.close()
    bus.emit("listener.state", state="listening")
    QTimer.singleShot(300, closed)

def closed():
    result["after_closing"] = face.property("mode")
    print(json.dumps(result))
    app.quit()

threading.Thread(target=the_app, daemon=True).start()
app.exec()
'''

QUESTION, ANSWER = "Who is the plumber?", "The plumber is Dev Okafor."
THE_APP_DOES = [
    ("boot.service_up", {"name": "whisper"}),
    ("boot.complete", {}),
    ("listener.state", {"state": "waiting"}),
    ("listener.state", {"state": "listening"}),
    ("listener.state", {"state": "transcribing"}),
    ("transcript.heard", {"text": QUESTION, "avg_log_prob": -0.2, "no_speech_prob": 0.01}),
    ("llm.started", {"text": QUESTION}),
    ("listener.state", {"state": "waiting"}),
    ("tts.started", {}),
    ("llm.finished", {}),
    ("tts.sentence", {"text": ANSWER}),
    ("tts.amplitude", {"level": 0.25}),
    ("tts.amplitude", {"level": 0.5}),
]


def run(aura: Path, picture: Path, events=THE_APP_DOES, script=RUN):
    return subprocess.run([str(PYTHON), "-B", "-c", script, str(aura), json.dumps(events), str(picture)],
                          capture_output=True, text=True, timeout=120, env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})


@pytest.fixture(scope="module")
def result(tmp_path_factory):
    ran = run(REPO / "aura", tmp_path_factory.mktemp("screen") / "face.png")
    assert ran.returncode == 0, ran.stdout + ran.stderr
    return json.loads(ran.stdout.splitlines()[-1])


def test_what_the_app_does_is_on_the_face_step_by_step(result):
    assert result["seen"] == [
        ["rest", "", "", False],
        ["listening", "", "", False],
        ["listening", QUESTION, "", False],
        ["thinking", QUESTION, "", False],
        ["speaking", QUESTION, "", False], ["speaking", QUESTION, ANSWER, False],       # one step: the mode, then the words
    ]
    assert result["level"] == 0.5
    assert result["shows"] == {"mode": "speaking", "heard": QUESTION, "answer": ANSWER, "level": 0.5, "muted": False,
                               "progress": 1.0, "status": "", "seconds": 0,
                               "clock": result["clock"][0], "day": result["clock"][1]}


def test_while_the_app_starts_the_ring_goes_as_far_round_as_what_is_loaded(result):
    mode, at, status = result["at_first"]
    assert (mode, status) == ("boot", "Starting") and 0 <= at < 0.02, "the ring has run for as long as the face took to load"
    assert result["ring"] == [["boot", 0.5], ["rest", 1.0]], "Whisper is loaded, and then she has started"
    assert result["words"] == ["Getting ready to answer", ""]


def test_while_the_app_starts_the_controls_are_not_there_to_be_tapped(tmp_path):
    ran = run(REPO / "aura", tmp_path / "face.png", events=[])
    assert ran.returncode == 0, ran.stdout + ran.stderr
    starting = json.loads(ran.stdout.splitlines()[-1])
    assert starting["toggled"] == [] and starting["toggled_again"] == []
    assert starting["muted"] == [False, "boot", ""]
    at, words = starting["shows"]["progress"], starting["shows"]["status"]
    assert 0 < at < 0.12 and words == "Starting", "and the ring has run on by itself"


def test_the_events_reach_the_face_on_qts_thread_whichever_thread_they_come_from(result):
    """The parts of the app put their events on the bus from their own threads; Qt's objects may be touched
    from Qt's thread only."""
    assert result["on_qts_thread"] == [True]


def test_the_face_shows_the_time_and_the_date(result):
    assert result["clock"] == result["now"]


def test_a_picture_of_the_face_is_the_size_of_the_panel_whatever_the_window_is(result):
    """And the time it took to take is not counted as a wait between two frames."""
    assert result["picture"] == [1080, 1080, 0]


def test_the_frames_are_counted_from_the_last_time_it_was_asked(result):
    first, again = result["drawn"], result["drawn_again"]
    assert first["frames"] > 10 and first["seconds"] > 0.5 and first["longest_wait_ms"] > 0
    assert again["frames"] <= 1 and again["seconds"] < 0.2


def test_a_tap_on_the_mute_control_mutes_and_the_next_unmutes(result):
    """The tap goes on the bus, where the listener, the LLM client and the speaker hear it, and the face too.
    A tap beside the controls, or on the two that open nothing yet, does nothing."""
    assert result["toggled"] == [True]
    assert result["muted"] == [True, "rest", ""]
    assert result["toggled_again"] == [True, False] and result["unmuted"] is False


AWAY = r'''
import json, sys, time
sys.path.insert(0, sys.argv[1])
from PySide6.QtCore import QPointF, QTimer, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest
from core.bus import bus
from dialog import shutdown
from screen.screen import Screen

class Speaker:                                  # the count's own, in the speaker's place
    said = []
    def enqueue(self, text): self.said.append(text)
    def is_playing(self): return False
    def interrupt(self): pass

app = QGuiApplication([])
shown = Screen(side=540)
face = shown.view.rootObject()
heard, result = [], {}
for event in ("sleep.wake", "shutdown.abort", "shutdown.execute", "mute.toggled"):
    bus.on(event, lambda event=event, **_: heard.append(event))
shutdown.Shutdown(Speaker())

def step(steps):
    if not steps:
        print(json.dumps(result))
        app.quit()
        return
    (what, *about), *rest = steps
    if what == "the app says":
        bus.emit(about[0])
    elif what == "a second lasts":
        shutdown.SECOND_S = about[0]
    elif what == "tap":                         # at a place on the face; the window is half the face's size
        QTest.mouseClick(shown.view, Qt.LeftButton, Qt.NoModifier, (QPointF(*about) / 2).toPoint())
    else:
        result[what] = {"mode": face.property("mode"), "seconds": face.property("seconds"),
                        "heard": list(heard), "said": list(Speaker.said)}
    QTimer.singleShot(about[0] if what == "wait" else 200, lambda: step(rest))

QTimer.singleShot(0, lambda: step(json.loads(sys.argv[2])))
app.exec()
'''
ON_THE_MUTE_CONTROL, BESIDE_THE_CONTROLS = (540, 830), (540, 500)


@pytest.fixture(scope="module")
def away(tmp_path_factory):
    """The screen with the app's own count of the seconds to shutting down, through a sleep and two counts."""
    ran = run(REPO / "aura", tmp_path_factory.mktemp("away") / "face.png", script=AWAY, events=[
        ["the app says", "boot.complete"],
        ["tap", *BESIDE_THE_CONTROLS], ["at rest"],
        ["the app says", "sleep.begin"], ["asleep"],
        ["tap", *ON_THE_MUTE_CONTROL], ["woken"],
        ["a second lasts", 30], ["the app says", "shutdown.begin"], ["shutting down"],
        ["tap", *ON_THE_MUTE_CONTROL], ["called off"],
        ["a second lasts", 0.01], ["the app says", "shutdown.begin"], ["wait", 1500], ["off"],
        ["tap", *BESIDE_THE_CONTROLS], ["the app says", "sleep.wake"], ["still off"],
    ])
    assert ran.returncode == 0, ran.stdout + ran.stderr
    return json.loads(ran.stdout.splitlines()[-1])


def test_a_tap_on_the_face_at_rest_where_there_is_no_control_does_nothing(away):
    assert away["at rest"] == {"mode": "rest", "seconds": 0, "heard": [], "said": []}


def test_asleep_a_tap_anywhere_wakes_her_and_no_control_is_tapped_with_it(away):
    assert away["asleep"]["mode"] == "asleep" and away["asleep"]["heard"] == []
    assert away["woken"]["mode"] == "rest" and away["woken"]["heard"] == ["sleep.wake"]


def test_while_she_counts_the_seconds_to_shutting_down_a_tap_anywhere_calls_it_off(away):
    counting, called_off = away["shutting down"], away["called off"]
    assert (counting["mode"], counting["seconds"]) == ("shutdown", 10)
    assert counting["said"] == ["Shutting down in ten seconds. Tap the screen to cancel."]
    assert called_off["heard"] == ["sleep.wake", "shutdown.abort"], "and the mute control under the finger is not tapped"
    assert (called_off["mode"], called_off["seconds"]) == ("rest", 0)
    assert called_off["said"][-1] == "Shutdown cancelled."


def test_when_the_seconds_are_over_the_face_is_dark_and_a_tap_does_nothing(away):
    assert away["off"]["mode"] == "off" and away["off"]["heard"][-1] == "shutdown.execute"
    assert away["off"]["said"][-1] == "Goodbye."
    assert away["still off"]["mode"] == "off"
    assert away["still off"]["heard"] == away["off"]["heard"] + ["sleep.wake"], "the tap put nothing on the bus"


def test_a_screen_that_was_closed_no_longer_hears_the_app(result):
    assert result["after_closing"] == "rest"


def test_a_face_that_cannot_be_loaded_stops_the_screen_and_says_what_is_wrong(tmp_path):
    for part in ("core", "screen"):
        shutil.copytree(REPO / "aura" / part, tmp_path / part, ignore=shutil.ignore_patterns("__pycache__"))
    face = tmp_path / "screen" / "Face.qml"
    face.write_text(face.read_text().replace("RoundScreen {}", "RoundScreen { nothing: 1 }"))
    ran = run(tmp_path, tmp_path / "face.png")
    assert ran.returncode != 0
    assert "RuntimeError" in ran.stderr and "Face.qml" in ran.stderr and "nothing" in ran.stderr
