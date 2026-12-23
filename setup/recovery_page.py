"""The restore page: shown when the app cannot be started, or when restore was asked for.

It does not import the tree. A tap on Restore fetches the latest signed pack
and puts it in place; the app's unit is then started again from that tree.
"""

from __future__ import annotations

import os
import sys
import threading
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, Signal, QObject
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QVBoxLayout, QWidget

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import recovery  # noqa: E402


class Told(QObject):
    line = Signal(str)
    done = Signal(str)
    failed = Signal(str)


class Page(QWidget):
    def __init__(self, root: Path):
        super().__init__()
        self.root = root
        self.setWindowTitle("Restore")
        self.setStyleSheet("background: #08070A; color: #ECE6DE;")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(80, 120, 80, 120)
        layout.setSpacing(28)
        title = QLabel("Restore")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title.setFont(QFont("Sans Serif", 36))
        title.setStyleSheet("color: #F2A25C;")
        self.status = QLabel("This puck can install the latest signed update.")
        self.status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status.setWordWrap(True)
        self.status.setFont(QFont("Sans Serif", 20))
        self.button = QPushButton("Restore")
        self.button.setMinimumHeight(88)
        self.button.setFont(QFont("Sans Serif", 24))
        self.button.setStyleSheet(
            "QPushButton { background: #F2A25C; color: #08070A; border: none; border-radius: 16px; }"
            "QPushButton:disabled { background: #6E675D; color: #ECE6DE; }")
        self.button.clicked.connect(self._restore)
        layout.addStretch()
        layout.addWidget(title)
        layout.addWidget(self.status)
        layout.addWidget(self.button)
        layout.addStretch()
        self.told = Told()
        self.told.line.connect(self.status.setText)
        self.told.done.connect(self._done)
        self.told.failed.connect(self._failed)
        QTimer.singleShot(400, self._look)

    def _look(self) -> None:
        self.status.setText("Looking for the signed update")
        threading.Thread(target=self._look_run, daemon=True, name="recovery-look").start()

    def _look_run(self) -> None:
        try:
            offer = recovery.look(self.root)
            self.told.line.emit(f"Signed update {offer.commit[:8]} is ready. Tap Restore.")
        except (recovery.Unreachable, recovery.Refused) as why:
            self.told.line.emit(str(why))

    def _restore(self) -> None:
        self.button.setEnabled(False)
        self.status.setText("Looking for the signed update")
        threading.Thread(target=self._run, daemon=True, name="recovery-restore").start()

    def _run(self) -> None:
        try:
            offer = recovery.restore(self.root, told=self.told.line.emit)
            self.told.done.emit(offer.commit[:8])
        except Exception as why:
            self.told.failed.emit(str(why) or type(why).__name__)

    def _done(self, commit: str) -> None:
        self.status.setText(f"Restored {commit}. Starting again.")
        cache = Path(os.environ.get("AURA_RECOVERY_CACHE", str(Path.home() / ".cache" / "aura")))
        for name in ("recovery", "recovery_starts"):
            try:
                (cache / name).unlink()
            except OSError:
                pass
        QTimer.singleShot(1500, QApplication.instance().quit)

    def _failed(self, why: str) -> None:
        self.status.setText(why)
        self.button.setEnabled(True)


def main() -> int:
    root = Path(sys.argv[1] if len(sys.argv) > 1 else os.environ.get("AURA_REPO_DIR", str(Path.home() / "LedgerAI")))
    app = QApplication(sys.argv)
    page = Page(root)
    page.showFullScreen()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
