"""The conversation on the screen moves from one state to the next over frames, not at once (Face.qml's list and
AuraKit/SpeechBubble.qml).

The user at the puck, 31 December: the "growing bubble flashes when changing to new bubble instead of having a
smooth transition". Until then each sentence she said made her bubble its new height in one frame and the list
jumped up with it (162 px in a frame, in the recording this test is made from), a new bubble came whole and the
turns above jumped to make room, and the bubble went from the phrase that fills the wait to the dots and to her
answer's width at once (491 px). The screen runs here as in the app, in a process of its own with the environment
tools/ui/setup.sh makes, on Qt's "offscreen" platform, and every frame is noted as it is drawn. Skipped where that
environment is not there. Every word is made up.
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
listed = face.findChild(QObject, "conversation")
frames, t0 = [], time.monotonic()

def drawn(item=None):
    for child in QQuickItem.childItems(item or face):
        if child.property("visible"):
            yield child
            yield from drawn(child)

def note():
    bubbles = [[round(item.mapToItem(face, 0, 0).y()), round(item.property("width")), round(item.property("height"))]
               for item in drawn() if item.objectName() in ("heard", "answer", "before")]
    frames.append({"t": time.monotonic() - t0, "y": listed.property("contentY"), "bubbles": bubbles})

shown.view.frameSwapped.connect(note)

def the_app():
    for wait, step, said in json.loads(sys.argv[2]):
        time.sleep(wait)
        bus.emit(step, **said)
    time.sleep(1.5)
    QTimer.singleShot(0, app, lambda: (print(json.dumps(frames)), app.quit()))

threading.Thread(target=the_app, daemon=True).start()
app.exec()
'''

SAID = ["The plumber is Dev Okafor.", "He came on the third of March to fix the kitchen sink, and stayed for two hours.",
        "His number is on the invoice, with the hours he answers on weekdays and on Saturdays."]


def asked(question, sentences, filler):
    steps = [[0.6, "listener.state", {"state": "listening"}], [1.0, "listener.state", {"state": "transcribing"}],
             [0.3, "transcript.heard", {"text": question}], [0.05, "llm.started", {"text": question}],
             [0.05, "listener.state", {"state": "waiting"}],
             [0.5, "llm.filler", {"text": filler}], [0.02, "tts.started", {}], [0.02, "tts.sentence", {"text": filler}],
             [0.8, "tts.finished", {}]]
    for sentence in sentences:
        steps += [[0.6, "tts.started", {}], [0.02, "tts.sentence", {"text": sentence}], [1.2, "tts.finished", {}]]
    return steps + [[0.2, "llm.finished", {}]]


@pytest.fixture(scope="module")
def frames():
    steps = [[0.5, "boot.complete", {}], [0.3, "listener.state", {"state": "waiting"}]] + \
        asked("Who is the plumber?", SAID, "Let me look.") + asked("And what did he charge?", SAID[:1], "One moment.")
    ran = subprocess.run([str(PYTHON), "-B", "-c", RUN, str(REPO / "aura"), json.dumps(steps)], capture_output=True, text=True,
                         timeout=180, env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
    assert ran.returncode == 0, ran.stdout + ran.stderr
    return json.loads(ran.stdout.splitlines()[-1])


def moves(frames):
    """For each two frames drawn one after the other (not over 50 ms apart: a frame the machine did not draw is no
    move of the face's), the most the list scrolled and the most a bubble moved or changed size."""
    for one, next_one in zip(frames, frames[1:]):
        if next_one["t"] - one["t"] > 0.05 or len(one["bubbles"]) != len(next_one["bubbles"]):
            continue
        yield max([abs(next_one["y"] - one["y"])] + [abs(b - a) for x, y in zip(one["bubbles"], next_one["bubbles"])
                                                      for a, b in zip(x, y)])


def test_the_conversation_is_drawn_frame_by_frame_often_enough_to_tell(frames):
    assert len(frames) > 300 and sum(1 for _ in moves(frames)) > 300


def test_no_bubble_and_no_scroll_moves_a_bubbles_height_in_one_frame(frames):
    """A line of words is 54 high and a bubble of one line 112: a move of either in one frame is what was seen as a
    flash. 350 ms from one size to the next is about 35 px in the quickest 50 ms of it."""
    assert max(moves(frames)) <= 60


def test_the_turns_above_do_not_jump_in_the_frame_a_new_bubble_comes(frames):
    """The user at the puck, 1 January: "the dynamic growing and scrolling is choppy". The list had a gap of its own
    between two rows, 24, which was there whole in the frame a row was added: every turn above went up by it in
    that frame and then on, smoothly, by the new row's height. (The test over this one leaves out two frames with
    a different number of bubbles, which is how it passed.) The gap is the row's own now and comes with it."""
    jumps = [abs(next_one["bubbles"][0][0] - one["bubbles"][0][0]) for one, next_one in zip(frames, frames[1:])
             if next_one["t"] - one["t"] <= 0.05 and len(next_one["bubbles"]) == len(one["bubbles"]) + 1 >= 3]
    assert len(jumps) == 2, "her first answer under two turns... and his second question and her second answer under more"
    assert max(jumps) <= 8


def test_her_bubble_grows_to_the_whole_answer_and_the_list_follows_it(frames):
    last = frames[-1]
    assert len(last["bubbles"]) == 4, "his two questions and her two answers"
    hers = last["bubbles"][-1]
    assert hers[2] == 112 and hers[0] + hers[2] <= 318 + 406 + 1, "the last is whole, and at the list's end"
    assert max(f["bubbles"][1][2] for f in frames if len(f["bubbles"]) >= 2) > 300, "her first answer grew to three sentences"
