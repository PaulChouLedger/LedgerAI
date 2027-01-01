"""What the face shows while she reads long documents through (aura/screen/face.py).

The user, 16 and 17 December, of a long document that has arrived: "Aura should be suspended while
ingestion takes place and user should be warned aura cannot be used during that time with approximate
time needed". The reading is the app's (aura/llm/reads.py, Aura Latency/quality's): it says on the bus
when one begins, after each part how far it is and how long it will still take, and when it is over;
"reading.stop" has her stop. The lead's task of 17 December, 05:00: the face says that she is reading,
how far and about when she is ready, with a control that stops her, and a document's row on the files
page says so in place of "Ready to be asked about".

Here the app's part is what the tests say in its place, but for the words she says of how long, which
are the reader's own: the face is held to them. No Qt: Face.qml draws what this works out, and
tests/ui/ draws it and taps it.
"""
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "aura"))

from llm import reads                                                           # noqa: E402
from screen import face as of_the_face                                          # noqa: E402
from screen.face import (READ_SAID_WITHIN_S, READ_STAYS_AT_MOST_S, READING_STOPS_WITHIN_S, Face,    # noqa: E402
                         as_the_page_says)

STOP = ("reading.stop", {})
# As the reader says them. One conversation of 23 parts, as the Orin NX read it on 17 December: 324 s
# were worked out, and it took 364.
BEGINS = {"documents": 1, "parts": 23, "left_s": 324.0, "quiet": False}
NOTHING = {"reading": False, "readSays": "", "readyIn": "", "readFar": 0.0, "readLater": "", "readEnding": False,
           "readOver": False}
# A reading that came to its end, and one she was told to stop.
READ = {"documents": 1, "stopped": False, "quiet": False, "took_s": 364.0}
STOPPED = {"documents": 0, "stopped": True, "quiet": False, "took_s": 40.0}
# What the face says when she has read them through, until she has said so.
OVER = {"reading": True, "readSays": "I've read your document", "readyIn": "Ready", "readFar": 1.0, "readLater": "",
        "readEnding": False, "readOver": True}


class Told:
    """A face that has started, a clock the test moves, and what the face asked of the app."""

    def __init__(self):
        self.now = 1000.0
        self.face = Face(now=lambda: self.now)
        self.face.on("boot.complete")
        self.face.on("wifi.networks", networks=[], cable=True)      # on a network: the Wi-Fi page does not open by itself
        self.face.asks()

    def on(self, event, **said):
        self.face.on(event, **said)
        return self

    def wait(self, seconds):
        self.now += seconds
        self.face.tick()
        return self

    def tap(self):
        self.face.read_later()
        return self

    @property
    def reads(self):
        shown = self.face.shows()
        return {name: shown[name] for name in NOTHING}


@pytest.fixture
def told():
    return Told()


def test_until_she_reads_the_face_says_nothing_of_it_and_a_tap_asks_for_nothing(told):
    assert told.reads == NOTHING
    assert told.tap().face.asks() == [] and told.reads == NOTHING


def test_when_a_reading_begins_the_face_says_what_she_reads_and_about_when_she_is_ready(told):
    assert told.on("reading.begin", **BEGINS).reads == {
        "reading": True, "readSays": "Reading your document", "readyIn": "Ready in about 5 minutes", "readFar": 0.0,
        "readLater": "Read it later", "readEnding": False, "readOver": False}
    assert told.face.shows()["mode"] == "rest", "the face is at rest, and says it there"


def test_of_several_documents_it_says_so(told):
    reads = told.on("reading.begin", **{**BEGINS, "documents": 3}).reads
    assert (reads["readSays"], reads["readLater"]) == ("Reading your documents", "Read them later")


def test_after_each_part_it_is_as_far_as_the_app_says_and_ready_when_the_app_then_says(told):
    told.on("reading.begin", **BEGINS).on("reading.progress", **{**BEGINS, "done": 9, "left_s": 221.0})
    assert (told.reads["readFar"], told.reads["readyIn"]) == (0.375, "Ready in about 4 minutes")
    told.on("reading.progress", **{**BEGINS, "done": 23, "left_s": 12.0})
    assert (told.reads["readFar"], told.reads["readyIn"]) == (0.958, "Ready in under a minute"), \
        "every part read, and what the whole is about still to be written: not all the way round"


def test_the_reader_says_how_far_before_it_says_that_it_begins_and_the_face_takes_either(told):
    """As llm/reads.py does: "reading.progress" with nothing done, then "reading.begin"."""
    told.on("reading.progress", **{**BEGINS, "done": 0})
    assert told.reads["reading"] is True and told.reads["readyIn"] == "Ready in about 5 minutes"
    assert told.on("reading.begin", **BEGINS).reads["readFar"] == 0.0


def test_between_two_parts_the_time_goes_down_as_it_passes_and_never_under_a_minute_said(told):
    told.on("reading.begin", **BEGINS)
    assert told.wait(100).reads["readyIn"] == "Ready in about 4 minutes"
    assert told.wait(170).reads["readyIn"] == "Ready in about a minute"
    assert told.wait(600).reads["readyIn"] == "Ready in under a minute", "late: it does not count on from nought"
    assert told.reads["readFar"] == 0.0, "how far is the app's alone to say"


def test_the_face_says_how_long_in_the_words_she_says_it_in():
    """She says it aloud as it begins and to whoever speaks to her meanwhile (`says` in llm/reads.py);
    the screen may not import that, and has the rule a second time."""
    for left in [0, 1, 49, 49.9, 50, 59, 60, 89, 90, 91, 149, 150, 151] + list(range(0, 4000, 37)):
        assert of_the_face.in_about(left) == reads.in_about(left), left
    for documents in (1, 2):
        told = Told().on("reading.begin", **{**BEGINS, "documents": documents})
        shown = told.reads
        assert f"I'm r{shown['readSays'][1:]}. I'll be r{shown['readyIn'][1:]}." == reads.says(documents, BEGINS["left_s"], begins=True)


def test_when_she_has_read_them_the_face_says_so_while_she_does_and_is_then_as_it_was(told):
    """The user, 1 January, of the face at a reading's end: "screen flashed and went back to home screen". What
    it said of the reading went in one frame as the reading ended, the clock grew, and her voice moved the ring
    over the face at rest while she said that she had read it. Now the face says it with her, the ring whole,
    and goes to the clock when she has said it."""
    told.on("reading.begin", **BEGINS).on("reading.progress", **{**BEGINS, "done": 23})
    assert told.on("reading.end", **READ).reads == OVER
    told.on("tts.started")
    assert told.reads == OVER and told.face.shows()["mode"] == "speaking"
    told.on("tts.sentence", text="I've read your document.").on("tts.amplitude", level=0.7)
    assert told.wait(READ_SAID_WITHIN_S + 2).reads == OVER, "it stays for as long as she takes to say it"
    assert told.on("tts.finished").reads == NOTHING and told.face.shows()["mode"] == "rest"


def test_the_face_says_that_she_has_read_them_in_the_words_she_says_it_in():
    for documents in (1, 2):
        told = Told().on("reading.begin", **{**BEGINS, "documents": documents}).on("reading.end", **{**READ, "documents": documents})
        assert told.reads["readSays"] + "." == reads.has_read(documents)


def test_she_may_have_begun_to_say_it_when_the_face_hears_that_the_reading_is_over(told):
    """The app's parts hear of the end one after another, and the one that has her say so may come first."""
    told.on("reading.begin", **BEGINS).on("tts.started")
    assert told.on("reading.end", **READ).reads == OVER
    assert told.wait(READ_SAID_WITHIN_S + 2).reads == OVER
    assert told.on("tts.finished").reads == NOTHING


def test_when_she_says_nothing_of_it_the_face_goes_to_the_clock_after_a_moment(told):
    """She is muted, or nobody is to be spoken to: nothing is begun, and the face does not wait for it."""
    told.on("reading.begin", **BEGINS).on("reading.end", **READ)
    assert told.wait(READ_SAID_WITHIN_S - 0.2).reads == OVER
    assert told.wait(0.4).reads == NOTHING


def test_a_line_that_never_ends_does_not_keep_the_face_for_ever(told):
    told.on("reading.begin", **BEGINS).on("reading.end", **READ).on("tts.started")
    assert told.wait(READ_STAYS_AT_MOST_S - 1).reads == OVER
    assert told.wait(2).reads == NOTHING


def test_spoken_to_before_she_has_said_it_the_face_shows_that_and_not_the_reading_again(told):
    told.on("reading.begin", **BEGINS).on("reading.end", **READ).on("tts.started")
    told.on("listener.wake").on("listener.state", state="listening")
    assert told.reads == NOTHING and told.face.shows()["mode"] == "listening"


def test_one_she_was_told_to_stop_and_one_that_ends_under_a_conversation_leave_the_face_as_it_was(told):
    assert told.on("reading.begin", **BEGINS).on("reading.end", **STOPPED).reads == NOTHING, "she has answered that"
    told.on("reading.begin", **BEGINS).on("listener.wake").on("listener.state", state="listening")
    assert told.on("reading.end", **READ).reads == NOTHING, "the conversation is on the face, and stays"


def test_when_she_has_read_them_the_control_stops_nothing(told):
    told.on("reading.begin", **BEGINS).on("reading.end", **READ)
    assert told.tap().face.asks() == [] and told.reads == OVER


def test_a_reading_while_she_is_asleep_after_she_was_told_to_stop_is_not_shown(told):
    """`quiet`: she is not held up by it, and says nothing of it."""
    assert told.on("reading.begin", **{**BEGINS, "quiet": True}).reads == NOTHING
    assert told.on("reading.progress", **{**BEGINS, "quiet": True, "done": 4}).reads == NOTHING
    assert told.tap().face.asks() == []


def test_the_control_tells_her_to_stop_once_and_the_face_says_so_until_she_has(told):
    told.on("reading.begin", **BEGINS)
    assert told.tap().face.asks() == [STOP] and told.reads["readEnding"] is True
    assert told.reads["reading"] is True, "she reads until the app says she has stopped: a prompt is read to its end"
    assert told.tap().face.asks() == [], "a second tap asks for nothing more"
    told.on("reading.progress", **{**BEGINS, "done": 3})
    assert told.reads["readEnding"] is True
    assert told.on("reading.end", documents=0, stopped=True, quiet=False, took_s=51.0).reads == NOTHING


def test_an_app_that_says_nothing_of_it_leaves_the_control_to_be_tapped_again(told):
    told.on("reading.begin", **BEGINS).tap().face.asks()
    assert told.wait(READING_STOPS_WITHIN_S - 1).reads["readEnding"] is True
    assert told.wait(2).reads["readEnding"] is False and told.reads["reading"] is True
    assert told.tap().face.asks() == [STOP]


def test_a_reading_that_begins_again_has_its_control_whole(told):
    told.on("reading.begin", **BEGINS).tap().on("reading.end", documents=0, stopped=True, quiet=False, took_s=9.0)
    assert told.on("reading.begin", **BEGINS).reads["readEnding"] is False


def test_spoken_to_while_she_reads_the_face_shows_that_and_then_her_reading_again(told):
    """She says how long it will still take, which is said and not shown (no reply is written)."""
    told.on("reading.begin", **BEGINS).on("listener.wake").on("listener.state", state="listening")
    assert told.face.shows()["mode"] == "listening" and told.reads["reading"] is True
    assert told.tap().face.asks() == [], "the control is the face's at rest: it is not on it now"
    told.on("listener.state", state="waiting").on("tts.started").on("tts.finished")
    assert told.face.shows()["mode"] == "rest" and told.reads["readSays"] == "Reading your document"


def test_with_a_page_open_the_control_is_not_there_to_be_tapped(told):
    told.on("reading.begin", **BEGINS)
    told.face.open("settings")
    told.face.asks()
    assert told.tap().face.asks() == [] and told.reads["reading"] is True


def test_asleep_and_locked_the_face_is_as_those_are_and_she_still_reads(told):
    told.on("reading.begin", **BEGINS).on("sleep.begin")
    assert told.face.shows()["mode"] == "asleep" and told.tap().face.asks() == []
    assert told.on("sleep.wake").reads["reading"] is True


# --- A document's row on the files page ---------------------------------------------------

def test_a_document_she_reads_through_says_so_with_how_far():
    assert as_the_page_says({"name": "boat.html", "passages": 61, "read_through": 0.25, "ready_in_s": 140}) == {
        "name": "boat.html", "state": "through", "says": "Being read through, 25%"}
    assert as_the_page_says({"name": "boat.html", "passages": 61, "read_through": 0, "ready_in_s": 30})["says"] == "Being read through, 0%"
    assert as_the_page_says({"name": "boat.html", "passages": 61, "read_through": 0.999, "ready_in_s": 3})["says"] == \
        "Being read through, 99%", "not all of it until the app lists it without the two"


def test_one_that_waits_for_another_says_that_it_waits():
    assert as_the_page_says({"name": "lease.pdf", "passages": 40, "read_through": 0.0, "ready_in_s": 400}, first=False) == {
        "name": "lease.pdf", "state": "through", "says": "Waiting to be read through"}


def test_one_she_reads_asleep_and_one_she_does_not_read_through_are_ready_to_be_asked_about():
    for document in ({"name": "boat.html", "passages": 61, "read_through": 0.5, "ready_in_s": None},
                     {"name": "note.txt", "passages": 3}):
        assert as_the_page_says(document) == {"name": document["name"], "state": "ready", "says": "Ready to be asked about"}


def test_what_nothing_could_be_made_of_and_what_the_ingest_has_not_read_say_what_they_said():
    assert as_the_page_says({"name": "locked.pdf", "error": "it has a password", "read_through": 0.1, "ready_in_s": 9})["state"] == "refused"
    assert as_the_page_says({"name": "new.pdf", "progress": 0.4, "read_through": 0.1, "ready_in_s": 9})["says"] == "Being read"


def test_of_the_documents_listed_the_one_that_is_done_soonest_is_the_one_she_is_at(told):
    listed = {"link": "", "qr": [], "code": "", "let_in": "", "paired": 1, "documents": [
        {"name": "a_long_lease.pdf", "passages": 40, "read_through": 0.0, "ready_in_s": 400},
        {"name": "boat.html", "passages": 61, "read_through": 0.25, "ready_in_s": 140},
        {"name": "note.txt", "passages": 3}]}
    told.face.open("files")
    rows = {row["name"]: row["says"] for row in told.on("files.listed", **listed).face.shows()["documents"]}
    assert rows == {"a_long_lease.pdf": "Waiting to be read through", "boat.html": "Being read through, 25%",
                    "note.txt": "Ready to be asked about"}


def test_over_the_list_the_files_page_says_about_when_she_is_ready_while_she_reads(told):
    """A row has no room for it. What the page has to say of the documents themselves comes first."""
    told.face.open("files")
    assert told.face.shows()["filesSay"] == ""
    told.on("reading.begin", **BEGINS)
    assert told.face.shows()["filesSay"] == "Aura is ready in about 5 minutes"
    told.on("reading.progress", **{**BEGINS, "done": 3, "left_s": 280.0})
    assert told.face.shows()["filesSay"] == "Aura is ready in about 5 minutes"
    assert told.wait(25).face.shows()["filesSay"] == "Aura is ready in about 4 minutes", "it goes down as the time passes"
    told.on("files.listed", link="", qr=[], code="", let_in="", paired=1,
            documents=[{"name": "boat.html", "passages": 61, "read_through": 0.25, "ready_in_s": 140}, {"name": "note.txt", "passages": 3}])
    told.face.list_documents()
    told.face.pick_documents()
    assert told.face.shows()["filesSay"] == "Tap the ones to remove"
    assert told.on("reading.end", documents=1, stopped=False, quiet=False, took_s=300.0).face.shows()["filesSay"] == "Tap the ones to remove"


def test_a_document_that_is_read_through_can_be_removed_as_any_other(told):
    listed = {"link": "", "qr": [], "code": "", "let_in": "", "paired": 1, "documents": [
        {"name": "boat.html", "passages": 61, "read_through": 0.25, "ready_in_s": 140}, {"name": "note.txt", "passages": 3}]}
    told.face.open("files")
    told.on("files.listed", **listed).face.asks()
    told.face.list_documents()
    told.face.choose_document("boat.html")
    assert told.face.shows()["removing"] == "boat.html"
    told.face.remove_document()
    assert ("files.remove", {"name": "boat.html"}) in told.face.asks()
