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


# Told to go on with what she has just said, and nothing of what that is: to say more of it ("Let's go into a little
# more detail."), to take the order she proposed, to begin, or to choose for him. The Orin NX, 1 January: after the
# summary of a document each of these was taken as something new to think through with him. She was given nothing
# of the document, said the same order of steps again and asked which to begin with, four times. What says what to begin
# with ("Start with the hive frames.") is searched for by that, and is none of these.
_GO_LEADS = (r"\W*(?:(?:ok|okay|yes|yeah|yep|sure|so|and|well|alright|all right|right|great|good|perfect|please|just|then|now|aura|go ahead)\b\W*)*"
             r"(?:(?:can|could|would|will) (?:you|we) (?:please |just )?|let's |let us |we (?:can|could|should) |i(?:'d| would) like (?:you |us )?to "
             r"|i want (?:you |us )?to |how about (?:you|we) |why don't (?:you|we) |you (?:can|could|should) )?(?:please |just |now )*")
_ONE = r"(?: (?:one|step|part|thing|topic|point|item))?"
_ORDER = r"(?:order|sequence|plan|steps|way)"
_SHE_SAID = r"(?:(?: that| which)? you(?:'ve| have|'d)?(?: just)? (?:proposed?|mentioned|suggest(?:ed)?|said|recommend(?:ed)?|gave|given|described|listed|laid out|outlined|have))"
_GOES_FURTHER = re.compile("^" + _GO_LEADS + "(?:" + "|".join([
    r"(?:(?:go|get|dive|dig)(?: on)? |(?:tell|give|show) me |explain |describe |cover |take )?(?:(?:it|that|this|them|those|these) )?(?:in ?to |in |with )?"
    r"(?:(?:a |some )?(?:little |bit |lot )?(?:bit )?|some |any )(?:more|greater|further) (?:details?|depth)(?: (?:on|about|of) (?:it|that|this|them|those|these))?",
    r"(?:go|dive|dig)(?: (?:a )?(?:little|bit)(?: bit)?)? deeper(?: into (?:it|that|this))?",
    r"(?:elaborate|expand)(?: (?:on|upon) (?:it|that|this|them))?",
    rf"in (?:the |that |your )(?:same )?{_ORDER}{_SHE_SAID}", rf"(?:go|do it|do them|take (?:it|them)|start|begin|proceed|continue|follow|stick)(?: on)? ?(?:in |with |by |to )?(?:the |that |your |this )(?:same )?{_ORDER}{_SHE_SAID}?",
    r"(?:start|begin|go|proceed|continue)(?: on)?(?: with| from| at)? (?:whatever|whichever|what|wherever|where|the one|the part)" + _ONE +
    r" you(?:'d| would)? (?:recommend|suggest|think(?: is| are)?(?: best| right)?|like|prefer|want|propose)",
    r"(?:you )(?:choose|pick|decide)(?: for me)?", r"(?:it's |it is )?(?:your (?:choice|call|pick)|up to you)",
    r"(?:start|begin|get started)", r"(?:start|begin) (?:with |at |from )?(?:the )?(?:first|top|beginning|start)" + _ONE,
    r"(?:(?:do|take|go (?:on )?(?:to|with)|move on to|on to|continue with) )?(?:the )?(?:first|next) (?:one|step|part|thing|topic|point|item)",
]) + r")(?:\W+(?:please|then|now|for me|first|aura|thanks|thank you))*\W*$", re.IGNORECASE)


def tells_her_to_go_on(said: str) -> bool:
    """Whether `said` tells her to go on with what she has just said, and nothing else ("Go in the order you proposed.")."""
    return bool(_GOES_FURTHER.match(said.replace("\u2019", "'").strip()))


def wants_it_in_more_detail(said: str) -> bool:
    """Whether what tells her to go on asks for more of the same thing ("Go into more detail."), not for what comes next."""
    return bool(re.search(r"\b(?:details?|depth|deeper|elaborate|expand)\b", said, re.IGNORECASE))


# The things an answer names one after another: what stands between its commas and its "and", without what leads in.
_LEADS_TO_THEM = re.compile(r"^.*\b(?:cover(?:s|ing)?|includ(?:es?|ing)|contain(?:s|ing)?|review(?:s|ing)?|address(?:es|ing)?|(?:start|begin)(?:s|ning|ing)?(?: with| by)?"
                            r"|along with|alongside|such as|(?:information|details?|summar(?:y|ies)|overview) (?:on|of|about))\b", re.IGNORECASE)
_THEN = re.compile(r"^\W*(?:(?:and|then|also|finally|next|first|second|third|followed by|as well as|plus|it|we|i|you|move to|look at|the|an?|its|some"
                   r"|specific|upcoming|related to)\b\W*)+", re.IGNORECASE)
NAMED_AT_LEAST, NAMED_WORDS = 3, 9


def named_in_order(answer: str) -> list:
    """What `answer` names one after another, in its order ("hive frames", "winter feeding", "smoker rules"), when that
    is NAMED_AT_LEAST things or more; else []. The sentences that ask something are left out."""
    named: list = []
    for sentence in re.split(r"(?<=[.!?])\s+", answer):
        if sentence.endswith("?"):
            continue
        for part in re.split(r"[,;:]|\b(?:and|then|followed by|as well as|alongside|along with)\b", sentence.rstrip(".!")):
            part = _THEN.sub("", _LEADS_TO_THEM.sub("", part.strip()) or part.strip()).strip()
            if part and len(part.split()) <= NAMED_WORDS and len(part) > 3 and part.lower() not in [one.lower() for one in named]:
                named.append(part)
    return named if len(named) >= NAMED_AT_LEAST else []


# Asked to explain an idea again: further, in a different way, more simply, or with other examples. The Orin NX, 1 January:
# of an idea a document explains, she gave the document's picture three times over, and for "any other examples" the next
# one the document has. What asks for what his papers have or say ("Any other examples in the guide?") is none of these.
_ANOTHER = r"(?:another|other|different|new|more|further|additional|better|simpler|easier|real[- ]life|real[- ]world|everyday|concrete)"
_EXPLAINED_AGAIN = re.compile("|".join([
    rf"(?:\b(?:explain|put|say|describe|tell|phrase|show|word|try|go over)\b.{{0,60}}?\b|^\W*(?:(?:and|ok|okay|now|please|maybe)\W+)*)(?:in|with|using|try) (?:a |an |some |any )?(?:completely |very |slightly |little )?(?:{_ANOTHER}|plain(?:er)?|simple) (?:way|ways|words|terms|language|angle|manner)\b",
    r"\banother way (?:to|of) (?:explain|put|say|describ|look|think|show|understand)\w*",
    r"\b(?:explain|put|say|describe|phrase|show) (?:me )?(?:it|that|this|them|[\w' -]{2,40}?) (?:to me )?(?:again|differently|another way|more (?:simply|clearly)|(?:a (?:little|bit) )?(?:simpler|clearer|further)|like i'?m\b.*)",
    rf"\b{_ANOTHER} (?:\w+ )?(?:examples?|analog(?:y|ies)|metaphors?|illustrations?|comparisons?|explanations?)\b",
    r"\b(?:an|any|some) (?:analogy|analogies|metaphors?)\b",
    r"\b(?:go|dive|dig) (?:(?:a )?(?:little|bit|lot)(?: bit)? )?deeper (?:on|into|in)\b(?=.*\b(?:explanation|explain|understand|idea|concept)\b)",
    r"\b(?:clear(?:er)?|simpler?|better|fuller|deeper) explanation\b",
    r"\bi (?:still )?(?:don'?t|do not|didn'?t|did not) (?:really |quite |fully )?(?:understand|get) (?:it|that|this|what you mean)\b",
]), re.IGNORECASE)
_OF_HIS_PAPERS = re.compile(
    r"\b(?:in|from|on|does|do|did|has|have|say|says|according to) (?:the |my |our |this |that |these |those |any |other )*(?:\w+ )?"
    r"(?:documents?|files?|papers?|guide|report|contract|agreement|records?|messages|emails?|notes?|spreadsheets?|invoices?|letters?|policy|manual|case)\b", re.IGNORECASE)


# ... nor is what asks for more of what somebody did, paid or has ("Any other examples of what they pay for?")
_OF_WHAT_WAS = re.compile(r"\bexamples? (?:of|where|when) .*\b(?:i|i've|we|we've|he|she|they|they've|you|my|our|his|her|their)\b", re.IGNORECASE)


def wants_it_explained_again(said: str) -> bool:
    """Whether `said` asks for an idea to be explained further, in a different way or with other examples."""
    said = said.replace("\u2019", "'")
    return bool(_EXPLAINED_AGAIN.search(said)) and not _OF_HIS_PAPERS.search(said) and not _OF_WHAT_WAS.search(said)


# A date, a period, a sum or a share: what a lease or an invoice states, which a picture of her own blurs. Asked to put a lease's
# notice "in a different way" she said "the end of August next year" for the first of September (the test puck, 1 January).
_MONTHS = r"(?:january|february|march|april|may|june|july|august|september|october|november|december)"
_COUNT = r"(?:\d[\d,.]*|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty|thirty|forty|sixty|ninety)"
_A_TERM = re.compile(
    rf"\b\d{{1,2}}(?:st|nd|rd|th)?(?: of)? {_MONTHS}\b|\b{_MONTHS} \d{{1,4}}\b|\b\d{{4}}-\d\d-\d\d\b"
    rf"|\b{_COUNT}[- ](?:(?:calendar|business|working|full) )?(?:days?|weeks?|months?|years?|hours?)\b"
    rf"|[$\u20ac\u00a3] ?\d|\b{_COUNT} ?(?:%|per ?cent|percent|dollars|euros|pounds)|\b\d{{1,3}}(?:,\d{{3}})+\b", re.IGNORECASE)


def states_a_term(answer: str) -> bool:
    """Whether `answer` states a date, a period, a sum or a share."""
    return bool(_A_TERM.search(answer))
