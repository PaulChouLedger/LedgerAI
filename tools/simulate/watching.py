"""The app's screen, shown while the simulation runs (simulate.py --screen).

Qt needs the process's first thread, so the simulation runs on another and
asks here for what it wants of the screen: how smoothly it was drawn, and
pictures of it. The screen is the app's own (aura/screen): it hears the app
on the bus, as it will on the board. The window is half the panel's size.
"""

from __future__ import annotations

import threading
import time
from pathlib import Path

from PySide6.QtCore import QObject, QPoint, QTimer, Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest

from core.bus import bus
from screen.screen import Screen

SIDE = 540
# A picture of the face is taken at each of these steps of a question: its
# name, the event that begins it, and how long after the event (by then the
# face has eased into what it shows).
PICTURES = (
    ("1_listening", "listener.state", 0.5),
    ("2_thinking", "llm.started", 0.6),
    ("3_speaking", "tts.sentence", 0.7),
    ("4_after", "tts.finished", 0.7),
    # What a command does to it: dark when she sleeps, and when she is woken;
    # the seconds to shutting down, and when that is called off or done.
    ("5_asleep", "sleep.begin", 1.6),
    ("6_woken", "sleep.wake", 0.8),
    ("7_shutting_down", "shutdown.tick", 1.5),
    ("8_called_off", "shutdown.called_off", 0.8),
    ("9_off", "shutdown.execute", 1.6),
)
# And two of the start, kept as question 0: when the first model is loaded,
# and when the face has come up.
BOOT_PICTURES = (
    ("1_starting", "boot.service_up", 0.6),
    ("2_started", "boot.complete", 1.5),
)
PICTURE_PATIENCE_S = 3.0        # how long a picture that was asked for is waited for


class Watching(QObject):
    _on_qts_thread = Signal(object)

    def __init__(self, out: Path):
        self._app = QGuiApplication([])
        self._app.setQuitOnLastWindowClosed(False)      # closing the window does not end the simulation
        super().__init__()
        self._out = out
        self._screen = Screen(side=SIDE, setup=False)       # a device that has been set up: the face, and no page over it
        self._on_qts_thread.connect(self._call)
        self._number = 0                    # the question being asked; 0 before the first, while the app starts
        self._taken: list[str] = []
        self._being_taken: list[threading.Event] = []       # one for each of them, set when its file is there
        for step, event, after_s in BOOT_PICTURES + PICTURES:
            bus.on(event, lambda step=step, after_s=after_s, **said: self._picture(step, after_s, said))

    def _call(self, function) -> None:
        function()

    def _there(self, function):
        """What `function` returns when it is run on Qt's thread."""
        done, outcome = threading.Event(), []

        def there() -> None:
            try:
                outcome.append((True, function()))
            except BaseException as error:
                outcome.append((False, error))
            done.set()

        self._on_qts_thread.emit(there)
        done.wait()
        returned, what = outcome[0]
        if not returned:
            raise what
        return what

    def _picture(self, step: str, after_s: float, said: dict) -> None:
        """On one of the app's threads, as the step begins."""
        of_the_start = step in [name for name, _, _ in BOOT_PICTURES]
        if of_the_start != (self._number == 0) or step in self._taken or said.get("state", "listening") != "listening":
            return
        self._taken.append(step)
        path, taken = self._out / f"{self._number}_screen_{step}.png", threading.Event()
        self._being_taken.append(taken)

        def take() -> None:
            self._screen.picture(str(path))
            taken.set()

        self._on_qts_thread.emit(lambda: QTimer.singleShot(int(after_s * 1000), take))

    def question(self, number: int) -> None:
        """Question `number` is about to be asked: the frames are counted
        from here, and the pictures are this question's."""
        self.drawn()
        self._number, self._taken, self._being_taken = number, [], []

    def tap(self) -> float:
        """A tap on the middle of the face, where it has no control. Gives
        the seconds Qt's thread was busy with it, the app's doing about it
        included; nothing is drawn meanwhile."""
        def tap() -> float:
            began = time.monotonic()
            QTest.mouseClick(self._screen.view, Qt.MouseButton.LeftButton,
                             Qt.KeyboardModifier.NoModifier, QPoint(SIDE // 2, SIDE // 2))
            return time.monotonic() - began
        return self._there(tap)

    def drawn(self) -> dict:
        """How smoothly the face was drawn since this was last asked."""
        return self._there(self._screen.drawn)

    def pictures(self) -> list[str]:
        """The files of the pictures taken of this question so far. One that
        was asked for and is taken a moment after its step is waited for."""
        for taken in list(self._being_taken):
            taken.wait(PICTURE_PATIENCE_S)
        return [f"{self._number}_screen_{step}.png" for step in self._taken]

    def run(self, simulation):
        """Run `simulation` on a thread of its own, with Qt on this one.
        Gives what it returns, or raises what it raised."""
        outcome = []

        def work() -> None:
            try:
                outcome.append((True, simulation()))
            except BaseException as error:
                outcome.append((False, error))
            self._on_qts_thread.emit(self._app.quit)

        threading.Thread(target=work, name="simulation").start()
        self._app.exec()
        returned, what = outcome[0]
        if not returned:
            raise what
        return what

