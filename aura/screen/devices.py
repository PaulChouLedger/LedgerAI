"""An input device that leaves the X server does not end the app.

On 14 December the panel's touch left the USB of the Orin NX for 51 s and the
app fell that second, with a segmentation fault and nothing in the log. It
is Qt's (6.8.0, and the same lines are in 6.10): when the X server says a
device has gone, Qt's xcb plugin deletes what it kept of that device at
once, while what the device last said, the finger that was on the glass
being lifted, may still wait in Qt's own queue with a pointer to it. Qt
then asks whether that device is still one it knows by reading it
(QInputDevicePrivate::isRegistered), and falls. With no finger down nothing
waits and nothing happens, which is why a cable pulled from a puck nobody is
touching does no harm.

So Qt is not told that a device has gone. Stays is given every event of the
X server before Qt has it (a native event filter) and keeps back the one
that says so: what Qt has of the device then stays, to no harm, since
nothing comes from it any more. Qt is told as ever when a device comes, and
it is then that it sorts out what it has, with nothing of the old one
waiting: the panel comes back as a device of the X server, and a tap works
again. tools/ui/touch_leaves/run.sh pulls the cable six ways in a container
with the board's Qt; told, Qt fell in the three with a finger down.

The log has a line each way:

    [screen] The touch of the screen has left the X server (Waveshare  Waveshare): the face goes on, and a tap works again when it is back
    [screen] An input device has come to the X server. There are now: Virtual core pointer, ..., Waveshare  Waveshare

Qt's own names and numbers of the X protocol are used here because PySide6
gives none: an event of the input extension is a "generic event" (35) of
that extension's number, of the kind "hierarchy changed" (11), with what
has changed in its flags.
"""

import ctypes
import struct

from PySide6.QtCore import QAbstractNativeEventFilter, QTimer
from PySide6.QtGui import QInputDevice

GENERIC_EVENT = 35                      # XCB_GE_GENERIC
HIERARCHY_CHANGED = 11                  # XCB_INPUT_HIERARCHY (XI_HierarchyChanged)
CAME = 1 | 4                            # a master or a slave device was added
LEFT = 2 | 8                            # or removed
# xcb_input_hierarchy_event_t: the kind of event, the extension, a sequence number, how much follows the first
# 32 bytes (in fours), the kind of input event, a device, the time, the flags, how many devices are told of.
_EVENT = struct.Struct("=BBHIHHIIH")
# After the first 32 bytes xcb puts the whole sequence number; then one of these for each device:
# xcb_input_hierarchy_info_t, the device, what it is attached to, its type, whether it is enabled, and its flags.
_DEVICE = struct.Struct("=HHBBxxI")
_DEVICES_AT = 36


def input_extension() -> int:
    """The number the X server has given its input extension, which every
    event of it carries; 0 when there is no X server or no such extension."""
    try:
        x11 = ctypes.CDLL("libX11.so.6")
    except OSError:
        return 0
    x11.XOpenDisplay.restype = ctypes.c_void_p
    x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
    x11.XQueryExtension.argtypes = [ctypes.c_void_p, ctypes.c_char_p] + [ctypes.POINTER(ctypes.c_int)] * 3
    x11.XCloseDisplay.argtypes = [ctypes.c_void_p]
    server = x11.XOpenDisplay(None)             # the one DISPLAY names; a connection of its own, as pace.py has
    if not server:
        return 0
    number, first_event, first_error = ctypes.c_int(0), ctypes.c_int(0), ctypes.c_int(0)
    there = x11.XQueryExtension(server, b"XInputExtension", ctypes.byref(number), ctypes.byref(first_event), ctypes.byref(first_error))
    x11.XCloseDisplay(server)
    return number.value if there else 0


def what_changed(event: bytes, extension: int):
    """What an event of the X server says of its input devices: (the flags,
    the devices that left), or None when it is not about that. `event` is
    its first bytes, as many as there are."""
    if len(event) < _EVENT.size:
        return None
    kind, of, _, follows, input_kind, _, _, flags, devices = _EVENT.unpack_from(event)
    if kind & 0x7F != GENERIC_EVENT or of != extension or input_kind != HIERARCHY_CHANGED:
        return None
    left = []
    for at in range(_DEVICES_AT, _DEVICES_AT + devices * _DEVICE.size, _DEVICE.size):
        if at + _DEVICE.size > min(len(event), _DEVICES_AT + 4 * follows):
            break
        device, _, _, _, its_flags = _DEVICE.unpack_from(event, at)
        if its_flags & LEFT:
            left.append(device)
    return flags, left


class Stays(QAbstractNativeEventFilter):
    """Keeps from Qt the word that an input device has left the X server."""

    def __init__(self, extension: int, logs: bool = False, read=ctypes.string_at, devices=QInputDevice.devices):
        """`read` gives so many bytes of memory at an address, and
        `devices` the input devices Qt has; a test puts its own in their place."""
        super().__init__()
        self._extension, self._logs, self._read, self._devices = extension, logs, read, devices
        self.kept_back = 0

    def nativeEventFilter(self, kind, message):
        """Qt's, for every event of the X server: (True, 0) keeps it from Qt."""
        try:
            return self._keeps_back(int(message)), 0
        except Exception as error:      # never the app's end, and never an event lost for it
            self._say(f"An event of the X server could not be read ({error}): Qt has it as ever")
            return False, 0

    def _keeps_back(self, at: int) -> bool:
        # The first 32 bytes are there in every event; the devices only in one of this kind.
        changed = what_changed(self._read(at, 32), self._extension)
        if changed is None:
            return False
        flags = changed[0]
        if flags & CAME:
            QTimer.singleShot(0, self._came)        # when Qt has heard of it
            return False
        if not flags & LEFT:
            return False                            # enabled, disabled, attached: Qt does nothing with these
        follows = _EVENT.unpack_from(self._read(at, _EVENT.size))[3]
        left = what_changed(self._read(at, _DEVICES_AT + 4 * follows), self._extension)[1]
        self.kept_back += 1
        what, names = self._called(left)
        self._say(f"{what} has left the X server ({names}): the face goes on, and a tap works again when it is back")
        return True

    def _called(self, left: list) -> tuple:
        """The devices that left, by what Qt has of them: it still has them."""
        gone = [device for device in self._devices() if device.systemId() in left]
        names = ", ".join(sorted({device.name() for device in gone})) or "one Qt had no name for"
        touch = any(device.type() == QInputDevice.DeviceType.TouchScreen for device in gone)
        return ("The touch of the screen" if touch else "An input device"), names

    def _came(self) -> None:
        names = ", ".join(device.name() for device in self._devices())
        self._say(f"An input device has come to the X server. There are now: {names}")

    def _say(self, words: str) -> None:
        if self._logs:
            print(f"[screen] {words}", flush=True)
