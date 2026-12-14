"""
boot.conversation_engine -- What she says at the start, and what she makes
of a name.

Every line is taken from a list here and made into sound by the voice when
it is said, so it is worded differently from one start to the next and is
never a recording. The model is not asked: it wrote lines that were not
what the moment called for. Each kind of line has a test it must pass
before it is said (`line`): one or two short sentences, no emoji, and the
thing that kind is for: a line that asks for the name asks for the name,
one that asks to hear the voice asks for that. A line that fails is not
said and another is taken.

Two parts use it: the welcome when the face comes up (`write_greeting`),
and the voice lock (boot/voice_lock.py), which learns one person's voice
on a new device and asks to hear it at every start after.
"""

from __future__ import annotations

import random
import re
from typing import Callable, Iterable, Optional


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
# The voice lock's lines
# ─────────────────────────────────────────────────────────────────────────

# A new device, before it has a voice: she asks who it is.
NAME_ASKS: list[str] = [
    "I don't know your voice yet. What is your name?",
    "Before we start, what is your name?",
    "We have not met. What is your name?",
    "Let's set up your voice. First, what is your name?",
    "I'd like to know who you are. What is your name?",
    "To begin, what should I call you?",
    "I'm new here. What is your name?",
    "First things first. What should I call you?",
]

# The name as Whisper wrote it, said back.
NAME_CHECKS: list[str] = [
    "{name}. Did I hear that right?",
    "I heard {name}. Is that right?",
    "Your name is {name}. Is that right?",
    "{name}. Is that your name?",
    "So I should call you {name}. Is that right?",
]

# What she heard was not a name, or she was told it was wrong.
NAME_AGAIN: list[str] = [
    "Sorry. Say just your name once more.",
    "I did not catch it. What is your name?",
    "Once more, please. Just your name.",
    "Sorry, I missed that. What is your name?",
]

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

ENROLLED_NAMED: list[str] = [
    "Thank you, {name}. From now on your voice unlocks me.",
    "Got it, {name}. I'll know your voice when I start.",
    "That's all, {name}. Your voice is my key now.",
    "Thank you, {name}. I know your voice now.",
]

# The recordings held too little speech to learn a voice from.
NOT_ENOUGH: list[str] = [
    "I did not hear enough to learn your voice. Let's start again.",
    "That was too little to learn your voice from. Let's try again.",
    "I need more of your voice than that. Let's start again.",
]

# A start with a voice learned: she is locked, and asks to hear it.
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


def asks_the_name(text: str) -> bool:
    return plain(text) and text.endswith("?") and _has(text, "your name", "call you")


def checks_the_name(text: str) -> bool:
    return plain(text) and text.endswith("?") and _has(text, "right", "your name")


def asks_the_name_again(text: str) -> bool:
    return plain(text) and _has(text, "your name")


def asks_for_the_voice(text: str) -> bool:
    return plain(text) and _has(text, "your voice") and _has(text, "tell me", "describe")


def asks_for_more(text: str) -> bool:
    return plain(text) and _has(text, "tell me", "describe")


def says_the_voice_is_learned(text: str) -> bool:
    return plain(text) and _has(text, "your voice")


def asks_to_unlock(text: str) -> bool:
    return plain(text) and _has(text, "your voice", "it's you") and _has(text, "say", "tell me", "speak")


def says_it_is_not_her(text: str) -> bool:
    return plain(text) and _has(text, "voice", "it's you")


def asks_for_a_sentence(text: str) -> bool:
    return plain(text) and _has(text, "sentence")


# Each kind of line: where it is taken from, the test it must pass, and the
# one said when none of the list passes (which the tests do not let happen).
LINES: dict[str, tuple[list[str], Callable[[str], bool], str]] = {
    "name_ask":     (NAME_ASKS, asks_the_name, "What is your name?"),
    "name_check":   (NAME_CHECKS, checks_the_name, "{name}. Is that right?"),
    "name_again":   (NAME_AGAIN, asks_the_name_again, "What is your name?"),
    "voice_first":  (VOICE_FIRST, asks_for_the_voice, "Now I'll learn your voice. Tell me about your day."),
    "voice_next":   (VOICE_NEXT, asks_for_more, "Thank you. Now tell me a little more."),
    "enrolled":     (ENROLLED, says_the_voice_is_learned, "Thank you. I know your voice now."),
    "enrolled_named": (ENROLLED_NAMED, says_the_voice_is_learned, "Thank you. I know your voice now."),
    "not_enough":   (NOT_ENOUGH, says_the_voice_is_learned, "I need more of your voice. Let's start again."),
    "unlock_ask":   (UNLOCK_ASKS, asks_to_unlock, "Say a sentence so I know it's you."),
    "not_known":    (NOT_KNOWN, says_it_is_not_her, "I don't know that voice."),
    "too_short":    (TOO_SHORT, asks_for_a_sentence, "Say a whole sentence, please."),
}


def line(kind: str, name: str = "", not_these: Iterable[str] = ()) -> str:
    """A line of that kind, taken at random from those that pass its test
    and have not been said yet (`not_these`)."""
    pool, passes, otherwise = LINES[kind]
    said = set(not_these)
    made = [text.format(name=name) for text in pool]
    good = [text for text in made if passes(text)]
    fresh = [text for text in good if text not in said]
    if fresh or good:
        return random.choice(fresh or good)
    return otherwise.format(name=name)


# ─────────────────────────────────────────────────────────────────────────
# What was said to her
# ─────────────────────────────────────────────────────────────────────────

# Whisper often writes "Aura" so, and a person asked for a name often says it.
_TO_HER = ("hey laura", "hey aura", "hey ora", "laura", "aura", "ora")
_BEFORE_A_NAME = ("my name is", "my name's", "the name is", "the name's", "you can call me", "they call me",
                  "call me", "this is", "it is", "it's", "i am", "i'm")
# What Whisper writes for a noise or a word that is no name.
_NOT_A_NAME = {"yes", "yeah", "yep", "yup", "no", "nope", "hello", "hi", "hey", "okay", "ok", "thanks", "thank",
               "bye", "sorry", "pardon", "right", "correct", "exactly", "sure", "please", "hmm", "um", "uh",
               "good", "great", "fine", "wrong", "maybe", "nothing", "nobody", "name", "voice", "again",
               "i", "me", "my", "you", "your", "we", "it", "is", "are", "was", "be", "do", "did", "don't", "does",
               "that", "that's", "this", "the", "a", "and", "or", "of", "to", "in", "on", "at", "for", "with",
               "so", "well", "think", "know", "say", "said", "hear", "heard", "just", "not", "what", "who",
               "why", "how", "when", "where", "can", "could", "would"}
_YES = ("yes", "yeah", "yep", "yup", "correct", "right", "that's right", "that is right", "it is", "exactly",
        "sure", "you did", "that's it", "that's me")
_NO = ("no", "nope", "not", "wrong", "incorrect", "that's wrong", "that is wrong")


def _without(text: str, starts: Iterable[str]) -> str:
    """`text` without one of `starts` at its beginning, when it is there as whole words."""
    lower = text.lower()
    for start in sorted(starts, key=len, reverse=True):
        if lower == start:
            return ""
        if lower.startswith(start) and not lower[len(start)].isalnum() and lower[len(start)] != "'":
            return text[len(start):].lstrip(" ,.!?;:-")
    return text


def _begins_with(text: str, starts: Iterable[str]) -> bool:
    text = text.strip().strip(".,!?").strip()
    return bool(text) and _without(text, starts) != text


def says_yes(text: str) -> bool:
    return _begins_with(text, _YES)


def says_no(text: str) -> bool:
    return _begins_with(text, _NO) and not says_yes(text)


def name_in(text: str) -> Optional[str]:
    """The name in what somebody said when asked for it ("My name is Elena
    Marsh." gives "Elena Marsh"), or None when what was heard is no name:
    more than three words, a word that is not letters, or what Whisper
    writes for a noise ("Thank you.")."""
    text = (text or "").strip().strip(".,!?").strip()
    text = _without(text, _TO_HER) or text               # "Hey Aura, my name is ..."; "Laura" alone is a name
    text = _without(text, _NO)                           # "No, it's Bob."
    text = _without(text, _BEFORE_A_NAME).strip().strip(".,!?").strip()
    words = text.split()
    if not 1 <= len(words) <= 3 or len(text) > 40:
        return None
    if not all(re.fullmatch(r"[^\W\d_]+(?:['’-][^\W\d_]+)*", word) for word in words):
        return None
    if any(word.lower() in _NOT_A_NAME for word in words):
        return None
    return " ".join(word[0].upper() + word[1:] for word in words)
