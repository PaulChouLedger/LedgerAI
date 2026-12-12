"""
rag.where -- Where in a document a passage's words stand, and which of its sentences an answer rests on.

    where.sentences(passage)                every sentence of a passage, each with its page, paragraph and number
    where.each_once(sentences)              the same, with a sentence that two passages have named once
    where.span(passage)                     "page 12, paragraphs 3 to 5", for a line of the log
    where.said_in(answer, found, embed)     the sentences the answer most likely rests on, likeliest first

A passage (rag/documents.py) keeps for each paragraph in it the page, the
number of the paragraph on that page and the sentence it begins with; how
they are counted is said at the top of that file. From that, every sentence
the model was given has a place: page 19, paragraph 2, sentence 1.

Which of them an answer rests on is worked out after the answer, from the
answer's words and the sentences' own, and the model is not asked. Asking
it would be more for it to read and to write before the user hears
anything, and what a model of this size says of its sources is another
thing that can be wrong. So this is an estimate: it says which sentence
says most nearly what the answer says, and how nearly. Nothing in the app
waits for it; tools/simulate/ask.py uses it to compare with the place a set
of questions names for each answer.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

from rag.documents import sentences as sentences_of


@dataclass(frozen=True)
class Sentence:
    file: str               # the name of the file it is from
    heading: str            # the heading it stands under; "" when there is none
    page: Optional[int]     # the first page of the file is 1; None for a file without pages
    paragraph: int          # on its page (through the file, without pages), from 1
    sentence: int           # in its paragraph, from 1
    text: str

    def place(self) -> str:
        """"page 19, paragraph 2, sentence 1"."""
        page = f"page {self.page}, " if self.page is not None else ""
        return f"{page}paragraph {self.paragraph}, sentence {self.sentence}"


def sentences(passage) -> list[Sentence]:
    """Every sentence of `passage` (a search.Found or a documents.Passage)
    with its place, in order. A passage that does not say where it stands
    (from an index made before places were kept) has none."""
    parts = list(getattr(passage, "parts", ()))
    found = []
    for (start, page, paragraph, first), (end, *_) in zip(parts, [*parts[1:], (len(passage.text) + 1,)]):
        found += [Sentence(getattr(passage, "file", ""), passage.heading, page, paragraph, first + number, text)
                  for number, text in enumerate(sentences_of(passage.text[start:end - 1])) if text]
    return found


def each_once(found: list[Sentence]) -> list[Sentence]:
    """The sentences in `found`, each place once, in the order they first
    come. Two passages can have the same sentence: a later piece of a long
    paragraph begins with the paragraph's first sentence again (or the
    start of it, ending in "..."), and a sentence too long for a passage
    is in two, a part in each. The one kept has what all of them have."""
    places: dict[tuple, list[str]] = {}
    about: dict[tuple, Sentence] = {}
    for sentence in found:
        place = (sentence.file, sentence.page, sentence.paragraph, sentence.sentence)
        about.setdefault(place, sentence)
        texts = places.setdefault(place, [])
        stem = sentence.text.removesuffix("...").rstrip()
        if any(text.startswith(stem) for text in texts):
            continue                                            # said already, whole or as far as this goes
        shorter = [text for text in texts if sentence.text.startswith(text.removesuffix("...").rstrip())]
        if shorter:
            texts[texts.index(shorter[0])] = sentence.text      # the whole of what was only begun
        else:
            texts.append(sentence.text)                         # another part of it
    return [Sentence(sentence.file, sentence.heading, sentence.page, sentence.paragraph, sentence.sentence,
                     " ".join(places[place])) for place, sentence in about.items()]


def span(passage) -> str:
    """Where `passage` stands, for a line of the log: "page 12, paragraphs
    3 to 5", "pages 5 to 6", "paragraph 4"; "" if it does not say."""
    parts = list(getattr(passage, "parts", ()))
    if not parts:
        return ""
    (_, first_page, first, _), (_, last_page, last, _) = parts[0], parts[-1]
    if first_page != last_page:
        return f"pages {first_page} to {last_page}"
    page = f"page {first_page}, " if first_page is not None else ""
    return page + (f"paragraph {first}" if first == last else f"paragraphs {first} to {last}")


# Words that say nothing of what a sentence is about.
_EMPTY = frozenset("""a an and are as at be been but by can could did do does for from had has have he her his i if in
is it its me my of on or our she so that the their them there these they this those to was we were what when where
which who whom will with would you your not no yes also than then into about over under more most such any all each
other some only very just""".split())


def _words(text: str) -> set[str]:
    """The words of `text` that carry what it says: without case, the
    commas inside figures and the empty words."""
    text = re.sub(r"(?<=\d),(?=\d{3})", "", text.lower())
    return {word for word in re.findall(r"[a-z0-9$%]+(?:[.\-'’][a-z0-9%]+)*", text) if word not in _EMPTY}


# How an answer is compared with a sentence. Set on the answers the 4B gave to
# the questions of a whitepaper of 29 pages, 63 of them right and with the
# sentence the questions name among the passages (CLAUDE.md, "Where an answer
# comes from"): the answer as one text, compared by the embedding model with
# half as much again for shared words, named that sentence first for 56;
# each sentence of the answer on its own, as below, for 60.
SHARED_WORDS_WEIGHT = 1.0       # the words a sentence of the answer shares with one of the document, beside how near
                                # the embedding model finds the two
ASKED_WORD_COUNTS = 0.5         # a word of the question counts this much of one the answer brought: "Noel Barrow is
                                # from the United Kingdom" rests on the sentence with the country, not the one with the name
LATER_SENTENCE_COUNTS = 0.9     # what she says first is the answer, and each sentence after it counts this much of the
                                # one before: "He is also the CEO of ..." is more, said after the answer


def said_in(answer: str, found: list, embed, question: str = "", most: int = 3) -> list[tuple[Sentence, float]]:
    """The sentences of the passages in `found` that `answer` most likely
    rests on, likeliest first, `most` at the most, each with how nearly it
    says what a sentence of the answer says (1 at the most). `embed` is the
    embedding model (index.Embedder); `question` is what was asked, whose
    words count less. Nothing if there is no answer or no passage says
    where it stands."""
    candidates = each_once([sentence for passage in found for sentence in sentences(passage)])
    said = [(words, text) for text in sentences_of(answer) for words in [_words(text)] if words]
    if not candidates or not said:
        return []
    vectors = embed([text for _, text in said] + [sentence.text for sentence in candidates])
    near = vectors[len(said):] @ vectors[:len(said)].T              # each candidate by each sentence of the answer
    asked = _words(question)
    best = [0.0] * len(candidates)
    for number, (words, _) in enumerate(said):
        weight = {word: ASKED_WORD_COUNTS if word in asked else 1.0 for word in words}
        for which, sentence in enumerate(candidates):
            shared = sum(weight[word] for word in words & _words(sentence.text)) / sum(weight.values())
            score = (float(near[which, number]) + SHARED_WORDS_WEIGHT * shared) / (1 + SHARED_WORDS_WEIGHT)
            best[which] = max(best[which], score * LATER_SENTENCE_COUNTS ** number)
    scored = sorted(zip(candidates, best), key=lambda pair: -pair[1])
    return scored[:most]
