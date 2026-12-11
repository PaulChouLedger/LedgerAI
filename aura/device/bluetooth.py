"""Starts the Bluetooth server, which takes files from the AuraConnect app
on a Mac and puts them in data/input/ for the ingest.

The server (device/ble_server.py) is a program of its own beside the app:
its work would otherwise wait its turn behind the app's. It says which
process it is in a file, and one that is already running is left alone, so
the app can be started again without it being started twice. It is not
ended with the app.
"""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
from pathlib import Path

SERVER = Path(__file__).with_name("ble_server.py")
PID_FILE = Path("/tmp/aura_ble.pid")     # where the server writes which process it is (PID_FILE in ble_server.py)
LOG_FILE = Path("/tmp/ble.log")          # what the server prints
STARTS_WITHIN_S = 6.0                    # BlueZ can be slow to let go of a server that has just ended


def running() -> bool:
    """Whether the server is running: its file names a process there is."""
    try:
        os.kill(int(PID_FILE.read_text().strip()), 0)
    except (OSError, ValueError):
        return False
    return True


def start() -> None:
    """Start the server unless it is running. Whoever asks is not kept
    waiting; the log says whether it started."""
    threading.Thread(target=_start, daemon=True, name="bluetooth").start()


def _start() -> None:
    if running():
        print("[bluetooth] The server is already running")
        return
    with open(LOG_FILE, "a") as log:
        subprocess.Popen([sys.executable, "-u", str(SERVER), "--daemon"], stdout=log, stderr=subprocess.STDOUT,
                         cwd=SERVER.parent)
    patience_ends = time.monotonic() + STARTS_WITHIN_S
    while time.monotonic() < patience_ends:
        if running():
            print("[bluetooth] The server is started")
            return
        time.sleep(0.1)
    print(f"[bluetooth] The server did not start; {LOG_FILE} says why")
