"""What the face shows when a summary report of the documents is ready (aura/screen/face.py).

The user, 19 December, of the summary Aura writes of all his documents overnight: she says that it is
ready, "and the page and the face show it". It is read on the upload page, on a phone or a computer, so
what the face has of it is a small light on the control that leads to the files page, and a line there,
from the moment the app says that one is ready ("digest.ready", with its name) until it has been opened
("digest.seen") or removed unread ("digest.remove"). No word of the summary reaches the screen.

Here the app's part is what the tests say in its place. No Qt: Face.qml draws what this works out, and
tests/ui/ draws it.
"""
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "aura"))

from screen.face import EVENTS, Face                    # noqa: E402

SCREEN = REPO / "aura" / "screen"
ITS_NAME = "2026-12-20_0114"                            # as the store names one: the minute it was begun
LOCKED = {"locked": True, "by": "voice", "passcode": True, "voice": True, "text": "", "refused": False}


class Told:
    """A face that has started, and the app's events in a word."""

    def __init__(self):
        self.now = 1000.0
        self.face = Face(now=lambda: self.now)
        self.face.on("boot.complete")
        self.face.asks()

    def on(self, event, **said):
        self.face.on(event, **said)
        return self

    def wait(self, seconds):
        self.now += seconds
        self.face.tick()
        return self

    @property
    def lit(self) -> bool:
        return self.face.shows()["summary"]


@pytest.fixture
def told():
    return Told()


def test_the_screen_listens_for_a_summary_that_is_ready_opened_and_removed():
    assert {"digest.ready", "digest.seen", "digest.remove"} <= set(EVENTS)
    # Being written is not shown: it is written overnight, and she answers meanwhile.
    assert not {"digest.begin", "digest.progress", "digest.end", "digest.asks", "digest.now"} & set(EVENTS)


def test_a_face_that_has_been_told_nothing_has_no_light(told):
    assert told.lit is False


def test_a_summary_that_is_ready_lights_the_way_to_it_and_opens_nothing(told):
    assert told.on("digest.ready", id=ITS_NAME).lit is True
    shown = told.face.shows()
    assert (shown["page"], shown["mode"]) == ("", "rest"), "it opens no page and takes the face from nothing"
    assert told.face.asks() == [], "and asks nothing of the app"


def test_it_stays_until_the_summary_is_opened_however_long(told):
    told.on("digest.ready", id=ITS_NAME).wait(3600 * 9)
    assert told.lit is True
    assert told.on("digest.seen", id=ITS_NAME).lit is False


@pytest.mark.parametrize("said", [{}, {"id": ""}, {"id": None}])
def test_opened_with_no_name_given_is_the_one_that_is_ready(told, said):
    assert told.on("digest.ready", id=ITS_NAME).on("digest.seen", **said).lit is False


def test_an_older_summary_opened_leaves_the_light_on(told):
    told.on("digest.ready", id=ITS_NAME)
    assert told.on("digest.seen", id="2026-12-12_0103").lit is True
    assert told.on("digest.seen", id=ITS_NAME).lit is False


def test_removed_unread_it_is_gone_and_another_removed_it_is_not(told):
    told.on("digest.ready", id=ITS_NAME)
    assert told.on("digest.remove", id="2026-12-12_0103").lit is True
    assert told.on("digest.remove", id=ITS_NAME).lit is False


def test_a_ready_one_that_was_given_no_name_goes_at_whatever_is_opened(told):
    """What names nothing cannot be told from another: the light does not stay for ever."""
    assert told.on("digest.ready").lit is True
    assert told.on("digest.seen", id="2026-12-12_0103").lit is False


def test_a_newer_one_takes_the_olders_place(told):
    told.on("digest.ready", id="2026-12-12_0103").on("digest.ready", id=ITS_NAME)
    assert told.on("digest.seen", id="2026-12-12_0103").lit is True, "the newer one has not been opened"
    assert told.on("digest.seen", id=ITS_NAME).lit is False


def test_opened_when_none_was_ready_changes_nothing(told):
    assert told.on("digest.seen", id=ITS_NAME).on("digest.remove", id=ITS_NAME).lit is False


def test_it_is_kept_through_a_conversation_her_sleep_and_the_lock(told):
    """Whatever the face shows meanwhile: it is there again when the face is."""
    told.on("digest.ready", id=ITS_NAME)
    told.on("listener.state", state="listening").on("listener.wake").on("llm.started", text="What is the rent?")
    told.on("tts.started").on("tts.sentence", text="It is 1,450 a month.").on("tts.finished").on("llm.finished")
    assert told.lit is True
    told.on("sleep.begin").wait(5).on("sleep.wake")
    assert told.lit is True
    told.on("lock.state", **LOCKED).wait(5).on("lock.state", **{**LOCKED, "locked": False})
    assert told.lit is True


def test_a_reset_erases_it_with_everything_else(told):
    told.on("digest.ready", id=ITS_NAME).on("reset.tick", secs_left=10, of=10)
    assert told.lit is True, "a count that may still be called off"
    assert told.on("reset.done").lit is False


def test_the_files_page_is_told_and_the_face_too(told):
    """The light is on the face's control, and the page says it in words: both from the one thing."""
    told.on("digest.ready", id=ITS_NAME)
    told.face.open("files")
    shown = told.face.shows()
    assert (shown["page"], shown["summary"]) == ("files", True)


def test_nothing_of_the_summary_is_kept_by_the_face(told):
    """Its name is a date; a title or a word of what she wrote, given by mistake, is not shown and not kept."""
    told.on("digest.ready", id=ITS_NAME, title="The bakery on Harbour Lane", text="Flour is the largest cost.")
    assert "bakery" not in repr(told.face.shows()) and "Flour" not in repr(told.face.shows())
    assert "bakery" not in repr(vars(told.face)) and "Flour" not in repr(vars(told.face))


# ----- How it is drawn (the words of the QML; tests/ui/ draws it) -----


def test_the_light_is_on_the_control_that_opens_the_files_page():
    face = (SCREEN / "Face.qml").read_text()
    assert "property bool summary: false" in face
    control = face.split('objectName: "files"; anchors.verticalCenter: parent.verticalCenter')[1].split("}")[0]
    assert "mark: face.summary" in control and "onTapped: face.filesTapped()" in control
    assert face.count("face.summary") == 2, "the control, and the page that is told"
    assert "removing: face.removing; summary: face.summary" in face.split("FilesPage {")[1].split("}")[0]


def test_the_files_page_says_it_where_it_asks_how_files_are_sent_and_over_the_documents():
    page = (SCREEN / "FilesPage.qml").read_text()
    assert "property bool summary: false" in page
    line = page.split('objectName: "summary"')[1].split("}")[0]
    assert 'text: "A summary report is ready to read on your phone or computer"' in line
    assert 'visible: page.summary && ways.onANetwork && page.way === ""' in line, "not beside the code, and not where nothing reaches her"
    assert "color: Look.light" in line and "size: Look.note" in line
    over = page.split('objectName: "connected"')[1].split("GlassSurface")[0]
    # What was just let in, and what came of removing, are said first: they answer what the user just did.
    assert over.index('page.connected === "computer"') < over.index('page.summary ? "A summary report is ready to read"') < over.index("page.paired === 0")
    assert 'page.says !== "" || page.within !== "" || page.connected !== "" ? Look.ink : page.summary ? Look.light : Look.dim' in over


def test_the_screen_writes_nothing_of_it_in_the_log():
    for name in ("face.py", "screen.py"):
        source = (SCREEN / name).read_text()
        assert not [line for line in source.splitlines() if "print(" in line and ("digest" in line or "summary" in line)], name
