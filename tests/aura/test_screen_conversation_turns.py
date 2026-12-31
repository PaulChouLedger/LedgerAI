"""The whole conversation, as the face lists it (aura/screen/face.py, `turns`).

The user at the puck, 30 December: "conversation bubbles get cut off and not entire conversation is displayed".
Until then the face had the last exchange, and of her answer the sentence she was saying; asked, he chose a list
that keeps every turn of the conversation, newest at the bottom, which a finger scrolls back through, cleared
when the conversation is over. Face.qml draws the list; tests/ui/ draws it and drags it. Every word is made up.
"""
from test_screen_face import PHRASE, Told, face_module

STAYS_AFTER_AN_ANSWER_S = face_module.STAYS_AFTER_AN_ANSWER_S


def turns(told):
    return [(one["who"], one["says"]) for one in told.face.shows()["turns"]]


def test_her_answer_is_kept_whole_sentence_after_sentence():
    told = Told()
    told.question("Who is the plumber?")
    assert turns(told) == [("user", "Who is the plumber?"), ("aura", "")], "dots until her first sentence"
    told.says("The plumber is Dev Okafor.", "He came on the third of March.", "His number is on the invoice.")
    assert turns(told) == [("user", "Who is the plumber?"),
                           ("aura", "The plumber is Dev Okafor. He came on the third of March. His number is on the invoice.")]
    assert told.face.shows()["answer"] == "His number is on the invoice.", "the sentence she says, as before"


def test_every_turn_of_the_conversation_stays_above_the_next():
    told = Told()
    told.question("Who is the plumber?").says("The plumber is Dev Okafor.").on("llm.finished").on("tts.finished")
    told.question("What is his number?")
    assert turns(told) == [("user", "Who is the plumber?"), ("aura", "The plumber is Dev Okafor."),
                           ("user", "What is his number?"), ("aura", "")]
    told.says("It is 555 0142.").on("llm.finished").on("tts.finished")
    assert turns(told)[-1] == ("aura", "It is 555 0142.") and len(turns(told)) == 4


def test_a_reply_that_is_being_heard_shows_its_dots_under_what_was_said():
    told = Told()
    told.question("Who is the plumber?").says("The plumber is Dev Okafor.").on("llm.finished").on("tts.finished")
    told.listener("listening")
    assert turns(told) == [("user", "Who is the plumber?"), ("aura", "The plumber is Dev Okafor."), ("user", "")]
    told.listener("waiting")
    assert told.face.shows()["mode"] == "after" and turns(told) == [("user", "Who is the plumber?"), ("aura", "The plumber is Dev Okafor.")], \
        "nothing came of it: the conversation stays for a while"


def test_the_conversation_is_cleared_when_it_is_over():
    told = Told()
    told.question("Who is the plumber?").says("The plumber is Dev Okafor.").on("llm.finished").on("tts.finished")
    told.question("What is his number?").says("It is 555 0142.").on("llm.finished").on("tts.finished")
    told.wait(STAYS_AFTER_AN_ANSWER_S + 1)
    assert told.face.shows()["mode"] == "rest" and turns(told) == []


def test_a_finger_reading_the_conversation_keeps_it_on_the_face():
    """A long answer is read on with a finger (the user, 31 December), which takes longer than the seconds after it."""
    told = Told()
    told.question("Who is the plumber?").says("The plumber is Dev Okafor.").on("llm.finished").on("tts.finished")
    for _ in range(3):
        told.wait(STAYS_AFTER_AN_ANSWER_S - 1)
        told.face.touched()
    told.wait(STAYS_AFTER_AN_ANSWER_S - 1)
    assert told.face.shows()["mode"] == "after" and len(turns(told)) == 2
    told.wait(2)
    assert told.face.shows()["mode"] == "rest" and turns(told) == [], "left alone, it goes as before"


def test_the_conversation_is_cleared_when_she_goes_to_sleep():
    told = Told()
    told.question("Who is the plumber?").says("The plumber is Dev Okafor.").on("llm.finished").on("tts.finished")
    told.on("sleep.begin")
    assert told.face.shows()["mode"] == "asleep" and turns(told) == []
    told.on("sleep.wake")
    assert turns(told) == [], "woken, she begins a new conversation"


def test_a_line_that_is_not_an_answer_begins_anew():
    told = Told()
    told.question("Who is the plumber?").says("The plumber is Dev Okafor.").on("llm.finished").on("tts.finished")
    told.on("tts.started").on("tts.finished")       # her greeting, the reply to a command: said, not shown
    assert turns(told) == []


def test_the_phrase_that_fills_the_wait_is_not_kept_in_her_answer():
    told = Told()
    told.question().on("llm.filler", text=PHRASE).says(PHRASE)
    assert turns(told)[-1] == ("aura", PHRASE), "shown while it is said"
    told.on("tts.finished")
    assert turns(told)[-1] == ("aura", ""), "then the dots, as before"
    told.says("The plumber is Dev Okafor.")
    assert turns(told)[-1] == ("aura", "The plumber is Dev Okafor.")


def test_a_question_cut_off_by_the_wake_phrase_before_an_answer_is_not_kept():
    told = Told()
    told.question("Who is the plumber?").says("The plumber is Dev Okafor.").on("llm.finished").on("tts.finished")
    told.question("What is his number?")
    told.wake_phrase()
    assert turns(told) == [("user", "Who is the plumber?"), ("aura", "The plumber is Dev Okafor."), ("user", "")]
