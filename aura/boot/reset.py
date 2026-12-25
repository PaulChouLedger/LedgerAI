"""
boot.reset -- Everything of the user's is erased, and she starts again as a new device.

The way back when the passcode is forgotten and the voice is not recognised
(the user, 14 December). It is asked for at the screen, locked or not, by
whoever is there: that is its point, and it is why it erases everything and
not only what opens her. The screen has it confirmed (a press that is held)
and says "reset.begin"; then the seconds are counted here, as the shutdown's
are (dialog/shutdown.py), she says aloud what is about to happen, and a tap
calls it off. So does opening her: whoever can open her does not need it.

    listens: "reset.begin"                      it was asked for and confirmed at the screen
             "reset.abort"                      the screen was tapped
             "lock.opened"                      she was opened meanwhile: called off
    emits:   "reset.tick"  secs_left=int of=int at the start, and as each second ends
             "reset.called_off"                 a tap came in time, or she was opened
             "files.forget"                     to the upload page, as the screen's files page says it
             "reset.done"                       everything is erased; she says so
             "restart.execute"                  when she has said it: the board is to be started again (aura.py)

The phones and computers that were let in are forgotten by the upload page
when it hears "reset.done" (device/upload.py), and the saved Wi-Fi networks
by the Wi-Fi when it hears it (device/wifi.py, Aura connectivity's), so that
she starts again on no network, as a new device does. Not at "files.forget":
that it does not do while she is locked, and locked is when a reset is
asked for. Their file is erased here with the rest.

What is erased is everything in data/ but what is named in KEPT, and every
setting but those in KEPT_SETTINGS. It is said that way round so that a file
somebody adds to data/ later, or one left there by code that is gone, is
erased without anybody having thought of it. The folder the documents
arrive in is emptied and left where it is (EMPTIED). What opens her goes
last: a reset the power cuts short leaves her locked, with less on her, and
it can be asked for again.

Then the board is started again (the user, 14 December: "have the reset
restart the whole board instead of just the app, which clears the log").
The journal has what was asked and answered, and the Orin NX keeps it in
memory alone, so it is gone with the restart. The reset says
"restart.execute", which is all it takes (dialog/shutdown.py): aura.py asks
systemd for the restart and ends the app. **On a board that has no sudo
rule for the restart yet** (the install's stage "system" gives it) aura.py
says in the log that the board was not restarted, and ends the app alone,
which its unit starts again ten seconds later (Restart=always): she is a
new device all the same, and the journal is as it was. Should nothing have
ended the app ENDED_WITHIN_S later, the reset ends it itself.

Either way nothing of the user's is left in the memory of any part (the
conversation's last turns, the list of documents, the name), she has
nothing to be opened with and so is not locked, and the screen shows the
setup of a new device.

The files are deleted, not written over: somebody who takes the disk out
of the device may find what was on it.
The log says how many things were erased, and never a file's name.
"""

from __future__ import annotations

import os
import shutil
import signal
import threading
import time
from pathlib import Path
from typing import Callable, Optional

from core.bus import bus
from core.config import DATA_DIR
from core.state import state

SECONDS = 10                # from "reset.begin" to the erasing
SECOND_S = 1.0              # how long each of them lasts
BEGINS_WITH = "Erasing everything on this device in ten seconds. Tap the screen to cancel."
CALLED_OFF = "Nothing was erased."
ENDS_WITH = "Everything is erased. I am starting again as a new device."
SAID_WITHIN_S = 8.0         # the board is started again when that has been said, or after this long
ENDED_WITHIN_S = 20.0       # the app has ended this long after that, or the reset ends it itself

# What a reset leaves in data/: the device's own, with nothing of the user's in it.
KEPT = (
    "app_settings.json",        # the settings; those of the user are taken out of it (KEPT_SETTINGS)
    "app_settings.json.new",    # the same, while it is written
    "upload_cert.pem",          # the device's certificate for the upload page, and its key
    "upload_key.pem",
    "update_url",               # where the pucks' update is fetched from
    "kept_sounds",              # her first line at the boot, in her own voice
    "voicelines",               # lines recorded for every device
)
# The settings a reset leaves as they are; every other goes back to what a new device has.
# The puck's name is not among them (the user, 25 December: "Resetting device should reset name fields"):
# the setup after a reset begins with empty keys, as a new device's does.
KEPT_SETTINGS = ("wake_word_enabled", "dock", "color_scheme", "volume", "face_turned")
# What opens her, and so is erased last.
LAST = ("voice_profiles", "lock.json", "lock.json.new", "passcode.json", "passcode.json.new")
# Folders that are emptied and left where they are: the ingest looks at this
# one every two seconds and ends when it is not there (rag/index.py), and the
# upload page puts a document into it.
EMPTIED = ("input",)


def _remove(path: Path) -> None:
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    else:
        path.unlink()


def _to_erase(data_dir: Path) -> list[Path]:
    """What is in `data_dir` that a reset does not keep: each thing there,
    and of a folder that is left where it is, each thing in it."""
    found: list[Path] = []
    try:
        there = sorted(data_dir.iterdir())
    except OSError:
        return found
    for entry in there:
        if entry.name in KEPT:
            continue
        if entry.name in EMPTIED and entry.is_dir() and not entry.is_symlink():
            try:
                found += sorted(entry.iterdir())
            except OSError:
                found.append(entry)
        else:
            found.append(entry)
    return found


def erase(data_dir: Optional[Path] = None, settings=None) -> list[str]:
    """Erase everything of the user's in `data_dir` and in the settings.
    Returns what could not be erased, as lines for the log (none names a
    file of the user's)."""
    data_dir = Path(data_dir) if data_dir else Path(DATA_DIR)
    settings = state if settings is None else settings
    not_erased: list[str] = []

    def gone(paths: list[Path]) -> int:
        erased = 0
        for path in paths:
            try:
                _remove(path)
                erased += 1
            except FileNotFoundError:
                pass
            except OSError as error:
                # A document's name is the user's, and is not written down.
                what = ("a document" if path.parent != data_dir
                        else path.name if path.name in LAST + ("embeddings", "upload_sessions.json", "reports")
                        else "something in data/")
                not_erased.append(f"{what}: {type(error).__name__}")
        return erased

    there = _to_erase(data_dir)
    documents = sum(1 for path in there if path.parent != data_dir)
    first = gone([path for path in there if path.name not in LAST or path.parent != data_dir])

    # The user's name, and that the device was set up. Settings that were
    # never read are read first: one of them written alone would be the file.
    cleared = 0
    if not getattr(settings, "_data", True):
        settings.load()
    for key, new in getattr(settings, "_FIELDS", {}).items():
        if key in KEPT_SETTINGS:
            continue
        try:
            if settings.get(key) != new:
                settings.set(key, new)
                cleared += 1
        except Exception as error:
            not_erased.append(f"the setting {key}: {type(error).__name__}")

    last = gone([path for path in there if path.name in LAST and path.parent == data_dir])
    print(f"[reset] Erased: {first + last} things in data/ ({documents} documents among them, and what opens her last) "
          f"and {cleared} settings" + (f". NOT erased: {'; '.join(not_erased)}" if not_erased else ""))
    return not_erased


def left(data_dir: Optional[Path] = None) -> list[str]:
    """What is in `data_dir` that a reset does not keep, by name."""
    data_dir = Path(data_dir) if data_dir else Path(DATA_DIR)
    return sorted(str(path.relative_to(data_dir)) for path in _to_erase(data_dir))


def _end_the_app() -> None:
    """End the app, as systemd does when it stops the unit; the unit starts
    it again ten seconds later (Restart=always in aura4.service)."""
    os.kill(os.getpid(), signal.SIGTERM)


def _start_the_board_again() -> None:
    """The last thing a reset does. "restart.execute" is heard by aura.py,
    which asks systemd to start the board again and ends the app, and says
    in the log when the board did not let it (dialog/shutdown.py). The app
    is over before this comes back, or moments after; where nobody heard
    it, it is ended here, so that she is never left erased and running."""
    try:
        bus.emit("restart.execute")
    except Exception as error:
        print(f"[reset] Asking for the board's restart failed: {type(error).__name__}: {error}")
    time.sleep(ENDED_WITHIN_S)
    print(f"[reset] The app is still running {ENDED_WITHIN_S:.0f} s after the board was asked to start again: "
          "it is ended here, and its unit starts it again. The board's log is as it was")
    _end_the_app()


class Reset:
    def __init__(self, data_dir: Optional[Path] = None, settings=None,
                 restart: Optional[Callable[[], None]] = None) -> None:
        self._data_dir = Path(data_dir) if data_dir else Path(DATA_DIR)
        self._settings = settings
        self._restart = restart or _start_the_board_again
        self.speaker = None                     # given when the app has started (Lock.start); none is begun before
        self._lock = threading.Lock()
        self._called_off: Optional[threading.Event] = None      # set by a tap; None while nothing is counted
        bus.on("reset.begin", self._begin)
        bus.on("reset.abort", lambda **_kw: self._call_off("a tap"))
        bus.on("lock.opened", lambda **_kw: self._call_off("she was opened"))

    def _say(self, text: str) -> None:
        try:
            self.speaker.enqueue(text)
        except Exception as error:
            print(f"[reset] A line was not said: {type(error).__name__}: {error}")

    def _begin(self, **_kw) -> None:
        with self._lock:
            if self.speaker is None:
                print("[reset] Asked for before she had started: not begun")
                return
            if self._called_off is not None:
                return      # asked for twice: the count goes on
            self._called_off = called_off = threading.Event()
        print(f"[reset] Everything of the user's is erased in {SECONDS} s; a tap on the screen calls it off")
        threading.Thread(target=self._count, args=(called_off,), daemon=True, name="reset").start()

    def _call_off(self, why: str) -> None:
        with self._lock:
            called_off, self._called_off = self._called_off, None
            if called_off is None:
                return      # nothing is being counted, or it is too late
            called_off.set()
            bus.emit("reset.called_off")
        print(f"[reset] Called off: {why}. Nothing was erased")
        try:
            self.speaker.interrupt()
        except Exception:
            pass
        self._say(CALLED_OFF)

    def _count(self, called_off: threading.Event) -> None:
        """Whatever is said or put on the bus here is said with the lock
        held and the tap looked for first, so nothing of it follows a tap.
        Each second ends when it is due by the clock."""
        began = time.monotonic()
        for left_s in range(SECONDS, -1, -1):
            with self._lock:
                if called_off.is_set():
                    return
                bus.emit("reset.tick", secs_left=left_s, of=SECONDS)
                if left_s == SECONDS:
                    self._say(BEGINS_WITH)
            due = began + (SECONDS - left_s + 1) * SECOND_S
            if left_s and called_off.wait(max(0.0, due - time.monotonic())):
                return
        with self._lock:
            if called_off.is_set():
                return
            self._called_off = None     # too late for a tap
        print("[reset] The time is up")
        # Everything in data/, the file of the phones and computers that were
        # let in among it. The upload page has them in its memory as well, and
        # forgets them at "reset.done", locked or not; "files.forget" it does
        # only while she is open.
        bus.emit("files.forget")
        erase(self._data_dir, self._settings)
        bus.emit("reset.done")
        self._say(ENDS_WITH)
        until = time.monotonic() + SAID_WITHIN_S
        time.sleep(min(0.3, SAID_WITHIN_S))     # until she has begun to say it
        while time.monotonic() < until:
            try:
                if not self.speaker.is_playing():
                    break
            except Exception:
                break
            time.sleep(0.05)
        # What another part put there since (the ingest saving the index it
        # had in its memory, an upload that was on its way) goes too.
        if left(self._data_dir):
            print("[reset] Something was put in data/ since; it is erased as well")
            erase(self._data_dir, self._settings)
        print("[reset] The board is asked to start again, which clears its log of what was said to her")
        self._restart()
