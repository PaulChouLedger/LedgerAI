"""While the Wi-Fi page is open the screen says so on the bus, and the listener does not listen (screen.py,
speech/listener.py).

The lead, 24 December: a new board on no network opened the Wi-Fi page by itself, and while the network
was typed in she listened and answered. The screen says "wifi.typing" with `on` when its page becomes the
Wi-Fi page and when it stops being it, once each.

The screen runs here as in the app, in a process of its own with the environment tools/ui/setup.sh makes, on
Qt's "offscreen" platform. Skipped where that environment is not there.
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
told = []
bus.on("wifi.typing", lambda on=None, **_: told.append(on))
bus.emit("boot.complete")
seen = {}
shown._turn(lambda: shown._face.open("settings"))
seen["settings"] = list(told)
shown._turn(lambda: shown._face.open("wifi"))
seen["wifi"] = list(told)
shown._turn(lambda: shown._face.open("wifi"))
seen["again"] = list(told)
shown._turn(lambda: shown._face.back())
seen["back"] = list(told)
print("RESULT " + json.dumps(seen))
'''


def test_the_screen_says_when_the_wifi_page_is_open_and_when_it_is_left(tmp_path):
    done = subprocess.run([str(PYTHON), "-B", "-c", RUN, str(REPO / "aura"), str(tmp_path / "app_settings.json")],
                          capture_output=True, text=True, timeout=120, cwd=REPO,
                          env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
    assert done.returncode == 0, done.stderr[-3000:]
    result = [line for line in done.stdout.splitlines() if line.startswith("RESULT ")]
    assert result, done.stdout[-3000:] + done.stderr[-3000:]
    seen = json.loads(result[0][len("RESULT "):])
    assert seen == {"settings": [], "wifi": [True], "again": [True], "back": [True, False]}
