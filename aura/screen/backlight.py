"""The panel's light: out while the face is dark for good, lit otherwise.

The panel cannot be told to put its light out over its cable (it answers
nothing on DDC, and with the signal switched off it goes dark but flashes
every three seconds, looking for one). So a wire goes from the panel's board
to pin 7 of the Jetson's header, which is the line PAC.06 of the board's GPIO
chip: high, the light is on; low, it is out. On and off only.

The app asks the kernel for that line when the screen is made and keeps it
until it ends (`gpioinfo gpiochip0` then names `aura-backlight` beside it),
through the kernel's own GPIO device and the standard library: nothing is
installed for it. The account has the device by its group, `gpio`.

**The light is on whenever in doubt.** It is put on when the line is asked
for, before the first frame, and again before the app lets go of it, because
a line that is let go keeps what it was last put at: an app that ends while
she sleeps must not leave a puck that is awake and dark. Where the line cannot
be had (a Mac, a board without that chip, a line that is somebody else's, or
one of another name) nothing is switched, the screen is as it was before
there was a wire, and the log says once why.

What the app cannot know is whether the pin drives: that needs its pad made
an output at each start of the board, which is the install's to see to,
and the wire.
"""

from __future__ import annotations

import atexit
import os
import struct

try:
    import fcntl
except ImportError:         # no such thing outside Unix, and no such chip either
    fcntl = None

CHIP = "/dev/gpiochip0"     # tegra234-gpio on the Orin NX
LINE = 144                  # PAC.06 there: pin 7 of the 40-pin header
LINE_NAME = "PAC.06"        # what the kernel must call that line, or it is not asked for
CONSUMER = "aura-backlight"

# The kernel's GPIO device, as linux/gpio.h has it (the calls `gpioset` 1.6 makes, which switched this light
# on the Orin NX on 14 December). A request is the direction, the size of what is passed, 0xB4 and a number.
_LINE_INFO = struct.Struct("=II32s32s")             # gpioline_info: offset, flags, name, consumer
_HANDLE = struct.Struct("=64II64s32sIi")            # gpiohandle_request: offsets, flags, values, label, lines, fd
_VALUES = struct.Struct("=64s")                     # gpiohandle_data
_GET_LINE_INFO = (3 << 30) | (_LINE_INFO.size << 16) | (0xB4 << 8) | 0x02
_GET_LINE_HANDLE = (3 << 30) | (_HANDLE.size << 16) | (0xB4 << 8) | 0x03
_SET_LINE_VALUES = (3 << 30) | (_VALUES.size << 16) | (0xB4 << 8) | 0x09
_AS_OUTPUT = 1 << 1                                 # GPIOHANDLE_REQUEST_OUTPUT


class _Kernel:
    """The three things asked of the kernel; a test puts its own in their place."""

    @staticmethod
    def open(path: str) -> int:
        return os.open(path, os.O_RDONLY | getattr(os, "O_CLOEXEC", 0))

    @staticmethod
    def ioctl(fd: int, request: int, passed: bytearray) -> None:
        if fcntl is None:
            raise OSError("this machine has no such device")
        fcntl.ioctl(fd, request, passed)

    @staticmethod
    def close(fd: int) -> None:
        os.close(fd)


class Backlight:
    """The line the panel's light hangs on. Made, it is lit."""

    def __init__(self, logs: bool = False, chip: str = CHIP, line: int = LINE, name: str = LINE_NAME, kernel=None):
        self._logs = logs
        self._kernel = kernel or _Kernel
        self._fd = -1
        self._lit = True
        self._where = f"{name}, line {line} of {chip}"
        try:
            self._fd = self._ask_for(chip, line, name)
        except OSError as error:
            self._say(f"The panel's light is NOT switched by the app, and stays as it is ({self._where}): {error.strerror or error}")
            return
        self._say(f"The panel's light is the app's to switch ({self._where}): lit")
        atexit.register(self.close)

    def _ask_for(self, chip: str, line: int, name: str) -> int:
        """The line, as an output that is high: the file the kernel gives for it."""
        fd = self._kernel.open(chip)
        try:
            info = bytearray(_LINE_INFO.pack(line, 0, b"", b""))
            self._kernel.ioctl(fd, _GET_LINE_INFO, info)
            called = _LINE_INFO.unpack(info)[2].split(b"\0")[0].decode("ascii", "replace")
            if called != name:
                raise OSError(0, f"that line is called {called or 'nothing'!s} on this board")
            offsets, high = [line] + [0] * 63, b"\x01" + bytes(63)
            asked = bytearray(_HANDLE.pack(*offsets, _AS_OUTPUT, high, CONSUMER.encode(), 1, -1))
            self._kernel.ioctl(fd, _GET_LINE_HANDLE, asked)
            given = _HANDLE.unpack(asked)[-1]
            if given < 0:
                raise OSError(0, "the kernel gave no line")
            return given
        finally:
            self._kernel.close(fd)

    @property
    def switched(self) -> bool:
        """Whether the app has the line."""
        return self._fd >= 0

    @property
    def lit(self) -> bool:
        return self._lit

    def put(self, lit: bool) -> None:
        """On or out. Asked for what it is already, nothing is done."""
        lit = bool(lit)
        if self._fd < 0 or lit == self._lit:
            return
        try:
            self._kernel.ioctl(self._fd, _SET_LINE_VALUES, bytearray(_VALUES.pack(b"\x01" if lit else b"\x00")))
        except OSError as error:
            # Not to be had any more: let go, which leaves the light as it is, and say so once.
            self._say(f"The panel's light could NOT be put {'on' if lit else 'out'} ({self._where}): {error.strerror or error}. "
                      "It is not switched from here on")
            self._let_go()
            return
        self._lit = lit
        self._say(f"The panel's light is {'lit' if lit else 'out'}")

    def close(self) -> None:
        """The app ends, or the screen does: lit, and the line let go. It keeps what it was last put at."""
        if self._fd < 0:
            return
        self.put(True)
        self._let_go()

    def _let_go(self) -> None:
        fd, self._fd = self._fd, -1
        if fd >= 0:
            try:
                self._kernel.close(fd)
            except OSError:
                pass

    def _say(self, words: str) -> None:
        if self._logs:
            print(f"[backlight] {words}", flush=True)
