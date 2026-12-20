"""
boot.conversation_engine -- What she says at the start, and what the lock says.

Every line is taken from a list here and made into sound by the voice, so
it is worded differently from one time to the next and none is a recording
that came with the device. The model is not asked: it wrote lines that were
not what the moment called for. Each kind of line has a test it must pass
before it is said (`line`): one or two short sentences, no emoji, and the
thing that kind is for: a line that asks to hear the voice asks for that,
one that asks for the passcode asks for that. A line that fails is not said
and another is taken.

Three parts use it: the boot for her first line, while she is starting
(`line("starting")`), and for the welcome when the face comes up
(`write_greeting`), and the lock (boot/lock.py), which learns her owner's
voice, asks to be opened, and greets by name when it has been
(`write_greeting` again).
"""

from __future__ import annotations

import random
import re
from typing import Callable, Iterable


# ─────────────────────────────────────────────────────────────────────────
# The welcome (when the face comes up)
# ─────────────────────────────────────────────────────────────────────────
# A hello, said a different way each start. Every line begins with Hello,
# Hi or Hey and stays under ten words. Gone: "What's percolating?",
# "Throw something at me.", "Don't be shy.", "I missed you."
#
# Every line ends by giving the user the turn: with a question to him, or
# by saying that she is listening (hands_the_turn_over). The user at the
# Orin NX, 14 December: she "said hello rafael but nothing after that
# despite ring pulsating". The line had been "Hello, {name}." and no more;
# she listened for his reply as she does after every greeting, he waited
# for her to go on, and the five seconds ran out. Asked, he chose: "Her
# greeting should make clear it's my turn, in a line that fits an advisor
# rather than an assistant."
#
# So none of them offers help or asks what he needs (LIKE_AN_ASSISTANT),
# which the model's instructions forbid her too (llm/engine.py). Gone with
# that: "What can I do for you?", "Tell me what you need.", "Ask me
# anything.", "What would you like to know?", "Ready when you are."
WELCOME_FIRST_TIME: list[str] = [
    "Hello, {name}. I'm Aura. What's on your mind?",
    "Hi, {name}. I'm Aura. Go ahead, I'm listening.",
    "Hey, {name}. I'm Aura. Where should we start?",
    "Hello, {name}. I'm Aura, and I'm listening.",
    "Hi, {name}. Welcome. What's on your mind?",
]

WELCOME_GUEST: list[str] = [
    "Hello. I'm Aura. What's on your mind?",
    "Hi. I'm Aura. I'm listening.",
    "Hey. I'm Aura. Go ahead.",
    "Hello. I'm listening. Go ahead.",
    "Hi. Good to see you. Go ahead.",
    "Hey. I'm listening.",
    "Hello. What's on your mind?",
    "Hi. Where should we start?",
    "Hey. What are we working on?",
    "Hello. What are you thinking about?",
    "Hi. What do you want to talk through?",
    "Hey. Go ahead, I'm listening.",
    "Hello. I'm Aura. Where should we start?",
    "Hi. I'm here, and I'm listening.",
    "Hey. What shall we look at?",
]

WELCOME_RETURNING: list[str] = [
    "Hello, {name}. What's on your mind?",
    "Hi, {name}. I'm listening.",
    "Hey, {name}. Go ahead, I'm listening.",
    "Hello, {name}. Where should we start?",
    "Hi, {name}. What are we working on?",
    "Hey, {name}. What are you thinking about?",
    "Hello, {name}. Good to see you. Go ahead.",
    "Hi, {name}. What do you want to talk through?",
    "Hey, {name}. What shall we look at?",
    "Hello, {name}. I'm listening. Go ahead.",
]

# Said when no line of a list passes its test, which the tests do not let
# happen: to a user she has a name for, and to one she has none for.
WELCOME_ANYWAY_BY_NAME = "Hello, {name}. I'm listening."
WELCOME_ANYWAY = "Hello. I'm listening."

# What an assistant says and she does not.
LIKE_AN_ASSISTANT = ("assist", "help", "can i do", "you need", "anything", "would you like", "ready when", "at your service")

NO_NAME = ("", "User", "friend")        # what the app has when it has no name for the user

# A line with a name in it is held to its test with this name in the name's
# place: the test is of the line's own words, and the user's name is said
# as he typed it, however many words it has.
A_NAME = "Sam"
NAME_CHARS = 60                         # the longest name that can be typed (boot/lock.py, device/upload.py)


def plain_hello(text: str) -> bool:
    """A short hello. Anything else is not spoken."""
    words = text.replace("—", " ").replace("–", " ").split()
    if not words or len(words) > 10 or len(text) > 80:
        return False
    first = words[0].strip(".,!?:;\"'“”‘’").lower()
    if first not in ("hello", "hi", "hey"):
        return False
    return not any(ord(ch) > 0x2600 for ch in text)


def hands_the_turn_over(text: str) -> bool:
    """Its last sentence is a question to the user, or says that she is
    listening: what tells him that it is his turn now."""
    sentences = [part.strip() for part in re.split(r"(?<=[.!?])\s+", text.strip()) if part.strip()]
    if not sentences:
        return False
    last = sentences[-1].lower()
    return last.endswith("?") or "listening" in last or "go ahead" in last


def like_an_assistant(text: str) -> bool:
    return any(words in text.lower() for words in LIKE_AN_ASSISTANT)


def a_welcome(text: str) -> bool:
    """What every greeting must be: a short hello that gives the user the
    turn, in words an advisor would use."""
    return plain_hello(text) and hands_the_turn_over(text) and not like_an_assistant(text)


def name_to_say(name) -> str:
    """The user's name as she says it: as he typed it, on one line. "" when
    the app has none, or what it has cannot be said as a name (no letter in
    it, or longer than any name that can be typed)."""
    name = " ".join(str(name or "").split())
    if name in NO_NAME or len(name) > NAME_CHARS or not any(letter.isalpha() for letter in name):
        return ""
    return name


_greeted: list[str] = []                # the last greetings given, so the next is another
GREETED_KEPT = 3


def write_greeting(llm=None, name: str = "", is_first: bool = False) -> str:
    """One greeting from the list, spoken by the voice as it is: the
    welcome when the face comes up, and what she says when she has been
    opened after sleep.

    **With a name, the greeting has it**, whatever the name: every line of
    the lists for a user she knows has the name in it, and so has the one
    said when none of them passes. The model is not asked. A line that is
    not a short hello, or does not end by giving the user the turn, is not
    used, and neither is one of the last GREETED_KEPT given.
    """
    name = name_to_say(name)
    if name:
        pool, otherwise = (WELCOME_FIRST_TIME if is_first else WELCOME_RETURNING), WELCOME_ANYWAY_BY_NAME
        pool = [text for text in pool if "{name}" in text]
    else:
        pool, otherwise = WELCOME_GUEST, WELCOME_ANYWAY
    good = [text for text in pool if a_welcome(text.format(name=A_NAME))]
    fresh = [text for text in good if text not in _greeted]
    taken = random.choice(fresh or good) if good else otherwise
    _greeted.append(taken)
    del _greeted[:-GREETED_KEPT]
    return taken.format(name=name)


# ─────────────────────────────────────────────────────────────────────────
# Her first line, while she is starting
# ─────────────────────────────────────────────────────────────────────────
# Said as the boot's screen appears, to whoever is in the room: who she is,
# and that she needs a moment. Until 14 December it was one sentence, the
# same at every start ("Hey, as you know, I'm Aura. Just give me a minute
# or two to set things up and then we can get to work."); the user that
# day: "initial greeting should be varied as well made with pocketTTS".
# Nobody is heard while she starts (the microphone is not open), so none
# of them asks anything or says that she listens, and none has the user's
# name: she is not opened yet. A start takes a quarter of a minute on the
# Orin NX, which is "a moment" and not "a minute or two".
STARTING: list[str] = [
    "Hey, I'm Aura. Give me a moment to set things up, and then we can get to work.",
    "Hello, I'm Aura. I'm starting up, and I'll be with you in a moment.",
    "Hi, I'm Aura. I need a moment to get ready, and then we can talk.",
    "Hey, it's Aura. I'm waking up, so give me a moment.",
    "Hello, Aura here. I'm setting things up, and I'll be ready in a moment.",
    "Hi, it's Aura. Give me a moment to get everything ready.",
    "Hey, I'm Aura. I'm getting set up, so give me a moment before we start.",
    "Hello, I'm Aura. Just a moment while I get things ready.",
    "Hi, Aura here. Give me a moment, and then we can get to work.",
    "Hey, it's Aura. Give me a moment while I start up.",
]


# ─────────────────────────────────────────────────────────────────────────
# The lock's lines
# ─────────────────────────────────────────────────────────────────────────

# The first of the recordings her voice is learned from: she says what it
# is for, and gives the person something to talk about.
VOICE_FIRST: list[str] = [
    "Now I'll learn your voice. Tell me about your day so far, in a few sentences.",
    "I'll learn your voice now. Tell me what you see around you, in a few sentences.",
    "Now let me learn your voice. Tell me about the place you live, in a few sentences.",
    "I need to hear your voice for a while. Tell me what you did yesterday, in a few sentences.",
    "Now I'll learn your voice. Tell me how you got here today, in a few sentences.",
    "I'll learn your voice now. Tell me about your morning, in a few sentences.",
]

# The recordings after it.
VOICE_NEXT: list[str] = [
    "Good. Now tell me about a meal you like, in a few sentences.",
    "Thank you. Now describe the room you are in.",
    "Good. Now tell me how you like to spend a free day.",
    "Thank you. Now tell me about a place you would like to visit.",
    "Good. Now tell me about a film or a book you enjoyed.",
    "Thank you. Now tell me what the weather has been like lately.",
    "Good. Now describe the way from your door to the nearest shop.",
    "Thank you. Now tell me about something you are looking forward to.",
    "Good. Now tell me what you would do with a week off.",
    "Thank you. Now describe someone you know well.",
]

# Her voice has been learned.
ENROLLED: list[str] = [
    "Thank you. From now on your voice unlocks me.",
    "Got it. I'll know your voice when I start.",
    "That's all. Your voice is my key now.",
    "Thank you. I know your voice now.",
]

# She knows a voice and is to learn another in its place (the Security page):
# the passcode is typed first, and the voice she knows is not asked for
# (boot/lock.py). The user at the Orin NX, 15 December: she should say that
# she has to be unlocked without the voice before she learns a new one.
CODE_FOR_VOICE: list[str] = [
    "Before I learn a new voice, enter your passcode on the screen.",
    "I need your passcode before I learn a new voice. Enter it on the screen.",
    "To change the voice I know, enter your passcode on the screen first.",
    "Your passcode comes first, on the screen. Then I'll learn the new voice.",
]

# The recordings held too little speech to learn a voice from, however often she asked.
NOT_ENOUGH: list[str] = [
    "I did not hear enough to learn your voice. Try again when it is quiet.",
    "That was too little to learn your voice from. Try again a little closer.",
    "I need more of your voice than that. Try again in a moment.",
]

# She starts locked, and her owner's voice opens her: she asks to hear it.
UNLOCK_ASKS: list[str] = [
    "Say a few words so I can hear that it's you.",
    "Let me hear your voice. Say a sentence or two.",
    "I'm locked. Say a sentence so I know it's you.",
    "Before I start, let me hear your voice. Say a sentence or two.",
    "Tell me something, so I can hear that it's you.",
    "I need to hear your voice. Say a sentence or two.",
    "Speak to me for a moment, so I know it's you.",
    "Say a sentence or two, so I can check your voice.",
]

# She starts locked, and the passcode alone opens her.
UNLOCK_CODE: list[str] = [
    "I'm locked. Enter your passcode on the screen.",
    "Enter your passcode on the screen to unlock me.",
    "I need your passcode before I start. Enter it on the screen.",
    "I'm locked. Type your passcode on the screen, please.",
]

# Locked, and somebody is there after she slept (the wake phrase, a finger on
# the screen): she says what opens her, in fewer words than at the start. It
# is said to somebody who has just spoken to her or touched her and waits.
WOKEN_ASKS: list[str] = [
    "I'm locked. Say a sentence, so I hear it's you.",
    "Say a sentence, so I know it's you.",
    "Let me hear your voice. Say a sentence.",
    "Speak to me, so I know it's you.",
    "Say something, so I can hear that it's you.",
]

# Locked, and a finger on the screen brought the page up, on a device that
# her owner's voice and the passcode both open: she says that she is locked,
# and both. It is the first thing somebody who touched her hears (the user at
# the Orin NX, 17 December: "a greeting or something to indicate decice is
# locked waiting for voice or passcode"). The keypad is under the finger, so
# the line does not say where the passcode is typed.
WOKEN_EITHER: list[str] = [
    "I'm locked. Say a sentence so I hear it's you, or enter your passcode.",
    "I'm locked. Speak so I know it's you, or type your passcode.",
    "I'm locked. Say something in your voice, or enter your passcode.",
    "I'm locked. Tell me something so I hear it's you, or use your passcode.",
]

WOKEN_CODE: list[str] = [
    "I'm locked. Your passcode opens me, on the screen.",
    "Type your passcode on the screen.",
    "Your passcode, please, on the screen.",
]

# A voice that is not the one she learned.
NOT_KNOWN: list[str] = [
    "I did not recognize your voice. Say another sentence, a little closer.",
    "That is not the voice I know. I'm staying locked.",
    "I could not tell that it's you. Try again, a little closer.",
    "I don't know that voice. I'm staying locked.",
]

# The third voice that is not hers, on a device with a passcode: from here
# only the passcode opens her, and she listens for no voice (boot/lock.py).
PASSCODE_ONLY: list[str] = [
    "I don't know that voice. Only your passcode opens me now, on the screen.",
    "That is not the voice I know. From here your passcode opens me, on the screen.",
    "I could not tell that it's you. Enter your passcode on the screen.",
    "I'm staying locked to voices. Your passcode opens me, on the screen.",
]

# Too little was said to tell whose voice it is.
TOO_SHORT: list[str] = [
    "That was too short to tell. Say a whole sentence.",
    "I need a little more. Say a sentence or two.",
    "Too short for me. Say a whole sentence, please.",
]


def plain(text: str, words_at_most: int = 20) -> bool:
    """One or two short sentences in ordinary letters: what every line of
    the lock must be, whatever it is for."""
    if not text or text != text.strip() or "\n" in text or len(text) > 120:
        return False
    if len(text.split()) > words_at_most:
        return False
    if not 1 <= len(re.findall(r"[.?!](?=\s|$)", text)) <= 2 or text[-1] not in ".?!":
        return False
    if any(ord(ch) > 0x2600 for ch in text):            # emoji and other pictures
        return False
    return not re.search(r"[\[\]{}<>*_#:;\"“”|\\/=]|\d", text)


def _has(text: str, *words: str) -> bool:
    return any(word in text.lower() for word in words)


def asks_for_the_voice(text: str) -> bool:
    return plain(text) and _has(text, "your voice") and _has(text, "tell me", "describe")


def asks_for_more(text: str) -> bool:
    return plain(text) and _has(text, "tell me", "describe")


def says_the_voice_is_learned(text: str) -> bool:
    return plain(text) and _has(text, "your voice")


def asks_to_unlock(text: str) -> bool:
    return plain(text) and _has(text, "your voice", "it's you") and _has(text, "say", "tell me", "speak")


def asks_for_the_passcode(text: str) -> bool:
    return plain(text) and _has(text, "passcode") and _has(text, "screen")


def says_she_is_locked_and_asks_for_either(text: str) -> bool:
    """That she is locked, and both things that open her: a sentence in her
    owner's voice, or the passcode."""
    return asks_to_unlock(text) and _has(text, "locked") and _has(text, "or") and _has(text, "passcode")


def asks_for_the_passcode_before_a_voice(text: str) -> bool:
    """The passcode, typed, and that it comes before the voice she is to
    learn. Nothing in it says that she is locked, which she is not, or asks
    anybody to speak yet."""
    return (asks_for_the_passcode(text) and _has(text, "voice") and _has(text, "before", "first")
            and not _has(text, "locked", "say ", "sentence", "don't know", "not the voice"))


def says_it_is_not_her(text: str) -> bool:
    return plain(text) and _has(text, "voice", "it's you")


def says_only_the_passcode(text: str) -> bool:
    """Why, and what now: it was not her voice, and the passcode is typed on
    the screen. Nothing in it asks for another try."""
    return (asks_for_the_passcode(text) and _has(text, "voice", "it's you")
            and not _has(text, "say ", "try again", "sentence", "closer"))


def asks_for_a_sentence(text: str) -> bool:
    return plain(text) and _has(text, "sentence")


def says_she_is_starting(text: str) -> bool:
    """A hello that says who she is and that she needs a moment, and asks
    nothing of anybody: nobody is heard while she starts."""
    first = text.split()[0].strip(".,!").lower() if text.split() else ""
    return (plain(text) and first in ("hello", "hi", "hey") and _has(text, "aura") and _has(text, "moment")
            and "?" not in text and not hands_the_turn_over(text) and not like_an_assistant(text))


# Each kind of line: where it is taken from, the test it must pass, and the
# one said when none of the list passes (which the tests do not let happen).
LINES: dict[str, tuple[list[str], Callable[[str], bool], str]] = {
    "voice_first":  (VOICE_FIRST, asks_for_the_voice, "Now I'll learn your voice. Tell me about your day."),
    "voice_next":   (VOICE_NEXT, asks_for_more, "Thank you. Now tell me a little more."),
    "enrolled":     (ENROLLED, says_the_voice_is_learned, "Thank you. I know your voice now."),
    "not_enough":   (NOT_ENOUGH, says_the_voice_is_learned, "I need more of your voice. Try again in a moment."),
    "code_for_voice": (CODE_FOR_VOICE, asks_for_the_passcode_before_a_voice,
                       "Enter your passcode on the screen before I learn a new voice."),
    "unlock_ask":   (UNLOCK_ASKS, asks_to_unlock, "Say a sentence so I know it's you."),
    "unlock_code":  (UNLOCK_CODE, asks_for_the_passcode, "Enter your passcode on the screen."),
    "woken_ask":    (WOKEN_ASKS, asks_to_unlock, "Say a sentence so I know it's you."),
    "woken_either": (WOKEN_EITHER, says_she_is_locked_and_asks_for_either,
                     "I'm locked. Say a sentence so I know it's you, or enter your passcode."),
    "woken_code":   (WOKEN_CODE, asks_for_the_passcode, "Enter your passcode on the screen."),
    "not_known":    (NOT_KNOWN, says_it_is_not_her, "I don't know that voice."),
    "passcode_only": (PASSCODE_ONLY, says_only_the_passcode, "I don't know that voice. Enter your passcode on the screen."),
    "too_short":    (TOO_SHORT, asks_for_a_sentence, "Say a whole sentence, please."),
    "starting":     (STARTING, says_she_is_starting, "Hello, I'm Aura. Give me a moment."),
}


def lines(kind: str) -> list[str]:
    """Every line of that kind that passes its test: what she may say."""
    pool, passes, _otherwise = LINES[kind]
    return [text for text in pool if passes(text)]


def line(kind: str, not_these: Iterable[str] = ()) -> str:
    """A line of that kind, taken at random from those that pass its test
    and have not been said yet (`not_these`)."""
    otherwise = LINES[kind][2]
    said = set(not_these)
    good = lines(kind)
    fresh = [text for text in good if text not in said]
    if fresh or good:
        return random.choice(fresh or good)
    return otherwise


# ─────────────────────────────────────────────────────────────────────────
# The summary report (llm/digest.py): her greeting when one is waiting
# ─────────────────────────────────────────────────────────────────────────
# The user, 20 December: "Summary line should behave the same way all
# spoken lines do. ... If no new summary is available, regular starting
# greet line. If summary is available, then a line stating so". So a line
# of these lists is said in place of the greeting of that moment (the
# welcome after a start, the lock's greeting, "I'm here. Go ahead." after
# sleep), once: the store says whether one is due (boot/summary.py), and the
# conversation marks it when it has been said to its end. When the
# documents have changed since the last summary she asks whether a new one
# is wanted (his word of 19 December), at a greeting of its own.
#
# Nothing of his documents is in any of them: the lines are fixed, and the
# only thing put in is the name. "The upload page, under Reports" is where
# the page has it (its tabs are "Files" and "Reports").

# Woken from sleep.
SUMMARY_READY: list[str] = [
    "I'm here. Your summary report is ready, under Reports on the upload page. Go ahead.",
    "Your new summary report is ready to read on the upload page, under Reports. Go ahead.",
    "I'm here. A new summary report is ready for you on the upload page, under Reports. Go ahead.",
    "Your summary report is done. You'll find it on the upload page, under Reports. I'm listening.",
]

# The welcome after a start, and the lock's greeting: a hello, with his name
# when the app has one (", {name}" is left out when it has none).
SUMMARY_READY_HELLO: list[str] = [
    "Hello, {name}. Your summary report is ready on the upload page, under Reports. Go ahead.",
    "Hi, {name}. A new summary report is waiting on the upload page, under Reports. I'm listening.",
    "Hey, {name}. Your summary report is ready to read on the upload page, under Reports. Go ahead.",
    "Hello, {name}. Your new summary report is ready, under Reports on the upload page. I'm listening.",
]

SUMMARY_ASKS: list[str] = [
    "I'm here. Your documents have changed since my last summary report. Should I write a new one?",
    "Your documents have changed since your last summary report. Shall I write a new one?",
    "I'm here. Some of your documents are new since my last summary report. Do you want a new one?",
    "Some of your documents have changed since my last summary report. Should I write a new one?",
]

SUMMARY_ASKS_HELLO: list[str] = [
    "Hello, {name}. Your documents have changed since my last summary report. Shall I write a new one?",
    "Hi, {name}. Some of your documents have changed since my last summary report. Shall I write a new one?",
    "Hey, {name}. Some of your documents are new since my last summary report. Should I write a new one?",
    "Hello, {name}. Your documents have changed since your last summary report. Do you want a new one?",
]

# His answer: yes, and it is begun at once, as the page's "Write a new one";
# the writing gives way while she is in use (llm/digest_writer.py).
SUMMARY_WILL_WRITE: list[str] = [
    "Okay. I'll write it while you're not using me.",
    "Good. I'll write a new one when you're not using me.",
    "Okay. It will be under Reports when it's done.",
    "All right. I'll write it when you're not using me.",
]

SUMMARY_NOT_NOW: list[str] = [
    "Okay.",
    "All right. I won't.",
    "Okay, not now.",
    "Fine. I'll leave it for now.",
]


def spoken(text: str, words_at_most: int = 25, sentences_at_most: int = 3) -> bool:
    """As `plain`, for a line of up to three sentences: ordinary letters, no
    figure, nothing a document could have put in."""
    if not text or text != text.strip() or "\n" in text or len(text) > 140:
        return False
    if len(text.split()) > words_at_most or text[-1] not in ".?!":
        return False
    if not 1 <= len(re.findall(r"[.?!](?=\s|$)", text)) <= sentences_at_most:
        return False
    if any(ord(ch) > 0x2600 for ch in text):
        return False
    return not re.search(r"[\[\]{}<>*_#:;\"“”|\\/=]|\d", text)


def _last_sentence(text: str) -> str:
    parts = [part.strip() for part in re.split(r"(?<=[.!?])\s+", text.strip()) if part.strip()]
    return parts[-1] if parts else ""


def says_a_summary_is_ready(text: str) -> bool:
    """That a summary report is ready, where he reads it, and that it is his turn."""
    return (spoken(text) and _has(text, "summary report") and _has(text, "ready", "done", "waiting")
            and _has(text, "upload page") and "Reports" in text
            and hands_the_turn_over(text) and not like_an_assistant(text))


def asks_for_a_new_summary(text: str) -> bool:
    """That the documents have changed since the last summary report, and a question whether a new one is wanted."""
    return (spoken(text) and _has(text, "documents") and _has(text, "changed", "new since")
            and _has(text, "summary report") and _last_sentence(text).endswith("?")
            and not like_an_assistant(text))


def _a_hello(passes: Callable[[str], bool]) -> Callable[[str], bool]:
    """A line that begins with a hello, and passes `passes` with a name in it and without one."""
    def test(text: str) -> bool:
        first = text.split()[0].strip(".,!").lower() if text.split() else ""
        return (first in ("hello", "hi", "hey") and ", {name}." in text
                and passes(text.format(name=A_NAME)) and passes(text.replace(", {name}", "")))
    return test


def says_it_will_be_written(text: str) -> bool:
    return spoken(text, 12, 2) and _has(text, "write", "reports") and "?" not in text


def says_not_now(text: str) -> bool:
    return spoken(text, 8, 2) and "?" not in text and not _has(text, "write", "summary")


SUMMARY_LINES: dict[str, tuple[list[str], Callable[[str], bool], str]] = {
    "summary_ready": (SUMMARY_READY, says_a_summary_is_ready,
                      "Your summary report is ready on the upload page, under Reports. Go ahead."),
    "summary_ready_hello": (SUMMARY_READY_HELLO, _a_hello(says_a_summary_is_ready),
                            "Hello, {name}. Your summary report is ready on the upload page, under Reports. Go ahead."),
    "summary_asks": (SUMMARY_ASKS, asks_for_a_new_summary,
                     "Your documents have changed since my last summary report. Shall I write a new one?"),
    "summary_asks_hello": (SUMMARY_ASKS_HELLO, _a_hello(asks_for_a_new_summary),
                           "Hello, {name}. Your documents have changed since my last summary report. "
                           "Shall I write a new one?"),
    "summary_will_write": (SUMMARY_WILL_WRITE, says_it_will_be_written, "Okay. I'll write it when you're not using me."),
    "summary_not_now": (SUMMARY_NOT_NOW, says_not_now, "Okay."),
}

_summary_said: list[str] = []           # the last of these said, so the next is another
SUMMARY_SAID_KEPT = 2


def summary_line(kind: str, name: str = "") -> str:
    """A line of that kind that passes its test and is not one of the last
    said, with the name put in (or left out, with none)."""
    pool, passes, otherwise = SUMMARY_LINES[kind]
    good = [text for text in pool if passes(text)]
    fresh = [text for text in good if text not in _summary_said]
    taken = random.choice(fresh or good) if good else otherwise
    _summary_said.append(taken)
    del _summary_said[:-SUMMARY_SAID_KEPT]
    name = name_to_say(name)
    return taken.format(name=name) if name else taken.replace(", {name}", "")


# His answer to the question, said in a few words; anything longer is a
# question to be answered ("Yes, and what does the lease say?"). "Okay" alone
# is a yes, and with a no ("Okay, not now.") it is the no.
_YES = ("yes please", "please do", "of course", "go ahead", "do it", "write it", "write one", "write a new one",
        "sounds good", "why not", "yes", "yeah", "yep", "yup", "sure")
_WEAK_YES = ("all right", "alright", "okay", "ok")
_NO = ("not right now", "not now", "not yet", "not tonight", "not really", "no need", "maybe later", "leave it",
       "don't", "do not", "later", "nope", "nah", "no")
_ANY_WAY = ("thank you", "thanks", "please", "hey aura", "aura")


def summary_answer(text: str) -> str:
    """"yes", "no", or "" when what was said is not a short yes or no."""
    said = " " + " ".join(re.sub(r"[^a-z' ]+", " ", str(text or "").lower().replace("\u2019", "'")).split()) + " "
    if not said.strip() or len(said.split()) > 6:
        return ""
    found = set()
    for kind, phrases in (("yes", _YES), ("weak", _WEAK_YES), ("no", _NO), ("", _ANY_WAY)):
        for phrase in phrases:
            if f" {phrase} " in said:
                found.add(kind)
                while f" {phrase} " in said:
                    said = said.replace(f" {phrase} ", " ")
    if said.strip():
        return ""
    if "no" in found:
        return "" if "yes" in found else "no"
    return "yes" if found & {"yes", "weak"} else ""
