"""The stand-in for the part of the app that says what she keeps of what the user told her of himself
(tools/ui/told_stand_in.py): what it says on the bus is what the screen's page was built to, and it keeps
nothing but in its own memory.

No Qt: it is run with the tests' own Python and the app's bus. The page run against it is in
test_screen_memory_page.py.
"""
import sys
import threading
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "aura"))
sys.path.insert(0, str(REPO / "tools" / "ui"))

import told_stand_in                            # noqa: E402
from core.bus import EventBus                   # noqa: E402
from screen.face import Face                    # noqa: E402


class Heard:
    """A bus of its own with the stand-in on it, and what was said on it."""

    def __init__(self, **stand_in):
        self.bus, self.said, self.came = EventBus(), [], threading.Event()
        self.bus.on("told.listed", lambda **said: (self.said.append(said), self.came.set()))
        self.told = told_stand_in.Told(self.bus, **stand_in)

    def after(self, event, **said):
        """What the stand-in says when the screen has said that: the next thing on the bus, waited for."""
        self.came.clear()
        self.bus.emit(event, **said)
        assert self.came.wait(5), f"nothing was said after {event}"
        return self.said[-1]

    def unanswered(self, event, **said):
        self.came.clear()
        self.bus.emit(event, **said)
        return not self.came.wait(0.5)


def numbers(said):
    return [thing["id"] for section in said["sections"] for thing in section["things"]]


def test_asked_it_says_the_setting_and_every_section_with_its_things():
    said = Heard().after("told.look")
    assert said["on"] is True
    assert [(section["key"], section["name"]) for section in said["sections"]] == list(told_stand_in.SECTIONS), "those with nothing too"
    assert sorted(numbers(said)) == list(range(1, len(told_stand_in.MADE_UP) + 1)), "each thing once, numbered from 1"
    for section in said["sections"]:
        for thing in section["things"]:
            assert set(thing) == {"id", "said", "when", "limit"}
            assert isinstance(thing["id"], int) and isinstance(thing["limit"], bool) and thing["said"] and len(thing["when"]) == 10
    assert [len(section["things"]) for section in said["sections"]] == [3, 4, 1, 0, 3, 0, 1, 0]


def test_a_thing_that_is_to_be_forgotten_is_gone_from_what_it_says_next_and_no_other():
    heard = Heard()
    said = heard.after("told.forget", id=10)
    assert 10 not in numbers(said) and len(numbers(said)) == len(told_stand_in.MADE_UP) - 1
    assert numbers(heard.after("told.forget", id=99)) == numbers(said), "a number it does not have: what is kept, as it is"
    assert heard.told.asked == [("told.forget", {"id": 10}), ("told.forget", {"id": 99})]


def test_everything_forgotten_it_says_every_section_with_nothing():
    said = Heard().after("told.forget_all")
    assert numbers(said) == [] and len(said["sections"]) == 8 and said["on"] is True, "the setting is as it was"


def test_the_setting_is_what_was_asked_for_and_what_is_kept_stays():
    heard = Heard()
    off = heard.after("told.keep", on=False)
    assert off["on"] is False and len(numbers(off)) == len(told_stand_in.MADE_UP)
    assert heard.after("told.keep", on=True)["on"] is True
    assert Heard(on=False).after("told.look")["on"] is False and numbers(Heard(things=()).after("told.look")) == []


def test_deaf_it_says_what_is_kept_and_carries_out_nothing():
    heard = Heard(deaf=True)
    assert heard.unanswered("told.forget", id=10) and heard.unanswered("told.forget_all") and heard.unanswered("told.keep", on=False)
    said = heard.after("told.look")
    assert said["on"] is True and len(numbers(said)) == len(told_stand_in.MADE_UP)


def test_closed_it_hears_nothing_more():
    heard = Heard()
    heard.told.close()
    assert heard.unanswered("told.look") and heard.told.asked == []


def test_the_page_lists_what_the_stand_in_says():
    """The face and the stand-in agree on the words: told what the stand-in says, the face has all of it,
    and what the face asks is what the stand-in carries out."""
    heard = Heard()
    face = Face()
    face.on("boot.complete")
    face.on("wifi.networks", networks=[], cable=True)
    face.on("told.listed", **heard.after("told.look"))
    face.open("settings")
    face.open_memory()
    assert face.shows()["told"] == len(told_stand_in.MADE_UP)
    sections = [(row["name"], row["detail"]) for row in face.shows()["things"]]
    assert sections == [("me", "3 things"), ("people", "4 things"), ("home", "1 thing"), ("health", "3 things"), ("wishes", "1 thing")]
    listed = 0
    for section, _count in sections:
        face.choose_thing(section)
        listed += len(face.shows()["things"])
        assert all(row["detail"].endswith("December 2026") for row in face.shows()["things"]), section
        face.back()
    assert listed == len(told_stand_in.MADE_UP)
    face.choose_thing("health")
    face.choose_thing("10")
    assert (face.shows()["thingSays"], face.shows()["thingLimit"]) == ("I do not eat pork.", True)
    face.asks()
    face.forget_thing()
    (event, said), = face.asks()
    face.on("told.listed", **heard.after(event, **said))
    assert [row["name"] for row in face.shows()["things"]] == ["11", "9"] and face.shows()["told"] == len(told_stand_in.MADE_UP) - 1
