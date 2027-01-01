"""What the watch face shows after each thing the app does (aura/screen/face.py).

The face is told the events of the bus in the order the app's parts put them there; the orders used here are
the ones the listener, the LLM client and the speaker have (their own tests hold those). No Qt: Face.qml draws
what this works out, and tests/ui/ draws it.
"""

import sys
import time
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "aura"))

from screen import face as face_module      # noqa: E402
from screen.face import (BOOT_MARKS, BOOT_USUALLY_S, RESTART_ASKED_FOR_S, WITHOUT, FILES_GO_WITHIN_S, FILES_LOOK_EVERY_S, PAGE_STAYS_S, SOUND_STAYS_S, UNLOCKING_S,    # noqa: E402
                         WIFI_LOOKS_EVERY_S, PORTAL_CHECKS_EVERY_S, PORTAL_STAYS_S, Face, clock, day)

QUESTION = "Who is the plumber?"


class Told:
    """A face, a clock the test moves, and the app's events in a few words."""

    def __init__(self, started=True, **face):
        self.now = 1000.0
        self.face = Face(now=lambda: self.now, volume=75, **face)
        if started:
            # Started, and on a network by cable: the Wi-Fi page does not open by itself (the last tests here).
            self.face.on("boot.complete")
            self.hears(cable=True)
            self.face.asks()

    def loaded(self, name):
        return self.on("boot.service_up", name=name)

    @property
    def ring(self):
        """How far round the ring is, and the words under her name."""
        return self.face.shows()["progress"], self.face.shows()["status"]

    def on(self, event, **said):
        self.face.on(event, **said)
        return self

    def listener(self, state):
        return self.on("listener.state", state=state)

    def wake_phrase(self):
        """The wake phrase, as the listener says it: she is listening, and then `listener.wake`."""
        return self.listener("listening").on("listener.wake")

    def question(self, text=QUESTION):
        """The listener, from the wake phrase to the transcript; the conversation asks the LLM before the
        listener goes back to waiting."""
        self.wake_phrase().listener("listening").listener("transcribing").on("transcript.heard", text=text)
        return self.on("llm.started", text=text).listener("waiting")

    def says(self, *sentences, first=True):
        """The speaker with sentences asked for one straight after the other: told once that she speaks."""
        if first:
            self.on("tts.started")
        for sentence in sentences:
            self.on("tts.sentence", text=sentence).on("tts.amplitude", level=0.6)
        return self

    def wait(self, seconds):
        self.now += seconds
        self.face.tick()
        return self

    def later(self, seconds):
        """Time passes and the face has not been asked what it shows."""
        self.now += seconds
        return self

    @property
    def shows(self):
        shown = self.face.shows()
        return shown["mode"], shown["heard"], shown["answer"]

    def opens(self, page="settings"):
        """The user taps the control that opens a page."""
        self.face.open(page)
        return self

    @property
    def page(self):
        return self.face.shows()["page"]

    def hears(self, *networks, address="", **more):
        """The app says which networks there are: each (name, strength, wants a password, the device is on it)."""
        return self.on("wifi.networks", address=address, **more, networks=[
            {"name": name, "signal": signal, "locked": locked, "joined": joined} for name, signal, locked, joined in networks])

    def on_the_wifi_page(self):
        """The Wi-Fi page open, with the networks of the street said; what the face asked for so far is put aside."""
        self.opens().opens("wifi").hears(*STREET)
        self.face.asks()
        return self

    @property
    def wifi(self):
        shown = self.face.shows()
        return {name: shown[name] for name in ("page", "choosing", "joining", "refused")}

    @property
    def names(self):
        return [network["name"] for network in self.face.shows()["networks"]]


@pytest.fixture
def told():
    return Told()


@pytest.fixture
def starting():
    return Told(started=False)


NO_WIFI = {"networks": [], "network": "", "address": "", "radio": True, "looking": False, "choosing": "", "about": "",
           "joining": "", "refused": "", "step": "", "hidden": False, "online": "", "signIn": False, "portal": "", "files": "", "way": "", "where": "", "qr": [], "code": "", "connected": "", "paired": 0,
           "puck": "", "naming": False, "nameWhy": "", "user": "", "whose": "puck", "updateSays": "", "fetching": False, "finish": False, "asleepAfter": "15 minutes", "summary": False,
           "documents": [], "within": "", "putOff": 0, "readNow": False, "report": "", "words": "",
           "handle": "", "own": False, "begun": False, "update": "", "removing": "", "following": False,
           "picking": False, "picked": [], "many": False, "filesSay": "",
           "late": False, "sure": False, "trouble": "", "troubleSays": "",
           # The time zone, of which the app has said nothing (test_screen_zone.py has the rest).
           "seek": "", "sought": "", "found": 0, "foundSays": "",
           "reading": False, "readSays": "", "readyIn": "", "readFar": 0.0, "readLater": "", "readEnding": False, "readOver": False,
           "zone": "", "zoneIs": "", "zoneOffset": "", "region": "", "regionIs": "", "places": [], "zoning": "",
           "zoneWhy": "", "offered": False,
           # What she keeps of what he told her of himself, of which the app has said nothing (test_screen_memory.py has the rest).
           "remembers": False, "keeping": True, "told": 0, "folder": "", "folderIs": "", "things": [], "thing": "",
           "thingSays": "", "thingTold": "", "thingLimit": False, "everything": False, "toldWhy": "",
           "toldSays": "What you tell Aura about yourself is kept here"}
# Not locked, nothing asked for on the Security page, and not being set up.
NO_LOCK = {"lock": False, "unlocks": "voice", "coded": False, "voiced": False, "securing": "", "proves": "voice",
           "gated": False, "ownerOnly": False, "ownerWhy": "",
           "prompt": "", "denied": False, "attempt": 0, "setup": False,
           "asked": False, "proof": "", "keys": False, "hears": False, "keying": False}
AT_REST = {"mode": "rest", "heard": "", "answer": "", "turns": [], "level": 0.0, "muted": False, "progress": 1.0, "status": "",
           "seconds": 0, "restarting": False, "page": "", "volume": 75, **NO_WIFI, **NO_LOCK}
# The settings, opened before the app has said which networks there are.
SETTINGS = {**AT_REST, "page": "settings", "looking": True}
STREET = (("Alder Home", 82, True, False), ("AlderGuest", 71, False, False), ("Number 9", 38, True, False))
LOOK = ("wifi.look", {})
UPDATE_LOOK = ("update.look", {})
ZONE_LOOK = ("zone.look", {})      # which time zone the board is in: the settings ask on the way to General, whose row it is
SECURITY_LOOK = ("security.look", {})       # how things stand with the lock: General has the row that holds her to her owner's voice
TOLD_LOOK = ("told.look", {})      # what she keeps of what he told her of himself: asked at her start and by the settings, whose row it is
ON_THE_LIST = {"page": "wifi", "choosing": "", "joining": "", "refused": ""}


# --- While she starts -------------------------------------------------------------------

def test_at_first_she_is_starting_and_the_ring_is_empty(starting):
    assert starting.face.shows() == {"mode": "boot", "heard": "", "answer": "", "turns": [], "level": 0.0, "muted": False,
                                     "progress": 0.0, "status": "Starting", "seconds": 0, "restarting": False, "page": "",
                                     "volume": 75, **NO_WIFI, **NO_LOCK}


def test_the_ring_runs_at_the_pace_of_a_usual_start_and_waits_short_of_what_is_not_loaded(starting):
    assert starting.wait(1.2).ring == (round(1.2 / BOOT_USUALLY_S, 4), "Starting")
    assert starting.wait(1.2).ring == (round(2.4 / BOOT_USUALLY_S, 4), "Starting")
    # The voice is late: the ring stands just short of its mark for as long as it takes.
    assert starting.wait(60).ring == (0.12, "Starting")
    assert starting.wait(600).ring == (0.12, "Starting")
    assert starting.later(30).loaded("voice").ring == (0.14, "Getting ready to listen")
    assert starting.wait(2.4).ring == (round(0.14 + 2.4 / BOOT_USUALLY_S, 4), "Getting ready to listen"), "and runs on from the mark, at the pace it had"


def test_what_is_loaded_early_takes_the_ring_straight_to_its_mark(starting):
    assert starting.wait(1).loaded("voice").ring == (0.14, "Getting ready to listen")
    assert starting.wait(1).loaded("whisper").ring == (0.5, "Getting ready to answer")
    assert starting.wait(1).loaded("llm").ring == (0.94, "Almost ready")
    assert starting.wait(600).ring == (0.98, "Almost ready"), "it does not close before the app says she has started"
    assert starting.shows == ("boot", "", "")


def test_the_ring_is_right_whatever_order_things_are_loaded_in(starting):
    """The simulation loads the voice last; the board loads it first."""
    assert starting.wait(5).loaded("whisper").ring == (0.5, "Getting ready to answer")
    assert starting.wait(1).loaded("voice").ring == (round(0.5 + 1 / BOOT_USUALLY_S, 4), "Getting ready to answer"), "a mark behind it does not take it back"
    assert starting.loaded("llm").loaded("llm").ring == (0.94, "Almost ready")
    assert starting.loaded("something the ring has no mark for").ring == (0.94, "Almost ready")


def test_in_a_usual_start_the_ring_never_leaps_and_never_goes_back(starting):
    """The times an earlier board took: the ring is within three hundredths of each mark when it comes, so in
    no second does it move more than that and a second's pace."""
    usual = {6: "voice", 20: "whisper", 39: "llm"}
    last = 0.0
    for second in range(1, 43):
        starting.wait(1)
        if second in usual:
            starting.loaded(usual[second])
        now = starting.ring[0]
        assert 0 <= now - last <= 1 / BOOT_USUALLY_S + 0.03, f"at {second} s the ring went from {last} to {now}"
        last = now
    assert 0.95 < last < 1
    assert starting.on("boot.complete").face.shows() == AT_REST


def test_when_she_has_started_the_face_is_at_rest_with_the_whole_ring(starting):
    starting.wait(3).loaded("whisper")
    assert starting.on("boot.complete").face.shows() == AT_REST
    assert starting.wait(60).face.shows() == AT_REST
    assert starting.question().shows == ("thinking", QUESTION, ""), "and from then on it shows what the app does"
    assert starting.loaded("llm").on("boot.complete").shows == ("thinking", QUESTION, ""), "she starts once"


def test_while_she_starts_her_voice_moves_the_ring_and_nothing_else_is_shown(starting):
    """The intro line is spoken while the models load."""
    starting.on("tts.started").on("tts.amplitude", level=0.7)
    assert starting.face.shows()["level"] == 0.7 and starting.shows == ("boot", "", "")
    starting.on("tts.sentence", text="Give me a minute.").listener("listening").on("transcript.heard", text="Hello")
    starting.on("llm.started").on("llm.finished").listener("waiting")
    assert starting.shows == ("boot", "", "")
    assert starting.on("tts.finished").face.shows()["level"] == 0.0
    assert starting.on("mute.toggled", muted=True).shows == ("boot", "", "")
    assert starting.on("boot.complete").face.shows() == {**AT_REST, "muted": True}


def test_every_mark_on_the_ring_is_something_the_boot_says_is_loaded():
    """By the names used here: a mark the app never names would hold the ring short of it for the whole start."""
    import re
    boot = (REPO / "aura" / "boot" / "orchestrator.py").read_text()
    said = set(re.findall(r'bus\.emit\("boot\.service_up", name="([a-z]+)"\)', boot))
    waited_for = re.search(r'self\._services_up\["([a-z]+)"\] = False', boot)      # those are said by name=name
    assert 'bus.emit("boot.service_up", name=name)' in boot and waited_for
    assert {name for name, _, _ in BOOT_MARKS} == said | {waited_for.group(1)} == {"voice", "whisper", "llm"}
    places = [at for _, at, _ in BOOT_MARKS]
    assert places == sorted(places) and 0 < places[0] and places[-1] < 1 - face_module.BOOT_SHORT_OF_A_MARK
    assert all(words and words != face_module.BOOT_LAST_WORDS for _, _, words in BOOT_MARKS)


# --- Once she has started ---------------------------------------------------------------

def test_once_started_the_face_is_at_rest(told):
    assert told.face.shows() == AT_REST
    assert told.listener("waiting").shows == ("rest", "", "")


def test_a_question_and_its_answer_from_the_wake_phrase_to_rest(told):
    assert told.wake_phrase().shows == ("listening", "", "")
    assert told.listener("listening").listener("transcribing").shows == ("listening", "", ""), "the dots, until the words"
    assert told.on("transcript.heard", text=QUESTION).shows == ("listening", "", ""), "written down: not shown yet"
    assert told.on("llm.started", text=QUESTION).shows == ("thinking", QUESTION, ""), "given to her to answer: shown"
    assert told.listener("waiting").shows == ("thinking", QUESTION, "")
    # The first sentence is asked for: Piper is making it, and nothing is heard yet.
    assert told.on("tts.started").shows == ("thinking", QUESTION, "")
    assert told.on("tts.sentence", text="The plumber is Dev Okafor.").shows == ("speaking", QUESTION, "The plumber is Dev Okafor.")
    assert told.on("llm.finished").shows == ("speaking", QUESTION, "The plumber is Dev Okafor.")
    assert told.on("tts.sentence", text="His number is 555 0177.").shows == ("speaking", QUESTION, "His number is 555 0177.")
    assert told.on("tts.finished").shows == ("after", QUESTION, "His number is 555 0177.")
    assert told.wait(face_module.STAYS_AFTER_AN_ANSWER_S - 0.1).shows == ("after", QUESTION, "His number is 555 0177.")
    assert told.wait(0.2).shows == ("rest", "", "")


def test_a_line_typed_on_the_dashboard_is_not_shown_on_the_face(told):
    """The Chat tab's line is answered there, in writing (device/upload.py): the face stays as it was, and a
    question spoken after it is shown as any is."""
    assert told.on("llm.started", text="What is on my list?", typed=3).shows == ("rest", "", "")
    assert told.on("llm.sentence", text="Milk and eggs.").on("llm.finished").shows == ("rest", "", "")
    assert told.question().shows == ("thinking", QUESTION, "")
    assert told.says("The plumber is Dev Okafor.").on("llm.finished").shows == ("speaking", QUESTION, "The plumber is Dev Okafor.")


def test_a_typed_line_answered_while_a_spoken_answer_is_said_leaves_that_answer_as_it_is(told):
    told.question().says("The plumber is Dev Okafor.").on("llm.finished")
    assert told.on("llm.started", text="And his number?", typed=4).on("llm.finished").shows == ("speaking", QUESTION, "The plumber is Dev Okafor.")
    assert told.on("tts.finished").shows == ("after", QUESTION, "The plumber is Dev Okafor.")


def test_the_listener_going_back_to_waiting_before_the_llm_starts_does_not_take_the_question_away(told):
    """The two come from different threads, in either order. Until it is given to her there is nothing to show."""
    told.wake_phrase().on("transcript.heard", text=QUESTION).listener("waiting")
    assert told.shows == ("rest", "", "")
    assert told.on("llm.started", text=QUESTION).shows == ("thinking", QUESTION, "")
    assert told.wait(60).shows == ("thinking", QUESTION, ""), "however long the answer takes"


def test_a_reply_of_one_sentence_that_the_model_has_finished_before_it_sounds(told):
    told.question().on("tts.started").on("llm.finished")
    assert told.shows == ("thinking", QUESTION, ""), "it is still to be heard"
    assert told.says("It is Dev Okafor.", first=False).on("tts.finished").shows == ("after", QUESTION, "It is Dev Okafor.")


def test_between_two_sentences_the_model_is_slow_over_the_face_shows_her_thinking_with_the_last_one(told):
    told.question().says("The first sentence.").on("tts.finished")
    assert told.shows == ("thinking", QUESTION, "The first sentence.")
    assert told.wait(60).shows == ("thinking", QUESTION, "The first sentence.")
    assert told.says("The second.").on("llm.finished").on("tts.finished").shows == ("after", QUESTION, "The second.")


def test_how_loud_her_voice_is_follows_the_speaker_and_is_nothing_once_she_has_finished(told):
    told.question().says("The plumber is Dev Okafor.")
    assert told.face.shows()["level"] == 0.6
    assert told.on("tts.amplitude", level=1.7).face.shows()["level"] == 1.0
    assert told.on("tts.amplitude", level=-0.2).face.shows()["level"] == 0.0
    told.on("tts.amplitude", level=0.9).on("llm.finished").on("tts.finished")
    assert told.face.shows()["level"] == 0.0


def test_nothing_was_said_after_the_wake_phrase(told):
    assert told.wake_phrase().wait(8).listener("waiting").shows == ("rest", "", "")


def test_a_noise_after_the_wake_phrase_leaves_the_face_listening_for_the_question(told):
    """The listener says "listening" again after a recording it does not answer, while the question may still come."""
    told.wake_phrase().listener("listening").listener("transcribing").listener("listening")
    assert told.shows == ("listening", "", "")
    assert told.listener("waiting").shows == ("rest", "", "")


def test_a_command_is_not_shown(told):
    """It was not given to her to answer: it is no conversation. Until 14 December it stayed three seconds."""
    told.wake_phrase().on("transcript.heard", text="Stop.")
    assert told.shows == ("listening", "", ""), "the dots, as for anything that is being written down"
    assert told.listener("waiting").shows == ("rest", "", "")


def test_a_reply_nothing_comes_of_leaves_the_question_for_a_moment_and_no_dots(told):
    """The model failed, or what it wrote was not fit to be said: llm.finished with nothing asked of the speaker."""
    assert told.question().on("llm.finished").shows == ("after", QUESTION, "")
    assert told.wait(face_module.STAYS_UNANSWERED_S + 0.1).shows == ("rest", "", "")


def test_a_reply_whose_only_sentence_cannot_be_made_into_sound(told):
    told.question().on("tts.started").on("llm.finished").on("tts.finished")
    assert told.shows == ("after", QUESTION, "")


def test_a_new_question_takes_the_last_conversation_off_the_face(told):
    told.question().says("The plumber is Dev Okafor.").on("llm.finished").on("tts.finished")
    assert told.wait(2).wake_phrase().shows == ("listening", "", "")
    assert told.wait(60).shows == ("listening", "", ""), "and the last one's time to stay is not this one's"


def test_an_answer_being_worked_out_shows_the_dots_and_not_the_answer_before(told):
    """Whatever the listener said or did not say in between: her bubble never holds the last answer
    while the next is worked out."""
    told.question().says("The plumber is Dev Okafor.").on("llm.finished").on("tts.finished")
    told.on("transcript.heard", text="What is his number?").on("llm.started", text="What is his number?")
    assert told.shows == ("thinking", "What is his number?", "")


def test_the_wake_phrase_while_an_answer_is_worked_out_begins_anew(told):
    told.question()
    assert told.wake_phrase().shows == ("listening", "", "")
    told.on("transcript.heard", text="Stop.").on("llm.finished").listener("waiting")
    assert told.shows == ("rest", "", ""), "the question that was stopped has gone, and the command is not shown"


def test_a_recorded_line_moves_the_ring_and_shows_no_words(told):
    """The welcome after the boot: the speaker says she speaks, and no sentence follows."""
    assert told.on("tts.started").on("tts.amplitude", level=0.8).shows == ("speaking", "", "")
    assert told.face.shows()["level"] == 0.8
    assert told.on("tts.finished").shows == ("rest", "", "")


# ----------------------------------------------------------------- only a conversation is in the bubbles
# The user at the panel, 14 December: "only conversations should appear in thread view with chat bubbles. For
# exmaple shutdown cancelled should not appear, or from now your voice unlocks me", and then: "only direct
# repsonses to questions asked shoulnd appear in thread as fontonuaiton of conversation being had. any speech
# that spart of UX, should not".

# What she says by herself and no model wrote, each as the app has it (the list of the lead's task).
NOT_AN_ANSWER = ["Shutdown cancelled.", "Restart cancelled.", "From now on your voice unlocks me.",
                 "Going to sleep. Say my name when you need me.", "I'm here. Go ahead.", "Hello. I'm here.",
                 "Hey, Elena. What shall we look at?", "Got it, I'll keep quiet.",
                 "I started without my documents' search, so I cannot answer from your documents."]


@pytest.mark.parametrize("line", NOT_AN_ANSWER)
def test_what_she_says_unasked_is_said_and_not_shown(told, line):
    assert told.says(line).shows == ("speaking", "", ""), "the face of her speaking, and no bubble"
    assert told.on("tts.amplitude", level=0.6).face.shows()["level"] == 0.6, "the ring moves with her voice"
    assert told.on("tts.finished").shows == ("rest", "", ""), "and nothing stays of it"


def test_her_reply_to_a_command_is_not_shown_and_neither_is_the_command(told):
    told.wake_phrase().on("transcript.heard", text="Quiet.").listener("waiting")
    assert told.says("Got it, I'll keep quiet.").shows == ("speaking", "", "")
    assert told.on("tts.finished").shows == ("rest", "", "")


def test_what_she_says_after_an_answer_has_ended_takes_that_conversation_off_the_face(told):
    told.question().says("The plumber is Dev Okafor.").on("llm.finished").on("tts.finished").wait(2)
    assert told.shows == ("after", QUESTION, "The plumber is Dev Okafor.")
    assert told.on("tts.started").shows == ("speaking", "", "")
    assert told.on("tts.sentence", text="Good night.").shows == ("speaking", "", "")
    assert told.on("tts.finished").shows == ("rest", "", "")


def test_every_sentence_of_her_answer_is_shown_though_the_reply_was_all_written_before_it_sounded(told):
    """The model has written a short reply before its first sound: its sentences are still her answer."""
    told.question().on("tts.started").on("llm.finished")
    assert told.shows == ("thinking", QUESTION, "")
    assert told.on("tts.sentence", text="The plumber is Dev Okafor.").shows == ("speaking", QUESTION, "The plumber is Dev Okafor.")
    assert told.on("tts.sentence", text="His number is 555 0177.").shows == ("speaking", QUESTION, "His number is 555 0177.")
    assert told.on("tts.finished").shows == ("after", QUESTION, "His number is 555 0177.")


def test_an_answer_said_in_two_runs_of_speech_is_shown_in_both(told):
    """The speaker ran out of sentences while the model was still writing: more of the answer is to come."""
    told.question().says("The plumber is Dev Okafor.").on("tts.finished")
    assert told.shows == ("thinking", QUESTION, "The plumber is Dev Okafor.")
    assert told.says("His number is 555 0177.").shows == ("speaking", QUESTION, "His number is 555 0177.")
    assert told.on("llm.finished").on("tts.finished").shows == ("after", QUESTION, "His number is 555 0177.")


def test_what_she_says_first_once_a_question_is_given_to_her_is_the_beginning_of_her_answer(told):
    """The phrase that fills the wait (the user, 14 December: "filler phrases are part of the conversation
    as reponses to user so should be part of thread"): said after the question is given to her, it is
    shown while she says it, as any sentence of the answer is."""
    told.question().says("Let me check the deductible on your home insurance.")
    assert told.shows == ("speaking", QUESTION, "Let me check the deductible on your home insurance.")
    assert told.says("It is 500 dollars.", first=False).shows == ("speaking", QUESTION, "It is 500 dollars.")


PHRASE = "Let me summarize your expenses for this month."


def test_the_phrase_that_fills_the_wait_gives_way_to_the_dots_when_she_has_said_it(told):
    """The user at a puck, 15 December: he asked for his expenses to be summarized, she said "Let me
    summarize your expenses for this month." and the answer came eleven seconds later (the 7B, reading
    2200 tokens). The phrase stood in her bubble all that time; he expected the dots, and without them
    it looked frozen, or finished. Heard, shown while it is heard, and then the dots."""
    told.question().on("llm.filler", text=PHRASE)
    assert told.shows == ("thinking", QUESTION, ""), "the dots, until its sound begins"
    assert told.says(PHRASE).shows == ("speaking", QUESTION, PHRASE), "it is part of the conversation, and shown as it is said"
    assert told.on("tts.finished").shows == ("thinking", QUESTION, ""), "said, and the answer is still worked out: the dots"
    assert told.wait(11).shows == ("thinking", QUESTION, "")
    assert told.on("tts.started").shows == ("thinking", QUESTION, ""), "the answer's first sentence is being made into sound"
    assert told.says("You spent 412 dollars.", first=False).shows == ("speaking", QUESTION, "You spent 412 dollars.")
    assert told.on("llm.finished").on("tts.finished").shows == ("after", QUESTION, "You spent 412 dollars.")


def test_an_answer_that_is_there_when_the_phrase_has_been_said_follows_it_with_no_dots_between(told):
    """The speaker has the answer's first sentence before the phrase's sound ends: it does not say that it
    has finished between the two."""
    told.question().on("llm.filler", text=PHRASE).says(PHRASE)
    assert told.says("You spent 412 dollars.", first=False).shows == ("speaking", QUESTION, "You spent 412 dollars.")
    assert told.on("tts.finished").shows == ("thinking", QUESTION, "You spent 412 dollars."), \
        "a sentence of the answer stays while the next is waited for"


def test_the_phrase_is_known_as_the_speaker_writes_it_for_the_screen(told):
    """The speaker gives the screen a sentence without the marks that are not read out, and with one blank
    between its words (`written` in speech/speaker.py)."""
    told.question().on("llm.filler", text=" Let me  check the **lease**. ").says("Let me check the lease.")
    assert told.shows == ("speaking", QUESTION, "Let me check the lease.")
    assert told.on("tts.finished").shows == ("thinking", QUESTION, "")


def test_a_phrase_that_was_never_said_does_not_take_a_sentence_of_the_answer_off_the_face(told):
    """The speaker says nothing of a phrase it drops (one with no letter in it, or the same word over and
    over). The first sentence is then the answer's, and stays."""
    told.question().on("llm.filler", text="...").says("You spent 412 dollars.").on("tts.finished")
    assert told.shows == ("thinking", QUESTION, "You spent 412 dollars.")
    told.question().on("llm.filler", text=PHRASE).says("You spent 412 dollars.").on("tts.finished")
    assert told.shows == ("thinking", QUESTION, "You spent 412 dollars.")
    assert told.says(PHRASE).on("tts.finished").shows == ("thinking", QUESTION, PHRASE), \
        "and the same words later in the answer are a sentence of it"


def test_a_question_without_a_phrase_is_not_given_the_one_of_the_question_before(told):
    told.question().on("llm.filler", text=PHRASE).on("llm.finished")       # written too late to be said, or called off
    told.question("And last month?").says(PHRASE).on("tts.finished")
    assert told.shows == ("thinking", "And last month?", PHRASE), "her answer's own words, as it happens"


def test_a_phrase_that_is_all_she_says_stays_as_her_answer_does(told):
    """The reply came to nothing after it (it was stopped, or the model wrote nothing that is said)."""
    told.question().on("llm.filler", text=PHRASE).says(PHRASE).on("llm.finished").on("tts.finished")
    assert told.shows == ("after", QUESTION, PHRASE)


def test_the_phrase_is_said_under_a_page_and_the_dots_are_there_when_the_page_closes(told):
    told.question().opens()
    told.on("llm.filler", text=PHRASE).says(PHRASE).on("tts.finished")
    assert told.page == "settings"
    told.face.back()
    assert told.shows == ("thinking", QUESTION, "")


def test_after_a_reply_that_nothing_came_of_what_she_says_is_not_an_answer(told):
    told.question().on("llm.finished")
    assert told.says("Going to sleep. Say my name when you need me.").shows == ("speaking", "", "")


def test_after_an_answer_that_was_stopped_what_she_says_is_not_an_answer(told):
    """Stopped mid-sentence (a tap that calls a shutdown off, "stop"): the speech ends, and the reply."""
    told.question().says("The plumber is Dev Okafor.").on("tts.finished").on("llm.finished")
    assert told.says("Shutdown cancelled.").shows == ("speaking", "", "")


def test_a_shutdown_begun_at_the_screen_while_the_reply_is_written_and_called_off_shows_nothing_of_either(told):
    """Nothing stops the reply when a shutdown is asked for at the screen, so "Shutdown cancelled." is given
    to the speaker among the answer's sentences, while the reply is still being written. The count took the
    conversation off the face, and the rest of the answer is said and not shown, as that line is."""
    told.question().says("The plumber is Dev Okafor.")
    told.on("shutdown.tick", secs_left=10, of=10).says("Shutting down in ten seconds. Tap the screen to cancel.", first=False)
    assert told.shows == ("shutdown", "", "")
    told.on("shutdown.called_off").on("tts.finished")
    assert told.shows == ("rest", "", ""), "no dots for an answer whose question is no longer there"
    assert told.says("Shutdown cancelled.").shows == ("speaking", "", "")
    assert told.says("His number is 555 0142.", first=False).shows == ("speaking", "", "")
    assert told.on("llm.finished").on("tts.finished").shows == ("rest", "", "")
    assert told.question("And the electrician?").says("Mara Voss.").shows == ("speaking", "And the electrician?", "Mara Voss."), \
        "the next question and its answer are shown as ever"


@pytest.mark.parametrize("count", ["shutdown.tick", "reset.tick"])
def test_a_count_begun_while_she_says_an_answer_that_is_all_written_shows_nothing_after_it(told, count):
    told.question().says("The plumber is Dev Okafor.").on("llm.finished")
    told.on(count, secs_left=10, of=10).says("In ten seconds. Tap the screen to cancel.", first=False)
    told.on("shutdown.called_off" if count == "shutdown.tick" else "reset.called_off").on("tts.finished")
    assert told.says("Cancelled.").shows == ("speaking", "", "")
    assert told.on("tts.finished").shows == ("rest", "", "")


def test_a_question_asked_after_her_greeting_and_its_answer_are_shown(told):
    """What he says back to her greeting is given to her to answer: that is a conversation."""
    told.says("I'm here. Go ahead.").on("tts.finished").on("listener.follow_up", open=True)
    assert told.shows == ("rest", "", "")
    told.listener("listening").listener("transcribing").on("transcript.heard", text=QUESTION)
    told.on("llm.started", text=QUESTION).listener("waiting")
    assert told.says("The plumber is Dev Okafor.").shows == ("speaking", QUESTION, "The plumber is Dev Okafor.")


def test_the_words_shown_are_the_ones_she_was_given_to_answer(told):
    """The app says them with "llm.started"; what was written down before is not what is shown."""
    told.wake_phrase().on("transcript.heard", text="who is the plumber")
    assert told.on("llm.started", text=QUESTION).shows == ("thinking", QUESTION, "")


def test_muting_clears_the_face_at_once_and_it_stays_at_rest(told):
    told.question().says("The plumber is Dev Okafor.")
    told.on("mute.toggled", muted=True)
    assert told.face.shows() == {**AT_REST, "muted": True}
    # The speaker and the LLM client stop, and say so.
    assert told.on("tts.finished").on("llm.finished").shows == ("rest", "", "")
    assert told.wait(60).on("mute.toggled", muted=False).face.shows()["muted"] is False
    assert told.question().shows == ("thinking", QUESTION, "")


def test_what_the_listener_was_in_the_middle_of_when_it_was_muted_is_not_shown(told):
    """Muted while Whisper ran: the listener still says what it heard and that the question may still come,
    and throws the words away."""
    told.wake_phrase().listener("listening").listener("transcribing").on("mute.toggled", muted=True)
    told.on("transcript.heard", text=QUESTION).listener("listening")
    assert told.face.shows() == {**AT_REST, "muted": True}
    assert told.on("mute.toggled", muted=False).listener("waiting").shows == ("rest", "", "")


# --- Asleep -----------------------------------------------------------------------------

def asleep(told):
    """As the conversation does it: she says she is going to sleep, and then that she sleeps."""
    told.wake_phrase().on("transcript.heard", text="Go to sleep.")
    return told.on("tts.started").on("sleep.begin").listener("waiting")


def test_told_to_sleep_the_face_is_dark_and_what_she_says_about_it_is_not_shown(told):
    assert asleep(told).shows == ("asleep", "", "")
    told.on("tts.sentence", text="Going to sleep. Say my name when you need me.").on("tts.amplitude", level=0.7)
    assert told.shows == ("asleep", "", "")
    assert told.on("tts.finished").wait(30).shows == ("asleep", "", "")


def test_asleep_nothing_that_is_heard_or_said_is_shown(told):
    asleep(told).on("tts.finished")
    told.wake_phrase().listener("transcribing").on("transcript.heard", text=QUESTION).listener("waiting")
    assert told.shows == ("asleep", "", "")
    assert told.on("llm.started").says("The plumber is Dev Okafor.").on("llm.finished").on("tts.finished").shows == ("asleep", "", "")
    assert told.on("mute.toggled", muted=True).shows == ("asleep", "", "")


def test_woken_the_face_is_at_rest_and_her_greeting_is_said_and_not_shown(told):
    """By a word or by a tap: the conversation says "sleep.wake" for both, and then greets."""
    asleep(told).on("tts.finished").wake_phrase().on("transcript.heard", text="Hello?")
    assert told.on("sleep.wake").face.shows() == AT_REST
    assert told.listener("waiting").says("Good morning. I'm here.").shows == ("speaking", "", "")


def test_woken_while_an_answer_was_being_worked_out_she_is_not_taken_to_be_working_on_one(told):
    """What happened while the face was dark is known when it is not."""
    asleep(told).on("llm.started").on("llm.finished").on("tts.finished").on("sleep.wake")
    assert told.says("Good morning. I'm here.").shows == ("speaking", "", ""), "her greeting: no answer, and no dots"
    assert told.on("tts.finished").shows == ("rest", "", "")


def test_being_woken_changes_nothing_on_a_face_that_is_not_asleep(told):
    told.question()
    assert told.on("sleep.wake").shows == ("thinking", QUESTION, "")


# --- Shutting down ----------------------------------------------------------------------

def counted(told, *seconds):
    for left in seconds:
        told.on("shutdown.tick", secs_left=left, of=10)
    return told


def test_told_to_shut_down_the_face_shows_the_seconds_and_nothing_of_the_conversation(told):
    told.wake_phrase().listener("transcribing").on("transcript.heard", text="Aura, shut down.")
    assert counted(told, 10).shows == ("shutdown", "", "")
    assert told.face.shows()["seconds"] == 10
    told.listener("waiting").says("Shutting down in ten seconds. Tap the screen to cancel.")
    assert told.shows == ("shutdown", "", "") and told.face.shows()["level"] == 0.6, "her voice moves the ring"
    assert told.on("tts.finished").wait(30).shows == ("shutdown", "", "")


def test_the_ring_is_where_it_will_be_when_the_second_that_is_running_ends(told):
    """So the face can move it there through that second, and it is gone when the last one ends."""
    rings = [(counted(told, left).face.shows()["seconds"], told.face.shows()["progress"]) for left in range(10, -1, -1)]
    assert rings == [(10, 0.9), (9, 0.8), (8, 0.7), (7, 0.6), (6, 0.5), (5, 0.4), (4, 0.3), (3, 0.2), (2, 0.1), (1, 0.0), (0, 0.0)]


def test_called_off_the_face_is_at_rest_with_the_whole_ring_and_she_says_so(told):
    counted(told, 10, 9, 8).on("tts.started")
    assert told.on("shutdown.called_off").face.shows() == AT_REST
    told.on("tts.finished")         # what she was saying is cut off
    assert told.says("Shutdown cancelled.").shows == ("speaking", "", ""), "said, and not shown"


def test_when_the_seconds_are_over_the_face_is_dark_and_nothing_brings_it_back(told):
    counted(told, 1, 0).says("Goodbye.").on("tts.finished")
    assert told.shows == ("shutdown", "", "") and told.face.shows()["seconds"] == 0
    assert told.on("shutdown.execute").shows == ("off", "", "")
    told.on("shutdown.called_off").on("sleep.wake").wake_phrase().on("transcript.heard", text=QUESTION)
    counted(told, 5).on("mute.toggled", muted=True).on("tts.started").wait(60)
    assert told.shows == ("off", "", "") and told.face.shows()["progress"] == 0.0


def test_only_the_count_being_called_off_ends_it(told):
    counted(told, 10, 9)
    told.on("sleep.wake").on("sleep.begin").on("mute.toggled", muted=True).wake_phrase().on("llm.started")
    assert told.shows == ("shutdown", "", "") and told.face.shows()["seconds"] == 9
    told.on("shutdown.called_off")
    assert told.face.shows() == {**AT_REST, "muted": True}


def test_a_count_being_called_off_changes_nothing_on_a_face_that_shows_none(told):
    told.question()
    assert told.on("shutdown.called_off").shows == ("thinking", QUESTION, "")


def test_while_she_starts_she_is_neither_put_to_sleep_nor_shut_down(starting):
    counted(starting.on("sleep.begin"), 10).on("shutdown.execute")
    assert starting.face.shows()["mode"] == "boot"
    assert starting.on("boot.complete").face.shows() == AT_REST


# --- The settings ----------------------------------------------------------------------

def test_the_settings_open_over_the_face_and_close_when_the_user_goes_back(told):
    assert told.opens().face.shows() == SETTINGS
    told.face.back()
    assert told.face.shows() == AT_REST


def test_a_page_the_face_does_not_have_is_not_opened(told):
    assert told.opens("alerts").page == "" and told.opens("").page == ""


def test_the_sound_page_shows_how_loud_the_loudspeaker_is_set_and_follows_it(told):
    assert told.opens("sound").face.shows()["volume"] == 75
    assert told.on("volume.changed", level=40).face.shows()["volume"] == 40
    told.face.back()
    assert told.page == "", "it was opened from the face"
    assert told.on("volume.changed", level=65).opens("sound").face.shows()["volume"] == 65, "changed while the page was shut"


def test_the_sound_page_closes_a_few_seconds_after_it_was_last_moved(told):
    """It is moved and left: half a minute of it in the clock's place is too long."""
    assert SOUND_STAYS_S == 5
    assert told.opens("sound").wait(SOUND_STAYS_S - 0.5).page == "sound"
    told.face.touched()
    assert told.wait(SOUND_STAYS_S - 0.5).page == "sound"
    assert told.wait(0.5).face.shows() == AT_REST


@pytest.mark.parametrize("page", ["general", "wifi", "security", "power"])
def test_the_settings_open_a_page_for_each_of_their_rows_and_back_returns_to_them(told, page):
    assert told.opens().opens(page).page == page
    told.face.back()
    assert told.page == "settings"
    told.face.back()
    assert told.page == ""


def test_each_page_asks_the_app_for_what_it_shows(told):
    """The settings say which network she is on and whether a pack is ready; General the pack; Security
    how things stand with the lock; the Power and sound pages have nothing to ask."""
    assert told.opens().face.asks() == [LOOK, UPDATE_LOOK, ZONE_LOOK, TOLD_LOOK]
    assert told.opens("general").face.asks() == [UPDATE_LOOK, ZONE_LOOK, SECURITY_LOOK]
    assert told.opens("wifi").face.asks() == [LOOK]
    assert told.opens("security").face.asks() == [("security.look", {})]
    assert told.opens("power").face.asks() == []
    assert told.opens("sound").face.asks() == []


def test_a_page_nobody_touches_closes_by_itself(told):
    assert PAGE_STAYS_S == 30, "half a minute (CLAUDE.md says so)"
    assert told.opens().wait(PAGE_STAYS_S - 0.5).page == "settings"
    assert told.wait(0.5).face.shows() == AT_REST


def test_a_page_that_is_touched_stays_that_much_longer(told):
    told.opens().wait(PAGE_STAYS_S - 1)
    told.face.touched()
    assert told.wait(PAGE_STAYS_S - 1).page == "settings"
    assert told.wait(1).page == ""


def test_a_page_opened_again_stays_its_whole_time(told):
    told.opens().wait(PAGE_STAYS_S - 1).face.back()
    assert told.opens().wait(PAGE_STAYS_S - 1).page == "settings"


def test_touching_the_face_with_no_page_open_changes_nothing(told):
    told.face.touched()
    assert told.wait(PAGE_STAYS_S).face.shows() == AT_REST


def test_the_wake_phrase_closes_the_page_and_the_conversation_is_shown(told):
    assert told.opens().wake_phrase().face.shows() == {**AT_REST, "mode": "listening", "turns": [{"who": "user", "says": ""}]}


def test_the_five_seconds_after_an_answer_listen_without_closing_a_page(told):
    """The ring says she is listening and the answer stays. A reply beginning does not close the page.
    The wake phrase does."""
    told.question().says("The plumber is Dev Okafor.").on("llm.finished").on("tts.finished").opens()
    told.on("listener.follow_up", open=True)
    assert told.page == "settings" and told.face.following
    assert told.shows == ("after", QUESTION, "The plumber is Dev Okafor.")
    told.listener("listening")
    assert told.page == "settings" and told.shows == ("listening", "", "")
    told.on("listener.follow_up", open=False).listener("waiting")
    assert told.page == "settings" and not told.face.following
    assert told.wake_phrase().page == ""


def test_when_the_five_seconds_pass_with_nothing_said_the_answer_stays(told):
    told.question().says("The plumber is Dev Okafor.").on("llm.finished").on("tts.finished")
    told.on("listener.follow_up", open=True)
    assert told.face.following and told.shows == ("after", QUESTION, "The plumber is Dev Okafor.")
    told.on("listener.follow_up", open=False).listener("waiting")
    assert not told.face.following and told.shows == ("after", QUESTION, "The plumber is Dev Okafor.")
    told.question().says("The plumber is Dev Okafor.")
    assert (told.shows, told.page) == (("speaking", QUESTION, "The plumber is Dev Okafor."), "")


def test_a_page_opened_while_she_answers_stays_and_the_answer_goes_on_underneath(told):
    """The user turns her down while she speaks: nothing she does closes the page then."""
    told.question().says("The plumber is Dev Okafor.").opens()
    assert told.on("tts.sentence", text="His number is 555 0177.").on("tts.amplitude", level=0.4).page == "settings"
    assert told.shows == ("speaking", QUESTION, "His number is 555 0177.") and told.face.shows()["level"] == 0.4
    assert told.on("llm.finished").on("tts.finished").listener("waiting").page == "settings"
    assert told.wait(8).face.shows() == SETTINGS, "the conversation has left the face under it"


def test_the_listener_going_back_to_waiting_does_not_close_the_page(told):
    """It says so whenever a recording came to nothing, and when the wake window is over."""
    assert told.opens().listener("waiting").page == "settings"
    assert told.listener("transcribing").page == "settings"


def test_what_she_says_unasked_does_not_close_the_page(told):
    assert told.opens().says("Shutdown cancelled.").on("tts.finished").page == "settings"


def test_muted_the_listener_does_not_close_the_page(told):
    """Muted, nothing the listener says is shown, so nothing takes the page's place."""
    told.on("mute.toggled", muted=True).opens().wake_phrase()
    assert told.face.shows() == {**SETTINGS, "muted": True}


def test_going_to_sleep_closes_the_page(told):
    assert told.opens().on("sleep.begin").face.shows() == {**AT_REST, "mode": "asleep"}
    assert told.on("sleep.wake").page == ""


def test_going_to_sleep_drops_a_password_a_code_and_a_report(told):
    """The same close as the command. A code that was on the screen is good no longer."""
    told.on_the_wifi_page().face.choose("Alder Home")
    told.on("sleep.begin")
    assert told.page == "" and told.face.choosing == "" and told.face.mode == "asleep"
    told.on("sleep.wake").opens("files").on("files.listed", **LETS_IN)
    told.face.by_phone()
    told.face.asks()
    told.on("sleep.begin")
    assert ("files.closed", {}) in told.face.asks() and told.face.code == "" and told.page == ""
    told.on("sleep.wake").opens("report").face.use_handle("Elena_Marsh")
    told.face.asks()
    told.on("sleep.begin")
    assert ("report.cancel", {}) in told.face.asks() and told.page == ""
    told.on("sleep.wake").opens("general").face.name_the_puck()
    told.on("sleep.begin")
    assert told.face.naming is False and told.page == ""


def test_shutting_down_closes_the_page_and_called_off_the_face_is_back_not_the_page(told):
    counted(told.opens(), 10)
    assert (told.shows[0], told.page) == ("shutdown", "")
    assert told.on("shutdown.called_off").face.shows() == AT_REST


def test_the_power_going_off_closes_the_page(told):
    assert told.opens().on("shutdown.execute").face.shows() == {**AT_REST, "mode": "off", "progress": 0.0}


def test_when_the_seconds_to_a_restart_are_over_the_face_is_dark_too(told):
    """The board starts again then ("restart.execute"), and what is on the face would stand there until it does."""
    told.on("shutdown.tick", secs_left=0, of=10, restart=True)
    assert told.shows[0] == "shutdown" and told.face.shows()["restarting"] is True
    assert told.on("restart.execute").shows == ("off", "", "")
    assert told.on("shutdown.called_off").wake_phrase().on("sleep.wake").shows[0] == "off", "and nothing brings it back"
    assert Told().opens().opens("power").on("restart.execute").page == "", "a page that was open is closed"


@pytest.mark.parametrize("meanwhile", ["starting", "asleep", "shutting down", "off"])
def test_no_page_opens_while_there_are_no_controls_on_the_face(meanwhile):
    told = Told(started=meanwhile != "starting")
    if meanwhile == "asleep":
        told.on("sleep.begin")
    elif meanwhile == "shutting down":
        counted(told, 10)
    elif meanwhile == "off":
        told.on("shutdown.execute")
    assert told.opens().page == ""
    assert told.wait(1).page == ""


# --- The Wi-Fi page --------------------------------------------------------------------

def test_the_settings_ask_which_networks_there_are_and_say_which_one_the_device_is_on(told):
    assert told.opens().face.asks() == [LOOK, ("update.look", {}), ZONE_LOOK, TOLD_LOOK] and told.face.asks() == [], "asked once"
    shown = told.hears(("Alder Home", 82, True, True), ("AlderGuest", 71, False, False), address="192.168.1.20").face.shows()
    assert (shown["network"], shown["address"], shown["looking"]) == ("Alder Home", "192.168.1.20", False)
    assert told.hears(*STREET).face.shows()["network"] == "", "on none"


def test_the_wifi_page_lists_the_networks_the_one_it_is_on_first_then_by_their_bars(told):
    told.opens().opens("wifi")
    assert (told.page, told.face.shows()["looking"]) == ("wifi", True)
    told.hears(("weak", 20, True, False), ("Zebra", 90, True, False), ("apple", 70, False, False), ("middling", 50, True, False),
               ("Home", 34, True, True), ("edge", 33, True, False), ("top", 67, True, False))
    assert told.face.shows()["networks"] == [
        {"name": "Home", "bars": 2, "locked": True, "joined": True, "office": False},
        {"name": "apple", "bars": 3, "locked": False, "joined": False, "office": False},
        {"name": "top", "bars": 3, "locked": True, "joined": False, "office": False},
        {"name": "Zebra", "bars": 3, "locked": True, "joined": False, "office": False},
        {"name": "middling", "bars": 2, "locked": True, "joined": False, "office": False},
        {"name": "edge", "bars": 1, "locked": True, "joined": False, "office": False},
        {"name": "weak", "bars": 1, "locked": True, "joined": False, "office": False}]


def test_the_list_stands_still_while_the_strengths_change_a_little(told):
    """Each time the networks are heard their strengths differ by a few points. A list that changed its
    order with them would move under the finger."""
    before = told.on_the_wifi_page().face.shows()["networks"]
    told.hears(("AlderGuest", 79, False, False), ("Alder Home", 74, True, False), ("Number 9", 45, True, False))
    assert told.face.shows()["networks"] == before


def test_while_the_list_is_shown_the_networks_are_asked_for_again_every_ten_seconds(told):
    told.opens().opens("wifi")
    assert told.face.asks() == [LOOK, ("update.look", {}), ZONE_LOOK, TOLD_LOOK, LOOK], "by the settings, and by the page"
    assert told.wait(WIFI_LOOKS_EVERY_S - 0.5).face.asks() == []
    assert told.wait(0.5).face.asks() == [LOOK]
    told.face.touched()
    assert told.wait(WIFI_LOOKS_EVERY_S).face.asks() == [LOOK] and WIFI_LOOKS_EVERY_S == 10
    told.face.back()
    told.face.asks()
    assert told.wait(WIFI_LOOKS_EVERY_S).face.asks() == [], "the settings ask when they open, and not again"


def test_looking_is_said_only_while_no_network_is_known(told):
    told.on_the_wifi_page()
    assert told.wait(WIFI_LOOKS_EVERY_S).face.shows()["looking"] is False
    told.hears()
    assert told.wait(WIFI_LOOKS_EVERY_S).face.shows()["looking"] is True
    assert told.hears().face.shows()["looking"] is False, "there are none"


def test_a_quick_answer_with_no_networks_in_it_keeps_the_page_looking_until_the_whole_answer(told):
    """Aura connectivity's 55c49b7f says the quick answer also when NetworkManager knows no network, with a cable:
    the page said there were none for the nine seconds of the listening anew (the lead, 17:17)."""
    told.opens().opens("wifi")
    assert told.hears(cable=True, more=True).face.shows()["looking"] is True, "still looking"
    assert told.hears(*STREET, more=True).face.shows()["looking"] is False, "the ones it knows are shown"
    assert told.hears(more=True).face.shows()["looking"] is True
    assert told.hears(cable=True).face.shows()["looking"] is False, "the whole answer: there are none"


def test_a_network_that_wants_a_password_is_asked_for_it(told):
    told.on_the_wifi_page().face.choose("Alder Home")
    assert told.wifi == {**ON_THE_LIST, "choosing": "Alder Home"} and told.face.asks() == []
    told.face.join("plum-tree-42")
    assert told.face.asks() == [("wifi.join", {"name": "Alder Home", "password": "plum-tree-42"})]
    assert told.wifi == {**ON_THE_LIST, "choosing": "Alder Home", "joining": "Alder Home"}, "at once, before the app says so"


def test_once_joined_the_list_is_back_with_that_network_first(told):
    told.on_the_wifi_page().face.choose("Number 9")
    told.face.join("plum-tree-42")
    told.on("wifi.joined", name="Number 9")
    assert told.wifi == ON_THE_LIST
    assert told.names == ["Number 9", "Alder Home", "AlderGuest"] and told.face.shows()["network"] == "Number 9"
    told.hears(("Number 9", 38, True, True), *STREET[:2], address="192.168.1.20")
    assert told.names == ["Number 9", "Alder Home", "AlderGuest"] and told.face.shows()["address"] == "192.168.1.20"


def test_joining_another_network_the_device_is_no_longer_said_to_be_on_the_one_before(told):
    told.on_the_wifi_page().hears(("Alder Home", 82, True, True), *STREET[1:], address="192.168.1.20")
    told.face.choose("AlderGuest")
    told.on("wifi.joined", name="AlderGuest")
    shown = told.face.shows()
    assert [(n["name"], n["joined"]) for n in shown["networks"]] == [("AlderGuest", True), ("Alder Home", False), ("Number 9", False)]
    assert shown["address"] == "", "the old address is not the new network's"


def test_a_password_that_is_refused_can_be_typed_again(told):
    told.on_the_wifi_page().face.choose("Alder Home")
    told.face.join("plum-tree-24")
    told.on("wifi.refused", name="Alder Home", why="The password was not accepted.")
    assert told.wifi == {**ON_THE_LIST, "choosing": "Alder Home", "refused": "The password was not accepted."}
    told.face.asks()
    told.face.join("plum-tree-42")
    assert told.face.asks() == [("wifi.join", {"name": "Alder Home", "password": "plum-tree-42"})]
    assert told.wifi == {**ON_THE_LIST, "choosing": "Alder Home", "joining": "Alder Home"}, "what was wrong before is no longer said"


def test_a_network_without_a_password_is_joined_when_it_is_tapped(told):
    told.on_the_wifi_page().face.choose("AlderGuest")
    assert told.face.asks() == [("wifi.join", {"name": "AlderGuest", "password": ""})]
    assert told.wifi == {**ON_THE_LIST, "joining": "AlderGuest"}
    told.on("wifi.refused", name="AlderGuest", why="It could not be joined.")
    assert told.wifi == {**ON_THE_LIST, "refused": "It could not be joined."}
    told.face.choose("Alder Home")
    assert told.wifi == {**ON_THE_LIST, "choosing": "Alder Home"}, "and what was refused is no longer said"


@pytest.mark.parametrize("tapped", ["a network that is not in the list", "another while one is being joined",
                                    "one while the page is not open"])
def test_a_tap_that_chooses_nothing(told, tapped):
    told.on_the_wifi_page().hears(("Alder Home", 82, True, True), *STREET[1:])
    if tapped == "another while one is being joined":
        told.face.choose("AlderGuest")
        told.face.asks()
    elif tapped == "one while the page is not open":
        told.face.back()
        told.face.asks()
    before = told.wifi
    told.face.choose("Nowhere" if tapped == "a network that is not in the list" else "Number 9")
    assert told.wifi == before and told.face.asks() == []


@pytest.mark.parametrize("when", ["no network was chosen", "nothing was typed", "it is being joined already", "the page is not open"])
def test_a_password_is_not_sent(told, when):
    told.on_the_wifi_page()
    if when != "no network was chosen":
        told.face.choose("Alder Home")
    if when == "it is being joined already":
        told.face.join("plum-tree-42")
    elif when == "the page is not open":
        told.on("sleep.begin").on("sleep.wake")
    told.face.asks()
    told.face.join("" if when == "nothing was typed" else "plum-tree-42")
    assert told.face.asks() == []


# The user, 24 December: "A network that hides its name is left off the list. A network that asks for a user
# name as well as a password, as some offices do, is not handled. This needs to be added. What about networks
# that require a confirmation on a browser before joining?" The bus is Aura connectivity's (device/wifi.py).
OFFICE = {"name": "Kestrel Works", "signal": 70, "locked": True, "joined": False, "office": True}
CHECK = ("wifi.check", {})


def steps(told):
    shown = told.face.shows()
    return {name: shown[name] for name in ("step", "choosing", "hidden", "joining", "refused")}


def test_the_keys_are_up_for_a_password_of_a_network_that_wants_one(told):
    told.on_the_wifi_page().face.choose("Alder Home")
    assert steps(told) == {"step": "password", "choosing": "Alder Home", "hidden": False, "joining": "", "refused": ""}


def test_an_office_network_asks_for_a_user_name_then_the_password_and_both_go_with_the_join(told):
    told.on_the_wifi_page().on("wifi.networks", networks=[OFFICE])
    told.face.choose("Kestrel Works")
    assert steps(told)["step"] == "user"
    told.face.join("not-yet-a-password")
    assert told.face.asks() == [], "not before the user name"
    told.face.next_step("")
    assert steps(told)["step"] == "user", "a user name is something"
    told.face.next_step("j.okafor")
    assert steps(told)["step"] == "password"
    told.face.join("made-up-pass")
    assert told.face.asks() == [("wifi.join", {"name": "Kestrel Works", "password": "made-up-pass", "user": "j.okafor"})]
    told.on("wifi.refused", name="Kestrel Works", why="The user name or password was not accepted.")
    assert steps(told) == {"step": "password", "choosing": "Kestrel Works", "hidden": False, "joining": "",
                           "refused": "The user name or password was not accepted."}
    told.face.back()
    told.face.asks()
    told.face.choose("Kestrel Works")
    assert steps(told)["step"] == "user", "the user name is typed again, and may be what was wrong"
    told.face.next_step("j.okafor2")
    told.face.join("made-up-pass")
    assert told.face.asks()[-1] == ("wifi.join", {"name": "Kestrel Works", "password": "made-up-pass", "user": "j.okafor2"})


def test_a_network_that_does_not_say_its_name_is_joined_by_the_name_typed_with_or_without_a_password(told):
    told.on_the_wifi_page().face.other()
    assert steps(told) == {"step": "name", "choosing": "", "hidden": True, "joining": "", "refused": ""}
    for not_a_name in ("", "   ", "x" * 33, "é" * 17):
        told.face.next_step(not_a_name)
        assert steps(told)["step"] == "name", f"{not_a_name!r}: 32 bytes at the most, and something"
    told.face.next_step("Back Room")
    assert steps(told) == {"step": "password", "choosing": "Back Room", "hidden": True, "joining": "", "refused": ""}
    told.face.join("")
    assert told.face.asks() == [("wifi.join", {"name": "Back Room", "password": "", "hidden": True})]
    told.on("wifi.refused", name="Back Room", why="No network of that name was found.")
    told.face.join("plum-tree-42")
    assert told.face.asks() == [("wifi.join", {"name": "Back Room", "password": "plum-tree-42", "hidden": True})]
    told.on("wifi.joined", name="Back Room")
    assert steps(told) == {"step": "", "choosing": "", "hidden": False, "joining": "", "refused": ""}


@pytest.mark.parametrize("when", ["the Wi-Fi is off", "a network is being joined", "the page is not open"])
def test_other_network_does_nothing(told, when):
    told.on_the_wifi_page()
    if when == "the Wi-Fi is off":
        told.face.switch(False)
    elif when == "a network is being joined":
        told.face.choose("AlderGuest")
    else:
        told.face.back()
    told.face.asks()
    told.face.other()
    assert steps(told)["step"] == ""


def test_the_wake_phrase_does_not_close_the_page_while_a_name_is_typed(told):
    told.on_the_wifi_page().face.other()
    assert told.wake_phrase().face.shows()["page"] == "wifi" and steps(told)["step"] == "name"


def on_a_network_that_wants_its_page_confirmed(told):
    told.on_the_wifi_page().face.choose("AlderGuest")
    told.on("wifi.joined", name="AlderGuest").hears(("AlderGuest", 71, False, True), STREET[0])
    told.on("wifi.online", name="AlderGuest", state="portal", url="http://login.example.test/start")
    told.face.asks()
    return told


def test_a_network_that_wants_its_page_confirmed_has_a_row_that_opens_it_on_the_face(told):
    told.on_the_wifi_page().face.choose("AlderGuest")
    told.on("wifi.joined", name="AlderGuest").hears(("AlderGuest", 71, False, True), STREET[0])
    assert told.face.shows()["signIn"] is False
    told.face.open("portal")
    assert told.face.shows()["page"] == "wifi", "no page to confirm: nothing opens"
    told.on("wifi.online", name="AlderGuest", state="portal", url="http://login.example.test/start")
    shown = told.face.shows()
    assert (shown["signIn"], shown["online"], shown["portal"]) == (True, "portal", "http://login.example.test/start")
    told.face.open("portal")
    assert told.face.shows()["page"] == "portal"


def test_while_the_page_is_shown_the_app_is_asked_whether_it_lets_the_device_through_and_then_the_list_says_so(told):
    on_a_network_that_wants_its_page_confirmed(told).face.open("portal")
    assert told.face.asks() == []
    assert told.wait(PORTAL_CHECKS_EVERY_S).face.asks() == [CHECK]
    told.wait(3).face.portal_loaded()
    assert told.face.asks() == [CHECK], "a page loaded: it may be the one that says it is done"
    told.wait(1).face.portal_loaded()
    assert told.face.asks() == [], "not twice in a second or two"
    told.on("wifi.online", name="AlderGuest", state="full", url="")
    shown = told.face.shows()
    assert (shown["page"], shown["signIn"], shown["online"]) == ("wifi", False, "full")


def test_back_from_the_page_asks_again_and_goes_to_the_list(told):
    on_a_network_that_wants_its_page_confirmed(told).face.open("portal")
    told.face.back()
    assert told.face.asks()[0] == CHECK and told.face.shows()["page"] == "wifi"


def test_the_page_stays_while_it_is_used_and_the_wake_phrase_does_not_close_it(told):
    on_a_network_that_wants_its_page_confirmed(told).face.open("portal")
    assert told.wake_phrase().face.shows()["page"] == "portal"
    assert told.wait(PAGE_STAYS_S * 2).face.shows()["page"] == "portal"
    assert told.wait(PORTAL_STAYS_S).face.shows()["page"] == "", "nobody at it for five minutes"


def test_what_was_said_of_another_network_or_of_one_the_device_left_signs_nothing_in(told):
    on_a_network_that_wants_its_page_confirmed(told).face.open("portal")
    told.hears(("AlderGuest", 71, False, False), STREET[0])
    shown = told.face.shows()
    assert (shown["page"], shown["signIn"]) == ("wifi", False), "it is on no network now"
    told.hears(("AlderGuest", 71, False, True), STREET[0])
    told.on("wifi.online", name="Alder Home", state="portal", url="http://login.example.test/start")
    assert told.face.shows()["signIn"] is False


def test_back_goes_from_the_password_to_the_list_from_the_list_to_the_settings_and_from_them_to_the_face(told):
    told.on_the_wifi_page().face.choose("Alder Home")
    told.on("wifi.refused", name="Alder Home", why="The password was not accepted.")
    told.face.back()
    assert told.wifi == ON_THE_LIST and told.face.asks() == [LOOK], "and the list is brought up to date"
    told.face.back()
    assert told.page == "settings" and told.face.asks() == [LOOK, ("update.look", {}), ZONE_LOOK, TOLD_LOOK]
    told.face.back()
    assert told.page == "" and told.face.asks() == []


def test_the_page_can_be_left_while_a_network_is_being_joined_and_the_settings_say_when_it_is(told):
    told.on_the_wifi_page().face.choose("Alder Home")
    told.face.join("plum-tree-42")
    told.face.back()
    assert told.wifi == {**ON_THE_LIST, "joining": "Alder Home"}, "the list says it is being joined"
    told.face.back()
    assert told.page == "settings" and told.face.shows()["network"] == ""
    assert told.on("wifi.joined", name="Alder Home").face.shows()["network"] == "Alder Home"
    assert told.wifi == {**ON_THE_LIST, "page": "settings"}


def test_while_no_list_is_shown_the_networks_are_not_asked_for(told):
    """While a password is typed, and while a network is joined: the app looks itself when that is over."""
    told.on_the_wifi_page().face.choose("Alder Home")
    assert told.wait(WIFI_LOOKS_EVERY_S).face.asks() == []
    told.face.back()
    told.face.choose("AlderGuest")
    told.face.asks()
    assert told.wait(WIFI_LOOKS_EVERY_S).face.asks() == []
    told.on("wifi.joined", name="AlderGuest")
    assert told.wait(WIFI_LOOKS_EVERY_S).face.asks() == [LOOK]


def test_the_wake_phrase_does_not_take_a_password_that_is_being_typed(told):
    told.on_the_wifi_page().face.choose("Alder Home")
    told.question().says("The plumber is Dev Okafor.").on("llm.finished").on("tts.finished")
    assert told.wifi == {**ON_THE_LIST, "choosing": "Alder Home"} and told.shows[0] == "after"
    told.face.back()
    assert told.wake_phrase().page == "", "but it takes the list"


def test_the_wifi_page_stays_while_a_network_is_being_joined_and_for_its_time_after(told):
    told.on_the_wifi_page().face.choose("AlderGuest")
    assert told.wait(PAGE_STAYS_S + 20).page == "wifi", "NetworkManager may take longer than a page stays"
    told.on("wifi.refused", name="AlderGuest", why="It could not be joined.")
    assert told.wait(PAGE_STAYS_S - 1).wifi == {**ON_THE_LIST, "refused": "It could not be joined."}, "long enough to be read"
    assert told.wait(1).page == ""
    told.on_the_wifi_page().face.choose("AlderGuest")
    told.wait(PAGE_STAYS_S + 20).on("wifi.joined", name="AlderGuest")
    assert told.wait(PAGE_STAYS_S - 1).page == "wifi", "and long enough to see that it joined"
    assert told.wait(1).page == ""


def test_what_was_refused_is_not_said_again_when_the_page_is_opened_again(told):
    told.on_the_wifi_page().face.choose("AlderGuest")
    told.on("wifi.refused", name="AlderGuest", why="It could not be joined.").face.back()
    assert told.wifi == {**ON_THE_LIST, "page": "settings"}
    assert told.opens("wifi").wifi == ON_THE_LIST


@pytest.mark.parametrize("closed_by", ["sleep", "a shutdown", "nobody touching it"])
def test_a_page_that_closes_takes_the_password_view_with_it(told, closed_by):
    told.on_the_wifi_page().face.choose("Alder Home")
    told.on("wifi.refused", name="Alder Home", why="The password was not accepted.")
    if closed_by == "sleep":
        told.on("sleep.begin").on("sleep.wake")
    elif closed_by == "a shutdown":
        counted(told, 10).on("shutdown.called_off")
    else:
        told.wait(PAGE_STAYS_S)
    assert told.wifi == {**ON_THE_LIST, "page": ""}
    assert told.opens().opens("wifi").wifi == ON_THE_LIST, "opened again it is the list"


def test_what_the_app_says_of_the_wifi_while_no_page_is_open_is_kept_for_the_settings(told):
    told.hears(("Alder Home", 82, True, True), address="192.168.1.20")
    assert told.face.shows() == {**AT_REST, "networks": [{"name": "Alder Home", "bars": 3, "locked": True, "joined": True, "office": False}],
                                 "network": "Alder Home", "address": "192.168.1.20"}
    assert told.opens().face.shows()["looking"] is False, "there is one to show meanwhile"


# --- The network the device is on, and forgetting it -----------------------------------

ON_ALDER_HOME = (("Alder Home", 82, True, True), *STREET[1:])


def test_the_network_the_device_is_on_is_shown_alone_when_it_is_tapped(told):
    told.on_the_wifi_page().hears(*ON_ALDER_HOME, address="192.168.1.20").face.choose("Alder Home")
    assert told.wifi == ON_THE_LIST and told.face.shows()["about"] == "Alder Home" and told.face.asks() == []
    told.face.choose("AlderGuest")
    assert told.face.asks() == [], "the list is not there to be tapped"
    told.face.back()
    assert told.face.shows()["about"] == "" and told.page == "wifi" and told.face.asks() == [LOOK], "back to the list"


def test_forgetting_it_the_device_is_on_none_and_the_list_is_back(told):
    told.on_the_wifi_page().hears(*ON_ALDER_HOME, address="192.168.1.20").face.choose("Alder Home")
    told.face.forget()
    assert told.face.asks() == [("wifi.forget", {"name": "Alder Home"})]
    shown = told.face.shows()
    assert (shown["about"], shown["network"], shown["address"], shown["page"]) == ("", "", "", "wifi"), "at once"
    assert told.names == ["Alder Home", "AlderGuest", "Number 9"], "it is still there, to be joined again"
    told.face.forget()
    assert told.face.asks() == [], "once"


def test_a_network_that_could_not_be_forgotten_is_said_on_the_list(told):
    told.on_the_wifi_page().hears(*ON_ALDER_HOME).face.choose("Alder Home")
    told.face.forget()
    told.on("wifi.refused", name="Alder Home", why="It could not be forgotten.").hears(*ON_ALDER_HOME)
    assert told.wifi == {**ON_THE_LIST, "refused": "It could not be forgotten."}
    assert told.face.shows()["network"] == "Alder Home"


def test_nothing_is_forgotten_from_the_list(told):
    told.on_the_wifi_page().hears(*ON_ALDER_HOME).face.forget()
    assert told.face.asks() == [] and told.face.shows()["network"] == "Alder Home"


def test_the_network_shown_alone_gives_way_to_the_list_when_the_device_is_no_longer_on_it(told):
    told.on_the_wifi_page().hears(*ON_ALDER_HOME).face.choose("Alder Home")
    assert told.hears(*ON_ALDER_HOME).face.shows()["about"] == "Alder Home", "still on it"
    assert told.wait(WIFI_LOOKS_EVERY_S).face.asks() == [LOOK], "and it goes on asking"
    assert told.hears(*STREET).face.shows()["about"] == "" and told.page == "wifi"


@pytest.mark.parametrize("closed_by", ["the wake phrase", "sleep", "nobody touching it"])
def test_a_page_that_closes_takes_the_network_shown_alone_with_it(told, closed_by):
    told.on_the_wifi_page().hears(*ON_ALDER_HOME).face.choose("Alder Home")
    if closed_by == "the wake phrase":
        told.wake_phrase().listener("waiting")
    elif closed_by == "sleep":
        told.on("sleep.begin").on("sleep.wake")
    else:
        told.wait(PAGE_STAYS_S)
    assert (told.page, told.face.shows()["about"]) == ("", "")
    assert told.opens().opens("wifi").face.shows()["about"] == "", "opened again it is the list"


# --- Switching the Wi-Fi off and on ----------------------------------------------------

def test_switched_off_there_are_no_networks_and_none_are_asked_for(told):
    told.on_the_wifi_page().hears(*ON_ALDER_HOME, address="192.168.1.20").face.switch(False)
    assert told.face.asks() == [("wifi.switch", {"on": False})]
    shown = told.face.shows()
    assert (shown["radio"], shown["networks"], shown["network"], shown["address"], shown["looking"]) == (False, [], "", "", False)
    told.face.touched()
    assert told.wait(WIFI_LOOKS_EVERY_S * 2).face.asks() == [] and told.page == "wifi"
    told.face.switch(False)
    assert told.face.asks() == [], "it is off already"


def test_switched_on_again_the_networks_are_looked_for(told):
    told.on_the_wifi_page().hears(on=False)
    assert told.face.shows()["radio"] is False, "as the app says it is"
    assert told.wait(WIFI_LOOKS_EVERY_S + 5).face.asks() == []
    told.face.switch(True)
    assert told.face.asks() == [("wifi.switch", {"on": True})]
    assert (told.face.shows()["radio"], told.face.shows()["looking"]) == (True, True)
    assert told.wait(1).face.asks() == [], "the app looks itself when it has switched"
    assert told.wait(WIFI_LOOKS_EVERY_S - 1).face.asks() == [LOOK], "and the face goes on asking"
    assert told.hears(*STREET).face.shows()["looking"] is False


def test_what_was_refused_is_no_longer_said_once_the_wifi_is_switched(told):
    told.on_the_wifi_page().face.choose("AlderGuest")
    told.on("wifi.refused", name="AlderGuest", why="It could not be joined.").face.switch(False)
    assert told.wifi == ON_THE_LIST


@pytest.mark.parametrize("when", ["the page is not open", "a password is being typed", "a network is shown alone",
                                  "a network is being joined"])
def test_the_wifi_is_not_switched(told, when):
    told.on_the_wifi_page().hears(*ON_ALDER_HOME)
    if when == "the page is not open":
        told.face.back()
    elif when == "a password is being typed":
        told.face.choose("Number 9")
    elif when == "a network is shown alone":
        told.face.choose("Alder Home")
    else:
        told.face.choose("AlderGuest")
    told.face.asks()
    told.face.switch(False)
    assert told.face.asks() == [] and told.face.shows()["radio"] is True


def test_the_settings_are_told_when_the_wifi_is_off(told):
    assert told.hears(on=False).opens().face.shows()["radio"] is False
    assert told.hears(*STREET).face.shows()["radio"] is True, "said with the networks, on unless the app says otherwise"


# --- The Wi-Fi page opens by itself after a start on no network ------------------------

def test_when_she_has_started_on_no_network_the_wifi_page_opens_and_stays_until_it_is_touched(starting):
    assert starting.on("boot.complete").face.asks() == [LOOK, TOLD_LOOK], "she asks which networks there are, and what she keeps"
    assert starting.page == "", "not before the app has said"
    assert starting.hears(*STREET).page == "wifi"
    assert starting.face.asks() == [LOOK], "the page asks, as it does when the user opens it"
    assert starting.wait(PAGE_STAYS_S * 20).page == "wifi", "whoever plugged it in may be a while"
    starting.face.touched()
    assert starting.wait(PAGE_STAYS_S - 1).page == "wifi" and starting.wait(1).page == "", "then it is a page like any other"


def test_with_no_networks_in_reach_it_opens_as_well(starting):
    assert starting.on("boot.complete").hears().page == "wifi"


def test_it_waits_for_what_networkmanager_hears_when_it_has_listened_anew(starting):
    """What it knew before may be from before the device joined its network, a moment ago."""
    assert starting.on("boot.complete").hears(*STREET, more=True).page == ""
    assert starting.hears(("Alder Home", 82, True, True), *STREET[1:]).page == ""
    assert starting.hears(*STREET).page == "", "and what it hears later opens nothing: she asked once"


@pytest.mark.parametrize("because, said", [
    ("the device is on a network", {"networks": [{"name": "Alder Home", "signal": 82, "locked": True, "joined": True}]}),
    ("it is on a network by cable", {"networks": [], "cable": True}),
    ("the Wi-Fi is switched off, which somebody did", {"networks": [], "on": False}),
])
def test_the_wifi_page_does_not_open_by_itself_when(starting, because, said):
    assert starting.on("boot.complete").on("wifi.networks", **said).page == ""
    assert starting.hears(*STREET).page == "", "nor later"


def test_it_does_not_open_over_what_the_user_has_begun_to_say(starting):
    starting.on("boot.complete").wake_phrase()
    assert starting.hears(*STREET).page == "" and starting.shows[0] == "listening"
    assert starting.listener("waiting").hears(*STREET).page == "", "nor after"


def test_it_does_not_take_the_place_of_a_page_the_user_has_opened(starting):
    assert starting.on("boot.complete").opens().hears(*STREET).page == "settings"


def test_it_opens_under_her_welcome_and_stays_through_it(starting):
    starting.on("boot.complete").says("Welcome back.")
    assert starting.hears(*STREET).page == "wifi"
    assert starting.on("tts.finished").wait(PAGE_STAYS_S * 2).page == "wifi"


def test_she_does_not_ask_for_the_networks_before_she_has_started(starting):
    assert starting.loaded("voice").loaded("whisper").wait(5).face.asks() == []
    assert starting.hears(*STREET).page == "", "and what the app says meanwhile opens nothing"
    assert starting.on("boot.complete").hears(*STREET).page == "wifi"


# --- The files page --------------------------------------------------------------------

FILES_LOOK = ("files.look", {})
OPENED, CLOSED = ("files.opened", {}), ("files.closed", {})
QR = ["1110111", "1010101", "1110111"]         # stands for the rows of a QR code
DOCUMENTS = [{"name": "car_insurance.pdf", "passages": 7}, {"name": "holiday_photos.pdf", "error": "there is no text in it"},
             {"name": "jury_summons.pdf"}, {"name": "empty.txt", "passages": 0}]
# What the app says while the page shows what a phone or a computer is let in with, and when it lists the documents.
LETS_IN = {"link": "https://192.168.1.20:8080", "qr": QR, "code": "418205", "let_in": "",
           "paired": 0, "documents": DOCUMENTS}
LISTED = {**LETS_IN, "qr": [], "code": ""}


def files(told) -> dict:
    shown = told.face.shows()
    return {name: shown[name] for name in ("page", "files", "where", "qr", "code", "connected", "paired")}


def test_the_files_page_opens_on_what_a_phone_or_a_computer_is_let_in_with(told):
    assert told.opens("files").face.asks() == [OPENED, FILES_LOOK, LOOK], "and which network it must be on"
    assert files(told) == {"page": "files", "files": "connect", "where": "", "qr": [], "code": "", "connected": "", "paired": 0}
    assert files(told.on("files.listed", **LETS_IN)) == {
        "page": "files", "files": "connect", "where": "192.168.1.20", "qr": QR, "code": "418 205", "connected": "",
        "paired": 0}, "the address as it is typed, and the digits as they are read out"
    assert "password" not in told.face.shows()


def test_a_name_set_for_the_puck_is_the_address_a_computer_types(told):
    """kitchen.local, and no port: a browser given the name alone asks port 443 or 80, and since 13 December
    the page answers there too (the user, 14 December: "port no longer needed to be typed"). The QR code keeps
    the link as the app gives it, port and all, which a phone's camera reads."""
    told.face.puck = "kitchen"
    told.opens("files").on("files.listed", **{**LETS_IN, "name": "aura-k7m2.local"})
    assert files(told)["where"] == "kitchen.local" and files(told)["qr"] == QR
    assert files(told.on("files.listed", **{**LETS_IN, "name": ""}))["where"] == "kitchen.local", "announced or not"
    assert files(told.on("files.listed", **{**LETS_IN, "link": "https://192.168.1.20:8443"}))["where"] == "kitchen.local", "whatever port the link has"
    assert files(told.on("files.listed", **{**LETS_IN, "link": "", "qr": []}))["where"] == "", "on no network there is nothing to type"
    told.on("files.listed", **LETS_IN)
    told.face.by_phone()
    assert told.face.way == "phone"
    told.face.back()
    assert told.face.way == "" and told.page == "files", "back from a phone returns to the question"
    told.face.by_computer()
    assert told.face.way == "computer"
    told.face.back()
    told.face.back()
    assert told.page == "", "and from the question, back leaves the page"


def test_a_name_for_the_puck_is_letters_numbers_and_hyphens(told):
    told.opens("settings").face.name_the_puck()
    assert told.face.naming is False, "the name is on General"
    told.opens("general").face.asks()
    told.face.name_the_puck()
    assert told.face.naming is True
    told.face.use_puck_name("Living Room")
    assert told.face.puck == "living-room" and told.face.naming is False
    assert told.face.asks() == [("puck.named", {"name": "living-room"})]
    told.face.name_the_puck()
    told.face.use_puck_name("1kitchen")
    assert told.face.puck == "living-room" and told.face.name_why == "Use letters, numbers and a hyphen"
    told.face.back()
    assert told.face.naming is False and told.page == "general", "back from the keys returns to General"


def test_a_name_set_while_the_address_is_known_takes_its_place(told):
    """The address is the page's from then on, before the app says the files again."""
    told.opens("files").on("files.listed", **{**LETS_IN, "name": "aura-k7m2.local"})
    told.face.back()
    told.opens("general").face.name_the_puck()
    told.face.use_puck_name("Hall")
    assert told.face.shows()["where"] == "hall.local"


def test_where_the_device_has_a_name_on_the_network_it_is_what_a_computer_is_given(told):
    """Without the port the link has. The QR code is the app's and keeps the link."""
    told.opens("files").on("files.listed", **{**LETS_IN, "name": "aura-k7m2.local"})
    assert files(told)["where"] == "aura-k7m2.local" and files(told)["qr"] == QR
    assert files(told.on("files.listed", **{**LETS_IN, "name": ""}))["where"] == "192.168.1.20", "announced no longer: the numbers"
    assert files(told.on("files.listed", **{**LETS_IN, "link": "https://192.168.1.20", "name": ""}))["where"] == "192.168.1.20"
    assert files(told.on("files.listed", **{**LETS_IN, "link": "", "name": "aura-k7m2.local", "qr": []}))["where"] == ""


def test_the_documents_are_listed_as_the_app_has_them(told):
    shown = told.opens("files").on("files.listed", **LETS_IN).face.shows()
    assert shown["documents"] == [
        {"name": "car_insurance.pdf", "label": "car_insurance.pdf", "state": "ready", "says": "Ready to be asked about"},
        {"name": "holiday_photos.pdf", "label": "holiday_photos.pdf", "state": "refused", "says": "Cannot be used: there is no text in it"},
        {"name": "jury_summons.pdf", "label": "jury_summons.pdf", "state": "reading", "says": "Waiting to be read"},
        {"name": "empty.txt", "label": "empty.txt", "state": "ready", "says": "Ready to be asked about"}], "in the app's order: by name"


def test_a_document_is_being_read_when_the_app_says_how_far_and_waits_to_be_read_until_then(told):
    """The ingest reads one file at a time and says how far it is with that one ("progress"). Until 16 December
    every file that was not read said "Being read"; the user, asked, had one whose turn has not come say so."""
    waits, begun = {"name": "jury_summons.pdf"}, {"name": "jury_summons.pdf", "progress": 0.0}
    told.opens("files").on("files.listed", **{**LETS_IN, "documents": [waits, {"name": "notes.txt"}]})
    assert rows(told) == [("jury_summons.pdf", "reading", "Waiting to be read"), ("notes.txt", "reading", "Waiting to be read")]
    told.on("files.listed", **{**LETS_IN, "documents": [begun, {"name": "notes.txt"}]})
    assert rows(told) == [("jury_summons.pdf", "reading", "Being read"), ("notes.txt", "reading", "Waiting to be read")]
    told.on("files.listed", **{**LETS_IN, "documents": [{"name": "jury_summons.pdf", "progress": 0.99}, {"name": "notes.txt"}]})
    assert rows(told)[0] == ("jury_summons.pdf", "reading", "Being read"), "how far is not said on the panel"


def test_while_the_files_page_is_shown_the_documents_are_asked_for_again_every_two_seconds(told):
    """One that has just been sent is seen arriving, and then read. And the digits may have changed."""
    told.opens("files").face.asks()
    assert told.wait(FILES_LOOK_EVERY_S - 0.5).face.asks() == []
    assert told.wait(0.5).face.asks() == [FILES_LOOK] and FILES_LOOK_EVERY_S == 2
    assert told.wait(FILES_LOOK_EVERY_S).face.asks() == [FILES_LOOK]
    told.face.back()
    assert told.face.asks() == [CLOSED], "back goes to the face, and what was shown lets nothing in any more"
    assert told.page == "" and told.wait(FILES_LOOK_EVERY_S * 3).face.asks() == [], "and it asks no more"


def test_on_no_network_the_files_page_has_no_address_to_give(told):
    told.opens("files").on("files.listed", **{**LETS_IN, "link": "", "qr": [], "documents": []})
    assert files(told) == {"page": "files", "files": "connect", "where": "", "qr": [], "code": "418 205", "connected": "",
                           "paired": 0}
    assert told.face.shows()["documents"] == []


def test_when_a_phone_is_let_in_the_page_says_so_and_lists_the_documents(told):
    told.opens("files").on("files.listed", **LETS_IN).face.asks()
    told.on("files.listed", **{**LETS_IN, "qr": [], "let_in": "phone", "paired": 1})
    assert files(told) == {"page": "files", "files": "documents", "where": "192.168.1.20", "qr": [], "code": "",
                           "connected": "phone", "paired": 1}
    assert told.face.asks() == [CLOSED], "the digits were still good, and are not on the screen any more"
    # The app then says that nothing was let in, since nothing can be: the page goes on saying what was.
    assert files(told.on("files.listed", **{**LISTED, "paired": 1}))["connected"] == "phone"
    assert files(told.on("files.listed", **{**LETS_IN, "let_in": "computer", "paired": 2}))["connected"] == "phone", \
        "what is said to be let in while nothing is shown to be let in with is not taken"


def test_a_computer_that_is_let_in_is_said_as_one(told):
    told.opens("files").on("files.listed", **LETS_IN)
    assert files(told.on("files.listed", **{**LETS_IN, "code": "", "let_in": "computer", "paired": 3})) == {
        "page": "files", "files": "documents", "where": "192.168.1.20", "qr": [], "code": "", "connected": "computer",
        "paired": 3}


def test_while_it_shows_what_a_phone_is_let_in_with_the_page_stays_though_nobody_touches_it(told):
    """Whoever opened it is looking for the phone."""
    told.opens("files").on("files.listed", **LETS_IN)
    assert told.wait(PAGE_STAYS_S * 5).page == "files"
    assert files(told)["files"] == "connect"


def test_when_the_five_minutes_are_over_the_page_lists_the_documents_and_closes_like_any_other(told):
    """The app ends the QR code and the digits by itself, and says there are none."""
    told.opens("files").on("files.listed", **LETS_IN).wait(290).face.asks()
    told.face.touched()
    told.wait(10).on("files.listed", **LISTED)
    assert files(told)["files"] == "documents" and files(told)["connected"] == ""
    assert CLOSED in told.face.asks()
    assert told.wait(PAGE_STAYS_S - 11).page == "files"
    assert told.wait(1).page == ""
    assert told.opens("files").on("files.listed", **LETS_IN).wait(300).on("files.listed", **LISTED).wait(0).page == "", \
        "nobody touched it in all that time"


def test_an_answer_to_a_question_asked_before_the_page_was_opened_does_not_take_what_lets_one_in_away(told):
    """The app answers one question at a time: what it says first may be about the moment before."""
    told.opens("files").on("files.listed", **LISTED)
    assert files(told)["files"] == "connect"
    assert files(told.on("files.listed", **LETS_IN))["qr"] == QR


def test_the_documents_can_be_listed_at_once_and_what_was_shown_lets_nothing_in_any_more(told):
    told.opens("files").on("files.listed", **LETS_IN).face.asks()
    told.face.list_documents()
    assert files(told) == {"page": "files", "files": "documents", "where": "192.168.1.20", "qr": [], "code": "",
                           "connected": "", "paired": 0}
    assert told.face.asks() == [CLOSED]
    assert files(told.on("files.listed", **LETS_IN))["qr"] == [], "an answer that was on its way is not shown"
    told.face.list_documents()
    assert told.face.asks() == []
    assert told.wait(PAGE_STAYS_S).page == "", "and the page closes like any other"
    assert told.face.asks() == [], "what let one in was ended already"


def test_another_phone_or_computer_is_let_in_from_where_the_documents_are_listed(told):
    told.opens("files").on("files.listed", **LETS_IN).on("files.listed", **{**LETS_IN, "let_in": "phone", "paired": 1})
    told.face.asks()
    told.face.connect()
    assert told.face.asks() == [OPENED, FILES_LOOK], "a new QR code and new digits"
    assert files(told) == {"page": "files", "files": "connect", "where": "192.168.1.20", "qr": [], "code": "",
                           "connected": "", "paired": 1}
    assert files(told.on("files.listed", **{**LETS_IN, "code": "730914", "paired": 1}))["code"] == "730 914"
    told.face.connect()
    assert told.face.asks() == [], "they are shown already"


def test_every_phone_and_computer_is_forgotten_at_a_tap(told):
    told.opens("files").on("files.listed", **{**LETS_IN, "let_in": "phone", "paired": 2}).face.asks()
    told.face.forget_devices()
    assert told.face.asks() == [("files.forget", {})]
    assert (files(told)["paired"], files(told)["connected"]) == (0, ""), "at once, before the app has said so"
    told.face.forget_devices()
    assert told.face.asks() == [], "there is none to forget"


@pytest.mark.parametrize("what", ["connect", "list_documents", "forget_devices", "remove_document"])
def test_nothing_is_done_for_the_files_page_while_it_is_not_open(told, what):
    told.opens("files").on("files.listed", **{**LETS_IN, "paired": 2}).face.back()
    told.face.asks()
    getattr(told.opens().face, what)()
    assert "files" not in str(told.face.asks())


# --- A document is removed

REMOVES = ("files.remove", {"name": "car_insurance.pdf"})


def listing(told):
    """The files page with the documents listed, as after a phone was let in."""
    told.opens("files").on("files.listed", **LETS_IN).on("files.listed", **{**LETS_IN, "let_in": "phone", "paired": 1})
    told.face.asks()
    return told


def names(told) -> list:
    return [document["name"] for document in told.face.shows()["documents"]]


def test_a_tap_on_a_document_shows_it_alone_and_removes_nothing(told):
    assert listing(told).face.shows()["removing"] == ""
    told.face.choose_document("car_insurance.pdf")
    assert told.face.shows()["removing"] == "car_insurance.pdf"
    assert told.face.asks() == [], "nothing is asked of the app by one tap"
    assert len(names(told)) == 4 and files(told)["files"] == "documents"


def test_the_control_that_removes_it_has_the_app_delete_it_and_the_list_is_without_it_at_once(told):
    listing(told).face.choose_document("car_insurance.pdf")
    told.face.remove_document()
    assert told.face.asks() == [REMOVES]
    assert told.face.shows()["removing"] == "" and names(told) == ["holiday_photos.pdf", "jury_summons.pdf", "empty.txt"], \
        "before the app has said so"
    told.face.remove_document()
    assert told.face.asks() == [], "there is none shown to remove"
    told.on("files.listed", **{**LISTED, "documents": DOCUMENTS[1:], "paired": 1})
    assert names(told) == ["holiday_photos.pdf", "jury_summons.pdf", "empty.txt"] and told.page == "files"


def test_a_document_of_any_state_can_be_removed(told):
    """One that nothing could be made of above all: it is of no use on the device."""
    for name in ("holiday_photos.pdf", "jury_summons.pdf", "empty.txt"):
        listing(told).face.choose_document(name)
        told.face.remove_document()
        assert told.face.asks() == [("files.remove", {"name": name})]
        told.face.back()


def test_back_from_a_document_goes_to_the_list_and_the_document_stays(told):
    listing(told).face.choose_document("car_insurance.pdf")
    told.face.back()
    assert told.face.shows()["removing"] == "" and told.page == "files" and len(names(told)) == 4
    assert told.face.asks() == []
    told.face.back()
    assert told.page == "", "and from the list to the face"


def test_only_a_document_that_is_listed_is_shown_alone(told):
    listing(told).face.choose_document("no_such.pdf")
    assert told.face.shows()["removing"] == ""
    told.face.choose_document("car_insurance.pdf")
    told.face.choose_document("empty.txt")
    assert told.face.shows()["removing"] == "car_insurance.pdf", "the list is not shown while one is: nothing in it is tapped"
    # While the page shows what a phone is let in with there is no list to tap in.
    told.opens("files").on("files.listed", **LETS_IN).face.choose_document("car_insurance.pdf")
    assert told.face.shows()["removing"] == ""
    # And on another page, or none.
    told.opens().face.choose_document("car_insurance.pdf")
    assert told.face.shows()["removing"] == ""


def test_a_document_that_went_while_it_was_shown_alone_is_shown_no_longer(told):
    """Removed in a browser meanwhile: there is nothing left to remove here."""
    listing(told).face.choose_document("car_insurance.pdf")
    told.on("files.listed", **{**LISTED, "paired": 1})
    assert told.face.shows()["removing"] == "car_insurance.pdf", "still there: it stays"
    told.on("files.listed", **{**LISTED, "documents": DOCUMENTS[1:], "paired": 1})
    assert told.face.shows()["removing"] == "" and len(names(told)) == 3
    told.face.remove_document()
    assert told.face.asks() == []


def test_while_a_document_is_shown_alone_no_phone_is_let_in(told):
    """The control that lets one in is not on the screen then."""
    listing(told).face.choose_document("car_insurance.pdf")
    told.face.connect()
    assert files(told)["files"] == "documents" and told.face.asks() == []


def test_a_document_shown_alone_is_not_kept_when_the_page_closes(told):
    """By the wake phrase, by itself when nobody touches it, or for another page: opened again, it is the
    list, and a tap on "remove" removes nothing that is not on the screen."""
    listing(told).face.choose_document("car_insurance.pdf")
    assert told.wait(PAGE_STAYS_S - 1).page == "files", "a tap on a document is a touch: the page stays its while"
    assert told.wait(1).page == "" and told.face.shows()["removing"] == ""
    listing(told).face.choose_document("car_insurance.pdf")
    assert told.wake_phrase().page == "" and told.face.shows()["removing"] == ""
    told.listener("waiting")
    listing(told).face.choose_document("car_insurance.pdf")
    assert told.opens().face.shows()["removing"] == ""
    told.face.remove_document()
    assert "files.remove" not in str(told.face.asks())


# ----------------------------------------------------------------- several documents, chosen and removed together
# The user, 14 December, with 23 documents on the Orin NX, 20 of them receipts: "we need an easier way to delete
# multiple files on both puck and dashboard. add a select multiple and detele feature". One at a time it was
# three taps each.

def chosen(told) -> dict:
    shown = told.face.shows()
    return {name: shown[name] for name in ("picking", "picked", "many", "removing", "filesSay")}


def rows(told) -> list:
    return [(document["name"], document["state"], document["says"]) for document in told.face.shows()["documents"]]


def removes(*names) -> list:
    return [("files.remove", {"name": name}) for name in names]


NOTHING_CHOSEN = {"picking": False, "picked": [], "many": False, "removing": "", "filesSay": ""}
THREE = ("car_insurance.pdf", "jury_summons.pdf", "empty.txt")


def choosing(told, *names):
    """The list, with these chosen: the first by its bin, the others by a tap on their rows."""
    listing(told).face.pick_document(names[0])
    for name in names[1:]:
        told.face.choose_document(name)
    assert told.face.asks() == [], "nothing is asked of the app by choosing"
    return told


def test_the_bin_at_the_end_of_a_row_chooses_that_document_and_the_others_are_then_chosen_by_a_tap(told):
    assert chosen(listing(told)) == NOTHING_CHOSEN
    told.face.pick_document("jury_summons.pdf")
    assert chosen(told) == {**NOTHING_CHOSEN, "picking": True, "picked": ["jury_summons.pdf"], "filesSay": "1 of 4 selected"}
    told.face.choose_document("car_insurance.pdf")
    assert chosen(told)["picked"] == ["car_insurance.pdf", "jury_summons.pdf"], "in the list's order, whichever was tapped first"
    assert chosen(told)["removing"] == "", "the tap that shows a document alone is the tap that chooses it now"
    assert chosen(told)["filesSay"] == "2 of 4 selected"
    assert told.face.asks() == [] and len(names(told)) == 4


def test_select_under_the_list_begins_the_choosing_with_none_chosen(told):
    """The user at a puck, 15 December: "I still cant delete multiple files at once on puck. no select
    feature yet". The bin at a row's end was the only way in, and he did not take it for one."""
    listing(told).face.pick_documents()
    assert chosen(told) == {**NOTHING_CHOSEN, "picking": True, "filesSay": "Tap the ones to remove"}
    assert told.face.asks() == [], "nothing is asked of the app by it"
    told.face.choose_document("jury_summons.pdf")
    told.face.choose_document("car_insurance.pdf")
    assert chosen(told) == {**NOTHING_CHOSEN, "picking": True, "picked": ["car_insurance.pdf", "jury_summons.pdf"],
                            "filesSay": "2 of 4 selected"}, "a tap on a row chooses it now, and shows no document alone"
    told.face.remove_chosen()
    assert chosen(told)["many"] and told.face.asks() == [], "asked first, as ever"
    told.face.back()
    assert chosen(told)["picking"] and len(chosen(told)["picked"]) == 2 and not chosen(told)["many"]
    told.face.remove_chosen()
    told.face.remove_document()
    assert told.face.asks() == removes("car_insurance.pdf", "jury_summons.pdf")
    assert chosen(told) == {**NOTHING_CHOSEN, "filesSay": "Removing 2 documents"}


def test_the_way_back_from_select_is_to_the_list_with_nothing_chosen_and_nothing_removed(told):
    listing(told).face.pick_documents()
    told.face.choose_document("empty.txt")
    told.face.back()
    assert told.page == "files" and chosen(told) == NOTHING_CHOSEN and len(names(told)) == 4 and told.face.asks() == []


def test_select_tapped_while_documents_are_chosen_lets_none_of_them_go(told):
    choosing(told, "empty.txt", "jury_summons.pdf").face.pick_documents()
    assert chosen(told)["picked"] == ["jury_summons.pdf", "empty.txt"]


def test_select_is_for_the_list_and_for_documents_that_can_be_chosen(told):
    told.opens("files").on("files.listed", **LETS_IN)
    told.face.pick_documents()
    assert chosen(told) == NOTHING_CHOSEN, "not where a phone is let in"
    told.on("files.listed", **{**LISTED, "documents": []})
    told.face.list_documents()
    told.face.pick_documents()
    assert chosen(told) == NOTHING_CHOSEN, "nor with no document"
    listing(told).face.choose_document("car_insurance.pdf")
    told.face.pick_documents()
    assert chosen(told) == {**NOTHING_CHOSEN, "removing": "car_insurance.pdf"}, "nor behind a document that is shown alone"


def test_select_while_every_document_is_on_its_way_out_does_nothing_and_after_it_what_was_said_is_read(told):
    choosing(told, "car_insurance.pdf", "jury_summons.pdf", "empty.txt", "holiday_photos.pdf").face.remove_chosen()
    told.face.remove_document()
    told.face.asks()
    told.face.pick_documents()
    assert chosen(told) == {**NOTHING_CHOSEN, "filesSay": "Removing 4 documents"}
    told.on("files.listed", **{**LISTED, "documents": DOCUMENTS[1:2]}).wait(FILES_GO_WITHIN_S)
    assert chosen(told)["filesSay"] == "3 removed, 1 could not be"
    told.face.pick_documents()
    assert chosen(told) == {**NOTHING_CHOSEN, "picking": True, "filesSay": "Tap the ones to remove"}
    assert [state for _name, state, _says in rows(told)] == ["refused"], "what was said of the last time has been read"


def test_a_tap_on_a_chosen_document_lets_it_go_and_with_none_chosen_the_page_says_what_to_do(told):
    choosing(told, "jury_summons.pdf", "empty.txt").face.choose_document("jury_summons.pdf")
    assert chosen(told)["picked"] == ["empty.txt"]
    told.face.choose_document("empty.txt")
    assert chosen(told) == {**NOTHING_CHOSEN, "picking": True, "filesSay": "Tap the ones to remove"}, "still choosing"


def test_without_the_bin_a_tap_on_a_row_still_shows_that_document_alone(told):
    """The lead's task: "how rows are chosen with a finger without losing the tap that opens one document"."""
    listing(told).face.choose_document("car_insurance.pdf")
    assert chosen(told) == {**NOTHING_CHOSEN, "removing": "car_insurance.pdf"}


def test_all_are_chosen_at_one_tap_and_none_at_the_next(told):
    choosing(told, "empty.txt").face.choose_all()
    assert chosen(told)["picked"] == [name for name, _state, _says in rows(told)] and chosen(told)["filesSay"] == "4 of 4 selected"
    told.face.choose_all()
    assert chosen(told)["picked"] == [] and chosen(told)["picking"]
    told.face.choose_all()
    assert len(chosen(told)["picked"]) == 4
    assert told.face.asks() == []


def test_all_is_no_control_of_the_list_as_it_is_otherwise(told):
    listing(told).face.choose_all()
    assert chosen(told) == NOTHING_CHOSEN


def test_the_control_that_removes_the_chosen_asks_first_and_says_how_many(told):
    """ "Nothing is removed by one tap, as now." """
    choosing(told, *THREE).face.remove_chosen()
    assert chosen(told) == {"picking": True, "picked": list(THREE), "many": True, "removing": "", "filesSay": "3 of 4 selected"}
    assert told.face.asks() == [] and len(names(told)) == 4


def test_with_none_chosen_that_control_does_nothing(told):
    choosing(told, "empty.txt").face.choose_document("empty.txt")
    told.face.remove_chosen()
    assert not chosen(told)["many"] and told.face.asks() == []
    told.face.remove_document()
    assert told.face.asks() == []


def test_one_chosen_is_asked_about_as_a_document_shown_alone_is_with_its_name(told):
    choosing(told, "holiday_photos.pdf").face.remove_chosen()
    assert chosen(told) == {"picking": True, "picked": ["holiday_photos.pdf"], "many": False, "removing": "holiday_photos.pdf",
                            "filesSay": "1 of 4 selected"}
    told.face.remove_document()
    assert told.face.asks() == removes("holiday_photos.pdf")
    assert chosen(told) == {**NOTHING_CHOSEN, "filesSay": "Removing 1 document"}


def test_confirmed_the_app_is_asked_for_each_in_turn_and_the_list_says_that_they_are_going(told):
    """Built on what the app takes today: one "files.remove" for each document."""
    choosing(told, *THREE).face.remove_chosen()
    told.face.remove_document()
    assert told.face.asks() == removes(*THREE), "in the list's order"
    assert chosen(told) == {**NOTHING_CHOSEN, "filesSay": "Removing 3 documents"}, "the list again, and no longer choosing"
    assert rows(told) == [("car_insurance.pdf", "going", "Being removed"),
                          ("holiday_photos.pdf", "refused", "Cannot be used: there is no text in it"),
                          ("jury_summons.pdf", "going", "Being removed"), ("empty.txt", "going", "Being removed")]
    told.face.remove_document()
    assert told.face.asks() == [], "once"


def test_they_leave_the_list_as_the_apps_answers_come_without_them_and_then_it_says_how_many_went(told):
    choosing(told, *THREE).face.remove_chosen()
    told.face.remove_document()
    # An answer that was being worked out when they were asked for still has them all.
    told.on("files.listed", **LISTED)
    assert chosen(told)["filesSay"] == "Removing 3 documents" and len(rows(told)) == 4
    told.on("files.listed", **{**LISTED, "documents": DOCUMENTS[1:]})
    assert chosen(told)["filesSay"] == "Removing 3 documents", "as many as were asked for, until all are gone"
    assert [name for name, state, _says in rows(told) if state == "going"] == ["jury_summons.pdf", "empty.txt"]
    told.on("files.listed", **{**LISTED, "documents": DOCUMENTS[1:2]})
    assert chosen(told)["filesSay"] == "3 documents removed"
    assert rows(told) == [("holiday_photos.pdf", "refused", "Cannot be used: there is no text in it")]
    assert told.wait(FILES_GO_WITHIN_S + 1).face.shows()["filesSay"] == "3 documents removed", "and it stays said"


def test_one_that_is_still_listed_after_six_seconds_could_not_be_removed_and_the_page_says_which(told):
    """The lead's task: "when one could not be removed (the others still go; it is said which)". The app says
    why in its log and nothing to the screen: the screen knows it by the document still being there."""
    choosing(told, *THREE).face.remove_chosen()
    told.face.remove_document()
    assert told.face.asks() == removes(*THREE)
    told.on("files.listed", **{**LISTED, "documents": DOCUMENTS[1:3]})
    assert told.wait(FILES_GO_WITHIN_S - 0.5).face.shows()["filesSay"] == "Removing 3 documents"
    assert told.wait(0.5).face.shows()["filesSay"] == "2 removed, 1 could not be"
    assert rows(told) == [("holiday_photos.pdf", "refused", "Cannot be used: there is no text in it"),
                          ("jury_summons.pdf", "kept", "Could not be removed")]
    assert "files.remove" not in str(told.face.asks()), "it is not asked for again by itself"


def test_one_that_goes_late_after_all_is_counted_as_removed(told):
    choosing(told, *THREE).face.remove_chosen()
    told.face.remove_document()
    told.on("files.listed", **{**LISTED, "documents": DOCUMENTS[1:3]}).wait(FILES_GO_WITHIN_S)
    told.on("files.listed", **{**LISTED, "documents": DOCUMENTS[1:2]})
    assert chosen(told)["filesSay"] == "3 documents removed" and len(rows(told)) == 1


def test_a_document_that_could_not_be_removed_can_be_tapped_and_chosen_again(told):
    choosing(told, *THREE).face.remove_chosen()
    told.face.remove_document()
    told.on("files.listed", **{**LISTED, "documents": DOCUMENTS[1:3]}).wait(FILES_GO_WITHIN_S).face.asks()
    told.face.pick_document("jury_summons.pdf")
    assert chosen(told) == {**NOTHING_CHOSEN, "picking": True, "picked": ["jury_summons.pdf"], "filesSay": "1 of 2 selected"}
    assert rows(told)[1] == ("jury_summons.pdf", "reading", "Waiting to be read"), "what was said of the last time has been read"


def test_a_document_that_is_going_is_neither_shown_alone_nor_chosen(told):
    choosing(told, *THREE).face.remove_chosen()
    told.face.remove_document()
    told.face.asks()
    told.face.choose_document("empty.txt")
    told.face.pick_document("empty.txt")
    assert chosen(told) == {**NOTHING_CHOSEN, "filesSay": "Removing 3 documents"}
    # The one that stays can be, and "all" is then all that are not on their way out.
    told.face.pick_document("holiday_photos.pdf")
    told.face.choose_all()
    told.face.choose_all()
    assert chosen(told)["picked"] == ["holiday_photos.pdf"]
    assert told.face.asks() == []


def test_back_from_the_question_goes_to_the_list_with_the_same_ones_chosen_and_back_again_lets_them_go(told):
    choosing(told, *THREE).face.remove_chosen()
    told.face.back()
    assert chosen(told) == {"picking": True, "picked": list(THREE), "many": False, "removing": "", "filesSay": "3 of 4 selected"}
    told.face.back()
    assert chosen(told) == NOTHING_CHOSEN and told.page == "files" and len(names(told)) == 4, "the list as it is otherwise"
    told.face.back()
    assert told.page == ""
    assert told.face.asks() == [], "and nothing was removed"


def test_back_from_one_chosen_document_shown_alone_goes_to_the_list_with_it_still_chosen(told):
    choosing(told, "empty.txt").face.remove_chosen()
    told.face.back()
    assert chosen(told) == {**NOTHING_CHOSEN, "picking": True, "picked": ["empty.txt"], "filesSay": "1 of 4 selected"}


def test_while_the_page_asks_nothing_in_the_list_is_tapped(told):
    choosing(told, *THREE).face.remove_chosen()
    told.face.choose_document("holiday_photos.pdf")
    told.face.choose_all()
    told.face.pick_document("holiday_photos.pdf")
    told.face.remove_chosen()
    assert chosen(told)["picked"] == list(THREE) and chosen(told)["many"]


def test_a_chosen_document_that_went_meanwhile_is_chosen_no_longer(told):
    """Removed in a browser while it was chosen here: it is not asked for, and not counted."""
    choosing(told, *THREE).on("files.listed", **{**LISTED, "documents": DOCUMENTS[1:]})
    assert chosen(told)["picked"] == ["jury_summons.pdf", "empty.txt"] and chosen(told)["filesSay"] == "2 of 3 selected"
    told.face.remove_chosen()
    told.on("files.listed", **{**LISTED, "documents": DOCUMENTS[1:3]})
    assert chosen(told) == {**NOTHING_CHOSEN, "picking": True, "picked": ["jury_summons.pdf"], "filesSay": "1 of 2 selected"}, \
        "one is not several: the list, with the one that is left"
    told.face.remove_document()
    assert told.face.asks() == [], "there is nothing on the screen to confirm"


def test_while_documents_are_chosen_no_phone_is_let_in(told):
    """The control that lets one in is not on the screen then: the one that removes the chosen is in its place."""
    choosing(told, "empty.txt").face.connect()
    assert files(told)["files"] == "documents" and told.face.asks() == []


def test_choosing_keeps_the_page_open_as_any_touch_does_and_untouched_it_closes_with_nothing_removed(told):
    choosing(told, "empty.txt")
    told.wait(PAGE_STAYS_S - 1).face.choose_document("car_insurance.pdf")
    assert told.wait(PAGE_STAYS_S - 1).page == "files"
    assert told.wait(1).page == "" and chosen(told) == NOTHING_CHOSEN
    assert "files.remove" not in str(told.face.asks())
    assert chosen(listing(told)) == NOTHING_CHOSEN, "opened again it is the list, with none chosen"


def test_what_is_chosen_is_not_kept_when_the_wake_phrase_takes_the_page(told):
    choosing(told, *THREE).face.remove_chosen()
    assert told.wake_phrase().page == "" and chosen(told) == NOTHING_CHOSEN
    told.face.remove_document()
    assert "files.remove" not in str(told.face.asks())


def test_documents_that_were_asked_for_go_though_the_page_closes(told):
    """The app has been asked; what the screen no longer does is say what came of it."""
    choosing(told, *THREE).face.remove_chosen()
    told.face.remove_document()
    assert told.face.asks() == removes(*THREE)
    assert told.wake_phrase().page == "" and chosen(told) == NOTHING_CHOSEN and len(rows(told)) == 4
    told.wait(FILES_GO_WITHIN_S + 1)
    assert [state for _name, state, _says in rows(told)] == ["ready", "refused", "reading", "ready"], "none is said to be kept"


def test_locked_there_is_no_files_page_so_none_is_chosen_or_removed(told):
    """The lead's task: "While she is locked, what holds for removing one holds for many". The page closes
    when she is locked, and the app refuses "files.remove" then (aura/device/upload.py)."""
    choosing(told, *THREE).face.remove_chosen()
    told.on("lock.state", locked=True, by="voice", passcode=True, voice=True, text="", refused=False)
    assert told.page == "" and chosen(told) == NOTHING_CHOSEN
    for tap in (told.face.pick_documents, lambda: told.face.pick_document("empty.txt"), told.face.choose_all,
                told.face.remove_chosen, told.face.remove_document):
        tap()
    assert "files.remove" not in str(told.face.asks())


def test_one_removed_by_a_tap_on_its_row_goes_as_it_did_and_the_page_says_nothing_over_the_list(told):
    listing(told).face.choose_document("car_insurance.pdf")
    told.face.remove_document()
    assert told.face.asks() == [REMOVES] and len(rows(told)) == 3 and chosen(told) == NOTHING_CHOSEN


def test_a_documents_name_goes_to_the_app_as_it_is(told):
    name = "Mum's letters (2) & <b>notes<b>.pdf"         # a "/" is between folders: no file's own name has one
    told.opens("files").on("files.listed", **{**LISTED, "documents": [{"name": name, "passages": 2}]})
    told.face.list_documents()
    told.face.asks()
    told.face.choose_document(name)
    told.face.remove_document()
    assert told.face.asks() == [("files.remove", {"name": name})]


# --- The documents in their folders -------------------------------------------------------
# The puck's files page has the folders the upload page has (files.listed's "folders", which has the empty ones too):
# a folder opens at a tap, and the way back goes up one. The names are made up.

FOLDERED = {**LISTED,
            "documents": [{"name": "Home/Bills/water.pdf", "passages": 3}, {"name": "Home/lease.pdf", "passages": 9},
                          {"name": "Home/Bills/power.pdf"}, {"name": "notes.txt", "passages": 1},
                          {"name": "Work/plan.docx", "error": "there is no text in it"}],
            "folders": ["Home", "Home/Bills", "Home/Old", "Work"]}


def in_folders(told):
    told.opens("files").on("files.listed", **FOLDERED)
    told.face.list_documents()
    told.face.asks()
    return told


def test_the_files_page_lists_its_folders_first_and_says_what_is_in_each(told):
    shown = in_folders(told).face.shows()
    assert shown["within"] == "" and shown["documents"] == [
        {"name": "Home", "label": "Home", "state": "folder", "says": "2 folders and 3 documents"},
        {"name": "Work", "label": "Work", "state": "folder", "says": "1 document"},
        {"name": "notes.txt", "label": "notes.txt", "state": "ready", "says": "Ready to be asked about"}], \
        "the documents in folders are in their folders' rows, counted with the ones in the folders under them"


def test_a_folder_opens_at_a_tap_and_the_way_back_goes_up_one_folder_at_a_time(told):
    in_folders(told).face.choose_document("Home")
    assert told.face.shows()["within"] == "Home" and rows(told) == [
        ("Home/Bills", "folder", "2 documents"), ("Home/Old", "folder", "Empty"),
        ("Home/lease.pdf", "ready", "Ready to be asked about")]
    assert [row["label"] for row in told.face.shows()["documents"]] == ["Bills", "Old", "lease.pdf"]
    told.face.choose_document("Home/Bills")
    assert told.face.shows()["within"] == "Home/Bills" and [row[0] for row in rows(told)] == ["Home/Bills/water.pdf", "Home/Bills/power.pdf"]
    told.face.back()
    assert told.face.shows()["within"] == "Home"
    told.face.back()
    assert told.face.shows()["within"] == "" and told.face.page == "files"
    told.face.back()
    assert told.face.page != "files"
    assert told.opens("files").on("files.listed", **FOLDERED).face.shows()["within"] == "", "the page opens at the top again"


def test_a_folder_that_is_not_in_the_open_one_is_not_opened(told):
    in_folders(told).face.choose_document("Home/Bills")
    assert told.face.shows()["within"] == "" and told.face.shows()["removing"] == ""


def test_a_document_in_a_folder_is_shown_alone_and_removed_by_its_whole_path(told):
    in_folders(told).face.choose_document("Home")
    told.face.choose_document("Home/lease.pdf")
    assert told.face.shows()["removing"] == "Home/lease.pdf"
    told.face.back()
    assert told.face.shows()["removing"] == "" and told.face.shows()["within"] == "Home", "from the document to its folder"
    told.face.choose_document("Home/lease.pdf")
    told.face.remove_document()
    assert told.face.asks() == [("files.remove", {"name": "Home/lease.pdf"})] and told.face.shows()["within"] == "Home"


def test_what_is_chosen_is_chosen_in_the_open_folder_and_a_folder_is_not(told):
    in_folders(told).face.choose_document("Home")
    told.face.choose_document("Home/Bills")
    told.face.pick_documents()
    told.face.choose_document("Home/Bills")     # nothing is opened, and a folder is not chosen
    assert told.face.shows()["within"] == "Home/Bills" and chosen(told)["picked"] == []
    told.face.choose_all()
    assert chosen(told)["picked"] == ["Home/Bills/water.pdf", "Home/Bills/power.pdf"]
    assert chosen(told)["filesSay"] == "2 of 2 selected", "of the documents in the folder"
    told.face.choose_all()
    assert chosen(told)["picked"] == []


def test_while_documents_are_chosen_the_way_back_stops_the_choosing_before_it_goes_up(told):
    in_folders(told).face.choose_document("Home")
    told.face.pick_documents()
    told.face.back()
    assert chosen(told)["picking"] is False and told.face.shows()["within"] == "Home"
    told.face.choose_document("Home/Old")
    told.face.pick_documents()
    assert chosen(told)["picking"] is False, "an empty folder has nothing to choose"


def test_the_page_goes_up_from_a_folder_that_was_removed_in_a_browser(told):
    in_folders(told).face.choose_document("Home")
    told.face.choose_document("Home/Bills")
    told.on("files.listed", **{**FOLDERED, "documents": [{"name": "notes.txt", "passages": 1}], "folders": ["Home", "Work"]})
    assert told.face.shows()["within"] == "Home" and rows(told) == []
    told.on("files.listed", **{**FOLDERED, "documents": [], "folders": []})
    assert told.face.shows()["within"] == "" and rows(told) == []


def test_without_the_folders_from_the_app_the_documents_names_still_say_them(told):
    """An app of before files.listed had "folders" lists the documents alone, each by its path."""
    in_folders(told).on("files.listed", **{**LISTED, "documents": FOLDERED["documents"]})
    assert [row[0] for row in rows(told)] == ["Home", "Work", "notes.txt"]
    assert told.face.shows()["documents"][0]["says"] == "1 folder and 3 documents", "the empty folder is not known"


# --- Documents left until she is asleep, read now --------------------------------------------
# "Read them later" leaves the reading through until she is asleep; the files page's list begins with a row
# that has her read them now, as the upload page's "Read them now" does (the user, 29 December: "continue
# control on the puck too").

PUT_OFF = {**LISTED, "documents": [{"name": "boat_messages.html", "passages": 40, "read_through": 0.4, "ready_in_s": None},
                                   {"name": "Home/minutes.md", "passages": 9, "read_through": 0.0, "ready_in_s": None},
                                   {"name": "notes.txt", "passages": 1},
                                   {"name": "letter.md", "passages": 3, "read_through": 0.2, "ready_in_s": 120}],
           "folders": ["Home"]}


def test_the_documents_left_for_later_are_counted_and_the_row_asks_her_to_read_them_now(told):
    told.opens("files").on("files.listed", **PUT_OFF)
    told.face.list_documents()
    told.face.asks()
    shown = told.face.shows()
    assert shown["putOff"] == 2 and shown["readNow"] is False, "not one she reads through now, nor one read whole"
    told.face.read_put_off_now()
    assert told.face.asks() == [("reading.go_on", {})] and told.face.shows()["readNow"] is True
    told.face.read_put_off_now()
    assert told.face.asks() == [], "once"
    told.on("files.listed", **{**PUT_OFF, "documents": PUT_OFF["documents"][2:]})
    assert told.face.shows()["putOff"] == 0 and told.face.shows()["readNow"] is False


def test_read_now_is_asked_again_when_the_page_is_opened_anew(told):
    told.opens("files").on("files.listed", **PUT_OFF)
    told.face.list_documents()
    told.face.read_put_off_now()
    told.face.back()
    told.opens("files").on("files.listed", **PUT_OFF)
    told.face.list_documents()
    told.face.asks()
    assert told.face.shows()["readNow"] is False
    told.face.read_put_off_now()
    assert told.face.asks() == [("reading.go_on", {})]


def test_read_now_is_not_asked_from_a_folder_while_choosing_or_with_none_left_for_later(told):
    told.opens("files").on("files.listed", **PUT_OFF)
    told.face.list_documents()
    told.face.choose_document("Home")
    told.face.asks()
    told.face.read_put_off_now()
    assert told.face.asks() == []
    told.face.back()
    told.face.pick_documents()
    told.face.read_put_off_now()
    assert told.face.asks() == []
    told.face.back()
    told.on("files.listed", **LISTED)
    told.face.read_put_off_now()
    assert told.face.asks() == []


def test_the_files_page_closes_as_the_settings_do_and_what_it_showed_lets_nothing_in(told):
    assert told.opens("files").on("files.listed", **LETS_IN).wake_phrase().page == ""
    assert CLOSED in told.face.asks() and files(told)["qr"] == [] and files(told)["code"] == ""
    assert told.listener("waiting").opens("files").wait(PAGE_STAYS_S).page == "", "nothing to be let in with was ever said"
    told.opens("files").face.touched()
    assert told.wait(PAGE_STAYS_S - 1).page == "files"
    told.on("files.listed", **LETS_IN).face.asks()
    for closes in ("sleep.begin", "shutdown.tick"):
        told.opens("files").on("files.listed", **LETS_IN).face.asks()
        told.on(closes, secs_left=10, of=10)
        assert CLOSED in told.face.asks(), closes
        told.on("sleep.wake").on("shutdown.called_off")


def test_opening_another_page_over_the_files_page_ends_what_lets_one_in(told):
    told.opens("files").on("files.listed", **LETS_IN).face.asks()
    assert told.opens().face.asks()[0] == CLOSED


def test_the_settings_ask_for_no_documents_and_the_files_page_for_the_networks_once(told):
    told.opens().opens("wifi")
    assert FILES_LOOK not in told.wait(WIFI_LOOKS_EVERY_S).face.asks()
    told.face.back()
    told.face.back()
    told.opens("files").face.asks()
    assert LOOK not in told.wait(WIFI_LOOKS_EVERY_S).face.asks()


def test_the_face_is_told_every_event_it_has_a_rule_for():
    source = (REPO / "aura" / "screen" / "face.py").read_text()
    import re
    named = set(re.findall(r'event == "([a-z_.]+)"', source))
    for several in re.findall(r"event in \(([^)]*)\)", source):
        named |= set(re.findall(r'"([a-z_.]+)"', several))
    assert named == set(face_module.EVENTS)


def test_the_app_puts_every_event_the_face_is_told_on_the_bus():
    """By the names used here: an event renamed where it is emitted would leave the face still."""
    emitted = set()
    import re
    for path in (REPO / "aura").rglob("*.py"):
        # Every name in what is emitted: `bus.emit("restart.execute" if restart else "shutdown.execute")` is two.
        for first in re.findall(r'bus\.emit\(\s*([^,)\n]*)', path.read_text()):
            emitted |= set(re.findall(r'"([a-z_.]+)"', first))
    # A setting says so by its own name when it is set (core/state.py), the user's name among them.
    settings = (REPO / "aura" / "core" / "state.py").read_text()
    assert 'bus.emit(f"state.{key}", value=value, old=old)' in settings and '"active_user_name":' in settings
    emitted.add("state.active_user_name")
    assert set(face_module.EVENTS) <= emitted
    assert "digest.remove" in emitted, "a summary removed unread is said"
    states = set(re.findall(r'"listener\.state", state="([a-z]+)"', (REPO / "aura" / "speech" / "listener.py").read_text()))
    assert states == {"waiting", "listening", "transcribing"}


@pytest.mark.parametrize("hour,minute,shown", [(9, 41, "9:41"), (0, 5, "12:05"), (12, 0, "12:00"), (13, 7, "1:07"), (23, 59, "11:59")])
def test_the_time_as_the_face_shows_it(hour, minute, shown):
    assert clock(time.struct_time((2026, 12, 11, hour, minute, 0, 4, 345, 0))) == shown


def test_the_date_as_the_face_shows_it():
    assert day(time.strptime("2026-12-11", "%Y-%m-%d")) == "Friday 11 December"
    assert day(time.strptime("2027-03-01", "%Y-%m-%d")) == "Monday 1 March"


# --- A report -----------------------------------------------------------------------------

def ready_to_send(told):
    told.opens("report").face.use_handle("@Elena_Marsh")
    told.on("report.heard", text="She stopped halfway.")
    told.face.asks()
    return told


def test_his_own_goes_with_a_report_only_when_the_switch_is_on(told):
    """The user, 27 December: conversations, summary reports and maps do not go by default, "but option to add
    it should be made available on the form of a toggle for debugging purposes"."""
    ready_to_send(told)
    assert told.face.shows()["own"] is False
    told.face.send_own(True)
    assert told.face.shows()["own"] is True
    told.face.send_report()
    assert told.face.asks() == [("report.send", {"text": "She stopped halfway.", "handle": "Elena_Marsh", "own": True})]
    assert told.face.shows()["own"] is False, "off again after the report is sent"


def test_the_switch_is_off_each_time_the_page_opens(told):
    ready_to_send(told).face.send_own(True)
    told.face.back()
    told.face.back()
    ready_to_send(told)
    assert told.face.shows()["own"] is False
    told.face.send_report()
    assert told.face.asks() == [("report.send", {"text": "She stopped halfway.", "handle": "Elena_Marsh"})]


def test_the_switch_is_switched_only_while_there_are_words_to_send(told):
    told.opens("report").face.use_handle("@Elena_Marsh")
    told.face.send_own(True)
    assert told.face.shows()["report"] == "listening" and told.face.shows()["own"] is False
    told.on("report.heard", text="She stopped halfway.")
    told.face.send_own(True)
    told.face.send_own(False)
    assert told.face.shows()["own"] is False


def test_a_report_asks_for_a_handle_and_then_listens(told):
    told.opens("report")
    assert told.page == "report" and told.face.shows()["report"] == "handle"
    told.face.use_handle("no")
    assert told.face.shows()["report"] == "handle" and told.face.shows()["words"] == "That is not a Telegram handle"
    told.wake_phrase()
    assert told.page == "report", "typing a handle is not cut off by the wake phrase"
    told.face.use_handle("@Elena_Marsh")
    assert told.face.shows()["report"] == "listening" and told.face.shows()["handle"] == "Elena_Marsh"
    assert told.face.asks() == [("report.arm", {})]
    told.on("transcript.heard", text="She stopped halfway.")
    assert told.face.shows()["heard"] == ""
    told.on("report.heard", text="She stopped halfway.")
    assert (told.face.shows()["report"], told.face.shows()["words"]) == ("ready", "She stopped halfway.")
    told.face.send_report()
    assert told.face.shows()["report"] == "sending"
    assert told.face.asks() == [("report.send", {"text": "She stopped halfway.", "handle": "Elena_Marsh"})]
    told.face.send_report()
    assert told.face.asks() == [], "once, until it has been sent"


def test_a_report_stays_open_until_the_user_leaves_it(told):
    assert told.opens("report").wait(PAGE_STAYS_S * 3).page == "report"


def test_going_back_while_it_listens_cancels_it_and_returns_to_general(told):
    told.opens("report").face.use_handle("Elena_Marsh")
    told.face.asks()
    told.face.back()
    assert told.page == "general"
    assert told.face.asks() == [("report.cancel", {}), UPDATE_LOOK, ZONE_LOOK, SECURITY_LOOK]


def test_going_back_from_the_handle_does_not_listen(told):
    told.opens("report")
    told.face.asks()
    told.face.back()
    assert told.page == "general"
    assert told.face.asks() == [UPDATE_LOOK, ZONE_LOOK, SECURITY_LOOK]


def test_going_back_after_the_words_returns_to_general_without_cancelling(told):
    """The listening is already over: closing the page only leaves the words unsent."""
    told.opens("report").face.use_handle("Elena_Marsh")
    told.on("report.heard", text="She stopped halfway.")
    told.face.asks()
    told.face.back()
    assert told.page == "general" and told.face.asks() == [UPDATE_LOOK, ZONE_LOOK, SECURITY_LOOK]


def test_saying_a_report_again_listens_once_more(told):
    told.opens("report").face.use_handle("Elena_Marsh")
    told.on("report.heard", text="First.")
    told.face.asks()
    told.face.again()
    assert told.face.shows()["report"] == "listening" and told.face.shows()["words"] == ""
    assert told.face.asks() == [("report.arm", {})]


def test_done_ends_a_report_that_is_being_said_and_the_listener_is_told(told):
    """The user, 14 December: "user may pause for a bit to formualte thooughts. add a button that can
    bepressed saying done recording if speeck option is chosen". A report is listened to through pauses."""
    told.opens("report").face.use_handle("Elena_Marsh")
    told.face.asks()
    told.face.finish_report()
    assert told.face.asks() == [("report.done", {})]
    assert told.face.shows()["report"] == "noting", "what was said is with Whisper"
    told.face.finish_report()
    assert told.face.asks() == [], "once"
    told.on("report.heard", text="She stopped halfway.")
    assert (told.face.shows()["report"], told.face.shows()["words"]) == ("ready", "She stopped halfway.")
    told.face.finish_report()
    assert told.face.asks() == [], "and not when nothing is being said"


def test_done_with_nothing_said_is_a_report_that_was_not_heard(told):
    told.opens("report").face.use_handle("Elena_Marsh")
    told.face.finish_report()
    told.on("report.missed")
    assert told.face.shows()["report"] == "missed"


def test_once_something_is_said_the_page_says_that_she_goes_on_listening(told):
    told.opens("report").face.use_handle("Elena_Marsh")
    assert told.face.shows()["begun"] is False
    told.on("listener.vad", active=True)
    assert (told.face.shows()["report"], told.face.shows()["begun"]) == ("listening", True)
    told.face.type_report()
    assert told.face.shows()["begun"] is False


def test_a_recording_that_ends_by_itself_is_with_whisper_and_there_is_nothing_left_to_end(told):
    """Done stands where Send will: with the row still there while Whisper works, a tap meant for Done
    could come as the words do, and send them unread."""
    told.opens("report").face.use_handle("Elena_Marsh")
    told.on("listener.state", state="listening").on("listener.state", state="transcribing")
    assert told.face.shows()["report"] == "listening", "nothing was said yet: it is not the report that Whisper has"
    told.on("listener.vad", active=True).on("listener.vad", active=False)
    assert (told.face.shows()["report"], told.face.shows()["begun"]) == ("listening", True), "until Whisper has it he may go on"
    told.on("listener.state", state="transcribing")
    assert (told.face.shows()["report"], told.face.shows()["begun"]) == ("noting", False)
    told.face.asks()
    told.face.finish_report()
    assert told.face.asks() == []
    told.on("report.heard", text="She stopped halfway.")
    assert (told.face.shows()["report"], told.face.shows()["words"]) == ("ready", "She stopped halfway.")


def test_a_recording_with_no_words_in_it_leaves_the_page_listening_with_done_on_it(told):
    """The listener drops a noise and listens on for the report, and says neither that it heard nor
    that it missed: a page that waited for one of the two would wait until the window ended."""
    told.opens("report").face.use_handle("Elena_Marsh")
    told.on("listener.vad", active=True).on("listener.vad", active=False).on("listener.state", state="transcribing")
    assert told.face.shows()["report"] == "noting"
    told.on("listener.state", state="listening")
    assert (told.face.shows()["report"], told.face.shows()["begun"]) == ("listening", False)
    told.face.asks()
    told.face.finish_report()
    assert told.face.asks() == [("report.done", {})]
    told.on("listener.state", state="listening")
    assert told.face.shows()["report"] == "noting", "after Done it is the listener's answer that is waited for"
    told.on("report.missed")
    assert told.face.shows()["report"] == "missed"


def test_a_page_that_is_left_while_whisper_has_the_report_tells_the_listener(told):
    told.opens("report").face.use_handle("Elena_Marsh")
    told.face.finish_report()
    told.face.asks()
    told.face.back()
    assert ("report.cancel", {}) in told.face.asks()
    told.on("report.heard", text="She stopped halfway.")
    assert told.face.shows()["words"] == "", "what comes of it is not shown anywhere"


def test_what_is_heard_of_a_voice_means_nothing_to_any_other_page(told):
    told.on("listener.vad", active=True).on("listener.vad", active=False)
    assert (told.face.shows()["begun"], told.face.shows()["report"]) == (False, "")
    told.opens("report")
    told.on("listener.vad", active=True)
    assert told.face.shows()["begun"] is False, "the handle is being typed"


def test_a_report_nothing_was_heard_for_can_be_said_again(told):
    told.opens("report").face.use_handle("Elena_Marsh")
    told.on("report.missed")
    assert told.face.shows()["report"] == "missed"
    told.on("report.sent")
    assert told.face.shows()["report"] == "sent"
    told.on("report.saved")
    assert told.face.shows()["report"] == "saved"


def test_a_report_can_be_typed_instead_of_said(told):
    told.opens("report").face.use_handle("Elena_Marsh")
    told.face.asks()
    told.face.type_report()
    assert told.face.shows()["report"] == "typing"
    assert told.face.asks() == [("report.cancel", {})], "the microphone stops listening for it"
    told.on("report.heard", text="Said as the keys came up.")
    assert (told.face.shows()["report"], told.face.shows()["words"]) == ("typing", ""), "what is heard after that is not the report"
    told.face.use_words("   ")
    assert told.face.shows()["report"] == "typing", "nothing typed is nothing to send"
    told.face.use_words("  She stopped   halfway. ")
    assert (told.face.shows()["report"], told.face.shows()["words"]) == ("ready", "She stopped halfway.")
    told.face.send_report()
    assert told.face.asks() == [("report.send", {"text": "She stopped halfway.", "handle": "Elena_Marsh"})]


def test_what_was_heard_can_be_put_right_with_the_keys(told):
    told.opens("report").face.use_handle("Elena_Marsh")
    told.on("report.heard", text="She stopped half way.")
    told.face.asks()
    told.face.type_report()
    shown = told.face.shows()
    assert (shown["report"], shown["words"]) == ("typing", "She stopped half way."), "the keys go on from what was heard"
    assert told.face.asks() == [], "the listening was over: there is nothing to call off"
    told.face.use_words("She stopped halfway.")
    assert (told.face.shows()["report"], told.face.shows()["words"]) == ("ready", "She stopped halfway.")


def test_back_from_the_keys_goes_to_the_words_as_they_were_or_to_listening_for_them(told):
    told.opens("report").face.use_handle("Elena_Marsh")
    told.on("report.heard", text="She stopped halfway.")
    told.face.type_report()
    told.face.asks()
    told.face.back()
    shown = told.face.shows()
    assert (shown["page"], shown["report"], shown["words"]) == ("report", "ready", "She stopped halfway.")
    assert told.face.asks() == []
    told.face.again()
    told.face.type_report()
    told.face.asks()
    told.face.back()
    assert (told.page, told.face.shows()["report"]) == ("report", "listening"), "there were no words to go back to"
    assert told.face.asks() == [("report.arm", {})]
    told.on("report.missed")
    told.face.type_report()
    assert told.face.shows()["report"] == "typing", "and what was not heard can be typed"


@pytest.mark.parametrize("phase", ["handle", "sending", "sent", "saved"])
def test_the_keys_are_for_the_words_once_the_handle_is_in_and_until_they_are_sent(told, phase):
    told.opens("report")
    if phase != "handle":
        told.face.use_handle("Elena_Marsh")
        told.on("report.heard", text="She stopped halfway.")
        told.face.send_report()
        if phase != "sending":
            told.on("report." + phase)
    told.face.asks()
    told.face.type_report()
    told.face.use_words("Something else.")
    assert told.face.shows()["report"] == phase and told.face.asks() == []


def test_the_wake_phrase_does_not_take_a_report_that_is_being_typed(told):
    told.opens("report").face.use_handle("Elena_Marsh")
    told.face.type_report()
    assert told.wake_phrase().page == "report" and told.face.shows()["report"] == "typing"
    assert told.wait(PAGE_STAYS_S * 3).page == "report", "nor is it closed while the user looks for a key"


def test_an_update_is_offered_and_a_tap_asks_for_it_and_while_she_speaks_when_she_is_done(told):
    told.on("update.ready", commit="abcdef1234567890")
    assert told.face.shows()["update"] == "abcdef12"
    told.face.apply_update()
    assert told.face.asks() == [("update.apply", {})]
    told.on("tts.started").on("tts.sentence", text="One moment.")
    told.face.apply_update()
    assert told.wait(1).face.asks() == [], "putting a pack in place starts her again: it would cut her off"
    assert says_of_the_update(told) == "When she is done"
    told.on("tts.finished")
    assert told.wait(0.2).face.asks() == [("update.apply", {})], "the tap is kept, not lost"
    assert told.wait(1).face.asks() == [], "and asked for once"
    told.on("update.ready", commit="")
    assert told.face.shows()["update"] == ""


def test_update_tapped_while_she_listens_for_a_reply_is_put_in_place_when_she_has_finished_with_it(told):
    """The Orin NX, 23 December, 18:32: the General page had the pack, she was listening for a reply to her
    greeting, a sound was recorded and let go, and Update was tapped in those two seconds. The row dimmed
    under the finger and nothing came of it; it took a second tap."""
    told.on("update.ready", commit="abcdef1234567890").listener("listening")
    told.face.apply_update()
    assert told.face.asks() == [] and says_of_the_update(told) == "When she is done"
    told.listener("transcribing")
    assert told.wait(0.2).face.asks() == []
    told.listener("waiting")
    assert told.wait(0.2).face.asks() == [("update.apply", {})]
    assert says_of_the_update(told) == "Ready to install"


def test_a_kept_tap_on_update_asks_for_nothing_when_the_pack_went_or_one_is_already_being_put_in_place(told):
    told.on("update.ready", commit="abcdef1234567890").listener("listening")
    told.face.apply_update()
    told.on("update.ready", commit="")
    assert says_of_the_update(told) == ""
    told.listener("waiting")
    assert told.wait(0.2).face.asks() == []
    told.on("update.ready", commit="abcdef1234567890").listener("listening")
    told.face.apply_update()
    told.on("update.status", state="installing")
    told.listener("waiting")
    assert "update.apply" not in [ask for ask, _ in told.wait(0.2).face.asks()]


def says_of_the_update(told):
    return told.face.shows()["updateSays"]


def test_the_update_row_says_up_to_date_only_when_the_app_has_looked_and_found_nothing_newer(told):
    """Until 14 December it said so whenever no pack was ready: with no network, and on a puck that looks nowhere."""
    assert says_of_the_update(told) == "", "nothing, until the app has said"
    assert says_of_the_update(told.on("update.status", state="looking")) == "Looking"
    assert says_of_the_update(told.on("update.status", state="current")) == "Up to date"
    assert says_of_the_update(told.on("update.status", state="off")) == "Not set up"
    assert says_of_the_update(told.on("update.status", state="unreachable")) == "Could not look"
    assert says_of_the_update(told.on("update.status", state="refused", why="it is not signed by us")) == "Not taken"
    assert told.face.shows()["update"] == ""
    assert says_of_the_update(told.on("update.status", state="something new")) == "", "a state it does not know is not made up"


def test_the_update_row_says_how_far_a_pack_is(told):
    told.on("update.status", state="ready", commit="abcdef1234567890", size=48_000_000).on("update.ready", commit="abcdef1234567890")
    assert (says_of_the_update(told), told.face.shows()["update"]) == ("Ready to install", "abcdef12")
    told.face.apply_update()
    assert told.face.asks() == [("update.apply", {})]
    assert says_of_the_update(told.on("update.status", state="downloading", done=0, of=48_000_000)) == "Downloading 0%"
    told.face.asks()    # General opened for it, and asked where things stand
    assert says_of_the_update(told.on("update.status", state="downloading", done=20_400_000, of=48_000_000)) == "Downloading 42%"
    assert says_of_the_update(told.on("update.status", state="downloading", done=5, of=0)) == "Downloading"
    told.face.apply_update()
    assert told.face.asks() == [], "a second tap while it is put in place asks for nothing"
    assert says_of_the_update(told.on("update.status", state="installing")) == "Installing"
    assert says_of_the_update(told.on("update.status", state="restarting")) == "Restarting"
    told.face.apply_update()
    assert told.face.asks() == []
    told.on("update.status", state="failed", why="the pack is not the size the update file says").on("update.failed")
    assert (says_of_the_update(told), told.face.shows()["update"]) == ("Did not install", "abcdef12")
    told.face.apply_update()
    assert told.face.asks() == [("update.apply", {})], "and it can be tried again"


def test_the_update_row_says_of_a_pack_that_was_put_back_that_it_was(told):
    """A pack that was put in place, did not start and was taken out again is not taken a second time
    (aura/device/update.py). "Not taken" alone would read as if nothing had been tried."""
    told.on("update.status", state="ready", commit="abcdef1234567890", size=48_000_000).on("update.ready", commit="abcdef1234567890")
    told.on("update.status", state="refused", why="it did not start here and was put back", put_back=True,
            commit="abcdef1234567890", when="2026-12-14T21:03:00Z").on("update.ready", commit="")
    assert (says_of_the_update(told), told.face.shows()["update"]) == ("Did not start, put back", "")
    told.face.apply_update()
    assert told.face.asks() == [], "and there is nothing to tap for"
    assert says_of_the_update(told.on("update.status", state="refused", why="it is not signed by us")) == "Not taken"


def test_while_the_new_packs_environment_is_made_the_row_says_so_and_takes_no_tap(told):
    """Since 20 December a tap makes the pack's environment and models beside what runs before it is started
    (aura/device/update.py, "preparing"): busy, as installing is."""
    told.on("update.status", state="ready", commit="abcdef1234567890", size=48_000_000).on("update.ready", commit="abcdef1234567890")
    told.face.apply_update()
    assert told.face.asks() == [("update.apply", {})]
    told.on("update.status", state="installing").on("update.status", state="preparing", minutes=12)
    assert (says_of_the_update(told), told.face.shows()["fetching"]) == ("Getting ready", True)
    told.face.asks()    # General opened for it, and asked where things stand
    told.face.apply_update()
    assert told.face.asks() == [], "a tap while it is made asks for nothing"


def test_what_holds_from_the_next_start_says_restart_to_finish_and_the_row_opens_the_power_page(told):
    """A pack that changed the kernel's command line holds from the board's next start, and nothing restarts the
    board by itself (the user, 20 December: "Restart to finish"). The row is lit and opens the Power page,
    whose Restart finishes it; the settings' General row says it too."""
    told.face.open("general")
    told.face.asks()                                # what General asks for when it opens
    told.on("update.status", state="restart")
    shown = told.face.shows()
    assert (shown["updateSays"], shown["finish"], shown["update"], shown["fetching"]) == ("Restart to finish", True, "", False)
    told.face.apply_update()
    assert (told.face.asks(), told.face.shows()["page"]) == ([], "power"), "it opens the page with Restart on it; it restarts nothing"
    told.face.restart()
    assert told.face.asks() == [("restart.begin", {})]
    told.on("update.status", state="ready", commit="fedcba9876543210", size=1).on("update.ready", commit="fedcba9876543210")
    assert told.face.shows()["finish"] is False, "a newer pack is offered: Update is the thing to do"


def test_a_pack_that_needs_a_service_visit_is_said_and_offers_nothing_to_tap(told):
    told.on("update.status", state="ready", commit="abcdef1234567890", size=48_000_000).on("update.ready", commit="abcdef1234567890")
    told.face.open("general")
    told.face.asks()
    told.on("update.status", state="service", why="it needs a part that only a service visit installs", commit="fedcba9876543210")
    shown = told.face.shows()
    assert (shown["updateSays"], shown["update"], shown["finish"]) == ("Needs a service visit", "", False)
    told.face.apply_update()
    assert (told.face.asks(), told.face.shows()["page"]) == ([], "general")


def test_the_telegram_handle_is_asked_for_once_and_later_reports_go_with_it(told):
    """The user, 20 December: "save telegram username after typing it in the first time when reporting a
    problem. lets assume its one puck per user"."""
    told.face.open("report")
    assert told.face.shows()["report"] == "handle" and told.face.kept_handle == ""
    told.face.asks()
    told.face.use_handle("@elena_marsh")
    assert (told.face.kept_handle, told.face.shows()["handle"], told.face.shows()["report"]) == ("elena_marsh", "elena_marsh", "listening")
    told.face.back()
    told.face.asks()
    told.face.open("report")
    shown = told.face.shows()
    assert (shown["report"], shown["handle"]) == ("listening", "elena_marsh"), "straight to what went wrong"
    assert told.face.asks() == [("report.arm", {})]
    told.on("reset.done")
    assert told.face.kept_handle == "", "a reset erases it with the user's other settings"


def test_a_handle_kept_from_before_the_start_is_not_asked_for():
    face = Told(handle="elena_marsh").face
    face.open("report")
    assert (face.shows()["report"], face.shows()["handle"]) == ("listening", "elena_marsh")


def test_the_security_page_sets_how_long_she_stays_open_one_choice_a_tap(told):
    """The user, 20 December: "add timeout lock time period toggle with options under security so that user can
    set how long aura stays open for before locking and going to sleep". Fifteen minutes is what it was."""
    assert told.face.shows()["asleepAfter"] == "15 minutes"
    told.face.choose_asleep_after()
    assert told.face.asleep_after == 15, "only on the Security page"
    told.face.open("security")
    told.face.asks()
    said = []
    for _ in range(5):
        told.face.choose_asleep_after()
        said.append(told.face.shows()["asleepAfter"])
    assert said == ["30 minutes", "1 hour", "1 minute", "5 minutes", "15 minutes"]
    assert told.face.asks() == [], "the screen keeps it itself: the lock is asked nothing"
    told.face.choose_asleep_after()
    told.on("reset.done")
    assert told.face.shows()["asleepAfter"] == "15 minutes", "a reset puts it back with the user's other settings"


def test_a_reset_leaves_the_screen_with_neither_name():
    """The user, 25 December: a reset began the setup with the old names in its fields. The app's state is
    read anew at the next start; the screen's own copy goes at the reset too."""
    told = Told(puck="kitchen", user="Elena Marsh")
    assert (told.face.shows()["puck"], told.face.shows()["user"]) == ("kitchen", "Elena Marsh")
    told.on("reset.done")
    assert (told.face.shows()["puck"], told.face.shows()["user"]) == ("", "")


def test_a_choice_kept_from_before_the_start_is_shown_and_one_that_is_no_choice_goes_on_to_the_next():
    face = Told(asleep_after=60).face
    assert face.shows()["asleepAfter"] == "1 hour"
    face = Told(asleep_after=7).face
    face.open("security")
    face.choose_asleep_after()
    assert face.asleep_after == 15


def fetching(told, done=0):
    return told.on("update.status", state="downloading", done=done, of=114_000_000)


@pytest.mark.parametrize("page", ["general", "wifi"])
def test_a_page_stays_open_while_an_update_is_fetched_and_put_in_place(told, page):
    """The user, 14 December, of the first pack the Orin NX fetched itself (114 MB in 55 s): "update screen
    closed and when back to home screen with download around 60%. I want settings screen to persist while
    update is downloading". A page nobody touches closes after thirty seconds, and thirty of fifty-five
    is 55 %."""
    told.on("update.ready", commit="abcdef1234567890").opens(page).face.apply_update()
    fetching(told).wait(PAGE_STAYS_S - 1)
    assert fetching(told, 60_000_000).wait(PAGE_STAYS_S * 2).page == page, "past the thirty seconds, with nobody touching it"
    assert told.on("update.status", state="installing").wait(PAGE_STAYS_S * 20).page == page, "however long it takes"
    assert told.on("update.status", state="restarting").wait(PAGE_STAYS_S * 2).page == page, "until the app is gone"
    if page == "general":
        assert says_of_the_update(told) == "Restarting"


@pytest.mark.parametrize("ended", [{"state": "failed", "why": "the pack is not the size the update file says"},
                                   {"state": "refused", "why": "it is not signed by us"},
                                   {"state": "something new"}])
def test_when_the_update_has_ended_the_page_stays_as_long_as_any_page_from_then(told, ended):
    """So that what the row says of it can be read: it had been open far longer than a page stays."""
    told.on("update.ready", commit="abcdef1234567890").opens("general").face.apply_update()
    fetching(told).wait(PAGE_STAYS_S * 3)
    told.on("update.status", **ended)
    assert told.wait(PAGE_STAYS_S - 1).page == "general", "thirty seconds from when it ended"
    assert told.wait(1).page == "", "and then it closes like any other"


def test_a_page_he_leaves_while_an_update_is_fetched_is_left_and_the_row_has_it_when_he_comes_back(told):
    told.on("update.ready", commit="abcdef1234567890").opens("general").face.apply_update()
    told.face.asks()
    fetching(told, 10_000_000).face.back()
    told.face.back()
    assert told.page == "", "it is his to leave"
    assert fetching(told, 70_000_000).wait(PAGE_STAYS_S).page == "", "and what goes on opens nothing"
    assert says_of_the_update(told.opens("general")) == "Downloading 61%"
    assert told.wait(PAGE_STAYS_S * 2).page == "general"


def test_the_wake_phrase_still_takes_the_page_while_an_update_is_fetched(told):
    told.opens("general")
    assert fetching(told).wake_phrase().page == ""


def test_the_loudspeakers_bar_is_left_as_ever_while_an_update_is_fetched(told):
    """It is on the face, and no page of the settings."""
    fetching(told).opens("sound")
    assert told.wait(SOUND_STAYS_S - 0.5).page == "sound" and told.wait(0.5).page == ""


@pytest.mark.parametrize("state", ["downloading", "installing", "restarting"])
def test_the_face_says_that_a_pack_is_on_its_way_from_its_first_byte_to_the_new_start(told, state):
    """The user, 14 December: "Yes, a small mark on the settings control". With no page open nothing said that
    the puck was about to start again by itself. Since 31 December General opens for it too, whose row has it."""
    assert told.face.shows()["fetching"] is False
    assert told.on("update.status", state=state, done=1, of=48_000_000).face.shows()["fetching"] is True
    assert told.face.shows()["page"] == "general"


@pytest.mark.parametrize("ended", [{"state": "failed"}, {"state": "refused", "why": "it is not signed by us"},
                                   {"state": "refused", "put_back": True}, {"state": "current"}, {"state": "ready"},
                                   {"state": "unreachable"}, {"state": "off"}, {"state": "looking"}, {"state": ""}, {}])
def test_the_face_no_longer_says_so_when_the_update_has_ended_however_it_ended(told, ended):
    told.on("update.status", state="downloading", done=1, of=48_000_000).on("update.status", state="installing")
    assert told.face.shows()["fetching"] is True
    assert told.on("update.status", **ended).face.shows()["fetching"] is False


@pytest.mark.parametrize("state", ["looking", "ready", "current", "off", "unreachable", "refused", "failed", "something new"])
def test_a_pack_that_is_only_looked_for_or_only_ready_is_not_on_its_way(told, state):
    """Ready, it waits for a tap on its row; the settings say "Ready to install" there, and the face nothing."""
    assert told.on("update.status", state=state, commit="abcdef1234567890").face.shows()["fetching"] is False


def test_an_update_that_ends_with_no_page_open_opens_none(told):
    """One that began behind the lock, which opened nothing then; and its end opens nothing either."""
    locks(told)
    opens_her(fetching(told).on("update.status", state="failed", why="the network went"))
    assert told.wait(1).face.shows()["page"] == ""


# --- An update that begins opens General (the user, 31 December) --------------------------

def test_an_update_that_begins_by_itself_opens_general_whose_row_says_how_far_it_is(told):
    """The user, 31 December: "updated starting should be announced and screen switched to general where where
    active update is visualized". The pucks' update begins by itself after an hour unused."""
    assert told.face.shows()["page"] == ""
    fetching(told, 20_520_000)
    assert told.face.shows()["page"] == "general"
    assert (says_of_the_update(told), told.face.shows()["fetching"]) == ("Downloading 18%", True)
    assert told.wait(PAGE_STAYS_S * 4).face.shows()["page"] == "general", "and it stays while the pack is on its way"


def test_a_tap_on_update_from_the_settings_menu_opens_general(told):
    told.on("update.ready", commit="abcdef1234567890").opens("settings").face.apply_update()
    assert fetching(told).face.shows()["page"] == "general"


def test_asleep_the_face_comes_on_for_an_update_and_goes_dark_again_if_it_came_to_nothing(told):
    asleep(told).on("tts.finished")
    assert told.shows[0] == "asleep"
    assert fetching(told).face.shows()["page"] == "general"
    assert told.shows[0] == "rest", "the face is on, at rest under the page"
    told.on("update.status", state="failed", why="the network went")
    assert told.shows[0] == "asleep" and told.face.shows()["page"] == "", "the app sleeps on: so does the face"


def test_asleep_and_woken_while_an_update_runs_she_stays_awake_when_it_ends(told):
    asleep(told).on("tts.finished")
    fetching(told).on("sleep.wake")
    told.on("update.status", state="failed", why="the network went")
    assert told.shows[0] != "asleep"


@pytest.mark.parametrize("page", ["wifi", "sound"])
def test_a_page_he_has_open_is_left_when_an_update_begins(told, page):
    told.opens(page)
    assert fetching(told).face.shows()["page"] == page


def test_an_update_that_begins_behind_the_lock_opens_nothing(told):
    """General over the lock's page would be a way round it."""
    locks(told)
    page = told.face.shows()["page"]
    assert fetching(told).face.shows()["page"] == page


def test_a_pack_the_app_only_says_is_ready_is_said_so_on_the_row(told):
    """An app that says "update.ready" and nothing of where it stands: the row is lit, and says why."""
    assert says_of_the_update(told.on("update.ready", commit="abcdef1234567890")) == "Ready to install"


# --- The user's name ----------------------------------------------------------------------

def test_the_users_name_is_typed_on_general_and_kept_as_it_is_typed(told):
    told.opens().opens("general").face.asks()
    told.face.name_the_user()
    assert (told.face.shows()["naming"], told.face.shows()["whose"]) == (True, "user")
    told.face.use_user_name("  Elena   Marsh ")
    shown = told.face.shows()
    assert (shown["user"], shown["naming"], told.page) == ("Elena Marsh", False, "general")
    assert told.face.asks() == [("user.named", {"name": "Elena Marsh"})]
    told.face.name_the_puck()
    assert told.face.shows()["whose"] == "puck", "and the keys are then the puck's again"
    told.face.use_user_name("Jonah Marsh")
    assert told.face.shows()["user"] == "Elena Marsh" and told.face.asks() == [], "not while they are"


def test_the_face_starts_with_the_name_the_app_has_and_hears_when_it_is_set_elsewhere():
    told = Told(user="Elena Marsh")
    assert told.face.shows()["user"] == "Elena Marsh"
    assert told.on("state.active_user_name", value="Jonah Marsh", old="Elena Marsh").face.shows()["user"] == "Jonah Marsh"
    assert told.on("state.active_user_name", value=None, old="Jonah Marsh").face.shows()["user"] == "", "taken away at the upload page"


def test_no_name_typed_takes_the_users_name_away(told):
    told.opens().opens("general").on("state.active_user_name", value="Elena Marsh").face.asks()
    told.face.name_the_user()
    told.face.use_user_name("   ")
    assert told.face.shows()["user"] == "" and told.face.asks() == [("user.named", {"name": ""})]


def test_the_users_name_is_sixty_characters_at_the_most(told):
    told.opens().opens("general").face.asks()
    told.face.name_the_user()
    told.face.use_user_name("Maximiliana " * 8)
    [(event, said)] = told.face.asks()
    assert event == "user.named" and len(said["name"]) <= face_module.USER_NAME_CHARS == 60 and said["name"].startswith("Maximiliana Maximiliana")
    assert not said["name"].endswith(" ")
    # As many as the lock keeps of it, and as the upload page takes.
    import re
    kept = re.search(r"^NAME_CHARS = (\d+)", (REPO / "aura" / "boot" / "lock.py").read_text(), re.M).group(1)
    taken = re.search(r"^MAX_USER_NAME_CHARS = (\d+)", (REPO / "aura" / "device" / "upload.py").read_text(), re.M).group(1)
    assert int(kept) == int(taken) == face_module.USER_NAME_CHARS


def test_back_from_the_keys_for_the_users_name_keeps_the_name_there_was(told):
    told.opens().opens("general").on("state.active_user_name", value="Elena Marsh").face.asks()
    told.face.name_the_user()
    told.face.back()
    assert (told.page, told.face.shows()["naming"], told.face.shows()["user"]) == ("general", False, "Elena Marsh")
    assert told.face.asks() == []


def test_the_users_name_means_nothing_off_the_general_page(told):
    told.face.name_the_user()
    told.face.use_user_name("Elena Marsh")
    told.opens()
    told.face.asks()
    told.face.name_the_user()
    told.face.use_user_name("Elena Marsh")
    assert told.face.shows()["user"] == "" and told.face.asks() == []


# --- The Power page -----------------------------------------------------------------------

def test_the_power_page_asks_the_app_to_put_her_to_sleep_and_to_start_her_again(told):
    """The app does both and says so; the page does nothing to the face by itself."""
    told.opens().opens("power").face.asks()
    told.face.sleep()
    assert told.face.asks() == [("sleep.ask", {})] and told.shows[0] == "rest"
    told.face.restart()
    assert told.face.asks() == [("restart.begin", {})] and told.shows[0] == "rest"


@pytest.mark.parametrize("page", ["", "settings", "general", "security", "sound"])
def test_neither_is_asked_from_any_other_page(told, page):
    told.opens(page).face.asks()
    told.face.sleep()
    told.face.restart()
    assert told.face.asks() == []


def test_the_seconds_before_a_restart_say_that_it_is_one(told):
    assert told.on("shutdown.tick", secs_left=10, of=10, restart=True).face.shows()["restarting"] is True
    assert told.shows[0] == "shutdown" and told.face.shows()["seconds"] == 10
    assert told.on("shutdown.called_off").face.shows()["restarting"] is False
    assert counted(told, 10).face.shows()["restarting"] is False, "a shutdown says nothing of it"



# --- Erasing everything --------------------------------------------------------------------
# The way back when neither her voice nor the passcode opens her (boot/reset.py): a page that says what is
# lost, with a control that is held; then ten seconds on the face, where a tap calls it off.

RESET_BEGIN = ("reset.begin", {})


def test_the_power_page_opens_the_page_that_erases_everything_and_back_goes_to_it(told):
    told.opens().opens("power").opens("reset").face.asks()
    assert told.page == "reset" and told.shows[0] == "rest"
    told.face.back()
    assert told.page == "power" and told.face.asks() == [], "nothing was asked for"


def test_held_to_its_end_the_app_is_asked_and_nothing_is_shown_as_erased(told):
    told.opens("reset").face.asks()
    told.face.erase()
    assert told.face.asks() == [RESET_BEGIN]
    assert (told.page, told.shows[0]) == ("reset", "rest"), "the app counts first, and says so"


@pytest.mark.parametrize("page", ["", "settings", "power", "security"])
def test_nothing_is_erased_from_any_other_page(told, page):
    told.opens(page).face.asks()
    told.face.erase()
    assert told.face.asks() == []


def test_the_page_closes_by_itself_like_any_other(told):
    assert told.opens("reset").wait(PAGE_STAYS_S + 1).page == ""


def test_the_seconds_before_everything_is_erased_are_on_the_face_and_the_page_is_gone(told):
    told.opens("reset").face.erase()
    told.on("reset.tick", secs_left=10, of=10)
    shown = told.face.shows()
    assert (shown["mode"], shown["seconds"], shown["progress"], shown["page"]) == ("erasing", 10, 0.9, "")
    assert told.on("reset.tick", secs_left=3, of=10).face.shows()["seconds"] == 3
    assert told.says("Erasing everything on this device in ten seconds.").shows == ("erasing", "", ""), "said, not shown"
    assert told.opens("settings").page == "", "nothing opens meanwhile"


def test_called_off_the_face_is_back(told):
    told.on("reset.tick", secs_left=10, of=10).on("reset.tick", secs_left=9, of=10).on("reset.called_off")
    assert told.face.shows() == AT_REST


def test_erased_the_face_says_so_and_nothing_brings_it_back(told):
    told.on("reset.tick", secs_left=1, of=10).on("reset.done")
    assert (told.shows[0], told.face.shows()["seconds"]) == ("erased", 0)
    told.on("reset.called_off").wake_phrase().on("sleep.begin").on("shutdown.tick", secs_left=10, of=10)
    assert told.opens("settings").shows[0] == "erased" and told.page == ""


def test_the_locks_page_has_a_way_to_it_while_it_is_up(told):
    locks(told)
    assert told.opens("settings").page == "", "no other page opens"
    assert told.opens("reset").page == "reset" and told.shows[0] == "locked"
    told.face.back()
    assert (told.page, told.shows[0]) == ("", "locked"), "back is the lock's page, and not the Power page"


def test_there_is_no_way_to_it_from_a_dark_panel(told):
    locks(told, asked=False)
    assert told.opens("reset").page == ""


def test_what_the_lock_says_of_a_voice_does_not_take_the_page_away(told):
    """Whoever is at the page may be heard meanwhile, and is not her owner."""
    locks(told).opens("reset")
    locks(told, text="Voice not recognized", refused=True)
    assert told.page == "reset"
    told.face.erase()
    assert RESET_BEGIN in told.face.asks()


def test_with_nobody_there_the_page_goes_down_with_the_locks(told):
    locks(told).opens("reset")
    assert locks(told, asked=False).page == ""
    assert locks(told).page == "", "and is not there when the lock's page comes up again"


def test_opened_while_the_page_is_up_it_is_closed_and_the_lock_opens(told):
    """Whoever can open her does not need it."""
    locks(told).opens("reset")
    assert (opens_her(told).page, told.shows[0]) == ("", "unlocking")


def test_locked_the_seconds_are_shown_and_called_off_the_locks_page_is_back(told):
    locks(told).opens("reset").face.erase()
    told.on("reset.tick", secs_left=10, of=10)
    assert (told.shows[0], told.page) == ("erasing", "")
    locks(told, text="Voice not recognized", refused=True)
    assert told.shows[0] == "erasing", "the lock goes on saying how things stand"
    assert the_lock(told.on("reset.called_off")) == {**LOCKED_BY_VOICE, "prompt": "Voice not recognized", "denied": True}


def test_opened_during_the_seconds_the_app_calls_it_off_and_the_face_is_there(told):
    locks(told).on("reset.tick", secs_left=10, of=10)
    opens_her(told).on("reset.called_off")
    assert told.shows[0] == "rest"


def test_the_face_is_drawn_at_every_refresh_while_the_seconds_go(told):
    assert told.on("reset.tick", secs_left=10, of=10).face.drawn_every() == 1


# --- The Security page -------------------------------------------------------------------

LOCKED = {"lock": True, "unlocks": "voice", "passcode": False, "voice": True}
SECURITY = ("lock", "unlocks", "coded", "voiced")
CODE = "418205"


def security(told) -> dict:
    shown = told.face.shows()
    return {name: shown[name] for name in ("page", "securing", "proves", "prompt", "denied")}


def on_the_security_page(told, **state):
    told.opens().opens("security").on("security.state", **{**LOCKED, **state}).face.asks()
    return told


def test_until_the_app_says_she_is_locked_as_the_screen_was_started(told):
    """screen.py starts the face with what the boot goes by (VOICE_ENROLLMENT_ENABLED)."""
    assert [Told(lock=lock).face.shows()[name] for lock in (True, False) for name in SECURITY] == [
        True, "voice", False, True, False, "voice", False, False]


def test_the_security_page_shows_how_the_app_says_things_stand(told):
    told.opens().opens("security").on("security.state", lock=True, unlocks="passcode", passcode=True, voice=False)
    assert [told.face.shows()[name] for name in SECURITY] == [True, "passcode", True, False]
    told.on("security.state", lock=False, unlocks="voice", passcode=True, voice=True)
    assert [told.face.shows()[name] for name in SECURITY] == [False, "voice", True, True]


def test_what_the_app_says_of_the_lock_while_the_page_is_shut_is_kept_for_the_settings(told):
    assert told.on("security.state", **LOCKED).opens().face.shows()["lock"] is True


def test_a_tap_changes_nothing_by_itself_and_the_app_is_asked(told):
    """What opens her is the app's to keep: the rows change when it says they have."""
    on_the_security_page(told)
    told.face.switch_lock()
    assert told.face.asks() == [("security.lock", {"on": False})] and told.face.shows()["lock"] is True
    told.face.choose_what_unlocks()
    assert told.face.asks() == [("security.unlocks", {"by": "passcode"})] and told.face.shows()["unlocks"] == "voice"
    told.face.change_passcode()
    assert told.face.asks() == [("security.passcode", {})]
    told.on("security.state", lock=False, unlocks="passcode", passcode=True, voice=True)
    told.face.record_voice()
    assert told.face.asks() == [("security.voice", {})]
    told.face.switch_lock()
    told.face.choose_what_unlocks()
    assert told.face.asks() == [("security.lock", {"on": True}), ("security.unlocks", {"by": "voice"})]


def test_without_a_passcode_the_lock_takes_one_on_the_way_to_the_voice(told):
    """The user, 14 December: "passcode must be set as part of setup wizard". The lock holds it (aura/boot/lock.py):
    asked for the voice on a device with no passcode it asks for a passcode first, with a line of its own, says
    that she has one, and goes on to the voice by itself. The page says what was tapped and shows what it is told."""
    on_the_security_page(told, lock=False, passcode=False, voice=False)
    told.face.record_voice()
    assert told.face.asks() == [("security.voice", {})], "the page says what was tapped; what comes first is the lock's"
    told.on("security.asked", step="new", by="passcode", text="First a passcode, then your voice", refused=False)
    assert (told.face.shows()["securing"], told.face.shows()["prompt"]) == ("new", "First a passcode, then your voice")
    told.face.enter_code(CODE)
    told.on("security.asked", step="again", by="passcode", text="", refused=False)
    told.face.enter_code(CODE)
    told.on("security.state", lock=False, unlocks="voice", passcode=True, voice=False)
    told.on("security.asked", step="voice", by="voice", text="Tell me about your day", refused=False)
    assert (told.face.shows()["coded"], told.face.shows()["securing"]) == (True, "voice"), "the step is not lost to what the lock says"
    told.face.asks()
    told.face.back()
    assert told.face.asks() == [("security.cancel", {})]
    told.on("security.asked", step="", by="voice", text="", refused=False)
    assert (told.face.shows()["coded"], told.face.shows()["voiced"], told.face.shows()["securing"]) == (True, False, "")


@pytest.mark.parametrize("page", ["", "settings", "general", "power"])
def test_nothing_of_the_lock_is_asked_from_any_other_page(told, page):
    told.opens(page).face.asks()
    for tap in (told.face.switch_lock, told.face.choose_what_unlocks, told.face.change_passcode, told.face.record_voice):
        tap()
    told.face.enter_code(CODE)
    assert told.face.asks() == []


def test_the_app_asks_for_the_passcode_before_it_changes_anything_and_the_digits_go_to_it(told):
    on_the_security_page(told, unlocks="passcode", passcode=True)
    told.face.switch_lock()
    told.face.asks()
    told.on("security.asked", step="prove", by="passcode", text="Enter the passcode")
    assert security(told) == {"page": "security", "securing": "prove", "proves": "passcode",
                              "prompt": "Enter the passcode", "denied": False}
    told.face.enter_code(CODE)
    assert told.face.asks() == [("security.code", {"code": CODE})]
    told.on("security.asked", step="prove", by="passcode", text="That is not the passcode", refused=True)
    assert security(told)["denied"] is True and security(told)["prompt"] == "That is not the passcode"
    told.face.enter_code(CODE)
    told.on("security.asked", step="").on("security.state", **{**LOCKED, "lock": False})
    assert security(told) == {"page": "security", "securing": "", "proves": "voice", "prompt": "", "denied": False}
    assert told.face.shows()["lock"] is False


def test_the_digits_are_kept_nowhere_on_the_face(told):
    """They go to the app once. Nothing the face shows or keeps has them after."""
    on_the_security_page(told).on("security.asked", step="new", by="passcode", text="Six digits")
    told.face.enter_code(CODE)
    assert told.face.asks() == [("security.code", {"code": CODE})]
    assert CODE not in repr(vars(told.face)) and CODE not in repr(told.face.shows())


def test_a_new_passcode_is_typed_twice(told):
    on_the_security_page(told)
    told.face.change_passcode()
    told.on("security.asked", step="prove", by="voice", text="In your own voice, to change this")
    assert security(told)["securing"] == "prove" and security(told)["proves"] == "voice"
    told.face.enter_code(CODE)
    told.on("security.asked", step="new", by="passcode", text="Six digits")
    assert security(told)["securing"] == "new"
    told.on("security.asked", step="again", by="passcode", text="Once more")
    assert security(told)["securing"] == "again" and security(told)["prompt"] == "Once more"
    told.on("security.asked", step="").on("security.state", **{**LOCKED, "passcode": True})
    assert security(told)["securing"] == "" and told.face.shows()["coded"] is True


def test_each_thing_the_app_says_of_what_was_typed_empties_the_keypad(told):
    """The keypad is emptied whenever `attempt` changes (Proof.qml): refused, or on to the next step."""
    on_the_security_page(told)
    before = told.face.shows()["attempt"]
    told.on("security.asked", step="new", by="passcode", text="Six digits")
    told.on("security.asked", step="again", by="passcode", text="Once more")
    told.on("security.asked", step="new", by="passcode", text="They were not the same", refused=True)
    assert told.face.shows()["attempt"] == before + 3


def test_while_the_voice_is_learned_anew_the_page_says_what_the_app_says(told):
    on_the_security_page(told).face.record_voice()
    told.on("security.asked", step="voice", text="Learning your voice, 2 of 3")
    assert security(told) == {"page": "security", "securing": "voice", "proves": "voice",
                              "prompt": "Learning your voice, 2 of 3", "denied": False}
    told.face.enter_code(CODE)
    assert ("security.code", {"code": CODE}) not in told.face.asks(), "there is no keypad then"


def test_while_the_app_asks_for_something_the_rows_are_not_there_to_be_tapped(told):
    on_the_security_page(told).on("security.asked", step="prove", by="passcode", text="Enter the passcode")
    for tap in (told.face.switch_lock, told.face.choose_what_unlocks, told.face.change_passcode, told.face.record_voice):
        tap()
    assert told.face.asks() == []


def test_a_step_the_face_does_not_know_is_the_end_of_it(told):
    on_the_security_page(told).on("security.asked", step="prove", by="passcode", text="Enter the passcode")
    assert security(told.on("security.asked", step="fingerprint", text="Touch the sensor"))["securing"] == ""
    assert security(told)["prompt"] == ""


def test_going_back_from_what_the_app_asks_for_returns_to_the_rows_and_tells_the_app(told):
    on_the_security_page(told).on("security.asked", step="prove", by="passcode", text="Enter the passcode")
    told.face.back()
    assert security(told) == {"page": "security", "securing": "", "proves": "passcode", "prompt": "", "denied": False}
    assert told.face.asks() == [("security.cancel", {})]
    told.face.back()
    assert told.page == "settings" and ("security.cancel", {}) not in told.face.asks(), "nothing was being asked"


@pytest.mark.parametrize("closed_by", ["sleep", "a shutdown", "another page"])
def test_a_page_that_closes_while_the_app_asks_tells_it_that_nothing_is_to_come_of_it(told, closed_by):
    on_the_security_page(told).on("security.asked", step="new", by="passcode", text="Six digits")
    if closed_by == "sleep":
        told.on("sleep.begin")
    elif closed_by == "a shutdown":
        counted(told, 10)
    else:
        told.opens("files")
    assert ("security.cancel", {}) in told.face.asks() and told.face.shows()["securing"] == ""


def test_a_passcode_that_is_being_typed_is_lost_neither_to_the_wake_phrase_nor_to_time(told):
    on_the_security_page(told).on("security.asked", step="new", by="passcode", text="Six digits")
    assert told.wake_phrase().page == "security" and told.wait(PAGE_STAYS_S * 3).page == "security"
    told.on("security.asked", step="")
    assert told.wait(PAGE_STAYS_S - 1).page == "security", "and the rows stay their time from then"
    assert told.wait(1).page == ""


def test_what_the_app_asks_for_while_the_page_is_not_open_is_not_shown(told):
    assert security(told.on("security.asked", step="prove", by="passcode", text="Enter the passcode"))["securing"] == ""
    assert security(told.opens().on("security.asked", step="prove", by="passcode", text="Enter the passcode"))["securing"] == ""
    told.opens("security").face.enter_code(CODE)
    assert ("security.code", {"code": CODE}) not in told.face.asks(), "nothing was asked for"


# --- Locked -----------------------------------------------------------------------------
# The app's lock (aura/boot/lock.py) says when she is locked, whether its page is up, and what opens her.

def locks(told, asked=True, by="voice", passcode=False, voice=None, text="", refused=False):
    """The lock says how things stand, with her locked."""
    return told.on("lock.state", locked=True, asked=asked, by=by, passcode=passcode,
                   voice=by == "voice" if voice is None else voice, text=text, refused=refused)


def opens_her(told):
    """The lock says she is locked no longer."""
    return told.on("lock.state", locked=False, asked=False, by="voice", passcode=False, voice=False, text="", refused=False)


def the_lock(told):
    shown = told.face.shows()
    return {name: shown[name] for name in ("mode", "asked", "proof", "keys", "hears", "keying", "prompt", "denied")}


LOCKED_BY_VOICE = {"mode": "locked", "asked": True, "proof": "voice", "keys": False, "hears": True, "keying": False,
                   "prompt": "", "denied": False}


def test_locked_when_she_has_started_the_locks_page_is_there_and_not_the_face(starting):
    """Everything is loaded first; then the lock says she is locked, and that its page is up."""
    starting.on("boot.complete")
    assert locks(starting, asked=False).face.shows()["mode"] == "locked"
    assert the_lock(locks(starting)) == LOCKED_BY_VOICE
    assert starting.page == ""


def test_a_lock_that_spoke_before_the_boot_did_is_not_lost(starting):
    assert locks(starting).face.shows()["mode"] == "boot", "she is still starting"
    assert the_lock(starting.on("boot.complete")) == LOCKED_BY_VOICE


def test_locked_nothing_of_what_she_hears_or_says_is_on_the_face(told):
    locks(told).wake_phrase().listener("transcribing").on("transcript.heard", text=QUESTION).listener("waiting")
    assert told.shows == ("locked", "", "")
    told.says("Let me hear your voice. Say a sentence or two.").on("tts.finished")
    assert told.shows == ("locked", "", ""), "her ask moves the ring, and the page has words of its own"
    assert told.wait(60).shows == ("locked", "", "")


def test_locked_no_page_opens_and_one_that_was_open_is_closed(told):
    told.opens("files").face.asks()
    locks(told, asked=False)
    assert told.page == "" and ("files.closed", {}) in told.face.asks(), "what let a phone in is on the screen no longer"
    for page in ("settings", "files", "sound", "security"):
        assert locks(told).opens(page).page == ""
    assert told.face.asks() == []


def test_with_nobody_there_the_page_goes_and_the_face_is_dark_as_when_she_sleeps(told):
    assert the_lock(locks(told, asked=False))["asked"] is False
    assert the_lock(locks(told))["asked"] is True, "the wake phrase or a touch, which the lock hears, brings it up"


def test_the_page_says_what_the_lock_says_of_a_voice_it_did_not_know(told):
    attempt = locks(told).face.shows()["attempt"]
    locks(told, text="Voice not recognized", refused=True)
    assert the_lock(told) == {**LOCKED_BY_VOICE, "prompt": "Voice not recognized", "denied": True}
    assert told.face.shows()["attempt"] == attempt + 1


def test_where_digits_open_her_too_a_control_brings_the_keypad_up_and_its_digits_go_to_the_lock(told):
    locks(told, passcode=True, text="Voice not recognized", refused=True).face.asks()
    assert the_lock(told) == {**LOCKED_BY_VOICE, "keys": True, "prompt": "Voice not recognized", "denied": True}
    told.face.enter_code(CODE)
    assert told.face.asks() == [], "the keypad is not on the page"
    told.face.use_passcode()
    assert the_lock(told) == {**LOCKED_BY_VOICE, "keys": True, "keying": True}, "and what was said of a voice is not over it"
    told.face.enter_code(CODE)
    assert told.face.asks() == [("security.code", {"code": CODE})]
    assert CODE not in repr(vars(told.face)), "the digits are kept nowhere"
    locks(told, passcode=True, text="Wrong passcode", refused=True)
    assert the_lock(told) == {**LOCKED_BY_VOICE, "keys": True, "keying": True, "prompt": "Wrong passcode", "denied": True}
    told.face.use_voice()
    assert the_lock(told) == {**LOCKED_BY_VOICE, "keys": True}
    told.face.enter_code(CODE)
    assert told.face.asks() == []


def test_a_page_that_asks_for_the_passcode_has_the_keypad_and_no_way_to_the_voice(told):
    locks(told, by="passcode", passcode=True).face.asks()
    assert the_lock(told) == {**LOCKED_BY_VOICE, "proof": "passcode", "keys": True, "hears": False, "keying": True}
    told.face.use_voice()
    assert the_lock(told)["keying"] is True, "a voice does not open her"
    told.face.enter_code(CODE)
    assert told.face.asks() == [("security.code", {"code": CODE})]


def test_after_three_voices_that_were_not_hers_the_keypad_is_the_page_and_no_voice_is_listened_for(told):
    """The user at the Orin NX, 14 December: "At that point ring should stop pulsating since shes no longer
    istening and ptompt user to use passcode instead". The lock then says what the page of a device with
    a passcode alone is told (aura/boot/lock.py), with why: the keypad comes by itself."""
    locks(told, passcode=True, voice=True, text="Voice not recognized", refused=True).face.asks()
    assert (the_lock(told)["hears"], the_lock(told)["keying"]) == (True, False)
    locks(told, by="passcode", passcode=True, voice=False, text="Voice not recognized. Enter your passcode", refused=True)
    assert the_lock(told) == {**LOCKED_BY_VOICE, "proof": "passcode", "keys": True, "hears": False, "keying": True,
                              "prompt": "Voice not recognized. Enter your passcode", "denied": True}
    told.face.use_voice()
    assert the_lock(told)["keying"] is True, "there is no way back to the voice"
    told.face.enter_code(CODE)
    assert told.face.asks() == [("security.code", {"code": CODE})]


def test_with_no_passcode_there_is_no_keypad(told):
    locks(told).face.use_passcode()
    assert the_lock(told)["keying"] is False
    told.face.enter_code(CODE)
    assert told.face.asks() == []


def test_the_page_that_comes_up_again_asks_for_the_voice_again(told):
    locks(told, passcode=True).face.use_passcode()
    locks(told, passcode=True, asked=False)
    assert the_lock(locks(told, passcode=True))["keying"] is False


def test_digits_go_nowhere_while_the_page_is_not_up(told):
    locks(told, by="passcode", passcode=True, asked=False).face.asks()
    told.face.enter_code(CODE)
    assert told.face.asks() == []


def test_opened_the_lock_is_shown_opening_and_then_the_face_is_there(told):
    locks(told, passcode=True, text="Voice not recognized", refused=True).face.use_passcode()
    attempt = opens_her(told).face.shows()["attempt"]
    assert the_lock(told) == {"mode": "unlocking", "asked": False, "proof": "", "keys": False, "hears": False,
                              "keying": False, "prompt": "", "denied": False}
    assert told.opens("settings").page == "", "nothing is opened yet"
    assert told.wait(UNLOCKING_S - 0.1).face.shows()["mode"] == "unlocking"
    assert told.wait(0.2).face.shows() == {**AT_REST, "attempt": attempt}
    assert told.opens("settings").page == "settings"


def test_what_she_says_when_she_is_opened_is_said_and_not_shown_when_the_face_is_there(told):
    """The welcome, at the start; her greeting, after sleep. It begins while the lock is seen to open, and
    the face that comes is the one of her speaking."""
    opens_her(locks(told)).says("Welcome back.")
    assert told.shows == ("unlocking", "", "")
    assert told.wait(UNLOCKING_S).shows == ("speaking", "", "")
    assert told.on("tts.finished").shows == ("rest", "", ""), "and nothing of it stays"


def test_what_she_had_said_before_the_face_was_there_is_not_shown_after_it(told):
    opens_her(locks(told)).says("Hello. I'm here.").on("tts.finished")
    assert told.wait(UNLOCKING_S).shows == ("rest", "", "")


def test_told_she_is_not_locked_when_she_was_not_nothing_is_shown_opening(told):
    assert opens_her(told).face.shows() == {**AT_REST, "attempt": 1}
    told.question().says("Dev Okafor.")
    assert opens_her(told).shows == ("speaking", QUESTION, "Dev Okafor.")


def test_asleep_she_is_locked_and_whoever_wakes_her_finds_the_locks_page(told):
    """Sleep locks her, with the page down; the wake phrase or a tap has the lock bring it up."""
    assert locks(told.on("sleep.begin"), asked=False).shows == ("locked", "", "")
    assert the_lock(locks(told.wake_phrase()))["asked"] is True
    assert opens_her(told).wait(UNLOCKING_S).shows == ("rest", "", "")


def test_locked_the_face_is_drawn_at_every_refresh(told):
    assert locks(told).wake_phrase().face.drawn_every() == 1


def test_a_device_that_starts_locked_is_set_up_when_it_has_been_opened():
    """One that learned a voice before there was a setup, as the Orin NX did."""
    new = Told(started=False, setup=True)
    locks(new.on("boot.complete"))
    assert (new.page, new.face.shows()["setup"]) == ("", False)
    new.hears(cable=True)
    opens_her(new)
    assert new.page == ""
    shown = new.wait(UNLOCKING_S).face.shows()
    assert (shown["page"], shown["naming"], shown["setup"]) == ("general", True, True)


def test_a_setup_she_was_locked_in_the_middle_of_comes_again_when_she_is_opened(new):
    new.face.go_on()
    assert locks(new).page == "" and new.face.shows()["setup"] is False
    assert opens_her(new).wait(UNLOCKING_S).page == "general"
    assert ("setup.done", {}) not in new.face.asks()


def test_on_no_network_the_wifi_page_waits_until_she_is_opened(starting):
    locks(starting.on("boot.complete")).hears(*STREET)
    assert starting.page == ""
    starting.wake_phrase().face.asks()          # which has the lock bring its page up, and is no reason to leave it out
    opens_her(starting)
    assert starting.hears(*STREET).page == "", "not while the lock is seen to open"
    assert starting.wait(UNLOCKING_S).face.asks() == [LOOK]
    assert starting.hears(*STREET).page == "wifi"


# --- The first setup ---------------------------------------------------------------------

@pytest.fixture
def new():
    """A device that has not been set up, started and on a network by cable."""
    told = Told(started=False, setup=True)
    told.on("boot.complete").hears(cable=True).face.asks()
    return told


def test_a_device_that_was_set_up_starts_on_the_face(starting):
    assert starting.on("boot.complete").page == "" and starting.face.shows()["setup"] is False


def test_a_new_device_asks_for_its_name_when_it_has_started(new):
    shown = Told(started=False, setup=True).face.shows()
    assert (shown["mode"], shown["page"], shown["setup"]) == ("boot", "", False), "not while she starts"
    shown = new.face.shows()
    assert (shown["page"], shown["naming"], shown["whose"], shown["setup"]) == ("general", True, "puck", True)


def test_a_name_that_is_taken_goes_on_to_the_security_page_and_from_there_to_the_face(new):
    new.face.use_puck_name("1kitchen")
    assert new.page == "general" and new.face.name_why, "a name that will not do is said so, as in the settings"
    new.face.use_puck_name("Kitchen")
    shown = new.face.shows()
    assert (new.page, shown["naming"], shown["whose"], shown["setup"]) == ("general", True, "user", True), "then the user's name"
    assert new.face.asks() == [("puck.named", {"name": "kitchen"})]
    new.face.use_user_name("")
    assert new.face.shows()["whose"] == "user" and new.face.asks() == [], "no name is not taken for one: the page is passed over"
    new.face.use_user_name("Elena Marsh")
    assert (new.page, new.face.shows()["setup"]) == ("security", True)
    assert new.face.asks() == [("user.named", {"name": "Elena Marsh"}), ("security.look", {})]
    with_a_passcode(new)
    new.face.go_on()
    assert new.face.shows() == {**AT_REST, "puck": "kitchen", "user": "Elena Marsh", "coded": True,
                                "attempt": 3}, "the face, and the lock has answered three times"
    assert new.face.asks() == [("setup.done", {})], "and not the networks: the setup had them, or left them out"


NEW = {"lock": False, "unlocks": "voice", "passcode": False, "voice": False}      # what the lock says of a new device


def with_a_passcode(new, code=CODE):
    """The set-up's passcode gone through, with the lock's answers as it gives them (aura/boot/lock.py)."""
    new.face.asks()
    new.on("security.state", **NEW)
    assert new.face.asks() == [("security.passcode", {})], "asked for as soon as the lock has said that she has none"
    new.on("security.asked", step="new", by="passcode")
    new.face.enter_code(code)
    new.on("security.asked", step="again", by="passcode")
    new.face.enter_code(code)
    assert new.face.asks() == [("security.code", {"code": code})] * 2
    new.on("security.asked", step="", by="voice").on("security.state", **{**NEW, "passcode": True})
    assert new.face.asks() == [], "and not asked for again"
    return new


def test_the_names_can_be_passed_over_and_the_passcode_cannot(new):
    """The user, 14 December: "passcode must be set as part of setup wizard"."""
    new.face.go_on()
    assert (new.page, new.face.shows()["whose"]) == ("general", "user") and new.face.puck == ""
    new.face.go_on()
    assert new.page == "security" and new.face.user == ""
    new.face.asks()
    new.face.go_on()
    assert new.page == "security" and new.face.asks() == [], "before the lock has said how things stand"
    new.on("security.state", **NEW)
    assert new.face.asks() == [("security.passcode", {})]
    new.on("security.asked", step="new", by="passcode")
    new.face.go_on()
    new.face.back()
    assert (new.page, new.face.shows()["securing"], new.face.shows()["setup"]) == ("security", "new", True)
    assert new.face.asks() == [], "neither on nor back, and the lock is not told to leave it"
    new.face.enter_code(CODE)
    new.on("security.asked", step="again", by="passcode")
    new.face.back()
    assert new.face.shows()["securing"] == "again"
    new.face.enter_code(CODE)
    new.on("security.asked", step="", by="voice")
    new.face.go_on()
    assert new.page == "security", "the lock has not said yet that she has one"
    new.on("security.state", **{**NEW, "passcode": True})
    new.face.asks()
    new.face.go_on()
    asked = new.face.asks()
    assert new.page == "" and ("setup.done", {}) in asked
    assert not [event for event, _said in asked if event in ("puck.named", "user.named")], "and no name is given for either"


def test_a_passcode_that_came_to_nothing_is_asked_for_by_the_user_and_not_over_and_over(new):
    """Should the lock end the step without a passcode, the page has one row, which asks again. The face
    does not ask by itself a second time: a lock that ended every step at once would be asked for ever."""
    new.face.go_on()
    new.face.go_on()
    new.on("security.state", **NEW).on("security.asked", step="new", by="passcode").face.asks()
    new.on("security.asked", step="", by="voice").on("security.state", **NEW)
    assert new.face.asks() == [] and (new.page, new.face.shows()["securing"]) == ("security", "")
    new.face.go_on()
    assert new.page == "security"
    new.face.change_passcode()
    assert new.face.asks() == [("security.passcode", {})]


def test_a_device_that_has_a_passcode_already_is_not_asked_for_another_in_the_setup(new):
    """One that lost the power in the middle of its setup, after the passcode: the names again, and then the rows."""
    new.face.go_on()
    new.face.go_on()
    new.face.asks()
    new.on("security.state", lock=True, unlocks="passcode", passcode=True, voice=False)
    assert new.face.asks() == [] and new.face.shows()["securing"] == ""
    new.face.go_on()
    assert new.page == "" and ("setup.done", {}) in new.face.asks()


def test_in_the_setup_the_voice_is_learned_after_the_passcode(new):
    new.face.go_on()
    new.face.go_on()
    with_a_passcode(new)
    new.face.record_voice()
    assert new.face.asks() == [("security.voice", {})]
    new.on("security.asked", step="voice", by="voice", text="Say a sentence")
    new.face.back()
    assert (new.face.shows()["securing"], new.face.asks()) == ("", [("security.cancel", {})]), "which can be left, as in the settings"


def test_the_setup_waits_for_the_user(new):
    """Nobody may be there when she has started. Neither time nor the wake phrase takes it away."""
    assert new.wait(PAGE_STAYS_S * 10).page == "general"
    assert new.wake_phrase().page == "general"
    new.face.go_on()
    assert new.wait(PAGE_STAYS_S * 10).wake_phrase().page == "general" and new.face.shows()["whose"] == "user"
    new.face.go_on()
    assert new.wait(PAGE_STAYS_S * 10).wake_phrase().page == "security"
    new.on("security.state", **NEW).on("security.asked", step="new", by="passcode")
    assert new.wait(PAGE_STAYS_S * 10).wake_phrase().page == "security" and new.face.shows()["securing"] == "new"


def test_the_lock_can_be_changed_in_the_setup_as_in_the_settings(new):
    new.face.go_on()
    new.face.go_on()
    with_a_passcode(new)
    new.face.switch_lock()
    assert new.face.asks() == [("security.lock", {"on": True})]
    new.on("security.asked", step="prove", by="passcode")
    new.face.back()
    assert (new.page, new.face.shows()["securing"], new.face.shows()["setup"]) == ("security", "", True)
    assert new.face.asks() == [("security.cancel", {})]


@pytest.mark.parametrize("by", ["sleep", "a shutdown"])
def test_a_setup_that_sleep_or_a_shutdown_took_the_place_of_comes_again_at_her_next_start(new, by):
    """The screen is not told it was done, so it starts the next face as one that is not set up."""
    new.face.go_on()
    new.face.asks()
    if by == "sleep":
        new.on("sleep.begin").on("sleep.wake")
    else:
        counted(new, 10).on("shutdown.called_off")
    assert new.page == "" and new.face.shows()["setup"] is False
    assert ("setup.done", {}) not in new.face.asks()
    new.face.go_on()
    assert ("setup.done", {}) not in new.face.asks()


def test_going_on_means_nothing_when_she_is_not_being_set_up(told):
    told.opens().opens("general").face.asks()
    told.face.go_on()
    assert told.page == "general" and told.face.asks() == []
    told.face.name_the_puck()
    told.face.use_puck_name("Hall")
    assert told.page == "general", "a name set in the settings stays on General"


# Wi-Fi is the setup's first step (the user, 27 December, 12:20: "reset new board, wifi awkardly asked after
# app starts following greeting breaking up set up wizard"): her welcome, at "setup.done", comes after it.

def set_up_on(*networks, **more):
    """A new device that has started, and what the app said of its networks."""
    new = Told(started=False, setup=True)
    new.on("boot.complete").hears(*networks, **more)
    return new


def through_the_rest(new):
    """The names passed over, the zone kept if there is one, a passcode, and on to the face."""
    new.face.go_on()
    new.face.go_on()
    new.face.asks()
    with_a_passcode(new)
    new.face.go_on()
    return new


def test_on_no_network_the_setup_begins_with_the_wifi_page_and_goes_on_from_it_without_one():
    new = set_up_on(*STREET)
    shown = new.face.shows()
    assert (shown["page"], shown["setup"], shown["naming"]) == ("wifi", True, False)
    new.face.back()
    assert new.page == "wifi", "there is no way back from the setup's first step"
    new.face.go_on()
    shown = new.face.shows()
    assert (shown["page"], shown["naming"], shown["whose"], shown["setup"]) == ("general", True, "puck", True)
    through_the_rest(new)
    assert new.page == "" and new.face.asks() == [("setup.done", {})]
    assert new.hears(*STREET).page == "", "gone on from without a network: the page does not open by itself after her welcome"


def test_the_setups_wifi_page_joins_a_network_as_the_page_does_and_waits_for_the_join_to_go_on():
    new = set_up_on(*STREET)
    new.face.asks()
    new.face.choose("Alder Home")
    new.face.go_on()
    assert new.face.shows()["step"] == "password" and new.page == "wifi", "not from the password's keys"
    new.face.join("plum-tree-42")
    assert new.face.asks() == [("wifi.join", {"name": "Alder Home", "password": "plum-tree-42"})]
    new.face.back()
    assert new.wifi == {**ON_THE_LIST, "joining": "Alder Home"} and new.face.shows()["setup"] is True, "back to the list, in the setup"
    new.face.go_on()
    assert new.page == "wifi", "not while it is being joined"
    new.on("wifi.joined", name="Alder Home")
    new.face.go_on()
    assert (new.page, new.face.shows()["whose"]) == ("general", "puck")
    through_the_rest(new)
    assert new.face.asks() == [("setup.done", {})]


def test_the_wake_phrase_and_a_page_left_untouched_do_not_end_the_setups_wifi_page():
    new = set_up_on(*STREET)
    new.on("listener.wake")
    assert new.wait(PAGE_STAYS_S * 3).page == "wifi" and new.face.shows()["setup"] is True


@pytest.mark.parametrize("networks, more", [
    ((("Alder Home", 82, True, True), *STREET[1:]), {}),       # on a network
    (STREET, {"cable": True}),                                  # on a cable
    (STREET, {"on": False}),                                    # its Wi-Fi switched off
], ids=["on a network", "a cable", "wifi off"])
def test_the_setup_leaves_the_wifi_page_out_where_there_is_no_network_to_join(networks, more):
    new = set_up_on(*networks, **more)
    assert (new.page, new.face.shows()["whose"]) == ("general", "puck")
    through_the_rest(new)
    assert new.face.asks() == [("setup.done", {})]
    assert new.hears(*STREET).page == ""


def test_before_the_app_has_said_the_setup_is_on_the_wifi_page_at_once_and_no_control_of_the_face_opens_a_page():
    """The lead, 16:12: the whole answer waits for NetworkManager to listen anew, 9.1 s on the Orin NX, and the setup
    waited on the bare face, whose controls could be tapped. Now there is no moment between her start and its first page."""
    new = Told(started=False, setup=True)
    new.on("boot.complete")
    shown = new.face.shows()
    assert (shown["page"], shown["setup"], shown["looking"]) == ("wifi", True, True), "at once, saying that it looks"
    for page in ("files", "settings", "sound", "report", "power", "memory"):
        new.face.open(page)
        assert new.page == "wifi", page
    new.wait(PAGE_STAYS_S * 2)
    assert new.page == "wifi" and new.face.shows()["setup"] is True


@pytest.mark.parametrize("more", [True, False], ids=["its first answer", "its whole answer"])
def test_the_setups_wifi_page_goes_on_at_the_first_answer_that_says_it_is_not_needed(more):
    on_a_cable = Told(started=False, setup=True)
    on_a_cable.on("boot.complete").hears(cable=True, more=more)
    assert (on_a_cable.page, on_a_cable.face.shows()["whose"]) == ("general", "puck")
    joined = Told(started=False, setup=True)
    joined.on("boot.complete").hears(("Alder Home", 82, True, True), more=more)
    assert joined.page == "general"
    needed = Told(started=False, setup=True)
    needed.on("boot.complete").hears(*STREET, more=more)
    assert needed.page == "wifi"
    assert needed.hears(cable=True).page == "wifi", "decided once: a cable put in afterwards does not take the page away"


def test_what_is_begun_on_the_setups_wifi_page_before_the_first_answer_is_not_taken_away_by_it():
    new = Told(started=False, setup=True)
    new.on("boot.complete")
    new.face.other()                    # a network that does not say its name: the one thing there is before a list
    new.hears(cable=True)
    assert (new.page, new.face.shows()["step"]) == ("wifi", "name")


# --- How often the face is drawn -------------------------------------------------------
def test_the_face_is_drawn_at_every_second_refresh_while_she_listens_and_thinks_and_at_every_one_otherwise(told):
    """Whisper and the model have the GPU then, and wait while a frame is drawn."""
    assert told.face.drawn_every() == 1, "at rest"
    assert told.wake_phrase().face.drawn_every() == 2, "from the wake phrase"
    assert told.listener("transcribing").on("transcript.heard", text=QUESTION).face.drawn_every() == 2
    assert told.on("llm.started", text=QUESTION).listener("waiting").face.drawn_every() == 2, "while the model works"
    assert told.on("tts.started").face.drawn_every() == 2, "and while the voice makes the first sentence"
    assert told.on("tts.sentence", text="The plumber is Dev Okafor.").face.drawn_every() == 1, "as it sounds"
    assert told.on("tts.finished").face.drawn_every() == 2, "the model is still writing the next one"
    assert told.says("His number is 555 0177.").on("llm.finished").on("tts.finished").face.drawn_every() == 1
    assert told.wait(face_module.STAYS_AFTER_AN_ANSWER_S + 0.1).face.drawn_every() == 1


def test_with_a_page_open_the_face_is_drawn_at_every_refresh_whatever_she_does(told):
    """A finger drags the volume and moves the lists there."""
    told.question()
    assert told.shows[0] == "thinking" and told.face.drawn_every() == 2
    assert told.opens().face.drawn_every() == 1
    told.face.back()
    assert told.shows[0] == "thinking" and told.face.drawn_every() == 2


@pytest.mark.parametrize("does", ["starts", "sleeps", "shuts down"])
def test_the_face_is_drawn_at_every_refresh_while_she_starts_sleeps_and_shuts_down(does):
    told = Told(started=does != "starts")
    if does == "sleeps":
        told.on("sleep.begin")
    elif does == "shuts down":
        told.on("shutdown.tick", secs_left=10, of=10)
    assert told.shows[0] == {"starts": "boot", "sleeps": "asleep", "shuts down": "shutdown"}[does]
    assert told.face.drawn_every() == 1


def test_the_face_is_dark_for_good_while_she_sleeps_and_while_she_is_locked_with_nobody_at_the_lock(told):
    """The panel's light is out then (aura/screen/screen.py), and at no other time."""
    assert not told.face.dark, "at rest"
    assert told.on("sleep.begin").face.dark
    assert told.on("tts.sentence", text="Good night.").wake_phrase().face.dark, "whatever is heard or said, until she is woken"
    assert not told.on("sleep.wake").face.dark
    assert locks(told.on("sleep.begin"), asked=False).face.dark, "asleep and locked: nobody is there"
    assert not locks(told).face.dark, "the lock's page is up"
    assert locks(told, asked=False).face.dark, "and down again, nobody having opened her"
    assert not opens_her(told).face.dark


@pytest.mark.parametrize("event, said, shows", [
    ("shutdown.tick", {"secs_left": 10, "of": 10}, "shutdown"), ("shutdown.execute", {}, "off"),
    ("restart.execute", {}, "off"), ("reset.tick", {"secs_left": 10, "of": 10}, "erasing"),
], ids=["the seconds to shutting down", "shut down", "started again", "the seconds to a reset"])
def test_the_face_is_not_dark_for_good_where_the_app_is_about_to_end(told, event, said, shows):
    """Black as it may be: what the app leaves behind is lit, and so is whatever comes after it."""
    assert told.on(event, **said).shows[0] == shows
    assert not told.face.dark


def test_a_face_that_starts_is_not_dark_for_good_and_neither_is_one_with_a_page_open():
    assert not Told(started=False).face.dark
    told = Told()
    assert not told.opens().face.dark
    assert told.on("sleep.begin").face.dark, "the page went as she fell asleep"


# A start that is late, and one without a model (the user, 14 December: "build all three"). The boot waits
# for both models, up to ten minutes, says "boot.late" after the minute a start should take, and says with
# "boot.complete" what she started without (boot/orchestrator.py).

def test_a_start_that_is_late_says_so_under_her_name_whatever_is_loaded_after(starting):
    starting.loaded("voice").wait(1)
    assert starting.ring[1] == "Getting ready to listen" and not starting.face.shows()["late"]
    starting.on("boot.late", names=["whisper", "llm"])
    assert starting.ring[1] == "Taking longer than usual" and starting.face.shows()["late"]
    assert starting.wait(30).ring[1] == "Taking longer than usual", "the ring's own words do not come back"
    assert starting.loaded("whisper").ring == (0.5, "Taking longer than usual"), "the ring goes on to what is loaded"
    assert starting.wait(1).ring[1] == "Taking longer than usual"


def test_a_start_that_was_late_is_like_any_other_once_she_has_started(starting):
    starting.on("boot.late", names=["llm"]).face.start_again()
    shown = starting.on("boot.complete").face.shows()
    assert (shown["mode"], shown["status"], shown["late"], shown["sure"], shown["trouble"]) == ("rest", "", False, False, "")


def test_a_late_start_is_started_again_by_two_taps_on_the_control_under_the_words(starting):
    starting.on("boot.late", names=["llm"]).face.asks()
    starting.face.start_again()
    assert starting.face.shows()["sure"] and starting.face.asks() == [], "the first tap asks"
    starting.wait(RESTART_ASKED_FOR_S - 0.5).face.start_again()
    assert starting.face.asks() == [("restart.execute", {})], "the app hears that from its own start on (aura.py)"
    assert not starting.face.shows()["sure"]
    assert starting.on("restart.execute").shows == ("off", "", ""), "the board starts again: nothing comes after it"


def test_a_restart_that_was_tapped_once_is_asked_about_for_five_seconds_and_no_longer(starting):
    starting.on("boot.late", names=["llm"]).face.start_again()
    assert not starting.wait(RESTART_ASKED_FOR_S + 0.1).face.shows()["sure"]
    starting.face.start_again()
    assert starting.face.shows()["sure"] and starting.face.asks() == [], "a tap after that is a first tap again"


def test_there_is_no_restart_under_the_words_until_the_start_is_late_and_none_once_she_has_started(starting):
    starting.loaded("voice").face.start_again()
    assert not starting.face.shows()["sure"] and starting.face.asks() == []
    told = Told()
    told.face.start_again()
    assert not told.face.shows()["sure"] and told.face.asks() == []


def what_the_app_says(name):
    """One of the lines she says after a start without a model (aura/boot/without.py), read from its source."""
    import ast
    for node in ast.parse((REPO / "aura" / "boot" / "without.py").read_text()).body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == name:
            return ast.literal_eval(node.value)
    raise AssertionError(f"boot/without.py has no {name}")


@pytest.mark.parametrize("without, line, hers", [
    (["whisper"], "Cannot hear you", "CANNOT_HEAR"), (["llm"], "Cannot answer", "CANNOT_ANSWER"),
    (["whisper", "llm"], "Cannot hear you", "CANNOT_HEAR"), (["llm", "whisper"], "Cannot hear you", "CANNOT_HEAR")])
def test_a_start_without_a_model_is_said_on_the_face_in_the_words_she_said_it_in(starting, without, line, hers):
    shown = starting.on("boot.complete", without=without).face.shows()
    assert (shown["mode"], shown["trouble"]) == ("rest", line)
    said = what_the_app_says(hers)
    assert said.startswith(shown["troubleSays"]) and said[len(shown["troubleSays"]):].strip() == "Please restart me from my screen.", \
        "the page says what she said, and its row is the restart she asked for"


@pytest.mark.parametrize("said", [{}, {"without": []}, {"without": ()}, {"without": None}, {"without": ["voice"]}])
def test_a_start_with_both_models_has_nothing_of_it(starting, said):
    shown = starting.on("boot.complete", **said).face.shows()
    assert (shown["trouble"], shown["troubleSays"]) == ("", "")
    assert starting.opens("trouble").page == "", "and no page for it"


def test_every_model_the_boot_may_start_without_has_its_words_on_the_face():
    """The boot waits for these two and says which is missing (boot/orchestrator.py: `_services_up`)."""
    source = (REPO / "aura" / "boot" / "orchestrator.py").read_text()
    for name, line, says in WITHOUT:
        assert f'"{name}"' in source and line and says.endswith(".")
    assert [name for name, _, _ in WITHOUT] == ["whisper", "llm"], "without Whisper it is that she cannot hear, whatever else"


def test_the_line_under_the_clock_opens_a_page_that_starts_her_again_as_the_power_page_does(starting):
    starting.on("boot.complete", without=["whisper"]).face.asks()
    assert starting.opens("trouble").page == "trouble"
    starting.face.restart()
    assert starting.face.asks() == [("restart.begin", {})], "the ten seconds on the face, which a tap calls off"
    assert starting.on("shutdown.tick", secs_left=10, of=10, restart=True).page == "", "the page goes as the count begins"
    assert starting.on("shutdown.called_off").face.shows()["trouble"] == "Cannot hear you", "called off, she still cannot"
    starting.opens("trouble").face.back()
    assert starting.page == "", "back goes to the face"


def test_what_she_started_without_stays_on_the_face_through_a_conversation_and_a_sleep(starting):
    starting.on("boot.complete", without=["llm"])
    starting.question().on("llm.finished").wait(10)
    assert starting.on("sleep.begin").on("sleep.wake").face.shows()["trouble"] == "Cannot answer"
