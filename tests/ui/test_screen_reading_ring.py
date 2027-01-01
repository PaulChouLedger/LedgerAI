"""While she reads documents through, the ring is a bar as far round as she has read, and it is still: it neither
swells nor does its glow breathe (Face.qml, the ring).

The user at the puck, 31 December: "when reading document, loading bezel bar at the top gets distorted given
pulsating bezel". Until then the bar breathed from 8 to 12 pixels every two seconds, inward only (its outer edge
holds), and its round end with it; and, as his film of the panel showed that evening ("distortion from pulsating
bar in the back"), its glow, a band outside the bar, brightened and dimmed with it. The screen runs here as in the app, in a process of its own with the
environment tools/ui/setup.sh makes, on Qt's "offscreen" platform. Skipped where that environment is not there.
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
from core.bus import bus
from screen.screen import Screen

app = QGuiApplication([])
shown = Screen(side=540, setup=False)
face = shown.view.rootObject()
ring = face.findChild(QObject, "ring")
seen = []

def note():
    seen.append({"thickness": ring.property("thickness"), "glow": ring.property("glow"), "sweep": ring.property("sweep"),
                 "reads": face.property("readShown")})

def the_app():
    time.sleep(0.5)
    bus.emit("boot.complete")
    time.sleep(0.3)
    bus.emit("reading.begin", documents=1, parts=40, done=12, left_s=200)
    time.sleep(2.0)                             # the face has come to say it, and the ring to where she is
    for _ in range(25):                         # more than one breath, which is two seconds
        QTimer.singleShot(0, app, note)
        time.sleep(0.1)
    QTimer.singleShot(0, app, lambda: (print(json.dumps(seen)), app.quit()))

threading.Thread(target=the_app, daemon=True).start()
app.exec()
'''


@pytest.fixture(scope="module")
def seen():
    ran = subprocess.run([str(PYTHON), "-B", "-c", RUN, str(REPO / "aura")], capture_output=True, text=True, timeout=120,
                         env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
    assert ran.returncode == 0, ran.stdout + ran.stderr
    return json.loads(ran.stdout.splitlines()[-1])


def test_the_face_says_that_she_reads_and_the_ring_is_as_far_round_as_she_has(seen):
    assert all(one["reads"] for one in seen)
    assert all(abs(one["sweep"] - 360 * 12 / 41) < 1 for one in seen), "twelve parts of forty, and one for the document"


def test_the_bar_keeps_one_thickness_through_a_breath(seen):
    assert max(one["thickness"] for one in seen) - min(one["thickness"] for one in seen) < 0.01


def test_nor_does_its_glow_breathe(seen):
    assert max(one["glow"] for one in seen) - min(one["glow"] for one in seen) < 0.01
