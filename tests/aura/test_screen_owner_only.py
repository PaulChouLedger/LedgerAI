"""The row on General that holds what is said to her, open, to her owner's voice (aura/screen/face.py).

The user, 16 December, 19:35, of the voice gate: "I would like to get voice gating activated. this should
also be a toggel in settings menu, myabe under general?", and four minutes on: "leave gate swithed off for
now". The setting is the lock's (aura/boot/lock.py, Aura sound's), in the names the lead passed on at
20:15: the page says "security.look" and "security.owner_only" with `on`, and is told "security.state",
which has `owner_only` beside what it had. The face shows what the lock says, moves the switch under the
finger and asks; a lock that says nothing of it has no such setting, and General no row.

Here the lock's part is what the tests say in its place. No Qt: GeneralPage.qml draws what this works out,
and tests/ui/ draws it and taps it.
"""
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "aura"))

from screen.face import NOT_CHANGED, OWNER_WITHIN_S, PAGE_STAYS_S, Face      # noqa: E402

LOOK = ("security.look", {})
# What the lock says: of a device whose owner's voice it has learned, of one that has learned none, and as
# a lock says it that has no such setting (the app before the gate had a switch).
LEARNED = {"lock": True, "unlocks": "voice", "passcode": True, "voice": True, "owner_only": False}
NO_VOICE = {"lock": False, "unlocks": "passcode", "passcode": True, "voice": False, "owner_only": False}
BEFORE = {"lock": True, "unlocks": "voice", "passcode": True, "voice": True}


class Told:
    """A face that has started, a clock the test moves, and what the face asked of the app."""

    def __init__(self, said=LEARNED, **face):
        self.now = 1000.0
        self.face = Face(now=lambda: self.now, **face)
        self.face.on("boot.complete")
        self.face.on("wifi.networks", networks=[], cable=True)      # on a network: the Wi-Fi page does not open by itself
        if said:
            self.face.on("security.state", **said)
        self.face.asks()

    def on(self, event, **said):
        self.face.on(event, **said)
        return self

    def wait(self, seconds):
        self.now += seconds
        self.face.tick()
        return self

    def on_general(self):
        """General, opened as the user opens it; what was asked so far is put aside."""
        self.face.open("settings")
        self.face.open("general")
        self.face.asks()
        return self

    def tap(self):
        self.face.answer_her_owner_only()
        return self

    @property
    def row(self):
        shown = self.face.shows()
        return shown["gated"], shown["ownerOnly"], shown["ownerWhy"]


@pytest.fixture
def told():
    return Told()


def test_a_lock_that_says_nothing_of_it_has_no_row_and_a_tap_asks_for_nothing():
    for said in (None, BEFORE):
        told = Told(said=said).on_general()
        assert told.row == (False, False, "")
        assert told.tap().face.asks() == [] and told.row == (False, False, "")


def test_general_asks_the_lock_how_things_stand_when_it_opens(told):
    told.face.open("settings")
    assert LOOK not in told.face.asks(), "the settings have no such row"
    told.face.open("general")
    assert LOOK in told.face.asks()


def test_the_row_is_there_once_the_lock_has_said_and_its_switch_is_off_to_begin_with(told):
    assert told.on_general().row == (True, False, ""), "the user: \"leave gate swithed off for now\""
    assert Told(said={**LEARNED, "owner_only": True}).on_general().row == (True, True, "")


def test_the_switch_moves_under_the_finger_and_asks_the_lock_for_what_it_then_shows(told):
    told.on_general().tap()
    assert told.face.asks() == [("security.owner_only", {"on": True})]
    assert told.row == (True, True, ""), "at once, before the lock has said anything"
    told.on("security.state", **{**LEARNED, "owner_only": True})
    assert told.wait(OWNER_WITHIN_S).row == (True, True, ""), "the lock has answered: nothing goes back"
    assert told.tap().face.asks() == [("security.owner_only", {"on": False})] and told.row == (True, False, "")


def test_a_switch_the_lock_says_nothing_of_goes_back_after_six_seconds_and_the_page_says_so(told):
    told.on_general().tap()
    assert told.wait(OWNER_WITHIN_S - 0.1).row == (True, True, "")
    assert told.wait(0.1).row == (True, False, NOT_CHANGED)
    told.face.asks()
    assert told.tap().face.asks() == [("security.owner_only", {"on": True})] and told.row == (True, True, ""), \
        "tapped again, it is asked again"


def test_how_it_stands_is_what_the_lock_says_whatever_the_switch_was_put_at(told):
    told.on_general().tap().on("security.state", **LEARNED)        # the lock: it is as it was
    assert told.row == (True, False, "")
    assert told.wait(OWNER_WITHIN_S).row == (True, False, ""), "and that was its answer: nothing is waited for"


def test_tapped_twice_before_the_lock_answers_the_switch_is_back_and_the_lock_was_asked_for_each(told):
    told.on_general().tap().tap()
    assert told.face.asks() == [("security.owner_only", {"on": True}), ("security.owner_only", {"on": False})]
    assert told.wait(OWNER_WITHIN_S).row == (True, False, ""), "it is where the lock last said: nothing went back"


def test_with_no_voice_learned_the_row_is_there_and_a_tap_switches_and_asks_for_nothing():
    """There is nothing to hold anything to. The lock answers such a thing with the state as it was (Aura
    sound's word), so the face does not ask it."""
    told = Told(said=NO_VOICE).on_general()
    assert told.row == (True, False, "") and told.face.shows()["voiced"] is False
    assert told.tap().face.asks() == [] and told.row == (True, False, "")
    # And a lock that said it was on with no voice is not believed: the row has no switch to show it with.
    assert Told(said={**NO_VOICE, "owner_only": True}).on_general().row == (True, False, "")


def test_a_voice_learned_while_the_page_is_up_gives_the_row_its_switch():
    told = Told(said=NO_VOICE).on_general().on("security.state", **LEARNED)
    assert told.tap().face.asks() == [("security.owner_only", {"on": True})]


def test_the_row_is_on_general_alone_and_not_while_a_name_is_typed_or_she_is_set_up(told):
    told.face.open("settings")
    assert told.tap().face.asks()[-1:] != [("security.owner_only", {"on": True})] and told.row[1] is False
    told.on_general().face.name_the_user()
    assert told.tap().face.asks() == [] and told.row[1] is False
    new = Told(setup=True)
    new.face.open("general")
    assert LOOK not in new.face.asks(), "the setup asks the lock when it comes to the passcode"
    assert new.tap().face.asks() == [] and new.row[1] is False


def test_a_tap_on_the_row_keeps_the_page_and_closed_it_says_no_longer_that_nothing_changed(told):
    told.on_general().wait(PAGE_STAYS_S - 1).tap()
    assert told.wait(OWNER_WITHIN_S).row == (True, False, NOT_CHANGED) and told.face.shows()["page"] == "general"
    told.wait(PAGE_STAYS_S)
    assert told.face.shows()["page"] == "" and told.row == (True, False, "")


def test_what_the_lock_says_while_no_page_is_up_is_what_the_row_shows_when_general_opens(told):
    told.on("security.state", **{**LEARNED, "owner_only": True})
    assert told.on_general().row == (True, True, "")
