"""
device.zone -- The board's time zone, for the screen's Time zone page.

She tells the time by the board's zone, and the night an update is put in
by is that zone's. A puck is flashed somewhere and sent somewhere else, so
its user chooses the zone: in the setup, and later in Settings, General
(aura/screen/ZonePage.qml). The page changes nothing itself. It asks on the
bus and this answers, in the words the page was built to:

    the screen says   "zone.look"                 which zone is the board in, and which are there
                      "zone.set"     name         the board is to be in that zone ("Europe/Berlin")
    this answers      "zone.zones"   zone, offset, zones
                                                  the zone in force ("" when it cannot be told) and how many
                                                  minutes it is from UTC now, east of it (Chicago's are -360
                                                  in winter); and every zone that can be chosen, each
                                                  [its name, its minutes]
                      "zone.changed" zone, offset the board is in that zone from now on
                      "zone.refused" name, why    it is not, and why, in a sentence for the page

Which zones: the ones the board's own table has a line for (the third
column of /usr/share/zoneinfo/zone.tab: one for each zone of each country,
418 on the Orin NX), and UTC. `timedatectl list-timezones` has 598, with
the names of before ("US/Central") and "Etc/GMT+6" among them. A zone that
is not one of those is not set, whatever asks for it.

How far each is from UTC is worked out anew at every look, with Python's
zoneinfo, since it changes on the nights the clocks do.

What sets it is `timedatectl set-timezone`, as the app's account. The app
runs as a systemd unit, which polkit does not take for somebody sitting at
the board, so systemd's timedated refuses it unless a rule says otherwise:
setup/install_board.sh writes that rule (the stage "system"), and `--check`
says MISSING on a board without it. There the page says "This Aura is not
allowed to set its time zone", and the zone stays.

That it is set is read back from the board (/etc/localtime, which
timedated points at the zone's file), and not taken from timedatectl's
word. A zone changed by something else, at a terminal, is seen at the next
look and said as changed, so that the app reads the board's zone again
(screen/screen.py: Python reads it once, at its start).

While she is locked the zone stays as it is, as the Wi-Fi does.

Everything is done on a thread of this file's own: whatever hears the
screen is run on Qt's thread, between two frames. timedatectl is started
without this process being copied first (speech/volume.py says why and
how). Zero Qt imports.

A report of a problem sends the log without the names of the zones in
these lines (device/report.py): where somebody is, is theirs.
"""

from __future__ import annotations

import os
import queue
import shutil
import subprocess
import threading
import zoneinfo
from datetime import datetime, timezone
from pathlib import Path

from core.bus import bus

UTC = "UTC"
# What else UTC is called, on a board that was flashed and never given a zone.
ALSO_UTC = ("Etc/UTC", "Etc/UCT", "UCT", "Etc/Universal", "Universal", "Etc/Zulu", "Zulu")
# The file the board's clock goes by: a link to the zone's file. And where Debian writes the zone's name.
LOCALTIME = Path("/etc/localtime")
TIMEZONE = Path("/etc/timezone")
# The board's table of zones, when it is not to be looked for where Python looks for the zones.
ZONE_TAB: Path | None = None
SET_S = 8               # how long timedatectl may take: the page waits ten seconds for an answer

# Why a zone was not set, in sentences for the page.
LOCKED = "Aura is locked."
NOT_ONE = "That is not a time zone this Aura has."
NOT_ALLOWED = "This Aura is not allowed to set its time zone."
NOT_SET = "That time zone could not be set."
# What timedatectl writes when polkit has no rule for the app's account: with systemd 249, which is the
# board's, "Failed to set time zone: Interactive authentication required."
REFUSED_BY_POLKIT = ("Access denied", "authentication required", "Not authorized", "Permission denied")


def minutes(name: str) -> int | None:
    """How many minutes that zone is from UTC at this moment, east of it; None for a name that is no zone here."""
    if name == UTC:
        return 0
    try:
        return int(datetime.now(timezone.utc).astimezone(zoneinfo.ZoneInfo(name)).utcoffset().total_seconds() // 60)
    except Exception:           # no such zone, a file that is no zone's, a name that is no name
        return None


def as_utc(offset: int | None) -> str:
    """How far from UTC, for the log: "UTC-6", "UTC+5:30", "UTC"."""
    if not offset:
        return UTC if offset == 0 else "not known how far from UTC"
    hours, rest = divmod(abs(offset), 60)
    return f"UTC{'+' if offset > 0 else '-'}{hours}" + (f":{rest:02d}" if rest else "")


def names() -> list[str]:
    """The zones a person chooses from: the third column of the board's zone.tab, and UTC. Every zone the
    board has, on a machine without that table."""
    tables = [ZONE_TAB] if ZONE_TAB is not None else [Path(folder) / "zone.tab" for folder in zoneinfo.TZPATH]
    for table in tables:
        try:
            lines = table.read_text().splitlines()
        except OSError:
            continue
        found = {line.split("\t")[2].strip() for line in lines
                 if line.strip() and not line.startswith("#") and line.count("\t") >= 2}
        return sorted({*found, UTC})
    return sorted({*zoneinfo.available_timezones(), UTC})


def zones() -> list[list]:
    """Each zone that can be chosen, [its name, its minutes from UTC now], in the order of their names."""
    return [[name, offset] for name, offset in ((name, minutes(name)) for name in names()) if offset is not None]


def here() -> str:
    """The zone the board is in, by the file its clock goes by; "" if that cannot be told."""
    try:
        zone = os.readlink(LOCALTIME).partition("zoneinfo/")[2]
    except OSError:             # not a link: a board whose file was copied there
        zone = ""
    if not zone:
        try:
            zone = TIMEZONE.read_text().strip()
        except OSError:
            zone = ""
    zone = UTC if zone in ALSO_UTC else zone
    return zone if zone and minutes(zone) is not None else ""


def why_not(wrote: str) -> str:
    """Why a zone was not set, from what timedatectl wrote about it."""
    return NOT_ALLOWED if any(words.lower() in wrote.lower() for words in REFUSED_BY_POLKIT) else NOT_SET


class Zone:
    def __init__(self) -> None:
        self._timedatectl = shutil.which("timedatectl")
        self._to_do: queue.Queue = queue.Queue()
        self._look_waits = threading.Event()        # a look is waiting its turn: another need not be added
        self._locked = False                        # she is locked: the zone stays as it is
        self._was = here()                          # the zone as this last saw it
        bus.on("zone.look", self._on_look)
        bus.on("zone.set", self._on_set)
        bus.on("lock.state", self._on_lock)
        threading.Thread(target=self._work, daemon=True, name="zone").start()

    def close(self) -> None:
        """No longer on the bus, and its thread ended. The app keeps it for as long as it runs."""
        for event, heard in (("zone.look", self._on_look), ("zone.set", self._on_set), ("lock.state", self._on_lock)):
            bus.off(event, heard)
        self._to_do.put(None)

    def _on_look(self, **_kw) -> None:
        if not self._look_waits.is_set():
            self._look_waits.set()
            self._to_do.put(self._look)

    def _on_lock(self, locked: bool = False, **_kw) -> None:
        self._locked = bool(locked)

    def _on_set(self, name: str = "", **_kw) -> None:
        name = str(name)
        if self._locked:
            print("[zone] She is locked: the time zone stays as it is")
            bus.emit("zone.refused", name=name, why=LOCKED)
            return
        self._to_do.put(lambda: self._set(name))

    def _work(self) -> None:
        while True:
            to_do = self._to_do.get()
            if to_do is None:
                return
            try:
                to_do()
            except Exception as error:      # the thread goes on: the page is answered the next time
                print(f"[zone] {type(error).__name__} while the time zone was looked at or set: {error}")

    def _run(self, *arguments: str) -> tuple[bool, str]:
        """Run timedatectl: whether it did what it was asked, and what it wrote."""
        if self._timedatectl is None:
            return False, "there is no timedatectl here"
        try:
            ran = subprocess.run([self._timedatectl, "--no-ask-password", *arguments], close_fds=False,
                                 capture_output=True, text=True, timeout=SET_S)
        except subprocess.TimeoutExpired:
            return False, f"timedatectl had not finished after {SET_S:.0f} s"
        except OSError as error:
            return False, str(error)
        # On one line, whatever it wrote: the log's lines are told by how they begin.
        return ran.returncode == 0, " ".join((ran.stdout if ran.returncode == 0 else ran.stderr or ran.stdout).split())

    def _seen(self) -> str:
        """The zone the board is in now. One that this did not set is said as changed."""
        zone = here()
        if zone and zone != self._was:
            print(f"[zone] The board's time zone was changed by something else, to {zone}, {as_utc(minutes(zone))}; "
                  f"it was {self._was or 'not known'}")
            self._was = zone
            bus.emit("zone.changed", zone=zone, offset=minutes(zone))
        return zone

    def _look(self) -> None:
        self._look_waits.clear()
        zone = self._seen()
        bus.emit("zone.zones", zone=zone, offset=minutes(zone) if zone else None, zones=zones())

    def _set(self, name: str) -> None:
        if name not in names() or minutes(name) is None:
            print("[zone] Asked for a time zone that is not one of those there are to choose from")
            bus.emit("zone.refused", name=name, why=NOT_ONE)
            return
        was = self._seen()
        if was != name:
            done, wrote = self._run("set-timezone", name)
            if done and here() != name:
                done, wrote = False, f"timedatectl said it was done, and the board is in {here() or 'no zone that can be told'}"
            if not done:
                print(f"[zone] The time zone was not set to {name}: {wrote}")
                bus.emit("zone.refused", name=name, why=why_not(wrote))
                return
            print(f"[zone] The board's time zone is {name} now, {as_utc(minutes(name))}; it was {was or 'not known'}")
            self._was = name
        bus.emit("zone.changed", zone=name, offset=minutes(name))
