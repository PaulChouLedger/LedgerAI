"""
dialog.shutdown -- The seconds between being told to shut down, or to restart, and doing it.

Told to shut down, Aura says so and counts the seconds; the screen shows them
(it is told each one). A tap on the screen in that time calls it off. When
the time is up she says goodbye, and the app powers the board off.

Told to restart (the row on the screen's Shut down page), it is the same
count with other words, and at its end the board is started again.

    listens: "shutdown.begin"                       she was told to shut down (conversation.py, the screen)
             "restart.begin"                        she was told to restart (the screen)
             "shutdown.abort"                       the screen was tapped
    emits:   "shutdown.tick"  secs_left=int of=int restart=bool
                                                    at the start, and as each second ends; `restart` when
                                                    what is counted to is a restart
             "shutdown.called_off"                  a tap came in time, whichever was counted
             "shutdown.execute"                     the time is up (aura.py powers the board off)
             "restart.execute"                      the time is up (aura.py starts the board again)

What it emits comes in order, and nothing after "shutdown.called_off": a
screen that shows what it is told last shows how the count stands.

"restart.execute" is all it takes to start the board again: another part
that has counted seconds of its own says it without these ten (the reset).
`restart_the_board` is what aura.py does at it.

Zero Qt imports: a screen draws the seconds it is told and counts nothing.
"""

from __future__ import annotations

import subprocess
import threading
import time

from core.bus import bus

SECONDS = 10                # from being told to the power going off
SECOND_S = 1.0              # how long each of them lasts
BEGINS_WITH = "Shutting down in ten seconds. Tap the screen to cancel."
ENDS_WITH = "Goodbye."
CALLED_OFF = "Shutdown cancelled."
GOODBYE_PATIENCE_S = 5.0    # the power goes off when the goodbye has been said, or after this long
# The same for a restart. What is said last is said before the board goes down, as the goodbye is.
RESTART_BEGINS_WITH = "Restarting in ten seconds. Tap the screen to cancel."
RESTART_ENDS_WITH = "Back in a moment."
RESTART_CALLED_OFF = "Restart cancelled."

# Starting the board again is systemd's to do, as root: the install gives the
# app's account a sudo rule for exactly this (APP_SYSTEMCTL_COMMANDS in
# setup/install_board.sh, its stage "system"). `-n`: on a board without the
# rule sudo says so and ends, and does not wait for a password nobody types.
RESTART_COMMAND = ["sudo", "-n", "systemctl", "reboot"]
RESTART_ANSWERS_WITHIN_S = 10.0     # systemctl says at once that the restart is on its way


def restart_the_board(run=subprocess.run) -> str:
    """Ask systemd to start the board again. "" when it said it will (the
    app is then ended by systemd with everything else), and otherwise why
    not, for the log: the board has no sudo rule for it, or this is no board."""
    try:
        asked = run(RESTART_COMMAND, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                    timeout=RESTART_ANSWERS_WITHIN_S)
    except Exception as error:
        return f"{type(error).__name__}: {error}"
    if asked.returncode:
        said = " ".join((asked.stderr or asked.stdout or "").split())
        return said or f"`{' '.join(RESTART_COMMAND)}` ended with {asked.returncode}"
    return ""


class Shutdown:
    def __init__(self, speaker) -> None:
        self._speaker = speaker
        self._lock = threading.Lock()
        self._called_off: threading.Event | None = None      # set by a tap; None while nothing is counted
        self._restart = False       # what is counted to is a restart
        bus.on("shutdown.begin", lambda **_kw: self._begin(restart=False))
        bus.on("restart.begin", lambda **_kw: self._begin(restart=True))
        bus.on("shutdown.abort", self._call_off)

    def _begin(self, restart: bool = False) -> None:
        with self._lock:
            if self._called_off is not None:
                return      # told twice, or to do the other: the count goes on, to what it was begun for
            self._called_off = called_off = threading.Event()
            self._restart = restart
        print(f"[shutdown] {'Restarting' if restart else 'Shutting down'} in {SECONDS} s; a tap on the screen calls it off")
        threading.Thread(target=self._count, args=(called_off, restart), daemon=True, name="shutdown").start()

    def _call_off(self, **_kw) -> None:
        with self._lock:
            called_off, self._called_off = self._called_off, None
            if called_off is None:
                return      # nothing is being counted
            restart = self._restart
            called_off.set()
            bus.emit("shutdown.called_off")
        print(f"[shutdown] {'The restart was called' if restart else 'Called'} off by a tap")
        self._speaker.interrupt()
        self._speaker.enqueue(RESTART_CALLED_OFF if restart else CALLED_OFF)

    def _count(self, called_off: threading.Event, restart: bool = False) -> None:
        """Whatever is said or put on the bus here is said with the lock
        held and the tap looked for first, so nothing of it follows a tap.
        Each second ends when it is due by the clock, however long those who
        hear of it took over the ones before."""
        began = time.monotonic()
        for left in range(SECONDS, -1, -1):
            with self._lock:
                if called_off.is_set():
                    return
                bus.emit("shutdown.tick", secs_left=left, of=SECONDS, restart=restart)
                if left == SECONDS:
                    self._speaker.enqueue(RESTART_BEGINS_WITH if restart else BEGINS_WITH)
                elif left == 0:
                    self._speaker.enqueue(RESTART_ENDS_WITH if restart else ENDS_WITH)
            due = began + (SECONDS - left + 1) * SECOND_S
            if left and called_off.wait(max(0.0, due - time.monotonic())):
                return
        until = time.monotonic() + GOODBYE_PATIENCE_S
        while self._speaker.is_playing() and time.monotonic() < until:
            if called_off.wait(0.05):
                return
        with self._lock:
            if called_off.is_set():
                return
            self._called_off = None     # too late for a tap
            print("[shutdown] The time is up")
            # Each on a line of its own: the tests that hold the screen and the simulation to what the
            # app says read the source for `bus.emit("name"`, and found only the first of two in one call.
            if restart:
                bus.emit("restart.execute")
            else:
                bus.emit("shutdown.execute")
