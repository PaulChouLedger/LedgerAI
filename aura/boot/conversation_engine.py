"""
boot.conversation_engine -- What she says at the start, and what the lock says.

Every line is taken from a list here and made into sound by the voice when
it is said, so it is worded differently from one time to the next and is
never a recording. The model is not asked: it wrote lines that were not
what the moment called for. Each kind of line has a test it must pass
before it is said (`line`): one or two short sentences, no emoji, and the
thing that kind is for: a line that asks to hear the voice asks for that,
one that asks for the passcode asks for that. A line that fails is not said
and another is taken.

Two parts use it: the welcome when the face comes up (`write_greeting`),
and the lock (boot/lock.py), which learns her owner's voice and asks to be
opened.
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
WELCOME_FIRST_TIME: list[str] = [
    "Hello, {name}. I'm Aura.",
    "Hi, {name}. I'm Aura. Glad you're here.",
    "Hey, {name}. I'm Aura. Ask me anything.",
    "Hello, {name}. I'm glad you're here.",
    "Hi, {name}. Welcome. I'm Aura.",
]

WELCOME_GUEST: list[str] = [
    "Hello. I'm Aura.",
    "Hi. I'm Aura. What's on your mind?",
    "Hey. I'm Aura. I'm all ears.",
    "Hello. I'm here. What can I do for you?",
    "Hi. Good to see you.",
    "Hey. I'm listening. Go ahead.",
    "Hello. Ask me anything.",
    "Hi. Ready when you are.",
    "Hey. What would you like to know?",
    "Hello. What are we working on?",
    "Hi. Tell me what you need.",
    "Hey. Where should we start?",
    "Hello. I'm Aura. Go ahead.",
    "Hi. I'm here. What's on your mind?",
    "Hey. I'm ready. What are we working on?",
]

WELCOME_RETURNING: list[str] = [
    "Hello, {name}.",
    "Hi, {name}. Good to see you.",
    "Hey, {name}. What's on your mind?",
    "Hello, {name}. What can I do for you?",
    "Hi, {name}. I'm ready when you are.",
    "Hey, {name}. What would you like to know?",
    "Hello, {name}. Where should we start?",
    "Hi, {name}. I'm listening.",
    "Hey, {name}. Ask me anything.",
    "Hello, {name}. Good to see you.",
]

NO_NAME = ("", "User", "friend")        # what the app has when it has no name for the user


def plain_hello(text: str) -> bool:
    """A short hello. Anything else is not spoken."""
    words = text.replace("—", " ").replace("–", " ").split()
    if not words or len(words) > 10 or len(text) > 80:
        return False
    first = words[0].strip(".,!?:;\"'“”‘’").lower()
    if first not in ("hello", "hi", "hey"):
        return False
    return not any(ord(ch) > 0x2600 for ch in text)


def write_greeting(llm=None, name: str = "", is_first: bool = False) -> str:
    """One greeting from the list, spoken by the voice as it is.

    The model is not asked. A line that is not a short hello is not used.
    """
    named = bool(name) and name not in NO_NAME
    if is_first and named:
        pool = WELCOME_FIRST_TIME
    elif named:
        pool = WELCOME_RETURNING
    else:
        pool = WELCOME_GUEST
    line = random.choice(pool).format(name=name or "there")
    if plain_hello(line):
        return line
    return "Hello. I'm here."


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


def says_it_is_not_her(text: str) -> bool:
    return plain(text) and _has(text, "voice", "it's you")


def asks_for_a_sentence(text: str) -> bool:
    return plain(text) and _has(text, "sentence")


# Each kind of line: where it is taken from, the test it must pass, and the
# one said when none of the list passes (which the tests do not let happen).
LINES: dict[str, tuple[list[str], Callable[[str], bool], str]] = {
    "voice_first":  (VOICE_FIRST, asks_for_the_voice, "Now I'll learn your voice. Tell me about your day."),
    "voice_next":   (VOICE_NEXT, asks_for_more, "Thank you. Now tell me a little more."),
    "enrolled":     (ENROLLED, says_the_voice_is_learned, "Thank you. I know your voice now."),
    "not_enough":   (NOT_ENOUGH, says_the_voice_is_learned, "I need more of your voice. Try again in a moment."),
    "unlock_ask":   (UNLOCK_ASKS, asks_to_unlock, "Say a sentence so I know it's you."),
    "unlock_code":  (UNLOCK_CODE, asks_for_the_passcode, "Enter your passcode on the screen."),
    "woken_ask":    (WOKEN_ASKS, asks_to_unlock, "Say a sentence so I know it's you."),
    "woken_code":   (WOKEN_CODE, asks_for_the_passcode, "Enter your passcode on the screen."),
    "not_known":    (NOT_KNOWN, says_it_is_not_her, "I don't know that voice."),
    "too_short":    (TOO_SHORT, asks_for_a_sentence, "Say a whole sentence, please."),
}


def line(kind: str, not_these: Iterable[str] = ()) -> str:
    """A line of that kind, taken at random from those that pass its test
    and have not been said yet (`not_these`)."""
    pool, passes, otherwise = LINES[kind]
    said = set(not_these)
    good = [text for text in pool if passes(text)]
    fresh = [text for text in good if text not in said]
    if fresh or good:
        return random.choice(fresh or good)
    return otherwise
