#!/usr/bin/env python3
"""hide_pointer.py — no pointer on the screen, for as long as the session lasts.

The session starts this beside the window manager (boot/aura_session.sh).

The panel is touched with a finger, and a finger has no pointer. The X server
has one all the same, and moves it to wherever the panel was last touched.
Over the app's window it is not drawn: the window says so. But whenever that
window is not there (from the session's start until the app has its window
up, and while the app is started again after an update, a deploy or a fall)
what is on the panel is the picture the session painted, and on it stood a
white arrow where the last tap had been: the window manager gives the screen
a pointer of its own when it starts.

This asks the X server not to draw the pointer anywhere on the screen
(HideCursor of its XFixes extension), whatever window it is over and whoever
gave that window a pointer, and then waits. The X server keeps it hidden for
as long as whoever asked is connected to it, so this stays, doing nothing,
and ends when the X server does. Touch is as it was: the pointer still goes
where the finger is, and is not drawn there.

It uses the X libraries the board has (libX11, libXfixes), through ctypes,
and no package of Python's.
"""

import ctypes
import sys

X11, XFIXES = "libX11.so.6", "libXfixes.so.3"
AN_EVENT = 192                  # bytes: the room Xlib wants for one event (24 longs)


def hide(x11, xfixes, display_name=None):
    """Ask the X server to draw no pointer on its screens. Gives the
    connection, which has to be kept: the pointer is back when it closes."""
    x11.XOpenDisplay.restype = ctypes.c_void_p
    x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
    x11.XScreenCount.argtypes = [ctypes.c_void_p]
    x11.XRootWindow.restype = ctypes.c_ulong
    x11.XRootWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
    x11.XFlush.argtypes = [ctypes.c_void_p]
    xfixes.XFixesQueryExtension.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int)]
    xfixes.XFixesHideCursor.argtypes = [ctypes.c_void_p, ctypes.c_ulong]

    display = x11.XOpenDisplay(display_name)
    if not display:
        raise RuntimeError("no X server answers")
    first_event, first_error = ctypes.c_int(), ctypes.c_int()
    if not xfixes.XFixesQueryExtension(display, ctypes.byref(first_event), ctypes.byref(first_error)):
        raise RuntimeError("the X server has no XFixes extension")
    for screen in range(x11.XScreenCount(display)):
        xfixes.XFixesHideCursor(display, x11.XRootWindow(display, screen))
    x11.XFlush(display)
    return display


def stay(x11, display) -> None:
    """Wait on the connection for ever. Nothing was asked for, so nothing
    comes but the odd word every client is sent (the keyboard's layout);
    when the X server goes, Xlib ends the process."""
    x11.XNextEvent.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    event = ctypes.create_string_buffer(AN_EVENT)
    while True:
        x11.XNextEvent(display, event)


def main() -> int:
    try:
        x11, xfixes = ctypes.CDLL(X11), ctypes.CDLL(XFIXES)
        display = hide(x11, xfixes)
    except (OSError, RuntimeError) as error:
        print(f"[session] The pointer is NOT hidden: {error}", file=sys.stderr, flush=True)
        return 1
    print("[session] The pointer is hidden for as long as the session lasts", flush=True)
    stay(x11, display)
    return 0


if __name__ == "__main__":
    sys.exit(main())
