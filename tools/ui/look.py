"""Draw one of the app's screens (aura/screen/) with the GPU, without the app: save a picture of
it, or show it full screen and say how fast it was drawn.

    look.py SCENE.qml --picture OUT.png [--at SECONDS]   one frame; no window appears
    look.py SCENE.qml --run SECONDS [--picture OUT.png]  full screen for that long, then the numbers
    look.py SCENE.qml --run SECONDS --still              the same with the scene's own movement stopped
    look.py SCENE.qml --picture OUT.png --set mode=listening    with a property of the scene set (a list as JSON)
    look.py SCENE.qml --picture OUT.png --within 448     and nothing written or of glass further than that from its middle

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
- a piece of glass bends another part of the backdrop than the one under it;
- with --within, something written or a piece of glass reaches further from the middle of the scene than
  that. The face is round with a ring of light at its edge (448 is the ring's inner edge at its thickest):
  on the panel a title that was wider than the circle is where it stood lay across the ring.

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
    ap.add_argument("--within", type=float, metavar="RADIUS",
                    help="fail if anything written, or a piece of glass, reaches further than this from the scene's middle")
    ap.add_argument("--shown", action="store_true",
                    help="show the window for the picture: a sign-in page's browser draws only in a window that is shown")
    ap.add_argument("--wait", type=float, default=0.3, metavar="SECONDS",
                    help="how long after the state is set the picture is taken (a sign-in page's browser loads its page)")
    ap.add_argument("--set", action="append", default=[], metavar="NAME=VALUE",
                    help="a property of the scene, e.g. --set mode=listening (may be given more than once)")
    a = ap.parse_args()
    if a.run is None and not a.picture:
        ap.error("give --picture, --run, or both")
    use_the_boards_screen()
    sys.stdout.reconfigure(line_buffering=True)

    from PySide6.QtCore import QObject, QPointF, QTimer, QUrl, Qt
    from PySide6.QtGui import QFontMetricsF, QGuiApplication
    from PySide6.QtQml import QQmlExpression, qmlContext
    from PySide6.QtQuick import QQuickItem, QQuickView, QSGRendererInterface
    try:                                    # the sign-in page's browser, as the app sets it up (screen/screen.py)
        from PySide6.QtWebEngineQuick import QtWebEngineQuick
        os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-gpu")
        QtWebEngineQuick.initialize()
    except ImportError:
        pass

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

    def mean_difference(a_image, b_image, places) -> float:
        total, n = 0, 0
        for i, j in places:
            p, q = a_image.pixelColor(i, j), b_image.pixelColor(i, j)
            total += abs(p.red() - q.red()) + abs(p.green() - q.green()) + abs(p.blue() - q.blue())
            n += 3
        return total / n if n else 0.0

    def under(item, scale, wide, high) -> "list[tuple[int, int]]":
        """The places of a picture of the scene that an item covers, every third each way: worked out in
        the item's own measure, so they are the ones under it however it, or what it stands in, is turned."""
        to_the_scene = item.itemTransform(root)
        to_the_scene = to_the_scene[0] if isinstance(to_the_scene, tuple) else to_the_scene
        places = []
        for j in range(0, int(item.height() * scale), 3):
            for i in range(0, int(item.width() * scale), 3):
                at = to_the_scene.map(QPointF(i / scale, j / scale)) * scale
                if 0 <= at.x() < wide and 0 <= at.y() < high:
                    places.append((int(at.x()), int(at.y())))
        return places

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

    def seen(item) -> bool:
        """It is drawn: it and everything it stands in are visible and not faded out."""
        if not item.isVisible():
            return False
        while item is not None:
            if item.opacity() < 0.02:
                return False
            item = item.parentItem()
        return True

    def everything() -> "list[QQuickItem]":
        """Every item of the scene. (The rows of a list are not the scene's children but are drawn in it, so
        they are found by going through what is drawn as well.)"""
        found, ids = [], set()
        def add(item):
            if id(item) not in ids:
                ids.add(id(item)); found.append(item)
        for item in root.findChildren(QQuickItem):
            add(item)
        stack = [root]
        while stack:
            item = stack.pop()
            for child in item.childItems():
                add(child); stack.append(child)
        return found

    def in_sight(item) -> "tuple[float, float, float, float] | None":
        """The part of an item that whatever clips it lets be seen, in the item's own terms (left, top, right,
        bottom), or None when none of it is. (What clips stands square to what it clips: a list and its rows.)"""
        left, top, right, bottom = 0.0, 0.0, item.width(), item.height()
        clipped = item.parentItem()
        while clipped is not None:
            if clipped.clip():
                there = item.mapFromItem(clipped, QPointF(0, 0))
                left, top = max(left, there.x()), max(top, there.y())
                right, bottom = min(right, there.x() + clipped.width()), min(bottom, there.y() + clipped.height())
            clipped = clipped.parentItem()
        return (left, top, right, bottom) if right > left and bottom > top else None

    def well_in_sight(item) -> bool:
        """Enough of it is seen to tell it was drawn: a sliver at the edge of a list is not."""
        sight = in_sight(item)
        return sight is not None and min(sight[2] - sight[0], sight[3] - sight[1]) >= 24

    def glass_reach(item) -> "float | None":
        """How far from the middle the part of a piece of glass that is seen reaches: a corner of it that is cut
        off by what clips it is square there."""
        sight = in_sight(item)
        if sight is None:
            return None
        left, top, right, bottom = sight
        whole = (left, top, right, bottom) == (0.0, 0.0, item.width(), item.height())
        if whole:
            return reach(item, 0, 0, item.width(), item.height(), item.property("radius") or 0)
        middle = QPointF(root.property("width") / 2, root.property("height") / 2)
        rounding = min(item.property("radius") or 0, (right - left) / 2, (bottom - top) / 2)
        furthest = 0.0
        for x, y, dx, dy in ((left, top, 1, 1), (right, top, -1, 1), (left, bottom, 1, -1), (right, bottom, -1, -1)):
            cut = not (x in (0.0, item.width()) and y in (0.0, item.height()))
            r = 0.0 if cut else rounding
            at = item.mapToItem(root, QPointF(x + dx * r, y + dy * r)) - middle
            furthest = max(furthest, (at.x() ** 2 + at.y() ** 2) ** 0.5 + r)
        return furthest

    def reach(item, x, y, w, h, rounding=0.0) -> float:
        """How far from the middle of the scene the part of an item from (x, y) that is w by h reaches,
        with corners rounded so."""
        middle = QPointF(root.property("width") / 2, root.property("height") / 2)
        rounding = min(rounding, w / 2, h / 2)
        furthest = 0.0
        for cx, cy in ((x + rounding, y + rounding), (x + w - rounding, y + rounding),
                       (x + rounding, y + h - rounding), (x + w - rounding, y + h - rounding)):
            at = item.mapToItem(root, QPointF(cx, cy)) - middle
            furthest = max(furthest, (at.x() ** 2 + at.y() ** 2) ** 0.5 + rounding)
        return furthest

    def what_reaches_where() -> "list[tuple[str, float]]":
        """Everything written that is drawn, and every piece of glass, with how far from the middle it reaches.
        Of one line it is from the top of its ink to the bottom; of several, the lines as they are set, which
        is a little more."""
        found = []
        for item in everything():
            if not seen(item):
                continue
            text, wide, high = item.property("text"), item.property("contentWidth"), item.property("contentHeight")
            if isinstance(text, str) and text.strip() and wide is not None and high is not None and item.property("font") is not None:
                wide = min(wide, item.width()) if item.width() > 0 else wide          # cut short, it ends where the item does
                room = item.width() - wide
                # (PySide has no way to hand over the alignment itself; QML says it as a number.)
                aligned = QQmlExpression(qmlContext(item), item, "effectiveHorizontalAlignment + 0").evaluate()[0]
                x = room / 2 if aligned == int(Qt.AlignHCenter) else room if aligned == int(Qt.AlignRight) else 0
                top = 0.0
                if item.property("lineCount") == 1 and item.property("baselineOffset") is not None:
                    ink = QFontMetricsF(item.property("font")).tightBoundingRect(text)
                    top = max(0.0, item.property("baselineOffset") + ink.top())
                    high = min(high, item.property("baselineOffset") + ink.bottom()) - top
                # What a list has scrolled out of sight is not drawn: only what is inside whatever clips it.
                sight = in_sight(item) or (0.0, 0.0, 0.0, 0.0)
                left, right = max(x, sight[0]), min(x + wide, sight[2])
                upper, lower = max(top, sight[1]), min(top + high, sight[3])
                if right > left and lower > upper:
                    found.append((f"{text.splitlines()[0][:40]!r}", reach(item, left, upper, right - left, lower - upper)))
            elif item.property("shaderStatus") is not None and (far := glass_reach(item)) is not None:
                found.append((f"the glass {item.objectName() or '?'}", far))
        return found

    def the_glass_was_drawn() -> "tuple[bool, object]":
        """Grab the scene with its glass and without, and compare. Returns (drawn whole, the picture with)."""
        ok = True
        api = view.rendererInterface().graphicsApi()
        if api == QSGRendererInterface.GraphicsApi.Software:
            print("NOT DRAWN: Qt is drawing in software here, which leaves glass out")
            ok = False
        root.setProperty("moving", False)
        # Looked for now and not when the scene was loaded: a scene may have changed what it shows since.
        glass = [o for o in everything() if o.property("shaderStatus") is not None]
        shown = [g for g in glass if g.property("visible") and g.property("opacity") > 0.5 and well_in_sight(g)]
        with_glass = grab()
        scale = with_glass.width() / max(root.property("width"), 1)
        reaches = what_reaches_where()          # as it is drawn, before any glass is hidden (which moves what is in a Row)
        # Where each is in the scene, and what it bends, noted before any is hidden: hiding one inside a Row
        # moves the others, and a piece that is moved itself looks again at what is under it.
        areas, covered, offs = [], [], []
        for g in shown:
            corner = g.mapToItem(root, QPointF(0, 0))
            areas.append([int(v * scale) for v in (corner.x(), corner.y(), g.property("width"), g.property("height"))])
            covered.append(under(g, scale, with_glass.width(), with_glass.height()))
            offs.append(bends_elsewhere(g))
        for g in shown:
            g.setProperty("visible", False)
        without = grab()
        for g in shown:
            g.setProperty("visible", True)
        for g, area, places, off in zip(shown, areas, covered, offs):
            name = g.objectName() or "glass"
            if g.property("shaderStatus") == 2:
                print(f"NOT DRAWN: {name}: its shader did not compile: {g.property('shaderLog')}")
                ok = False
                continue
            differs = mean_difference(with_glass, without, places)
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
        if a.within is not None or os.environ.get("LOOK_SAYS_MORE"):
            if reaches:
                name, most = max(reaches, key=lambda found: found[1])
                print(f"furthest from the middle: {name}, {most:.0f}")
            for name, far in reaches:
                if a.within is not None and far > a.within:
                    print(f"NOT RIGHT: {name} reaches {far:.0f} from the middle, and {a.within:.0f} is the most")
                    ok = False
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
        if a.shown:                         # frameless, so a screen smaller than the scene does not cut the window
            view.setFlags(Qt.FramelessWindowHint)
            view.setGeometry(0, 0, int(root.property("width")), int(root.property("height")))
            view.show()
        QTimer.singleShot(round(a.wait * 1000), check)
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
