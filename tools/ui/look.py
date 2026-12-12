"""Draw one of the app's screens (aura/screen/) with the GPU, without the app: save a picture of
it, or show it full screen and say how fast it was drawn.

    look.py SCENE.qml --picture OUT.png [--at SECONDS]   one frame; no window appears
    look.py SCENE.qml --run SECONDS [--picture OUT.png]  full screen for that long, then the numbers
    look.py SCENE.qml --run SECONDS --still              the same with the scene's own movement stopped
    look.py SCENE.qml --picture OUT.png --set mode=listening    with a property of the scene set (a list as JSON)

Run it with the environment tools/ui/setup.sh makes:

    .venv-ui/bin/python tools/ui/look.py aura/screen/Face.qml --picture scratch/ui/face.png
    ops/run_remote.sh '.venv-ui/bin/python tools/ui/look.py aura/screen/Face.qml --run 20'   # on the board's screen

A scene is an Item of 1080 by 1080 with two properties this tool sets: `t`, the seconds its
movement has run, and `moving`. It may import LiquidGlass and AuraKit, the two folders in
aura/screen/.

Both ways it exits 1 if the scene was not drawn whole:

- Qt warned about the scene (an icon or a font that is not there, a property that does not exist);
- a piece of glass was not drawn: the picture must come from the GPU (Qt's software renderer
  leaves glass out without a word), no shader may have failed to compile, and hiding the glass
  must change the pixels where it was. That last check cannot tell the glass from what stands on
  it, so it shows the glass is there, not that it is right;
- a piece of glass bends another part of the backdrop than the one under it.

On the board the NVIDIA driver waits for the screen's next refresh in a busy loop unless told
otherwise: a trial face took a whole processor core that way and a fifth of one with
__GL_YIELD=USLEEP, at the same 60 frames a second. This tool sets it, and so does the app's
screen (aura/screen/screen.py).
"""
import argparse
import json
import os
import resource
import sys
import threading
import time
import traceback
from pathlib import Path

SCREEN = Path(__file__).resolve().parents[2] / "aura" / "screen"     # the app's screens, and the kit they are made of


def use_the_boards_screen() -> None:
    """Over SSH there is no DISPLAY; the board has one screen, and the login session holds its key."""
    if not sys.platform.startswith("linux"):
        return
    os.environ.setdefault("__GL_YIELD", "USLEEP")
    if "DISPLAY" not in os.environ:
        os.environ["DISPLAY"] = ":0"
        key = Path(f"/run/user/{os.getuid()}/gdm/Xauthority")
        if key.exists():
            os.environ.setdefault("XAUTHORITY", str(key))


def as_the_scene_has_it(has, value: str):
    """What --set gives a property that holds `has` now: a number for a number, true or false for a
    switch, and for a list (it is written as JSON: --set 'networks=[{"name": "Alder Home"}]') a list."""
    if isinstance(has, bool):
        return value == "true"
    if isinstance(has, (int, float, str)):
        return type(has)(value)
    return json.loads(value)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("scene")
    ap.add_argument("--picture", help="save what was drawn (.png or .jpg)")
    ap.add_argument("--at", type=float, default=7.0, help="the scene's time in the picture, seconds")
    ap.add_argument("--run", type=float, help="show it full screen for this many seconds and measure")
    ap.add_argument("--still", action="store_true", help="with --run: stop the scene's movement")
    ap.add_argument("--set", action="append", default=[], metavar="NAME=VALUE",
                    help="a property of the scene, e.g. --set mode=listening (may be given more than once)")
    a = ap.parse_args()
    if a.run is None and not a.picture:
        ap.error("give --picture, --run, or both")
    use_the_boards_screen()
    sys.stdout.reconfigure(line_buffering=True)

    from PySide6.QtCore import QObject, QPointF, QTimer, QUrl, Qt
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtQuick import QQuickView, QSGRendererInterface

    app = QGuiApplication(sys.argv[:1])
    view = QQuickView()
    view.engine().addImportPath(str(SCREEN))
    view.setColor("black")
    warnings = []
    view.engine().warnings.connect(lambda errors: warnings.extend(e.toString() for e in errors))
    view.setSource(QUrl.fromLocalFile(str(Path(a.scene).resolve())))
    if view.status() != QQuickView.Ready:
        for error in view.errors():
            print(error.toString(), file=sys.stderr)
        return 1
    root = view.rootObject()
    if a.run is None:
        # A picture is of the scene at rest in the state asked for. Stopped before the state is set, a scene
        # goes to it at once instead of easing into it, so the picture does not depend on when it is taken.
        root.setProperty("moving", False)
        root.setProperty("t", a.at)
    for setting in a.set:
        name, _, value = setting.partition("=")
        if root.property(name) is None:
            print(f"look: the scene has no property {name!r}", file=sys.stderr)
            return 1
        try:
            root.setProperty(name, as_the_scene_has_it(root.property(name), value))
        except ValueError:
            print(f"look: {name} cannot be {value!r} in this scene (a number is a number, a list is JSON)", file=sys.stderr)
            return 1

    def mean_difference(a_image, b_image, x, y, w, h) -> float:
        total, n = 0, 0
        for j in range(max(y, 0), min(y + h, a_image.height()), 3):
            for i in range(max(x, 0), min(x + w, a_image.width()), 3):
                p, q = a_image.pixelColor(i, j), b_image.pixelColor(i, j)
                total += abs(p.red() - q.red()) + abs(p.green() - q.green()) + abs(p.blue() - q.blue())
                n += 3
        return total / n if n else 0.0

    def grab():
        """The scene as it is drawn now, as a picture of the scene's own size whatever the screen's scale is."""
        image = view.grabWindow()
        w, h = int(root.property("width")), int(root.property("height"))
        if (image.width(), image.height()) == (w, h):
            return image
        # A screen that draws two pixels for one (a Mac's own display) gives a picture of twice the size. Of a
        # window that is shown, the scene fills it. Of one that is not, this Qt (6.8) draws the scene at its
        # own size in the top left corner, and round it only what a glow spills over the scene's edge.
        if not view.isVisible():
            return image.copy(0, 0, w, h)
        return image.scaled(w, h, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)

    def bends_elsewhere(g):
        """How far the part of the backdrop a piece of glass bends is from the part under it, (right, down),
        or None when it is that part. The glass works out which part when it is made and when it is moved
        itself; moved with something it is in (a Column that grows as a row in it appears), it is not told,
        and goes on bending what was under it before."""
        backdrop = g.property("backdrop")
        if backdrop is None:
            return None
        # (What stands on the glass may draw through a texture of its own, an icon's say: the one that
        # takes the backdrop is the glass's.)
        taken = next((c.property("sourceRect") for c in g.findChildren(QObject)
                      if c.property("sourceRect") is not None and c.property("sourceItem") == backdrop), None)
        if taken is None:
            return None
        pad = g.property("padUnits") or 0
        under = g.mapToItem(backdrop, QPointF(-pad, -pad))
        off = taken.x() - under.x(), taken.y() - under.y()
        return off if max(abs(off[0]), abs(off[1])) > 1 else None

    def the_glass_was_drawn() -> "tuple[bool, object]":
        """Grab the scene with its glass and without, and compare. Returns (drawn whole, the picture with)."""
        ok = True
        api = view.rendererInterface().graphicsApi()
        if api == QSGRendererInterface.GraphicsApi.Software:
            print("NOT DRAWN: Qt is drawing in software here, which leaves glass out")
            ok = False
        root.setProperty("moving", False)
        # Looked for now and not when the scene was loaded: a scene may have changed what it shows since.
        glass = [o for o in root.findChildren(QObject) if o.property("shaderStatus") is not None]
        shown = [g for g in glass if g.property("visible") and g.property("opacity") > 0.5]
        with_glass = grab()
        scale = with_glass.width() / max(root.property("width"), 1)
        # Where each is in the scene, and what it bends, noted before any is hidden: hiding one inside a Row
        # moves the others, and a piece that is moved itself looks again at what is under it.
        areas, offs = [], []
        for g in shown:
            corner = g.mapToItem(root, QPointF(0, 0))
            areas.append([int(v * scale) for v in (corner.x(), corner.y(), g.property("width"), g.property("height"))])
            offs.append(bends_elsewhere(g))
        for g in shown:
            g.setProperty("visible", False)
        without = grab()
        for g in shown:
            g.setProperty("visible", True)
        for g, area, off in zip(shown, areas, offs):
            name = g.objectName() or "glass"
            if g.property("shaderStatus") == 2:
                print(f"NOT DRAWN: {name}: its shader did not compile: {g.property('shaderLog')}")
                ok = False
                continue
            differs = mean_difference(with_glass, without, *area)
            if os.environ.get("LOOK_SAYS_MORE"):
                words = g.property("shown")              # a SpeechBubble's: its words as it shows them
                print(f"   {name}: at {area}, differs by {differs:.1f} levels" + (f", shows {words!r}" if words is not None else ""))
            if differs < 3:
                print(f"NOT DRAWN: {name}: the pixels under it are the same with it and without")
                ok = False
            if off:
                print(f"NOT RIGHT: {name}: it bends the backdrop {off[0]:.0f} to the right and {off[1]:.0f} down "
                      "of where it is (it was moved, and not told)")
                ok = False
        if ok:
            print(f"{len(shown)} piece(s) of glass drawn with {api.name}")
        for warning in warnings:
            print(f"NOT RIGHT: {warning}")
        return ok and not warnings, with_glass

    def save(image) -> bool:
        if not a.picture:
            return True
        Path(a.picture).parent.mkdir(parents=True, exist_ok=True)
        saved = image.save(a.picture)
        print(f"saved {a.picture} ({image.width()} x {image.height()})" if saved else f"could not save {a.picture}")
        return saved

    def check():
        # Qt goes on after an error in something it called, so the error has to end the program here.
        try:
            ok, image = the_glass_was_drawn()
            app.exit(0 if save(image) and ok else 1)
        except Exception:
            traceback.print_exc()
            app.exit(1)

    def gave_up():
        print("look: the scene did not finish; given up", flush=True)
        os._exit(2)

    watchdog = threading.Timer((a.run or 0) + 40, gave_up)
    watchdog.daemon = True
    watchdog.start()

    if a.run is None:
        root.setProperty("moving", False)
        root.setProperty("t", a.at)
        QTimer.singleShot(300, check)
        return app.exec()

    # Counted on the thread that draws, as each frame goes to the screen.
    stamps = []

    def frame_shown():
        stamps.append(time.monotonic())

    view.frameSwapped.connect(frame_shown, Qt.DirectConnection)
    if a.still:
        root.setProperty("moving", False)
    view.setFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
    view.showFullScreen()
    began = []

    def begin():
        began.append((time.monotonic(), resource.getrusage(resource.RUSAGE_SELF)))

    def end():
        (t0, r0), t1, r1 = began[0], time.monotonic(), resource.getrusage(resource.RUSAGE_SELF)
        took = t1 - t0
        frames = [s for s in stamps if t0 <= s <= t1]
        gaps = sorted(b - a_ for a_, b in zip(frames, frames[1:]))
        print(f"window {view.width()} x {view.height()}; {len(frames)} frames in {took:.1f} s: {len(frames) / took:.1f} a second")
        if gaps:
            print(f"between two frames: {1000 * gaps[len(gaps) // 2]:.1f} ms in the middle, "
                  f"under {1000 * gaps[int(len(gaps) * 0.99)]:.1f} ms for 99 of 100, {1000 * gaps[-1]:.1f} ms at the longest")
        each = [0] * (int(took) + 1)
        for s in frames:
            each[int(s - t0)] += 1
        print("frames in each second:", " ".join(str(n) for n in each[:int(took)]))
        cpu = (r1.ru_utime + r1.ru_stime) - (r0.ru_utime + r0.ru_stime)
        print(f"processor: {100 * cpu / took:.0f} % of one core")
        most = r1.ru_maxrss / (1 << 20 if sys.platform == "darwin" else 1 << 10)     # bytes on a Mac, kilobytes on Linux
        print(f"memory: {most:.0f} MB at the most")
        # Stop counting, and let a count that is under way finish, before the pictures are taken:
        # taking one waits for the drawing thread, which would be waiting for this one to let it count.
        view.frameSwapped.disconnect(frame_shown)
        QTimer.singleShot(300, check)

    QTimer.singleShot(2000, begin)                       # the first frames compile the shaders
    QTimer.singleShot(int(2000 + a.run * 1000), end)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
