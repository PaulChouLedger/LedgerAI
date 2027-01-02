"""The passcode's keypad (aura/screen/AuraKit/Keypad.qml): how large its keys are, and where a finger types.

The user, 1 January, 18:11: "Make passcode touchpad buttons larger to make easier to use". The keys were 100
across with 20 between them; they are 116, and a key is touched anywhere in its share of the pad, so a finger
that lands in the gap between two keys types the nearer one. The pad is on the lock's page and the Security
page (Proof.qml), with round buttons 828 down under it, which it must not reach.

Touched here as a finger does, on Qt's "offscreen" platform, in a process of its own with the environment
tools/ui/setup.sh makes. Skipped where that environment is not there.
"""
import json
import os
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SCREEN = REPO / "aura" / "screen"
PYTHON = REPO / ".venv-ui" / "bin" / "python"

QML = '''
import QtQuick
import AuraKit
import "%s"
Rectangle {
    width: 1080; height: 1080; color: "black"
    Proof { id: proof; by: "passcode"; title: "Locked"; prompt: "Enter the passcode" }
}
'''

RUN = r'''
import json, sys, time
from PySide6.QtCore import QPoint, QPointF, QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest

app = QGuiApplication([])
view = QQuickView()
view.engine().addImportPath(sys.argv[1])
view.setSource(QUrl.fromLocalFile(sys.argv[2]))
assert view.status() == QQuickView.Ready, [e.toString() for e in view.errors()]
view.resize(1080, 1080); view.show()
QTest.qWaitForWindowExposed(view)
root = view.rootObject()
device = QTest.createTouchDevice()

def wait(s):
    end = time.monotonic() + s
    while time.monotonic() < end:
        app.processEvents(); time.sleep(0.005)

def items(item):
    for kid in item.childItems():
        yield kid
        yield from items(kid)

everything = list(items(root))
pad = [k for k in everything if k.objectName() == "keypad"][0]
keys = {k.objectName()[4:]: k for k in everything if k.objectName().startswith("key ")}

def box(item):
    p = item.mapToScene(QPointF(0, 0))
    return [p.x(), p.y(), item.width(), item.height()]

def touch(x, y):
    at = QPoint(round(x), round(y))
    QTest.touchEvent(view, device).press(0, at, view).commit(); wait(0.05)
    QTest.touchEvent(view, device).release(0, at, view).commit(); wait(0.1)

def typed_at(x, y):
    pad.setProperty("code", "")
    touch(x, y)
    return pad.property("code")

one, two, four, nought = (box(keys[k]) for k in ("1", "2", "4", "0"))
across = two[0] - (one[0] + one[2])          # the gap between 1 and 2
down = four[1] - (one[1] + one[3])           # the gap between 1 and 4
said = {
    "keys": {name: box(key)[2:] for name, key in keys.items()},
    "pad": box(pad),
    "middle": typed_at(one[0] + one[2] / 2, one[1] + one[3] / 2),
    # In the gap between 1 and 2, a little nearer the one and then the other; and between 1 and 4.
    "nearer one": typed_at(one[0] + one[2] + across / 2 - 3, one[1] + one[3] / 2),
    "nearer two": typed_at(one[0] + one[2] + across / 2 + 3, one[1] + one[3] / 2),
    "over four": typed_at(one[0] + one[2] / 2, one[1] + one[3] + down / 2 - 2),
    "nearer four": typed_at(one[0] + one[2] / 2, one[1] + one[3] + down / 2 + 2),
    # Left of the nought is no key, and nothing is typed there.
    "left of nought": typed_at(nought[0] - nought[2] / 2 - across, nought[1] + nought[3] / 2),
}
print("RESULT " + json.dumps(said))
'''


@pytest.fixture(scope="module")
def said(tmp_path_factory):
    if not PYTHON.exists():
        pytest.skip("tools/ui/setup.sh has not been run here")
    qml = tmp_path_factory.mktemp("keypad") / "keypad.qml"
    qml.write_text(QML % SCREEN.as_uri())
    done = subprocess.run([str(PYTHON), "-B", "-c", RUN, str(SCREEN), str(qml)], capture_output=True, text=True,
                          timeout=120, cwd=REPO, env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
    assert done.returncode == 0, done.stderr[-3000:]
    result = [line for line in done.stdout.splitlines() if line.startswith("RESULT ")]
    assert result, done.stdout[-3000:] + done.stderr[-3000:]
    return json.loads(result[0][len("RESULT "):])


def test_the_keys_are_116_across(said):
    assert sorted(said["keys"]) == sorted(list("0123456789") + ["back"])
    assert all(size == [116, 116] for size in said["keys"].values()), said["keys"]


def test_the_pad_stays_above_the_buttons_under_it_and_in_the_middle(said):
    x, y, width, height = said["pad"]
    assert x + width / 2 == 540 and y + height <= 828 - 24, said["pad"]
    assert y >= 206 + 2 * 28, "under the prompt's first line at least"


def test_a_finger_in_a_gap_types_the_nearer_key(said):
    assert (said["middle"], said["nearer one"], said["nearer two"]) == ("1", "1", "2")
    assert (said["over four"], said["nearer four"]) == ("1", "4")
    assert said["left of nought"] == ""
