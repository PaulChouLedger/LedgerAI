"""What she keeps of what the user told her of himself, said on the bus for the screen's Memory page, and
what the page asks carried out (aura/llm/kept.py).

The part, the store and the settings are run for real: a bus of the test's own, a folder of its own, and
the app's settings in a file of its own. The page was built to a stand-in for this part
(tools/ui/told_stand_in.py), so the last tests here ask both the same things and hold what they say
against each other, and have the face (aura/screen/face.py, no Qt) work a forget through this part.
"""

import importlib
import json
import sys
import threading
import time
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]


class Heard:
    """A bus of its own with the part on it, and what was said on it."""

    def __init__(self, modules, folder, keeper=None):
        self.told_of, self.kept_of = modules
        self.bus, self.said, self.came = importlib.import_module("core.bus").EventBus(), [], threading.Event()
        self.threads: list = []
        self.bus.on("told.listed", lambda **said: (self.said.append(said), self.threads.append(threading.current_thread()),
                                                   self.came.set()))
        self.store = self.told_of.Told(folder)
        self.part = self.kept_of.Kept(self.bus, self.store, keeper)
        assert self.came.wait(5), "it says what is kept once, as it starts"

    def after(self, event=None, **said):
        """What it says next, after `event` was said to it (or after what a test does meanwhile)."""
        self.came.clear()
        if callable(event):
            event()
        elif event:
            self.bus.emit(event, **said)
        assert self.came.wait(5), f"nothing was said after {event}"
        return self.said[-1]

    def quiet(self, seconds=0.4) -> bool:
        self.came.clear()
        return not self.came.wait(seconds)


@pytest.fixture
def heard(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(REPO / "aura"))
    modules = importlib.import_module("llm.told"), importlib.import_module("llm.kept")
    # The settings the store itself asks (another test may have had core.state imported anew): a new
    # device's, in a file of the test's own.
    State = type(modules[0].state)
    monkeypatch.setitem(State.load.__globals__, "SETTINGS_FILE", tmp_path / "app_settings.json")
    monkeypatch.setattr(modules[0], "state", State())
    made: list = []

    def make(things=True, keeper=None):
        one = Heard(modules, tmp_path / "told", keeper)
        made.append(one)
        if things:
            for said, section, limit, when in THINGS:
                one.after(lambda: one.store.add(said, section=section, limit=limit, when=when))
        return one

    make.settings = lambda: json.loads((tmp_path / "app_settings.json").read_text())
    make.State = State
    yield make
    for one in made:
        one.part.close()


# Made up: nobody's. The numbers they are kept under are 1 to 5, in this order.
THINGS = (("I was born in Porto.", "me", False, "2026-12-06"),
          ("I get up at six every day.", "work", False, "2026-12-02"),
          ("I do not eat pork.", "health", True, "2026-12-15"),
          ("I take my tablets at eight in the morning.", "health", False, "2026-12-15"),
          ("Don't wake me before noon.", "wishes", True, "2026-12-05"))


def numbers(said):
    return [thing["id"] for section in said["sections"] for thing in section["things"]]


# ── What it says ──────────────────────────────────────────────────────────────

def test_asked_it_says_the_setting_and_every_section_with_its_things(heard):
    a = heard()
    said = a.after("told.look")
    assert set(said) == {"on", "sections"} and said["on"] is True
    assert [(section["key"], section["name"]) for section in said["sections"]] == \
           [(key, name) for key, name, _holds in a.told_of.SECTIONS], "the store's, in its order, those with nothing too"
    assert [len(section["things"]) for section in said["sections"]] == [1, 0, 0, 1, 2, 0, 1, 0]
    health = said["sections"][4]["things"]
    assert health == [{"id": 3, "said": "I do not eat pork.", "when": "2026-12-15", "limit": True},
                      {"id": 4, "said": "I take my tablets at eight in the morning.", "when": "2026-12-15", "limit": False}], \
        "his own words, the day and whether it is a limit, the oldest first; not the line the model is given, nor its words"
    for section in said["sections"]:
        for thing in section["things"]:
            assert type(thing["id"]) is int and type(thing["limit"]) is bool


def test_it_says_what_is_kept_once_when_it_starts_without_being_asked(heard):
    """The screen asks at "boot.complete", and aura.py makes the client, and with it this, as it hears
    the same word: after the screen has asked."""
    a = heard(things=False)
    assert len(a.said) == 1 and numbers(a.said[0]) == [] and a.said[0]["on"] is True
    assert len(a.said[0]["sections"]) == 8


def test_what_the_screen_asks_is_answered_from_a_thread_of_its_own(heard):
    """Whatever hears the screen is run on Qt's thread: it returns at once, and the store is read and
    written elsewhere."""
    a = heard()
    held = threading.Event()
    forget = a.store.forget
    a.store.forget = lambda number: (held.wait(5), forget(number))[1]      # a disk that is slow
    began = time.monotonic()
    a.came.clear()
    a.bus.emit("told.forget", id=3)
    assert time.monotonic() - began < 0.2, "said and gone on: the screen is not held up"
    assert a.quiet(0.2), "nothing is said until it is done"
    held.set()
    assert 3 not in numbers(a.after())
    assert all(thread is not threading.current_thread() and thread.name == "kept" for thread in a.threads)


# ── What the page asks ────────────────────────────────────────────────────────

def test_a_thing_that_is_to_be_forgotten_is_gone_and_is_not_kept_again(heard):
    a = heard()
    said = a.after("told.forget", id=3)
    assert numbers(said) == [1, 2, 4, 5]
    assert [thing.id for thing in a.told_of.Told(a.store.folder).things()] == [1, 2, 4, 5], "gone from the file"
    assert a.store.add("I do not eat pork.", section="health") is None, "what he had her forget is not kept again"
    assert len(a.said) == 7, "five kept, one forgotten and the start: said once each"


def test_a_number_she_does_not_have_is_answered_with_what_is_kept_as_it_is(heard, capsys):
    """The page waits six seconds for an answer and then says the thing was not forgotten: it is
    answered whatever was asked."""
    a = heard()
    for number in (99, "3rd", None):
        assert numbers(a.after("told.forget", id=number)) == [1, 2, 3, 4, 5]
    assert numbers(a.after("told.forget")) == [1, 2, 3, 4, 5]
    assert numbers(a.after("told.forget", id="4")) == [1, 2, 3, 5], "a number that came as text is a number"
    assert "nothing is forgotten" in capsys.readouterr().out


def test_everything_forgotten_it_says_every_section_with_nothing_and_no_file_is_left(heard):
    a = heard()
    a.after("told.forget", id=3)
    assert sorted(path.name for path in a.store.folder.iterdir()) == ["forgotten.json", "health.json", "me.json",
                                                                     "wishes.json", "work.json"]
    said = a.after("told.forget_all")
    assert numbers(said) == [] and len(said["sections"]) == 8 and said["on"] is True, "the setting is as it was"
    assert list(a.store.folder.iterdir()) == [], "his words are in no file, the note of what he had her forget neither"
    assert a.told_of.Told(a.store.folder).things() == []
    assert a.after(lambda: a.store.add("I do not eat pork.", section="health"))["sections"][4]["things"][0]["id"] == 1, \
        "told again, it is kept as on a new device"


def test_told_to_forget_everything_what_waits_to_be_kept_of_the_conversation_goes_too(heard):
    keeps = importlib.import_module("llm.keeps")
    keeper = keeps.Keeper(lambda *asked, **how: pytest.fail("the model is never asked"), told=None)
    keeper._stop.set()          # no thread looks whether the conversation is over
    a = heard(keeper=keeper)
    keeper.heard("My sister is called Ruth, and she lives in Bristol.")
    assert keeper._said
    assert numbers(a.after("told.forget_all")) == []
    assert keeper._said == [], "said a minute before: it would have been kept when the conversation ended"


def test_told_to_forget_everything_the_conversations_that_were_put_away_go_too(heard, capsys):
    """llm/engine.py, `forget_said`: what was asked and answered in earlier conversations."""
    asked = []
    a = heard()
    a.part.talk = lambda: asked.append("everything") or 4
    assert numbers(a.after("told.forget_all")) == []
    assert asked == ["everything"]
    assert "[told] 4 exchange(s) of earlier conversations are forgotten too" in capsys.readouterr().out


def test_the_switch_is_the_setting_and_what_is_kept_stays(heard):
    a = heard()
    off = a.after("told.keep", on=False)
    assert off["on"] is False and numbers(off) == [1, 2, 3, 4, 5]
    assert a.told_of.is_on() is False and heard.settings()["keeps_what_she_is_told"] is False, "kept for the next start"
    assert a.after("told.look")["on"] is False
    assert a.after("told.keep", on=True)["on"] is True and heard.settings()["keeps_what_she_is_told"] is True
    assert a.told_of.is_on() is True


def test_switched_off_nothing_more_waits_to_be_kept(heard):
    keeps = importlib.import_module("llm.keeps")
    keeper = keeps.Keeper(lambda *asked, **how: pytest.fail("the model is not asked"), told=None)
    keeper._stop.set()
    a = heard(keeper=keeper)
    a.after("told.keep", on=False)
    keeper.heard("My sister is called Ruth, and she lives in Bristol.")
    assert keeper._said == [] and keeper.over() == []


def test_the_setting_is_a_field_of_the_settings_on_on_a_new_device(heard):
    """Without the field it is neither read from the file at a start nor put back by a reset
    (boot/reset.py goes through the fields)."""
    a = heard()
    told_of = a.told_of
    assert heard.State._FIELDS[told_of.SETTING] is told_of.ON_A_NEW_DEVICE is True
    assert '"keeps_what_she_is_told":' in (REPO / "aura" / "core" / "state.py").read_text()
    a.after("told.keep", on=False)
    again = heard.State()
    again.load()
    assert again.get(told_of.SETTING) is False, "read from the file at the next start"


# ── What is kept changes by itself ────────────────────────────────────────────

def test_a_thing_kept_when_a_conversation_has_ended_is_said(heard):
    keeps = importlib.import_module("llm.keeps")
    a = heard(things=False)
    # The stand-in for the model: it picks the one line, and files it.
    model = lambda system, user, **how: ("1" if "numbered line" in system else      # noqa: E731
                                         "The user's sister is called Ruth.\nsection: people\nlimit: no\nasked: Who is my sister?")
    keeper = keeps.Keeper(model, told=a.store)
    keeper._stop.set()
    keeper.heard("My sister Ruth lives in Bristol.")
    said = a.after(keeper.over)
    assert len(keeper.kept) == 1, "the stand-in for the model had it kept"
    assert [len(section["things"]) for section in said["sections"]] == [0, 1, 0, 0, 0, 0, 0, 0]
    assert [thing["said"] for section in said["sections"] for thing in section["things"]] == \
           ["My sister Ruth lives in Bristol."]


def test_a_thing_forgotten_by_voice_is_said(heard):
    a = heard()
    said = a.after(lambda: a.store.forgets("that I get up at six"))
    assert numbers(said) == [1, 3, 4, 5]


def test_the_files_erased_or_put_there_it_says_what_is_there_then(heard):
    a = heard()
    for path in a.store.folder.iterdir():
        path.unlink()
    assert numbers(a.after(a.store.again)) == []


def test_nothing_changed_nothing_is_said(heard):
    a = heard()
    assert a.store.add("I do not eat pork.", section="health") is None and a.store.forget(99) is None
    assert a.store.forgets("my boat")[1] is None
    assert a.quiet()


# ── The log ───────────────────────────────────────────────────────────────────

def test_the_log_has_how_many_and_never_his_words(heard, capsys):
    a = heard()
    a.after("told.look")
    a.after("told.forget", id=3)
    a.after("told.forget", id=99)
    a.after("told.keep", on=False)
    a.after("told.forget_all")
    said = capsys.readouterr().out
    assert "One thing forgotten at the user's word (section health)" in said
    assert "Everything forgotten at the user's word: 4 thing(s)" in said
    assert "The keeping was switched off" in said
    for theirs in ("pork", "Porto", "six", "tablets", "noon"):
        assert theirs not in said


def test_a_fault_while_it_does_what_was_asked_is_said_by_its_kind_and_it_still_answers(heard, capsys):
    a = heard()

    def fails(number):
        raise OSError("No space left on device: '/data/told/I do not eat pork'")
    a.store.forget = fails
    assert numbers(a.after("told.forget", id=3)) == [1, 2, 3, 4, 5], "the page is told that it is still kept"
    said = capsys.readouterr().out
    assert "[told] What the screen asked could not be done: OSError" in said and "pork" not in said
    a.store.forget = lambda number: None
    assert numbers(a.after("told.look")) == [1, 2, 3, 4, 5], "and it goes on answering"


def test_closed_it_hears_nothing_more(heard):
    a = heard()
    a.part.close()
    a.bus.emit("told.look")
    a.store.add("I vote by post.")
    assert a.quiet()


# ── The one of the app ────────────────────────────────────────────────────────

def test_the_client_starts_it_with_its_keeper_and_a_second_client_makes_no_second(monkeypatch, heard):
    kept_of = importlib.import_module("llm.kept")
    monkeypatch.setattr(kept_of, "_one", None)
    made = []
    monkeypatch.setattr(kept_of, "Kept", lambda keeper=None, talk=None: made.append(keeper) or type(
        "One", (), {"keeper": keeper, "talk": talk})())
    first = kept_of.start("the first client's", talk="forgets what was put away")
    assert kept_of.start("the second client's") is first and made == ["the first client's"]
    assert first.keeper == "the second client's", "the simulation makes a client a conversation"
    assert first.talk == "forgets what was put away"
    client = (REPO / "aura" / "llm" / "client.py").read_text()
    assert "kept.start(self.keeper, talk=lambda: llm_engine.forget_said())" in client


def test_it_asks_the_model_nothing_and_imports_nothing_of_the_screen():
    import ast
    tree = ast.parse((REPO / "aura" / "llm" / "kept.py").read_text())
    imported = {alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names} | \
               {node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    assert imported == {"__future__", "queue", "threading", "typing", "llm.told", "core.bus"}
    assert not [node for node in ast.walk(tree) if isinstance(node, ast.Attribute) and node.attr in ("chat_direct", "reply")]


# ── Against the stand-in the page was built to ────────────────────────────────

@pytest.fixture
def stand_in(monkeypatch):
    monkeypatch.syspath_prepend(str(REPO / "tools" / "ui"))
    return importlib.import_module("told_stand_in")


def test_it_says_what_the_stand_in_says_after_each_thing_the_page_asks(heard, stand_in):
    a = heard()
    bus = importlib.import_module("core.bus").EventBus()
    theirs, came = [], threading.Event()
    bus.on("told.listed", lambda **said: (theirs.append(said), came.set()))
    stand_in.Told(bus, things=[(section, said, when, limit) for said, section, limit, when in THINGS])
    assert [(key, name) for key, name, _holds in a.told_of.SECTIONS] == list(stand_in.SECTIONS)
    for event, said in (("told.look", {}), ("told.forget", {"id": 3}), ("told.forget", {"id": 99}), ("told.keep", {"on": False}),
                        ("told.look", {}), ("told.keep", {"on": True}), ("told.forget_all", {}), ("told.look", {})):
        came.clear()
        bus.emit(event, **said)
        assert came.wait(5)
        assert a.after(event, **said) == theirs[-1], f"after {event} {said}"


def test_the_face_lists_what_it_says_and_a_forget_asked_at_the_page_is_carried_out(heard):
    Face = importlib.import_module("screen.face").Face
    a = heard()
    face = Face()
    face.on("boot.complete")
    face.on("wifi.networks", networks=[], cable=True)
    face.on("told.listed", **a.after("told.look"))
    face.open("settings")
    face.open_memory()
    assert face.shows()["told"] == 5
    assert [(row["name"], row["detail"]) for row in face.shows()["things"]] == \
           [("me", "1 thing"), ("work", "1 thing"), ("health", "2 things"), ("wishes", "1 thing")]
    face.choose_thing("health")
    assert [row["name"] for row in face.shows()["things"]] == ["4", "3"], "the newest first"
    face.choose_thing("3")
    assert (face.shows()["thingSays"], face.shows()["thingLimit"]) == ("I do not eat pork.", True)
    face.asks()
    face.forget_thing()
    (event, said), = face.asks()
    assert (event, said) == ("told.forget", {"id": 3})
    face.on("told.listed", **a.after(event, **said))
    assert [row["name"] for row in face.shows()["things"]] == ["4"] and face.shows()["told"] == 4
    assert a.store.add("I do not eat pork.") is None
