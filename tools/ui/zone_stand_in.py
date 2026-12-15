"""Stands in for the part of the app that keeps the board's time zone, so that the screen's page for it
(aura/screen/ZonePage.qml) can be tried before that part is there: it answers on the bus what the page
asks, in the words the page was built to (aura/screen/face.py), and sets nothing on the machine it runs on.

    .venv-ui/bin/python tools/ui/zone_stand_in.py                      the face in a window, started: Settings, General, Time zone
    .venv-ui/bin/python tools/ui/zone_stand_in.py --setup              as a new device: the two names, then the time zone
    .venv-ui/bin/python tools/ui/zone_stand_in.py --refuses Asia/Tokyo that one is refused, with a sentence
    .venv-ui/bin/python tools/ui/zone_stand_in.py --slow 3             a zone is set three seconds after it is asked for
    .venv-ui/bin/python tools/ui/zone_stand_in.py --zone US/Central    the board is in a zone that is not among those listed

    the screen says   "zone.look"                 which zone is the board in, and which are there to choose from
                      "zone.set"     name         the board is to be in that zone ("Europe/Berlin")
    it is answered    "zone.zones"   zone, offset, zones    the zone in force and how many minutes it is from UTC
                                                  now (east of it: Chicago's are -360 in winter), and every zone
                                                  that can be chosen, each [its name, its minutes]
                      "zone.changed" zone, offset it is set, and the board is in it from now on
                      "zone.refused" name, why    it is not, and why, in a sentence

The zones are the ones this machine's own list of them has one line for each (zone.tab, which has every
country's: 418 on the Orin NX, 144 of them in the Americas), and UTC. What `timedatectl list-timezones`
gives has 598, among them the names of before ("US/Central", "America/Buenos_Aires" beside
"America/Argentina/Buenos_Aires") and "Etc/GMT+6", which is six hours behind; the page lists only what
belongs to a region and UTC, whatever it is given, but cannot tell two names of one place apart.

Each answer comes from a thread of its own, as the app's will: whatever hears the screen is run on Qt's
thread and has to be done at once. In the window the zone that is "set" is set for this process alone
(the TZ of its environment), so the clock on the face goes to it as it will on the board, where the
screen has the process read the board's zone again when it hears "zone.changed". With --setup the try ends
at the Security page, which nothing here answers.
"""
import argparse
import os
import sys
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

try:
    import zoneinfo
except ImportError:                     # a Python before 3.9: UTC alone
    zoneinfo = None

AURA = Path(__file__).resolve().parents[2] / "aura"
UTC = "UTC"
REFUSED = "That time zone could not be set."

_zones: list = []


def minutes(name: str):
    """How many minutes that zone is from UTC at this moment, east of it; None for a name that is no zone here."""
    if name == UTC:
        return 0
    try:
        return int(datetime.now(timezone.utc).astimezone(zoneinfo.ZoneInfo(name)).utcoffset().total_seconds() // 60)
    except Exception:
        return None


def names() -> list:
    """The zones a person chooses from: the third column of zone.tab where this machine has that file,
    otherwise every zone it has."""
    if zoneinfo is None:
        return []
    for folder in zoneinfo.TZPATH:
        table = Path(folder) / "zone.tab"
        if table.is_file():
            return [line.split("\t")[2].strip() for line in table.read_text().splitlines()
                    if line.strip() and not line.startswith("#") and line.count("\t") >= 2]
    return list(zoneinfo.available_timezones())


def zones() -> list:
    """Each zone that can be chosen, [its name, its minutes from UTC now], in the order of their names.
    Worked out once: it reads four hundred files."""
    if not _zones:
        _zones.extend(sorted([name, minutes(name)] for name in {*names(), UTC} if minutes(name) is not None))
    return [list(zone) for zone in _zones]


def here() -> str:
    """The zone this machine is in, by the file its clock goes by; UTC if that cannot be told."""
    try:
        zone = os.path.realpath("/etc/localtime").partition("zoneinfo/")[2]
    except OSError:
        zone = ""
    return zone if zone and minutes(zone) is not None else UTC


class Zones:
    """On the bus in the app's place: says the zones when they are asked for, and of a zone that is asked
    for that it is set, or why not. `zone` is the one in force at first (this machine's, if none is given);
    `refuses` are the ones that are not set; `slow`, the seconds it takes over one; `for_this_process`, the
    zone that is set is this process's own from then on, and no other's."""

    def __init__(self, bus, zone: str = "", refuses=(), slow: float = 0.0, for_this_process: bool = False):
        self.bus, self.zone = bus, zone or here()
        self.refuses, self.slow, self.for_this_process = tuple(refuses), slow, for_this_process
        self.asked: list = []           # every zone that was asked for
        bus.on("zone.look", self._look)
        bus.on("zone.set", self._set)

    def close(self) -> None:
        self.bus.off("zone.look", self._look)
        self.bus.off("zone.set", self._set)

    def _look(self, **_) -> None:
        threading.Thread(target=self._say, name="zone-stand-in", daemon=True).start()

    def _say(self) -> None:
        self.bus.emit("zone.zones", zone=self.zone, offset=minutes(self.zone), zones=zones())

    def _set(self, name: str = "", **_) -> None:
        self.asked.append(name)
        threading.Thread(target=self._put, args=(name,), name="zone-stand-in", daemon=True).start()

    def _put(self, name: str) -> None:
        time.sleep(self.slow)
        if name in self.refuses or minutes(name) is None:
            self.bus.emit("zone.refused", name=name, why=REFUSED)
            return
        self.zone = name
        if self.for_this_process:
            os.environ["TZ"] = name     # read by the screen when it hears that the zone was changed
        self.bus.emit("zone.changed", zone=name, offset=minutes(name))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--setup", action="store_true", help="as a new device: the names, then the time zone")
    ap.add_argument("--zone", default="", help="the zone the board is in at first (this machine's, if not given)")
    ap.add_argument("--refuses", action="append", default=[], metavar="ZONE", help="a zone that is not set (may be given more than once)")
    ap.add_argument("--slow", type=float, default=0.3, metavar="SECONDS", help="how long a zone takes to be set")
    ap.add_argument("--side", type=int, default=720, help="the window's size")
    a = ap.parse_args()

    sys.path.insert(0, str(AURA))
    import core.config
    # The settings of this try, not the repo's: the screen keeps that it was set up, and how it was turned.
    core.config.SETTINGS_FILE = Path(tempfile.mkdtemp(prefix="ui_zone_")) / "app_settings.json"
    from PySide6.QtCore import QTimer
    from PySide6.QtGui import QGuiApplication
    from core.bus import bus
    from core.state import state
    from screen.screen import Screen

    app = QGuiApplication(sys.argv[:1])
    state.load()
    Zones(bus, zone=a.zone, refuses=a.refuses, slow=a.slow, for_this_process=True)
    for event in ("zone.look", "zone.set", "zone.zones", "zone.changed", "zone.refused"):
        bus.on(event, lambda event=event, **said: print(
            f"[bus] {event}" + "".join(f" {name}={value if name != 'zones' else f'({len(value)} zones)'}" for name, value in said.items()),
            flush=True))
    shown = Screen(side=a.side, setup=a.setup)
    # Started, and on a network by cable, so that the Wi-Fi page does not open by itself.
    QTimer.singleShot(1500, lambda: bus.emit("boot.complete"))
    QTimer.singleShot(1600, lambda: bus.emit("wifi.networks", networks=[], cable=True))
    code = app.exec()
    shown.close()
    return code


if __name__ == "__main__":
    sys.exit(main())
