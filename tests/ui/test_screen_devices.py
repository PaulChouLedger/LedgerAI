"""The panel's touch leaves the X server, and the app goes on (aura/screen/devices.py, screen.py).

On 14 December the touch of the Orin NX's panel left the USB and the app fell that second with a segmentation
fault. Told that a device has gone, Qt 6.8.0 deletes what it has of it while a touch of it may still wait to
be handled, and falls over it; the screen keeps that word from Qt.

Run as test_screen.py runs the screen: in a process of its own with the environment tools/ui/setup.sh makes,
on Qt's "offscreen" platform. Skipped where that environment is not there.

Limit: there is no X server here. The events are made in the test, byte for byte as the X protocol's input
extension lays them out (written out here on its own, not taken from devices.py), and the X server's answer
to "which number has your input extension" is stood in for. That Qt falls when it is told, and goes on when
it is not, and that a tap works when the touch is back, is seen only with an X server and a touch that comes
and goes: tools/ui/touch_leaves/run.sh, in a container, which this file does not run.
"""
import json
import os
import re
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
PYTHON = REPO / ".venv-ui" / "bin" / "python"
RIG = REPO / "tools" / "ui" / "touch_leaves"

needs_the_screen = pytest.mark.skipif(not PYTHON.exists(), reason="tools/ui/setup.sh has not been run here")

RUN = r'''
import ctypes, io, json, sys
from contextlib import redirect_stdout
sys.path.insert(0, sys.argv[1])                 # the app's folder, as aura.py has it
from PySide6.QtCore import QTimer
from PySide6.QtGui import QGuiApplication, QInputDevice
import screen.screen
from screen.devices import Stays, what_changed

INPUT = 131                                     # the number an X server gave its input extension
MASTER_ADDED, MASTER_REMOVED, SLAVE_ADDED, SLAVE_REMOVED, SLAVE_ATTACHED, DEVICE_ENABLED, DEVICE_DISABLED = 1, 2, 4, 8, 16, 64, 128

def number(value, size):
    return value.to_bytes(size, sys.byteorder)

def event(flags, devices, kind=35, extension=INPUT, input_kind=11, says=None, sent=False):
    """An event of the X server as xcb hands it to Qt. `devices` is (number, flags) of each one told of."""
    told = b"".join(number(device, 2) + number(2, 2)            # the device, and the one it is attached to
                    + number(4, 1) + number(1, 1) + bytes(2)    # a slave pointer, enabled, two bytes of nothing
                    + number(its_flags, 4) for device, its_flags in devices)
    first = (number(kind | (0x80 if sent else 0), 1) + number(extension, 1) + number(77, 2)     # a sequence number
             + number((4 + len(told)) // 4, 4)                  # what follows the first 32 bytes, in fours
             + number(input_kind, 2) + number(1, 2) + number(123456, 4)                         # a device, the time
             + number(flags, 4) + number(len(devices) if says is None else says, 2) + bytes(10))
    assert len(first) == 32
    return first + number(77, 4) + told                         # xcb puts the whole sequence number in between

class Device:
    def __init__(self, number, name, kind):
        self._number, self._name, self._kind = number, name, kind
    def systemId(self):
        return self._number
    def name(self):
        return self._name
    def type(self):
        return self._kind

TOUCH, MOUSE = QInputDevice.DeviceType.TouchScreen, QInputDevice.DeviceType.Mouse
HAS = [Device(2, "Virtual core pointer", MOUSE), Device(9, "Waveshare  Waveshare", TOUCH), Device(11, "A mouse", MOUSE)]

app = QGuiApplication([])
app.setQuitOnLastWindowClosed(False)
out = {}

def given(what, logs=True, devices=lambda: HAS, read=ctypes.string_at):
    """What the filter answers Qt for an event at an address, and what it writes."""
    stays = Stays(INPUT, logs=logs, devices=devices, read=read)
    held = ctypes.create_string_buffer(what, len(what))
    wrote = io.StringIO()
    with redirect_stdout(wrote):
        answer = stays.nativeEventFilter(b"xcb_generic_event_t", ctypes.addressof(held))
        app.processEvents()                     # what it says of a device that came waits for a turn of the loop
        app.processEvents()
    return {"answer": list(answer), "kept_back": stays.kept_back, "wrote": wrote.getvalue().splitlines()}

a_touch = event(0, [], input_kind=22)           # XI_TouchBegin: not about which devices there are
out["read"] = {
    "the touch left": what_changed(event(SLAVE_REMOVED, [(9, SLAVE_REMOVED)]), INPUT),
    "two left, one stays": what_changed(event(SLAVE_REMOVED | DEVICE_DISABLED, [(9, SLAVE_REMOVED), (2, 0), (11, SLAVE_REMOVED)]), INPUT),
    "a master left": what_changed(event(MASTER_REMOVED, [(3, MASTER_REMOVED)]), INPUT),
    "one came": what_changed(event(SLAVE_ADDED, [(9, SLAVE_ADDED)]), INPUT),
    "one was enabled": what_changed(event(DEVICE_ENABLED, [(9, DEVICE_ENABLED)]), INPUT),
    "sent by another program": what_changed(event(SLAVE_REMOVED, [(9, SLAVE_REMOVED)], sent=True), INPUT),
    "a touch": what_changed(a_touch, INPUT),
    "another extension": what_changed(event(SLAVE_REMOVED, [(9, SLAVE_REMOVED)], extension=INPUT + 1), INPUT),
    "a key": what_changed(event(SLAVE_REMOVED, [(9, SLAVE_REMOVED)], kind=2), INPUT),
    "too short": what_changed(event(SLAVE_REMOVED, [(9, SLAVE_REMOVED)])[:20], INPUT),
    "the first 32 bytes alone": what_changed(event(SLAVE_REMOVED, [(9, SLAVE_REMOVED)])[:32], INPUT),
    "more devices said than told of": what_changed(event(SLAVE_REMOVED, [(9, SLAVE_REMOVED)], says=40), INPUT),
}
out["the touch left"] = given(event(SLAVE_REMOVED, [(9, SLAVE_REMOVED)]))
out["a mouse left"] = given(event(SLAVE_REMOVED, [(11, SLAVE_REMOVED)]))
out["one Qt never had left"] = given(event(SLAVE_REMOVED, [(40, SLAVE_REMOVED)]))
out["the touch left, no log"] = given(event(SLAVE_REMOVED, [(9, SLAVE_REMOVED)]), logs=False)
out["one came"] = given(event(SLAVE_ADDED | DEVICE_ENABLED, [(9, SLAVE_ADDED)]))
out["one left and one came"] = given(event(SLAVE_REMOVED | SLAVE_ADDED, [(9, SLAVE_REMOVED), (12, SLAVE_ADDED)]))
out["one was enabled"] = given(event(DEVICE_ENABLED, [(9, DEVICE_ENABLED)]))
out["a touch"] = given(a_touch)
def no_memory(at, size):
    raise OSError("no such memory")
out["cannot be read"] = given(event(SLAVE_REMOVED, [(9, SLAVE_REMOVED)]), read=no_memory)
def no_devices():
    raise RuntimeError("Qt has gone")
out["Qt's devices cannot be asked"] = given(event(SLAVE_REMOVED, [(9, SLAVE_REMOVED)]), devices=no_devices)
out["with Qt's own devices"] = given(event(SLAVE_REMOVED, [(9, SLAVE_REMOVED)]), devices=QInputDevice.devices)

# The screen, as the app makes it.
class Driver:
    def __init__(self, window): pass
    def every(self, refreshes): pass
screen.screen.Pace = Driver
filters = []
put, taken = app.installNativeEventFilter, app.removeNativeEventFilter
app.installNativeEventFilter = lambda it: (filters.append(["put", type(it).__name__]), put(it))[1]
app.removeNativeEventFilter = lambda it: (filters.append(["taken", type(it).__name__]), taken(it))[1]

def a_screen(on_the_x_server, extension):
    del filters[:]
    was = screen.screen.PACED_ON
    if on_the_x_server:
        screen.screen.PACED_ON = app.platformName()     # as if this window were one of the X server's
    screen.screen.input_extension = lambda: extension
    wrote = io.StringIO()
    with redirect_stdout(wrote):
        shown = screen.screen.Screen(side=360, logs=True, setup=False)
        has = type(shown._stays).__name__
        left = event(SLAVE_REMOVED, [(9, SLAVE_REMOVED)])
        held = ctypes.create_string_buffer(left, len(left))
        kept = shown._stays.nativeEventFilter(b"xcb_generic_event_t", ctypes.addressof(held)) if shown._stays else None
        shown.close()
    screen.screen.PACED_ON = was
    return {"has": has, "filters": list(filters), "kept": kept and list(kept),
            "wrote": [line for line in wrote.getvalue().splitlines() if "X server" in line]}

out["on the X server"] = a_screen(True, INPUT)
out["on an X server without the extension"] = a_screen(True, 0)
out["not on an X server"] = a_screen(False, INPUT)
print(json.dumps(out))
'''


@pytest.fixture(scope="module")
def seen() -> dict:
    done = subprocess.run([str(PYTHON), "-B", "-c", RUN, str(REPO / "aura")], capture_output=True, text=True,
                          timeout=120, env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout.splitlines()[-1])


# ----------------------------------------------------------------- what an event of the X server says

@needs_the_screen
def test_an_event_that_says_a_device_was_removed_is_read_with_the_devices_that_left(seen):
    assert seen["read"]["the touch left"] == [8, [9]]
    assert seen["read"]["two left, one stays"] == [8 | 128, [9, 11]], "the one that is only told of did not leave"
    assert seen["read"]["a master left"] == [2, [3]]


@needs_the_screen
def test_an_event_that_says_a_device_came_or_was_enabled_names_none_that_left(seen):
    assert seen["read"]["one came"] == [4, []]
    assert seen["read"]["one was enabled"] == [64, []]


@needs_the_screen
def test_an_event_another_program_sent_is_read_like_the_x_servers_own(seen):
    """Such an event has the highest bit of its kind set. Qt reads it as the server's (it masks the bit), so
    the screen must too, or a program that sends one would have Qt told."""
    assert seen["read"]["sent by another program"] == [8, [9]]


@needs_the_screen
@pytest.mark.parametrize("what", ["a touch", "another extension", "a key", "too short"])
def test_any_other_event_is_not_about_the_devices(seen, what):
    assert seen["read"][what] is None


@needs_the_screen
def test_no_device_is_read_from_beyond_what_was_given(seen):
    """The filter first reads the 32 bytes every event has, and the devices only once it knows the event is
    one that has them; and an event that says it tells of forty devices and has one is read as far as it goes."""
    assert seen["read"]["the first 32 bytes alone"] == [8, []]
    assert seen["read"]["more devices said than told of"] == [8, [9]]


# ----------------------------------------------------------------- what Qt is told, and what the log has

@needs_the_screen
def test_qt_is_not_told_that_the_touch_has_left_and_the_log_says_so(seen):
    """The lead's task of 14 December, 18:50: "a puck whose touch leaves and comes back goes on ... and a line
    in the log for each"."""
    left = seen["the touch left"]
    assert left["answer"] == [True, 0], "(True, 0) is what keeps an event from Qt"
    assert left["kept_back"] == 1
    assert left["wrote"] == ["[screen] The touch of the screen has left the X server (Waveshare  Waveshare): "
                             "the face goes on, and a tap works again when it is back"]


@needs_the_screen
def test_another_device_that_leaves_is_kept_back_too_and_is_not_called_the_touch(seen):
    """Qt deletes a mouse as it deletes a touch screen; only the words differ."""
    assert seen["a mouse left"]["answer"] == [True, 0]
    assert seen["a mouse left"]["wrote"] == ["[screen] An input device has left the X server (A mouse): "
                                              "the face goes on, and a tap works again when it is back"]
    assert seen["one Qt never had left"]["answer"] == [True, 0]
    assert "(one Qt had no name for)" in seen["one Qt never had left"]["wrote"][0]


@needs_the_screen
def test_nothing_is_written_when_the_screen_does_not_log(seen):
    assert seen["the touch left, no log"] == {"answer": [True, 0], "kept_back": 1, "wrote": []}


@needs_the_screen
def test_qt_is_told_when_a_device_comes_and_the_log_says_which_there_are(seen):
    """That is when the touch is back: Qt has to make it one of its devices for a tap to work."""
    came = seen["one came"]
    assert came["answer"] == [False, 0] and came["kept_back"] == 0
    assert came["wrote"] == ["[screen] An input device has come to the X server. There are now: "
                             "Virtual core pointer, Waveshare  Waveshare, A mouse"]


@needs_the_screen
def test_an_event_that_says_one_left_and_one_came_is_qts(seen):
    """Qt must hear of the one that came. Seen from the X server only as two events, one for each; should
    one ever say both, a device that comes is not lost for it."""
    both = seen["one left and one came"]
    assert both["answer"] == [False, 0] and both["kept_back"] == 0
    assert both["wrote"][0].startswith("[screen] An input device has come to the X server.")


@needs_the_screen
@pytest.mark.parametrize("what", ["one was enabled", "a touch"])
def test_every_other_event_is_qts_and_nothing_is_written(seen, what):
    """A touch above all: the filter is asked for every event there is."""
    assert seen[what] == {"answer": [False, 0], "kept_back": 0, "wrote": []}


@needs_the_screen
def test_an_event_that_cannot_be_read_is_qts_and_the_app_goes_on(seen):
    """An exception out of the filter would be one in Qt's event loop, for every event after it too."""
    failed = seen["cannot be read"]
    assert failed["answer"] == [False, 0] and failed["kept_back"] == 0
    assert failed["wrote"] == ["[screen] An event of the X server could not be read (no such memory): Qt has it as ever"]
    assert seen["Qt's devices cannot be asked"]["answer"] == [False, 0]


@needs_the_screen
def test_the_devices_are_asked_of_qt_when_nothing_else_is_given(seen):
    """Off the X server Qt has no device 9, so it is one "Qt had no name for": it was asked, and did not fall."""
    assert seen["with Qt's own devices"]["answer"] == [True, 0]
    assert "has left the X server" in seen["with Qt's own devices"]["wrote"][0]


# ----------------------------------------------------------------- the screen

@needs_the_screen
def test_on_the_x_server_the_screen_puts_it_between_the_server_and_qt_and_takes_it_away_when_closed(seen):
    on = seen["on the X server"]
    assert on["has"] == "Stays"
    assert on["filters"] == [["put", "Stays"], ["taken", "Stays"]]
    assert on["kept"] == [True, 0], "with the number the X server gave its input extension"
    assert any("has left the X server" in line for line in on["wrote"])


@needs_the_screen
def test_an_x_server_without_the_input_extension_is_said_in_the_log(seen):
    without = seen["on an X server without the extension"]
    assert without["has"] == "NoneType" and without["filters"] == []
    assert without["wrote"] == ["[screen] The X server's input extension was NOT found: "
                                "if the touch leaves it, Qt is told, and may fall"]


@needs_the_screen
def test_where_there_is_no_x_server_nothing_is_put_there(seen):
    """A Mac, and the tests: Qt has its devices another way there, and no event is an X server's."""
    off = seen["not on an X server"]
    assert off["has"] == "NoneType" and off["filters"] == [] and off["wrote"] == []


# ----------------------------------------------------------------- the trial with an X server (tools/ui/touch_leaves)

def test_the_trial_runs_the_boards_pyside6_and_this_trees_screen():
    """What it shows holds for the board only with the board's Qt: the version is read from the install's list,
    and the screen is the one of the tree the script stands in."""
    run = (RIG / "run.sh").read_text()
    assert "sed -n 's/^PySide6-Essentials==//p' \"$repo/setup/requirements-board.txt\"" in run
    assert re.search(r"^PySide6-Essentials==\d", (REPO / "setup" / "requirements-board.txt").read_text(), re.M)
    assert '--build-arg "PYSIDE=$version"' in run
    assert "PySide6-Essentials==$PYSIDE" in (RIG / "Dockerfile").read_text()
    assert '-v "$repo/aura":/tree/aura:ro' in run
    assert (REPO / "aura" / "screen" / "devices.py").exists()
    assert os.access(RIG / "run.sh", os.X_OK)


def test_the_trial_makes_the_screen_as_the_app_does_and_can_take_away_what_keeps_qt_from_being_told():
    alone = (RIG / "face_alone.py").read_text()
    assert "Screen(logs=True, setup=False)" in alone
    assert "faulthandler.enable()" in alone
    assert 'if "--as-qt-has-it" in sys.argv and shown._stays is not None:\n    app.removeNativeEventFilter(shown._stays)' in alone


def test_the_trial_fails_when_the_app_fell_or_a_tap_did_nothing_once_the_touch_was_back():
    cable = (RIG / "cable.py").read_text()
    assert "return not fell and back" in cable
    assert "sys.exit(0 if all(went) else 1)" in cable
    assert 'exit "$' in (RIG / "in_container.sh").read_text() or "exit $" in (RIG / "in_container.sh").read_text()
