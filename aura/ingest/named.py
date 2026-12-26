"""
ingest.named -- Which of the documents' things a question names, as written or a sound off.

    named.in_question(db, "What do I know about Margaret Oyelaran?")
        [Named(said="Margaret Oyelaran", name="Margaret Oyelaran", heard=False,
               others=(("M. Oyelaran", 0.9), ("Maggie", 0.45), ...), passages=(36, 25, 26))]

A question names a thing when it has the thing's name: all of it ("Margaret
Oyelaran"), or words of it that few names have ("Oyelaran": hers, and her
firm's). One word is a name in a question only where it is written with a
capital, as Whisper writes a name, and not as the question's first word.

**A name heard a sound off** ("Eleanor Marsh" where the documents have
"Elena Marsh") is no name of the documents and has a word they do not have
at all. Such a word is held against the words of the things' names by its
sound (`sound`): one thing near it is taken for it, two or three are given
for whoever answers to ask which is meant, and more than that is nobody.
Nothing is taken by sound for a word the documents have, or for a name they
have as it was said.
"""

from __future__ import annotations

import re
from typing import Callable, NamedTuple, Optional

from ingest import config, entities, names, store, words
from ingest.store import Store


class Named(NamedTuple):
    said: str               # as the question has it
    name: str               # as the documents write it
    heard: bool             # taken for it by its sound: the question writes it another way
    others: tuple           # ((name, how sure), ...): the other names for what is, or may be, the same thing
    passages: tuple         # the passages that have it, and then those that have one of the others
    files: tuple = ()       # the documents that are its own (`store.things.whose`), by their files' names


_SOUNDS = [(re.compile(old), new) for old, new in (
    (r"[^a-z]", ""), (r"ph", "f"), (r"ck", "k"), (r"gh", ""), (r"qu?", "k"), (r"x", "ks"), (r"c(?=[eiy])", "s"), (r"c", "k"),
    (r"z", "s"), (r"(?<=.)h", ""), (r"[aeiouy]+", "a"), (r"(.)\1+", r"\1"))]


def sound(word: str) -> str:
    """`word` as it sounds, roughly: letters that sound alike as one, every run of vowels as
    "a", a letter said twice once. "Lindquist" and "Lindqvist" differ by a letter in it,
    "Oyeleran" and "Oyelaran" by none."""
    word = word.lower()
    for old, new in _SOUNDS:
        word = old.sub(new, word)
    return word


def sounds_near(one: str, other: str) -> bool:
    """Whether two words, which are not the same word, sound nearly alike: they begin with the
    same sound and differ in a sound, or in two when they are long and begin with the same two.
    (On the Orin NX on 21 December "What is the capital of France?" was taken for a firm called
    "Finra", two sounds off, and answered from the documents that she has no internet to look it up.)"""
    a, b = sound(one), sound(other)
    if one.lower() == other.lower() or min(len(a), len(b)) < config.SOUND_FROM or a[0] != b[0]:
        return False
    apart = _apart(a, b)
    return apart <= 1 or (apart == 2 and max(len(a), len(b)) > config.SOUND_SHORT and a[:2] == b[:2])


def _apart(a: str, b: str) -> int:
    """How many letters are to be changed, put in or taken out to make `a` of `b`."""
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        last, row[0] = row[0], i
        for j, y in enumerate(b, 1):
            last, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, last + (x != y))
    return row[-1]


def in_question(db: Store, question: str, is_a_word: Optional[Callable[[str], bool]] = None) -> list[Named]:
    """The things of the documents that can be asked about which `question` names, in its order.
    `is_a_word`: whether a word is one of the language's own (the search's model has its words), which
    a name heard a sound off with no word of it heard as written is not taken for: "What is the
    capital of Spain?" is not a place the documents have whose name sounds near it."""
    things = [thing for thing in store.things.every(db, found_only=True) if thing.kind != names.ADDRESS]
    if not things:
        return []
    told_by = {thing.id: names.words_of(thing.name) for thing in things}
    links = store.things.links(db)
    found: list[tuple] = []             # (as said, the thing, whether by its sound)
    for written, at, _begins in names.runs(question):
        said = [word for word in written.replace("&", " ").split()]
        _resolve(db, said, at == _first_word(question), things, told_by, links, found, is_a_word)
    mentioned = store.things.mentioned(db, sorted({other for _, thing, _ in found
                                                   for other in entities.with_its_others(thing.id, links)}))
    by_id = {thing.id: thing for thing in store.things.every(db, found_only=True)}
    result = []
    for said, thing, heard in found:
        others = sorted(((other, sure) for other, sure in entities.with_its_others(thing.id, links).items()
                         if other != thing.id and other in by_id), key=lambda one: (-one[1], one[0]))
        passages = list(mentioned.get(thing.id, ()))
        for other, _sure in others:
            passages += [passage for passage in mentioned.get(other, ()) if passage not in passages]
        its = [thing.name, *(by_id[other].name for other, _sure in others if by_id[other].kind != names.ADDRESS)]
        result.append(Named(said, thing.name, heard, tuple((by_id[other].name, sure) for other, sure in others),
                            tuple(passages), tuple(store.things.whose(db, [names.words_of(name) for name in its], passages))))
    return result


MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
          "november", "december")
JOINED_FROM = 6         # the letters a word of the documents has, at the least, that two heard words are joined into
JOINED_PARTS = 3        # ... and each of the two heard words: "insurance a" and "it back" are no names


def as_written(db: Store, question: str, is_a_word: Optional[Callable[[str], bool]] = None,
               earlier: Optional[list] = None) -> str:
    """`question` with what was heard as two words written as the one word of a thing's name or of a
    file's name that they are together, or of a file's name that they sound as together ("hand book" of "Handbook", "Moss ville" of
    "Mossville", "kettle bridge" of "Kettlebridge"), and a word that is none of the language's own and sounds as a
    month, and is not written in the documents, written as that month ("Agust"; not "Joinery")."""
    known: dict = {}            # a word of a thing's or a file's name, by itself
    by_sound: dict = {}         # ... and a word of a file's name by its sound
    for name, of_a_file in [(thing.name, False) for thing in store.things.every(db, found_only=True)
                            if thing.kind != names.ADDRESS] \
            + [(re.sub(r"\.[^.]*$", "", document.name.rsplit("/", 1)[-1]), True) for document in store.documents.every(db)]:
        for word in re.findall(r"[A-Za-z][A-Za-z0-9]*", name):
            if len(word) >= JOINED_FROM and word.isalpha():
                known.setdefault(word.lower(), word)
                if of_a_file:
                    by_sound.setdefault(sound(word), word)
    words = list(re.finditer(r"[A-Za-z]+", question))
    out, at, last = [], 0, -1
    for first, second in zip(words, words[1:]):
        if first.start() <= last or question[first.end():second.start()] != " " \
                or min(len(first.group()), len(second.group())) < JOINED_PARTS:
            continue
        joined = (first.group() + second.group()).lower()
        written = known.get(joined) or (by_sound.get(sound(joined)) if len(sound(joined)) >= 4 else None)
        if not written or (is_a_word and is_a_word(joined) and joined != written.lower()):
            continue
        # (two words the documents write side by side were heard as written: "Don Alpha" is no "DonAlpha")
        if store.passages.having(db, f'"{first.group().lower()} {second.group().lower()}"'):
            continue
        out += [question[at:first.start()], written]
        at, last = second.end(), second.end()
    out.append(question[at:])
    question = "".join(out)
    if is_a_word is not None:
        months = {sound(month): month for month in MONTHS}
        # (a word the documents have was heard as written: "Joinery" sounds as "January")
        question = re.sub(r"[A-Za-z]{4,}", lambda word: word.group() if is_a_word(word.group())
                          or sound(word.group()) not in months or _is_written(db, word.group())
                          else months[sound(word.group())].capitalize(), question)
        question = _as_meant(db, question, is_a_word, earlier or [])   # a word one sound off one they have
    return question


def _as_meant(db: Store, question: str, is_a_word: Callable[[str], bool], earlier: list) -> str:
    written, known, texts = set(), {}, list(earlier)
    for document in store.documents.every(db):
        for passage in store.passages.of(db, document.id):
            texts.append(passage.text)
            for word in re.findall(r"\b[A-Za-z]{3,}\b", passage.text):
                written.add(word.lower())
                known.setdefault(word.lower(), word)
    for said in earlier:
        for word in re.findall(r"\b[A-Za-z]{3,}\b", said):
            known.setdefault(word.lower(), word)
    texts = [part for text in texts for part in re.split(r"(?<=[.!?])\s+", text) if part]
    content = [w for w in re.findall(r"[A-Za-z]{3,}", question) if w.lower() not in words.COMMON]
    def meant(word: re.Match) -> str:
        heard, low = word.group(), word.group().lower()
        if is_a_word(low) or low in written or re.fullmatch(r"C[A-Za-z]O", heard):
            return heard
        near = [form for key, form in known.items()
                if len(key) == len(low) and sum(a != b for a, b in zip(key, low)) == 1]
        scored = [(sum(1 for other in content if other.lower() != low and any(
                       re.search(rf"\b{re.escape(form)}\b", text, re.I) and re.search(rf"\b{re.escape(other)}\b", text, re.I)
                       for text in texts)),
                   sum(1 for other in content if other.lower() != low and len(other) >= 6 and any(
                       re.search(rf"\b{re.escape(form)}\b", text, re.I) and re.search(rf"\b{re.escape(other)}\b", text, re.I)
                       for text in texts)), form) for form in near]
        best = max(((one, two) for one, two, _ in scored), default=(0, 0))
        near = [form for one, two, form in scored if (one, two) == best] if best[0] and best[1] else [
            form for form in near if any(re.search(rf"\b{re.escape(form)}\b", one, re.I) for one in earlier)]
        return near[0] if len(near) == 1 else heard
    return re.sub(r"\b[A-Za-z]{3,}\b", meant, question)

def _first_word(question: str) -> int:
    first = re.search(r"\w", question)
    return first.start() if first else 0


def _resolve(db: Store, said: list, begins_the_question: bool, things: list, told_by: dict, links: list, found: list,
             is_a_word: Optional[Callable[[str], bool]] = None) -> None:
    """Note in `found` what the run of words `said` names: the longest part of it that is a
    thing's name or words of a few things' names, and what is left of it beside that; else the
    thing or things it is near by its sound. A run of two words or more near a name as a whole is
    that, before any part of it is taken as it stands: "Eleina Marsh" is not "Marsh"."""
    low = [names.words_of(word)[0] if names.words_of(word) else "" for word in said]
    for length in range(len(said), 0, -1):
        for first in range(len(said) - length + 1):
            part = tuple(low[first:first + length])
            if not all(part) or (length == 1 and (first == 0 and begins_the_question or part[0] in words.COMMON)):
                continue
            fit = [thing for thing in things if told_by[thing.id] == part] or _having(part, things, told_by)
            if not fit and length == len(said) > 1:         # all of it, a sound off, before a part of it as it stands
                fit = _near(db, list(part), things, told_by, links, is_a_word)
                if fit:
                    found += [(" ".join(said), thing, True) for thing in fit]
                    return
            if fit:
                found += [(" ".join(said[first:first + length]), thing, False) for thing in fit]
                if first:
                    _resolve(db, said[:first], begins_the_question, things, told_by, links, found, is_a_word)
                if first + length < len(said):
                    _resolve(db, said[first + length:], False, things, told_by, links, found, is_a_word)
                return
    # no word of it is a name's as it stands: by its sound, without what begins the question
    if begins_the_question:
        said, low = said[1:], low[1:]
    if not said or not all(low):
        return
    near = _near(db, low, things, told_by, links, is_a_word)
    if near or len(said) < 2:
        found += [(" ".join(said), thing, True) for thing in near]
        return
    # ... and else the longest part of it that is near a thing by its sound, where what is left of it is
    # everyday words ("Will Spect" of "Specht")
    for length in range(len(said) - 1, 0, -1):
        for first in range(len(said) - length + 1):
            if not all(word in words.COMMON for word in low[:first] + low[first + length:]) \
                    or all(word in words.COMMON for word in low[first:first + length]):
                continue
            near = _near(db, low[first:first + length], things, told_by, links, is_a_word)
            if near:
                found += [(" ".join(said[first:first + length]), thing, True) for thing in near]
                return

def _is_written(db: Store, word: str) -> bool:
    """Whether the documents have `word`, or a part of it where it is written with a hyphen or an apostrophe."""
    sought = words.match(re.findall(r"[a-z0-9]+", word.lower()))
    return bool(sought) and bool(store.passages.having(db, sought))


def _having(part: tuple, things: list, told_by: dict) -> list:
    """The things whose names have the words `part` one after another, when they are few: a word
    many names have names nobody. A word shorter than config.NAME_WORD_LETTERS is none."""
    if any(len(word) < config.NAME_WORD_LETTERS or word.endswith(".") for word in part):
        return []
    fit = [thing for thing in things
           if any(told_by[thing.id][at:at + len(part)] == part for at in range(len(told_by[thing.id]) - len(part) + 1))]
    return fit if len(fit) <= config.NAMED_IN_PART else []


def _near(db: Store, said: list, things: list, told_by: dict, links: list,
          is_a_word: Optional[Callable[[str], bool]] = None) -> list:
    """The things `said`, small words, is near by its sound: each of its words is a word of the
    thing's name or sounds nearly as one, a word of the thing for each, and each word that only
    sounds so is one the documents do not have. Config.HEARD_AMONG at the most, else none; of
    things that are one by their links, the first."""
    fit = []
    for thing in things:
        left, only_sounds = list(told_by[thing.id]), []
        for word in said:
            match = next((its for its in left if its == word), None) \
                or next((its for its in left if not its.endswith(".") and sounds_near(word, its)), None)
            if match is None:
                break
            left.remove(match)
            if match != word:
                only_sounds.append(word)
        else:
            if only_sounds and not any(_is_written(db, word) for word in only_sounds) \
                    and not (is_a_word and len(only_sounds) == len(said) and all(is_a_word(word) for word in only_sounds)):
                fit.append(thing)
    one_of: list = []
    for thing in sorted(fit, key=lambda thing: (-len(told_by[thing.id]), thing.id)):
        if not any(thing.id in entities.with_its_others(other.id, links) for other in one_of):
            one_of.append(thing)
    return sorted(one_of, key=lambda thing: thing.id) if len(one_of) <= config.HEARD_AMONG else []


def written_as(db: Store, given: list[int], named: list[Named]) -> list[tuple]:
    """How the passages `given` write what `named` names under a name that has no word of the
    one asked for ("Maggie" for "Margaret Oyelaran"; "M. Oyelaran" says itself whose it is): (as
    written, the name that was asked for, how sure the two are one thing), each once, the surest
    first. An address is not given: the name beside it is."""
    by_name = {thing.name: thing.id for thing in store.things.every(db, found_only=True)}
    found = []
    for one in named:
        asked_by = set(names.words_of(one.name))
        others = {by_name[name]: sure for name, sure in one.others
                  if name in by_name and not asked_by & set(names.words_of(name))}
        written = store.things.written_in(db, given, sorted(others))
        for other, sure in sorted(others.items(), key=lambda pair: (-pair[1], pair[0])):
            for as_written in written.get(other, ()):
                if "@" not in as_written and (as_written, one.name, sure) not in found:
                    found.append((as_written, one.name, sure))
    return found
