"""The time zone on the face (aura/screen/face.py): General's row, the page that lists the zones by region
and place, and the step of the first setup.

The user, 14 December, asked who sets the time zone of a puck that is sent away: "The user, in the set-up on
the screen and later in Settings." The app keeps the zone and says which there are; the face lists them,
asks for the one that is tapped and shows what the app says came of it. Here the app's part is what the
tests say in its place, in the words the page was built to ("zone.zones", "zone.changed", "zone.refused").
No Qt: ZonePage.qml draws what this works out, and tests/ui/ draws it and taps it.
"""
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "aura"))

from screen.face import PAGE_STAYS_S, ZONE_NOT_SET, ZONE_SET_WITHIN_S, Face, offset, place      # noqa: E402

# What the app says there is: each zone and how many minutes it is from UTC now, in no order. The last four
# are names the page does not list: the ones of before, "Etc", and a zone of no region.
ZONES = [["Europe/London", 0], ["America/Chicago", -360], ["Asia/Kolkata", 330], ["UTC", 0], ["Europe/Berlin", 60],
         ["America/Argentina/Buenos_Aires", -180], ["Pacific/Auckland", 780], ["America/St_Johns", -210],
         ["Africa/Cairo", 120], ["America/New_York", -300], ["America/boise", -420],
         ["US/Central", -360], ["Etc/GMT+6", -360], ["GMT", 0], ["Cuba", -300]]
CHICAGO = {"zone": "America/Chicago", "offset": -360, "zones": ZONES}
LOOK = ("zone.look", {})


class Told:
    """A face that has started, a clock the test moves, and what the face asked of the app."""

    def __init__(self, zones=CHICAGO, **face):
        self.now = 1000.0
        self.face = Face(now=lambda: self.now, **face)
        self.face.on("boot.complete")
        self.face.on("wifi.networks", networks=[], cable=True)      # on a network: the Wi-Fi page does not open by itself
        if zones:
            self.face.on("zone.zones", **zones)
        self.face.asks()

    def on(self, event, **said):
        self.face.on(event, **said)
        return self

    def wait(self, seconds):
        self.now += seconds
        self.face.tick()
        return self

    def on_the_page(self, region=""):
        """The zone's page, opened as the user opens it, and a region tapped; what was asked so far is put aside."""
        self.face.open("settings")
        self.face.open("general")
        self.face.open_zone()
        if region:
            self.face.choose_place(region)
        self.face.asks()
        return self

    def tap(self, name):
        self.face.choose_place(name)
        return self

    @property
    def shows(self):
        return self.face.shows()

    @property
    def page(self):
        return self.shows["page"]

    @property
    def rows(self):
        """The list, as it is read: what each row says, its detail, and a mark for the chosen one."""
        return [" ".join(filter(None, (row["says"], row["detail"], "(chosen)" if row["chosen"] else ""))) for row in self.shows["places"]]

    @property
    def standing(self):
        shown = self.shows
        return shown["zone"], shown["zoneIs"], shown["zoneOffset"]


@pytest.fixture
def told():
    return Told()


@pytest.fixture
def new():
    """A new device, started: the first setup, at the puck's name."""
    return Told(setup=True)


def named(new):
    """The two names typed, which is where the time zone comes."""
    new.face.use_puck_name("kitchen")
    new.face.use_user_name("Elena Marsh")
    new.face.asks()
    return new


# --- How a zone is written ---------------------------------------------------------------

@pytest.mark.parametrize("zone,written", [
    ("America/Chicago", "Chicago"), ("America/New_York", "New York"), ("America/Argentina/Buenos_Aires", "Buenos Aires, Argentina"),
    ("America/North_Dakota/New_Salem", "New Salem, North Dakota"), ("UTC", "UTC"), ("US/Central", "Central"), ("", "")])
def test_a_zone_is_written_as_its_place_with_what_it_lies_in_after_it(zone, written):
    assert place(zone) == written


@pytest.mark.parametrize("minutes,written", [
    (-360, "UTC−6"), (60, "UTC+1"), (0, "UTC"), (330, "UTC+5:30"), (-210, "UTC−3:30"), (765, "UTC+12:45"), (840, "UTC+14"),
    (None, "")])
def test_how_far_a_zone_is_from_utc_is_written_in_hours_and_in_minutes_when_it_has_them(minutes, written):
    assert offset(minutes) == written


# --- Until the app says the zones --------------------------------------------------------

def test_until_the_app_has_said_the_zones_general_has_no_zone_to_show_and_its_page_does_not_open():
    """An app in which nothing sets the zone, as it is while that part is not built: the row is not there
    (GeneralPage.qml shows it when `zoneIs` says something), and nothing opens a page that would be empty."""
    told = Told(zones=None)
    told.face.open("settings")
    told.face.open("general")
    assert told.standing == ("", "", "")
    told.face.open_zone()
    told.face.open("zone")
    assert told.page == "general" and told.shows["places"] == []


def test_the_settings_and_general_ask_which_zone_the_board_is_in_and_so_does_its_page(told):
    """The settings on the way to General, so that the row is there when General comes; and the page itself,
    since the zone may have been set by other means."""
    told.face.open("settings")
    assert LOOK in told.face.asks()
    told.face.open("general")
    assert LOOK in told.face.asks()
    told.face.open_zone()
    assert told.page == "zone" and told.face.asks() == [LOOK]
    for page in ("wifi", "security", "power", "files", "sound"):
        told.face.open(page)
        assert LOOK not in told.face.asks(), page


def test_general_says_the_place_of_the_zone_the_board_is_in(told):
    told.face.open("general")
    assert told.standing == ("America/Chicago", "Chicago", "UTC−6")


def test_a_zone_the_board_is_in_that_is_not_among_those_listed_is_said_all_the_same():
    """A board flashed with a name of before: it is what the row and the page say, and no region has it."""
    told = Told(zones={"zone": "US/Central", "offset": -360, "zones": ZONES[:6]}).on_the_page()
    assert told.standing == ("US/Central", "Central", "UTC−6")
    assert not any("(chosen)" in row for row in told.rows)
    told = Told(zones={"zone": "Factory", "zones": ZONES[:6]}).on_the_page()
    assert told.standing == ("Factory", "Factory", ""), "and how far it is from UTC is not known, so not said"


# --- The page ----------------------------------------------------------------------------

def test_the_page_lists_the_regions_as_they_are_written_and_utc_after_them(told):
    """Not the names of before ("US/Central"), not "Etc/GMT+6" (which is six hours behind), and not a zone
    that is of no region; the region that has the board's zone is marked."""
    assert told.on_the_page().rows == ["Africa", "Americas (chosen)", "Asia", "Europe", "Pacific Ocean", "UTC"]
    assert [row["opens"] for row in told.shows["places"]] == [True] * 5 + [False]
    assert (told.shows["region"], told.shows["regionIs"]) == ("", "")


def test_a_tap_on_a_region_lists_its_places_by_name_each_with_how_far_it_is_from_utc(told):
    """By what is written, whatever case the app's name has: Buenos Aires under B, not under Argentina."""
    told.on_the_page().tap("America")
    assert told.rows == ["boise UTC−7", "Buenos Aires, Argentina UTC−3", "Chicago UTC−6 (chosen)", "New York UTC−5",
                         "St Johns UTC−3:30"]
    assert (told.shows["region"], told.shows["regionIs"]) == ("America", "Americas")
    assert told.face.asks() == [], "nothing is asked of the app for a look at a list"
    assert [row["name"] for row in told.shows["places"]][:2] == ["America/boise", "America/Argentina/Buenos_Aires"]


def test_a_tap_on_a_place_asks_the_app_for_its_zone_once_and_the_page_says_so(told):
    told.on_the_page("Europe").tap("Europe/Berlin")
    assert told.face.asks() == [("zone.set", {"name": "Europe/Berlin"})]
    assert (told.page, told.shows["zoning"]) == ("zone", "Berlin")
    assert told.standing == ("America/Chicago", "Chicago", "UTC−6"), "nothing is changed until the app says so"
    told.tap("Europe/London").tap("Europe/Berlin")
    told.face.back()
    told.tap("Asia")
    assert told.face.asks() == [], "while the app has not answered no other is asked for"


def test_when_the_app_says_it_is_set_general_is_back_and_its_row_says_the_new_zone(told):
    told.on_the_page("Europe").tap("Europe/Berlin").face.asks()
    told.on("zone.changed", zone="Europe/Berlin", offset=60)
    assert (told.page, told.shows["zoning"], told.shows["places"]) == ("general", "", [])
    assert told.standing == ("Europe/Berlin", "Berlin", "UTC+1")
    assert ("zone.set", {"name": "Europe/Berlin"}) not in told.face.asks()
    told.face.open_zone()
    assert told.rows == ["Africa", "Americas", "Asia", "Europe (chosen)", "Pacific Ocean", "UTC"]


def test_a_zone_the_app_refuses_is_said_why_and_another_can_be_tapped(told):
    told.on_the_page("Europe").tap("Europe/Berlin").on("zone.refused", name="Europe/Berlin", why="That time zone could not be set.")
    shown = told.shows
    assert (told.page, shown["region"], shown["zoning"]) == ("zone", "Europe", "")
    assert shown["zoneWhy"] == "That time zone could not be set", "a line of a page, without the sentence's full stop"
    assert told.standing == ("America/Chicago", "Chicago", "UTC−6")
    told.face.asks()
    assert told.tap("Europe/London").face.asks() == [("zone.set", {"name": "Europe/London"})]
    assert told.shows["zoneWhy"] == "", "what was said of the one before is gone"
    told.on("zone.refused", name="Europe/London")
    assert told.shows["zoneWhy"] == ZONE_NOT_SET, "refused with no reason given"


def test_a_zone_of_which_the_app_says_nothing_counts_as_not_set_after_ten_seconds(told):
    """A page that waited for ever would take no tap for ever."""
    told.on_the_page("Europe").tap("Europe/Berlin")
    assert told.wait(ZONE_SET_WITHIN_S - 1).shows["zoning"] == "Berlin"
    shown = told.wait(1).shows
    assert (shown["page"], shown["zoning"], shown["zoneWhy"]) == ("zone", "", ZONE_NOT_SET)
    told.face.asks()
    assert told.tap("Europe/Berlin").face.asks() == [("zone.set", {"name": "Europe/Berlin"})]
    # An answer that comes late after all, with nothing waited for any more: the zone is said, and the page stays.
    told.wait(ZONE_SET_WITHIN_S).on("zone.changed", zone="Europe/Berlin", offset=60)
    assert (told.page, told.standing[1]) == ("zone", "Berlin")
    assert told.rows == ["Berlin UTC+1 (chosen)", "London UTC"]


def test_the_zone_the_board_is_in_already_is_asked_for_like_any_other(told):
    """What the app says of it is what takes the page back to General."""
    told.on_the_page("America").tap("America/Chicago")
    assert told.face.asks() == [("zone.set", {"name": "America/Chicago"})]
    assert told.on("zone.changed", zone="America/Chicago", offset=-360).page == "general"


def test_utc_stands_with_the_regions_and_is_a_zone_itself(told):
    told.on_the_page().tap("UTC")
    assert told.face.asks() == [("zone.set", {"name": "UTC"})] and told.shows["region"] == ""
    told.on("zone.changed", zone="UTC", offset=0)
    assert told.standing == ("UTC", "UTC", "UTC")
    told.face.open_zone()
    assert told.rows[-1] == "UTC (chosen)" and not any("(chosen)" in row for row in told.rows[:-1])


def test_a_row_that_is_not_listed_means_nothing(told):
    told.on_the_page().tap("US").tap("Etc").tap("US/Central").tap("")
    assert (told.page, told.shows["region"], told.face.asks()) == ("zone", "", [])
    told.tap("Europe").tap("America/Chicago")
    assert (told.shows["region"], told.face.asks()) == ("Europe", []), "a place of another region than the one that is listed"
    told.face.back()
    told.face.back()
    told.tap("Europe")
    assert told.page == "general", "and nothing of the page off the page"


def test_back_goes_from_the_places_to_the_regions_and_from_them_to_general(told):
    told.on_the_page("Asia")
    told.face.back()
    assert (told.page, told.shows["region"], len(told.rows)) == ("zone", "", 6)
    told.face.back()
    assert told.page == "general"
    told.face.back()
    assert told.page == "settings"


def test_a_zone_set_by_other_means_is_said_where_it_is_shown_and_takes_the_page_nowhere(told):
    """The app says "zone.changed" whoever changed it."""
    told.face.open("general")
    assert told.on("zone.changed", zone="Asia/Kolkata", offset=330).standing == ("Asia/Kolkata", "Kolkata", "UTC+5:30")
    assert told.page == "general"
    told.on_the_page("Asia").on("zone.changed", zone="Europe/London", offset=0)
    assert (told.page, told.shows["region"], told.rows) == ("zone", "Asia", ["Kolkata UTC+5:30"])


def test_the_zones_said_again_bring_the_list_up_to_date_where_it_is(told):
    """In March an hour goes: the app says how far each is from UTC at each look."""
    told.on_the_page("Europe")
    told.on("zone.zones", zone="America/Chicago", offset=-300, zones=[["Europe/Berlin", 120], ["Europe/Paris", 120], ["America/Chicago", -300]])
    assert (told.shows["region"], told.rows) == ("Europe", ["Berlin UTC+2", "Paris UTC+2"])
    assert told.standing == ("America/Chicago", "Chicago", "UTC−5")
    # The region that was listed is no longer there: the regions. And with none at all, General.
    told.on("zone.zones", zone="America/Chicago", offset=-300, zones=[["America/Chicago", -300]])
    assert (told.page, told.shows["region"], told.rows) == ("zone", "", ["Americas (chosen)"])
    assert told.on("zone.zones", zone="America/Chicago", zones=[]).page == "general"


def test_zones_named_without_how_far_they_are_are_listed_without_it():
    told = Told(zones={"zone": "Europe/Berlin", "zones": ["Europe/Berlin", "Europe/London"]}).on_the_page("Europe")
    assert told.rows == ["Berlin (chosen)", "London"] and told.standing == ("Europe/Berlin", "Berlin", "")


def test_the_list_is_another_one_whenever_it_changes(told):
    """screen.py sets on the face what is not what it shows already, and tells by comparing."""
    regions = told.on_the_page().shows["places"]
    assert told.shows["places"] is regions, "and the same one while nothing changes: it is not made four times a second"
    places = told.tap("Europe").shows["places"]
    assert places is not regions and regions[0]["says"] == "Africa", "what was shown before is as it was"
    assert told.tap("Europe/Berlin").on("zone.refused").shows["places"] is not places


def test_the_page_closes_as_the_others_do_and_takes_what_it_showed_with_it(told):
    assert told.on_the_page("Europe").wait(PAGE_STAYS_S - 1).page == "zone"
    told.face.touched()                 # the list was moved
    assert told.wait(PAGE_STAYS_S - 1).page == "zone"
    assert told.wait(1).page == ""
    assert (told.shows["region"], told.shows["places"], told.shows["zoneWhy"]) == ("", [], "")
    assert told.on_the_page().rows[0] == "Africa", "opened again, it begins with the regions"
    assert told.on("listener.state", state="listening").on("listener.wake").page == "", "and the wake phrase closes it"
    assert told.standing == ("America/Chicago", "Chicago", "UTC−6")


def test_a_zone_that_was_asked_for_is_set_though_the_page_was_closed_meanwhile(told):
    told.on_the_page("Europe").tap("Europe/Berlin").on("listener.state", state="listening").on("listener.wake")
    assert told.page == "" and told.shows["zoning"] == ""
    assert told.on("zone.changed", zone="Europe/Berlin", offset=60).page == "", "no page is opened for it"
    assert told.standing == ("Europe/Berlin", "Berlin", "UTC+1")


@pytest.mark.parametrize("event", ["sleep.begin", "shutdown.tick"])
def test_there_is_no_zones_page_while_she_sleeps_or_shuts_down(told, event):
    told.on_the_page().on(event, secs_left=10, of=10)
    assert told.page == ""
    told.face.open("zone")
    assert told.page == ""


# --- The first setup ---------------------------------------------------------------------

def test_the_setup_asks_for_the_zones_as_it_begins(new):
    """So that they are there when the names are typed. Nothing is asked twice for it: General, which the
    setup's first page is, asks."""
    started = Face(setup=True)
    started.on("boot.complete")
    started.on("wifi.networks", networks=[], cable=True)      # on a cable: the setup begins with the names
    assert LOOK in started.asks()


def test_after_the_names_the_setup_shows_the_zone_the_board_has_to_be_kept_or_changed(new):
    shown = named(new).shows
    assert (shown["page"], shown["setup"], shown["offered"]) == ("zone", True, True)
    assert new.standing == ("America/Chicago", "Chicago", "UTC−6") and shown["places"] == []
    new.tap("America").tap("Europe")
    assert new.shows["region"] == "", "there is no list to tap while it is offered"


def test_kept_the_setup_goes_on_to_the_passcode_and_the_app_is_asked_for_no_zone(new):
    named(new).face.keep_zone()
    assert (new.page, new.shows["setup"]) == ("security", True)
    assert new.face.asks() == [("security.look", {})]


def test_another_is_chosen_from_the_list_and_the_setup_goes_on_when_the_app_says_it_is_set(new):
    named(new).face.choose_another_zone()
    assert (new.shows["offered"], new.rows[1]) == (False, "Americas (chosen)")
    new.tap("Europe").tap("Europe/Berlin")
    assert new.face.asks() == [("zone.set", {"name": "Europe/Berlin"})] and new.page == "zone"
    new.on("zone.changed", zone="Europe/Berlin", offset=60)
    assert (new.page, new.shows["setup"]) == ("security", True)
    assert new.standing == ("Europe/Berlin", "Berlin", "UTC+1")


def test_in_the_setup_back_goes_from_the_places_to_the_regions_and_from_them_to_what_was_offered(new):
    named(new).face.choose_another_zone()
    new.tap("Asia").face.back()
    assert (new.page, new.shows["region"], new.shows["offered"]) == ("zone", "", False)
    new.face.back()
    assert (new.page, new.shows["offered"], new.shows["places"]) == ("zone", True, [])
    new.face.back()
    assert (new.page, new.shows["offered"]) == ("zone", True), "and no further: the names are behind it"


def test_a_zone_that_is_refused_in_the_setup_leaves_the_one_the_board_has_to_be_kept(new):
    named(new).face.choose_another_zone()
    new.tap("Europe").tap("Europe/Berlin").on("zone.refused", name="Europe/Berlin", why="That time zone could not be set.")
    assert (new.page, new.shows["zoneWhy"]) == ("zone", "That time zone could not be set")
    new.face.back()
    new.face.back()
    new.face.keep_zone()
    assert new.page == "security" and new.standing[0] == "America/Chicago"


def test_a_setup_in_which_the_app_says_no_zones_goes_from_the_names_to_the_passcode():
    """As it did before there was a zone to set: nothing waits for a part of the app that is not there."""
    new = named(Told(zones=None, setup=True))
    assert (new.page, new.shows["setup"]) == ("security", True)
    new.face.keep_zone()
    new.face.choose_another_zone()
    assert new.page == "security"


def test_with_zones_to_choose_from_and_none_in_force_the_setup_lists_them_and_can_be_gone_on_from():
    new = named(Told(zones={"zone": "", "zones": ZONES}, setup=True))
    shown = new.shows
    assert (shown["page"], shown["offered"], len(shown["places"])) == ("zone", False, 6)
    new.face.back()
    assert (new.page, new.shows["offered"]) == ("zone", False), "there is nothing to go back to"
    new.face.go_on()
    assert new.page == "security"


def test_the_setups_zone_waits_for_the_user_and_is_not_lost_to_the_wake_phrase(new):
    named(new)
    assert new.wait(PAGE_STAYS_S * 10).page == "zone"
    assert new.on("listener.state", state="listening").on("listener.wake").page == "zone" and new.shows["offered"] is True


def test_the_taps_of_the_setups_zone_mean_nothing_in_the_settings(told):
    told.on_the_page()
    told.face.keep_zone()
    told.face.choose_another_zone()
    assert (told.page, told.shows["offered"], len(told.rows), told.face.asks()) == ("zone", False, 6, [])
    new = Told(setup=True)
    new.face.open_zone()
    assert new.page == "general" and new.shows["naming"] is True, "and General's row opens nothing in the setup"
