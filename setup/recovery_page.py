"""The restore page: shown when the app cannot be started, or when restore was asked for.

It does not import the tree. The look is the face's: RestorePage.qml and the
kit beside it, copied outside the tree with this file. A tap on Restore
fetches the latest signed pack and puts it in place; the app's unit is then
started again from that tree.
"""

from __future__ import annotations

import json
import os
import sys
import threading
from pathlib import Path

# The Jetson's OpenGL driver waits for the display in a busy loop unless it is
# told to sleep. Before Qt is loaded, as the app's screen does.
if sys.platform == "linux":
    os.environ["__GL_YIELD"] = "USLEEP"

from PySide6.QtCore import QObject, QUrl, Qt, QTimer, Signal, Slot
from PySide6.QtGui import QColor, QGuiApplication
from PySide6.QtQuick import QQuickView

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import recovery  # noqa: E402

SCREEN = HERE / "screen"


class Told(QObject):
    line = Signal(str)
    ready = Signal(bool)
    done = Signal(str)
    failed = Signal(str)


def face_turned(root: Path) -> float:
    try:
        said = json.loads((root / "data" / "app_settings.json").read_text())
        return float(said.get("face_turned") or 0) % 360
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return 0.0


class Page(QObject):
    def __init__(self, root: Path, view: QQuickView):
        super().__init__()
        self.root = root
        self.view = view
        self.face = view.rootObject()
        self.told = Told()
        self.told.line.connect(self._status)
        self.told.ready.connect(self._ready)
        self.told.done.connect(self._done)
        self.told.failed.connect(self._failed)
        self.face.restoreTapped.connect(self._restore)
        QTimer.singleShot(400, self._look)

    @Slot(str)
    def _status(self, line: str) -> None:
        self.face.setProperty("status", line)

    @Slot(bool)
    def _ready(self, ready: bool) -> None:
        self.face.setProperty("ready", ready)

    def _look(self) -> None:
        self._status("Looking for the signed update")
        threading.Thread(target=self._look_run, daemon=True, name="recovery-look").start()

    def _look_run(self) -> None:
        try:
            offer = recovery.look(self.root)
            self.told.line.emit(f"Signed update {offer.commit[:8]} is ready. Tap Restore")
            self.told.ready.emit(True)
        except (recovery.Unreachable, recovery.Refused) as why:
            self.told.line.emit(str(why).rstrip("."))
            self.told.ready.emit(True)

    def _restore(self) -> None:
        self._ready(False)
        self._status("Looking for the signed update")
        threading.Thread(target=self._run, daemon=True, name="recovery-restore").start()

    def _run(self) -> None:
        try:
            offer = recovery.restore(self.root, told=self.told.line.emit)
            self.told.done.emit(offer.commit[:8])
        except Exception as why:
            self.told.failed.emit(str(why) or type(why).__name__)

    @Slot(str)
    def _done(self, commit: str) -> None:
        self._status(f"Restored {commit}. Starting again")
        cache = Path.home() / ".cache" / "aura"
        for name in ("recovery", "recovery_starts"):
            try:
                (cache / name).unlink()
            except OSError:
                pass
        QTimer.singleShot(1500, QGuiApplication.instance().quit)

    @Slot(str)
    def _failed(self, why: str) -> None:
        self._status(why.rstrip("."))
        self._ready(True)


def main() -> int:
    root = Path(sys.argv[1] if len(sys.argv) > 1 else str(Path.home() / "LedgerAI"))
    app = QGuiApplication(sys.argv)
    view = QQuickView()
    view.engine().addImportPath(str(SCREEN))
    view.setColor(QColor("black"))
    view.setInitialProperties({"turned": face_turned(root)})
    view.setSource(QUrl.fromLocalFile(str(SCREEN / "RestorePage.qml")))
    if view.status() != QQuickView.Status.Ready:
        for error in view.errors():
            print(error.toString(), file=sys.stderr)
        return 1
    view.setCursor(Qt.CursorShape.BlankCursor)
    page = Page(root, view)
    view.showFullScreen()
    code = app.exec()
    del page
    return code


if __name__ == "__main__":
    raise SystemExit(main())
