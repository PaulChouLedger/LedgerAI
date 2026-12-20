"""
llm.words -- The words of what was said, as what she was told is looked up by them.

    words_of("Is the boiler serviced?")     ["boiler", "servic"]

What the user tells her of himself (llm/told.py) and what is kept of a
conversation (llm/keeps.py) are found again by the words they share with
what is said now. A word is taken in small letters, without the endings of
a plural or a verb, and without its last "e" ("agree" and "agreed" are one);
a name written as one word is taken by its parts too ("LedgerAI" is also
"ledger" and "ai"); words that every sentence has ("the", "who", "is") are
left out.

Until 19 December this was part of rag/words.py, where the old search
looked up a passage's sentences by it. The documents are looked up by the
ingest's own words now (ingest/words.py), which are told otherwise; what
she was told is looked up as it always was.

Nothing here knows the app, and nothing but the standard library is used.
"""

from __future__ import annotations

import re

_COMMON = frozenset("""a an and are as at be been but by can could did do does for from had has have he her his how i if in
into is it its me my of on or our she so than that the their them then there these they this to us was we were what when
where which who whom whose why will with would you your about tell know any all each one""".split())

_WORD = re.compile(r"[A-Za-z0-9$]+")
# The parts of a name written as one word: "LedgerAI" is "Ledger" and "AI", "ERC20" is "ERC" and "20"
_PART = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+|\$")
_ENDINGS = (("ies", "y"), ("sses", "ss"), ("ing", ""), ("ed", ""), ("es", ""), ("s", ""))

# A word is looked up without its last "e" as well as without its ending, so that "agree" finds
# "agreed" and "include" finds "including" (since 14 December). False: as before.
FINAL_E_OFF = True


def _without_its_ending(word: str) -> str:
    """ "founders" and "founder", "policies" and "policy", "agreed" and "agree" are one word to look
    up by."""
    for ending, instead in _ENDINGS:
        if word.endswith(ending) and len(word) - len(ending) >= 3 and not (ending == "s" and word.endswith("ss")):
            return word[:len(word) - len(ending)] + instead
    return word[:-1] if FINAL_E_OFF and word.endswith("e") and len(word) > 3 else word


def words_of(text: str) -> list[str]:
    """The words of `text` that something is looked up by."""
    found = []
    for word in _WORD.findall(text):
        parts = _PART.findall(word)
        for one in ({word.lower(), *(part.lower() for part in parts)} if len(parts) > 1 else {word.lower()}):
            if one not in _COMMON and (len(one) > 1 or one.isdigit()):
                one = _without_its_ending(one)
                if one not in _COMMON:              # "whats" is "what"
                    found.append(one)
    return found
