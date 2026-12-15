"""The board's time zone (aura/device/zone.py): the app's part of the screen's Time zone page.

The user, asked who sets the time zone of a puck that is sent away: "The user, in the set-up on the screen
and later in Settings." The screen asks on the bus ("zone.look", "zone.set") and this answers ("zone.zones",
"zone.changed", "zone.refused"), and sets the zone on the board with `timedatectl set-timezone`.

The zones and how far each is from UTC are this machine's own (Python's zoneinfo, as on the board).
timedatectl is a program the test writes, which points a link at the zone's file as systemd's does, or
refuses as it does on a board whose install has not given the app leave. Nothing of the machine is changed.
"""
import os
import stat
import sys
import threading
import time
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "aura"))

from core.bus import bus                          # noqa: E402
from device import zone                           # noqa: E402

TABLE = """# tzdb timezone descriptions (deprecated version)
#
#country-
#code\tcoordinates\tTZ\tcomments
AR\t-3436-05827\tAmerica/Argentina/Buenos_Aires\tBuenos Aires (BA, CF)
DE\t+5230+01322\tEurope/Berlin\tmost of Germany
IN\t+2232+08822\tAsia/Kolkata
US\t+415100-0873900\tAmerica/Chicago\tCentral (most areas)
US\t+404251-0740023\tAmerica/New_York\tEastern (most areas)
XX\t+0000+00000\tMars/Phobos\tno zone of this machine
"""
LISTED = ["America/Argentina/Buenos_Aires", "America/Chicago", "America/New_York", "Asia/Kolkata", "Europe/Berlin", "UTC"]

TIMEDATECTL = """#!/bin/sh
# Stands in for systemd's timedatectl: the board's link is pointed at the zone's file, or it is refused.
here="$(dirname "$0")/.."
echo "$*" >> "$here/calls.log"
[ -e "$here/slow" ] && sleep "$(cat "$here/slow")"
if [ -e "$here/refuses" ]; then cat "$here/refuses" >&2; exit 1; fi
[ "$1" = "--no-ask-password" ] && [ "$2" = "set-timezone" ] && [ $# -eq 3 ] || { echo "not what it is run with" >&2; exit 64; }
[ -e "$here/does_nothing" ] || ln -sfn "/usr/share/zoneinfo/$3" "$here/localtime"
"""


class Board:
    """A board in a folder: the link its clock goes by, a timedatectl first on PATH, and what the bus was told."""

    def __init__(self, folder, monkeypatch, zone_now="America/Chicago", timedatectl=True):
        self.folder, self.said, self.lines = folder, [], []
        self.localtime = folder / "localtime"
        if zone_now:
            self.localtime.symlink_to(f"/usr/share/zoneinfo/{zone_now}")
        (folder / "zone.tab").write_text(TABLE)
        (folder / "bin").mkdir()
        if timedatectl:
            program = folder / "bin" / "timedatectl"
            program.write_text(TIMEDATECTL)
            program.chmod(program.stat().st_mode | stat.S_IXUSR)
        monkeypatch.setattr(zone, "LOCALTIME", self.localtime)
        monkeypatch.setattr(zone, "TIMEZONE", folder / "timezone")
        monkeypatch.setattr(zone, "ZONE_TAB", folder / "zone.tab")
        monkeypatch.setattr(zone.shutil, "which", lambda name: str(folder / "bin" / name) if timedatectl else None)
        self._told = threading.Condition()
        for event in ("zone.zones", "zone.changed", "zone.refused"):
            bus.on(event, self._hears(event))
        self.zone = zone.Zone()

    def _hears(self, event):
        def heard(**said):
            with self._told:
                self.said.append((event, said, threading.current_thread().name))
                self._told.notify_all()
        heard.event = event
        self._heard = [*getattr(self, "_heard", []), heard]
        return heard

    def close(self):
        self.zone.close()
        for heard in self._heard:
            bus.off(heard.event, heard)

    def waits_for(self, count, within_s=5.0):
        """What the bus was told, once it has been told `count` things."""
        with self._told:
            assert self._told.wait_for(lambda: len(self.said) >= count, within_s), self.said
        return [(event, said) for event, said, _thread in self.said]

    def waits_until(self, event, times=1, within_s=5.0):
        """Once the bus has been told `event` that many times."""
        with self._told:
            assert self._told.wait_for(lambda: [told[0] for told in self.said].count(event) >= times, within_s), self.said

    def nothing_more(self, count, for_s=0.3):
        time.sleep(for_s)
        assert len(self.said) == count, self.said

    def calls(self):
        log = self.folder / "calls.log"
        return log.read_text().splitlines() if log.exists() else []

    def is_in(self):
        return os.readlink(self.localtime).partition("zoneinfo/")[2]


@pytest.fixture
def board(tmp_path, monkeypatch):
    made = []

    def make(**how):
        made.append(Board(tmp_path, monkeypatch, **how))
        return made[-1]

    yield make
    for one in made:
        one.close()


def test_the_zones_are_the_ones_the_boards_table_has_a_line_for_and_utc(tmp_path, monkeypatch):
    (tmp_path / "zone.tab").write_text(TABLE)
    monkeypatch.setattr(zone, "ZONE_TAB", tmp_path / "zone.tab")
    assert zone.names() == sorted([*LISTED, "Mars/Phobos"])
    # ... and of those, the ones that are zones on this machine, each with its minutes from UTC now.
    listed = zone.zones()
    assert [name for name, _minutes in listed] == LISTED
    by_name = dict(listed)
    assert by_name["UTC"] == 0 and by_name["Asia/Kolkata"] == 330 and by_name["America/Argentina/Buenos_Aires"] == -180
    assert by_name["America/Chicago"] in (-360, -300) and by_name["America/New_York"] - by_name["America/Chicago"] == 60
    assert by_name["Europe/Berlin"] in (60, 120)
    # A machine without the table has every zone it knows.
    monkeypatch.setattr(zone, "ZONE_TAB", tmp_path / "none")
    assert "Europe/Berlin" in zone.names() and "UTC" in zone.names() and len(zone.names()) > 300


def test_the_table_is_looked_for_where_python_looks_for_the_zones(tmp_path, monkeypatch):
    (tmp_path / "zone.tab").write_text(TABLE)
    monkeypatch.setattr(zone.zoneinfo, "TZPATH", (str(tmp_path / "missing"), str(tmp_path)))
    assert zone.ZONE_TAB is None and zone.names() == sorted([*LISTED, "Mars/Phobos"])


@pytest.mark.parametrize("link,written,zone_is", [
    ("/usr/share/zoneinfo/America/Chicago", None, "America/Chicago"),
    ("../usr/share/zoneinfo/Europe/Berlin", None, "Europe/Berlin"),         # as timedated writes it
    ("/var/db/timezone/zoneinfo/Asia/Kolkata", None, "Asia/Kolkata"),
    ("/usr/share/zoneinfo/Etc/UTC", None, "UTC"),                           # a board flashed and never given a zone
    ("/usr/share/zoneinfo/UTC", None, "UTC"),
    ("/usr/share/zoneinfo/Mars/Phobos", None, ""),                          # no zone of this machine
    (None, "Europe/Berlin\n", "Europe/Berlin"),                             # the file was copied there, not linked
    (None, None, ""),
    ("/somewhere/else", "America/New_York", "America/New_York"),
])
def test_the_zone_the_board_is_in_is_read_from_the_file_its_clock_goes_by(tmp_path, monkeypatch, link, written, zone_is):
    monkeypatch.setattr(zone, "LOCALTIME", tmp_path / "localtime")
    monkeypatch.setattr(zone, "TIMEZONE", tmp_path / "timezone")
    if link:
        (tmp_path / "localtime").symlink_to(link)
    if written:
        (tmp_path / "timezone").write_text(written)
    assert zone.here() == zone_is


@pytest.mark.parametrize("minutes,written", [(0, "UTC"), (-360, "UTC-6"), (330, "UTC+5:30"), (-210, "UTC-3:30"),
                                             (780, "UTC+13"), (None, "not known how far from UTC")])
def test_how_far_from_utc_as_the_log_has_it(minutes, written):
    assert zone.as_utc(minutes) == written


def test_asked_which_zones_there_are_it_says_the_one_in_force_and_each_with_its_minutes(board):
    made = board()
    bus.emit("zone.look")
    (event, said), = made.waits_for(1)
    assert event == "zone.zones" and said["zone"] == "America/Chicago" and said["offset"] in (-360, -300)
    assert [name for name, _minutes in said["zones"]] == LISTED
    assert all(isinstance(minutes, int) for _name, minutes in said["zones"])
    assert made.calls() == [], "looking runs nothing"
    # From a thread of its own: what hears the screen is run on Qt's thread, between two frames.
    assert made.said[0][2] == "zone"


def test_a_board_whose_zone_cannot_be_told_says_none_and_the_zones_all_the_same(board):
    made = board(zone_now="")
    bus.emit("zone.look")
    (event, said), = made.waits_for(1)
    assert event == "zone.zones" and said["zone"] == "" and said["offset"] is None and len(said["zones"]) == len(LISTED)


def test_a_zone_that_is_asked_for_is_set_on_the_board_and_said_as_changed(board, capsys):
    made = board()
    bus.emit("zone.set", name="Europe/Berlin")
    (event, said), = made.waits_for(1)
    assert event == "zone.changed" and said == {"zone": "Europe/Berlin", "offset": zone.minutes("Europe/Berlin")}
    assert made.calls() == ["--no-ask-password set-timezone Europe/Berlin"]
    assert made.is_in() == "Europe/Berlin" and made.said[0][2] == "zone"
    log = capsys.readouterr().out
    assert f"[zone] The board's time zone is Europe/Berlin now, {zone.as_utc(zone.minutes('Europe/Berlin'))}; it was America/Chicago" in log
    # The next look has it.
    bus.emit("zone.look")
    assert made.waits_for(2)[1][1]["zone"] == "Europe/Berlin"
    made.nothing_more(2)


def test_utc_is_set_as_any_other(board):
    made = board()
    bus.emit("zone.set", name="UTC")
    assert made.waits_for(1) == [("zone.changed", {"zone": "UTC", "offset": 0})]
    assert made.calls() == ["--no-ask-password set-timezone UTC"]


def test_the_zone_the_board_is_in_already_is_answered_and_nothing_is_run(board):
    """The page asks for it all the same, and what the app says of it is what takes the page on."""
    made = board()
    bus.emit("zone.set", name="America/Chicago")
    assert made.waits_for(1) == [("zone.changed", {"zone": "America/Chicago", "offset": zone.minutes("America/Chicago")})]
    assert made.calls() == []


@pytest.mark.parametrize("wrote,why", [
    ("Failed to set time zone: Access denied", zone.NOT_ALLOWED),
    ("Failed to set time zone: Interactive authentication required.", zone.NOT_ALLOWED),
    ("Failed to set time zone: Invalid or not installed time zone 'Europe/Berlin'", zone.NOT_SET),
    ("Failed to connect to bus: No such file or directory", zone.NOT_SET),
    ("Failed to set time zone: Launch helper exited with unknown return code 1", zone.NOT_SET),
    ("System has not been booted with systemd as init system (PID 1). Can't operate.\nFailed to connect to bus: Host is down", zone.NOT_SET),
])
def test_a_zone_that_systemd_refuses_is_said_as_refused_with_why_and_the_board_stays(board, capsys, wrote, why):
    """A board whose install has not given the app's account leave: polkit refuses it."""
    made = board()
    (made.folder / "refuses").write_text(wrote + "\n")
    bus.emit("zone.set", name="Europe/Berlin")
    assert made.waits_for(1) == [("zone.refused", {"name": "Europe/Berlin", "why": why})]
    assert made.is_in() == "America/Chicago"
    # On one line, whatever it wrote: a report's log knows the zone's lines by how they begin.
    assert f"[zone] The time zone was not set to Europe/Berlin: {' '.join(wrote.split())}\n" in capsys.readouterr().out
    # ... and it can be asked again, and is set once it may be.
    (made.folder / "refuses").unlink()
    bus.emit("zone.set", name="Europe/Berlin")
    assert made.waits_for(2)[1][0] == "zone.changed" and made.is_in() == "Europe/Berlin"


def test_that_it_is_set_is_read_back_from_the_board_and_not_taken_from_timedatectls_word(board, capsys):
    made = board()
    (made.folder / "does_nothing").write_text("")
    bus.emit("zone.set", name="Europe/Berlin")
    assert made.waits_for(1) == [("zone.refused", {"name": "Europe/Berlin", "why": zone.NOT_SET})]
    assert ("[zone] The time zone was not set to Europe/Berlin: timedatectl said it was done, and the board is in "
            "America/Chicago") in capsys.readouterr().out


@pytest.mark.parametrize("name", ["US/Central", "Etc/GMT+6", "Mars/Phobos", "", "../../etc/passwd", "Europe/Berlin; reboot",
                                  "--help", "europe/berlin"])
def test_a_zone_that_is_not_one_of_those_to_choose_from_is_not_set_whatever_asks_for_it(board, capsys, name):
    made = board()
    bus.emit("zone.set", name=name)
    assert made.waits_for(1) == [("zone.refused", {"name": name, "why": zone.NOT_ONE})]
    assert made.calls() == [] and made.is_in() == "America/Chicago"
    log = capsys.readouterr().out
    assert "[zone] Asked for a time zone that is not one of those there are to choose from" in log
    assert not name or name not in log, "what was asked for is anybody's words: it is not written in the log"


def test_while_she_is_locked_the_zone_stays_as_it_is(board, capsys):
    made = board()
    bus.emit("lock.state", locked=True)
    bus.emit("zone.set", name="Europe/Berlin")
    assert made.waits_for(1) == [("zone.refused", {"name": "Europe/Berlin", "why": zone.LOCKED})]
    made.nothing_more(1)
    assert made.calls() == [] and made.is_in() == "America/Chicago"
    assert "[zone] She is locked: the time zone stays as it is" in capsys.readouterr().out
    # Looking is open, as with the Wi-Fi.
    bus.emit("zone.look")
    assert made.waits_for(2)[1][0] == "zone.zones"
    bus.emit("lock.state", locked=False)
    bus.emit("zone.set", name="Europe/Berlin")
    assert made.waits_for(3)[2][0] == "zone.changed" and made.is_in() == "Europe/Berlin"


def test_a_board_without_timedatectl_says_so(board, capsys):
    made = board(timedatectl=False)
    bus.emit("zone.set", name="Europe/Berlin")
    assert made.waits_for(1) == [("zone.refused", {"name": "Europe/Berlin", "why": zone.NOT_SET})]
    assert "[zone] The time zone was not set to Europe/Berlin: there is no timedatectl here" in capsys.readouterr().out


def test_a_timedatectl_that_does_not_finish_is_given_up_before_the_page_is(board, capsys, monkeypatch):
    """The page waits ten seconds for an answer (ZONE_SET_WITHIN_S in screen/face.py) and then takes a tap again."""
    face = (REPO / "aura" / "screen" / "face.py").read_text()
    assert "ZONE_SET_WITHIN_S = 10.0" in face and zone.SET_S < 10
    monkeypatch.setattr(zone, "SET_S", 0.3)
    made = board()
    (made.folder / "slow").write_text("3")
    began = time.monotonic()
    bus.emit("zone.set", name="Europe/Berlin")
    assert made.waits_for(1) == [("zone.refused", {"name": "Europe/Berlin", "why": zone.NOT_SET})]
    assert time.monotonic() - began < 2.5
    assert "timedatectl had not finished after 0 s" in capsys.readouterr().out


def test_a_zone_changed_by_something_else_is_said_as_changed_at_the_next_look(board, capsys):
    """At a terminal, say. The app reads the board's zone once, at its start, until it is told that it changed."""
    made = board()
    bus.emit("zone.look")
    made.waits_for(1)
    made.localtime.unlink()
    made.localtime.symlink_to("/usr/share/zoneinfo/Asia/Kolkata")
    bus.emit("zone.look")
    told = made.waits_for(3)
    assert told[1] == ("zone.changed", {"zone": "Asia/Kolkata", "offset": 330})
    assert told[2][0] == "zone.zones" and told[2][1]["zone"] == "Asia/Kolkata"
    assert ("[zone] The board's time zone was changed by something else, to Asia/Kolkata, UTC+5:30; it was America/Chicago"
            in capsys.readouterr().out)
    bus.emit("zone.look")
    assert [event for event, _said in made.waits_for(4)][3] == "zone.zones"
    made.nothing_more(4)


def test_a_fault_while_it_looks_is_in_the_log_and_the_next_look_is_answered(board, capsys, monkeypatch):
    """Its thread is the only one there is: were it ended by a fault, the page would never be answered again."""
    made = board()
    whole = zone.zones

    def falls_once():
        monkeypatch.setattr(zone, "zones", whole)
        raise ValueError("a table that is no table")

    monkeypatch.setattr(zone, "zones", falls_once)
    bus.emit("zone.look")
    made.nothing_more(0)
    assert "[zone] ValueError while the time zone was looked at or set: a table that is no table" in capsys.readouterr().out
    bus.emit("zone.look")
    assert made.waits_for(1)[0][0] == "zone.zones"
    bus.emit("zone.set", name="Europe/Berlin")
    assert made.waits_for(2)[1] == ("zone.changed", {"zone": "Europe/Berlin", "offset": zone.minutes("Europe/Berlin")})


def test_what_is_asked_while_one_look_waits_its_turn_is_not_looked_at_twice(board):
    made = board()
    (made.folder / "slow").write_text("0.4")
    bus.emit("zone.set", name="Europe/Berlin")          # the thread is busy with this
    for _ in range(5):
        bus.emit("zone.look")
    told = made.waits_for(2)
    made.nothing_more(2, for_s=0.5)
    assert [event for event, _said in told] == ["zone.changed", "zone.zones"]


def test_the_face_and_the_app_speak_the_same_words(board):
    """The screen's face with the app's part in place of the stand-in it was built with: the zone's page is
    opened, a place is tapped, the board is in it, and General says so."""
    from screen.face import Face
    made = board()
    face = Face()
    heard = {event: (lambda event=event: lambda **said: face.on(event, **said))()
             for event in ("zone.zones", "zone.changed", "zone.refused")}
    for event, hears in heard.items():
        bus.on(event, hears)

    def the_face_asks():
        for event, said in face.asks():
            if event.startswith("zone."):
                bus.emit(event, **said)

    try:
        face.on("boot.complete")
        face.on("wifi.networks", networks=[], cable=True)
        face.open("settings")
        face.open("general")
        the_face_asks()
        made.waits_until("zone.zones")
        assert face.zone == "America/Chicago"
        face.open_zone()
        face.choose_place("Europe")
        assert [row["name"] for row in face.places] == ["Europe/Berlin"]
        face.choose_place("Europe/Berlin")
        assert face.zoning == "Europe/Berlin"
        the_face_asks()
        made.waits_until("zone.changed")
        assert made.is_in() == "Europe/Berlin"
        assert face.zone == "Europe/Berlin" and face.zoning == "" and face.zone_why == "" and face.page == "general"
        # ... and one that is refused is said on the page, without its full stop.
        (made.folder / "refuses").write_text("Failed to set time zone: Access denied\n")
        face.open_zone()
        face.choose_place("Asia")
        face.choose_place("Asia/Kolkata")
        the_face_asks()
        made.waits_until("zone.refused")
        assert face.zone == "Europe/Berlin" and face.zone_why == "This Aura is not allowed to set its time zone"
    finally:
        for event, hears in heard.items():
            bus.off(event, hears)


def test_the_app_starts_it_and_it_copies_no_process_and_runs_no_shell():
    wired = (REPO / "aura" / "aura.py").read_text()
    assert "from device.zone import Zone\n    Zone()\n" in wired
    assert wired.index("from device.wifi import Wifi") < wired.index("from device.zone import Zone") < wired.index("lock = None")
    source = (REPO / "aura" / "device" / "zone.py").read_text()
    assert source.count("subprocess.") == 2 and "shell=" not in source and "os.system" not in source
    assert 'subprocess.run([self._timedatectl, "--no-ask-password", *arguments], close_fds=False,' in source
    assert "PySide6" not in source and "os.environ" not in source
    # The words are the ones the screen's face was built to.
    face = (REPO / "aura" / "screen" / "face.py").read_text()
    for event in ("zone.look", "zone.set", "zone.zones", "zone.changed", "zone.refused"):
        assert f'"{event}"' in source and f'"{event}"' in face
