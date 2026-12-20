"""How long she stays open with nothing happening is chosen on the Security page and kept (SecurityPage.qml,
face.py, screen.py, core/state.py).

The user, 20 December: "add timeout lock time period toggle with options under security so that user can set
how long aura stays open for before locking and going to sleep". The screen keeps it in the app's settings,
as it keeps how the face is turned, and the conversation reads it there (dialog/conversation.py); a reset
erases it with the user's other settings.

The screen runs here as in the app, in a process of its own with the environment tools/ui/setup.sh makes, on
Qt's "offscreen" platform, with settings of its own in a folder of the test's. Two starts: the first taps the
row twice, the second is a later start that opens the page. Skipped where that environment is not there.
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
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import core.config
core.config.SETTINGS_FILE = Path(sys.argv[2])   # the settings of this run, not the repo's
from PySide6.QtCore import QMetaObject, QObject
from PySide6.QtGui import QGuiApplication
from core.bus import bus
from core.state import state
from screen.screen import Screen

class Light:                                    # in the place of the panel's light, which is not there here
    lit = True
    def put(self, lit): pass
    def close(self): pass

app = QGuiApplication([])
app.setQuitOnLastWindowClosed(False)
state.load()
shown = Screen(side=540, setup=False, backlight=Light())
face = shown.view.rootObject()
bus.emit("boot.complete")
seen = {}

def row():
    return [item for item in face.findChildren(QObject) if item.objectName() == "timeout"][0]

def now():
    kept = json.loads(core.config.SETTINGS_FILE.read_text()) if core.config.SETTINGS_FILE.exists() else {}
    return {"page": face.property("page"), "row": row().property("detail"), "kept": kept.get("asleep_after_min")}

shown._turn(lambda: shown._face.open("security"))
seen["opened"] = now()
for tap in range(int(sys.argv[3])):
    QMetaObject.invokeMethod(row(), "tapped")    # what a finger on the row does
    app.processEvents()
    seen["tapped %d" % (tap + 1)] = now()
print("RESULT " + json.dumps(seen))
'''


def started(settings: Path, taps: int = 0) -> dict:
    done = subprocess.run([str(PYTHON), "-B", "-c", RUN, str(REPO / "aura"), str(settings), str(taps)],
                          capture_output=True, text=True, timeout=120, cwd=REPO,
                          env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
    assert done.returncode == 0, done.stderr[-3000:]
    result = [line for line in done.stdout.splitlines() if line.startswith("RESULT ")]
    assert result, done.stdout[-3000:] + done.stderr[-3000:]
    return json.loads(result[0][len("RESULT "):])


@pytest.fixture(scope="module")
def two_starts(tmp_path_factory):
    settings = tmp_path_factory.mktemp("asleep_after") / "app_settings.json"
    return started(settings, taps=2), started(settings)


def test_a_new_device_stays_open_fifteen_minutes_and_each_tap_is_the_next_choice_and_kept(two_starts):
    first, _ = two_starts
    assert first["opened"] == {"page": "security", "row": "15 minutes", "kept": 15}, "as before there was a choice"
    assert (first["tapped 1"]["row"], first["tapped 1"]["kept"]) == ("30 minutes", 30)
    assert (first["tapped 2"]["row"], first["tapped 2"]["kept"]) == ("1 hour", 60)


def test_at_a_later_start_the_page_shows_what_was_chosen(two_starts):
    _, later = two_starts
    assert later["opened"] == {"page": "security", "row": "1 hour", "kept": 60}
