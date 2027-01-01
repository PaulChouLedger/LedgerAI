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

While the face is dark for good (she sleeps, or is locked with nobody at
the lock; face.dark) the panel's light is out, on a board that has it on a
pin (backlight.py). It goes out when the black has come whole, which Face.qml
takes 1.2 s over. With the light out nobody sees the picture, so at the tap
or the wake phrase her face is drawn whole at once, with no black to come up
out of, and the light is put on when that frame is on the screen: what is
seen is her face, and neither a lit black nor the page of before. Where the
light is not switched the black goes over 1.2 s, as it always did. The light
is on at the screen's start and is put on again when it is closed.

The panel's touch is a device of the X server, on a USB cable. When it
leaves the X server, Qt is not told (devices.py): told, it falls if a finger
was on the glass. The face goes on, and a tap works again when it is back.

The face is turned by a finger on its ring (Face.qml), so that it is read
from wherever somebody stands. That is between the finger and the face, and
nothing of the app hears of it; where the face was left is kept in the
settings (state.face_turned), and it starts there. While it is turned it is
drawn at every refresh, whatever she is doing.

The first frame of her start is AuraVision's mark alone, large and in the
middle of the face; once that frame has been shown the mark goes to its
place on the page of her start, and her name, the words and the ring come in
(Face.qml, `markAlone`).

Screen(keeps=FILE) keeps a picture of that first frame in that file, as it
is on the panel. The session paints it on the screen at the next start of
the board, before the app's window is there, and it is what is seen while
the app is started again (boot/aura_session.sh): her mark is there already,
where the screen was black for eight seconds on the Orin NX, and her start
comes up with the mark where the picture has it. Nothing is in it that moves
on the page:
with her name, the words and the ring in it, it stood still for the 23
seconds an update took, and looked frozen. It is taken once, when the first
frame has been shown, and written on a thread of its own, which then paints
it behind the window as the session would: what the session painted at its
start is the picture of the start before, and stays there until the board
is next started. A face that is turned afterwards would begin somewhere
else than the picture has it, so the picture is then thrown away and what
is behind the window painted black, and the next start is black as it was.
When the power is to go, or the board to be started again, what is behind
the window is painted black, so the picture is not seen as the window goes.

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
             "reading.stop"                the control under what the face says of her reading documents through
                                           was tapped: she is to stop, and read them when she is next asleep
                                           (llm/reads.py)
             "security.look"               the Security page opened, or General: how do things stand with the lock
             "security.owner_only" on=bool General's switch was tapped: what is said to her open is to be held to her
                                           owner's voice, or no longer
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
             "report.done"                 "Done" was tapped while a report was being said: what was said
                                           so far is the report
             "report.send"   text, handle, own   the words to send, with the handle and the recent log;
                                           own: true when his conversations, summary reports and maps go too
             "user.named"    name          the user's name was typed, in the setup or on General ("" takes it away)
             "zone.look"                   the settings, General or the time zone's page opened: which zone is
                                           the board in, and which are there to choose from
             "zone.set"      name          a place was tapped on the time zone's page: the board is to be in
                                           that zone ("Europe/Berlin")
             "told.look"                   she has started, or the settings or the memory's page opened: what
                                           does she keep of what the user told her of himself, and is the
                                           keeping on
             "told.forget"   id            "Forget this" was tapped under a thing she keeps: that one is to
                                           be forgotten (the number the app gave it)
             "told.forget_all"             the control of the page that asks was held to its end: everything
                                           she keeps of him is to be forgotten
             "told.keep"     on=bool       the switch was tapped: she is to keep what she is told, or no longer
             "update.look"                 the settings or General opened: is a pack ready
             "update.apply"                Update was tapped
             "wifi.join"     name, password    a network was chosen on the Wi-Fi page, and its password typed;
                             user          with an office network's user name, typed before the password
                             hidden=True   of a network that does not say its name: the name was typed
             "wifi.check"                  the sign-in page is shown, loaded a page, or was left: does the
                                           network let the device through now
             "wifi.forget"   name          the network the device is on is to be forgotten
             "wifi.switch"   on=bool       the Wi-Fi was switched on or off on its page
             "setup.done"                  the first setup was gone through: she may listen and say the welcome

Whatever hears these is run on Qt's thread, between two frames, and has to
be done at once.

The time on the face is the board's, in the board's time zone, which this
process reads once, at its start. When the app says that the zone was
changed ("zone.changed") the screen has the process read it again
(time.tzset()), so the clock on the face goes to the new zone at once, and
so does every other time the app tells in this process. It sets nothing on
the board.
"""

import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

# The Jetson's OpenGL driver waits for the display in a busy loop, a whole
# core for the same frames, unless it is told to sleep. Before Qt is loaded.
if sys.platform == "linux":
    os.environ["__GL_YIELD"] = "USLEEP"

from PySide6.QtCore import QCoreApplication, QObject, QTimer, QUrl, Qt, Signal, Slot
from PySide6.QtGui import QColor, QGuiApplication, QImage
from PySide6.QtQuick import QQuickItem, QQuickView

# The browser of a network's sign-in page (PortalPage.qml) is Qt WebEngine, which has to be set up before
# Qt's application is made: the app imports this module first. It draws its pages without the GPU, which
# Whisper and the model have, and a sign-in page needs none of it. Where it is not there the face is drawn
# all the same, and that page says the screen cannot show it.
try:
    from PySide6.QtWebEngineQuick import QtWebEngineQuick
except ImportError:
    QtWebEngineQuick = None
if QtWebEngineQuick is not None and QCoreApplication.instance() is None:
    os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-gpu")
    QtWebEngineQuick.initialize()

from core.bus import bus
from core.config import VOICE_ENROLLMENT_ENABLED
from core.state import state
from screen.backlight import Backlight
from screen.devices import Stays, input_extension
from screen.face import EVENTS, Face, clock, day
from screen.pace import Pace

HERE = Path(__file__).resolve().parent
SIDE = 1080                 # the face is drawn for the round panel: 1080 by 1080
CLOCK_MS = 250              # how often the time and the conversation's stay are looked at
# Woken with the panel's light out, her face is drawn first and the light put on after it. A frame that was
# on its way when she was woken is still black, so it is the second that is waited for; and if no frame
# comes, the light does all the same.
FRAMES_BEFORE_THE_LIGHT = 2
LIGHT_AT_THE_LATEST_MS = 150
TOUCH_SAID_EVERY_S = 1      # a drag says the finger is there once a second, not at every step
# A finger held this many seconds asks for the restore page: Settings may be
# unable to look or to install, and the restore page is outside the tree.
RESTORE_HOLD_S = 8


def _recovery_cache() -> Path:
    return Path.home() / ".cache" / "aura"
# Where the window is one of the X server's, as on the board, the driver is told how often to draw it
# (face.drawn_every(), pace.py). A Mac draws it another way and at every refresh.
PACED_ON = "xcb"
# With logs=True: after which events the log says how the face was drawn up to then, and in what words.
SAYS_HOW_IT_WAS_DRAWN = {"boot.complete": "While she started", "tts.finished": "Up to the end of what she said"}


# What paints the screen behind the app's window black (the session's own first line, boot/aura_session.sh).
BLACK_BEHIND = ("xsetroot", "-solid", "black")
# What paints a picture there, as the session does with the one it finds at its start.
PICTURE_BEHIND = ("xsetbg", "-center", "{picture}", "-border", "black")
PICTURE_PAINTED_WITHIN_S = 20


def behind_the_window(command: tuple, within: float = 2) -> str:
    """Run one of the two programs that paint what is behind the app's
    window. Gives "" when it has, and otherwise why not."""
    try:
        ran = subprocess.run(command, timeout=within, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as error:
        return str(error)           # no such program where there is no session to paint
    return "" if not getattr(ran, "returncode", 0) else f"{command[0]} ended with {ran.returncode}"


def keep(picture: QImage, where: Path, logs: bool = False) -> None:
    """Write `picture` to `where`, beside it first and then in its place:
    the session reads the file at a start, and the power may go at any
    moment. A picture that cannot be written is one start that is black.
    Then paint it behind the window, where the picture of the start before
    is, or the black of a face that was turned."""
    began = time.monotonic()
    beside = where.with_name(where.name + ".new")
    try:
        where.parent.mkdir(parents=True, exist_ok=True)
        # Without the fourth channel a picture taken off the GPU has: what paints it has no use for one.
        if not picture.convertToFormat(QImage.Format.Format_RGB32).save(str(beside), "PNG"):
            raise OSError("the picture could not be written")
        os.replace(beside, where)
    except OSError as error:
        print(f"[screen] The first picture of her start was NOT kept ({where}): {error}", flush=True)
        return
    if logs:
        print(f"[screen] The first picture of her start is kept for the next start of the board "
              f"({where.stat().st_size // 1024} KB, written in {time.monotonic() - began:.2f} s)", flush=True)
    began = time.monotonic()
    problem = behind_the_window(tuple(word.format(picture=where) for word in PICTURE_BEHIND), PICTURE_PAINTED_WITHIN_S)
    if logs:
        print(f"[screen] It was NOT painted behind her window ({problem}): what is there is as the session left it"
              if problem else f"[screen] It is behind her window from now on (painted in {time.monotonic() - began:.2f} s)", flush=True)


class Screen(QObject):
    _heard = Signal(str, dict)      # an event of the bus, on its way to Qt's thread

    def __init__(self, side: int = 0, logs: bool = False, setup=None, keeps=None, backlight=None):
        """`setup`: whether she is set up for the first time when she has
        started (the name, then Security). Left out, she is unless the user
        has gone through it before (state.setup_done). `keeps`: the file the
        first picture of her start is kept in, for the session to paint at
        the next start; left out, none is kept. `backlight`: what switches
        the panel's light; left out, the board's own (backlight.py)."""
        super().__init__()
        self._logs = logs
        self._keeps = Path(keeps) if keeps else None
        self._first_frame_shown = False
        self._black_behind = False
        # Whether the app has a lock at all (VOICE_ENROLLMENT_ENABLED) is what the Security page's
        # switch shows until the lock says how things stand ("security.state").
        self._face = Face(volume=state.volume, puck=state.puck_name or "", user=state.active_user_name or "",
                          handle=state.telegram_handle, asleep_after=state.asleep_after_min,
                          lock=VOICE_ENROLLMENT_ENABLED,
                          setup=not state.setup_done if setup is None else bool(setup))
        self._shown: dict = {}
        self._on_wifi = False       # the Wi-Fi page is open, and the listener has been told (wifi.typing)
        self._counted_from = time.monotonic()
        self._backlight = backlight or Backlight(logs=logs)     # lit, before there is a frame
        self._light_after = 0       # frames still to be shown before the light is put on; 0, none is waited for

        self.view = QQuickView()
        self.view.setColor(QColor("black"))
        self.view.engine().addImportPath(str(HERE))
        # The face is made showing what it is to show, and turned as it was left. Told after it is
        # made, it began as it is at rest and went over to her start as it goes from one thing to
        # the next: for its first second the panel had the clock and the controls, and then the ring
        # whole, running back to where her start had come. And of her start it shows her mark alone
        # until the first frame has been shown (_first_frame).
        self.view.setInitialProperties({**self._told(), "turned": state.face_turned,
                                        "markAlone": self._face.mode == "boot"})
        self.view.setSource(QUrl.fromLocalFile(str(HERE / "Face.qml")))
        if self.view.status() != QQuickView.Status.Ready:
            raise RuntimeError("; ".join(error.toString() for error in self.view.errors()))
        self._root: QQuickItem = self.view.rootObject()
        self._root.muteTapped.connect(lambda: bus.emit("mute.toggled", muted=not self._face.muted))
        self._root.tapped.connect(self._tapped)
        self._root.restoreHeld.connect(self._ask_for_restore)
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
        self._root.asleepAfterTapped.connect(lambda: self._turn(self._choose_asleep_after))
        self._root.passcodeTapped.connect(lambda: self._turn(self._face.change_passcode))
        self._root.voiceTapped.connect(lambda: self._turn(self._face.record_voice))
        self._root.codeEntered.connect(lambda code: self._turn(lambda: self._face.enter_code(code)))
        self._root.keypadTapped.connect(lambda: self._turn(self._face.use_passcode))
        self._root.byVoiceTapped.connect(lambda: self._turn(self._face.use_voice))
        self._root.nextTapped.connect(lambda: self._turn(self._face.go_on))
        self._root.sleepTapped.connect(lambda: self._turn(self._face.sleep))
        self._root.restartTapped.connect(lambda: self._turn(self._face.restart))
        self._root.startAgainTapped.connect(lambda: self._turn(self._face.start_again))
        self._root.troubleTapped.connect(lambda: self._turn(lambda: self._face.open("trouble")))
        self._root.resetTapped.connect(lambda: self._turn(lambda: self._face.open("reset")))
        self._root.eraseHeld.connect(lambda: self._turn(self._face.erase))
        self._root.reportTapped.connect(lambda: self._turn(lambda: self._face.open("report")))
        self._root.handleTapped.connect(lambda handle: self._turn(lambda: self._use_handle(handle)))
        self._root.typeTapped.connect(lambda: self._turn(self._face.type_report))
        self._root.wordsTyped.connect(lambda words: self._turn(lambda: self._face.use_words(words)))
        self._root.sendTapped.connect(lambda: self._turn(self._face.send_report))
        self._root.ownTapped.connect(lambda on: self._turn(lambda: self._face.send_own(on)))
        self._root.againTapped.connect(lambda: self._turn(self._face.again))
        self._root.doneTapped.connect(lambda: self._turn(self._face.finish_report))
        self._root.updateTapped.connect(lambda: self._turn(self._face.apply_update))
        self._root.networkTapped.connect(lambda name: self._turn(lambda: self._face.choose(name)))
        self._root.joinTapped.connect(lambda password: self._turn(lambda: self._face.join(password)))
        self._root.wifiNextTapped.connect(lambda typed: self._turn(lambda: self._face.next_step(typed)))
        self._root.otherTapped.connect(lambda: self._turn(self._face.other))
        self._root.signInTapped.connect(lambda: self._turn(lambda: self._face.open("portal")))
        self._root.portalLoaded.connect(lambda: self._turn(self._face.portal_loaded))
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
        self._root.zoneTapped.connect(lambda: self._turn(self._face.open_zone))
        self._root.ownerOnlyTapped.connect(lambda: self._turn(self._face.answer_her_owner_only))
        self._root.readLaterTapped.connect(lambda: self._turn(self._face.read_later))
        self._root.readNowTapped.connect(lambda: self._turn(self._face.read_put_off_now))
        self._root.placeTapped.connect(lambda name: self._turn(lambda: self._face.choose_place(name)))
        self._root.seekTapped.connect(lambda: self._turn(self._face.seek_place))
        self._root.placeTyped.connect(lambda text: self._turn(lambda: self._face.type_place(text)))
        self._root.foundEntered.connect(lambda: self._turn(self._face.list_found))
        self._root.zoneKept.connect(lambda: self._turn(self._face.keep_zone))
        self._root.zoneOther.connect(lambda: self._turn(self._face.choose_another_zone))
        self._root.memoryTapped.connect(lambda: self._turn(self._face.open_memory))
        self._root.thingTapped.connect(lambda name: self._turn(lambda: self._face.choose_thing(name)))
        self._root.keepTapped.connect(lambda: self._turn(self._face.keep_told))
        self._root.forgetThingTapped.connect(lambda: self._turn(self._face.forget_thing))
        self._root.forgetAllTapped.connect(lambda: self._turn(self._face.ask_about_everything))
        self._root.forgetAllHeld.connect(lambda: self._turn(self._face.forget_everything))
        self._root.forgetDevicesTapped.connect(lambda: self._turn(self._face.forget_devices))
        self._root.documentTapped.connect(lambda name: self._turn(lambda: self._face.choose_document(name)))
        self._root.removeTapped.connect(lambda: self._turn(self._face.remove_document))
        self._root.selectTapped.connect(lambda: self._turn(self._face.pick_documents))
        self._root.pickTapped.connect(lambda name: self._turn(lambda: self._face.pick_document(name)))
        self._root.allTapped.connect(lambda: self._turn(self._face.choose_all))
        self._root.chosenTapped.connect(lambda: self._turn(self._face.remove_chosen))
        self._root.touched.connect(self._finger)
        self._touched_at = 0.0
        self._root.turnedTo.connect(self._turned)
        self._root.turningChanged.connect(self._paced)
        self._root.flowingChanged.connect(self._paced)
        self._root.darknessChanged.connect(self._light)         # at the frame in which the black is whole

        self._heard.connect(self._on_event)
        self._hears = {event: (lambda event=event, **said: self._heard.emit(event, said)) for event in EVENTS}
        for event, carry_over in self._hears.items():
            bus.on(event, carry_over)
        self._pace = Pace(int(self.view.winId())) if QGuiApplication.platformName() == PACED_ON else None
        # Between the X server and Qt: the word that an input device has left is kept back (devices.py).
        self._stays = None
        if QGuiApplication.platformName() == PACED_ON:
            extension = input_extension()
            if extension:
                self._stays = Stays(extension, logs=logs)
                QGuiApplication.instance().installNativeEventFilter(self._stays)
            elif logs:
                print("[screen] The X server's input extension was NOT found: if the touch leaves it, Qt is told, and may fall", flush=True)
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
        # Said on the thread that draws; heard on Qt's, where a picture may be taken.
        self.view.frameSwapped.connect(self._first_frame, Qt.ConnectionType.QueuedConnection)

    @Slot()
    def _first_frame(self) -> None:
        """The first frame is on the screen, her mark alone: a picture of
        it is kept, if there is a file for one and it is her start, and then
        her name, the words and the ring come in. Taking the picture holds
        the drawing up once, at its very beginning; that wait is not counted."""
        if self._first_frame_shown:
            return                  # the frames that were shown before this was heard
        self._first_frame_shown = True
        self.view.frameSwapped.disconnect(self._first_frame)
        if self._keeps and self._face.mode == "boot":
            picture = self.view.grabWindow().scaled(SIDE, SIDE, Qt.AspectRatioMode.IgnoreAspectRatio,
                                                    Qt.TransformationMode.SmoothTransformation)
            self._root.setProperty("lastFrame", 0)
            threading.Thread(target=keep, args=(picture, self._keeps, self._logs), name="first-picture", daemon=True).start()
        self._root.setProperty("markAlone", False)
        # The start outside the tree counts starts that never showed a screen.
        # Once one has, that count is cleared, and the watch leaves this start alone.
        try:
            cache = _recovery_cache()
            cache.mkdir(parents=True, exist_ok=True)
            (cache / "app_up").write_text("")
            (cache / "recovery_starts").unlink(missing_ok=True)
        except OSError:
            pass

    def _on_event(self, event: str, said: dict) -> None:
        if event == "zone.changed" and hasattr(time, "tzset"):
            time.tzset()                # the board is in another time zone: the clock on the face is read by it from here
        self._face.on(event, **said)
        self._show()
        if self._keeps and self._face.mode == "off" and not self._black_behind:
            # The power goes, or the board is started again, and the app ends at once: without this
            # the picture of her start would be on the screen from then until the board is down.
            self._black_behind = True
            behind_the_window(BLACK_BEHIND)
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

    def _ask_for_restore(self) -> None:
        """A finger held on the glass: the restore page, at the next start."""
        cache = _recovery_cache()
        try:
            cache.mkdir(parents=True, exist_ok=True)
            (cache / "recovery").write_text("held\n")
        except OSError as error:
            print(f"[screen] Restore could not be asked for: {error}", flush=True)
            return
        print("[screen] Restore was asked for: the app ends, and the restore page is started", flush=True)
        os.kill(os.getpid(), signal.SIGTERM)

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

    def _choose_asleep_after(self) -> None:
        """The Security page's row of how long she stays open was tapped: the
        face takes the next choice, and it is kept, where the conversation
        reads it (dialog/conversation.py)."""
        self._face.choose_asleep_after()
        if self._face.asleep_after != state.asleep_after_min:
            state.asleep_after_min = self._face.asleep_after

    def _use_handle(self, handle: str) -> None:
        """A Telegram handle was typed for a report. One the face takes is
        kept, so the next report does not ask for it (one puck, one user).
        It is never written in the log."""
        self._face.use_handle(handle)
        if self._face.kept_handle and self._face.kept_handle != state.telegram_handle:
            state.telegram_handle = self._face.kept_handle

    def _volume_moved(self, level: int) -> None:
        self._finger()
        bus.emit("volume.set", level=level)

    def _turned(self, degrees: float) -> None:
        """The face was turned and has come to rest: it is kept, for the
        next start. The picture of her start has her mark as it was turned
        before, so it goes, from its file and from behind the window: the
        next start is black until her window is up."""
        self._finger()
        state.face_turned = degrees
        if self._keeps:
            try:
                self._keeps.unlink(missing_ok=True)
            except OSError as error:
                print(f"[screen] The first picture of her start could not be thrown away: {error}", flush=True)
            behind_the_window(BLACK_BEHIND)

    def _paced(self) -> None:
        """Tell the driver when the face is to be drawn more or less often
        than it is: as often as what she is doing asks for, and at every
        refresh while the face is turned, which is seen in every frame, and
        while the conversation moves (a bubble comes in or grows, and the
        list follows it: `flowing` in Face.qml), which is seen to go by
        steps at every second one."""
        every = 1 if self._root.property("turning") or self._root.property("flowing") else self._drawn_every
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
                bus.emit(event, **said)         # the conversation and the listener wait for this
            else:
                bus.emit(event, **said)
        # While a network is typed in on the Wi-Fi page, she is not to listen (the listener)
        if (self._face.page == "wifi") != self._on_wifi:
            self._on_wifi = not self._on_wifi
            bus.emit("wifi.typing", on=self._on_wifi)
        shown = self._shown
        for name, value in self._told().items():
            if name not in shown or shown[name] != value:
                self._root.setProperty(name, value)
        self._drawn_every = self._face.drawn_every()
        self._paced()
        self._light()

    def _light(self) -> None:
        """The panel's light: out once the face is dark for good and the
        black has come whole, so that it is not the face that goes out. On
        when the face is dark no longer: the face has just been told so and
        is whole in the next frame (Face.qml, `unlit`), and the light comes
        when that frame is on the screen."""
        if self._face.dark:
            self._light_after = 0       # asleep again before the light had come
            if self._backlight.lit and float(self._root.property("darkness")) >= 1:
                self._backlight.put(False)
                self._root.setProperty("unlit", not self._backlight.lit)
        elif not self._backlight.lit and not self._light_after:
            self._light_after = FRAMES_BEFORE_THE_LIGHT
            self.view.frameSwapped.connect(self._a_frame_before_the_light, Qt.ConnectionType.QueuedConnection)
            QTimer.singleShot(LIGHT_AT_THE_LATEST_MS, self._lit)

    @Slot()
    def _a_frame_before_the_light(self) -> None:
        if self._light_after > 1:
            self._light_after -= 1
        else:
            self._lit()

    def _lit(self) -> None:
        """Her face is on the screen: the light is put on."""
        if not self._root.property("unlit"):
            return
        try:
            self.view.frameSwapped.disconnect(self._a_frame_before_the_light)
        except (RuntimeError, TypeError):
            pass                        # none was waited for
        if self._light_after and not self._face.dark:
            self._backlight.put(True)
            self._root.setProperty("unlit", False)
        self._light_after = 0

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
        self._backlight.close()         # lit: the line keeps what it was last put at
        if self._stays is not None:
            QGuiApplication.instance().removeNativeEventFilter(self._stays)
        for event, carry_over in self._hears.items():
            bus.off(event, carry_over)
        self._timer.stop()
        self.view.close()
