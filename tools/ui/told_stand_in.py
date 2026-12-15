"""Stands in for the part of the app that says on the bus what she keeps of what the user told her of
himself (aura/llm/told.py keeps it), so that the screen's page for it (aura/screen/MemoryPage.qml) can be
tried before that part is there: it answers what the page asks, in the words the page was built to
(aura/screen/face.py), and keeps nothing but in its own memory. What it "keeps" is made up.

    .venv-ui/bin/python tools/ui/told_stand_in.py              the face in a window, started: Settings, Memory
    .venv-ui/bin/python tools/ui/told_stand_in.py --nothing    with nothing kept yet
    .venv-ui/bin/python tools/ui/told_stand_in.py --off        with the keeping switched off
    .venv-ui/bin/python tools/ui/told_stand_in.py --slow 3     it answers three seconds after it is asked
    .venv-ui/bin/python tools/ui/told_stand_in.py --deaf       it answers "told.look" and nothing else: what the
                                                               page says when a thing is not forgotten

    the screen says   "told.look"                 what is kept, and is the keeping on
                      "told.forget"   id          that thing is to be forgotten (the number it was listed with)
                      "told.forget_all"           everything is
                      "told.keep"     on=bool     she is to keep what she is told, or no longer
    it is answered    "told.listed"   on, sections    after each of the four: the setting, and every section,
                                                  each {key, name, things}, a thing {id, said, when, limit}: its
                                                  number, his own words as she heard them, the day
                                                  ("2026-12-15") and whether it is a thing he cannot have or
                                                  does not do

The sections are the store's own, in its order, those with nothing in them too; the page lists the ones
that have something. Each answer comes from a thread of its own, as the app's will: whatever hears the
screen is run on Qt's thread and has to be done at once. What is printed of the bus here has how many
things were said and never their words, as the app's log has it.
"""
import argparse
import sys
import tempfile
import threading
import time
from pathlib import Path

AURA = Path(__file__).resolve().parents[2] / "aura"
# The store's sections (llm/told.py, SECTIONS): each its key and its name.
SECTIONS = (("me", "About me"), ("people", "People and animals"), ("home", "Home and things"),
            ("work", "Work and routines"), ("health", "Health and food"), ("likes", "Likes and dislikes"),
            ("wishes", "What I asked of you"), ("other", "Other things"))
# Made up: nobody's. Each the section it is filed in, the words, the day and whether it is a limit.
MADE_UP = (
    ("me", "My name is Elena Marsh.", "2026-12-12", False),
    ("me", "I was born in Leeds.", "2026-12-12", False),
    ("me", "I live at 14 Alder Row.", "2026-12-13", False),
    ("people", "My sister is called Ruth, and she lives in Bristol.", "2026-12-12", False),
    ("people", "Our dog is called Biscuit.", "2026-12-13", False),
    ("people", "My plumber is called Dev Okafor.", "2026-12-14", False),
    ("people", "Jonah is my husband.", "2026-12-15", False),
    ("home", "The spare key is under the blue flowerpot by the back door.", "2026-12-14", False),
    ("health", "I am allergic to hazelnuts, and to anything that was made in a place where they are.", "2026-12-14", True),
    ("health", "I do not eat pork.", "2026-12-15", True),
    ("health", "I take my tablets at eight in the morning.", "2026-12-15", False),
    ("wishes", "Don't wake me before noon on a Sunday.", "2026-12-15", True),
)


class Told:
    """On the bus in the app's place: says what is kept when it is asked, and after each thing that is
    asked of it. `things` is what is kept at first (MADE_UP, if none is given), each (section, said, when,
    limit), numbered from 1 in that order; `on`, the setting; `slow`, the seconds it takes over an answer;
    `deaf`, it carries out and answers nothing but "told.look"."""

    def __init__(self, bus, things=None, on: bool = True, slow: float = 0.0, deaf: bool = False):
        self.bus, self.on, self.slow, self.deaf = bus, on, slow, deaf
        self.things = [{"id": number, "section": section, "said": said, "when": when, "limit": limit}
                       for number, (section, said, when, limit) in enumerate(MADE_UP if things is None else things, 1)]
        self.asked: list = []           # everything that was asked: each (the event, what was said with it)
        self._heard = {"told.look": self._look, "told.forget": self._forget, "told.forget_all": self._forget_all,
                       "told.keep": self._keep}
        for event, hears in self._heard.items():
            bus.on(event, hears)

    def close(self) -> None:
        for event, hears in self._heard.items():
            self.bus.off(event, hears)

    def listed(self) -> dict:
        """What "told.listed" says."""
        return {"on": self.on, "sections": [
            {"key": key, "name": name, "things": [{"id": thing["id"], "said": thing["said"], "when": thing["when"],
                                                   "limit": thing["limit"]} for thing in self.things if thing["section"] == key]}
            for key, name in SECTIONS]}

    def _answer(self, does=None) -> None:
        def run():
            time.sleep(self.slow)
            if does:
                does()
            self.bus.emit("told.listed", **self.listed())
        threading.Thread(target=run, name="told-stand-in", daemon=True).start()

    def _look(self, **_) -> None:
        self.asked.append(("told.look", {}))
        self._answer()

    def _forget(self, id: int = 0, **_) -> None:        # noqa: A002 (the word the bus has for it)
        self.asked.append(("told.forget", {"id": id}))
        if not self.deaf:
            self._answer(lambda: self.things.__setitem__(slice(None), [thing for thing in self.things if thing["id"] != id]))

    def _forget_all(self, **_) -> None:
        self.asked.append(("told.forget_all", {}))
        if not self.deaf:
            self._answer(self.things.clear)

    def _keep(self, on: bool = True, **_) -> None:
        self.asked.append(("told.keep", {"on": on}))
        if not self.deaf:
            self._answer(lambda: setattr(self, "on", bool(on)))


def counted(event: str, said: dict) -> str:
    """A line for what was said on the bus: how many things, and never their words."""
    if event == "told.listed":
        things = sum(len(section["things"]) for section in said.get("sections", ()))
        return f"[bus] {event} on={said.get('on')} ({things} things in {sum(bool(s['things']) for s in said.get('sections', ()))} sections)"
    return f"[bus] {event}" + "".join(f" {name}={value}" for name, value in said.items())


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--nothing", action="store_true", help="nothing is kept yet")
    ap.add_argument("--off", action="store_true", help="the keeping is switched off")
    ap.add_argument("--slow", type=float, default=0.3, metavar="SECONDS", help="how long an answer takes")
    ap.add_argument("--deaf", action="store_true", help="nothing is answered but what is kept")
    ap.add_argument("--side", type=int, default=720, help="the window's size")
    a = ap.parse_args()

    sys.path.insert(0, str(AURA))
    import core.config
    # The settings of this try, not the repo's: the screen keeps that it was set up, and how it was turned.
    core.config.SETTINGS_FILE = Path(tempfile.mkdtemp(prefix="ui_told_")) / "app_settings.json"
    from PySide6.QtCore import QTimer
    from PySide6.QtGui import QGuiApplication
    from core.bus import bus
    from core.state import state
    from screen.screen import Screen

    app = QGuiApplication(sys.argv[:1])
    state.load()
    Told(bus, things=() if a.nothing else None, on=not a.off, slow=a.slow, deaf=a.deaf)
    for event in ("told.look", "told.forget", "told.forget_all", "told.keep", "told.listed"):
        bus.on(event, lambda event=event, **said: print(counted(event, said), flush=True))
    shown = Screen(side=a.side, setup=False)
    # Started, and on a network by cable, so that the Wi-Fi page does not open by itself.
    QTimer.singleShot(1500, lambda: bus.emit("boot.complete"))
    QTimer.singleShot(1600, lambda: bus.emit("wifi.networks", networks=[], cable=True))
    code = app.exec()
    shown.close()
    return code


if __name__ == "__main__":
    sys.exit(main())
