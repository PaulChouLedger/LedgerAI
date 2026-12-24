"""A finger held on a control as long as it likes is still a tap (AuraKit and the pages' own rows).

The user, 23 December: "tapping screen sometimes doesnt register despite tap animation being visible". Qt's
TapHandler takes a press held longer than the platform's press-and-hold time (0.8 s) for a long press, and
then emits no `tapped` on release: the glass had dimmed under the finger all the while, and nothing came of
it. Every handler that taps on release says `longPressThreshold: 0`, which Qt 6.8 (the board's PySide6) takes
for "no long press".

The kit's controls are held here with a touch, on Qt's "offscreen" platform, in a process of their own with
the environment tools/ui/setup.sh makes. Skipped where that environment is not there.
"""
import json
import os
import re
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SCREEN = REPO / "aura" / "screen"
PYTHON = REPO / ".venv-ui" / "bin" / "python"


def test_every_handler_that_taps_on_release_has_no_long_press():
    without = []
    for path in sorted(SCREEN.rglob("*.qml")):
        for handler in re.findall(r"TapHandler \{.*?\}", path.read_text(), re.S):
            if "ReleaseWithinBounds" in handler and "longPressThreshold: 0" not in handler:
                without.append(f"{path.relative_to(REPO)}: {' '.join(handler.split())[:80]}")
    assert without == []


QML = '''
import QtQuick
import AuraKit
Rectangle {
    id: field
    width: 1080; height: 1080; color: "black"
    property var taps: ({})
    function tap(name) { var t = taps; t[name] = (t[name] || 0) + 1; taps = t }
    GlassRow { x: 100; y: 100; width: 640; height: 100; backdrop: field; icon: "upload"; label: "Update"; onTapped: field.tap("row") }
    GlassButton { x: 100; y: 300; size: 132; backdrop: field; icon: "chevron-left"; onTapped: field.tap("button") }
    Toggle { x: 400; y: 340; onTapped: field.tap("switch") }
    Keypad { id: pad; x: 300; y: 500 }
}
'''

RUN = r'''
import json, sys, time
from PySide6.QtCore import QObject, QPoint, QPointF, QUrl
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

def middle(item):
    p = item.mapToScene(QPointF(item.width() / 2, item.height() / 2))
    return QPoint(round(p.x()), round(p.y()))

def hold(item, seconds):
    at = middle(item)
    QTest.touchEvent(view, device).press(0, at, view).commit(); wait(seconds)
    QTest.touchEvent(view, device).release(0, at, view).commit(); wait(0.1)

kids = [k for k in root.childItems()]
for item in kids[:3]:
    hold(item, float(sys.argv[3]))
pad = kids[3]
def items(item):
    for kid in item.childItems():
        yield kid
        yield from items(kid)
key = [k for k in items(pad) if k.objectName() == "key 1"][0]
hold(key, float(sys.argv[3]))
taps = root.property("taps")
taps = taps.toVariant() if hasattr(taps, "toVariant") else taps
print("RESULT " + json.dumps({"taps": taps, "typed": pad.property("code")}))
'''


@pytest.mark.skipif(not PYTHON.exists(), reason="tools/ui/setup.sh has not been run here")
@pytest.mark.parametrize("held", [0.1, 1.2, 3.0])
def test_a_control_held_down_is_tapped_when_it_is_let_go(tmp_path, held):
    qml = tmp_path / "held.qml"
    qml.write_text(QML)
    done = subprocess.run([str(PYTHON), "-B", "-c", RUN, str(SCREEN), str(qml), str(held)],
                          capture_output=True, text=True, timeout=120, cwd=REPO,
                          env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
    assert done.returncode == 0, done.stderr[-3000:]
    result = [line for line in done.stdout.splitlines() if line.startswith("RESULT ")]
    assert result, done.stdout[-3000:] + done.stderr[-3000:]
    said = json.loads(result[0][len("RESULT "):])
    assert said == {"taps": {"row": 1, "button": 1, "switch": 1}, "typed": "1"}, f"held {held} s"
