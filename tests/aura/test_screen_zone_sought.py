"""A place looked for by its name on the time zone's page (aura/screen/face.py).

The user, 16 December, asked what the long lists of the time zone's page should have (the Americas have 144
places): "A typed search with the panel's keyboard". A control beside the one that goes back brings the keys
up; what is typed is held against every place of every region; the key that enters lists those that have it,
and a tap on one asks the app for it as a tap in a region's list does.

Here the app's part is what the tests say in its place ("zone.zones", "zone.changed", "zone.refused"). No Qt:
ZonePage.qml draws what this works out, and tests/ui/ draws it and taps it.
"""
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "aura"))

from screen.face import PAGE_STAYS_S, PLACE_TYPED_AT_MOST, ZONE_NOT_SET, ZONE_SET_WITHIN_S, Face, spelled      # noqa: E402

# What the app says there is, in no order. The last four are names the page does not list: the ones of
# before, "Etc", and a zone of no region.
ZONES = [["Europe/London", 0], ["America/Chicago", -360], ["Asia/Kolkata", 330], ["UTC", 0], ["Europe/Berlin", 60],
         ["America/Argentina/Buenos_Aires", -180], ["Pacific/Auckland", 780], ["America/St_Johns", -210],
         ["Africa/Cairo", 120], ["America/New_York", -300], ["America/Port-au-Prince", -300], ["Asia/Ho_Chi_Minh", 420],
         ["America/North_Dakota/New_Salem", -360], ["Australia/Sydney", 660], ["Canada/Newfoundland", -210],
         ["US/Central", -360], ["Etc/GMT+6", -360], ["Cuba", -300]]
CHICAGO = {"zone": "America/Chicago", "offset": -360, "zones": ZONES}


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

    def seeking(self, typed=None, listed=False):
        """The keys brought up, something typed, and the key that enters tapped."""
        self.face.seek_place()
        if typed is not None:
            self.face.type_place(typed)
        if listed:
            self.face.list_found()
        return self

    @property
    def shows(self):
        return self.face.shows()

    @property
    def sought(self):
        shown = self.shows
        return shown["seek"], shown["sought"], shown["found"], shown["foundSays"]

    @property
    def rows(self):
        """The list, as it is read: what each row says, its detail, and a mark for the chosen one."""
        return [" ".join(filter(None, (row["says"], row["detail"], "(chosen)" if row["chosen"] else ""))) for row in self.shows["places"]]


@pytest.fixture
def told():
    return Told()


def test_nothing_is_looked_for_until_the_control_is_tapped(told):
    assert told.on_the_page().sought == ("", "", 0, "")


def test_the_control_brings_the_keys_up_with_nothing_typed_from_the_regions_and_from_a_regions_places(told):
    assert told.on_the_page().seeking().sought == ("typing", "", 0, "Type a place's name")
    assert Told().on_the_page("America").seeking().sought == ("typing", "", 0, "Type a place's name")
    assert told.face.asks() == [], "the app is asked nothing for it"


def test_as_it_is_typed_the_page_says_how_many_places_have_it_and_names_the_one_that_is_alone(told):
    told.on_the_page().seeking("n")
    assert told.sought == ("typing", "n", 10, "10 places"), "of every region"
    told.face.type_place("new")
    assert told.sought == ("typing", "new", 2, "2 places"), "New York, and New Salem in North Dakota"
    told.face.type_place("new y")
    assert told.sought == ("typing", "new y", 1, "New York")
    told.face.type_place("new yx")
    assert told.sought == ("typing", "new yx", 0, "No place of that name")
    told.face.type_place("")
    assert told.sought == ("typing", "", 0, "Type a place's name")


def test_the_key_that_enters_lists_them_with_how_far_each_is_and_the_boards_own_marked(told):
    told.on_the_page().seeking("c", listed=True)
    assert told.sought == ("found", "c", 6, '6 places with "c"')
    assert told.rows == ["Cairo UTC+2", "Chicago UTC−6 (chosen)", "Ho Chi Minh UTC+7", "Auckland UTC+13",
                         "Port-au-Prince UTC−5", "UTC"]
    assert told.seeking("auck", listed=True).sought[0] == "found", "the control does nothing over that list"
    assert Told().on_the_page().seeking("chic", listed=True).sought == ("found", "chic", 1, '1 place with "chic"')


def test_those_that_begin_with_what_was_typed_come_first_then_those_a_word_of_which_does_then_the_others(told):
    told.on_the_page().seeking("s", listed=True)
    assert told.rows[:2] == ["St Johns UTC−3:30", "Sydney UTC+11"], "they begin with it"
    assert told.rows[2:] == ["New Salem, North Dakota UTC−6", "Buenos Aires, Argentina UTC−3"], "a word of it does; it is in it"
    assert Told().on_the_page().seeking("a", listed=True).rows == [
        "Auckland UTC+13", "Buenos Aires, Argentina UTC−3", "Port-au-Prince UTC−5",
        "Cairo UTC+2", "Chicago UTC−6 (chosen)", "Kolkata UTC+5:30", "New Salem, North Dakota UTC−6"], "each kind by name"


def test_a_name_is_found_however_it_is_typed_by_its_letters_and_digits_alone(told):
    told.on_the_page().seeking()
    for typed, found in (("PORT AU", "Port-au-Prince"), ("port-au-prince", "Port-au-Prince"), ("st. johns", "St Johns"),
                         ("  buenos   aires ", "Buenos Aires, Argentina"), ("Aires Argentina", "Buenos Aires, Argentina"),
                         ("ho chi", "Ho Chi Minh"), ("kolk", "Kolkata"), ("utc", "UTC")):
        told.face.type_place(typed)
        assert told.sought[2:] == (1, found), typed
    assert spelled("Port-au-Prince") == "port au prince" and spelled(" St.  John's ") == "st john s" and spelled("--") == ""


def test_names_the_page_does_not_list_are_not_found(told):
    told.on_the_page().seeking("central")
    assert told.sought[2] == 0, "US/Central is a name of before"
    told.face.type_place("cuba")
    assert told.sought[2] == 0
    told.face.type_place("gmt")
    assert told.sought[2] == 0


def test_no_more_of_what_is_typed_is_taken_than_a_name_is_long(told):
    told.on_the_page().seeking("a" * 200)
    assert told.shows["sought"] == "a" * PLACE_TYPED_AT_MOST


def test_the_key_that_enters_does_nothing_while_no_place_has_what_was_typed(told):
    told.on_the_page().seeking(listed=True)
    assert told.sought[0] == "typing", "nothing typed"
    told.face.type_place("zz")
    told.face.list_found()
    assert told.sought == ("typing", "zz", 0, "No place of that name")


def test_a_tap_on_a_place_that_was_found_asks_the_app_for_it_and_what_the_app_says_takes_the_page_on(told):
    told.on_the_page().seeking("auck", listed=True).face.choose_place("Pacific/Auckland")
    assert told.face.asks() == [("zone.set", {"name": "Pacific/Auckland"})]
    assert told.shows["zoning"] == "Auckland" and told.shows["seek"] == "found" and told.shows["region"] == ""
    told.on("zone.changed", zone="Pacific/Auckland", offset=780, asked=True)
    assert told.shows["page"] == "general" and told.shows["zoneIs"] == "Auckland" and told.sought == ("", "", 0, "")


def test_a_place_the_app_does_not_set_leaves_the_list_of_those_found_with_why(told):
    told.on_the_page().seeking("new", listed=True).face.choose_place("America/New_York")
    told.on("zone.refused", why="The clock could not be set.")
    assert (told.shows["zoning"], told.shows["zoneWhy"], told.shows["seek"]) == ("", "The clock could not be set", "found")
    assert told.rows == ["New Salem, North Dakota UTC−6", "New York UTC−5"]
    told.face.choose_place("America/New_York")
    told.face.asks()
    assert told.wait(ZONE_SET_WITHIN_S).shows["zoneWhy"] == ZONE_NOT_SET and told.shows["seek"] == "found"


def test_while_the_keys_are_up_there_is_no_list_to_tap(told):
    told.on_the_page().seeking("chic")
    told.face.choose_place("America")
    told.face.choose_place("America/Chicago")
    assert told.face.asks() == [] and told.shows["region"] == "" and told.sought[0] == "typing"


def test_back_goes_from_those_found_to_the_keys_with_what_was_typed_and_from_them_to_the_list_that_was_there(told):
    told.on_the_page("America").seeking("new", listed=True)
    told.face.back()
    assert told.sought == ("typing", "new", 2, "2 places") and told.shows["page"] == "zone"
    told.face.back()
    assert told.sought == ("", "", 0, "")
    assert told.shows["region"] == "America" and "Chicago UTC−6 (chosen)" in told.rows, "the Americas' places, as before"
    told.face.back()
    assert told.shows["region"] == "" and told.shows["page"] == "zone"
    told.face.back()
    assert told.shows["page"] == "general"


def test_typing_keeps_the_page_and_closed_it_has_nothing_of_what_was_looked_for(told):
    told.on_the_page().seeking()
    for typed in ("n", "ne", "new"):
        told.wait(PAGE_STAYS_S - 1).face.type_place(typed)
    assert told.shows["page"] == "zone" and told.sought[1] == "new"
    told.wait(PAGE_STAYS_S)
    assert told.shows["page"] == "" and told.sought == ("", "", 0, "")
    assert told.on_the_page().sought == ("", "", 0, ""), "opened again, the regions"


def test_zones_said_anew_while_a_place_is_looked_for_are_what_is_then_found(told):
    told.on_the_page().seeking("new", listed=True)
    told.on("zone.zones", zone="America/Chicago", offset=-360, zones=[["America/Chicago", -360], ["America/New_York", -300]])
    assert told.sought == ("found", "new", 1, '1 place with "new"') and told.rows == ["New York UTC−5"]
    told.on("zone.zones", zone="America/Chicago", offset=-360, zones=[["America/Chicago", -360]])
    assert told.sought == ("typing", "new", 0, "No place of that name"), "none of them is there any more: the keys"


def test_in_the_first_setup_a_place_is_looked_for_from_the_regions_and_not_from_the_zone_that_is_offered():
    new = Told(setup=True)
    new.face.use_puck_name("kitchen")
    new.face.use_user_name("Elena Marsh")          # the two names typed, which is where the time zone comes
    new.face.asks()
    assert (new.shows["page"], new.shows["offered"]) == ("zone", True)
    assert new.seeking("new").sought == ("", "", 0, ""), "the zone the board has is offered: there is no such control"
    new.face.choose_another_zone()
    new.seeking("new y", listed=True).face.choose_place("America/New_York")
    assert ("zone.set", {"name": "America/New_York"}) in new.face.asks()


def test_where_the_app_has_said_no_zones_nothing_is_looked_for():
    none = Told(zones=None)
    none.face.open("zone")
    assert none.seeking("new").sought == ("", "", 0, "")
