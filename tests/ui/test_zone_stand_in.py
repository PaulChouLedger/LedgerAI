"""The stand-in for the part of the app that keeps the board's time zone (tools/ui/zone_stand_in.py): what
it says on the bus is what the screen's page was built to, and it sets nothing on the machine it runs on.

No Qt: it is run with the tests' own Python and the app's bus. The page run against it is in
test_screen_zone_page.py.
"""
import os
import sys
import threading
import time
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "aura"))
sys.path.insert(0, str(REPO / "tools" / "ui"))

import zone_stand_in                            # noqa: E402
from core.bus import EventBus                   # noqa: E402
from screen.face import REGIONS, Face           # noqa: E402

pytestmark = pytest.mark.skipif(not zone_stand_in.names(), reason="this machine has no list of time zones")


class Heard:
    """A bus of its own with the stand-in on it, and what was said on it, each (the event, what was said with it)."""

    def __init__(self, **stand_in):
        self.bus, self.said, self.came = EventBus(), [], threading.Event()
        for event in ("zone.zones", "zone.changed", "zone.refused"):
            self.bus.on(event, lambda event=event, **said: (self.said.append((event, said)), self.came.set()))
        self.zones = zone_stand_in.Zones(self.bus, **stand_in)

    def after(self, event, **said):
        """What the stand-in says when the screen has said that: the next thing on the bus, waited for."""
        self.came.clear()
        self.bus.emit(event, **said)
        assert self.came.wait(5), f"nothing was said after {event}"
        return self.said[-1]


def test_asked_it_says_the_zone_in_force_and_every_zone_with_how_far_it_is_from_utc():
    event, said = Heard(zone="America/Chicago").after("zone.look")
    assert event == "zone.zones" and said["zone"] == "America/Chicago" and said["offset"] in (-360, -300)
    zones = dict(said["zones"])
    assert len(zones) == len(said["zones"]) > 300, "each once"
    assert zones["UTC"] == 0 and zones["Asia/Kolkata"] == 330 and zones["America/Chicago"] == said["offset"]
    assert all(isinstance(minutes, int) and -12 * 60 <= minutes <= 14 * 60 for minutes in zones.values())


def test_its_zones_are_those_a_person_chooses_from():
    """One line of the machine's own list for each (zone.tab), which has neither the names of before nor
    "Etc"; and UTC. Every one of them is of a region the page lists."""
    names = [name for name, minutes in zone_stand_in.zones()]
    assert names == sorted(names) and {"Europe/Berlin", "America/Argentina/Buenos_Aires", "Pacific/Auckland", "UTC"} <= set(names)
    assert not {"US/Central", "Etc/GMT+6", "GMT", "America/Buenos_Aires"} & set(names)
    assert {name.partition("/")[0] for name in names if name != "UTC"} == set(REGIONS)


def test_the_page_lists_every_zone_the_stand_in_says():
    """The face and the stand-in agree on the words: told what the stand-in says, the face has them all."""
    event, said = Heard(zone="America/Chicago").after("zone.look")
    face = Face()
    face.on("boot.complete")
    face.on(event, **said)
    face.open("settings")
    face.open("general")
    face.open_zone()
    regions = [row["name"] for row in face.shows()["places"]]
    assert regions[-1] == "UTC" and len(regions) == 11
    listed = 1
    for region in regions[:-1]:
        face.choose_place(region)
        listed += len(face.shows()["places"])
        assert all(row["detail"].startswith("UTC") for row in face.shows()["places"]), region
        face.back()
    assert listed == len(said["zones"])
    assert (face.shows()["zoneIs"], face.shows()["zoneOffset"]) in (("Chicago", "UTC−6"), ("Chicago", "UTC−5"))


def test_a_zone_that_is_asked_for_is_in_force_from_then_on():
    heard = Heard(zone="America/Chicago")
    assert heard.after("zone.set", name="Asia/Kolkata") == ("zone.changed", {"zone": "Asia/Kolkata", "offset": 330})
    event, said = heard.after("zone.look")
    assert (said["zone"], said["offset"]) == ("Asia/Kolkata", 330) and heard.zones.asked == ["Asia/Kolkata"]


def test_a_zone_it_is_told_to_refuse_and_one_that_is_none_are_refused_with_a_sentence():
    heard = Heard(zone="America/Chicago", refuses=["Asia/Tokyo"])
    for name in ("Asia/Tokyo", "Mars/Olympus_Mons", ""):
        event, said = heard.after("zone.set", name=name)
        assert (event, said["name"]) == ("zone.refused", name) and said["why"].endswith(".")
    assert heard.after("zone.look")[1]["zone"] == "America/Chicago"


def test_it_answers_from_a_thread_of_its_own_and_takes_as_long_as_it_is_told_to():
    """Whatever hears the screen is run on Qt's thread, between two frames."""
    heard = Heard(zone="America/Chicago", slow=0.4)
    on = []
    heard.bus.on("zone.changed", lambda **_: on.append(threading.current_thread()))
    began = time.monotonic()
    heard.came.clear()
    heard.bus.emit("zone.set", name="Europe/Berlin")
    asked_in = time.monotonic() - began
    assert heard.came.wait(5) and time.monotonic() - began >= 0.4
    assert asked_in < 0.2 and on and on[0] is not threading.current_thread()


def test_it_sets_nothing_on_the_machine_and_this_process_only_when_it_is_told_to():
    """The page is tried with it on a developer's machine. In the window the zone is the process's own, so
    that the clock on the face goes to it as it will on the board."""
    source = (REPO / "tools" / "ui" / "zone_stand_in.py").read_text()
    assert "timedatectl" not in source.split('"""')[2] and "subprocess" not in source and "os.system" not in source
    was, here = os.environ.get("TZ"), os.path.realpath("/etc/localtime")
    Heard(zone="America/Chicago").after("zone.set", name="Asia/Kolkata")
    assert os.environ.get("TZ") == was and os.path.realpath("/etc/localtime") == here
    try:
        Heard(zone="America/Chicago", for_this_process=True).after("zone.set", name="Asia/Kolkata")
        assert os.environ.get("TZ") == "Asia/Kolkata"
    finally:
        os.environ.pop("TZ", None) if was is None else os.environ.__setitem__("TZ", was)


def test_with_no_zone_given_it_begins_in_the_one_the_machine_is_in():
    here = zone_stand_in.here()
    assert here == "UTC" or zone_stand_in.minutes(here) is not None
    assert Heard().after("zone.look")[1]["zone"] == here


def test_closed_it_no_longer_answers():
    heard = Heard(zone="America/Chicago")
    heard.zones.close()
    heard.came.clear()
    heard.bus.emit("zone.look")
    assert not heard.came.wait(0.3)
