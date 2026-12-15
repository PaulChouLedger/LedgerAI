"""What hides the pointer for as long as the session lasts (boot/hide_pointer.py).

The user at the panel, 14 December, 23:52: "also hide the ubintu cursor. white cursor appears during still
image". The X server draws a pointer where the panel was last touched whenever the app's window is not over
it. The session runs boot/hide_pointer.py beside the window manager; it asks the X server to draw none, and
stays, because the X server draws it again when whoever asked is gone.

These run it against stand-ins for the two X libraries. That the X server then draws no pointer was seen
with a real one, in a container (CLAUDE.md, "What is on the screen from power on").
"""

import ctypes
import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "boot" / "hide_pointer.py"
DISPLAY = 0xD15                             # what the stand-in gives for the connection


@pytest.fixture
def hide_pointer():
    spec = importlib.util.spec_from_file_location("hide_pointer", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Function:
    """One function of a library: notes how it was called, and answers. ctypes is told what a function
    takes and gives by setting names on it, which this takes as a function of a library does."""

    def __init__(self, name, calls, answer):
        self.name, self.calls, self.answer = name, calls, answer

    def __call__(self, *given):
        plain = tuple(one for one in given if one is None or isinstance(one, (int, bytes)))
        self.calls.append((self.name, *plain))
        return self.answer(*given) if callable(self.answer) else self.answer


def libraries(calls, **other):
    answers = {"XOpenDisplay": DISPLAY, "XScreenCount": 1, "XRootWindow": lambda display, screen: 0x500 + screen,
               "XFlush": 1, "XNextEvent": 0, "XCloseDisplay": 0, "XFixesQueryExtension": 1, "XFixesHideCursor": None, **other}
    x11, xfixes = type("X11", (), {})(), type("XFixes", (), {})()
    for name, answer in answers.items():
        setattr(xfixes if name.startswith("XFixes") else x11, name, Function(name, calls, answer))
    return x11, xfixes


def test_the_x_server_is_asked_to_draw_no_pointer_and_the_connection_is_kept(hide_pointer):
    calls = []
    x11, xfixes = libraries(calls)
    assert hide_pointer.hide(x11, xfixes) == DISPLAY, "whoever asked has to stay: the connection is given back"
    assert calls == [("XOpenDisplay", None), ("XFixesQueryExtension", DISPLAY), ("XScreenCount", DISPLAY),
                     ("XRootWindow", DISPLAY, 0), ("XFixesHideCursor", DISPLAY, 0x500), ("XFlush", DISPLAY)], \
        "on the whole screen, whatever window the pointer is over; sent at once; and the connection not closed"
    # A connection is a pointer of 64 bits: ctypes would cut it to 32 unless it is told.
    assert x11.XOpenDisplay.restype is ctypes.c_void_p
    assert xfixes.XFixesHideCursor.argtypes == [ctypes.c_void_p, ctypes.c_ulong]


def test_an_x_server_with_two_screens_has_it_hidden_on_both(hide_pointer):
    calls = []
    hide_pointer.hide(*libraries(calls, XScreenCount=2))
    assert [call for call in calls if call[0] == "XFixesHideCursor"] == [("XFixesHideCursor", DISPLAY, 0x500),
                                                                         ("XFixesHideCursor", DISPLAY, 0x501)]


@pytest.mark.parametrize("missing, why", [({"XOpenDisplay": None}, "no X server answers"),
                                          ({"XFixesQueryExtension": 0}, "the X server has no XFixes extension")])
def test_without_an_x_server_or_its_extension_nothing_is_asked_and_it_says_why(hide_pointer, missing, why):
    calls = []
    with pytest.raises(RuntimeError, match=why):
        hide_pointer.hide(*libraries(calls, **missing))
    assert not [call for call in calls if call[0] in ("XFixesHideCursor", "XRootWindow")]


def test_it_waits_on_the_connection_until_the_x_server_goes(hide_pointer):
    """Xlib ends the process when the X server is gone; until then every word that comes is taken and
    nothing is done about it, so the connection is never left unread."""
    calls = []

    def a_word_or_the_end(display, event):
        if len(calls) >= 3:
            raise SystemExit(1)             # as Xlib does
        return 0

    x11, _ = libraries(calls, XNextEvent=a_word_or_the_end)
    with pytest.raises(SystemExit):
        hide_pointer.stay(x11, DISPLAY)
    assert calls == [("XNextEvent", DISPLAY)] * 3


def test_where_it_cannot_hide_the_pointer_it_says_so_and_ends(tmp_path):
    """A machine without the libraries, or with no X server at the address: one line, and the session goes
    on without it (it is run beside the rest). No X server is at this address on any machine."""
    ran = subprocess.run([sys.executable, "-B", str(SCRIPT)], capture_output=True, text=True, timeout=30,
                         env={"PATH": os.environ.get("PATH", ""), "DISPLAY": ":98765", "HOME": str(tmp_path)})
    assert ran.returncode == 1 and ran.stdout == ""
    assert ran.stderr.startswith("[session] The pointer is NOT hidden: ") and len(ran.stderr.splitlines()) == 1


def test_it_needs_nothing_but_python_and_the_two_libraries():
    """The session runs it with the board's own python3, outside the app's environment."""
    source = SCRIPT.read_text()
    imports = [line.split()[1] for line in source.splitlines() if line.startswith(("import ", "from "))]
    assert sorted(imports) == ["ctypes", "sys"]
    assert 'X11, XFIXES = "libX11.so.6", "libXfixes.so.3"' in source
