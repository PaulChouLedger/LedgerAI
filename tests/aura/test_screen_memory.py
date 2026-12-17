"""What she keeps of what the user told her of himself, on the face (aura/screen/face.py): the settings'
row, and the page that lists it by section, forgets a thing or all of them, and switches the keeping off.

The lead's task of 15 December, 16:36: "A page in the settings for it: what she has kept, by section, each
thing with a way to forget it; a way to forget all of it (asked twice, as the reset is); and the setting,
on or off." The app keeps the things (llm/told.py) and says which there are; the face lists them, asks for
what is tapped and shows what the app says is kept then. Here the app's part is what the tests say in its
place, in the words the page was built to ("told.listed"). No Qt: MemoryPage.qml draws what this works
out, and tests/ui/ draws it and taps it.

Everything "kept" here is made up.
"""
import re
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "aura"))

from screen.face import NOT_CHANGED, NOT_FORGOTTEN, PAGE_STAYS_S, TOLD_WITHIN_S, Face, told_day      # noqa: E402

PORK = {"id": 7, "said": "I do not eat pork.", "when": "2026-12-15", "limit": True}
TABLETS = {"id": 9, "said": "I take my tablets at eight in the morning.", "when": "2026-12-15", "limit": False}
NUTS = {"id": 4, "said": "I am allergic to hazelnuts.", "when": "2026-12-14", "limit": True}
RUTH = {"id": 2, "said": "My sister is called Ruth.", "when": "2026-12-12", "limit": False}
LOOK = ("told.look", {})


def kept(*things, on=True):
    """What the app says is kept: the store's sections, three of them here, one of which has nothing."""
    health = [thing for thing in things if thing in (NUTS, PORK, TABLETS)]
    return {"on": on, "sections": [{"key": "people", "name": "People and animals", "things": [t for t in things if t is RUTH]},
                                   {"key": "work", "name": "Work and routines", "things": []},
                                   {"key": "health", "name": "Health and food", "things": health}]}


ALL = kept(RUTH, NUTS, PORK, TABLETS)


class Told:
    """A face that has started, a clock the test moves, and what the face asked of the app."""

    def __init__(self, said=ALL, **face):
        self.now = 1000.0
        self.face = Face(now=lambda: self.now, **face)
        self.face.on("boot.complete")
        self.face.on("wifi.networks", networks=[], cable=True)      # on a network: the Wi-Fi page does not open by itself
        if said:
            self.face.on("told.listed", **said)
        self.face.asks()

    def on(self, event, **said):
        self.face.on(event, **said)
        return self

    def wait(self, seconds):
        self.now += seconds
        self.face.tick()
        return self

    def on_the_page(self, section="", thing=0):
        """The memory's page, opened as the user opens it, a section tapped and a thing in it; what was
        asked so far is put aside."""
        self.face.open("settings")
        self.face.open_memory()
        if section:
            self.face.choose_thing(section)
        if thing:
            self.face.choose_thing(str(thing))
        self.face.asks()
        return self

    def tap(self, name):
        self.face.choose_thing(str(name))
        return self

    @property
    def shows(self):
        return self.face.shows()

    @property
    def page(self):
        return self.face.shows()["page"]

    @property
    def rows(self):
        return [(row["name"], row["says"], row["detail"]) for row in self.shows["things"]]


@pytest.fixture
def told():
    return Told()


# --- The settings' row ------------------------------------------------------------------

def test_until_the_app_says_what_she_keeps_there_is_no_row_and_no_page():
    """An app that has no such part says nothing: the settings are as they were, and nothing opens."""
    silent = Told(said=None)
    assert silent.shows["remembers"] is False and silent.shows["told"] == 0
    silent.face.open("settings")
    silent.face.open_memory()
    assert silent.page == "settings"
    silent.face.open("memory")
    assert silent.page == "settings"


def test_she_asks_what_is_kept_when_she_has_started_and_when_the_settings_are_opened():
    """So the row is there, with how many things, when the settings are looked at."""
    face = Face()
    face.on("boot.complete")
    assert LOOK in face.asks()
    face.on("wifi.networks", networks=[], cable=True)
    face.asks()
    face.open("settings")
    assert LOOK in face.asks()


def test_told_what_is_kept_the_settings_have_a_row_that_says_how_many_things(told):
    shown = told.shows
    assert (shown["remembers"], shown["keeping"], shown["told"]) == (True, True, 4)
    assert told.on("told.listed", **kept(RUTH, on=False)).shows["keeping"] is False and told.shows["told"] == 1
    assert told.on("told.listed", **kept()).shows["told"] == 0 and told.shows["remembers"] is True, "nothing kept: still a row"


def test_the_row_opens_the_page_which_asks_again_and_goes_back_to_the_settings(told):
    told.face.open("settings")
    told.face.asks()
    told.face.open_memory()
    assert told.page == "memory" and told.face.asks() == [LOOK]
    told.face.back()
    assert told.page == "settings"


def test_the_page_opens_from_the_settings_alone(told):
    told.face.open_memory()
    assert told.page == ""
    told.face.open("settings")
    told.face.open("general")
    told.face.open_memory()
    assert told.page == "general"


# --- The sections, and a section's things -----------------------------------------------

def test_the_page_lists_the_sections_that_have_something_with_how_many(told):
    """In the store's order. A section with nothing in it is not listed."""
    assert told.on_the_page().rows == [("people", "People and animals", "1 thing"), ("health", "Health and food", "3 things")]
    shown = told.shows
    assert all(row["opens"] and not row["limit"] and not row["going"] for row in shown["things"])
    assert (shown["folder"], shown["folderIs"], shown["toldSays"]) == ("", "", "What you have told Aura about yourself")


def test_a_section_lists_its_things_the_newest_first_in_his_own_words_with_the_day(told):
    assert told.on_the_page("health").rows == [("9", TABLETS["said"], "15 December 2026"), ("7", PORK["said"], "15 December 2026"),
                                               ("4", NUTS["said"], "14 December 2026")]
    shown = told.shows
    assert [row["limit"] for row in shown["things"]] == [False, True, True], "a thing he cannot have is marked"
    assert not any(row["opens"] for row in shown["things"])
    assert (shown["folder"], shown["folderIs"], shown["toldSays"]) == ("health", "Health and food", "3 things")
    assert told.face.asks() == [], "nothing is asked of the app for it"


def test_back_goes_from_a_section_to_the_sections_and_from_them_to_the_settings(told):
    told.on_the_page("health").face.back()
    assert (told.page, told.shows["folder"]) == ("memory", "") and len(told.rows) == 2
    told.face.back()
    assert told.page == "settings"


def test_a_day_is_written_as_it_is_said():
    assert told_day("2026-12-05") == "5 December 2026" and told_day("2027-01-31") == "31 January 2027"
    assert told_day("") == "" and told_day("yesterday") == "yesterday", "what is no day is shown as it is"


def test_what_is_listed_is_a_new_list_each_time_so_that_the_screen_sees_it(told):
    before = told.on_the_page("health").shows["things"]
    told.on("told.listed", **ALL)
    assert told.shows["things"] == before and told.shows["things"] is not before


# --- One thing is forgotten -------------------------------------------------------------

def test_a_tap_on_a_thing_shows_it_alone_and_forgets_nothing(told):
    shown = told.on_the_page("health").tap(7).shows
    assert (shown["thing"], shown["thingSays"], shown["thingTold"], shown["thingLimit"]) == \
        ("7", "I do not eat pork.", "Told on 15 December 2026", True)
    assert told.face.asks() == []
    told.face.back()
    assert (told.shows["thing"], told.shows["folder"]) == ("", "health") and told.face.asks() == [], "back: it is kept"


def test_forget_this_asks_the_app_and_the_row_is_dimmed_until_it_answers(told):
    told.on_the_page("health", 7).face.forget_thing()
    assert told.face.asks() == [("told.forget", {"id": 7})], "by the number the app gave it"
    shown = told.shows
    assert (shown["thing"], shown["folder"], shown["toldSays"]) == ("", "health", "Forgetting 1 thing")
    assert [row["going"] for row in shown["things"]] == [False, True, False]
    assert shown["told"] == 4, "the face takes nothing off itself"
    told.tap(7)
    assert told.shows["thing"] == "", "a row that is on its way out takes no tap"
    told.on("told.listed", **kept(RUTH, NUTS, TABLETS))
    assert [name for name, _says, _day in told.rows] == ["9", "4"] and told.shows["toldSays"] == "2 things"
    assert told.shows["told"] == 3


def test_the_last_thing_of_a_section_forgotten_the_sections_are_shown(told):
    told.on_the_page("people", 2).face.forget_thing()
    told.on("told.listed", **kept(NUTS, PORK, TABLETS))
    assert told.shows["folder"] == "" and told.rows == [("health", "Health and food", "3 things")]


def test_an_app_that_says_nothing_has_not_forgotten_it_and_the_page_says_so(told):
    told.on_the_page("health", 7).face.forget_thing()
    assert told.wait(TOLD_WITHIN_S - 0.5).shows["toldSays"] == "Forgetting 1 thing"
    shown = told.wait(0.5).shows
    assert shown["toldWhy"] == NOT_FORGOTTEN and not any(row["going"] for row in shown["things"])
    assert told.tap(7).shows["thing"] == "7" and told.shows["toldWhy"] == "", "and it can be tried again"


def test_a_thing_forgotten_by_voice_while_it_is_shown_alone_is_shown_no_longer(told):
    """She says what is kept whenever it changes: "Forget that I don't eat pork." while the page has it."""
    told.on_the_page("health", 7).on("told.listed", **kept(RUTH, NUTS, TABLETS))
    assert (told.shows["thing"], told.shows["folder"]) == ("", "health")
    told.face.forget_thing()
    assert told.face.asks() == [], "there is nothing to forget any more"


def test_forget_does_nothing_where_no_thing_is_shown_alone(told):
    told.on_the_page("health").face.forget_thing()
    told.face.back()
    told.face.forget_thing()
    assert told.face.asks() == [] and told.shows["told"] == 4


# --- Everything is forgotten, asked twice -----------------------------------------------

def test_forget_everything_asks_first_and_only_the_control_that_is_held_does_it(told):
    told.on_the_page().face.ask_about_everything()
    assert told.shows["everything"] is True and told.face.asks() == [], "the tap forgets nothing: the page says what goes"
    told.face.forget_everything()
    assert told.face.asks() == [("told.forget_all", {})]
    shown = told.shows
    assert shown["everything"] is False and shown["toldSays"] == "Forgetting everything"
    assert all(row["going"] for row in shown["things"]), "each section is on its way out"
    shown = told.on("told.listed", **kept()).shows
    assert (shown["told"], shown["things"], shown["toldSays"]) == (0, [], "What you tell Aura about yourself is kept here")
    assert told.page == "memory", "the page stays, with the switch"


def test_back_from_the_question_forgets_nothing(told):
    told.on_the_page().face.ask_about_everything()
    told.face.back()
    assert (told.page, told.shows["everything"]) == ("memory", False) and told.face.asks() == []
    told.face.forget_everything()
    assert told.face.asks() == [], "held where nothing was asked: nothing"


def test_everything_is_asked_about_from_the_sections_alone_and_only_with_something_kept(told):
    told.on_the_page("health").face.ask_about_everything()
    assert told.shows["everything"] is False
    nothing = Told(said=kept()).on_the_page()
    nothing.face.ask_about_everything()
    assert nothing.shows["everything"] is False


def test_everything_not_forgotten_within_six_seconds_is_said_so(told):
    told.on_the_page().face.ask_about_everything()
    told.face.forget_everything()
    shown = told.wait(TOLD_WITHIN_S).shows
    assert shown["toldWhy"] == NOT_FORGOTTEN and not any(row["going"] for row in shown["things"]) and shown["told"] == 4


# --- The setting ------------------------------------------------------------------------

def test_the_switch_moves_under_the_finger_and_asks_the_app_for_what_it_then_shows(told):
    """The user, 16 December, asked whether it should move at once when tapped: yes. Until then it moved
    when the app had answered, and an app that was slow made the tap look as if it had not been taken."""
    told.on_the_page().face.keep_told()
    assert told.face.asks() == [("told.keep", {"on": False})]
    assert told.shows["keeping"] is False and told.shows["toldSays"] == "Nothing new is kept, and this is still used", \
        "at once, before the app has said anything"
    shown = told.on("told.listed", **kept(RUTH, NUTS, PORK, TABLETS, on=False)).shows
    assert shown["keeping"] is False and len(shown["things"]) == 2, "what is kept is still there"
    shown = told.wait(TOLD_WITHIN_S).shows
    assert shown["keeping"] is False and shown["toldWhy"] == "", "the app has answered: nothing goes back"
    told.face.keep_told()
    assert told.face.asks() == [("told.keep", {"on": True})] and told.shows["keeping"] is True


def test_a_switch_the_app_says_nothing_of_goes_back_after_six_seconds_and_the_page_says_so(told):
    told.on_the_page().face.keep_told()
    assert told.wait(TOLD_WITHIN_S - 0.1).shows["keeping"] is False and told.shows["toldWhy"] == ""
    shown = told.wait(0.1).shows
    assert (shown["keeping"], shown["toldWhy"]) == (True, NOT_CHANGED)
    assert shown["toldSays"] == "What you have told Aura about yourself"
    told.face.asks()
    told.face.keep_told()
    assert told.face.asks() == [("told.keep", {"on": False})] and told.shows["toldWhy"] == "", "tapped again, it is asked again"


def test_the_setting_is_what_the_app_says_whatever_the_switch_was_put_at(told):
    told.on_the_page().face.keep_told()
    shown = told.on("told.listed", **ALL).shows             # the app: she still keeps what she is told
    assert shown["keeping"] is True and shown["toldWhy"] == ""
    assert told.wait(TOLD_WITHIN_S).shows["toldWhy"] == "", "and that was its answer: nothing is waited for"


def test_tapped_twice_before_the_app_answers_the_switch_is_back_and_the_app_was_asked_for_each(told):
    told.on_the_page().face.keep_told()
    told.face.keep_told()
    assert told.face.asks() == [("told.keep", {"on": False}), ("told.keep", {"on": True})] and told.shows["keeping"] is True
    shown = told.wait(TOLD_WITHIN_S).shows
    assert (shown["keeping"], shown["toldWhy"]) == (True, ""), "it is where the app last said: nothing went back"


def test_switched_off_with_nothing_kept_the_page_says_that_nothing_is():
    off = Told(said=kept(on=False)).on_the_page()
    assert off.shows["toldSays"] == "Nothing is kept" and off.shows["things"] == []


def test_the_switch_is_on_the_sections_alone(told):
    told.on_the_page("health").face.keep_told()
    told.tap(7).face.keep_told()
    assert told.face.asks() == []


# --- The page among the others ----------------------------------------------------------

def test_the_page_closes_by_itself_and_a_tap_on_it_keeps_it(told):
    told.on_the_page("health")
    assert told.wait(PAGE_STAYS_S - 1).page == "memory"
    told.tap(7)
    assert told.wait(PAGE_STAYS_S - 1).page == "memory"
    assert told.wait(1).page == ""
    told.on_the_page()
    assert (told.shows["folder"], told.shows["thing"], told.shows["everything"]) == ("", "", False), "opened anew at the sections"


def test_closed_the_page_has_none_of_his_words(told):
    """What he said is on the face only while the page shows it."""
    told.on_the_page("health", 7).wait(PAGE_STAYS_S)
    shown = told.shows
    assert (shown["page"], shown["things"], shown["thingSays"], shown["thingTold"]) == ("", [], "", "")


def test_what_was_asked_to_be_forgotten_goes_though_the_page_is_closed(told):
    told.on_the_page("health", 7).face.forget_thing()
    told.face.asks()
    told.wait(PAGE_STAYS_S).on_the_page("health")
    assert not any(row["going"] for row in told.shows["things"]) and told.shows["toldWhy"] == ""


def test_while_she_is_locked_there_is_no_such_page():
    locked = Told()
    locked.on("lock.state", locked=True, asked=True, by="voice", passcode=True, voice=True, text="", refused=False)
    assert locked.shows["mode"] == "locked"
    locked.face.open("memory")
    locked.face.open_memory()
    assert locked.page == ""


def test_what_the_app_says_is_taken_as_it_is_whatever_is_missing(told):
    """A thing without a day or a word of whether it is a limit, a section without things, no setting."""
    shown = told.on("told.listed", sections=[{"key": "other", "name": "Other things", "things": [{"id": "12", "said": "I sing."}]},
                                             {"key": "me", "name": "About me"}]).on_the_page("other").shows
    assert shown["keeping"] is True and shown["things"] == [
        {"name": "12", "says": "I sing.", "detail": "", "opens": False, "limit": False, "going": False}]
    assert told.tap(12).shows["thingTold"] == ""


# --- His words are never printed --------------------------------------------------------

def test_nothing_in_the_screen_prints_what_he_said():
    """The app's log has how many things are kept and never their words (llm/told.py); the screen's has
    neither. The face prints nothing at all, and nothing the screen prints has in it what it was told on
    the bus or what the face shows."""
    assert "print(" not in (REPO / "aura" / "screen" / "face.py").read_text()
    source = (REPO / "aura" / "screen" / "screen.py").read_text()
    printed = re.findall(r"print\(.*?flush=True\)", source, re.S)
    assert len(printed) == source.count("print(") >= 5
    for line in printed:
        for put_in in re.findall(r"\{([^{}]*)\}", line):
            assert not re.search(r"said|shows|shown|told|thing|section|face", put_in), line


def test_the_stand_in_prints_how_many_things_and_never_their_words():
    sys.path.insert(0, str(REPO / "tools" / "ui"))
    import told_stand_in
    line = told_stand_in.counted("told.listed", ALL)
    assert line == "[bus] told.listed on=True (4 things in 2 sections)"
    assert told_stand_in.counted("told.forget", {"id": 7}) == "[bus] told.forget id=7"


def test_the_stand_ins_sections_are_the_stores():
    """The page lists a section by the name the app gives it; the stand-in gives the store's own."""
    sys.path.insert(0, str(REPO / "tools" / "ui"))
    import told_stand_in
    from llm import told as store
    assert told_stand_in.SECTIONS == tuple((key, name) for key, name, _what in store.SECTIONS)
