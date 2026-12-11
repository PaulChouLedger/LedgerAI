"""
dialog.shutdown -- The seconds between being told to shut down and doing it.

Told to shut down, Aura says so and counts the seconds; the screen shows them
(it is told each one). A tap on the screen in that time calls it off. When
the time is up she says goodbye, and the app powers the board off.

    listens: "shutdown.begin"                       she was told to shut down (conversation.py)
             "shutdown.abort"                       the screen was tapped
    emits:   "shutdown.tick"  secs_left=int of=int  at the start, and as each second ends
             "shutdown.called_off"                  a tap came in time
             "shutdown.execute"                     the time is up (aura.py powers the board off)

What it emits comes in order, and nothing after "shutdown.called_off": a
screen that shows what it is told last shows how the count stands.

Zero Qt imports: a screen draws the seconds it is told and counts nothing.
"""

from __future__ import annotations

import threading
import time

from core.bus import bus

SECONDS = 10                # from being told to the power going off
SECOND_S = 1.0              # how long each of them lasts
BEGINS_WITH = "Shutting down in ten seconds. Tap the screen to cancel."
ENDS_WITH = "Goodbye."
CALLED_OFF = "Shutdown cancelled."
GOODBYE_PATIENCE_S = 5.0    # the power goes off when the goodbye has been said, or after this long


class Shutdown:
    def __init__(self, speaker) -> None:
        self._speaker = speaker
        self._lock = threading.Lock()
        self._called_off: threading.Event | None = None      # set by a tap; None while nothing is counted
        bus.on("shutdown.begin", self._begin)
        bus.on("shutdown.abort", self._call_off)

    def _begin(self, **_kw) -> None:
        with self._lock:
            if self._called_off is not None:
                return      # told twice: the count goes on
            self._called_off = called_off = threading.Event()
        print(f"[shutdown] Shutting down in {SECONDS} s; a tap on the screen calls it off")
        threading.Thread(target=self._count, args=(called_off,), daemon=True, name="shutdown").start()

    def _call_off(self, **_kw) -> None:
        with self._lock:
            called_off, self._called_off = self._called_off, None
            if called_off is None:
                return      # nothing is being counted
            called_off.set()
            bus.emit("shutdown.called_off")
        print("[shutdown] Called off by a tap")
        self._speaker.interrupt()
        self._speaker.enqueue(CALLED_OFF)

    def _count(self, called_off: threading.Event) -> None:
        """Whatever is said or put on the bus here is said with the lock
        held and the tap looked for first, so nothing of it follows a tap.
        Each second ends when it is due by the clock, however long those who
        hear of it took over the ones before."""
        began = time.monotonic()
        for left in range(SECONDS, -1, -1):
            with self._lock:
                if called_off.is_set():
                    return
                bus.emit("shutdown.tick", secs_left=left, of=SECONDS)
                if left == SECONDS:
                    self._speaker.enqueue(BEGINS_WITH)
                elif left == 0:
                    self._speaker.enqueue(ENDS_WITH)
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
            bus.emit("shutdown.execute")
