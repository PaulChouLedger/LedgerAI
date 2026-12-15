"""The pin the panel's light hangs on (aura/screen/backlight.py), against a stand-in for the kernel.

The stand-in takes the three calls the app makes of the kernel's GPIO device and reads what is passed by
linux/gpio.h, written out here on its own: the numbers of the requests and where each field stands are the
header's on the Orin NX (5.15.199-tegra, read there on 14 December), not the app's. When the screen puts the
light on and out is in tests/ui/test_screen_light.py.
"""

import errno
import struct
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "aura"))

from screen import backlight as module      # noqa: E402
from screen.backlight import Backlight      # noqa: E402

# linux/gpio.h: _IOWR(0xB4, nr, struct), with the struct's size in the number.
GPIO_GET_LINEINFO_IOCTL = 0xC048B402            # struct gpioline_info, 72 bytes
GPIO_GET_LINEHANDLE_IOCTL = 0xC16CB403          # struct gpiohandle_request, 364 bytes
GPIOHANDLE_SET_LINE_VALUES_IOCTL = 0xC040B409   # struct gpiohandle_data, 64 bytes
GPIOHANDLE_REQUEST_OUTPUT = 2


class Board:
    """A GPIO chip as the kernel shows it: lines with names, one of them the light's."""

    def __init__(self, names=None, there=True, allowed=True, taken_by="", fails_at=None):
        self.names = names if names is not None else {144: "PAC.06", 143: "PAC.05"}
        self.there, self.allowed, self.taken_by, self.fails_at = there, allowed, taken_by, fails_at
        self.files, self.next = {}, 40
        self.asked, self.put, self.closed = [], [], []
        self.level = {}

    def open(self, path):
        if not self.there:
            raise FileNotFoundError(errno.ENOENT, "No such file or directory", path)
        if not self.allowed:
            raise PermissionError(errno.EACCES, "Permission denied", path)
        self.next += 1
        self.files[self.next] = ("chip", path)
        return self.next

    def ioctl(self, fd, request, passed):
        kind, what = self.files[fd]
        if request == GPIO_GET_LINEINFO_IOCTL and kind == "chip":
            assert len(passed) == 72
            line, = struct.unpack_from("<I", passed, 0)
            struct.pack_into("<I", passed, 4, 0)
            passed[8:40] = self.names.get(line, "").encode().ljust(32, b"\0")
            passed[40:72] = self.taken_by.encode().ljust(32, b"\0")
        elif request == GPIO_GET_LINEHANDLE_IOCTL and kind == "chip":
            assert len(passed) == 364
            offsets = struct.unpack_from("<64I", passed, 0)
            flags, = struct.unpack_from("<I", passed, 256)
            values = bytes(passed[260:324])
            label = bytes(passed[324:356]).split(b"\0")[0].decode()
            lines, = struct.unpack_from("<I", passed, 356)
            if self.taken_by:
                raise OSError(errno.EBUSY, "Device or resource busy")
            self.next += 1
            self.files[self.next] = ("lines", offsets[:lines])
            self.asked.append({"chip": what, "lines": list(offsets[:lines]), "flags": flags, "values": list(values[:lines]),
                               "label": label, "rest": set(offsets[lines:]) | set(values[lines:])})
            for line, value in zip(offsets[:lines], values[:lines]):
                self.level[line] = value
            struct.pack_into("<i", passed, 360, self.next)
        elif request == GPIOHANDLE_SET_LINE_VALUES_IOCTL and kind == "lines":
            assert len(passed) == 64
            if self.fails_at is not None and len(self.put) >= self.fails_at:
                raise OSError(errno.ENODEV, "No such device")
            for line, value in zip(what, bytes(passed)):
                self.level[line] = value
                self.put.append(value)
        else:
            raise OSError(errno.ENOTTY, "Inappropriate ioctl for device")

    def close(self, fd):
        self.closed.append(self.files.pop(fd)[0])


def said(capsys):
    return [line for line in capsys.readouterr().out.splitlines() if line.startswith("[backlight]")]


def test_the_requests_are_the_kernels_own():
    assert (module._GET_LINE_INFO, module._GET_LINE_HANDLE, module._SET_LINE_VALUES) == (
        GPIO_GET_LINEINFO_IOCTL, GPIO_GET_LINEHANDLE_IOCTL, GPIOHANDLE_SET_LINE_VALUES_IOCTL)
    assert (module.CHIP, module.LINE, module.LINE_NAME) == ("/dev/gpiochip0", 144, "PAC.06"), "pin 7 of the Orin NX's header"


def test_it_asks_for_the_one_line_as_an_output_that_is_high_and_keeps_it(capsys):
    """Lit before there is a frame: the line is high from the request itself, with no moment at nought."""
    board = Board()
    light = Backlight(logs=True, kernel=board)
    assert board.asked == [{"chip": "/dev/gpiochip0", "lines": [144], "flags": GPIOHANDLE_REQUEST_OUTPUT, "values": [1],
                            "label": "aura-backlight", "rest": {0}}]
    assert light.switched and light.lit and board.level == {144: 1}
    assert board.closed == ["chip"] and list(board.files.values()) == [("lines", (144,))], "the chip is let go, the line kept"
    assert said(capsys) == ["[backlight] The panel's light is the app's to switch (PAC.06, line 144 of /dev/gpiochip0): lit"]


def test_it_is_put_out_and_on_and_the_log_has_each_switch(capsys):
    board = Board()
    light = Backlight(logs=True, kernel=board)
    said(capsys)
    light.put(False)
    assert board.level[144] == 0 and not light.lit
    light.put(False)
    light.put(True)
    light.put(True)
    assert board.put == [0, 1], "asked for what it is already, the kernel is not"
    assert board.level[144] == 1 and light.lit
    assert said(capsys) == ["[backlight] The panel's light is out", "[backlight] The panel's light is lit"]


def test_closed_while_it_is_out_it_is_lit_and_let_go(capsys):
    """A line that is let go keeps what it was last put at: an app that ends while she sleeps leaves it on."""
    board = Board()
    light = Backlight(logs=True, kernel=board)
    light.put(False)
    said(capsys)
    light.close()
    assert board.level[144] == 1 and board.files == {} and board.closed == ["chip", "lines"]
    assert not light.switched
    assert said(capsys) == ["[backlight] The panel's light is lit"]
    light.put(False)
    light.close()
    assert board.level[144] == 1 and board.put == [0, 1], "and nothing after"


def test_it_is_closed_when_the_app_ends_however_it_ends(monkeypatch):
    at_the_end = []
    monkeypatch.setattr(module.atexit, "register", at_the_end.append)
    light = Backlight(kernel=Board())
    assert at_the_end == [light.close]
    Backlight(kernel=Board(there=False))
    assert len(at_the_end) == 1, "nothing to close where there is no line"


@pytest.mark.parametrize("board, why", [
    (Board(there=False), "No such file or directory"),
    (Board(allowed=False), "Permission denied"),
    (Board(taken_by="gpioset"), "Device or resource busy"),
    (Board(names={144: "PQ.05"}), "that line is called PQ.05 on this board"),
    (Board(names={}), "that line is called nothing on this board"),
], ids=["no such chip", "not the account's", "somebody else has the line", "a line of another name", "no such line"])
def test_where_the_line_cannot_be_had_nothing_is_switched_and_the_log_says_once_why(board, why, capsys):
    """A Mac, a board of another kind, a line somebody else holds: the screen is as it was before there was a wire."""
    light = Backlight(logs=True, kernel=board)
    assert not light.switched and light.lit
    light.put(False)
    light.put(True)
    light.close()
    assert board.put == [] and board.level == {} and "lines" not in [kind for kind, _ in board.files.values()]
    assert board.files == {}, "the chip is not kept open either"
    assert said(capsys) == ["[backlight] The panel's light is NOT switched by the app, and stays as it is "
                            f"(PAC.06, line 144 of /dev/gpiochip0): {why}"]


def test_a_line_that_is_lost_while_the_app_has_it_is_let_go_and_said_once(capsys):
    board = Board(fails_at=1)
    light = Backlight(logs=True, kernel=board)
    light.put(False)
    said(capsys)
    light.put(True)
    assert not light.switched and board.files == {}
    light.put(True)
    light.close()
    assert said(capsys) == ["[backlight] The panel's light could NOT be put on (PAC.06, line 144 of /dev/gpiochip0): "
                            "No such device. It is not switched from here on"]


def test_nothing_is_printed_unless_the_log_is_wanted(capsys):
    light = Backlight(kernel=Board())
    light.put(False)
    light.close()
    Backlight(kernel=Board(there=False)).put(False)
    assert capsys.readouterr().out == ""


def test_on_this_machine_where_there_is_no_such_chip_it_is_made_and_switches_nothing(tmp_path, capsys):
    """With the kernel itself, as on the Mac and in the simulation."""
    light = Backlight(logs=True, chip=str(tmp_path / "gpiochip0"))
    light.put(False)
    light.close()
    assert not light.switched and light.lit
    assert len(said(capsys)) == 1


def test_a_file_that_is_no_gpio_chip_is_not_taken_for_one(tmp_path, capsys):
    """The kernel refuses the request, which is all that is known of such a file."""
    chip = tmp_path / "gpiochip0"
    chip.write_bytes(b"")
    light = Backlight(logs=True, chip=str(chip))
    assert not light.switched
    assert len(said(capsys)) == 1


def test_it_needs_nothing_that_is_installed():
    """The standard library only: no line of the install's lists is its."""
    source = (REPO / "aura" / "screen" / "backlight.py").read_text()
    imported = {line.split()[1] for line in source.splitlines() if line.strip().startswith(("import ", "from "))}
    assert imported == {"__future__", "atexit", "os", "struct", "fcntl"}
