"""The app's screen alone on the X server, made as aura.py makes it. It says each thing a finger caused.

    python3 face_alone.py AURA_FOLDER [--as-qt-has-it]

--as-qt-has-it takes away what the screen puts between the X server and Qt (aura/screen/devices.py), so that
Qt is told when a device has gone, as it is in any Qt program.
"""
import faulthandler
import os
import sys
import time

faulthandler.enable()               # a fall says which thread it was, and where in Python
sys.path.insert(0, sys.argv[1])
from PySide6.QtCore import QTimer                   # noqa: E402
from PySide6.QtGui import QGuiApplication           # noqa: E402
from core.bus import bus                            # noqa: E402
from screen.screen import Screen                    # noqa: E402

app = QGuiApplication([])
shown = Screen(logs=True, setup=False)
if "--as-qt-has-it" in sys.argv and shown._stays is not None:
    app.removeNativeEventFilter(shown._stays)
    print("[face] Qt is told when a device has gone, as in any Qt program", flush=True)
for event in ("screen.touched", "mute.toggled"):
    bus.on(event, lambda event=event, **said: print(f"[face] {event} {said} at {time.monotonic():.2f}", flush=True))
QTimer.singleShot(1500, lambda: bus.emit("boot.complete"))
print(f"[face] started, pid {os.getpid()}, on {app.platformName()}", flush=True)
app.exec()
