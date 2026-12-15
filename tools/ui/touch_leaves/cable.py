"""The panel's cable pulled six ways, and what the app's screen does each time (run.sh).

    python3 cable.py AURA_FOLDER [--as-qt-has-it] [WORDS OF A CASE ...]

A touch screen is made with the kernel's uinput and taken away again. Exits 1 if the app fell in any of them,
or a tap did nothing once the touch was back.
"""
import os
import subprocess
import sys
import time

from evdev import AbsInfo, UInput, ecodes as e

SIDE = 1080
THE_MUTE_CONTROL, NO_CONTROL = (630, 830), (540, 400)
CASES = ("never touched, it leaves", "tapped, then it leaves", "it leaves with a finger down, after taps",
         "it leaves with a finger down, the first there was", "it leaves with a finger down on a control",
         "the touch comes after the app has started")


def panel():
    across = AbsInfo(value=0, min=0, max=SIDE - 1, fuzz=0, flat=0, resolution=8)
    return UInput({e.EV_KEY: [e.BTN_TOUCH],
                   e.EV_ABS: [(e.ABS_X, across), (e.ABS_Y, across), (e.ABS_MT_SLOT, AbsInfo(0, 0, 4, 0, 0, 0)),
                              (e.ABS_MT_TRACKING_ID, AbsInfo(0, 0, 65535, 0, 0, 0)),
                              (e.ABS_MT_POSITION_X, across), (e.ABS_MT_POSITION_Y, across)]},
                  name="Stand-in Waveshare", vendor=0x0712, product=0x000a, input_props=[e.INPUT_PROP_DIRECT])


def down(touch, x, y, finger):
    for code, value in ((e.ABS_MT_SLOT, 0), (e.ABS_MT_TRACKING_ID, finger), (e.ABS_MT_POSITION_X, x),
                        (e.ABS_MT_POSITION_Y, y), (e.ABS_X, x), (e.ABS_Y, y)):
        touch.write(e.EV_ABS, code, value)
    touch.write(e.EV_KEY, e.BTN_TOUCH, 1)
    touch.syn()


def tap(touch, x, y, finger):
    down(touch, x, y, finger)
    time.sleep(0.08)
    touch.write(e.EV_ABS, e.ABS_MT_TRACKING_ID, -1)
    touch.write(e.EV_KEY, e.BTN_TOUCH, 0)
    touch.syn()
    time.sleep(0.6)


def the_x_server_has_it():
    return "Stand-in Waveshare" in subprocess.run(["xinput", "list", "--name-only"], capture_output=True, text=True).stdout


def run(case, tree, options):
    print(f"\n===== {case}", flush=True)
    command = [sys.executable, "-u", "face_alone.py", tree] + options
    if os.environ.get("WHERE"):         # under gdb, which reads Qt's libraries alone (it falls over another's)
        command = ["gdb", "-q", "-batch", "-ex", "set auto-solib-add off", "-ex", "run", "-ex", "sharedlibrary libQt6",
                   "-ex", "sharedlibrary libxcb", "-ex", "sharedlibrary libc.so", "-ex", "bt 45", "--args"] + command
    alive = lambda: "alive" if face.poll() is None else f"DOWN, it ended with {face.returncode}"     # noqa: E731
    touch = None
    if case != "the touch comes after the app has started":
        touch = panel()
        time.sleep(1.5)
    face = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    time.sleep(6)
    if touch is None:
        touch = panel()
        time.sleep(1.5)
    print(f"the X server has the touch: {the_x_server_has_it()}", flush=True)
    if case in ("tapped, then it leaves", "it leaves with a finger down, after taps", "the touch comes after the app has started"):
        tap(touch, *THE_MUTE_CONTROL, 1)
        tap(touch, *THE_MUTE_CONTROL, 2)
    if case.startswith("it leaves with a finger down"):
        down(touch, *(THE_MUTE_CONTROL if "on a control" in case else NO_CONTROL), 3)
        time.sleep(0.3)
    touch.close()
    time.sleep(3)
    print(f"the touch has left the X server: {not the_x_server_has_it()}; the app is {alive()}", flush=True)
    was_back = float("inf")
    if face.poll() is None:
        touch = panel()
        was_back = time.monotonic()
        time.sleep(2)
        tap(touch, *THE_MUTE_CONTROL, 4)
        print(f"the touch is back: {the_x_server_has_it()}; the app is {alive()}", flush=True)
        touch.close()
        time.sleep(2)
        print(f"and has left again; the app is {alive()}", flush=True)
    fell = face.poll() is not None
    if not fell:
        face.terminate()
    wrote = face.communicate(timeout=20)[0].splitlines()
    print("what the app wrote:\n" + "\n".join("    " + line for line in wrote[-60:]), flush=True)
    # The app says when each thing happened, by the clock nothing sets, which is this process's too: the
    # mute switched after the touch was back is the tap made then.
    switched = [float(line.split()[-1]) for line in wrote if line.startswith("[face] mute.toggled")]
    back = not fell and any(at > was_back for at in switched)
    print(f"a tap after the touch was back {'switched the mute' if back else 'did NOTHING'}", flush=True)
    return not fell and back


options = [word for word in sys.argv[2:] if word.startswith("--")]
only = [word for word in sys.argv[2:] if not word.startswith("--")]
went = [run(case, sys.argv[1], options) for case in CASES if not only or any(word in case for word in only)]
print(f"\n{sum(went)} of {len(went)}: the app went on, and a tap worked when the touch was back")
sys.exit(0 if all(went) else 1)
