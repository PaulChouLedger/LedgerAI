"""How often a window is drawn: at every refresh of the display, or at every second.

    pace = Pace(window)     # the X server's number of a window that OpenGL draws
    pace.every(2)           # from now on each frame waits for two refreshes: 30 a second on a display of 60
    pace.every(1)

Qt reads this number (the swap interval) from the window's format when the
window is made and never again. A window that is to be drawn less often for
a while and then as before has to ask the driver itself: glXSwapIntervalEXT
(GLX_EXT_swap_control), which takes the number for any window of the X
server and from any connection to it. This keeps a connection of its own, so
Qt's connection and the thread that draws are left alone, and it can be
called from any thread.

On an earlier board the face was switched four times, five seconds each: 60
frames a second, 30, 60, 30. Asked from the thread that draws instead (a
render job), the process ended with a core dump there. On the Orin NX the
switch has not been counted second by second; the app's log has the face
drawn 38 to 53 times a second over a question and its answer.

No Qt here; screen.py hands it the window.
"""

import ctypes


class Pace:
    def __init__(self, window: int):
        x11, gl = ctypes.CDLL("libX11.so.6"), ctypes.CDLL("libGL.so.1")
        x11.XOpenDisplay.restype = ctypes.c_void_p
        x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
        x11.XFlush.argtypes = [ctypes.c_void_p]
        gl.glXGetProcAddress.restype = ctypes.c_void_p
        gl.glXGetProcAddress.argtypes = [ctypes.c_char_p]
        self._window = window
        self._flush = x11.XFlush
        self._server = x11.XOpenDisplay(None)       # the one DISPLAY names
        if not self._server:
            raise RuntimeError("the X server cannot be reached")
        at = gl.glXGetProcAddress(b"glXSwapIntervalEXT")
        if not at:
            raise RuntimeError("the display driver has no glXSwapIntervalEXT")
        self._set = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int)(at)

    def every(self, refreshes: int) -> None:
        self._set(self._server, self._window, refreshes)
        self._flush(self._server)
