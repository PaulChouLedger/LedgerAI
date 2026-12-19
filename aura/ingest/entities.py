"""
ingest.entities -- Which names are of one thing: the same, possibly the same, and never guessed.

    entities.links(things)                  the Links among the things there are
    entities.with_its_others(thing, links)  a thing and those linked to it: thing -> how sure

A thing is a name as the documents write it: "Margaret Oyelaran" is one,
"M. Oyelaran" another, and "Maggie" a third. Which of them are one person
the code tells where the names themselves say so, and no further:

- a name with an initial where another has the word ("M. Oyelaran",
  "Margaret Oyelaran") is the same, when one name fits and no second does;
- one word that is the first or the last word of one longer name is
  possibly the same ("Saltby", "Saltby Harbour Trust": a town, and a trust
  in it), and the same only where it is the first of a name of two words
  and one document has both ("Hester", "Hester Lindqvist"); where two
  longer names have the word it is possibly either, and less sure;
- a mail address is of the name it has before its "@" ("maggie@...",
  "Maggie"), and possibly of a name whose last word it has, or all of
  whose words ("...@oyelaran-reed...": "Margaret Oyelaran", "Oyelaran &
  Reed"). So an address ties a short name to a long one that share no
  word. A name's first word in an address ties nothing: a firm called
  after a town is not everybody at an address with the town in it.

That two names are the same is a row, with how sure it is and why: taken
back by deleting it, and made anew from the names whenever a document's
names are. "Possibly the same" only ever brings a passage to a question
that names the other; nothing is said to be so for it.

No model is asked here. A pair the names do not settle ("Maggie" and
"Margaret", with no address between them) is not linked.
"""

from __future__ import annotations

import re
from typing import NamedTuple

from ingest import config, names

SAME, POSSIBLY = "same", "possibly_same"


class Thing(NamedTuple):
    id: int
    name: str               # as the documents write it
    kind: str               # names.ADDRESS of a mail address; "" of every other
    documents: frozenset    # the documents that have it


class Link(NamedTuple):
    a: int
    b: int
    relation: str           # SAME or POSSIBLY
    sure: float
    why: str                # which rule made it: "initial", "part", "address"


_PART = re.compile(r"[a-z]+")


def _address_words(address: str) -> tuple[set, set]:
    """The words before an address's "@", and those of its other parts but the last."""
    before, _, after = address.lower().partition("@")
    return set(_PART.findall(before)), {word for label in after.split(".")[:-1] for word in _PART.findall(label)}


def _fits_with_initials(short: tuple, long: tuple) -> bool:
    """Whether `short` is `long` with an initial in place of a word or more, the last word whole."""
    if len(short) != len(long) or len(short) < 2 or short == long or short[-1] != long[-1]:
        return False
    return (any(word.endswith(".") for word in short)
            and all(one == other or (one.endswith(".") and not other.endswith(".") and other.startswith(one[0]))
                    for one, other in zip(short, long)))


def links(things: list[Thing]) -> list[Link]:
    """The Links among `things`, each pair once, in the order of the things' numbers."""
    words = {thing.id: names.words_of(thing.name) for thing in things}
    named = [thing for thing in things if thing.kind != names.ADDRESS]
    having: dict = {}                       # a word -> the names of two words or more that have it whole
    for thing in named:
        if len(words[thing.id]) > 1:
            for word in words[thing.id]:
                having.setdefault(word, []).append(thing)
    found: dict = {}

    def link(a: Thing, b: Thing, relation: str, sure: float, why: str) -> None:
        pair = (min(a.id, b.id), max(a.id, b.id))
        if pair[0] != pair[1] and (pair not in found or found[pair].sure < sure):
            found[pair] = Link(*pair, relation, sure, why)

    for thing in named:
        its = words[thing.id]
        if len(its) > 1 and any(word.endswith(".") for word in its):
            fit = [other for other in having.get(its[-1], ()) if _fits_with_initials(its, words[other.id])]
            for other in fit:
                link(thing, other, *((SAME, config.SAME_BY_INITIAL) if len(fit) == 1 else (POSSIBLY, config.ONE_OF_SEVERAL)), "initial")
        elif len(its) == 1 and len(its[0]) >= config.NAME_WORD_LETTERS:
            fit = [other for other in having.get(its[0], ()) if its[0] in (words[other.id][0], words[other.id][-1])]
            for other in fit:
                if len(fit) > 1:
                    link(thing, other, POSSIBLY, config.ONE_OF_SEVERAL, "part")
                elif thing.documents & other.documents and len(words[other.id]) == 2 and its[0] == words[other.id][0]:
                    link(thing, other, SAME, config.SAME_BY_PART, "part")
                else:
                    link(thing, other, POSSIBLY, config.POSSIBLY_BY_PART, "part")
    for address in things:
        if address.kind != names.ADDRESS:
            continue
        before, after = _address_words(address.name)
        for thing in named:
            its = {word for word in words[thing.id] if len(word) >= config.NAME_WORD_LETTERS and not word.endswith(".")}
            if its and its <= before:
                link(address, thing, SAME, config.SAME_BY_ADDRESS, "address")
            elif words[thing.id][-1] in before | after or its <= before | after:
                link(address, thing, POSSIBLY, config.POSSIBLY_BY_ADDRESS, "address")
    return [found[pair] for pair in sorted(found)]


def with_its_others(thing: int, linked: list[Link]) -> dict:
    """`thing` and the things linked to it, each with how sure it is the same: thing -> sure, 1
    for itself. A link of a link counts as the two together (the one times the other), and
    nothing is followed further than config.LINKS_FOLLOWED or under config.LINKED_FROM."""
    beside: dict = {}
    for one in linked:
        beside.setdefault(one.a, []).append((one.b, one.sure))
        beside.setdefault(one.b, []).append((one.a, one.sure))
    found, reached = {thing: 1.0}, [thing]
    for _ in range(config.LINKS_FOLLOWED):
        further = []
        for at in reached:
            for other, sure in beside.get(at, ()):
                sure *= found[at]
                if sure >= config.LINKED_FROM and sure > found.get(other, 0.0):
                    found[other] = sure
                    further.append(other)
        reached = further
    return found
