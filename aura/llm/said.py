"""
llm.said -- What a thing said is, by its words alone: the user ending the conversation.

"No, thank you. That's all." is answered as anything is. Two parts go by it
being an ending: the engine gives it no passages (llm/engine.py: its "that"
points back at nothing, and searched for as the conversation it was given
the passages of the question before and answered that again), and the
conversation does not listen for a reply to her answer
(dialog/conversation.py).

A rule of words, as the voice commands are (dialog/intents.py), and as
narrow: only when the ending is all that was said.

Zero Qt imports, and nothing of the app's.
"""

from __future__ import annotations

import re

# What says there is nothing more. The Orin NX, 14 and 15 December: "I don't
# need anything right now. Thank you." and "Thank you and nothing further."
_NOTHING_MORE = [
    r"that(?:'s|\s+is|\s+will\s+be|'ll\s+be|\s+would\s+be)\s+(?:all|it|everything)",
    r"nothing(?:\s+(?:else|more|further))?",
    r"(?:i|we)\s+(?:do\s+not|don'?t)\s+need\s+anything(?:\s+(?:else|more|further))?",
    r"(?:i'm|i\s+am|we're|we\s+are)\s+(?:all\s+)?(?:good|fine|done|set|finished)",
    r"never\s*mind",
    r"not\s+(?:right\s+)?now",
    r"(?:good\s*)?bye(?:\s+bye)?",
    r"see\s+you(?:\s+(?:later|soon|tomorrow))?",
    r"talk\s+(?:to\s+you\s+)?later",
]
# "No" and thanks say it only together ("No, thank you."). Thanks alone are
# thanks: often the next question follows them, and she listens for it.
_NO = r"no|nope|nah"
_THANKS = r"thank\s+you(?:\s+(?:very|so)\s+much)?|thanks(?:\s+a\s+lot)?|cheers"
# Words that go with any of them and say nothing themselves.
_BESIDE = r"all\s+right|right\s+now|just\s+now|for\s+now|for\s+today|at\s+the\s+moment|i\s+think|i\s+guess|" \
          r"ok|okay|alright|right|well|so|and|but|then|aura|please|really|today|tonight|though"


def _one_of(*patterns: str) -> "re.Pattern":
    return re.compile(r"\b(?:" + "|".join(patterns) + r")\b", re.IGNORECASE)


_NOTHING_MORE_RE = _one_of(*_NOTHING_MORE)
_NO_RE, _THANKS_RE, _BESIDE_RE = _one_of(_NO), _one_of(_THANKS), _one_of(_BESIDE)


def ends_the_conversation(text: str) -> bool:
    """Whether `text` is the user saying that there is nothing more, and
    nothing else: "That's all.", "No, thank you.", "Never mind.", "Goodbye.",
    "I don't need anything right now. Thank you."

    Only when it is all that was said. "No thanks, but what time is it?" and
    "I have nothing on right now." are something said, and "Thank you." and
    "No." alone end nothing. Missing one costs the five seconds in which she
    listens on, as before; taking something else for one would cost the user
    the wake phrase, so what is not plainly an ending is not one. Nor is a
    question ("So that's it?").
    """
    said = text.replace("\u2019", "'")
    if "?" in said:
        return False            # "So that's it?" asks
    left, strong = _NOTHING_MORE_RE.subn(" ", said)
    left, no = _NO_RE.subn(" ", left)
    left, thanks = _THANKS_RE.subn(" ", left)
    left = _BESIDE_RE.sub(" ", left)
    if re.search(r"\w", left):
        return False            # something else was said
    return bool(strong or (no and thanks))


# Words of praise that go with thanks and ask for nothing: "Great, thank you.", "Perfect, thanks a lot.", "Thanks for
# your help.", "Thank you, that's very helpful."
_PRAISE_RE = _one_of(
    r"(?:for|of)\s+(?:that|this|it|the\s+help|your\s+help|helping(?:\s+me)?|the\s+(?:information|info|advice|answer))",
    r"(?:that(?:'s|\s+is|\s+was)|this\s+is|you(?:'re|\s+are|'ve\s+been|\s+have\s+been))\s+(?:(?:very|really|so|quite)\s+)?"
    r"(?:helpful|great|good|perfect|useful|kind|wonderful|nice|clear)",
    r"great|good|perfect|excellent|wonderful|awesome|nice|cool|lovely|got\s+it|i\s+see|understood|very\s+much|a\s+lot|so\s+much|again|oh")


def only_thanks(text: str) -> bool:
    """Whether `text` is thanks and nothing else ("Okay, thank you."). It ends nothing (ends_the_conversation), but it
    asks for nothing either: after three answers about a contract it had "One moment." before it, and then forty
    seconds more of the advice (the Orin NX, 1 January). Thanks with anything else said, or a question, is not it, nor "Yes, thank you." and
    "Please, thank you.", which may take what she offered."""
    said = text.replace("\u2019", "'")
    if "?" in said or re.search(r"\bplease\b", said, re.IGNORECASE):
        return False
    left, thanks = _THANKS_RE.subn(" ", said)
    left = _BESIDE_RE.sub(" ", _PRAISE_RE.sub(" ", left))
    return bool(thanks) and not re.search(r"\w", left)


# One thing asked for outright, which is answered in a sentence: the time, the year, the day, the capital of
# France. It has no phrase before its answer when it is given nothing of the documents (llm/client.py; the user,
# 31 December: "One moment." was said before the year, for longer than the year took). Short, one question,
# and nothing to think about: not why, not how something is done, not what he should do.
SIMPLE_AT_MOST = 10         # words
_LEADS_IN = r"(?:\W*\b(?:and|so|okay|ok|well|hey|aura|now|then|great|good|right|alright|thanks|thank you|please|um|uh)\b\W*)*"
_ONE_THING = re.compile(
    rf"^\W*{_LEADS_IN}(?:(?:can|could|will|would) you (?:please )?tell me |(?:please )?tell me |do you know )?"
    r"(?:what(?:'s|s)?|who(?:'s|s|m|se)?|when(?:'s|s)?|where(?:'s|s)?|which|how (?:much|many|old|far|tall|long|big|high|deep|fast|hot|cold|late)"
    r"|is|are|was|were|does|did|has|have)\b", re.IGNORECASE)
_TO_THINK_ABOUT = re.compile(
    r"\b(why|how (?:do|does|did|can|could|should|would|come|about)|should|would|could i|can i|think|thoughts?|opinion|idea|ideas|plan|plans|advice"
    r"|advise|suggest\w*|recommend\w*|best|better|worse|difference|compare\w*|explain|describe|summar\w+|mean|means|about|else|more|if)\b", re.IGNORECASE)


def asks_one_simple_thing(said: str) -> bool:
    """Whether `said` asks outright for one thing that is answered in a sentence ("What year is it?")."""
    asked = _ONE_THING.match(said)
    return bool(asked and said.count("?") <= 1 and len(said.split()) <= SIMPLE_AT_MOST
                and not _TO_THINK_ABOUT.search(re.sub(r"^.*?\b(can|could|will|would) you (please )?tell me\b", "", said, flags=re.IGNORECASE)))
