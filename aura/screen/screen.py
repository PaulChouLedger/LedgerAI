"""The screen: the watch face (Face.qml), drawn by the GPU with Qt Quick, and
kept in step with the app.

    app = QGuiApplication([])
    screen = Screen()           # the whole display; Screen(side=540) is a window of that size
    app.exec()

Screen(logs=True) says in the log how smoothly the face was drawn while she
started, and up to the end of each thing she says:

    [screen] While she started the face was drawn 1391 times in 23.3 s (60 a second); the longest wait between two was 0.04 s

The app's parts say what they do on the bus, each from its own thread. The
screen hears them there, carries each over to Qt's thread, has face.py work
out what the face shows now, and sets that on the face. On the board it
also tells the display driver when the face is to be drawn less often, which
is while she listens and thinks (face.drawn_every(), pace.py). A tap goes the
other way: onto the bus, or to face.py when it is one on a page, which
says what it wants of the app for it (face.asks()). Any touch, a tap or a
drag, says "screen.touched", once a second at the most.

The face is turned by a finger on its ring (Face.qml), so that it is read
from wherever somebody stands. That is between the finger and the face, and
nothing of the app hears of it; where the face was left is kept in the
settings (state.face_turned), and it starts there. While it is turned it is
drawn at every refresh, whatever she is doing.

    listens: the events in face.EVENTS
    emits:   "screen.touched"              a finger is on the screen, at most once a second
             "mute.toggled"  muted=bool    the mute control was tapped
             "sleep.wake"                  the face was tapped while she slept
             "shutdown.abort"              the face was tapped while she counted the seconds to shutting down
             "volume.set"    level=0..100  the volume was moved on the sound page
             "shutdown.begin"              "Shut down" was tapped on the Power page
             "restart.begin"               "Restart" was tapped there
             "reset.begin"                 on the reset's page, the control that erases everything was held to
                                           its end; the app counts ten seconds before it does (boot/reset.py)
             "reset.abort"                 the face was tapped while she counted them
             "sleep.ask"                   "Sleep" was tapped there
             "security.look"               the Security page opened: how do things stand with the lock
             "security.lock"   on=bool     she is to be locked when she starts, or no longer
             "security.unlocks" by         what is to open her: "voice" or "passcode"
             "security.passcode"           she is to have a new passcode
             "security.voice"              she is to learn the voice anew
             "security.code"   code        six digits, typed for whatever the app asked ("security.asked"), or on
                                           the lock's page to open her. Nobody who hears it writes it anywhere
             "security.cancel"             the page was left: nothing is to come of what was asked
             "wifi.look"                   the settings or the Wi-Fi page want to know which networks there are,
                                           or she has just started
             "files.look"                  the files page wants to know the documents there are, and how to send one
             "files.opened"                the files page shows what a phone or computer is let in with, from now
             "files.closed"                and no longer
             "files.forget"                every phone and computer that was let in is to be forgotten
             "files.remove"  name          "Remove this document" was tapped on the files page, for that document
             "report.arm"                  the handle is in: listen, and what is said is the report
             "report.cancel"               the report page was closed while it was listening, or the keys
                                           were taken in the microphone's place
             "report.send"   text, handle  the words to send, with the handle and the recent log
             "user.named"    name          the user's name was typed, in the setup or on General ("" takes it away)
             "update.look"                 the settings or General opened: is a pack ready
             "update.apply"                Update was tapped
             "wifi.join"     name, password    a network was chosen on the Wi-Fi page, and its password typed
             "wifi.forget"   name          the network the device is on is to be forgotten
             "wifi.switch"   on=bool       the Wi-Fi was switched on or off on its page

Whatever hears these is run on Qt's thread, between two frames, and has to
be done at once.
"""

import os
import sys
import time
from pathlib import Path

# The Jetson's OpenGL driver waits for the display in a busy loop, a whole
# core for the same frames, unless it is told to sleep. Before Qt is loaded.
if sys.platform == "linux":
    os.environ["__GL_YIELD"] = "USLEEP"

from PySide6.QtCore import QObject, QTimer, QUrl, Qt, Signal
from PySide6.QtGui import QColor, QGuiApplication
from PySide6.QtQuick import QQuickItem, QQuickView

from core.bus import bus
from core.config import VOICE_ENROLLMENT_ENABLED
from core.state import state
from screen.face import EVENTS, Face, clock, day
from screen.pace import Pace

HERE = Path(__file__).resolve().parent
SIDE = 1080                 # the face is drawn for the round panel: 1080 by 1080
CLOCK_MS = 250              # how often the time and the conversation's stay are looked at
TOUCH_SAID_EVERY_S = 1      # a drag says the finger is there once a second, not at every step
# Where the window is one of the X server's, as on the board, the driver is told how often to draw it
# (face.drawn_every(), pace.py). A Mac draws it another way and at every refresh.
PACED_ON = "xcb"
# With logs=True: after which events the log says how the face was drawn up to then, and in what words.
SAYS_HOW_IT_WAS_DRAWN = {"boot.complete": "While she started", "tts.finished": "Up to the end of what she said"}


class Screen(QObject):
    _heard = Signal(str, dict)      # an event of the bus, on its way to Qt's thread

    def __init__(self, side: int = 0, logs: bool = False, setup=None):
        """`setup`: whether she is set up for the first time when she has
        started (the name, then Security). Left out, she is unless the user
        has gone through it before (state.setup_done)."""
        super().__init__()
        self._logs = logs
        # Whether the app has a lock at all (VOICE_ENROLLMENT_ENABLED) is what the Security page's
        # switch shows until the lock says how things stand ("security.state").
        self._face = Face(volume=state.volume, puck=state.puck_name or "", user=state.active_user_name or "",
                          lock=VOICE_ENROLLMENT_ENABLED,
                          setup=not state.setup_done if setup is None else bool(setup))
        self._shown: dict = {}
        self._counted_from = time.monotonic()

        self.view = QQuickView()
        self.view.setColor(QColor("black"))
        self.view.engine().addImportPath(str(HERE))
        # The face is made showing what it is to show, and turned as it was left. Told after it is
        # made, it began as it is at rest and went over to her start as it goes from one thing to
        # the next: for its first second the panel had the clock and the controls, and then the ring
        # whole, running back to where her start had come.
        self.view.setInitialProperties({**self._told(), "turned": state.face_turned})
        self.view.setSource(QUrl.fromLocalFile(str(HERE / "Face.qml")))
        if self.view.status() != QQuickView.Status.Ready:
            raise RuntimeError("; ".join(error.toString() for error in self.view.errors()))
        self._root: QQuickItem = self.view.rootObject()
        self._root.muteTapped.connect(lambda: bus.emit("mute.toggled", muted=not self._face.muted))
        self._root.tapped.connect(self._tapped)
        self._root.settingsTapped.connect(lambda: self._turn(lambda: self._face.open("settings")))
        self._root.filesTapped.connect(lambda: self._turn(lambda: self._face.open("files")))
        self._root.backTapped.connect(lambda: self._turn(self._face.back))
        self._root.volumeMoved.connect(self._volume_moved)
        self._root.shutDownTapped.connect(lambda: bus.emit("shutdown.begin"))
        self._root.soundTapped.connect(lambda: self._turn(lambda: self._face.open("sound")))
        self._root.generalTapped.connect(lambda: self._turn(lambda: self._face.open("general")))
        self._root.wifiTapped.connect(lambda: self._turn(lambda: self._face.open("wifi")))
        self._root.securityTapped.connect(lambda: self._turn(lambda: self._face.open("security")))
        self._root.powerTapped.connect(lambda: self._turn(lambda: self._face.open("power")))
        self._root.lockTapped.connect(lambda: self._turn(self._face.switch_lock))
        self._root.unlocksTapped.connect(lambda: self._turn(self._face.choose_what_unlocks))
        self._root.passcodeTapped.connect(lambda: self._turn(self._face.change_passcode))
        self._root.voiceTapped.connect(lambda: self._turn(self._face.record_voice))
        self._root.codeEntered.connect(lambda code: self._turn(lambda: self._face.enter_code(code)))
        self._root.keypadTapped.connect(lambda: self._turn(self._face.use_passcode))
        self._root.byVoiceTapped.connect(lambda: self._turn(self._face.use_voice))
        self._root.nextTapped.connect(lambda: self._turn(self._face.go_on))
        self._root.sleepTapped.connect(lambda: self._turn(self._face.sleep))
        self._root.restartTapped.connect(lambda: self._turn(self._face.restart))
        self._root.resetTapped.connect(lambda: self._turn(lambda: self._face.open("reset")))
        self._root.eraseHeld.connect(lambda: self._turn(self._face.erase))
        self._root.reportTapped.connect(lambda: self._turn(lambda: self._face.open("report")))
        self._root.handleTapped.connect(lambda handle: self._turn(lambda: self._face.use_handle(handle)))
        self._root.typeTapped.connect(lambda: self._turn(self._face.type_report))
        self._root.wordsTyped.connect(lambda words: self._turn(lambda: self._face.use_words(words)))
        self._root.sendTapped.connect(lambda: self._turn(self._face.send_report))
        self._root.againTapped.connect(lambda: self._turn(self._face.again))
        self._root.updateTapped.connect(lambda: self._turn(self._face.apply_update))
        self._root.networkTapped.connect(lambda name: self._turn(lambda: self._face.choose(name)))
        self._root.joinTapped.connect(lambda password: self._turn(lambda: self._face.join(password)))
        self._root.forgetTapped.connect(lambda: self._turn(self._face.forget))
        self._root.switchTapped.connect(lambda on: self._turn(lambda: self._face.switch(on)))
        self._root.connectTapped.connect(lambda: self._turn(self._face.connect))
        self._root.phoneTapped.connect(lambda: self._turn(self._face.by_phone))
        self._root.computerTapped.connect(lambda: self._turn(self._face.by_computer))
        self._root.documentsTapped.connect(lambda: self._turn(self._face.list_documents))
        self._root.nameTapped.connect(lambda: self._turn(self._face.name_the_puck))
        self._root.puckNamed.connect(lambda name: self._turn(lambda: self._face.use_puck_name(name)))
        self._root.userTapped.connect(lambda: self._turn(self._face.name_the_user))
        self._root.userNamed.connect(lambda name: self._turn(lambda: self._face.use_user_name(name)))
        self._root.forgetDevicesTapped.connect(lambda: self._turn(self._face.forget_devices))
        self._root.documentTapped.connect(lambda name: self._turn(lambda: self._face.choose_document(name)))
        self._root.removeTapped.connect(lambda: self._turn(self._face.remove_document))
        self._root.touched.connect(self._finger)
        self._touched_at = 0.0
        self._root.turnedTo.connect(self._turned)
        self._root.turningChanged.connect(self._paced)

        self._heard.connect(self._on_event)
        self._hears = {event: (lambda event=event, **said: self._heard.emit(event, said)) for event in EVENTS}
        for event, carry_over in self._hears.items():
            bus.on(event, carry_over)
        self._pace = Pace(int(self.view.winId())) if QGuiApplication.platformName() == PACED_ON else None
        self._drawn_every = 1
        self._paced_for = 1         # what the driver was last told
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._show)
        self._timer.start(CLOCK_MS)
        self._show()

        if side:
            self._root.setTransformOrigin(QQuickItem.TransformOrigin.TopLeft)
            self._root.setScale(side / SIDE)
            self.view.setFlags(Qt.WindowType.Window | Qt.WindowType.WindowStaysOnTopHint)
            self.view.resize(side, side)
            self.view.show()
        else:
            self.view.setCursor(Qt.CursorShape.BlankCursor)     # a finger has no pointer
            self.view.showFullScreen()

    def _on_event(self, event: str, said: dict) -> None:
        self._face.on(event, **said)
        self._show()
        if self._logs and event in SAYS_HOW_IT_WAS_DRAWN:
            drawn = self.drawn()
            print(f"[screen] {SAYS_HOW_IT_WAS_DRAWN[event]} the face was drawn {drawn['frames']} times in "
                  f"{drawn['seconds']:.1f} s ({drawn['frames'] / max(drawn['seconds'], 0.001):.0f} a second); "
                  f"the longest wait between two was {drawn['longest_wait_ms'] / 1000:.2f} s", flush=True)

    def _finger(self) -> None:
        """A finger is on the screen: the page stays open, and the bus hears
        it once a second at the most, so a drag does not flood it."""
        self._face.touched()
        now = time.monotonic()
        if now - self._touched_at >= TOUCH_SAID_EVERY_S:
            self._touched_at = now
            bus.emit("screen.touched")

    def _tapped(self) -> None:
        """A tap anywhere on the face. It means something while the face is
        dark with her asleep, and while it shows the seconds to shutting
        down; and a page that is tapped stays open. One tap that wakes her
        does nothing else: the page that was open has already been closed."""
        self._finger()
        if self._face.mode == "asleep":
            bus.emit("sleep.wake")
        elif self._face.mode == "shutdown":
            bus.emit("shutdown.abort")
        elif self._face.mode == "erasing":
            bus.emit("reset.abort")

    def _turn(self, to) -> None:
        """Something was tapped on a page, or the control that opens one:
        face.py is told, and what it makes of it is shown."""
        self._finger()
        to()
        self._show()

    def _volume_moved(self, level: int) -> None:
        self._finger()
        bus.emit("volume.set", level=level)

    def _turned(self, degrees: float) -> None:
        """The face was turned and has come to rest: it is kept, for the next start."""
        self._finger()
        state.face_turned = degrees

    def _paced(self) -> None:
        """Tell the driver when the face is to be drawn more or less often
        than it is: as often as what she is doing asks for, and at every
        refresh while the face is turned, which is seen in every frame."""
        every = 1 if self._root.property("turning") else self._drawn_every
        if self._pace and every != self._paced_for:
            self._paced_for = every
            self._pace.every(every)

    def _told(self) -> dict:
        """What the face is to show now, which it then counts as shown."""
        now = time.localtime()
        self._shown = {**self._face.shows(), "clock": clock(now), "day": day(now)}
        return dict(self._shown)

    def _show(self) -> None:
        """Set on the face whatever is not what it shows already, put on
        the bus what the face wants of the app, and tell the driver when the
        face is to be drawn more or less often than it is (_paced)."""
        self._face.tick()
        for event, said in self._face.asks():
            if event == "setup.done":
                state.setup_done = True         # kept: she is not set up again at her next start
            else:
                bus.emit(event, **said)
        shown = self._shown
        for name, value in self._told().items():
            if name not in shown or shown[name] != value:
                self._root.setProperty(name, value)
        self._drawn_every = self._face.drawn_every()
        self._paced()

    def shows(self) -> dict:
        """What the face has been told to show."""
        return dict(self._shown)

    def picture(self, path: str) -> None:
        """Save the face as it is on the screen at this moment, 1080 by
        1080. Taking it holds the drawing up; that wait is not counted."""
        self.view.grabWindow().scaled(SIDE, SIDE, Qt.AspectRatioMode.IgnoreAspectRatio,
                                      Qt.TransformationMode.SmoothTransformation).save(path)
        self._root.setProperty("lastFrame", 0)

    def drawn(self) -> dict:
        """How smoothly the face has been drawn since this was last asked:
        the frames, the seconds they were drawn in, the longest wait between
        two of them, and every wait of over 50 ms (three frames of a screen
        that shows 60 a second)."""
        now = time.monotonic()
        waits = [wait.split(":") for wait in self._root.property("waits").split()]
        counted = {"frames": int(self._root.property("frames")), "seconds": round(now - self._counted_from, 2),
                   "longest_wait_ms": round(float(self._root.property("longestWait"))),
                   "waits": [[int(at) / 1000, int(ms)] for at, ms in waits]}       # over 50 ms: when each ended, and ms
        self._root.setProperty("frames", 0)
        self._root.setProperty("longestWait", 0)
        self._root.setProperty("waits", "")
        self._counted_from = now
        return counted

    def close(self) -> None:
        for event, carry_over in self._hears.items():
            bus.off(event, carry_over)
        self._timer.stop()
        self.view.close()
