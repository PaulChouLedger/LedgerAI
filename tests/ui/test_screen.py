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
import math
import os
import re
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

began = time.monotonic()
shown = Screen(side=540, setup=False)
face = shown.view.rootObject()
seen, ring, words, toggled, result = [], [], [], [], {}
result["at_first"] = [face.property(name) for name in ("mode", "progress", "status")]
result["the ring ran as far in a second"] = 1 / screen.face.BOOT_USUALLY_S
result["loaded_in"] = time.monotonic() - began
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
    # The face looks at the clock four times a second, so what it shows is the time of a moment ago, and
    # the minute may turn before it is read here. Two moments that have it between them, each read once
    # for the time and the date, so that at midnight the day goes with its minute.
    a_moment_before = time.localtime(time.time() - 5)
    result["clock"] = [face.property("clock"), face.property("day")]
    result["now"] = [[screen.face.clock(moment), screen.face.day(moment)] for moment in (a_moment_before, time.localtime())]
    result["shows"] = shown.shows()
    result["drawn"], result["drawn_again"] = shown.drawn(), shown.drawn()
    shown.picture(sys.argv[3])
    picture = QImage(sys.argv[3])
    result["picture"] = [picture.width(), picture.height(), face.property("lastFrame")]
    tap(630, 830)                                # the mute control
    tap(540, 500)                                # no control
    QTimer.singleShot(300, after_a_tap)

def after_a_tap():
    result["toggled"] = list(toggled)
    result["muted"] = [face.property("muted"), face.property("mode"), face.property("heard")]
    tap(630, 830)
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
# Until the app says how things stand with the lock, the screen goes by what the boot goes by.
LOCKED_AS_THE_BOOT_IS = bool(re.search(r"^VOICE_ENROLLMENT_ENABLED *= *True", (REPO / "aura" / "core" / "config.py").read_text(), re.M))
# The controls of the face: the files, her sound, the microphone and the settings, 600 wide from 240.
THE_FILES_CONTROL, THE_SOUND_CONTROL, THE_MUTE_CONTROL, THE_SETTINGS_CONTROL = (292, 830), (450, 830), (630, 830), (788, 830)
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


LOGS = r'''
import json, sys, threading, time
sys.path.insert(0, sys.argv[1])
from PySide6.QtCore import QTimer
from PySide6.QtGui import QGuiApplication
from core.bus import bus
from screen.screen import Screen

app = QGuiApplication([])
shown = Screen(side=540, logs=json.loads(sys.argv[2]), setup=False)
def the_app():
    time.sleep(1.0)
    bus.emit("boot.complete")
    for event in ("tts.started", "tts.finished"):
        time.sleep(0.5)
        bus.emit(event)
    time.sleep(0.3)
    QTimer.singleShot(0, app, app.quit)
threading.Thread(target=the_app, daemon=True).start()
app.exec()
'''


def test_the_log_says_how_smoothly_the_face_was_drawn_when_it_is_asked_to(tmp_path):
    """On the board nothing else can say it: the face is drawn in the app's process, beside the models."""
    ran = run(REPO / "aura", tmp_path / "face.png", events=True, script=LOGS)
    assert ran.returncode == 0, ran.stdout + ran.stderr
    said = [re.fullmatch(r"\[screen\] (.+) the face was drawn (\d+) times in ([\d.]+) s \((\d+) a second\); "
                         r"the longest wait between two was ([\d.]+) s", line) for line in ran.stdout.splitlines()[1:]]
    # Before anything is drawn: here there is no pin for the panel's light (tests/aura/test_backlight.py).
    assert ran.stdout.startswith("[backlight] The panel's light is NOT switched by the app, and stays as it is (PAC.06, line 144 of ")
    assert all(said) and [line.group(1) for line in said] == ["While she started", "Up to the end of what she said"]
    started, answered = said
    assert 0.9 <= float(started.group(3)) <= 2.5 and 0.9 <= float(answered.group(3)) <= 2.5, "each from the one before"
    for line in said:           # the seconds are written to a tenth, the rate is of the seconds as they were
        frames, seconds, rate = int(line.group(2)), float(line.group(3)), int(line.group(4))
        assert frames > 0 and frames / (seconds + 0.06) - 1 <= rate <= frames / (seconds - 0.06) + 1, line.group(0)
    quiet = run(REPO / "aura", tmp_path / "face.png", events=False, script=LOGS)
    assert quiet.returncode == 0 and quiet.stdout == "", "the tools that count for themselves are left their count"


@pytest.fixture(scope="module")
def result(tmp_path_factory):
    ran = run(REPO / "aura", tmp_path_factory.mktemp("screen") / "face.png")
    assert ran.returncode == 0, ran.stdout + ran.stderr
    return json.loads(ran.stdout.splitlines()[-1])


def test_what_the_app_does_is_on_the_face_step_by_step(result):
    assert result["seen"] == [
        ["rest", "", "", False],
        ["listening", "", "", False],                                                   # what was heard is not shown yet:
        ["thinking", "", "", False], ["thinking", QUESTION, "", False],                 # it is when it is given to her to answer
        ["speaking", QUESTION, "", False], ["speaking", QUESTION, ANSWER, False],       # one step: the mode, then the words
    ]
    assert result["level"] == 0.5
    assert result["shows"] == {"mode": "speaking", "heard": QUESTION, "answer": ANSWER,
                               "turns": [{"who": "user", "says": QUESTION}, {"who": "aura", "says": ANSWER}],
                               "level": 0.5, "muted": False,
                               "progress": 1.0, "status": "", "seconds": 0, "restarting": False, "page": "", "volume": 75,
                               "lock": LOCKED_AS_THE_BOOT_IS, "voiced": LOCKED_AS_THE_BOOT_IS, "unlocks": "voice", "coded": False,
                               "securing": "", "proves": "voice", "prompt": "", "denied": False, "attempt": 0,
                               "gated": False, "ownerOnly": False, "ownerWhy": "",
                               "asked": False, "proof": "", "keys": False, "hears": False, "keying": False,
                               "setup": False,
                               "networks": [], "network": "", "address": "", "radio": True, "looking": False,
                               "choosing": "", "about": "", "joining": "", "refused": "",
                               "step": "", "hidden": False, "online": "", "signIn": False, "portal": "",
                               "files": "", "way": "", "where": "", "qr": [], "code": "", "connected": "", "paired": 0,
                               "puck": "", "naming": False, "nameWhy": "", "user": "", "whose": "puck",
                               "documents": [], "within": "", "putOff": 0, "readNow": False, "report": "", "words": "", "handle": "", "own": False, "begun": False, "update": "", "updateSays": "", "fetching": False, "finish": False, "asleepAfter": "15 minutes", "summary": False,
                               "removing": "", "following": False, "clock": result["clock"][0], "day": result["clock"][1],
                               "picking": False, "picked": [], "many": False, "filesSay": "",
                               "late": False, "sure": False, "trouble": "", "troubleSays": "",
                               "seek": "", "sought": "", "found": 0, "foundSays": "",
                               "reading": False, "readSays": "", "readyIn": "", "readFar": 0.0, "readLater": "", "readEnding": False, "readOver": False,
                               "zone": "", "zoneIs": "", "zoneOffset": "", "region": "", "regionIs": "", "places": [],
                               "zoning": "", "zoneWhy": "", "offered": False,
                               "remembers": False, "keeping": True, "told": 0, "folder": "", "folderIs": "", "things": [],
                               "thing": "", "thingSays": "", "thingTold": "", "thingLimit": False, "everything": False,
                               "toldSays": "What you tell Aura about yourself is kept here", "toldWhy": ""}


def test_while_the_app_starts_the_ring_goes_as_far_round_as_what_is_loaded(result):
    """At first the ring is as far as it runs in the time the face took to load, and no further. How long
    that is is the machine's (0.61 s on a Mac with a load of 24, where this allowed 0.48 s and failed), so
    it is held against the time the load took there and not against a number."""
    mode, at, status = result["at_first"]
    as_far_as_it_ran = result["loaded_in"] * result["the ring ran as far in a second"]
    assert (mode, status) == ("boot", "Starting") and 0 <= at <= as_far_as_it_ran + 0.0001, \
        "the ring has run for as long as the face took to load"
    assert at <= 0.12 + 0.0001, "and is short of its first mark (0.14), which nothing has been loaded for"
    assert result["ring"] == [["boot", 0.5], ["rest", 1.0]], "Whisper is loaded, and then she has started"
    assert result["words"] == ["Getting ready to answer", ""]


FIRST = r'''
import json, sys, time
sys.path.insert(0, sys.argv[1])
from PySide6.QtCore import QTimer
from PySide6.QtGui import QGuiApplication, QImage
import screen.face
from screen.screen import Screen

app = QGuiApplication([])
began = time.monotonic()
shown = Screen(side=540, setup=False)
face = shown.view.rootObject()
def as_it_is():
    return {name: face.property(name) for name in ("mode", "starting", "drawnRound", "progress", "wake", "paging", "markAlone", "come")}
result = {"as it is made": as_it_is()}
result["the ring ran as far in a second"] = 1 / screen.face.BOOT_USUALLY_S
result["loaded_in"] = time.monotonic() - began
first = shown.view.grabWindow()

def later():
    result["a second later"] = as_it_is()
    now = shown.view.grabWindow()
    black = QImage(first.size(), QImage.Format_RGB32); black.fill(0)
    def apart(one, other, x, y):
        a, b = one.pixelColor(x, y), other.pixelColor(x, y)
        return abs(a.red() - b.red()) + abs(a.green() - b.green()) + abs(a.blue() - b.blue())
    # Where her mark is while it is alone (Face.qml: 512 across, in the middle of the face) and where it
    # stands on the page of her start (208 across, from 436 and 296), each with a little room; and the part
    # of the first that is under the page's words, where the page has nothing.
    ALONE, ON_THE_PAGE, UNDER_THE_WORDS = (278, 278, 802, 802), (430, 290, 650, 510), (278, 712, 802, 802)
    scale = first.width() / 1080
    points = [(x, y) for x in range(0, first.width(), 3) for y in range(0, first.height(), 3)]
    def count(one, other, box, inside=True):
        return sum(apart(one, other, x, y) > 40 for x, y in points
                   if inside == (box[0] * scale <= x <= box[2] * scale and box[1] * scale <= y <= box[3] * scale))
    result["at first: lit in her mark"], result["at first: lit beside it"] = count(first, black, ALONE), count(first, black, ALONE, False)
    result["at first: lit under where the page's words will be"] = count(first, black, UNDER_THE_WORDS)
    result["a second later: lit there"] = count(now, black, UNDER_THE_WORDS)
    result["a second later: lit where her mark stands on the page"] = count(now, black, ON_THE_PAGE)
    result["a second later: lit beside that"] = count(now, black, ON_THE_PAGE, False)
    print(json.dumps(result))
    app.quit()

QTimer.singleShot(1200, later)
app.exec()
'''


def test_the_first_thing_on_the_screen_is_her_start_and_not_the_face(tmp_path):
    """The user filmed a board's start on 12 December: the clock and the controls for a second, and then
    AuraVision's mark and name. The face was made as it is at rest and told of her start after, and went
    over to it as it goes from one thing to the next. It is made showing her start.

    And of her start, her mark alone (the user at the panel, 14 December, of the picture that is on the
    panel while the app is not there, which is this frame: "just show logo with no words, no ring"). Her
    name, the words and the ring come in when that frame has been shown.

    Alone the mark is large and in the middle of the face (the user at the panel, 15 December, of the same
    picture: "still image boot needs larger logo in the middle of the screen"), and it goes from there to
    its place over her name."""
    ran = run(REPO / "aura", tmp_path / "face.png", script=FIRST)
    assert ran.returncode == 0, ran.stdout + ran.stderr
    first = json.loads(ran.stdout.splitlines()[-1])
    made, later = first["as it is made"], first["a second later"]
    assert made["mode"] == "boot"
    assert made["starting"] == 1, "her start is there whole, and no clock under it"
    # As far as the ring runs in the time the face took to load there, and no further: how long that is
    # is the machine's (0.65 s on a busy Mac, where this allowed 0.48 s and failed).
    as_far_as_it_ran = first["loaded_in"] * first["the ring ran as far in a second"]
    assert made["drawnRound"] <= made["progress"] <= as_far_as_it_ran + 0.0001, \
        "and the ring begins where her start is, not whole"
    assert (made["wake"], made["paging"]) == (0, 0)
    assert later["starting"] == 1 and made["drawnRound"] <= later["drawnRound"] <= 0.12 + 0.0001, \
        "from there it only goes on, short of its first mark (0.14), which nothing has been loaded for"
    assert (made["markAlone"], made["come"]) == (True, 0) and (later["markAlone"], later["come"]) == (False, 1)
    assert first["at first: lit in her mark"] > 2000 and first["at first: lit beside it"] == 0, \
        "the first frame is her mark and nothing else: no name, no words, no ring"
    assert first["at first: lit under where the page's words will be"] > 100, "large: it reaches further down than the page's words"
    assert first["a second later: lit there"] == 0 and first["a second later: lit where her mark stands on the page"] > 400, \
        "it has gone to its place on the page, at the size it has there"
    assert first["a second later: lit beside that"] > 100, "and her name, the words and the ring have come in"


KEEPS = r'''
import json, subprocess, sys, threading, time
from pathlib import Path
sys.path.insert(0, sys.argv[1])
folder = Path(sys.argv[3]).parent
import core.config
core.config.SETTINGS_FILE = folder / "app_settings.json"   # the settings of this run, not the repo's
from PySide6.QtCore import QTimer
from PySide6.QtGui import QGuiApplication, QImage
from core.bus import bus
from core.state import state
import screen.screen
from screen.screen import Screen

ran = []                                        # the programs the screen runs, which are the board's
screen.screen.subprocess.run = lambda command, **how: ran.append(list(command))
app = QGuiApplication([])
state.load()
keeps = json.loads(sys.argv[2])
kept = folder / ".cache" / "aura" / "first_picture.png"
shown = Screen(side=540, logs=True, setup=False, keeps=kept if keeps else None)
face = shown.view.rootObject()
result = {}

# Where her mark is while it is alone (Face.qml: 512 across, in the middle of the face) and where it stands on
# the page of her start (208 across, from 436 and 296), each with a little room; and the part of the first
# that is under the page's words, where the page has nothing.
ALONE, ON_THE_PAGE, UNDER_THE_WORDS = (278, 278, 802, 802), (430, 290, 650, 510), (278, 712, 802, 802)

def apart(one, other, box=None, inside=True):
    """How many points differ: anywhere, or only in `box`, or only outside it."""
    def at(x, y):
        a, b = one.pixelColor(x, y), other.pixelColor(x, y)
        return abs(a.red() - b.red()) + abs(a.green() - b.green()) + abs(a.blue() - b.blue())
    return sum(at(x, y) > 40 for x in range(0, 1080, 3) for y in range(0, 1080, 3)
               if box is None or inside == (box[0] <= x <= box[2] and box[1] <= y <= box[3]))

def a_second_in():
    picture = QImage(str(kept))
    result["kept"], result["file"] = kept.is_file(), str(kept)
    result["beside"] = sorted(path.name for path in kept.parent.iterdir()) if kept.parent.is_dir() else []
    if result["kept"]:
        shown.picture(sys.argv[3])
        on_the_screen = QImage(sys.argv[3])
        result["size"] = [picture.width(), picture.height()]
        black = QImage(1080, 1080, QImage.Format_RGB32); black.fill(0)
        result["not black"] = apart(picture, black)
        result["not black beside her mark"] = apart(picture, black, ALONE, False)
        result["not black under where the page's words will be"] = apart(picture, black, UNDER_THE_WORDS)
        result["the screen has there"] = apart(on_the_screen, black, UNDER_THE_WORDS)
        result["the screen has where her mark stands on the page"] = apart(on_the_screen, black, ON_THE_PAGE)
        result["the screen has beside that"] = apart(on_the_screen, black, ON_THE_PAGE, False)
    result["ran while she started"] = list(ran)
    bus.emit("boot.complete")
    QTimer.singleShot(300, started)

def started():
    result["mode"] = face.property("mode")
    face.turnedTo.emit(90.0)                    # a finger turned the face, and it has come to rest
    QTimer.singleShot(100, turned)

def turned():
    result["turned"] = [state.face_turned, kept.is_file(), list(ran)]
    bus.emit("shutdown.tick", secs_left=1, of=10)
    QTimer.singleShot(200, counting)

def counting():
    result["counting"] = [face.property("mode"), list(ran)]
    bus.emit("restart.execute" if keeps == "restart" else "shutdown.execute")
    QTimer.singleShot(200, going)

def going():
    result["going"] = [face.property("mode"), list(ran)]
    bus.emit("shutdown.execute")
    QTimer.singleShot(200, gone)

def gone():
    result["gone"] = list(ran)
    print("[test] From here on it is the test that has pictures kept", flush=True)
    # A picture that cannot be written is said, and nothing more comes of it.
    screen.screen.keep(QImage(4, 4, QImage.Format_RGB32), Path("/dev/null/screen/first_picture.png"))
    result["after one that could not be written"] = list(ran)
    # One that cannot be painted behind the window is kept all the same, and that is said: a machine that
    # has no such program (this one, without the stand-in), and a program that falls over.
    def no_such_program(command, **how):
        raise FileNotFoundError(2, "No such file or directory", command[0])
    screen.screen.subprocess.run = no_such_program
    screen.screen.keep(QImage(4, 4, QImage.Format_RGB32), folder / "no_program.png", logs=True)
    screen.screen.subprocess.run = lambda command, **how: subprocess.CompletedProcess(command, 1)
    screen.screen.keep(QImage(4, 4, QImage.Format_RGB32), folder / "falls_over.png", logs=True)
    result["kept though not painted"] = [(folder / name).is_file() for name in ("no_program.png", "falls_over.png")]
    print(json.dumps(result))
    app.quit()

QTimer.singleShot(1000, a_second_in)
app.exec()
'''


@pytest.fixture(scope="module", params=["shutdown", "restart"])
def kept(request, tmp_path_factory):
    ran = run(REPO / "aura", tmp_path_factory.mktemp("kept") / "face.png", events=request.param, script=KEEPS)
    assert ran.returncode == 0, ran.stdout + ran.stderr
    return {**json.loads(ran.stdout.splitlines()[-1]), "log": ran.stdout}


def test_the_first_picture_of_her_start_is_kept_as_the_screen_has_it(kept):
    """The user at the panel, 14 December: "can our logo appear after the nvidia logo at least? black screen
    up for a long time before app boot page shows", and of what it is to be: "The look of the app's own
    boot page, so it seems to be there already". The session paints the file at the next start."""
    assert kept["kept"] and kept["size"] == [1080, 1080], "the panel's size, whatever the window is"
    assert kept["beside"] == ["first_picture.png"], "written beside itself and put in place, and nothing left"
    assert "[screen] The first picture of her start is kept for the next start of the board" in kept["log"]


def test_the_picture_that_is_kept_is_her_mark_alone_large_and_in_the_middle(kept):
    """The user at the panel, 14 December, 23:49, of the 23 seconds an update took: "change boot screen from
    the boot scplash with loading ring and getting ready to answer yo jus the logo with auravision letters,
    when its the same, it looks like its frozen", and then: "just show logo with no words, no ring". The
    picture had her mark, her name, "Starting" and the ring at its beginning: a page on which something
    moves, standing still. It is the page's first frame, which is the mark and nothing else.

    And on 15 December, of the picture that was then her mark as the page has it, 208 across over where her
    name comes: "still image boot needs larger logo in the middle of the screen"."""
    assert kept["not black"] > 8000, "her mark is in it, large (as the page has it, it was under 3500)"
    assert kept["not black beside her mark"] == 0, "in the middle, and nothing else: no name, no words, no ring"
    assert kept["not black under where the page's words will be"] > 500 and kept["the screen has there"] == 0, \
        "a second on, the mark has gone from there"
    assert kept["the screen has where her mark stands on the page"] > 1500, "to its place on the page"
    assert kept["the screen has beside that"] > 400, "with her name, the words and the ring come in round it"


def test_the_picture_is_painted_behind_the_window_when_it_has_been_kept(kept):
    """What the session painted at its start is the picture of the start before, and it stays behind the
    window until the board is next started: after an update that changes the picture, every restart of
    the app until then would still show the old one. The app paints the new one there, as the session would."""
    assert kept["ran while she started"] == [["xsetbg", "-center", kept["file"], "-border", "black"]]
    assert "[screen] It is behind her window from now on (painted in " in kept["log"]
    assert kept["after one that could not be written"] == kept["gone"], "nothing is painted of a picture that was not written"
    assert kept["kept though not painted"] == [True, True]
    assert "[screen] It was NOT painted behind her window ([Errno 2] No such file or directory: 'xsetbg'): " \
           "what is there is as the session left it" in kept["log"]
    assert "[screen] It was NOT painted behind her window (xsetbg ended with 1)" in kept["log"]


def test_a_face_that_is_turned_has_no_picture_of_her_start_any_more(kept):
    """It has her mark as it was turned before: painted at the next start, the mark would be seen to jump
    round when the window comes. That start is black, as every start was, and keeps a new one. What is
    behind the window is painted black there and then: it is what is seen if the app is started again."""
    assert kept["mode"] == "rest"
    assert kept["turned"] == [90.0, False, kept["ran while she started"] + [["xsetroot", "-solid", "black"]]]


def test_when_the_power_is_to_go_what_is_behind_the_window_is_painted_black(kept):
    """The app ends the moment it has asked for the power to go or the board to start again, and its window
    with it: the picture of her start would be on the panel from then until the board is down."""
    before = kept["turned"][2]
    assert kept["counting"] == ["shutdown", before], "not while it can still be called off"
    assert kept["going"] == ["off", before + [["xsetroot", "-solid", "black"]]]
    assert kept["gone"] == before + [["xsetroot", "-solid", "black"]], "once"
    assert "[screen] The first picture of her start was NOT kept (/dev/null/screen/first_picture.png)" in kept["log"]


def test_a_screen_that_is_given_no_file_keeps_no_picture_and_paints_nothing(tmp_path):
    """The simulation's screen and the tools' are made so: only the app's own keeps one."""
    ran = run(REPO / "aura", tmp_path / "face.png", events=None, script=KEEPS)
    assert ran.returncode == 0, ran.stdout + ran.stderr
    without = json.loads(ran.stdout.splitlines()[-1])
    assert without["kept"] is False and without["beside"] == []
    assert without["going"] == ["off", []] and without["gone"] == []
    assert "first picture of her start is kept" not in ran.stdout.split("[test] From here on")[0]


def test_the_app_has_its_screen_keep_the_picture_where_the_session_looks_for_it():
    """In the account's own folder, which the session and the app's unit both have as HOME. Not in data/:
    it is nothing of the user's, and a reset, an update and a deploy leave it where it is."""
    assert 'Screen(logs=True, keeps=os.path.expanduser("~/.cache/aura/first_picture.png"))' in (REPO / "aura" / "aura.py").read_text()
    assert 'FIRST_PICTURE="$HOME/.cache/aura/first_picture.png"' in (REPO / "boot" / "aura_session.sh").read_text()
    assert 'Environment="HOME=@AURA_HOME@"' in (REPO / "setup" / "units" / "aura4.service.in").read_text()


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
    """Either of two moments five seconds apart, with the reading of the face between them: read in one
    minute and compared with the next, this failed once (the lead's run of 14 December, '7:11' and '7:12')."""
    assert result["clock"] in result["now"]
    assert len(result["now"]) == 2 and all(len(moment) == 2 for moment in result["now"])


def test_a_picture_of_the_face_is_the_size_of_the_panel_whatever_the_window_is(result):
    """And the time it took to take is not counted as a wait between two frames."""
    assert result["picture"] == [1080, 1080, 0]


def test_the_frames_are_counted_from_the_last_time_it_was_asked(result):
    first, again = result["drawn"], result["drawn_again"]
    assert first["frames"] > 10 and first["seconds"] > 0.5 and first["longest_wait_ms"] > 0
    assert again["frames"] <= 1 and again["seconds"] < 0.2


HELD_UP = r'''
import json, sys, time
sys.path.insert(0, sys.argv[1])
from PySide6.QtCore import QTimer
from PySide6.QtGui import QGuiApplication
from screen.screen import Screen

app = QGuiApplication([])
shown = Screen(side=540, setup=False)
result = {}
def hold_it_up():
    time.sleep(0.3)                             # Qt's thread, and with it the next frame, for so long
    QTimer.singleShot(500, done)
def done():
    result["after"] = shown.drawn()
    print(json.dumps(result))
    app.quit()
QTimer.singleShot(500, shown.drawn)           # counted from here: the frames of the start are not these
QTimer.singleShot(800, hold_it_up)
app.exec()
'''


def test_a_frame_that_was_held_up_is_counted_as_long_as_it_was_held_up(tmp_path):
    ran = run(REPO / "aura", tmp_path / "face.png", script=HELD_UP)
    assert ran.returncode == 0, ran.stdout + ran.stderr
    after = json.loads(ran.stdout.splitlines()[-1])["after"]
    assert 280 <= after["longest_wait_ms"] < 1000
    assert [ms for _, ms in after["waits"] if ms >= 280] == [after["longest_wait_ms"]], "once, with when it ended"


def test_a_wait_between_two_frames_is_not_counted_with_the_boards_clock():
    """The network sets that clock a few seconds after a start from power off, and the minutes it was put
    forward were the longest wait between two frames (the Orin NX's log, 12 December: 1619.69 s). No test
    can set the clock, so this reads how the face counts: with the animation's time for the frame, and the
    board's clock (Date.now) for when, never one of its readings less another."""
    counts = re.search(r"FrameAnimation \{.*?\n    \}\n", (REPO / "aura" / "screen" / "Face.qml").read_text(), re.S).group(0)
    assert "const waited = 1000 * frameTime" in counts
    assert not re.search(r"(Date\.now\(\)|now|lastFrame)\s*-|-\s*(Date\.now\(\)|now\b|face\.lastFrame)", counts)


def test_a_tap_on_the_mute_control_mutes_and_the_next_unmutes(result):
    """The tap goes on the bus, where the listener, the LLM client and the speaker hear it, and the face too.
    A tap beside the controls does nothing."""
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
shown = Screen(side=540, setup=False)
face = shown.view.rootObject()
heard, touches, result = [], [], {}
for event in ("sleep.wake", "shutdown.abort", "shutdown.begin", "shutdown.execute", "mute.toggled"):
    bus.on(event, lambda event=event, **_: heard.append(event))
bus.on("screen.touched", lambda **_: touches.append(1))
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
                        "page": face.property("page"), "touches": len(touches),
                        "heard": list(heard), "said": list(Speaker.said)}
    QTimer.singleShot(about[0] if what == "wait" else 200, lambda: step(rest))

QTimer.singleShot(0, lambda: step(json.loads(sys.argv[2])))
app.exec()
'''
ON_THE_MUTE_CONTROL, BESIDE_THE_CONTROLS = THE_MUTE_CONTROL, (540, 500)


@pytest.fixture(scope="module")
def away(tmp_path_factory):
    """The screen with the app's own count of the seconds to shutting down, through a sleep and two counts."""
    ran = run(REPO / "aura", tmp_path_factory.mktemp("away") / "face.png", script=AWAY, events=[
        ["the app says", "boot.complete"],
        ["tap", *BESIDE_THE_CONTROLS], ["at rest"],
        ["tap", *BESIDE_THE_CONTROLS], ["again at once"],
        ["wait", 1100], ["tap", *BESIDE_THE_CONTROLS], ["after a second"],
        ["the app says", "sleep.begin"], ["asleep"],
        ["tap", *ON_THE_MUTE_CONTROL], ["woken"],
        ["tap", *THE_SETTINGS_CONTROL], ["the settings"],
        ["the app says", "sleep.begin"], ["asleep, the page gone"],
        ["tap", 540, 668], ["woken where a row was"],
        ["a second lasts", 30], ["the app says", "shutdown.begin"], ["shutting down"],
        ["tap", *ON_THE_MUTE_CONTROL], ["called off"],
        ["a second lasts", 0.01], ["the app says", "shutdown.begin"], ["wait", 1500], ["off"],
        ["tap", *BESIDE_THE_CONTROLS], ["the app says", "sleep.wake"], ["still off"],
    ])
    assert ran.returncode == 0, ran.stdout + ran.stderr
    return json.loads(ran.stdout.splitlines()[-1])


def test_a_tap_on_the_face_at_rest_where_there_is_no_control_does_nothing(away):
    assert away["at rest"] == {"mode": "rest", "seconds": 0, "page": "", "touches": 1, "heard": [], "said": []}


def test_a_finger_is_said_once_a_second_however_often_it_touches(away):
    assert away["again at once"]["touches"] == 1
    assert away["after a second"]["touches"] == 2


def test_asleep_a_tap_anywhere_wakes_her_and_no_control_is_tapped_with_it(away):
    assert away["asleep"]["mode"] == "asleep" and away["asleep"]["heard"] == []
    assert away["woken"]["mode"] == "rest" and away["woken"]["heard"] == ["sleep.wake"]
    assert away["the settings"]["page"] == "settings"
    gone, woken = away["asleep, the page gone"], away["woken where a row was"]
    assert (gone["mode"], gone["page"]) == ("asleep", "")
    assert woken["mode"] == "rest" and woken["page"] == "", "the row that opens the Power page was there"


def test_while_she_counts_the_seconds_to_shutting_down_a_tap_anywhere_calls_it_off(away):
    counting, called_off = away["shutting down"], away["called off"]
    assert (counting["mode"], counting["seconds"]) == ("shutdown", 10)
    assert counting["said"] == ["Shutting down in ten seconds. Tap the screen to cancel."]
    assert called_off["heard"] == ["sleep.wake", "sleep.wake", "shutdown.begin", "shutdown.abort"], "and the mute control under the finger is not tapped"
    assert (called_off["mode"], called_off["seconds"]) == ("rest", 0)
    assert called_off["said"][-1] == "Shutdown cancelled."


def test_when_the_seconds_are_over_the_face_is_dark_and_a_tap_does_nothing(away):
    assert away["off"]["mode"] == "off" and away["off"]["heard"][-1] == "shutdown.execute"
    assert away["off"]["said"][-1] == "Goodbye."
    assert away["still off"]["mode"] == "off"
    assert away["still off"]["heard"] == away["off"]["heard"] + ["sleep.wake"], "the tap put nothing on the bus"


SETTINGS = r'''
import json, os, sys, time
from pathlib import Path
sys.path.insert(0, sys.argv[1])
folder = Path(sys.argv[3]).parent
import core.config
core.config.SETTINGS_FILE = folder / "app_settings.json"   # the settings of this run, not the repo's
(folder / "amixer").write_text('#!/bin/sh\necho "$*" >> "$(dirname "$0")/asked"\n')
(folder / "amixer").chmod(0o755)
os.environ["PATH"] = f"{folder}{os.pathsep}{os.environ['PATH']}"
from PySide6.QtCore import QObject, QPointF, QTimer, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest
from core.bus import bus
from core.state import state
from dialog import shutdown
import screen.face
from screen.screen import Screen
from speech.volume import Volume, level as she_is_at

class Speaker:
    said = []
    def enqueue(self, text): self.said.append(text)
    def is_playing(self): return False
    def interrupt(self): pass

app = QGuiApplication([])
state.load()
state.volume = 60                               # what the user left it at
volume = Volume()
shutdown.Shutdown(Speaker())
shutdown.SECOND_S = 30
shown = Screen(side=540, setup=False)
face = shown.view.rootObject()
slider = face.findChild(QObject, "volume")
heard, result = [], {}
for event in ("volume.set", "shutdown.begin", "shutdown.abort", "shutdown.called_off", "mute.toggled", "sleep.wake",
              "sleep.ask", "restart.begin"):
    bus.on(event, lambda event=event, **said: heard.append([event, *said.values()]))

def at(x, y):                                   # a place on the face; the window is half the face's size
    return (QPointF(x, y) / 2).toPoint()

def step(steps):
    if not steps:
        print(json.dumps(result))
        app.quit()
        return
    (what, *about), *rest = steps
    if what == "the app says":
        bus.emit(about[0], **(about[1] if len(about) > 1 else {}))
    elif what == "the volume does not answer":
        bus.off("volume.set", volume._on_set)
    elif what == "a page stays":
        screen.face.PAGE_STAYS_S = about[0]
    elif what == "the sound page stays":
        screen.face.SOUND_STAYS_S = about[0]
    elif what == "tap":                         # at one place, or at several, a frame apart
        places = about if isinstance(about[0], list) else [about]
        for again, place in enumerate(places):
            if again:
                QTest.qWait(40)                 # a frame, as a busy machine draws between two taps
            QTest.mouseClick(shown.view, Qt.LeftButton, Qt.NoModifier, at(*place))
        result["the page as the tap ends"] = face.property("page")
    elif what == "drag":                        # up or down the volume, from one place to another, and let go
        (x, y), to = about[0], about[1][1]
        QTest.mousePress(shown.view, Qt.LeftButton, Qt.NoModifier, at(x, y))
        for along in range(y, to, 12 if to > y else -12):
            QTest.mouseMove(shown.view, at(x, along))
        QTest.mouseMove(shown.view, at(*about[1]))
        QTest.mouseRelease(shown.view, Qt.LeftButton, Qt.NoModifier, at(*about[1]))
    elif what != "wait":
        result[what] = {"mode": face.property("mode"), "page": face.property("page"), "following": face.property("following"),
                        "volume": face.property("volume"),
                        "page_as_the_tap_ended": result.get("the page as the tap ends"),
                        "slider": slider.property("shown"), "seconds": face.property("seconds"),
                        "restarting": face.property("restarting"),
                        "figures": [figures.property("text") for figures in slider.findChildren(QObject, "figures")],
                        "light": slider.findChild(QObject, "light").property("height"),
                        "heard": list(heard), "said": list(Speaker.said), "kept": state.volume,
                        "she_is_at": she_is_at()}        # the level sounds are played at (speech/volume.py)
        heard.clear()
    QTimer.singleShot(about[0] if what == "wait" else 300, lambda: step(rest))

QTimer.singleShot(0, lambda: step(json.loads(sys.argv[2])))
app.exec()
'''
# The rows of the settings and of the Power page are 640 wide from 220 and 100 high, the first from 288.
GENERAL_ROW, POWER_ROW = (540, 338), (540, 668)
SLEEP, RESTART, SHUT_DOWN = (540, 338), (540, 448), (540, 558)
BACK, BESIDE_THE_ROWS, BESIDE_THE_VOLUME = (540, 830), (130, 600), (300, 500)


def on_the_volume(level):
    '''Where on the face the volume's glass shows `level`: it is upright, 520 high, with its foot at 752.'''
    return 540, 752 - round(5.2 * level)


@pytest.fixture(scope="module")
def settings(tmp_path_factory):
    '''The screen with the app's volume and its count of the seconds to shutting down: the sound page opened
    and the volume moved, the settings opened and closed in each way there is, and what the Power page asks for.'''
    ran = run(REPO / "aura", tmp_path_factory.mktemp("settings") / "face.png", script=SETTINGS, events=[
        ["the app says", "boot.complete"], ["at rest"],
        ["tap", *THE_SOUND_CONTROL], ["opened"],
        ["tap", *on_the_volume(40)], ["tapped at 40"],
        ["drag", on_the_volume(40), on_the_volume(80)], ["dragged to 80"],
        ["drag", on_the_volume(80), (540, 150)], ["dragged off its top"],
        ["drag", on_the_volume(98), (540, 860)], ["dragged off its foot"],
        ["tap", *on_the_volume(23)], ["tapped between two steps"],
        ["the app says", "volume.changed", {"level": 55}], ["told by the app"],
        ["tap", *BESIDE_THE_VOLUME], ["tapped beside the volume"],
        ["tap", *BACK], ["back from the sound"],
        ["tap", *THE_SETTINGS_CONTROL], ["the settings"],
        ["tap", *BESIDE_THE_ROWS], ["tapped beside the rows"],
        ["tap", *BACK], ["back"],
        # While the page is still coming a tap on it does nothing, and once it has gone what was on it is not tapped.
        ["tap", THE_SETTINGS_CONTROL, BACK], ["tapped again as it opened"],
        ["tap", BACK, GENERAL_ROW], ["tapped again as it closed"],
        ["tap", *THE_SETTINGS_CONTROL],
        ["the app says", "listener.follow_up", {"open": True}], ["listening with the page open"],
        ["the app says", "listener.state", {"state": "listening"}], ["a reply does not close it"],
        ["the app says", "listener.follow_up", {"open": False}],
        ["the app says", "listener.state", {"state": "waiting"}], ["she has stopped"],
        ["the app says", "listener.state", {"state": "listening"}],
        ["the app says", "listener.wake"], ["the wake phrase"],
        ["the app says", "listener.state", {"state": "waiting"}],
        # The Power page: sleep is asked of the app, and a restart and shutting down begin the count.
        ["tap", *THE_SETTINGS_CONTROL], ["tap", *POWER_ROW], ["the power page"],
        ["tap", *SLEEP], ["sleep tapped"],
        ["tap", *RESTART], ["restart tapped"],
        ["tap", *BESIDE_THE_ROWS], ["the restart called off"],
        ["tap", *THE_SETTINGS_CONTROL], ["tap", *POWER_ROW],
        ["tap", *SHUT_DOWN], ["shut down tapped"],
        ["tap", *BESIDE_THE_ROWS], ["called off"],
        # A page nobody touches closes; a tap beside its rows keeps it that much longer.
        ["a page stays", 3], ["tap", *THE_SETTINGS_CONTROL], ["wait", 1800],
        ["tap", *BESIDE_THE_ROWS], ["wait", 1800], ["kept open by a tap"],
        ["wait", 4000], ["left alone"],
        # The sound page closes sooner; a drag along the volume keeps it.
        ["the sound page stays", 2], ["tap", *THE_SOUND_CONTROL], ["wait", 1200],
        ["drag", on_the_volume(55), on_the_volume(70)], ["wait", 1200], ["kept open by a drag"],
        ["wait", 2500], ["the sound page left alone"],
        ["the volume does not answer"], ["tap", *THE_SOUND_CONTROL], ["tap", *on_the_volume(35)], ["not answered"],
    ])
    assert ran.returncode == 0, ran.stdout + ran.stderr
    return json.loads(ran.stdout.splitlines()[-1])


def test_the_sound_control_opens_the_volume_as_the_user_left_it(settings):
    assert settings["at rest"]["page"] == "" and settings["at rest"]["she_is_at"] == 60
    opened = settings["opened"]
    assert (opened["page"], opened["volume"], opened["slider"], opened["mode"]) == ("sound", 60, 60, "rest")
    assert opened["page_as_the_tap_ended"] == "sound", "at the tap, not when the face is next looked at"
    assert opened["heard"] == [], "opening it puts nothing on the bus"


def test_a_tap_on_the_volume_sets_it_there_for_what_is_played_and_on_the_page(settings):
    tapped = settings["tapped at 40"]
    assert tapped["heard"] == [["volume.set", 40]]
    assert (tapped["volume"], tapped["slider"], tapped["she_is_at"], tapped["kept"]) == (40, 40, 40, 40)


def test_a_finger_dragged_up_the_volume_sets_each_step_it_comes_to(settings):
    dragged = settings["dragged to 80"]
    assert dragged["heard"] == [["volume.set", level] for level in range(45, 85, 5)]
    assert (dragged["volume"], dragged["slider"], dragged["she_is_at"], dragged["kept"]) == (80, 80, 80, 80)


def test_a_finger_dragged_past_an_end_of_the_volume_leaves_it_at_that_end(settings):
    top, foot = settings["dragged off its top"], settings["dragged off its foot"]
    assert top["heard"][-1] == ["volume.set", 100] and (top["slider"], top["she_is_at"], top["kept"]) == (100, 100, 100)
    assert foot["heard"][-1] == ["volume.set", 0] and (foot["slider"], foot["she_is_at"], foot["kept"]) == (0, 0, 0)
    assert all(0 <= level <= 100 and level % 5 == 0 for _, level in top["heard"] + foot["heard"])
    assert (top["page"], foot["page"]) == ("sound", "sound"), "let go over the back control, it is not tapped"


def test_the_volume_goes_in_steps_of_five(settings):
    assert settings["tapped between two steps"]["heard"] == [["volume.set", 25]]
    assert settings["tapped between two steps"]["slider"] == 25


def test_the_volume_shows_a_level_the_app_set(settings):
    told = settings["told by the app"]
    assert (told["volume"], told["slider"], told["heard"]) == (55, 55, [])
    assert told["figures"] == ["55%", "55%"] and round(told["light"]) == 286, "55 hundredths of its 520, in white on the dark part and dark on the light"


def test_the_volume_is_where_the_finger_put_it_before_the_app_has_answered(settings):
    """The app answers at once, a moment later. Here it never does, so that moment can be looked at."""
    waiting = settings["not answered"]
    assert waiting["heard"] == [["volume.set", 35]] and waiting["volume"] == 70, "the app has not said so"
    assert waiting["slider"] == 35 and waiting["figures"] == ["35%", "35%"] and round(waiting["light"]) == 182


def test_a_tap_beside_the_volume_does_nothing_and_back_closes_the_page(settings):
    beside, back = settings["tapped beside the volume"], settings["back from the sound"]
    assert (beside["page"], beside["heard"], beside["slider"]) == ("sound", [], 55)
    assert (back["page"], back["heard"], back["volume"]) == ("", [], 55)


def test_the_sound_page_closes_a_few_seconds_after_it_was_last_moved(settings):
    """It is moved and left. Here it stays two seconds, where the app has it stay five."""
    kept, left = settings["kept open by a drag"], settings["the sound page left alone"]
    assert (kept["page"], kept["volume"]) == ("sound", 70), "2.4 s after it was opened, 1.2 s after the drag"
    assert left["page"] == ""


def test_the_settings_control_opens_the_settings(settings):
    opened = settings["the settings"]
    assert (opened["page"], opened["page_as_the_tap_ended"], opened["heard"]) == ("settings", "settings", [])


def test_a_tap_beside_the_rows_of_the_settings_does_nothing(settings):
    beside = settings["tapped beside the rows"]
    assert (beside["page"], beside["heard"]) == ("settings", [])


def test_back_closes_the_settings_and_nothing_else_is_tapped(settings):
    assert settings["back"]["page"] == "" and settings["back"]["heard"] == []
    assert settings["back"]["page_as_the_tap_ended"] == ""


def test_while_the_settings_come_and_go_a_second_tap_does_nothing(settings):
    """A second tap while the page is still coming does not close it.
    Once it has gone, a tap where its first row was opens nothing."""
    opening, closing = settings["tapped again as it opened"], settings["tapped again as it closed"]
    assert (opening["page"], opening["heard"]) == ("settings", []), "a tap while the page is still coming does nothing"
    assert (closing["page"], closing["heard"]) == ("", []), "nor does a row, once it has gone"


def test_the_five_seconds_after_an_answer_do_not_close_the_settings(settings):
    listening, reply, stopped = (settings["listening with the page open"], settings["a reply does not close it"],
                                 settings["she has stopped"])
    assert (listening["page"], listening["following"]) == ("settings", True)
    assert (reply["page"], reply["mode"]) == ("settings", "listening"), "a reply beginning is not the wake phrase"
    assert (stopped["page"], stopped["following"], stopped["mode"]) == ("settings", False, "rest")


def test_the_wake_phrase_closes_the_settings(settings):
    assert (settings["the wake phrase"]["page"], settings["the wake phrase"]["mode"]) == ("", "listening")


def test_the_last_row_of_the_settings_opens_the_power_page(settings):
    assert (settings["the power page"]["page"], settings["the power page"]["heard"]) == ("power", [])


def test_sleep_on_the_power_page_is_asked_of_the_app(settings):
    """The conversation puts her to sleep and says so; it is not here, and until it does the page is as it was."""
    asleep = settings["sleep tapped"]
    assert (asleep["heard"], asleep["page"], asleep["mode"]) == ([["sleep.ask"]], "power", "rest")


def test_restart_on_the_power_page_begins_the_count_to_a_restart_and_a_tap_calls_it_off(settings):
    """The app counts to it as to shutting down (dialog/shutdown.py, which is here), and the face says which."""
    again, called_off = settings["restart tapped"], settings["the restart called off"]
    assert again["heard"] == [["restart.begin"]], "the tap that began it did not call it off as well"
    assert (again["mode"], again["seconds"], again["page"], again["restarting"]) == ("shutdown", 10, "", True)
    assert again["said"] == ["Restarting in ten seconds. Tap the screen to cancel."]
    assert sorted(called_off["heard"]) == [["shutdown.abort"], ["shutdown.called_off"]]
    assert (called_off["mode"], called_off["page"]) == ("rest", ""), "the face is back, not the page"


def test_shut_down_on_the_power_page_begins_the_count_and_a_tap_calls_it_off(settings):
    counting, called_off = settings["shut down tapped"], settings["called off"]
    assert counting["heard"] == [["shutdown.begin"]], "the tap that began it did not call it off as well"
    assert (counting["mode"], counting["seconds"], counting["page"]) == ("shutdown", 10, "")
    assert counting["said"][-1] == "Shutting down in ten seconds. Tap the screen to cancel." and counting["restarting"] is False
    assert sorted(called_off["heard"]) == [["shutdown.abort"], ["shutdown.called_off"]]
    assert (called_off["mode"], called_off["page"]) == ("rest", ""), "the face is back, not the page"


def test_the_settings_close_by_themselves_unless_they_are_touched(settings):
    assert settings["kept open by a tap"]["page"] == "settings", "3.6 s after it was opened, 1.8 s after the tap"
    assert settings["kept open by a tap"]["heard"] == [], "the tap did nothing else"
    assert settings["left alone"]["page"] == ""


WIFI = r'''
import json, os, sys, time, traceback
from pathlib import Path
sys.path.insert(0, sys.argv[1])
folder = Path(sys.argv[3]).parent
# In nmcli's place: the networks of the street are in `street` ("strength:security:name" each), the one the
# device is on in `joined`. It joins the one without a password, and any with the password plum-tree-42.
# The Wi-Fi is switched off while `radio` says "disabled", and the device is on a cable while there is a `cable`.
(folder / "nmcli").write_text("""#!/bin/sh
here="$(dirname "$0")"
echo "$*" >> "$here/asked"
joined="$(cat "$here/joined" 2>/dev/null)"
case "$*" in
"radio wifi")
    cat "$here/radio" 2>/dev/null || echo enabled ;;
"radio wifi on")
    echo enabled > "$here/radio" ;;
"radio wifi off")
    echo disabled > "$here/radio"; rm -f "$here/joined" ;;
*"device wifi list"*)
    while read -r line; do
        if [ "${line##*:}" = "$joined" ]; then echo "yes:$line"; else echo "no:$line"; fi
    done < "$here/street" ;;
*"device show"*)
    if [ -e "$here/cable" ]; then
        printf 'GENERAL.TYPE:ethernet\\nGENERAL.STATE:100 (connected)\\nGENERAL.CONNECTION:Wired connection 1\\nIP4.ADDRESS[1]:10.0.0.7/24\\n\\n'
    fi
    if [ -n "$joined" ]; then
        printf 'GENERAL.TYPE:wifi\\nGENERAL.STATE:100 (connected)\\nGENERAL.CONNECTION:%s\\nIP4.ADDRESS[1]:192.168.1.20/24\\n' "$joined"
    fi ;;
*"connection delete id"*)
    if [ "$4" = "$joined" ]; then rm "$here/joined"; fi ;;
"networking connectivity check")
    echo full ;;
*"device wifi connect"*)
    sleep "$(cat "$here/joining_takes")"
    if [ "$6" = AlderGuest ] || [ "$8" = plum-tree-42 ]; then
        echo "$6" > "$here/joined"
    else        # as the boards' nmcli (1.36.6) says a wrong password: where its answer goes, and it ends with 0
        echo "Error: Connection activation failed: (7) Secrets were required, but not provided."
    fi ;;
esac
""")
(folder / "nmcli").chmod(0o755)
(folder / "street").write_text("")
(folder / "joining_takes").write_text("0")
os.environ["PATH"] = f"{folder}{os.pathsep}{os.environ['PATH']}"
from PySide6.QtCore import QObject, QPoint, QPointF, QTimer, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest
from core.bus import bus
from device import upload
from device.pairing import Pairing
from device.wifi import Wifi
import screen.face
from screen.screen import Screen

app = QGuiApplication([])
Wifi()
# The upload page's answer to the files page, with the address and the documents the test says. Each
# document is a file in a folder, as on the device, and is listed while its file is there.
about_the_files = {"address": "", "documents": []}
upload.own_address = lambda: about_the_files["address"]
pairing = Pairing(folder / "upload_sessions.json")
input_dir = folder / "input"
input_dir.mkdir()
upload.tell_the_screen(lambda: [document for document in about_the_files["documents"] if (input_dir / document["name"]).is_file()],
                       pairing, input_dir)
shown = Screen(side=540, setup=False)
face = shown.view.rootObject()
heard, result = [], {}
for event in ("wifi.look", "wifi.join", "wifi.forget", "wifi.switch", "files.look", "files.opened", "files.closed", "files.forget",
              "files.remove", "mute.toggled", "shutdown.begin", "volume.set", "user.named"):
    bus.on(event, lambda event=event, **said: heard.append([event, *said.values()]))

def on_the_face(item=None):
    """Everything that is shown on the face now. (The rows of a list and the keys of a row are made as they
    are needed, and are found only by going through what is drawn.)"""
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

def tap(name):
    item = the(name)
    QTest.mouseClick(shown.view, Qt.LeftButton, Qt.NoModifier,
                     item.mapToScene(QPointF(item.property("width") / 2, item.property("height") / 2)).toPoint())

def placed(name):
    """A new row's keys all sit in the corner until the next frame, and a click then lands on the last
    of them. Wait until that one has been given its place."""
    for _ in range(40):
        there = [item for item in on_the_face() if item.objectName() == name]
        if there and any(k.property("x") > 1 for k in there[0].parentItem().childItems()):
            return
        QTest.qWait(16)
    raise AssertionError(f"{name} was not in its place")

def type_it(text):
    """With the keys, as a finger would: the capitals' key before a capital, and the other keys for a sign."""
    for sign in text:
        if (sign.isalnum() or sign == " ") == the("keys").property("signs"):
            tap("key signs")
            placed("key space" if sign == " " else "key " + sign.lower())
        if sign.isupper():
            tap("key capital")
        tap("key space" if sign == " " else "key " + sign.lower())

def words(name):
    there = [item for item in on_the_face() if item.objectName() == name]
    return there[0].property("text") if there else None

def said_on(page, name, item=None, within=False):
    """The words of something on a page of the face, by the page's kind ("WifiPage"), seen or not."""
    for child in QQuickItem.childItems(item or face):
        inside = within or child.metaObject().className().startswith(page + "_QMLTYPE")
        if inside and child.objectName() == name:
            return child.property("text")
        found = said_on(page, name, child, inside)
        if found is not None:
            return found
    return None

def reach(begins, rounding):
    """How far from the middle of the face the things whose names begin so reach, in the face's own
    measure (the window is half its size): the furthest point of their rounded corners."""
    furthest = 0
    for item in on_the_face():
        if item.objectName().startswith(begins):
            w, h = item.property("width"), item.property("height")
            for x, y in ((rounding, rounding), (w - rounding, rounding), (rounding, h - rounding), (w - rounding, h - rounding)):
                at = item.mapToScene(QPointF(x, y)) * 2 - QPointF(540, 540)
                furthest = max(furthest, (at.x() ** 2 + at.y() ** 2) ** 0.5 + rounding)
    return round(furthest)

def step(steps):
    try:                                        # Qt goes on after an error in what it called: it has to end the run here
        take(steps)
    except Exception:
        traceback.print_exc()
        print(json.dumps(result, indent=1), file=sys.stderr)
        os._exit(1)

def take(steps):
    if not steps:
        print(json.dumps(result))
        app.quit()
        return
    (what, *about), *rest = steps
    if what == "the app says":
        bus.emit(about[0], **(about[1] if len(about) > 1 else {}))
    elif what == "a page stays":
        screen.face.PAGE_STAYS_S = about[0]
    elif what == "the networks are looked for every":
        screen.face.WIFI_LOOKS_EVERY_S = about[0]
    elif what == "joining takes":
        (folder / "joining_takes").write_text(str(about[0]))
    elif what == "the files are":                # the device's address, and the documents as the app lists them
        about_the_files["address"], about_the_files["documents"] = about
        for document in about[1]:
            (input_dir / document["name"]).write_text("")
    elif what == "a phone scans the code":      # as the upload page does when the address in the QR code is asked for
        result["let in"] = bool(pairing.take_key(pairing.shown()["key"]))
    elif what == "a cable is in":
        (folder / "cable").write_text("")
    elif what == "the street is":
        (folder / "street").write_text("".join(network + "\n" for network in about))
    elif what == "tap":
        tap(about[0])
        # What the pages say at once, before the app has answered. (A page that is coming is not yet seen: the
        # Wi-Fi page comes over frames, also from the settings, so its line is read off it whether it is or not.)
        result["as the tap ends"] = [said_on("WifiPage", "standing"), face.findChild(QObject, "wifi").findChild(QObject, "detail").property("text")]
    elif what == "type":
        type_it(about[0])
    elif what == "slide the room":               # the knob, from the left of the track to the right
        knob = the("knob")
        track = knob.parentItem()
        start = knob.mapToScene(QPointF(knob.width() / 2, knob.height() / 2)).toPoint()
        end = track.mapToScene(QPointF(track.width() - 8, track.height() / 2)).toPoint()
        QTest.mousePress(shown.view, Qt.LeftButton, Qt.NoModifier, start)
        for moved in range(1, 11):
            QTest.mouseMove(shown.view, start + QPoint((end.x() - start.x()) * moved // 10,
                                                       (end.y() - start.y()) * moved // 10), 16)
        QTest.mouseRelease(shown.view, Qt.LeftButton, Qt.NoModifier, end, 16)
    elif what == "move the list":                # a finger put on it, moved up, and lifted
        middle = the("list").mapToScene(QPointF(360, 190)).toPoint()
        QTest.mousePress(shown.view, Qt.LeftButton, Qt.NoModifier, middle)
        for moved in range(4, 64, 4):
            QTest.mouseMove(shown.view, middle - QPoint(0, moved), 10)
        QTest.mouseRelease(shown.view, Qt.LeftButton, Qt.NoModifier, middle - QPoint(0, 60), 10)
    elif what != "wait":
        asked = folder / "asked"
        result[what] = {
            **{name: face.property(name) for name in ("mode", "page", "network", "address", "radio", "choosing", "about", "joining",
                                                       "refused", "typed")},
            "switch": the("switch").property("on") if named("switch") else None, "its_address": words("its address"),
            "files": face.property("files"), "way": face.property("way"), "where": words("where"), "code": words("code"),
            "connected": words("connected"), "puck": face.property("puck"),
            "user": face.property("user"), "whose": face.property("whose"), "head": words("head"),
            "begins_a_word": the("keys").property("capital") if face.property("naming") else None,
            "enters": the("keys").property("ready") if face.property("naming") else None,
            "rows_say": {name: row.findChild(QObject, "detail").property("text") for name in ("name", "user", "update")
                         for row in on_the_face() if row.objectName() == name and row.findChild(QObject, "detail")},
            "which_network": words("which network"), "no_network": words("no network"), "none": words("none"),
            "room": words("room"),
            "qr": [the("qr").property("modules"), the("qr").property("module")] if named("qr") else None,
            "the_code_is_the_apps": words("code") == (pairing.shown()["code"][:3] + " " + pairing.shown()["code"][3:]),
            "paired": pairing.shown()["paired"],
            "on_the_page": [name for name in ("list", "connect", "forget", "back", "phone", "computer", "name") if name in named(name)],
            "documents": [[row.objectName()[9:], *(item.property("text" if item.objectName() == "says" else "name")
                                                   for name in ("says", "mark") for item in on_the_face(row) if item.objectName() == name)]
                          for row in sorted((item for item in on_the_face() if item.objectName().startswith("document ")),
                                            key=lambda row: row.property("y"))],
            "names": [network["name"] for network in shown.shows()["networks"]],
            "rows": [row.objectName()[8:] for row in sorted((item for item in on_the_face() if item.objectName().startswith("network ")),
                                                            key=lambda row: row.property("y"))],
            "as_the_tap_ended": result.get("as the tap ends"),
            "marks": {row.objectName()[8:]: mark.property("name") for row in on_the_face() if row.objectName().startswith("network ")
                      for mark in on_the_face(row) if mark.objectName() == "mark"},
            "dimmed": sorted(row.objectName()[8:] for row in on_the_face()
                             if row.objectName().startswith("network ") and row.property("opacity") < 1),
            "capitals_key": bool(named("key capital")),
            "standing": words("standing"), "asked": words("asked"), "password": words("password"),
            "called": words("called"),
            "local": any(item.property("text") == ".local" for item in on_the_face()),
            "detail": next((item.findChild(QObject, "detail").property("text") for item in on_the_face()
                            if item.objectName() == "wifi"), words("detail")),
            "keys": sorted(key[4:] for key in named("key ") if len(key) == 5),
            "reach": [reach("key ", 16), reach("field", 36), reach("networks", 60), reach("back", 52), reach("forget", 32), reach("documents", 60),
                      reach("qr", 28), reach("connect", 52), reach("which network", 0), reach("warning", 0),
                      reach("title", 0), reach("where", 0), reach("code", 0), reach("phone", 0), reach("room", 0)],
            "capital": the("keys").property("capital") if face.property("choosing") else None,
            "moved": face.findChild(QObject, "list").property("contentY"),
            "removing": face.property("removing"), "its_name": words("its name"), "what_became_of_it": words("what became of it"),
            "removes": "remove" in named("remove"), "bins": len(named("bin")),
            "reach_alone": [reach("remove", 60), reach("its name", 0), reach("what became of it", 0)],
            "in_the_folder": sorted(file.name for file in input_dir.iterdir()),
            "turning": [[name, round(the(name).property("rotation")) % 360] for name in named("joining")],
            "heard": list(heard), "nmcli": asked.read_text().splitlines() if asked.exists() else []}
        heard.clear()
        asked.unlink(missing_ok=True)
    QTimer.singleShot(about[0] if what == "wait" else 400, lambda: step(rest))

QTimer.singleShot(0, lambda: step(json.loads(sys.argv[2])))
app.exec()
'''
THE_STREET = ["82:WPA2:Alder Home", "71::AlderGuest", "38:WPA2:Number 9", "30:WPA2:Bakery", "25:WPA2:Corner Shop",
              "20::Printer-5F", "15:WPA2:Garden Room"]          # as nmcli has them: strength, security, name
STREET = ["Alder Home", "AlderGuest", "Number 9", "Bakery", "Corner Shop", "Garden Room", "Printer-5F"]   # as the list has them
LIST_THEM = "-t -f ACTIVE,SIGNAL,SECURITY,SSID device wifi list --rescan "
SHOW_THE_DEVICES = "-t -f GENERAL.TYPE,GENERAL.STATE,GENERAL.CONNECTION,IP4.ADDRESS device show"
# What a look asks of nmcli: whether the Wi-Fi is on, what NetworkManager knows, what it hears, and the devices.
# The devices are asked for before the listening anew too, known networks or not: a cable is said at once (device/wifi.py).
LOOKED = ["radio wifi", LIST_THEM + "no", SHOW_THE_DEVICES, LIST_THEM + "yes", SHOW_THE_DEVICES]
LOOKED_AND_KNEW = LOOKED            # of some before: the same asking, and their answer said first
SIGNS_TYPED = "\"`|~?\\"


@pytest.fixture(scope="module")
def wifi(tmp_path_factory):
    """The screen with the app's Wi-Fi (aura/device/wifi.py) and a stand-in for nmcli: the page opened from
    the settings, a network without a password joined, one with a password after a wrong one, and the page
    left in each way there is."""
    ran = run(REPO / "aura", tmp_path_factory.mktemp("wifi") / "face.png", script=WIFI, events=[
        ["a cable is in"], ["the app says", "boot.complete"], ["wait", 600], ["started"],
        ["tap", "settings"], ["the settings"],
        ["the networks are looked for every", 1], ["tap", "wifi"], ["no networks"],
        ["the street is", *THE_STREET], ["wait", 1500], ["the networks are looked for every", 10], ["the list"],
        ["joining takes", 3], ["tap", "network AlderGuest"], ["joining the open one"], ["wait", 250], ["joining, a moment on"],
        ["tap", "network Number 9"], ["tapped while it joins"],
        ["tap", "switch"], ["switched while it joins"],
        ["wait", 2500], ["joined the open one"],
        ["joining takes", 0], ["tap", "network AlderGuest"], ["the one it is on tapped"],
        ["tap", "back"], ["back from it"],
        ["tap", "network Alder Home"], ["asked for the password"],
        ["type", "plum-tr"], ["tap", "key enter"], ["too short"],
        ["type", "e"], ["typed"],
        ["tap", "key enter"], ["wait", 600], ["refused"],
        ["tap", "key back"], ["tap", "key back"], ["type", "ree-42"], ["put right"],
        ["joining takes", 3], ["tap", "key enter"], ["joining with the password"], ["wait", 250], ["joining with it, a moment on"],
        ["type", "x"], ["tap", "key enter"], ["typed on while it joins"],
        ["wait", 2500], ["joined with the password"],
        ["joining takes", 0], ["tap", "network Number 9"], ["type", "Ab c"], ["a capital"],
        ["tap", "key capital"], ["tap", "key signs"], ["the signs"],
        ["type", SIGNS_TYPED], ["signs typed"],
        ["the app says", "listener.state", {"state": "listening"}],
        ["the app says", "listener.wake"], ["the wake phrase while typing"],
        ["the app says", "listener.state", {"state": "waiting"}],
        ["tap", "back"], ["back on the list"],
        ["tap", "network Number 9"], ["chosen again"],
        ["tap", "back"], ["tap", "back"], ["back on the settings"],
        ["tap", "back"], ["back on the face"],
        # A page nobody touches closes. Typing keeps it, and so does moving the list.
        ["a page stays", 3], ["tap", "settings"], ["tap", "wifi"], ["tap", "network Number 9"], ["wait", 1500],
        ["type", "a"], ["wait", 1500], ["type", "b"], ["wait", 1500], ["kept open by typing"],
        ["tap", "back"], ["wait", 1800], ["move the list"], ["wait", 1800], ["kept open by moving the list"],
        ["wait", 4000], ["left alone"],
        # While the list is shown it is brought up to date.
        ["a page stays", 30], ["the networks are looked for every", 1], ["tap", "settings"], ["tap", "wifi"], ["opened again"],
        ["move the list"], ["wait", 600], ["the list moved"],
        ["the street is", *THE_STREET, "90:WPA2:Number 11", "50:WPA2:<b>Bold</b> &amp;"], ["wait", 2500], ["a new network in the street"],
        ["the street is", "82:WPA2:Alder Home"], ["wait", 1500], ["the others gone"],
        # The network the device is on is forgotten, and the Wi-Fi switched off and on.
        ["the networks are looked for every", 10], ["wait", 1200], ["tap", "network Alder Home"], ["tap", "forget"], ["wait", 600], ["forgotten"],
        ["tap", "switch"], ["wait", 600], ["switched off"],
        ["tap", "back"], ["the settings while it is off"],
        ["tap", "wifi"], ["tap", "switch"], ["wait", 800], ["switched on"],
        # The files page.
        ["tap", "back"], ["tap", "back"],
        ["the files are", "192.168.1.20", [{"name": "car_insurance.pdf", "passages": 7},
                                           {"name": "holiday_photos.pdf", "error": "there is no text in it"},
                                           {"name": "jury_summons.pdf", "progress": 0.4}]],
        ["tap", "files"], ["the files"],
        ["tap", "phone"], ["by phone"],
        ["slide the room"], ["the code, by phone"],
        ["tap", "back"], ["tap", "computer"], ["by computer"],
        ["slide the room"], ["the computer's code"],
        ["tap", "back"],
        ["a phone scans the code"], ["wait", 2500], ["a phone was let in"],
        ["the files are", "192.168.1.20", [{"name": "car_insurance.pdf", "passages": 7},
                                           {"name": "holiday_photos.pdf", "error": "there is no text in it"},
                                           {"name": "jury_summons.pdf", "passages": 5}, {"name": "notes.txt"}]],
        ["wait", 2500], ["the files, later"],
        ["tap", "connect"], ["tap", "phone"], ["slide the room"], ["another to be let in"],
        ["tap", "back"], ["tap", "list"], ["the documents instead"],
        ["tap", "forget"], ["every one forgotten"],
        # A document is shown alone at a tap, and removed by the control that is then there.
        ["tap", "document holiday_photos.pdf"], ["a document tapped"],
        ["tap", "back"], ["back from the document"],
        ["tap", "document holiday_photos.pdf"], ["tap", "remove"], ["as it is removed"],
        ["wait", 2500], ["a document removed"],
        ["the files are", "", []], ["wait", 2500], ["no network and no documents"],
        ["tap", "connect"], ["no network to be let in on"],
        ["tap", "back"], ["back from the files"],
        ["tap", "settings"], ["tap", "general"], ["tap", "name"], ["naming the puck"],
        ["type", "Kitchen"], ["the name as typed"], ["tap", "key enter"], ["the puck is named"],
        # The user's name: typed without the capitals' key, which each word has by itself.
        ["tap", "user"], ["naming the user"],
        ["type", "elena"], ["a word of the name"], ["type", " "], ["after a blank"], ["type", "marsh"], ["the user's name as typed"],
        ["tap", "key back"], ["tap", "key back"], ["tap", "key back"], ["tap", "key back"], ["tap", "key back"], ["a word taken back"],
        ["type", "marsh"], ["tap", "key enter"], ["the user is named"],
        ["tap", "user"], ["naming the user again"],
        ["tap", "key back"], ["tap", "back"], ["back from the user's name"],
    ])
    assert ran.returncode == 0, ran.stdout + ran.stderr
    return json.loads(ran.stdout.splitlines()[-1])


def test_the_settings_ask_which_network_the_device_is_on_and_say_it_on_the_wifi_row(wifi):
    settings = wifi["the settings"]
    assert settings["page"] == "settings" and settings["heard"] == [["wifi.look"]] and settings["nmcli"] == LOOKED
    assert settings["as_the_tap_ended"][1] == "", "which, is not known yet"
    assert settings["detail"] == "Not connected"
    assert wifi["back on the settings"]["detail"] == "Alder Home"


def test_the_wifi_row_opens_the_wifi_page_which_looks_for_networks_and_says_when_there_are_none(wifi):
    none = wifi["no networks"]
    assert (none["page"], none["rows"], none["heard"]) == ("wifi", [], [["wifi.look"]])
    assert (none["as_the_tap_ended"][0], none["standing"]) == ("Looking for networks", "No networks found")


def test_the_wifi_page_lists_the_networks_the_strongest_first(wifi):
    listed = wifi["the list"]
    assert (listed["page"], listed["names"], listed["standing"]) == ("wifi", STREET, "Not connected")
    assert listed["rows"] == STREET, "each is a row of the list, in that order"
    assert listed["marks"] == {name: "lock" for name in STREET if name not in ("AlderGuest", "Printer-5F")}, "those that want a password"
    assert listed["dimmed"] == []


def test_a_tap_on_a_network_without_a_password_joins_it(wifi):
    joining, joined = wifi["joining the open one"], wifi["joined the open one"]
    assert joining["heard"][-1] == ["wifi.join", "AlderGuest", ""]
    assert (joining["joining"], joining["standing"], joining["page"]) == ("AlderGuest", "Joining AlderGuest", "wifi")
    assert joining["dimmed"] == sorted(set(STREET) - {"AlderGuest"}), "the others, meanwhile"
    assert joining["nmcli"][-1] == "--wait 90 device wifi connect AlderGuest"
    assert not any("connection delete" in asked for asked in joining["nmcli"]), "no profile is forgotten for it"
    assert (joined["joining"], joined["network"], joined["address"]) == ("", "AlderGuest", "192.168.1.20")
    assert joined["standing"] == "Connected  \u00b7  192.168.1.20"
    assert joined["names"] == joined["rows"] == ["AlderGuest", "Alder Home", *STREET[2:]], "the one it is on comes first"
    assert (joined["marks"]["AlderGuest"], joined["marks"]["Alder Home"], joined["dimmed"]) == ("check", "lock", [])
    assert joined["nmcli"] == [LIST_THEM + "no", *LOOKED_AND_KNEW, "networking connectivity check"], \
        "it asks whether the Wi-Fi is on it, looks at the networks again, and asks whether the internet is reached"


def test_a_ring_turns_beside_the_words_while_a_network_is_joined_and_goes_when_it_is(wifi):
    """The user, 27 December, 12:25: "add a spnning circle while wifi waits to join, appears frozen after entering credential"."""
    for joining, on, joined, ring in (("joining the open one", "joining, a moment on", "joined the open one", "joiningListed"),
                                      ("joining with the password", "joining with it, a moment on", "joined with the password", "joiningTyped")):
        (first,), (then,) = wifi[joining]["turning"], wifi[on]["turning"]
        assert first[0] == then[0] == ring, (joining, wifi[joining]["turning"])
        assert first[1] != then[1], "it turns"
        assert wifi[joined]["turning"] == [], "and goes when the network is joined"
    assert wifi["refused"]["turning"] == [], "or refused"


def test_while_a_network_is_joined_a_tap_on_another_does_nothing(wifi):
    meanwhile = wifi["tapped while it joins"]
    assert meanwhile["heard"] == [] and (meanwhile["page"], meanwhile["joining"], meanwhile["choosing"]) == ("wifi", "AlderGuest", "")


def test_a_tap_on_the_network_the_device_is_on_shows_it_alone_with_the_control_that_forgets_it(wifi):
    alone = wifi["the one it is on tapped"]
    assert (alone["about"], alone["its_address"], alone["page"]) == ("AlderGuest", "Connected  \u00b7  192.168.1.20", "wifi")
    assert alone["rows"] == [] and alone["heard"] == [] and alone["nmcli"] == [], "the list is not shown, and nothing is asked of the app"
    assert 300 < alone["reach"][4] < 448, "the control that forgets it is inside the ring"
    back = wifi["back from it"]
    assert (back["about"], back["rows"], back["network"]) == ("", ["AlderGuest", "Alder Home", *STREET[2:]], "AlderGuest")


def test_forgetting_the_network_the_device_is_on_leaves_it_and_the_list_is_back(wifi):
    forgotten = wifi["forgotten"]
    assert ["wifi.forget", "Alder Home"] in forgotten["heard"]
    deleted = forgotten["nmcli"].index("connection delete id Alder Home")
    assert forgotten["nmcli"][deleted - 1] == SHOW_THE_DEVICES, "which says what NetworkManager keeps it as"
    assert (forgotten["about"], forgotten["network"], forgotten["standing"]) == ("", "", "Not connected")
    assert forgotten["rows"] == ["Alder Home"] and forgotten["marks"] == {"Alder Home": "lock"}, "there to be joined again"


def test_the_switch_turns_the_wifi_off_and_there_is_no_list(wifi):
    assert wifi["forgotten"]["switch"] is True
    off = wifi["switched off"]
    assert off["heard"][0] == ["wifi.switch", False] and off["nmcli"][0] == "radio wifi off"
    assert (off["radio"], off["switch"], off["standing"], off["rows"], off["page"]) == (False, False, "Wi-Fi is off", [], "wifi")
    assert off["as_the_tap_ended"][0] == "Wi-Fi is off", "at once, before the app has answered"
    assert not any("device wifi list" in asked for asked in off["nmcli"]), "nothing is listened for"
    assert wifi["the settings while it is off"]["detail"] == "Off"


def test_the_switch_turns_the_wifi_on_again_and_the_networks_are_listed(wifi):
    on = wifi["switched on"]
    assert ["wifi.switch", True] in on["heard"] and "radio wifi on" in on["nmcli"]
    assert on["as_the_tap_ended"][0] == "Looking for networks"
    assert (on["radio"], on["switch"], on["rows"], on["standing"]) == (True, True, ["Alder Home"], "Not connected")


def test_while_a_network_is_joined_the_switch_does_nothing(wifi):
    meanwhile = wifi["switched while it joins"]
    assert meanwhile["heard"] == [] and (meanwhile["radio"], meanwhile["joining"]) == (True, "AlderGuest")


# --- The Wi-Fi page opens by itself after a start on no network ------------------------

@pytest.fixture(scope="module")
def offered(tmp_path_factory):
    ran = run(REPO / "aura", tmp_path_factory.mktemp("offered") / "face.png", script=WIFI, events=[
        ["the street is", *THE_STREET], ["a page stays", 1],
        ["the app says", "boot.complete"], ["wait", 1200], ["after the start"],
        ["wait", 2500], ["left alone"],
        ["tap", "back"], ["tap", "back"], ["closed"],
    ])
    assert ran.returncode == 0, ran.stdout + ran.stderr
    return json.loads(ran.stdout.splitlines()[-1])


def test_started_on_no_network_the_wifi_page_is_there_with_the_networks(offered):
    there = offered["after the start"]
    assert (there["page"], there["rows"][:4], there["standing"]) == ("wifi", STREET[:4], "Not connected")
    assert there["heard"] == [["wifi.look"], ["wifi.look"]], "she asked as she started, and the page as it opened"
    assert offered["left alone"]["page"] == "wifi", "it stays until it is touched: 3.7 s here, where a page stays 1"
    assert offered["closed"]["page"] == "", "and is left as any other"


def test_started_on_a_network_by_cable_the_face_is_there(wifi):
    started = wifi["started"]
    assert (started["page"], started["mode"], started["heard"]) == ("", "rest", [["wifi.look"]])
    assert started["nmcli"] == LOOKED


def test_a_tap_on_a_network_with_a_lock_asks_for_its_password(wifi):
    asked = wifi["asked for the password"]
    assert (asked["choosing"], asked["asked"], asked["typed"], asked["password"]) == ("Alder Home", "Password", "", "")
    assert asked["heard"] == [] and asked["nmcli"] == [], "nothing is asked of the app yet"
    assert asked["keys"] == sorted("1234567890qwertyuiopasdfghjklzxcvbnm") and asked["capitals_key"]


def test_what_is_typed_is_shown_as_it_is_typed(wifi):
    typed = wifi["typed"]
    assert typed["typed"] == typed["password"] == "plum-tre"
    assert typed["heard"] == [], "typing asks nothing of the app"


def test_a_password_shorter_than_a_network_takes_is_not_sent(wifi):
    assert (wifi["too short"]["typed"], wifi["too short"]["heard"], wifi["too short"]["joining"]) == ("plum-tr", [], "")


def test_a_password_that_is_not_accepted_is_said_and_stays_to_be_put_right(wifi):
    refused = wifi["refused"]
    assert refused["heard"] == [["wifi.join", "Alder Home", "plum-tre"]], "eight signs are enough to be tried"
    forgotten = ["connection delete id Alder Home", "connection delete id Alder Home (2.4 GHz)"]     # what was kept of it, both bands
    connect = "--wait 90 device wifi connect Alder Home password plum-tre"
    assert refused["nmcli"][:2] == forgotten and connect in refused["nmcli"][2:], "forgotten first, then joined with the password typed"
    # The device says why as a sentence; the page shows it as a line, without the full stop.
    assert (refused["refused"], refused["asked"]) == ("The password was not accepted.", "The password was not accepted")
    assert (refused["choosing"], refused["joining"], refused["typed"]) == ("Alder Home", "", "plum-tre")
    put_right = wifi["put right"]
    assert put_right["typed"] == "plum-tree-42" and put_right["refused"] == "The password was not accepted.", "until it is tried again"


def test_the_right_password_joins_the_network_and_the_list_is_back(wifi):
    joining, joined = wifi["joining with the password"], wifi["joined with the password"]
    assert joining["heard"] == [["wifi.join", "Alder Home", "plum-tree-42"]]
    assert (joining["joining"], joining["asked"], joining["refused"]) == ("Alder Home", "Joining", "")
    assert (joined["page"], joined["choosing"], joined["joining"], joined["typed"]) == ("wifi", "", "", "")
    assert (joined["network"], joined["standing"]) == ("Alder Home", "Connected  \u00b7  192.168.1.20")
    assert joined["names"] == joined["rows"] == STREET
    assert joined["marks"]["Alder Home"] == "check", "of the one it is on, the check and not the lock"


def test_while_a_password_is_tried_the_keys_type_nothing(wifi):
    meanwhile = wifi["typed on while it joins"]
    assert meanwhile["typed"] == "plum-tree-42" and meanwhile["heard"] == []


def test_the_capitals_key_makes_the_next_letter_a_capital_and_that_one_only(wifi):
    assert wifi["a capital"]["typed"] == "Ab c" and wifi["a capital"]["capital"] is False


def test_the_other_keys_are_every_sign_a_password_may_have(wifi):
    signs = wifi["the signs"]
    assert signs["keys"] == sorted("!@#$%^&*()-_=+[]{}\\|;:'\",.<>/?`~")
    assert signs["capital"] is False and not signs["capitals_key"], "the capitals' key is for letters"
    typed = wifi["signs typed"]
    assert typed["typed"] == typed["password"] == "Ab c" + SIGNS_TYPED, "shown as it is, not as markup"


def test_the_keys_and_the_list_are_inside_the_ring(wifi):
    """As drawn, the ring's inner edge is 448 from the middle of the face at its thickest (the furthest
    point of a bubble is held to 447)."""
    for shown in ("the list", "asked for the password", "the signs"):
        assert all(0 <= reach < 448 for reach in wifi[shown]["reach"]), (shown, wifi[shown]["reach"])
    keys, field, _, back = wifi["asked for the password"]["reach"][:4]
    assert keys > 400 and field > 300 and back > 300 and wifi["the list"]["reach"][2] > 380, "each was there to be measured"
    assert wifi["the signs"]["reach"][0] > 400


def test_the_wake_phrase_does_not_take_a_password_that_is_being_typed(wifi):
    typing = wifi["the wake phrase while typing"]
    assert (typing["page"], typing["choosing"], typing["typed"], typing["mode"]) == ("wifi", "Number 9", "Ab c" + SIGNS_TYPED, "listening")


def test_back_goes_from_the_password_to_the_list_then_to_the_settings_then_to_the_face(wifi):
    listed, settings, at_rest = wifi["back on the list"], wifi["back on the settings"], wifi["back on the face"]
    assert (listed["page"], listed["choosing"], listed["standing"]) == ("wifi", "", "Connected  \u00b7  192.168.1.20")
    assert listed["heard"] == [["wifi.look"]], "and the list is brought up to date"
    assert (settings["page"], at_rest["page"]) == ("settings", "")
    assert at_rest["heard"] == [], "the mute control, which is under the way back, was not tapped"


def test_a_password_typed_for_a_network_is_not_kept_when_it_is_chosen_again(wifi):
    again = wifi["chosen again"]
    assert (again["choosing"], again["typed"], again["password"], again["keys"][:3]) == ("Number 9", "", "", ["0", "1", "2"])


def test_the_wifi_page_stays_while_it_is_typed_on_or_its_list_is_moved(wifi):
    typing, moving = wifi["kept open by typing"], wifi["kept open by moving the list"]
    assert (typing["page"], typing["typed"]) == ("wifi", "ab"), "4.5 s after it was opened, and it stays 3"
    assert moving["page"] == "wifi" and moving["moved"] > 20, "the list went up under the finger"
    assert wifi["left alone"]["page"] == ""


def test_while_the_list_is_shown_it_is_brought_up_to_date(wifi):
    opened, before, after = wifi["opened again"], wifi["the list moved"], wifi["a new network in the street"]
    assert opened["names"] == STREET and opened["moved"] == 0, "opened again, the list is at its top"
    assert after["names"] == ["Alder Home", "AlderGuest", "Number 11", "<b>Bold</b> &amp;", *STREET[2:]]
    assert len(after["heard"]) in (2, 3) and {tuple(said) for said in after["heard"]} == {("wifi.look",)}, "every second for 2.5 s"
    assert after["moved"] == before["moved"] > 20, "and the list stays where the finger left it"
    assert after["rows"] == after["names"], "a row for each"
    assert wifi["the others gone"]["rows"] == ["Alder Home"]


# --- The files page ---------------------------------------------------------------------

def test_the_files_control_opens_the_files_page_on_what_a_phone_or_a_computer_is_let_in_with(wifi):
    files = wifi["the files"]
    assert (files["page"], files["files"], files["way"]) == ("files", "connect", "")
    assert files["heard"] == [["wifi.look"], ["files.opened"], ["files.look"], ["wifi.look"]], "the first is the settings', on the way back"
    assert files["on_the_page"] == ["list", "back", "phone", "computer"] and files["documents"] == []
    assert files["qr"] is None and files["code"] is None, "the question shows neither yet"
    phone = wifi["by phone"]
    assert phone["way"] == "phone" and phone["code"] is None and phone["qr"] is None
    assert phone["room"] == "Room is secure", "the slide, and not the QR code, until it is at the right"
    shown = wifi["the code, by phone"]
    assert shown["qr"] == [33, 8], "the QR code, once the slide is at the right"
    assert shown["code"] is None, "a phone is let in by the QR code alone, so the digits are not on this page"
    assert shown["room"] == "Secure", "the track has turned, and the words with it"
    computer = wifi["by computer"]
    assert computer["way"] == "computer" and computer["where"] == "192.168.1.20"
    assert computer["code"] is None and computer["room"] == "Room is secure"
    assert computer["which_network"] == "On this device's network", "the Wi-Fi was forgotten: it is on the cable alone"
    typed = wifi["the computer's code"]
    assert typed["the_code_is_the_apps"] and re.fullmatch(r"\d{3} \d{3}", typed["code"])
    assert typed["room"] == "Secure"
    assert max(files["reach"][3], phone["reach"][14], shown["reach"][6], *computer["reach"][8:]) < 448, "inside the ring"
    assert phone["reach"][14] > 0, "the slide is on the page"
    assert files["reach"][10] > 300, "the question is up, where the circle is narrower"


def test_when_a_phone_is_let_in_the_page_says_so_and_lists_the_documents(wifi):
    assert wifi["let in"] is True
    files = wifi["a phone was let in"]
    assert (files["files"], files["connected"], files["paired"]) == ("documents", "A phone is connected", 1)
    assert files["qr"] is None and files["code"] is None, "what let it in is off the screen"
    assert ["files.closed"] in files["heard"], "and is good no longer"
    assert files["documents"] == [["car_insurance.pdf", "Ready to be asked about", "file-text"],
                                  ["holiday_photos.pdf", "Cannot be used: there is no text in it", "file-x"],
                                  ["jury_summons.pdf", "Being read", "file-text"]]
    assert files["on_the_page"] == ["list", "connect", "forget", "back"]
    assert files["none"] is None and 300 < files["reach"][5] < 448, "the list is inside the ring"
    assert max(files["reach"][3], files["reach"][4], files["reach"][7]) < 448


def test_while_the_files_page_is_shown_a_document_that_arrives_is_seen_and_then_read(wifi):
    later = wifi["the files, later"]
    assert later["documents"][-2:] == [["jury_summons.pdf", "Ready to be asked about", "file-text"], ["notes.txt", "Waiting to be read", "file-text"]], \
        "one the ingest has not begun waits for its turn"
    assert 1 <= len(later["heard"]) <= 2 and {tuple(said) for said in later["heard"]} == {("files.look",)}, "every two seconds, for 2.5"


def test_another_phone_or_computer_is_let_in_from_the_list_with_a_new_code(wifi):
    again = wifi["another to be let in"]
    assert (again["files"], again["connected"]) == ("connect", None)
    assert again["heard"][:2] == [["files.opened"], ["files.look"]]
    assert again["qr"] == [33, 8] and again["code"] is None and again["way"] == "phone"


def test_the_documents_are_listed_at_a_tap_and_the_code_is_then_good_no_longer(wifi):
    instead = wifi["the documents instead"]
    assert (instead["files"], instead["qr"], instead["code"]) == ("documents", None, None)
    # The tap's own word, whatever the page asked by itself meanwhile (it looks every two seconds, and on a
    # Mac with other runs on it the steps before took that long once).
    assert [said for said in instead["heard"] if said != ["files.look"]][0] == ["files.closed"]
    assert instead["connected"] == "1 phone or computer can send documents"


def test_every_phone_and_computer_is_forgotten_at_a_tap(wifi):
    forgotten = wifi["every one forgotten"]
    assert ["files.forget"] in forgotten["heard"] and forgotten["paired"] == 0
    assert forgotten["connected"] == "No phone or computer is connected"
    assert forgotten["on_the_page"] == ["list", "connect", "back"], "there is none left to forget"


def test_a_tap_on_a_document_shows_it_alone_with_the_control_that_removes_it(wifi):
    listed, alone = wifi["every one forgotten"], wifi["a document tapped"]
    assert listed["bins"] == 4 and not listed["removes"], "each row of the list says that it can be removed"
    assert (alone["page"], alone["files"], alone["removing"]) == ("files", "documents", "holiday_photos.pdf")
    assert (alone["its_name"], alone["what_became_of_it"]) == ("holiday_photos.pdf", "Cannot be used: there is no text in it")
    assert alone["removes"] and alone["on_the_page"] == ["back"] and alone["documents"] == [], "in the list's place"
    assert alone["connected"] is None and alone["bins"] == 0
    assert ["files.remove", "holiday_photos.pdf"] not in alone["heard"] and len(alone["in_the_folder"]) == 4, "nothing is removed by one tap"
    assert max(alone["reach_alone"]) < 448 and alone["reach"][3] < 448, "inside the ring"


def test_back_from_a_document_shows_the_list_and_the_document_is_still_there(wifi):
    back = wifi["back from the document"]
    assert (back["page"], back["removing"], back["its_name"]) == ("files", "", None)
    assert [row[0] for row in back["documents"]] == ["car_insurance.pdf", "holiday_photos.pdf", "jury_summons.pdf", "notes.txt"]
    assert len(back["in_the_folder"]) == 4 and not any(said[0] == "files.remove" for said in back["heard"])


def test_the_control_removes_the_document_from_the_list_at_once_and_from_the_device(wifi):
    at_once, removed = wifi["as it is removed"], wifi["a document removed"]
    for after in (at_once, removed):
        assert (after["page"], after["removing"], after["removes"]) == ("files", "", False)
        assert [row[0] for row in after["documents"]] == ["car_insurance.pdf", "jury_summons.pdf", "notes.txt"]
        assert after["in_the_folder"] == ["car_insurance.pdf", "jury_summons.pdf", "notes.txt"], "the file is deleted"
    assert ["files.remove", "holiday_photos.pdf"] in at_once["heard"]
    assert not any(said[0] == "files.remove" for said in removed["heard"]), "once"
    assert removed["on_the_page"] == ["list", "connect", "back"], "the list is as it was, without it, when the app has answered"


def test_on_no_network_the_files_page_says_to_join_one_and_with_no_documents_that_there_are_none(wifi):
    without = wifi["no network and no documents"]
    assert (without["documents"], without["none"]) == ([], "No documents yet")
    to_be_let_in = wifi["no network to be let in on"]
    assert (to_be_let_in["files"], to_be_let_in["no_network"]) == ("connect", "Join a network to send documents")
    assert (to_be_let_in["qr"], to_be_let_in["code"], to_be_let_in["where"]) == (None, None, None)


def test_back_closes_the_files_page_and_what_it_showed_lets_nothing_in(wifi):
    assert wifi["back from the files"]["page"] == "" and wifi["back from the files"]["heard"] == [["files.closed"]]


def test_the_users_name_is_typed_on_general_with_a_capital_at_each_word(wifi):
    naming = wifi["naming the user"]
    assert (naming["page"], naming["whose"], naming["head"]) == ("general", "user", "Your name")
    assert naming["asked"] == "Spelled as your documents spell it"
    assert naming["called"] == "" and naming["begins_a_word"] is True and naming["enters"] is False, "no name, and none to take away"
    word = wifi["a word of the name"]
    assert word["called"] == "Elena" and word["begins_a_word"] is False
    assert wifi["after a blank"]["begins_a_word"] is True
    typed = wifi["the user's name as typed"]
    assert typed["called"] == "Elena Marsh" and typed["enters"] is True and typed["heard"] == [], "typing asks nothing of the app"
    back = wifi["a word taken back"]
    assert back["called"] == "Elena " and back["begins_a_word"] is True, "taken back to a word's beginning, the next is a capital again"


def test_the_users_name_goes_to_the_app_and_is_on_its_row(wifi):
    named = wifi["the user is named"]
    assert (named["page"], named["user"], named["heard"]) == ("general", "Elena Marsh", [["user.named", "Elena Marsh"]])
    assert named["rows_say"]["user"] == "Elena Marsh" and named["rows_say"]["name"] == "kitchen"
    assert wifi["the puck is named"]["rows_say"]["user"] == "Not set"
    again = wifi["naming the user again"]
    assert again["called"] == "Elena Marsh" and again["begins_a_word"] is False, "the keys begin with the name there is"
    back = wifi["back from the user's name"]
    assert (back["page"], back["user"], back["heard"]) == ("general", "Elena Marsh", []), "what was typed and not entered is not kept"


def test_the_update_row_says_nothing_until_the_app_has_looked(wifi):
    assert wifi["the puck is named"]["rows_say"]["update"] == "", "and not that she is up to date"


def test_a_name_typed_on_general_is_the_pucks(wifi):
    naming, typed, named = wifi["naming the puck"], wifi["the name as typed"], wifi["the puck is named"]
    assert naming["page"] == "general" and naming["asked"] == "Letters, numbers and a hyphen"
    assert typed["called"] == "kitchen" and not typed["local"], "the field shows the name alone"
    assert named["page"] == "general" and named["puck"] == "kitchen"


REPORT = r'''
import json, os, sys, traceback
sys.path.insert(0, sys.argv[1])
from PySide6.QtCore import QObject, QPointF, QTimer, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest
from core.bus import bus
from screen.screen import Screen

app = QGuiApplication([])
shown = Screen(side=540, setup=False)
face = shown.view.rootObject()
heard, result = [], {}
for event in ("report.arm", "report.cancel", "report.done", "report.send", "wifi.look", "update.look"):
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

def tap(name):
    item = the(name)
    QTest.mouseClick(shown.view, Qt.LeftButton, Qt.NoModifier,
                     item.mapToScene(QPointF(item.property("width") / 2, item.property("height") / 2)).toPoint())

def placed(name):
    """A new row's keys all sit in the corner until the next frame, and a click then lands on the last
    of them. A wait of a fixed length comes back before that frame when the machine is busy."""
    for _ in range(40):
        there = [item for item in on_the_face() if item.objectName() == name]
        if there and any(k.property("x") > 1 for k in there[0].parentItem().childItems()):
            return
        QTest.qWait(16)
    raise AssertionError(f"{name} was not in its place")

def type_it(text):
    """With the keys, as a finger would: the capitals' key before a capital, and the other keys for a sign."""
    for sign in text:
        if (sign.isalnum() or sign == " ") == the("keys").property("signs"):
            tap("key signs")
            placed("key space" if sign == " " else "key " + sign.lower())
        if sign.isupper():
            tap("key capital")
        tap("key space" if sign == " " else "key " + sign.lower())

def words(name):
    there = [item for item in on_the_face() if item.objectName() == name]
    return there[0].property("text") if there else None

def glass():
    return [item for item in on_the_face() if item.property("shaderStatus") is not None]

def bent(piece):
    """Whether a piece of glass bends another part of the backdrop than the one under it (tools/ui/look.py)."""
    backdrop, pad = piece.property("backdrop"), piece.property("padUnits")
    taken = next(c.property("sourceRect") for c in piece.findChildren(QObject)
                 if c.property("sourceRect") is not None and c.property("sourceItem") == backdrop)
    under = piece.mapToItem(backdrop, QPointF(-pad, -pad))
    return abs(taken.x() - under.x()) > 1 or abs(taken.y() - under.y()) > 1

def reach():
    """How far from the middle of the face the keys, the fields and the glass reach, in the face's own
    measure (the window is half its size): the furthest point of their rounded corners."""
    furthest = 0
    for item in on_the_face():
        name = item.objectName()
        if name.startswith("key ") or name == "said" or item.property("shaderStatus") is not None:
            w, h = item.property("width"), item.property("height")
            rounding = item.property("radius") or 0
            for x, y in ((rounding, rounding), (w - rounding, rounding), (rounding, h - rounding), (w - rounding, h - rounding)):
                at = item.mapToScene(QPointF(x, y)) * 2 - QPointF(540, 540)
                furthest = max(furthest, (at.x() ** 2 + at.y() ** 2) ** 0.5 + rounding)
    return round(furthest)

def step(steps):
    try:                                        # Qt goes on after an error in what it called: it has to end the run here
        take(steps)
    except Exception:
        traceback.print_exc()
        print(json.dumps(result, indent=1), file=sys.stderr)
        os._exit(1)

def take(steps):
    if not steps:
        print(json.dumps(result))
        app.quit()
        return
    (what, *about), *rest = steps
    if what == "the app says":
        bus.emit(about[0], **(about[1] if len(about) > 1 else {}))
    elif what == "tap":
        for _ in range(about[1] if len(about) > 1 else 1):
            tap(about[0])
    elif what == "type":
        type_it(about[0])
    elif what == "tap at":                  # a place on the face, whatever is or is not there
        QTest.mouseClick(shown.view, Qt.LeftButton, Qt.NoModifier, face.mapToScene(QPointF(*about)).toPoint())
    elif what != "wait":
        keys = bool(named("keys"))
        result[what] = {
            **{name: face.property(name) for name in ("mode", "page", "report", "words", "handle", "written")},
            "ring": [round(face.property("hearing"), 2), round(face.property("working"), 2)],     # she listens, she works
            "asked": words("asked"), "name": words("name"), "in_the_field": words("written"),
            "said": words("saidWords"), "note": words("note"), "over": words("over"),
            "glass": sorted(piece.objectName() for piece in glass()),
            "bent": sorted(piece.objectName() for piece in glass() if bent(piece)),
            "labels": {piece.objectName(): piece.property("label") for piece in glass() if piece.property("label")},
            "enter": [the("key enter").property("sign"), the("key enter").property("dim")] if keys else None,
            "capital": the("keys").property("capital") if keys else None,
            "reach": reach(), "heard": list(heard)}
        heard.clear()
    QTimer.singleShot(about[0] if what == "wait" else 400, lambda: step(rest))

QTimer.singleShot(0, lambda: step(json.loads(sys.argv[2])))
app.exec()
'''
ASKS_FOR_THE_HANDLE = "Type your Telegram handle, for the reply"


@pytest.fixture(scope="module")
def report(tmp_path_factory):
    """The screen with the report page gone through as a user does, with taps: a handle that is not one and
    then one that is, a report said, put right with the keys and sent, and another typed from nothing."""
    ran = run(REPO / "aura", tmp_path_factory.mktemp("report") / "face.png", script=REPORT, events=[
        ["the app says", "boot.complete"], ["wait", 1200],        # the face takes 0.9 s to come in place of her start
        ["tap", "settings"], ["tap", "general"], ["tap", "report"], ["opened"],
        ["tap", "key enter"], ["nothing typed"],
        ["type", "1elena-m"], ["tap", "key enter"], ["not a handle"],
        ["tap", "key back"], ["typed on"],
        ["tap", "key back", 7], ["type", "@Elena_Marsh"], ["the handle typed"],
        ["tap", "key enter"], ["listening"],
        ["the app says", "listener.state", {"state": "listening"}],          # as the listener says when it is armed
        ["the app says", "listener.vad", {"active": True}], ["something said"],
        ["tap", "done"], ["done tapped"],
        ["tap at", 540, 530], ["tapped where done was"],          # the middle of the row, which is Send's too
        ["the app says", "report.heard", {"text": "She stopped half way."}],
        ["the app says", "listener.state", {"state": "waiting"}], ["heard"],
        ["tap", "type"], ["putting it right"],
        ["tap", "key back", 9], ["type", "halfway."], ["tap", "key enter"], ["put right"],
        ["the app says", "listener.state", {"state": "listening"}],
        ["the app says", "listener.wake"], ["the wake phrase"],
        ["the app says", "listener.state", {"state": "waiting"}],
        ["tap", "own"], ["tap", "own"], ["tap", "own"],      # on, off and on again: his own goes too
        ["tap", "send"], ["sending"],
        ["the app says", "report.sent"], ["sent"],
        ["tap", "again"], ["another"],
        ["tap", "type"], ["typing instead"],
        ["tap", "back"], ["back from the keys"],
        ["the app says", "report.missed"], ["missed"],
        ["tap", "type"], ["type", "too quiet"], ["tap", "key enter"], ["typed from nothing"],
        ["tap", "back"], ["back on general"],
    ])
    assert ran.returncode == 0, ran.stdout + ran.stderr
    return json.loads(ran.stdout.splitlines()[-1])


def test_the_report_page_says_that_it_wants_the_telegram_handle(report):
    opened = report["opened"]
    assert (opened["page"], opened["report"], opened["asked"]) == ("report", "handle", ASKS_FOR_THE_HANDLE)
    assert (opened["name"], opened["enter"]) == ("", ["Next", True]), "nothing typed yet, and nothing to go on with"
    assert ["report.arm"] not in opened["heard"], "the microphone is not listening yet"
    assert report["nothing typed"]["report"] == "handle" and report["nothing typed"]["heard"] == []


def test_a_handle_telegram_would_not_give_is_said_until_it_is_typed_on(report):
    refused, typed_on = report["not a handle"], report["typed on"]
    assert (refused["report"], refused["asked"], refused["name"]) == ("handle", "That is not a Telegram handle", "1elena-m")
    assert refused["heard"] == [], "nothing is asked of the app"
    assert (typed_on["asked"], typed_on["name"]) == (ASKS_FOR_THE_HANDLE, "1elena-")


def test_the_handle_is_shown_with_one_sign_before_it_however_it_was_typed(report):
    typed = report["the handle typed"]
    assert (typed["written"], typed["name"], typed["enter"]) == ("@Elena_Marsh", "Elena_Marsh", ["Next", False])


def test_with_the_handle_in_the_page_listens_and_offers_the_keys(report):
    listening = report["listening"]
    assert (listening["report"], listening["handle"], listening["heard"]) == ("listening", "Elena_Marsh", [["report.arm"]])
    assert (listening["said"], listening["note"]) == ("Say what went wrong", "Listening")
    assert listening["glass"] == ["back", "done", "type"] and listening["labels"] == {"done": "Done", "type": "Type it instead"}


def test_once_something_is_said_the_page_says_that_she_goes_on_listening_and_how_to_end_it(report):
    """The user, 14 December: "user may pause for a bit to formualte thooughts. add a button that can
    bepressed saying done recording if speeck option is chosen"."""
    said = report["something said"]
    assert (said["report"], said["said"], said["note"]) == ("listening", "I'm listening", "Take your time, and tap Done at the end")
    assert said["glass"] == ["back", "done", "type"] and said["heard"] == []
    assert said["ring"] == [1, 0], "and the ring that she listens"


def test_done_tells_the_listener_once_and_the_page_has_no_rows_while_whisper_has_the_words(report):
    done, again = report["done tapped"], report["tapped where done was"]
    assert done["heard"] == [["report.done"]]
    assert (done["report"], done["said"], done["note"]) == ("noting", "One moment", "Writing down what you said")
    assert done["glass"] == ["back"], "nothing where Send will stand"
    assert done["ring"] == [0, 1], "the ring says that she works, and listens no more"
    assert (again["heard"], again["report"]) == ([], "noting"), "a second tap there does nothing"


def test_what_was_heard_is_in_its_field_with_what_can_be_done_with_it(report):
    heard = report["heard"]
    assert (heard["report"], heard["said"]) == ("ready", "She stopped half way.")
    assert heard["note"] == "From @Elena_Marsh, with the device's recent log"
    assert heard["glass"] == ["again", "back", "send", "type"]
    assert heard["labels"] == {"send": "Send", "again": "Again", "type": "Edit"}


def test_no_glass_of_the_report_page_bends_what_is_not_under_it_however_the_page_came_to_show_it(report):
    """Send and the rows under it appear when the words do. They were smeared on the panel: moved with the
    Column they stood in, they bent the backdrop 360 to their right."""
    for step, shown in report.items():
        assert shown["bent"] == [], step
    assert {"send", "again", "type", "done", "back"} == {piece for shown in report.values() for piece in shown["glass"]} - {"name", "user", "update", "report"}, "but for General's own"


def test_what_was_heard_is_put_right_with_the_keys(report):
    typing, put_right = report["putting it right"], report["put right"]
    assert (typing["report"], typing["in_the_field"], typing["enter"]) == ("typing", "She stopped half way.", ["Done", False])
    assert typing["heard"] == [], "the listening was over"
    assert (put_right["report"], put_right["said"], put_right["words"]) == ("ready", "She stopped halfway.", "She stopped halfway.")


def test_the_wake_phrase_does_not_take_a_report_that_is_ready_to_send(report):
    spoken_to = report["the wake phrase"]
    assert (spoken_to["page"], spoken_to["report"], spoken_to["said"]) == ("report", "ready", "She stopped halfway.")


def test_send_sends_the_words_with_the_handle_once_and_says_when_they_are_sent(report):
    sending, sent = report["sending"], report["sent"]
    assert sending["heard"] == [["report.send", "She stopped halfway.", "Elena_Marsh", True]], "with the switch on"
    assert (sending["report"], sending["note"], sending["glass"]) == ("sending", "Sending", ["back"])
    assert (sent["report"], sent["over"], sent["glass"]) == ("sent", "Sent, thank you", ["again", "back"])
    assert sent["labels"] == {"again": "Report another"}


def test_another_report_is_listened_for_with_the_handle_that_is_in(report):
    another = report["another"]
    assert (another["report"], another["handle"], another["heard"]) == ("listening", "Elena_Marsh", [["report.arm"]])


def test_the_keys_in_place_of_the_microphone_stop_the_listening_and_begin_with_a_capital(report):
    typing = report["typing instead"]
    assert (typing["report"], typing["heard"]) == ("typing", [["report.cancel"]])
    assert (typing["in_the_field"], typing["enter"], typing["capital"]) == ("", ["Done", True], True)
    back = report["back from the keys"]
    assert (back["page"], back["report"], back["heard"]) == ("report", "listening", [["report.arm"]]), "there were no words to go back to"
    typed = report["typed from nothing"]
    assert (typed["report"], typed["said"]) == ("ready", "Too quiet")


def test_what_was_not_heard_can_be_said_again_or_typed(report):
    missed = report["missed"]
    assert (missed["report"], missed["said"], missed["note"]) == ("missed", "I didn't hear that", "Say it again, or type it")
    assert missed["glass"] == ["again", "back", "type"] and missed["labels"] == {"again": "Again", "type": "Type"}


def test_the_report_page_is_inside_the_ring(report):
    """As drawn, the ring's inner edge is 448 from the middle of the face at its thickest."""
    for step, shown in report.items():
        assert 300 < shown["reach"] < 448, (step, shown["reach"])


def test_back_from_a_report_goes_to_general_and_the_microphone_is_not_left_listening(report):
    general = report["back on general"]
    assert (general["page"], general["report"], general["words"], general["handle"]) == ("general", "", "", "")
    assert general["heard"] == [["update.look"]], "nothing was being listened for"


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


MENUS = r'''
import json, os, sys, traceback
from pathlib import Path
sys.path.insert(0, sys.argv[1])
folder = Path(sys.argv[3]).parent
import core.config
core.config.SETTINGS_FILE = folder / "app_settings.json"   # the settings of this run, not the repo's
from PySide6.QtCore import QObject, QPointF, QTimer, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest
from core.bus import bus
from core.state import state
from screen.screen import Screen

app = QGuiApplication([])
state.load()
shown = Screen(side=540)                        # set up or not as the settings say
face = shown.view.rootObject()
heard, result = [], {}
for event in ("security.look", "security.lock", "security.unlocks", "security.passcode", "security.voice", "security.code",
              "security.cancel", "setup.done", "puck.named", "user.named", "wifi.look", "update.look", "mute.toggled",
              "sleep.wake", "reset.begin", "reset.abort"):
    bus.on(event, lambda event=event, **said: heard.append([event, *said.values()]))
touches, pressed = [], []                       # and where a finger was put down and left
bus.on("screen.touched", lambda **_: touches.append(1))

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

def tap(name):
    item = the(name)
    QTest.mouseClick(shown.view, Qt.LeftButton, Qt.NoModifier,
                     item.mapToScene(QPointF(item.property("width") / 2, item.property("height") / 2)).toPoint())

def words(name):
    there = [item for item in on_the_face() if item.objectName() == name]
    return there[0].property("text") if there else None

def detail(row):
    """What a row says at its right end. (Looked for among what is drawn: a row is not kept hold of from one
    look to the next.)"""
    for item in list(on_the_face()):
        if item.objectName() == row:
            return next((inside.property("text") for inside in on_the_face(item) if inside.objectName() == "detail"), None)

def step(steps):
    try:                                        # Qt goes on after an error in what it called: it has to end the run here
        take(steps)
    except Exception:
        traceback.print_exc()
        print(json.dumps(result, indent=1), file=sys.stderr)
        os._exit(1)

def take(steps):
    if not steps:
        print(json.dumps(result))
        app.quit()
        return
    (what, *about), *rest = steps
    if what == "the app says":
        bus.emit(about[0], **(about[1] if len(about) > 1 else {}))
    elif what == "tap":
        tap(about[0])
    elif what == "touch":                       # a finger on the middle of the face, whatever is there
        QTest.mouseClick(shown.view, Qt.LeftButton, Qt.NoModifier, QPointF(270, 270).toPoint())
    elif what == "press":                       # a finger put down on something and left there
        item = the(about[0])
        pressed[:] = [item.mapToScene(QPointF(item.property("width") / 2, item.property("height") / 2)).toPoint()]
        QTest.mousePress(shown.view, Qt.LeftButton, Qt.NoModifier, pressed[0])
    elif what == "release":                     # and lifted where it was put down, whatever is there by now
        QTest.mouseRelease(shown.view, Qt.LeftButton, Qt.NoModifier, pressed[0])
    elif what == "type":                        # with the keys that are shown, the keypad's or the letters'
        for sign in about[0]:
            tap("key space" if sign == " " else "key " + sign)
    elif what != "wait":
        kept = json.loads(core.config.SETTINGS_FILE.read_text())
        result[what] = {
            **{name: face.property(name) for name in ("mode", "page", "status", "setup", "naming", "securing", "proof", "lock",
                                                       "unlocks", "coded", "voiced", "puck", "keys", "hears", "keying",
                                                       "user", "whose")},
            "head": words("head"), "called": words("called"), "title": words("proof title"),
            "page up": face.property("asked"),          # the lock's page; "asked" below is what a page asks for
            "hearing": round(face.property("hearing"), 2),          # the ring says that she listens
            "ring": round(the("ring").property("opacity"), 2) if named("ring") else None,       # and how bright it is
            "dark": round(face.property("darkness"), 2), "open": round(face.property("opened"), 2),
            "locked says": words("locked says"), "lock says": words("lock prompt"), "touched": len(touches),
            "filled": round(the("hold").property("filled"), 2) if named("hold") else None,
            "seconds": face.property("seconds"), "counting to": words("counting to"), "call it off": words("call it off"),
            "what is lost": words("what is lost"),
            "glass": sorted(item.objectName() for item in on_the_face() if item.property("shaderStatus") is not None),
            "switch": the("switch").property("on") if named("switch") else None,
            "says": {row: detail(row) for row in ("security", "unlocks", "passcode", "voice") if named(row)},
            "prompt": words("prompt"), "asked": words("asked"),
            "dots": sum(1 for item in on_the_face() if item.objectName() == "dot" and item.property("typed")),
            "digits": sorted(key[4:] for key in named("key ") if len(key) == 5 and key[4:].isdigit()),
            "letters": sum(1 for key in named("key ") if len(key) == 5 and key[4:].isalpha()),
            "under": {below: [above for above in "789" if abs(the("key " + above).mapToScene(QPointF(0, 0)).x()
                                                                 - the("key " + below).mapToScene(QPointF(0, 0)).x()) < 1]
                      for below in ("0", "back") if named("key " + below)},
            "the_digits_are_kept": "418205" in json.dumps(shown.shows()),
            "kept": kept.get("setup_done"),             # the name is kept by the app, which is told it
            "heard": list(heard)}
        heard.clear()
        touches.clear()
    QTimer.singleShot(about[0] if what == "wait" else 400, lambda: step(rest))

QTimer.singleShot(0, lambda: step(json.loads(sys.argv[2])))
app.exec()
'''
CODE = "418205"         # made up, as every code in these tests is
USER = "Elena Marsh"    # and so is she
LOCKED_BY_CODE = {"lock": True, "unlocks": "passcode", "passcode": True, "voice": True}
NEW = {"lock": False, "unlocks": "voice", "passcode": False, "voice": False}       # what the lock says of a new device


def menus(folder: Path, events, kept=None) -> dict:
    """The screen started with the settings file `kept`, or with none as on a new device, and taken through `events`."""
    if kept is not None:
        (folder / "app_settings.json").write_text(json.dumps(kept))
    ran = run(REPO / "aura", folder / "face.png", script=MENUS, events=events)
    assert ran.returncode == 0, ran.stdout + ran.stderr
    # The last line is the test's own. What the screen wrote before it is what would be in the log.
    assert USER not in "\n".join(ran.stdout.splitlines()[:-1]) + ran.stderr, "the user's name is not put in the log"
    return json.loads(ran.stdout.splitlines()[-1])


# The lock says how things stand: locked, its page up, her voice asked for, and digits open her too.
LOCKED = {"locked": True, "asked": True, "by": "voice", "passcode": True, "voice": True, "text": "", "refused": False}
OPENED = {"locked": False, "asked": False, "by": "voice", "passcode": True, "voice": True, "text": "", "refused": False}


@pytest.fixture(scope="module")
def security(tmp_path_factory):
    """A device that was set up and starts locked: the lock's page, until she is opened, and then her
    Security page. The app's lock is not run here: the steps say what it says (aura/boot/lock.py)."""
    return menus(tmp_path_factory.mktemp("security"), kept={"setup_done": True}, events=[
        ["the app says", "boot.complete"], ["the app says", "lock.state", {**LOCKED, "asked": False}],
        ["the app says", "lock.state", LOCKED], ["wait", 1200], ["locked"],
        ["the app says", "lock.state", {**LOCKED, "text": "Voice not recognized", "refused": True}], ["not recognized"],
        ["tap", "unlock_by_passcode"], ["wait", 400], ["the keypad"],
        ["type", CODE], ["typed on the lock"],
        ["the app says", "lock.state", {**LOCKED, "text": "Wrong passcode", "refused": True}], ["a wrong passcode"],
        ["tap", "unlock_by_voice"], ["wait", 400], ["the voice again"],
        ["the app says", "lock.state", {**LOCKED, "by": "passcode", "voice": False,
                                        "text": "Voice not recognized. Enter your passcode", "refused": True}],
        ["wait", 600], ["only the passcode"],
        ["the app says", "lock.state", {**LOCKED, "asked": False}], ["wait", 1500], ["nobody there"],
        ["touch"], ["touched in the dark"],
        ["the app says", "lock.state", LOCKED], ["wait", 1500], ["up again"],
        ["tap", "to_the_reset"], ["wait", 600], ["the reset's page"],
        ["press", "hold"], ["wait", 1000], ["held a second"], ["release"], ["wait", 500], ["let go of"],
        ["press", "hold"], ["wait", 3300], ["held to its end"],
        ["the app says", "reset.tick", {"secs_left": 10, "of": 10}], ["release"], ["wait", 400], ["counting"],
        ["touch"], ["tapped while it counts"],
        ["the app says", "reset.called_off"], ["wait", 600], ["called off"],
        ["the app says", "lock.state", OPENED], ["wait", 500], ["opening"],
        ["wait", 1600], ["opened"],
        ["tap", "settings"], ["the settings"],
        ["tap", "security"], ["the security page"],
        ["the app says", "security.state", LOCKED_BY_CODE], ["as the app says things stand"],
        ["tap", "lock"], ["the lock tapped"],
        ["the app says", "security.asked", {"step": "prove", "by": "passcode"}], ["asked for the passcode"],
        ["type", "4182"], ["four digits"],
        ["tap", "key back"], ["one taken back"],
        ["type", "205"], ["six digits"],
        ["the app says", "security.asked", {"step": "prove", "by": "passcode", "text": "That is not the passcode", "refused": True}],
        ["refused"],
        ["type", CODE],
        ["the app says", "security.asked", {"step": ""}],
        ["the app says", "security.state", {**LOCKED_BY_CODE, "lock": False}], ["locked no longer"],
        ["tap", "passcode"], ["the app says", "security.asked", {"step": "new", "by": "passcode"}], ["a new passcode"],
        ["type", "41"], ["tap", "back"], ["left half typed"],
        ["tap", "passcode"], ["the app says", "security.asked", {"step": "new", "by": "passcode"}], ["asked for it again"],
        ["the app says", "security.asked", {"step": "prove", "by": "voice"}], ["wait", 300], ["a sentence asked for"],
        ["the app says", "security.asked", {"step": "voice", "text": "Learning your voice, 1 of 3"}], ["the voice"],
        ["the app says", "tts.started"], ["wait", 300], ["while she asks him something"],
        ["the app says", "tts.finished"], ["wait", 300], ["when she has asked"],
        ["the app says", "listener.state", {"state": "listening"}], ["wait", 300], ["while he says it"],
        ["the app says", "listener.state", {"state": "waiting"}], ["wait", 300], ["when he has said it"],
        ["tap", "back"], ["wait", 300], ["the rows again"], ["tap", "back"], ["back on the settings"],
        ["tap", "power"], ["wait", 400], ["tap", "reset"], ["wait", 600], ["the reset's page from Power"],
        ["tap", "back"], ["wait", 400], ["back on Power"],
        ["tap", "reset"], ["wait", 600], ["press", "hold"], ["wait", 3300], ["release"], ["held on a device that is open"],
        ["the app says", "reset.tick", {"secs_left": 1, "of": 10}], ["the app says", "reset.done"], ["wait", 600], ["erased"],
    ])


def test_locked_when_she_has_started_the_locks_page_is_there_and_not_the_face(security):
    locked = security["locked"]
    assert (locked["mode"], locked["page up"], locked["locked says"]) == ("locked", True, "Locked")
    assert locked["lock says"] == "Say a sentence to unlock"
    assert locked["glass"] == ["to_the_reset", "unlock_by_passcode"], "no control of the face: the keypad, and the reset"
    assert locked["digits"] == [] and locked["dark"] == 0


def test_the_locks_page_says_what_the_lock_says_of_a_voice(security):
    assert security["not recognized"]["lock says"] == "Voice not recognized"


def test_the_keypad_comes_in_the_locks_place_and_its_digits_go_to_the_lock(security):
    keypad, typed = security["the keypad"], security["typed on the lock"]
    assert keypad["keying"] is True and keypad["digits"] == list("0123456789") and keypad["dots"] == 0
    assert keypad["under"] == {"0": ["8"], "back": ["9"]}, "the nought is not in the middle of the last row"
    assert keypad["glass"] == ["to_the_reset_from_the_keys", "unlock_by_voice"] and keypad["prompt"] == "Enter the passcode", "not what was said of a voice"
    assert typed["heard"] == [["security.code", CODE]] and typed["dots"] == 6
    assert typed["mode"] == "locked", "it is the lock that opens her"


def test_a_finger_on_the_locks_page_and_on_its_keys_is_said_as_a_touch(security):
    """The lock relies on it since 17 December (aura/boot/lock.py, Aura sound's 5794b882): a recording made
    while the passcode is keyed, or of the tap itself, is no try at her voice when the screen has said
    "screen.touched" (any finger, once a second at the most) or "security.code" about then. Were the screen
    to stop saying the touch while the lock's page is up, fingers on the keypad would be tries again."""
    asked, keypad, typed = security["not recognized"], security["the keypad"], security["typed on the lock"]
    assert asked["touched"] == 0, "nobody has touched it: what the lock says puts no touch on the bus"
    assert keypad["touched"] == 1, "the tap that brought the keypad"
    assert typed["touched"] >= 1 and typed["heard"] == [["security.code", CODE]], "fingers on its keys, and then the digits"


def test_a_wrong_passcode_is_said_and_typed_again(security):
    wrong = security["a wrong passcode"]
    assert (wrong["prompt"], wrong["dots"], wrong["heard"]) == ("Wrong passcode", 0, [])


def test_the_keypad_can_be_left_for_the_voice_again(security):
    voice = security["the voice again"]
    assert voice["keying"] is False and voice["digits"] == [] and voice["glass"] == ["to_the_reset", "unlock_by_passcode"]


def test_when_only_the_passcode_opens_her_the_keypad_is_there_by_itself_and_the_ring_is_still(security):
    """The user at the Orin NX, 14 December, after three voices that were not hers: "At that point ring
    should stop pulsating since shes no longer istening and ptompt user to use passcode instead"."""
    voice, only = security["the voice again"], security["only the passcode"]
    assert voice["hearing"] == 1, "while a voice can open her the ring says that she listens"
    assert only["hearing"] == 0 and only["keying"] is True and only["digits"] == list("0123456789")
    assert only["prompt"] == "Voice not recognized. Enter your passcode"
    assert only["glass"] == ["to_the_reset_from_the_keys"], "and no way back to the voice"


def test_with_nobody_there_the_face_is_dark_and_a_touch_is_told_to_the_lock(security):
    """The lock takes its page down, and brings it up when the screen is touched ("screen.touched")."""
    nobody, touched, again = security["nobody there"], security["touched in the dark"], security["up again"]
    assert (nobody["mode"], nobody["page up"], nobody["dark"], nobody["glass"]) == ("locked", False, 1, [])
    assert touched["touched"] == 1 and touched["heard"] == [], "she does not sleep: nothing is woken"
    assert (again["page up"], again["dark"], again["lock says"]) == (True, 0, "Say a sentence to unlock")
    assert again["keying"] is False, "it asks for what the lock says it asks for"


def test_the_locks_page_has_a_way_to_the_page_that_erases_everything_which_says_what_is_lost(security):
    page = security["the reset's page"]
    assert (page["mode"], page["page"], page["glass"]) == ("locked", "reset", ["back", "hold"])
    assert page["locked says"] is None, "in the lock's place"
    for lost in ("document", "voice", "passcode", "both names", "Wi-Fi networks", "phone and computer"):
        assert lost in page["what is lost"]


def test_its_control_does_nothing_unless_it_is_held_to_its_end(security):
    held, let_go, to_its_end = security["held a second"], security["let go of"], security["held to its end"]
    assert 0.2 < held["filled"] < 0.8 and held["heard"] == []
    assert let_go["filled"] == 0 and let_go["heard"] == [] and let_go["page"] == "reset"
    assert to_its_end["heard"] == [["reset.begin"]]


def test_the_seconds_are_shown_and_the_finger_that_held_it_does_not_call_it_off_as_it_is_lifted(security):
    counting = security["counting"]
    assert (counting["mode"], counting["page"], counting["seconds"]) == ("erasing", "", 10)
    assert (counting["counting to"], counting["call it off"]) == ("Erasing everything", "Tap to cancel")
    assert counting["heard"] == [] and counting["glass"] == []


def test_a_tap_calls_it_off_and_the_locks_page_is_back(security):
    assert security["tapped while it counts"]["heard"] == [["reset.abort"]]
    called_off = security["called off"]
    assert (called_off["mode"], called_off["locked says"]) == ("locked", "Locked")
    assert called_off["glass"] == ["to_the_reset", "unlock_by_passcode"]


def test_the_power_page_opens_it_too_and_erased_the_face_says_so(security):
    page, back = security["the reset's page from Power"], security["back on Power"]
    assert (page["mode"], page["page"], page["glass"]) == ("rest", "reset", ["back", "hold"])
    assert back["page"] == "power" and back["heard"] == []
    assert security["held on a device that is open"]["heard"] == [["reset.begin"]]
    erased = security["erased"]
    assert (erased["mode"], erased["counting to"], erased["call it off"]) == ("erased", "Starting again as a new device", None)


def test_opened_the_lock_opens_and_then_the_face_is_there(security):
    opening, opened = security["opening"], security["opened"]
    assert (opening["mode"], opening["locked says"], opening["glass"]) == ("unlocking", "Unlocked", [])
    assert opening["open"] > 0.9
    assert (opened["mode"], opened["page"], opened["setup"]) == ("rest", "", False), "she was set up before"
    assert opened["glass"] == ["files", "mute", "settings", "sound"] and opened["locked says"] is None


def test_the_settings_say_whether_she_is_locked_at_her_start(security):
    """Until the app says, as the boot has it (VOICE_ENROLLMENT_ENABLED); then as the app says."""
    assert security["the settings"]["says"]["security"] == ("Locked at start" if LOCKED_AS_THE_BOOT_IS else "Not locked")
    assert security["back on the settings"]["says"]["security"] == "Not locked"


def test_the_security_page_asks_the_app_how_things_stand_and_shows_it(security):
    opened, told = security["the security page"], security["as the app says things stand"]
    assert opened["page"] == "security" and opened["heard"] == [["security.look"]]
    assert opened["glass"] == ["back", "lock", "passcode", "timeout", "unlocks", "voice"]
    assert (told["switch"], told["says"]) == (True, {"unlocks": "Passcode", "passcode": "Change", "voice": "Record again"})


def test_a_tap_on_the_lock_asks_the_app_and_the_switch_stays_until_it_answers(security):
    tapped = security["the lock tapped"]
    assert tapped["heard"] == [["security.lock", False]] and tapped["switch"] is True


def test_what_the_app_asks_for_takes_the_place_of_the_rows(security):
    asked = security["asked for the passcode"]
    assert (asked["securing"], asked["prompt"], asked["glass"]) == ("prove", "To change this", ["back"])
    assert asked["digits"] == list("0123456789") and asked["dots"] == 0


def test_each_digit_fills_a_dot_and_the_sixth_sends_them(security):
    four, back, six = security["four digits"], security["one taken back"], security["six digits"]
    assert (four["dots"], four["heard"]) == (4, []) and (back["dots"], back["heard"]) == (3, [])
    assert six["heard"] == [["security.code", CODE]] and six["dots"] == 6
    assert not any(shown["the_digits_are_kept"] for shown in security.values()), "nothing the face shows has them"


def test_a_passcode_the_app_refuses_is_said_and_the_keypad_is_empty_again(security):
    refused = security["refused"]
    assert (refused["securing"], refused["prompt"], refused["dots"]) == ("prove", "That is not the passcode", 0)


def test_when_the_app_has_changed_it_the_rows_are_back_and_say_so(security):
    changed = security["locked no longer"]
    assert (changed["securing"], changed["switch"], changed["lock"]) == ("", False, False)
    assert changed["heard"] == [["security.code", CODE]] and changed["digits"] == []


def test_back_from_what_the_app_asks_for_returns_to_the_rows_and_tells_the_app(security):
    new, left, again = security["a new passcode"], security["left half typed"], security["asked for it again"]
    assert (new["securing"], new["prompt"], new["heard"]) == ("new", "Six digits", [["security.passcode"]])
    assert (left["page"], left["securing"], left["heard"]) == ("security", "", [["security.cancel"]])
    assert left["glass"] == ["back", "lock", "passcode", "timeout", "unlocks", "voice"]
    assert again["dots"] == 0, "the two digits are not there when it is asked for again"


def test_while_her_voice_is_learned_the_page_says_what_the_app_says_and_has_no_keypad(security):
    voice = security["the voice"]
    assert (voice["securing"], voice["prompt"], voice["digits"]) == ("voice", "Learning your voice, 1 of 3", [])
    assert voice["glass"] == ["back"]


def test_the_ring_says_that_she_listens_while_the_security_page_waits_for_a_voice(security):
    """The user at the panel, 15 December: listening did not always have the pulsating ring. On the
    Security page the lock has the listener record with no wake phrase (boot/lock.py: a sentence in the
    owner's voice before a change, and what she asks while she learns it), and the listener says nothing
    until a recording begins: for the ten seconds he took over one of her three questions the ring was at
    rest. Now it is as it is on the face while she listens, whenever she is not speaking herself."""
    sentence, learned = security["a sentence asked for"], security["the voice"]
    assert (sentence["securing"], sentence["title"], sentence["mode"]) == ("prove", "Say a sentence", "rest")
    assert (sentence["hearing"], sentence["ring"]) == (1, 1), "thick, pulsing, and as bright as on the face"
    assert (learned["mode"], learned["hearing"], learned["ring"]) == ("rest", 1, 1)
    asks, asked = security["while she asks him something"], security["when she has asked"]
    assert (asks["mode"], asks["hearing"]) == ("speaking", 0), "the ring is her voice's while she speaks: she does not listen then"
    assert (asked["mode"], asked["hearing"], asked["ring"]) == ("rest", 1, 1)
    says, said = security["while he says it"], security["when he has said it"]
    assert (says["mode"], says["hearing"]) == ("listening", 1) and (said["mode"], said["hearing"]) == ("rest", 1)
    assert said["page"] == "security" and said["securing"] == "voice", "what the listener says closes nothing here"


def test_the_ring_is_at_rest_while_the_security_page_asks_for_digits_or_shows_its_rows(security):
    for name in ("as the app says things stand", "asked for the passcode", "a new passcode", "the rows again"):
        assert (security[name]["page"], security[name]["hearing"], security[name]["ring"]) == ("security", 0, 0.55), name


@pytest.fixture(scope="module")
def new_device(tmp_path_factory):
    """A device with no settings yet, started twice: set up at its first start, and not at its second."""
    folder = tmp_path_factory.mktemp("new")
    first = menus(folder, events=[
        # On a cable: the setup begins with the names (the Wi-Fi step is tests/aura/test_screen_face.py's).
        ["the app says", "boot.complete"], ["the app says", "wifi.networks", {"networks": [], "cable": True}], ["wait", 1200], ["started"],
        ["the app says", "listener.state", {"state": "listening"}], ["the app says", "listener.wake"], ["spoken to"],
        ["the app says", "listener.state", {"state": "waiting"}],
        ["type", "kitchen"], ["tap", "key enter"], ["the puck named"],
        ["the app says", "listener.state", {"state": "listening"}], ["the app says", "listener.wake"],
        ["the app says", "listener.state", {"state": "waiting"}],
        ["type", USER.lower()], ["her name typed"], ["tap", "key enter"], ["named"],
        # The lock is not run here: the steps say what it says (aura/boot/lock.py), in its order.
        ["the app says", "security.state", NEW], ["the lock has said she has no passcode"],
        ["the app says", "security.asked", {"step": "new", "by": "passcode"}], ["wait", 400], ["a passcode to choose"],
        ["the app says", "listener.state", {"state": "listening"}], ["the app says", "listener.wake"],
        ["the app says", "listener.state", {"state": "waiting"}],
        ["type", CODE], ["chosen"],
        ["the app says", "security.asked", {"step": "again", "by": "passcode"}], ["once more"],
        ["type", CODE], ["typed twice"],
        ["the app says", "security.asked", {"step": "", "by": "voice"}], ["the lock has not said yet that she has one"],
        ["the app says", "security.state", {**NEW, "passcode": True}], ["wait", 400], ["she has a passcode"],
        ["tap", "voice"], ["the app says", "security.asked", {"step": "voice", "by": "voice", "text": "Say a sentence"}],
        ["the voice asked for"],
        ["tap", "back"], ["back on the rows"],
        ["tap", "next"], ["set up"],
    ])
    again = menus(folder, events=[["the app says", "boot.complete"], ["wait", 1200], ["started again"]])
    return {**first, **again}


def test_a_new_device_asks_for_its_name_when_it_has_started(new_device):
    started = new_device["started"]
    assert (started["page"], started["setup"], started["naming"]) == ("general", True, True)
    assert started["asked"] == "What this Aura is called on the network" and started["letters"] == 26
    assert started["glass"] == ["next"], "it can be passed over, and there is nowhere to go back to"
    assert started["kept"] is False


def test_the_setup_is_not_lost_to_the_wake_phrase(new_device):
    assert (new_device["spoken to"]["page"], new_device["spoken to"]["mode"]) == ("general", "listening")


def test_when_the_puck_has_its_name_the_user_is_asked_for_theirs(new_device):
    asked = new_device["the puck named"]
    assert (asked["page"], asked["setup"], asked["naming"], asked["whose"], asked["puck"]) == ("general", True, True, "user", "kitchen")
    assert (asked["head"], asked["asked"], asked["called"]) == ("Your name", "Spelled as your documents spell it", "")
    assert asked["heard"] == [["puck.named", "kitchen"]] and asked["glass"] == ["next"] and asked["letters"] == 26
    typed = new_device["her name typed"]
    assert typed["called"] == USER, "typed without the capitals' key: each word begins with one"
    assert typed["page"] == "general" and typed["heard"] == [], "and the wake phrase did not take the page away meanwhile"


def test_a_name_that_is_taken_goes_on_to_the_security_page(new_device):
    named = new_device["named"]
    assert (named["page"], named["setup"], named["puck"], named["user"]) == ("security", True, "kitchen", USER)
    assert named["heard"] == [["user.named", USER], ["security.look"]]
    assert named["glass"] == ["first"], "until the lock has said how things stand: one row, and no way on or back"


def test_the_setup_asks_for_a_passcode_which_cannot_be_passed_over(new_device):
    """The user, 14 December: "passcode must be set as part of setup wizard". After three voices that are not
    hers only the passcode opens her, so a device is not left with her voice alone."""
    asked, choose = new_device["the lock has said she has no passcode"], new_device["a passcode to choose"]
    assert asked["heard"] == [["security.passcode"]], "asked of the lock by the screen itself"
    assert (choose["page"], choose["securing"], choose["setup"]) == ("security", "new", True)
    assert (choose["title"], choose["prompt"]) == ("Choose a passcode", "Six digits, to unlock this Aura")
    assert choose["digits"] == list("0123456789") and choose["dots"] == 0
    assert choose["under"] == {"0": ["8"], "back": ["9"]}, "the nought is not in the middle of the last row"
    assert choose["glass"] == [], "neither a control that goes on nor one that goes back"


def test_the_passcode_is_typed_twice_and_kept_nowhere_on_the_screen(new_device):
    chosen, once_more, twice = new_device["chosen"], new_device["once more"], new_device["typed twice"]
    assert chosen["heard"] == [["security.code", CODE]] and chosen["page"] == "security", "the wake phrase did not take the step away"
    assert (once_more["securing"], once_more["title"], once_more["dots"], once_more["glass"]) == ("again", "Once more", 0, [])
    assert twice["heard"] == [["security.code", CODE]]
    for step in ("chosen", "once more", "typed twice", "she has a passcode"):
        assert new_device[step]["the_digits_are_kept"] is False, step


def test_with_a_passcode_the_rows_are_there_and_the_voice_can_be_learned(new_device):
    not_yet, rows = new_device["the lock has not said yet that she has one"], new_device["she has a passcode"]
    assert not_yet["glass"] == ["first"] and not_yet["heard"] == [], "one row meanwhile, and the passcode is not asked for again"
    assert (rows["page"], rows["securing"], rows["setup"]) == ("security", "", True)
    assert rows["glass"] == ["lock", "next", "passcode", "unlocks", "voice"] and rows["heard"] == []
    assert rows["says"]["passcode"] == "Change" and rows["says"]["voice"] == "Not recorded"


def test_in_the_setup_what_the_app_asks_for_can_be_gone_back_from(new_device):
    asked, back = new_device["the voice asked for"], new_device["back on the rows"]
    assert (asked["securing"], asked["glass"], asked["heard"]) == ("voice", ["back"], [["security.voice"]])
    assert (back["page"], back["securing"], back["setup"]) == ("security", "", True)
    assert back["heard"] == [["security.cancel"]] and "next" in back["glass"]


def test_when_the_setup_is_gone_through_the_face_is_there_and_it_is_kept_that_it_was(new_device):
    done = new_device["set up"]
    assert (done["page"], done["setup"], done["mode"]) == ("", False, "rest")
    assert done["kept"] is True
    assert done["heard"] == [["setup.done"]], "kept, and said so: she listens from then; the networks are no step after it"


def test_at_her_next_start_she_is_not_set_up_again(new_device):
    again = new_device["started again"]
    assert (again["page"], again["setup"], again["kept"]) == ("", False, True)


TURNED = r'''
import json, math, sys, time
from pathlib import Path
sys.path.insert(0, sys.argv[1])
folder = Path(sys.argv[3]).parent
import core.config
core.config.SETTINGS_FILE = folder / "app_settings.json"   # the settings of this run, not the repo's
core.config.SETTINGS_FILE.write_text(json.dumps({"face_turned": 200.0}))    # where somebody left the face
from PySide6.QtCore import QPointF, QTimer, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest
from core.bus import bus
from core.state import state
from screen.screen import Screen

app = QGuiApplication([])
state.load()
shown = Screen(side=540, setup=False)
face = shown.view.rootObject()
heard, touches, came_to_rest, result = [], [], [], {}
for event in ("mute.toggled", "sleep.wake"):
    bus.on(event, lambda event=event, **_: heard.append(event))
bus.on("screen.touched", lambda **_: touches.append(1))
face.turnedTo.connect(came_to_rest.append)

def at(x, y):                                   # a place on the face; the window is half the face's size
    return (QPointF(x, y) / 2).toPoint()

def on_a_circle(degrees, radius):               # clockwise from three o'clock, as the face counts
    return at(540 + radius * math.cos(math.radians(degrees)), 540 + radius * math.sin(math.radians(degrees)))

def now():
    return {"turned": face.property("turned"), "turning": face.property("turning"), "kept": state.face_turned,
            "in_the_file": json.loads(core.config.SETTINGS_FILE.read_text()).get("face_turned"),
            "came_to_rest": list(came_to_rest), "mode": face.property("mode"), "page": face.property("page"),
            "heard": list(heard), "touches": len(touches)}

def step(steps):
    if not steps:
        print(json.dumps(result))
        app.quit()
        return
    (what, *about), *rest = steps
    if what == "the app says":
        bus.emit(about[0], **(about[1] if len(about) > 1 else {}))
    elif what == "tap":
        QTest.mouseClick(shown.view, Qt.LeftButton, Qt.NoModifier, at(*about))
    elif what == "round":
        # A finger put down at an angle and a distance from the middle, taken round to another angle so
        # many degrees at a time with so long between, held there so long, and lifted.
        begins, ends, radius, at_a_time, between, held = about
        QTest.mousePress(shown.view, Qt.LeftButton, Qt.NoModifier, on_a_circle(begins, radius))
        steps = [time.monotonic()]
        for so_far in range(begins, ends, at_a_time if ends > begins else -at_a_time):
            QTest.mouseMove(shown.view, on_a_circle(so_far, radius))
            if between:
                QTest.qWait(between)
            steps.append(time.monotonic())
        QTest.mouseMove(shown.view, on_a_circle(ends, radius))
        result["as it is held"] = now()
        if held:
            QTest.qWait(held)
        QTest.mouseRelease(shown.view, Qt.LeftButton, Qt.NoModifier, on_a_circle(ends, radius))
        steps.append(time.monotonic())
        # How long the longest of the finger's steps took: the machine's doing, when it is far over `between`.
        result["as it is let go"] = {**now(), "longest_step_ms": round(1000 * max(b - a for a, b in zip(steps, steps[1:])))}
    elif what == "across":                      # a finger put down at one place and taken straight to another
        (x, y), (to_x, to_y) = about
        QTest.mousePress(shown.view, Qt.LeftButton, Qt.NoModifier, at(x, y))
        for part in range(1, 21):
            QTest.mouseMove(shown.view, at(x + (to_x - x) * part / 20, y + (to_y - y) * part / 20))
        QTest.qWait(150)
        QTest.mouseRelease(shown.view, Qt.LeftButton, Qt.NoModifier, at(to_x, to_y))
    elif what != "wait":
        result[what] = {**now(), "held": result.get("as it is held"), "let_go": result.get("as it is let go")}
        heard.clear()
    QTimer.singleShot(about[0] if what == "wait" else 200, lambda: step(rest))

result["at first"] = now()
QTimer.singleShot(0, lambda: step(json.loads(sys.argv[2])))
app.exec()
'''
ON_THE_RING = 470                                # from the middle; the ring is drawn from 456 to 478
SLOWLY = [3, 0, 200]                             # three degrees at a time, and held still before it is lifted: nothing runs on
QUICKLY = [12, 8, 0]                             # and lifted as it goes: 150 degrees a second at the least, on a slow machine
THE_TOP_OF_THE_RING = (540, 70)
MUTE_AFTER_A_QUARTER_TURN = (250, 630)           # the mute control is under the middle, to its right; a quarter on, it is left of it, below


@pytest.fixture(scope="module")
def turned(tmp_path_factory):
    """The screen started with the face left at 200 degrees, and turned by a finger on its ring."""
    ran = run(REPO / "aura", tmp_path_factory.mktemp("turned") / "face.png", script=TURNED, events=[
        ["the app says", "boot.complete"],
        ["round", 0, 60, ON_THE_RING, *SLOWLY], ["a sixth round"],
        ["round", 90, -120, ON_THE_RING, *SLOWLY], ["the long way back"],
        ["round", 180, 220, ON_THE_RING, *SLOWLY], ["a quarter turn"],
        ["tap", *ON_THE_MUTE_CONTROL], ["tapped where mute was"],
        ["tap", *MUTE_AFTER_A_QUARTER_TURN], ["tapped where mute is"],
        ["tap", *MUTE_AFTER_A_QUARTER_TURN],
        ["tap", *THE_TOP_OF_THE_RING], ["a tap on the ring"],
        ["round", 0, 60, 300, *SLOWLY], ["round, further in"],
        ["across", [540, 300], [1000, 600]], ["from further in, out to the ring"],
        ["across", THE_TOP_OF_THE_RING, [300, 800]], ["from the ring, across the face"],
        ["round", 0, 60, ON_THE_RING, *QUICKLY], ["let go as it went"],
        ["wait", 1200], ["run out"],
        ["round", 0, 60, ON_THE_RING, *QUICKLY], ["tap", *THE_TOP_OF_THE_RING], ["caught"],
        ["wait", 1000], ["a second after it was caught"],
        ["the app says", "sleep.begin"], ["wait", 1500],
        ["round", 0, 60, ON_THE_RING, *SLOWLY], ["round, asleep"],
        ["tap", *THE_TOP_OF_THE_RING], ["a tap on the ring, asleep"],
    ])
    assert ran.returncode == 0, ran.stdout + ran.stderr
    return json.loads(ran.stdout.splitlines()[-1])


def about(degrees):
    return pytest.approx(degrees, abs=0.5)


def test_the_face_starts_turned_as_it_was_left(turned):
    assert turned["at first"]["turned"] == 200 and not turned["at first"]["turning"]


def test_a_finger_taken_round_the_ring_turns_the_face_by_as_much(turned):
    sixth = turned["a sixth round"]
    assert sixth["held"]["turned"] == about(260) and sixth["held"]["turning"], "with the finger, before it is lifted"
    assert sixth["turned"] == about(260) and not sixth["turning"], "a finger that stops and is lifted leaves it there"
    assert sixth["touches"] == 1, "and it is a finger on the screen, as a tap is"


def test_it_goes_the_way_and_as_far_as_the_finger_does_and_is_counted_within_one_turn(turned):
    assert turned["the long way back"]["turned"] == about(50), "210 degrees back, and not the 150 on that is as near"
    assert turned["a quarter turn"]["turned"] == about(90)


def test_where_it_was_left_is_kept_for_the_next_start_once_it_is_at_rest(turned):
    sixth = turned["a sixth round"]
    assert sixth["held"]["kept"] == 200 and sixth["held"]["came_to_rest"] == [], "not as the finger goes"
    assert sixth["kept"] == about(260) and sixth["in_the_file"] == sixth["kept"]
    assert sixth["came_to_rest"] == [about(260)]


def test_what_is_on_the_face_is_tapped_where_it_now_is(turned):
    assert turned["tapped where mute was"]["heard"] == []
    assert turned["tapped where mute is"]["heard"] == ["mute.toggled"]


def test_a_finger_that_does_not_move_is_a_tap_and_turns_nothing(turned):
    tapped = turned["a tap on the ring"]
    assert tapped["turned"] == turned["a quarter turn"]["turned"] and len(tapped["came_to_rest"]) == 3


def test_only_a_finger_put_down_on_the_ring_turns_it(turned):
    """Further in, a finger going round or out to the ring is moving something else, or nothing."""
    for began in ("round, further in", "from further in, out to the ring"):
        assert turned[began]["turned"] == turned["a quarter turn"]["turned"], began
        assert len(turned[began]["came_to_rest"]) == 3, began


def test_once_it_has_hold_of_the_ring_a_finger_turns_the_face_wherever_it_goes(turned):
    """From the top straight across to the lower left: the angle of the finger from the middle is what counts."""
    went = math.degrees(math.atan2(800 - 540, 300 - 540)) - 360 - -90        # the short way round: 137 degrees back
    assert turned["from the ring, across the face"]["turned"] == about((turned["a quarter turn"]["turned"] + went) % 360)


def a_finger_that_went_quickly(let_go):
    """The face takes a finger's speed from its last tenth of a second. The test's finger moves every 8 ms;
    a Mac that holds its timers back (CLAUDE.md, "Checks and Jetson Operations") takes 45 ms over such a step
    with two other runs on it, which is still a finger that goes, and more at times: when a step took most of
    that tenth, the face saw one place of the finger in it, or none, and a finger that had stopped."""
    if let_go["longest_step_ms"] > 80:
        pytest.skip(f"the machine held the finger back: a step of 8 ms took {let_go['longest_step_ms']} ms")
    return let_go


def test_let_go_as_it_goes_the_face_runs_on_and_comes_to_rest(turned):
    before, going, at_rest = turned["from the ring, across the face"], turned["let go as it went"], turned["run out"]
    a_finger_that_went_quickly(going["let_go"])
    with_the_finger = before["turned"] + 60
    assert going["held"]["turned"] == about(with_the_finger), "with the finger, until it is lifted"
    assert going["let_go"]["turning"], "and let go, it runs on"
    assert going["let_go"]["kept"] == before["kept"], "nothing is kept while it runs"
    assert not at_rest["turning"]
    on = (at_rest["turned"] - with_the_finger) % 360
    assert 10 < on < 200, "the way it was going, and no more than half a turn"
    # Where it is as the finger is lifted is not held to where the finger left it: lifting it lets the
    # screen draw, and the face may have run on by a frame when it is read (ten degrees, one run in six).
    assert -0.5 <= going["let_go"]["turned"] - with_the_finger < on, "it has gone no way but on"
    assert 0 <= at_rest["turned"] < 360 and at_rest["kept"] == about(at_rest["turned"])
    assert at_rest["in_the_file"] == at_rest["kept"]


def test_a_finger_put_down_on_the_ring_stops_a_face_that_runs_on(turned):
    caught, later = turned["caught"], turned["a second after it was caught"]
    a_finger_that_went_quickly(caught["let_go"])
    assert caught["let_go"]["turning"], "it ran on"
    assert not caught["turning"], "it runs for 0.8 s, and this is 0.4 s after it was let go"
    assert later["turned"] == caught["turned"] and later["kept"] == about(caught["turned"])


def test_asleep_the_face_is_not_turned_and_a_tap_on_the_ring_wakes_her(turned):
    asleep, woken = turned["round, asleep"], turned["a tap on the ring, asleep"]
    assert asleep["mode"] == "asleep" and asleep["heard"] == []
    assert asleep["turned"] == turned["a second after it was caught"]["turned"]
    assert woken["mode"] == "rest" and woken["heard"] == ["sleep.wake"]


NOBODY = r'''
import json, math, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import core.config
core.config.SETTINGS_FILE = Path(sys.argv[3]).parent / "app_settings.json"      # the settings of this run, not the repo's
from PySide6.QtCore import QEvent, QPointF, QTimer, Qt
from PySide6.QtGui import QGuiApplication, QMouseEvent
from core.bus import bus
from screen.screen import Screen

reported = json.loads(Path(json.loads(sys.argv[2])).read_text())      # where the panel said the touch was, on the face
app = QGuiApplication([])
# As large as the panel: how far a finger must go before it is moving something is counted in the
# window's pixels, and in a window of half the size this touch would not have gone far enough.
shown = Screen(side=1080, setup=False)
face = shown.view.rootObject()
heard, touches, result = [], [], {}
bus.on("screen.touched", lambda **_: touches.append(1))
bus.on("sleep.wake", lambda **_: heard.append("sleep.wake"))

def send(kind, place, down=True):               # the places are not whole pixels, and are not made so
    at = QPointF(*place)
    button = Qt.NoButton if kind == QEvent.MouseMove else Qt.LeftButton
    app.sendEvent(shown.view, QMouseEvent(kind, at, shown.view.mapToGlobal(at), button, Qt.LeftButton if down else Qt.NoButton, Qt.NoModifier))

def on_a_circle(degrees, radius=470):
    return (540 + radius * math.cos(math.radians(degrees)), 540 + radius * math.sin(math.radians(degrees)))

def brought_in(to):                             # the same touch at that distance from the middle
    middle = sum(math.hypot(x - 540, y - 540) for x, y in reported) / len(reported)
    return [(540 + (x - 540) * to / middle, 540 + (y - 540) * to / middle) for x, y in reported]

def taken_through(name, places, lifted=True):
    """A touch put down at the first of the places and taken through the rest: what the face did meanwhile."""
    was = last = face.property("turned")
    touched = len(touches)
    send(QEvent.MouseButtonPress, places[0])
    turning, went, furthest = 0, 0.0, 0.0
    for place in places[1:]:
        send(QEvent.MouseMove, place)
        turning += face.property("turning")
        now = face.property("turned")
        went += abs(((now - last + 180) % 360) - 180)
        furthest = max(furthest, abs(((now - was + 180) % 360) - 180))
        last = now
    result[name] = {"steps": len(places) - 1, "steps_it_turned_with": turning, "went": went, "furthest": furthest,
                    "turned_by": ((last - was + 180) % 360) - 180, "turning": face.property("turning"),
                    "touches": len(touches) - touched}
    if lifted:
        send(QEvent.MouseButtonRelease, places[-1], down=False)

def go():
    taken_through("as the panel reported it", reported)
    on_the_ring = brought_in(470)
    taken_through("the same, on the ring", on_the_ring, lifted=False)
    # ... and then it goes somewhere, as a finger does: thirty degrees on, half a degree at a time.
    ended = math.degrees(math.atan2(on_the_ring[-1][1] - 540, on_the_ring[-1][0] - 540))
    was = face.property("turned")
    for step in range(1, 61):
        send(QEvent.MouseMove, on_a_circle(ended + step / 2))
    result["and then it goes round"] = {"turned_by": face.property("turned") - was, "turning": face.property("turning")}
    send(QEvent.MouseButtonRelease, on_a_circle(ended + 30), down=False)
    # A finger that goes round very slowly, a twentieth of a degree at each step...
    taken_through("a finger, very slowly", [on_a_circle(step / 20) for step in range(0, 401)])
    # ... and one that is unsteady as it goes: on by a tenth, back by a thirtieth, and so on.
    unsteady, at = [], 0.0
    for step in range(600):
        at += 0.1 if step % 2 == 0 else -0.033
        unsteady.append(on_a_circle(at))
    taken_through("a finger, unsteadily", unsteady)
    result["unsteadily, in all"] = at
    # Beyond the edge of the glass, in a corner of the square the panel counts in.
    bus.emit("sleep.begin")
    QTimer.singleShot(1500, beyond)

def beyond():
    for kind, down in ((QEvent.MouseButtonPress, True), (QEvent.MouseButtonRelease, False)):
        send(kind, (40, 1040), down)
    result["a tap beyond the glass, asleep"] = {"mode": face.property("mode"), "heard": list(heard)}
    for kind, down in ((QEvent.MouseButtonPress, True), (QEvent.MouseButtonRelease, False)):
        send(kind, (540, 70), down)
    result["a tap on the ring, asleep"] = {"mode": face.property("mode"), "heard": list(heard)}
    print(json.dumps(result))
    app.quit()

bus.emit("boot.complete")
QTimer.singleShot(1500, go)
app.exec()
'''


@pytest.fixture(scope="module")
def nobody(tmp_path_factory):
    """What the Orin NX's panel reported on 13 December with nobody touching it (a_touch_nobody_made.json:
    thirty seconds of it, 1605 places, read off the X server there), put to the screen as a touch."""
    ran = run(REPO / "aura", tmp_path_factory.mktemp("nobody") / "face.png", script=NOBODY,
              events=str(Path(__file__).parent / "a_touch_nobody_made.json"))
    assert ran.returncode == 0, ran.stdout + ran.stderr
    return json.loads(ran.stdout.splitlines()[-1])


def test_the_touch_nobody_made_is_as_it_was_recorded():
    """Beyond the edge of the round glass (540 from the middle), never lifted, and at another place at every
    step within a degree and a half: which is why the face trembled with it."""
    places = json.loads((Path(__file__).parent / "a_touch_nobody_made.json").read_text())
    out = [math.hypot(x - 540, y - 540) for x, y in places]
    angles = [math.degrees(math.atan2(y - 540, x - 540)) for x, y in places]
    assert len(places) == 1605 and 600 < min(out) and max(out) < 615
    assert 1.4 < max(angles) - min(angles) < 1.5


def test_a_touch_beyond_the_edge_of_the_glass_does_not_turn_the_face(nobody):
    """Until 13 December the ring was anything from 438 outwards, and this touch had hold of it: on the code
    as it was the face went with it at every one of the 1604 steps, 165 degrees of there and back in the
    thirty seconds, and was drawn 60 times a second meanwhile (replayed on the Mac)."""
    there = nobody["as the panel reported it"]
    assert there["went"] == 0 and there["steps_it_turned_with"] == 0 and not there["turning"]
    assert there["touches"] == 0, "and it is not a finger on the screen: a page still closes, and she still falls asleep"


def test_a_touch_that_trembles_on_the_ring_is_let_go_of_within_a_second(nobody):
    """The same touch where a finger could be. The panel reports it 54 times a second."""
    there = nobody["the same, on the ring"]
    assert 0 < there["steps_it_turned_with"] <= 54
    assert there["went"] < 6 and there["furthest"] < 1.5 and not there["turning"]


def test_a_touch_that_was_let_go_of_takes_the_ring_again_when_it_goes_somewhere(nobody):
    on = nobody["and then it goes round"]
    assert on["turning"] and 27 <= on["turned_by"] <= 28, "thirty degrees, but for the two and a half before it was a finger again"


def test_a_finger_that_goes_round_slowly_or_unsteadily_is_not_taken_for_one_that_trembles(nobody):
    slowly, unsteadily = nobody["a finger, very slowly"], nobody["a finger, unsteadily"]
    assert slowly["turned_by"] == pytest.approx(20, abs=0.01) and slowly["turning"]
    assert unsteadily["turned_by"] == pytest.approx(nobody["unsteadily, in all"], abs=0.2) and unsteadily["turning"]
    for finger in (slowly, unsteadily):
        assert finger["steps_it_turned_with"] > finger["steps"] - 40, "all the way, from when it had moved far enough to be a finger that turns"


def test_what_the_panel_reports_from_beyond_the_glass_wakes_nobody(nobody):
    assert nobody["a tap beyond the glass, asleep"] == {"mode": "asleep", "heard": []}
    assert nobody["a tap on the ring, asleep"] == {"mode": "rest", "heard": ["sleep.wake"]}
