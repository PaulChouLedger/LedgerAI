"""The Telegram handle typed for the first report of a problem is kept, and later reports do not ask for it
(face.py, screen.py, core/state.py).

The user, 20 December: "save telegram username after typing it in the first time when reporting a problem.
lets assume its one puck per user". The screen keeps it in the app's settings, as it keeps how the face is
turned; a reset erases it with the user's other settings (boot/reset.py keeps only KEPT_SETTINGS).

The screen runs here as in the app, in a process of its own with the environment tools/ui/setup.sh makes, on
Qt's "offscreen" platform, with settings of its own in a folder of the test's. Two starts: the first types a
handle, the second is a later start that opens the report page. Skipped where that environment is not there.
"""
import json
import os
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
PYTHON = REPO / ".venv-ui" / "bin" / "python"
HANDLE = "made_up_handle"

pytestmark = pytest.mark.skipif(not PYTHON.exists(), reason="tools/ui/setup.sh has not been run here")

RUN = r'''
import json, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import core.config
core.config.SETTINGS_FILE = Path(sys.argv[2])   # the settings of this run, not the repo's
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

def now():
    kept = json.loads(core.config.SETTINGS_FILE.read_text()) if core.config.SETTINGS_FILE.exists() else {}
    return {"page": face.property("page"), "report": face.property("report"), "handle": face.property("handle"),
            "kept": kept.get("telegram_handle")}

shown._turn(lambda: shown._face.open("report"))
seen["opened"] = now()
if sys.argv[3]:
    shown._turn(lambda: shown._use_handle(sys.argv[3]))       # as Next on the keys does
    seen["typed"] = now()
print("RESULT " + json.dumps(seen))
'''


def started(settings: Path, typed: str = "") -> tuple[dict, str]:
    done = subprocess.run([str(PYTHON), "-B", "-c", RUN, str(REPO / "aura"), str(settings), typed],
                          capture_output=True, text=True, timeout=120, cwd=REPO,
                          env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
    assert done.returncode == 0, done.stderr[-3000:]
    result = [line for line in done.stdout.splitlines() if line.startswith("RESULT ")]
    assert result, done.stdout[-3000:] + done.stderr[-3000:]
    said = "\n".join(line for line in (done.stdout + done.stderr).splitlines() if not line.startswith("RESULT "))
    return json.loads(result[0][len("RESULT "):]), said


@pytest.fixture(scope="module")
def two_starts(tmp_path_factory):
    settings = tmp_path_factory.mktemp("handle") / "app_settings.json"
    first = started(settings, "@" + HANDLE)
    later = started(settings)
    return first, later


def test_the_first_report_asks_for_the_handle_and_it_is_kept(two_starts):
    (first, said), _ = two_starts
    assert first["opened"] == {"page": "report", "report": "handle", "handle": "", "kept": None}
    assert first["typed"] == {"page": "report", "report": "listening", "handle": HANDLE, "kept": HANDLE}, \
        "kept without its sign, as Telegram's own name for it"
    assert HANDLE not in said, "the handle is never written in the log"


def test_at_a_later_start_the_report_goes_straight_to_what_went_wrong(two_starts):
    _, (later, said) = two_starts
    assert later["opened"] == {"page": "report", "report": "listening", "handle": HANDLE, "kept": HANDLE}
    assert HANDLE not in said
