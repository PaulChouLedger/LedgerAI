"""
llm.library -- The user's documents as the answering code asks for them.

    search = Search(DATA_DIR)                       # the embedding model is loaded at its first use
    search.find("Who is the plumber?", 3, 0.5)      # the best three passages, best first
    search.by_words("Who is the plumber?", 4, 0.8)  # those with the question's words in one sentence
    search.begins("notes.txt", "Tradespeople")      # how each paragraph under that heading begins
    listing(DATA_DIR)                               # every file, and what became of it, for the upload page
    names_of_documents(DATA_DIR, 400)               # their names as words, for Whisper

What is made of the documents is the ingest's (aura/ingest/, a process of
its own), and everything of it is asked through ingest/api.py. It is read
again whenever it has changed, so a document is found from the moment it
can be asked about, and no longer once it is deleted.

Beside the passages of the documents the search finds those that say what
the documents are: one that lists them, one about each long document and
one of each folder (llm/about.py), written here each time the documents
have changed, with the map of each document that has one (llm/maps.py).
Those are found by what they mean and not by their words, and only what
of them is new is given to the embedding model: their vectors are kept on
disk (ABOUT_VECTORS), so a start of the app with the documents as they were
embeds none of them again.
"""

from __future__ import annotations

import dataclasses
import hashlib
import math
import os
import re
from pathlib import Path
from typing import Callable, Optional

import numpy as np

from ingest import api
from ingest.api import Found, where
from llm import about, chats, maps


def as_listed(documents: api.Documents) -> tuple[dict, list]:
    """The documents that can be asked about as llm/about.py and llm/maps.py take them: (name ->
    {"size", "mtime_ns", "facts"}, every passage as a {"file", "heading", "text", "parts"} in
    the order of the files' names and of each file)."""
    files = {name: {"size": its["size"], "mtime_ns": its["mtime_ns"], **({"facts": its["counted"]} if its["counted"] else {})}
             for name, its in documents.files().items()}
    passages = [{"file": passage.file, "heading": passage.heading, "text": passage.text,
                 "parts": [list(part) for part in passage.parts]} for passage in documents.every()]
    # ... and of a conversation, who wrote its first message and who its last (llm/chats.py)
    for name, its in files.items():
        if chats.is_one(its.get("facts")):
            own = [passage["text"] for passage in passages if passage["file"] == name]
            if own:
                its["facts"] = chats.with_its_ends(its["facts"], own[0], own[-1])
    return files, passages


SPEAKS_OF_A_FOLDER = re.compile(r"\b(folders?|director(y|ies))\b", re.IGNORECASE)
# A document is found by its best passage, and one of many passages has as many chances to score high
# as it has passages: a long one that tells again what others record (a chronology, a deposition, a
# statement of the case) took the places of the records themselves. On the case file of 29 December
# (108 files) the 55 questions of several documents were given 33% of the documents their answers
# rest on, with the chronology above one of them in 36. So a passage of a document of more than
# SHORT_DOCUMENT passages scores LONG_DOCUMENT_LESS times the logarithm of how many times longer it
# is: one of 150 passages 0.04 less. 0: as until then.
SHORT_DOCUMENT = 20
LONG_DOCUMENT_LESS = 0.02
# ... and so many times the passages asked for are looked at, so that a short one a long one's many
# pushed out is among them (with 4, the few looked at were a long one's, and nine more documents found
# two more of the 174).
LOOKS_AT = 10
# The best passage of so many documents that came after those asked for, within OTHERS_WITHIN of the best
# of them, is given with them: an answer that rests on several records has a place for each (on the
# case file, 28 of those 55 questions were given every document theirs rest on and 68% of those
# documents, where 9 and 45% were without; the household's questions 0.4 passages more; more than nine
# found none more). 0: none.
OTHER_DOCUMENTS = 9
OTHERS_WITHIN = 0.1
# A word with a hyphen in it, standing alone: "M-2057", "INV-1204-2" (not "M-2057" in "M-20571" or "XM-2057").
HYPHENED = re.compile(r"(?<![\w-])\w+(?:-\w+)+(?![\w-])")

# A sentence that stands in at least COMMON_SHARE of the documents, and in COMMON_LEAST at the least, says
# nothing of one of them more than of another: a notice every file of a set carries, a footer, a disclaimer
# (is_common). In the case file of 31 December, 17 sentences stand in 54 or more of its 108 documents (a
# notice that it is a simulation and that an allegation is not a finding), and every passage she was given
# for "What is the principal subject and key takeaway of ...?" had them, so that she gave them back as the
# takeaway. With a lower share it is not so: indexes, chronologies and matrices quote the other documents,
# and the sentences in ten or more of the 108 hold 124 of the 277 points those answers must have.
COMMON_SHARE = 0.5
# What names a section of a document by its title: the words before one of these.
A_CLAUSE = re.compile(r"((?:[\w'-]+\s+){1,6}?)(?:clause|section|provision)s?\b", re.IGNORECASE)
LITTLE_WORDS = frozenset("the a an this that of and or in on to for my your our first last next each every any".split())
COMMON_LEAST = 5
# A note to the document's reader ("Working note: record where each entry is from", "Check every sum
# before you rely on it"): a command, by itself or after "... note:". Given one, she said the document does it ("it
# records where each entry is from and checks every sum"), whatever she was told: on the test puck on 1 January,
# in two runs of 98 questions six sentences that two blind readers both had as wrong. Left out of what she is given of one
# document when it stands in NOTE_LEAST documents: a manual's own instructions are what the manual says. None: given.
TO_ITS_READER = re.compile(r"(?:[A-Z][a-z]+(?: [a-z]+)? (?:notes?|checklist|instructions?|reminder): ?)?(?:do not|identify|separate|distinguish|record|track|keep|treat|verify|confirm"
                           r"|compare|obtain|preserve|review|check|flag|avoid|cite|consider|ensure|maintain)(?! columns| questions) (?-i:[a-z]).*\.$", re.IGNORECASE)
NOTE_LEAST = 3

# What a document copies out of others is theirs and not its own (copied_from): another document that is
# shorter, whose sentences (without the common ones) stand in it to at least COPIED_SHARE, at least
# COPIED_LEAST of them, and which it names by the number or the words of its file's name. In the case file of
# 31 December 31 of the 108 do it, a set of interrogatories with 235 of its 239 sentences copied; asked what
# such a one is about, she said what the copied records say as what it says itself. A draft beside the
# final letter copies too and names nothing, so it is not one. Where fewer than OWN_LEAST sentences are its
# own, all of it is given as it was.
COPIED_SHARE = 0.3
COPIED_LEAST = 2
OWN_LEAST = 3
# ... and a sentence of it that stands word for word in another document it names is not its own either: two sets
# of requests of the case file that copy the same 44 records in have 239 sentences each, 235 of them the
# same, so neither is the shorter; of the 25 sentences of one that were left as its own, 20 stood in other
# documents, and she gave the other set's requests as its own. False: only what copied_from finds.
OWN_IS_ITS_ALONE = True

# The vectors of the passages written about the documents (llm/about.py), kept in the data folder beside
# what the ingest makes (a reset erases it with that), by a digest of the model's name and of the text: what
# the documents are is written again at every start of the app, and each of its passages had been given to
# the embedding model again. On the Orin NX of 31 December, with 108 documents, 31 of them with a map, the
# search was ready 33.6 to 34.5 s after its start at each of three starts with the documents as they were,
# and 5.7 s with none; on the Mac, of that index, embedding the 43 again took 1.56 s of the 1.83 s it took
# to read them, and the reading of the store, the maps and the common sentences 0.2 s.
ABOUT_VECTORS = Path("embeddings") / "about_vectors.npz"
EMBEDDING_MODEL = api.config.EMBEDDING_MODEL


def _as_said(name: str) -> str:
    """A folder's name, or a question, as it is said: "Harrow_&_Finch" is "harrow and finch"."""
    return " ".join(re.sub(r"[_\-]+", " ", name.replace("&", " and ")).lower().split())


_names: dict = {}      # data folder -> (the ingest's generation, most, the names then)


def names_of_documents(data_dir: Path, most: int) -> str:
    """The names of the documents that can be asked about, as words, the last changed first, in at
    most `most` characters (`ingest.api.names_of_documents`), read again when the documents have
    changed: what Whisper is given to know them by (speech/whisper_engine.py, NAMES_GIVEN). It is
    asked at every recording, from the listener's thread."""
    generation = api.generation_of(data_dir)
    if generation is None:
        return ""
    if _names.get(data_dir, (None, None))[:2] != (generation, most):
        _names[data_dir] = (generation, most, api.names_of_documents(data_dir, most))
    return _names[data_dir][2]


def listing(data_dir: Path) -> list[dict]:
    """Every one of the user's files with what was made of it (`ingest.api.listing`), and of one
    that is being read through for its map, or is going to be, how far that is and in how many
    seconds from now it will be done (llm/maps.py, llm/reads.py):

        {"name": "paper.pdf", "passages": 61, "read_through": 0.25, "ready_in_s": 140}

    "ready_in_s" is None while she reads it asleep, after she was told to stop. While the two are
    there she answers nothing, unless "ready_in_s" is None. While the reading waits for the ingest
    to take in the rest of the files, how long is not known yet:

        {"name": "paper.pdf", "passages": 61, "read_through": 0.0, "ready_in_s": None, "estimating": True}
    """
    through = maps.noted(data_dir)
    return [{**one, **({key: through[one["name"]][key] for key in ("read_through", "ready_in_s", "estimating")
                        if key in through[one["name"]]}
                       if "passages" in one and one["name"] in through else {})}
            for one in api.listing(data_dir)]


class Search:
    def __init__(self, data_dir: Path, embedder: Optional[Callable] = None) -> None:
        self._data_dir = Path(data_dir)
        self._documents = api.Documents(data_dir, embedder)     # (the embedding model, unless another is given)
        self._read_as: Optional[tuple] = None       # what the documents and their maps were like when they were read
        self._own: list[Found] = []                 # the documents' passages, in the order of the files' names
        self._hyphened: dict = {}                   # what has a hyphen ("M-2057") -> file -> its first passage that has it
        self._of: dict = {}                         # file -> its passages, in its order
        self._under: dict = {}                      # (file, heading) -> the passages that stand under it
        self._more: list[dict] = []                 # those that say what the documents are (llm/about.py)
        self._more_vectors = np.zeros((0, 0), np.float32)
        self._vector_of: dict = {}                  # ... the vector of each, by the text it is embedded as
        self._facts: dict = {}                      # file -> what was counted of it as a whole, where something was
        self._maps: dict = {}                       # file -> its map, where it has one that is written
        self._common: frozenset = frozenset()       # the sentences that stand in many of the documents (is_common)
        self._copied: dict = {}                     # file -> (what of it is copied, from how many), for those asked for
        self._held_by: Optional[dict] = None        # sentence (said_as) -> the files it stands in (OWN_IS_ITS_ALONE)
        self._kept: Optional[dict] = None           # digest -> vector, as ABOUT_VECTORS has them (None: not read yet)

    def _current(self) -> int:
        """Read the documents as they are now, if they have changed. How many passages there are
        to find, those written about the documents among them."""
        now = (self._documents.generation(), maps.as_they_are(self._data_dir))
        if now != self._read_as:
            files, passages = as_listed(self._documents)
            self._own = self._documents.every()
            self._of, self._under, hyphened = {}, {}, {}
            for passage in self._own:
                self._of.setdefault(passage.file, []).append(passage)
                self._under.setdefault((passage.file, passage.heading), []).append(passage)
                for one in {*HYPHENED.findall(passage.text), *HYPHENED.findall(passage.heading), *HYPHENED.findall(passage.file)}:
                    hyphened.setdefault(one, {}).setdefault(passage.file, passage)
            self._hyphened = hyphened
            self._common = common_sentences(self._of)
            self._copied = {}
            self._held_by = None
            self._maps = maps.made(self._data_dir, files, passages)
            self._more = about.passages(passages, files, self._maps) or []
            texts = [f'{one["file"]}\n{one["text"]}' if one["file"].startswith(about.FOLDER_FILE)
                     else api.as_embedded(one["file"], one["heading"], one["text"]) for one in self._more]
            if self._kept is None:
                self._kept = kept_vectors(self._data_dir)
            digests = {text: digest_of(text) for text in texts}
            taken = 0
            for text in dict.fromkeys(texts):
                if text not in self._vector_of and digests[text] in self._kept:
                    self._vector_of[text] = self._kept[digests[text]]
                    taken += 1
            new = [text for text in dict.fromkeys(texts) if text not in self._vector_of]
            if new:
                self._vector_of.update(zip(new, self._documents.embed(new)))
            self._vector_of = {text: self._vector_of[text] for text in texts}
            if set(self._kept) != set(digests.values()):
                self._kept = {digests[text]: vector for text, vector in self._vector_of.items()}
                keep_vectors(self._data_dir, self._kept)
            if taken:
                print(f"[search] Of the {len(set(texts))} passages about the documents, {taken} were kept from before "
                      f"and {len(new)} embedded")
            self._more_vectors = np.vstack([self._vector_of[text] for text in texts]) if texts else np.zeros((0, 0), np.float32)
            self._facts = {name: its["facts"] for name, its in files.items() if its.get("facts")}
            self._read_as = now
            print(f"[search] There are {len(self._own)} passages of {len(self._of)} documents"
                  + (f", {len(self._maps)} of them with a map" if self._maps else ""))
        return len(self._own) + len(self._more)

    def is_common(self, sentence: str) -> bool:
        """Whether `sentence` stands in many of the documents (COMMON_SHARE)."""
        self._current()
        return said_as(sentence) in self._common

    def tells_its_reader(self, sentence: str) -> bool:
        """Whether `sentence` is a note that tells whoever reads the document what to do with it (TO_ITS_READER),
        and stands in NOTE_LEAST documents at the least: one document's own instructions are what it says."""
        if TO_ITS_READER is None or not TO_ITS_READER.match(sentence.strip()):
            return False
        self._current()
        return len(self._holders().get(told_as(sentence), ())) >= NOTE_LEAST

    def copied_in(self, file: str) -> tuple:
        """What the document `file` copies out of others (copied_from): its sentences as said_as has
        them, and how many documents they are of. Worked out when it is first asked for."""
        self._current()
        if file not in self._copied:
            self._copied[file] = copied_from(file, self._of, self._common)
        return self._copied[file]

    def is_an_account(self, file: str) -> bool:
        """Whether the document `file` is what somebody said (gives_an_account)."""
        self._current()
        return gives_an_account(file, " ".join(passage.text for passage in self._of.get(file, ())))

    def in_its_own_words(self, files: list, question: str, found: list[Found]) -> tuple:
        """`found`, passages of the one document that `files` are, without those that have nothing of its
        own, and as many others that have, closest to `question` first, as went; with the sentences in
        them that are copied, and how many documents they are of. As it was, with nothing copied, for a
        document that copies none, or that has next to nothing of its own (OWN_LEAST)."""
        copied, of = frozenset(), 0
        for file in files:
            its, many = self.copied_in(file)
            copied, of = copied | its, max(of, many)
        if not copied:
            return found, frozenset(), 0
        not_own = copied | self._common
        elsewhere = self._elsewhere(files) if OWN_IS_ITS_ALONE else frozenset()
        own = {passage.id: {said_as(one.text) for one in where.sentences(passage)} - not_own - elsewhere
               for file in files for passage in self._of.get(file, ())}
        if len(set().union(*own.values())) < OWN_LEAST:
            return found, frozenset(), 0
        kept = [passage for passage in found if own.get(passage.id)]
        there = {passage.id for passage in kept}
        others = [passage for file in files for passage in self._of.get(file, ()) if own[passage.id] and passage.id not in there]
        if others and len(kept) < len(found):
            others = sorted(self._documents.scored(question, others), key=lambda one: -one.score)
            kept += others[:len(found) - len(kept)]
        # (an account too: what a deposition reads back of the witness's interview, which it names, is the interview's words,
        # and two blind readers had it as wrong said as her testimony; her testimony itself stands in this account alone)
        return kept, copied | elsewhere, of

    def _elsewhere(self, files: list) -> frozenset:
        """The sentences of `files` that stand word for word in another document that they name too: one that
        another document copies out of it is still its own."""
        held = self._holders()
        text = " ".join(passage.text for file in files for passage in self._of.get(file, ())).lower()
        named = {other for other in self._of if other not in files and names_it(other, text)}
        return frozenset(said_as(one.text) for file in files for passage in self._of.get(file, ()) for one in where.sentences(passage)
                         if held.get(told_as(one.text), set()) & named)

    def _holders(self) -> dict:
        """Each sentence of the documents, as said_as has it -> the files it stands in."""
        if self._held_by is None:
            held: dict = {}
            for file, passages in self._of.items():
                for passage in passages:
                    for one in where.sentences(passage):
                        held.setdefault(told_as(one.text), set()).add(file)
            self._held_by = held
        return self._held_by

    def ready(self) -> int:
        """Read the documents as they are now and run the embedding model once, and say how many
        passages there are to find. The first search after a start did both while the user
        waited: 0.8 to 1.6 s on the Orin NX where every search after it took 0.01 to 0.15 s."""
        passages = self._current()
        self._documents.embed(["Hello."])
        return passages

    def facts_of(self, file: str) -> dict:
        """What the ingest counted of `file` as a whole: of a conversation, how many messages it
        has, whose, and from when to when. {} of a document nothing is counted of."""
        self._current()
        return self._facts.get(file, {})

    def every_fact(self) -> dict:
        """What the ingest counted of each document as a whole, where something was: file -> facts_of(file).
        For what goes through every document: asked file by file, each ask looked whether the documents
        had changed, 5,000 looks a question with 5,000 documents (over a second on the Mac)."""
        self._current()
        return self._facts

    def files(self) -> list[str]:
        """The documents' files' names, in their order."""
        self._current()
        return list(self._of)

    def map_of(self, file: str) -> dict:
        """The map of the document `file` (llm/maps.py): its parts, what each is about, what the
        whole is about and where it is filed; {} of a document that has none that is written."""
        self._current()
        return self._maps.get(file, {})

    def in_short(self, file: str, chars: int, said: str = "", score: float = 0.0) -> Optional[Found]:
        """The whole of the document `file` in short, from its map (`about.in_short`), as something
        found: what it is about and the notes on each of its parts, in its order, in `chars`
        characters or about that. None of a document that has no map that is written. It is not
        found by `find`: whoever asks for the whole of a document asks for this. What it treats,
        heading by heading, comes after what it is about, where its headings name more than its
        parts (ingest/matters.py)."""
        its_map = self.map_of(file)
        if not its_map:
            return None
        named = api.matters.under_headings([(passage.heading, passage.text) for passage in self._of.get(file, ())],
                                           [part["called"] for part in its_map.get("parts", ())], chars // 2)
        treats = "What it treats, heading by heading:\n" + "\n".join(named) if named else ""
        lines = about.in_short(its_map, chars - len(treats), said).split("\n")
        whole = 1 if lines and lines[0].startswith("What it is about:") else 0
        return Found(file, about.WHOLE_HEADING, "\n".join(lines[:whole] + [treats] * bool(treats) + lines[whole:]), score)

    def _written(self, question: str) -> list[Found]:
        """What is written about the documents, each with how close it is to `question`."""
        if not self._more:
            return []
        scores = self._more_vectors @ self._documents.vector(question)
        return [Found(one["file"], one["heading"], one["text"], float(score)) for one, score in zip(self._more, scores)]

    def their_list(self, question: str) -> Optional[Found]:
        """The list of the documents (llm/about.py) as something found, with how close it is to
        `question`; None on a device that has no document. For what asks of all of them: whether
        `find` has the list among its nearest depends on what else there is on the device."""
        self._current()
        return next((one for one in self._written(question) if one.heading == about.LIST_HEADING), None)

    def find(self, question: str, most: int, least_score: float) -> list[Found]:
        """The `most` passages closest to `question`, closest first, leaving out those that
        score under `least_score`: the documents' own, and what is written about them.

        Of the folders' passages only the closest is among them: the others say the same of other
        folders and only push the documents out. When it is the closest of all, the question is
        for that folder ("What's in my Transmission folder?"), and the rest are its documents'
        passages, the best of each document first, each with the folder's score, so that none is
        left out for scoring under the folder (llm/engine.py, PASSAGE_SCORE_SPAN), and the last
        place is the best passage of another document that was found: a folder leans the search,
        and shuts nothing out."""
        if not self._current():
            return []
        if LONG_DOCUMENT_LESS:
            found = sorted(self._for_its_length(self._documents.by_meaning(question, LOOKS_AT * most, least_score), least_score),
                           key=lambda one: -one.score)
            found, after = found[:most], found[most:]
        else:
            found, after = self._documents.by_meaning(question, most, least_score), []
        every = self._written(question)
        written = sorted((one for one in every if one.score >= least_score), key=lambda one: -one.score)
        folder = next((one for one in written if one.file.startswith(about.FOLDER_FILE)), None)
        found += [one for one in written if not one.file.startswith(about.FOLDER_FILE)] + [folder] * (folder is not None)
        found = sorted(found, key=lambda one: -one.score)[:most]             # of two alike, a document's own first
        if folder is None or not found or found[0] is not folder:
            return found + self._other_documents(found, after)
        # "What's in my Kestrel folder?" is led by "the folder Kestrel/Brakes", whose passage has its
        # parent's name in its path: of the folders it names by their own names, the longest name leads,
        # when it speaks of a folder ("Which invoices are unpaid, and for which clients?" names "Clients")
        said = _as_said(question) if SPEAKS_OF_A_FOLDER.search(question) else ""
        names = {one.file: _as_said(one.file[len(about.FOLDER_FILE):].rsplit("/", 1)[-1])
                 for one in every if one.file.startswith(about.FOLDER_FILE)}
        named = [one for one in every if one.file in names
                 and re.search(rf"(?<!\w){re.escape(names[one.file])}(?!\w)", said)]
        if named and folder.file not in {one.file for one in named}:
            folder = dataclasses.replace(max(named, key=lambda one: len(names[one.file])), score=folder.score)
        files = tuple(name for name in self._of if name.startswith(folder.file[len(about.FOLDER_FILE):] + "/"))
        outside = next((one for one in found[1:] if one.file not in files and not one.heading == about.LIST_HEADING), None)
        # (a folder that holds every document: `within` tells nothing apart then, and the closest are its own)
        theirs = self._documents.within(question, files, 4 * most, False) or \
            [one for one in self._documents.by_meaning(question, 4 * most, least_score) if one.file in files]
        best_of_each: dict = {}
        for one in theirs:
            best_of_each.setdefault(one.file, one)
        spread = [*best_of_each.values(), *(one for one in theirs if one not in best_of_each.values())][:most - 1 - (outside is not None)]
        return [folder] + [dataclasses.replace(one, score=folder.score) for one in spread] + [outside] * (outside is not None)

    def _other_documents(self, found: list[Found], after: list[Found]) -> list[Found]:
        """Of `after`, the passages that came after `found`, the best of each document `found` has none
        of, OTHER_DOCUMENTS at the most, within OTHERS_WITHIN of the best of `found`."""
        files, others = {one.file for one in found}, []
        for one in after:
            if len(others) == OTHER_DOCUMENTS or not found or one.score < found[0].score - OTHERS_WITHIN:
                break
            if one.file not in files:
                files.add(one.file)
                others.append(one)
        return others

    def _for_its_length(self, found: list[Found], least_score: float) -> list[Found]:
        """`found`, each scored as its document's length has it (LONG_DOCUMENT_LESS), and without
        those that then score under `least_score`."""
        scored = []
        for one in found:
            passages = len(self._of.get(one.file, ()))
            if passages > SHORT_DOCUMENT:
                one = dataclasses.replace(one, score=one.score - LONG_DOCUMENT_LESS * math.log(passages / SHORT_DOCUMENT))
            if one.score >= least_score:
                scored.append(one)
        return scored

    def having(self, token: str, most: int) -> list[Found]:
        """Of `most` documents at the most, the first passage that has `token` as it is written,
        standing alone ("M-2057", and not "M-20571"), in its text, its heading or its file's path, in
        the order of the files' names: one a document, so that a log with the number in every row
        leaves room for the others. For a matter or an invoice number, which ties documents that say
        nothing else alike. What has a hyphen is looked up in what was made of it as the documents
        were read (a scan of 24,000 passages took 12 ms a number on the Mac, and the index 0.3 s)."""
        self._current()
        if HYPHENED.fullmatch(token):
            return list(self._hyphened.get(token, {}).values())[:most]
        alone = re.compile(rf"(?<![\w-]){re.escape(token)}(?![\w-])")
        first: dict = {}
        for passage in self._own:
            if passage.file not in first and any(token in where and alone.search(where)
                                                 for where in (passage.text, passage.heading, passage.file)):
                first[passage.file] = passage
                if len(first) == most:
                    break
        return list(first.values())

    def close_to(self, text: str, found: list[Found]) -> list[float]:
        """How close each of `found` is to `text` for the embedding model, in their order; what
        is written about the documents, which is no passage of one, keeps the score it has."""
        own = {passage.id: passage.score for passage in
               self._documents.scored(text, [passage for passage in found if passage.id])}
        return [own.get(passage.id, passage.score) if passage.id else passage.score for passage in found]

    def days_of(self, found: list[Found]) -> list[tuple]:
        """Which day each date in `found` is that does not say so itself ("Friday of next week",
        "03/04/2026"), as the ingest worked it out from the document: (the file, the date as
        written, the day in words), in the passages' order (ingest/api.py, `days`)."""
        return self._documents.days(found)

    def named(self, question: str) -> list:
        """The things of the documents that `question` names, as they write them or a sound off
        (ingest/named.py): each with the name as the documents have it, whether it was taken for
        it by its sound, and the passages that have it under this name or another."""
        return self._documents.named(question) if self._current() else []

    def as_written(self, question: str, earlier: Optional[list] = None) -> str:
        """`question` with what was heard a sound off of the documents' own words written as they
        write them (ingest/named.py, `as_written`). `earlier` is what the conversation has already said."""
        return self._documents.as_written(question, earlier) if self._current() else question

    def of_the_named(self, named: list, question: str, found: list[Found], most: int, in_at_most: int) -> list[Found]:
        """The passages that have what `named` names, under the name asked for or another the
        documents have for it, and are not among `found`: the `most` closest to `question`,
        closest first. A thing that stands in more than `in_at_most` passages brings none: a
        name the documents are full of tells the search nothing."""
        have = {passage.id for passage in found}
        more = []
        for one in named:
            if len(one.passages) <= in_at_most:
                more += [passage for passage in one.passages if passage not in have and passage not in more]
        return sorted(self._documents.numbered(question, more), key=lambda passage: -passage.score)[:most] if more else []

    def of_a_side(self, question: str, files: tuple, outside: bool, found: list[Found], most: int) -> list[Found]:
        """Of the `most` passages closest to `question` among those of the documents `files`
        (with `outside`: of every other document), those that are not among `found`, closest
        first: what one side of a question that sets two things side by side is read from."""
        if not self._current():
            return []
        have = {passage.id for passage in found}
        return [passage for passage in self._documents.within(question, files, most, outside) if passage.id not in have]

    # ----- The conversations that have ended (ingest/memory/keep.py, recall.py) -----

    def put_away(self, exchanges: list) -> int:
        """A conversation has ended: its exchanges (ingest.api.Exchange) are kept word for word,
        in the documents' own store. How many were. Only written: `embed_talk` makes them findable."""
        return self._documents.put_away(exchanges)

    def embed_talk(self) -> int:
        """The exchanges put away since are given their vectors, by which they are found again."""
        return self._documents.embed_talk()

    def recalled(self, question: str, most: int, least: float, apart: bool = False) -> list:
        """The exchanges of earlier conversations closest to `question`, closest first, none
        under `least` and `most` at the most; with `apart`, only of those that were answered
        with nothing of the documents."""
        return [exchange for exchange, _score in self._documents.recalled(question, most, least, apart)]

    def last_said(self, most: int) -> list:
        """The last `most` exchanges of the conversation that ended last, in their order."""
        return self._documents.last_said(most)

    def read_then(self, question: str, passages: list[int], found: list[Found], most: int) -> list[Found]:
        """The passages with these numbers that can still be asked about and are not among
        `found`, `most` at the most, in the order given: what an earlier answer was read from,
        to be read again."""
        have = {passage.id for passage in found}
        wanted = [passage for passage in dict.fromkeys(passages) if passage not in have]
        return self._documents.numbered(question, wanted)[:most] if wanted and self._current() else []

    def forget_talk(self, what: Optional[str] = None) -> int:
        """The exchanges that speak of `what` are forgotten, or, with none, every one. How many went."""
        return self._documents.forget_talk(what)

    def written_as(self, found: list[Found], named: list) -> list[tuple]:
        """How the passages `found` write what `named` names under another name: (as written, the
        name asked for, whether the two are one thing for sure, or only may be)."""
        return self._documents.written_as(found, named)

    def by_words(self, question: str, most: int, within: float, files: tuple = ()) -> list[Found]:
        """The passages that have the words of `question` in one sentence, the one with most of
        them first: `most` at the most, and only those that fit `within` of the best one or more,
        so one passage when one stands out and several when several say it alike. Of two that fit
        the same, the one closer to the question for the embedding model comes first. Each has
        that model's score, as those of `find` have. They are passages of the documents: what
        llm/about.py writes is not looked up by its words. With `files`, of those documents alone."""
        if not self._current():
            return []
        return self._documents.by_words(question, most, within, files)

    def has_of_its_words(self, question: str) -> float:
        """How much of what `question` is asked with the documents have in one passage, at the
        most: 0 when no passage has a word of it that says something, 1 when one has them all.
        The embedding model finds a nearest passage for anything that is said, "Thank you."
        included; this is how the engine tells that what it found is only that."""
        if not self._current():
            return 0.0
        return self._documents.share(question)

    def rare_words_together(self, question: str, in_at_most: float, least: int) -> int:
        """How many words of `question` that few passages have stand in one passage, at the most:
        a word is one that few have when `in_at_most` of the passages or fewer have it, and
        `least` passages are always few."""
        if not self._current():
            return 0
        return self._documents.rare_together(question, in_at_most, least)

    def begins(self, file: str, heading: str) -> list[tuple]:
        """How each paragraph under `heading` of `file` begins: (page, paragraph, its first
        sentence), in the document's order; nothing for a heading the documents do not have. A
        later piece of a long paragraph has only the start of that sentence, ending in "...": the
        whole of it is taken where another passage has it. The engine tells a question that asks
        for all of something how the paragraphs begin of which it was given nothing."""
        self._current()
        first: dict = {}
        for passage in self._under.get((file, heading), ()):
            for sentence in where.sentences(passage):
                if sentence.sentence == 1:
                    place = (sentence.page, sentence.paragraph)
                    if len(sentence.text.removesuffix("...")) > len(first.get(place, "").removesuffix("...")):
                        first[place] = sentence.text
        return [(page, paragraph, text) for (page, paragraph), text
                in sorted(first.items(), key=lambda one: (one[0][0] or 0, one[0][1]))]

    def between(self, question: str, found: list[Found], most: int) -> list[Found]:
        """The pieces of a long paragraph that stand between two pieces of it among `found` and are not
        among them, `most` at the most between two, each with how close it is to `question`, in the
        document's order. A long paragraph is cut in pieces, and the one in the middle may be the one
        that has the answer."""
        self._current()
        given = {passage.id for passage in found if passage.id}

        def places(passage: Found) -> set:
            return {(sentence.page, sentence.paragraph) for sentence in where.sentences(passage)}

        holes: list[Found] = []
        for file in dict.fromkeys(passage.file for passage in found if passage.id):
            its = self._of.get(file, [])
            at = [place for place, passage in enumerate(its) if passage.id in given]
            for one, other in zip(at, at[1:]):
                if not 1 < other - one <= most + 1:
                    continue
                shared = places(its[one]) & places(its[other])
                if shared and all(places(its[place]) & shared for place in range(one + 1, other)):
                    holes += its[one + 1:other]
        return self._documents.scored(question, holes) if holes else []

    def all_of(self, file: str, question: str, at_most: int) -> list[Found]:
        """Every passage of the document `file`, in the document's order, each with how close it
        is to `question`; nothing when it has more than `at_most`, or none. For a question that
        asks for the whole of something that one short document has (llm/engine.py, WHOLE)."""
        self._current()
        its = self._of.get(file, [])
        return self._documents.scored(question, its) if its and len(its) <= at_most else []

    def ends_of(self, file: str, question: str, first: bool, most: int) -> list[Found]:
        """The `most` first passages of the document `file` (else its last), in the document's order,
        each with how close it is to `question`: what asks how a conversation began or ended."""
        self._current()
        its = self._of.get(file, [])
        return self._documents.scored(question, its[:most] if first else its[-most:]) if its and most else []

    def section_named(self, said: str, files: list) -> Optional[tuple]:
        """The section `said` names by words of its title before "clause", "section" or "provision" ("the
        intellectual property clause" names "Intellectual Property Rights"): (file, heading). The most
        words win; of those alike, the one of the file that comes first in `files`. None when it names none."""
        self._current()
        best = None
        for named in A_CLAUSE.finditer(said):
            words = re.findall(r"\w+", named.group(1).lower())
            for file, heading in self._under:
                title = re.findall(r"\w+", heading.lower())
                many = next((many for many in range(min(len(words), len(title)), 0, -1)
                             if any(title[at:at + many] == words[-many:] for at in range(len(title) - many + 1))), 0)
                if not many or words[-many:] and all(word in LITTLE_WORDS for word in words[-many:]):
                    continue
                rank = (many, -files.index(file) if file in files else -len(files), many / len(title))
                if best is None or rank > best[0]:
                    best = (rank, (file, heading))
        return best[1] if best else None

    def all_under(self, file: str, heading: str, question: str) -> list[Found]:
        """Every passage under `heading` of the document `file`, in the document's order, each with how
        close it is to `question`."""
        self._current()
        its = self._under.get((file, heading), [])
        return self._documents.scored(question, its) if its else []

    def said_before(self, sentence: str, before: list, as_close: float, close: float, share: float) -> bool:
        """Whether `sentence` says again what `before`, her sentences so far, say: it is `as_close` to one of them
        or closer for the embedding model, or `close` to one with this `share` of its words that say something, and
        of its figures, somewhere in them: two points of hers said again as one sentence are in two of them."""
        vectors = np.asarray(self._documents.embed([sentence, *before]))
        vectors = vectors / np.maximum(np.linalg.norm(vectors, axis=1, keepdims=True), 1e-9)

        def words(text: str) -> set:
            return {word for word in re.findall(r"\w+", text.lower()) if len(word) > 3 or word.isdigit()}
        its, hers = words(sentence), words(" ".join(before))
        nearest = float((vectors[1:] @ vectors[0]).max())
        return nearest >= as_close or nearest >= close and bool(its) and len(its & hers) >= share * len(its)

    def how_many_of(self, file: str) -> int:
        """How many passages the document `file` is in."""
        self._current()
        return len(self._of.get(file, ()))

    def said_in(self, answer: str, found: list[Found], question: str = "") -> list:
        """The sentences of the passages in `found` that `answer`, given to `question`, most
        likely rests on, likeliest first (ingest/where.py)."""
        return where.said_in(answer, found, self._documents.embed, question)


def digest_of(text: str) -> str:
    """What a passage about the documents is kept by in ABOUT_VECTORS: its text and the model's name."""
    return hashlib.sha256(f"{EMBEDDING_MODEL}\n{text}".encode()).hexdigest()


def kept_vectors(data_dir: Path) -> dict:
    """The vectors ABOUT_VECTORS has: digest -> vector. {} when there is none or it cannot be read."""
    try:
        with np.load(Path(data_dir) / ABOUT_VECTORS, allow_pickle=False) as kept:
            return dict(zip(kept["digests"].tolist(), kept["vectors"]))
    except FileNotFoundError:
        return {}
    except Exception as error:
        print(f"[search] The vectors kept of the passages about the documents could not be read, and are made again: "
              f"{type(error).__name__}")
        return {}


def keep_vectors(data_dir: Path, kept: dict) -> None:
    """Write `kept` (digest -> vector) as ABOUT_VECTORS, beside itself and then put in place, so that
    a start of the app reads it whole or not at all. Nothing is written where the data folder has no
    `embeddings` folder (erased): the ingest makes it again."""
    path = Path(data_dir) / ABOUT_VECTORS
    if not path.parent.is_dir():
        return
    beside = path.with_name(path.name + ".new")
    try:
        with open(beside, "wb") as file:
            np.savez(file, digests=np.array(list(kept), dtype="U64"),
                     vectors=np.vstack(list(kept.values())).astype(np.float32) if kept else np.zeros((0, 0), np.float32))
        os.replace(beside, path)
    except OSError as error:
        print(f"[search] The vectors of the passages about the documents could not be kept: {type(error).__name__}")


def said_as(sentence: str) -> str:
    """`sentence` as it is compared with others: its words, in small letters, without a "..." at its end."""
    return " ".join(sentence.removesuffix("...").split()).lower()


TOLD_LEAST = 5


def told_as(sentence: str) -> str:
    """`sentence` as said_as has it, without the line's number and "Q:" or "A:" a transcript puts before it when
    what follows is TOLD_LEAST words or more ("2 A: Yes." is an answer of its own wherever "Yes." stands)."""
    said = said_as(sentence)
    told = re.sub(r"^(\d+ )?[qa]: ", "", said)
    return told if len(told.split()) >= TOLD_LEAST else said


def common_sentences(of: dict) -> frozenset:
    """The sentences of the passages in `of` (file -> its passages) that stand in COMMON_SHARE of the
    files, and in COMMON_LEAST at the least, as said_as has them."""
    least = max(COMMON_LEAST, COMMON_SHARE * len(of))
    if len(of) < least:
        return frozenset()
    count: dict = {}
    for passages in of.values():
        for sentence in {said_as(one.text) for passage in passages for one in where.sentences(passage)}:
            count[sentence] = count.get(sentence, 0) + 1
    return frozenset(sentence for sentence, files in count.items() if files >= least)


def names_it(file: str, text: str) -> bool:
    """Whether `text`, in small letters, names the document `file`: by what has a figure in its file's name
    ("doc012" of "DOC012_Contract.pdf"), or, where nothing has, by all of that name's words."""
    words = re.split(r"[_\s]+", re.sub(r"\.[^./]*$", "", file.rsplit("/", 1)[-1]).lower())
    numbers = [word for word in words if len(word) > 3 and re.search(r"\d", word)]
    if not numbers and len(words) < 2:
        return False
    return any(re.search(rf"(?<!\w){re.escape(one)}(?!\w)", text) for one in numbers or [" ".join(words)])


# What a sentence may begin with in one document and not where it is copied: "Section 2.", "3.", "4)".
ITS_NUMBER = re.compile(r"^((section|article|clause|paragraph|item|no\.?)\s+)?\d+[.):]\s+")
# So many sentences that lead into a copied record, from the one that names it, go with it.
LEADS_IN = 5


# A document that is what one person said: an interview, a deposition, a statement. Its name says so, and it says "she
# says", "he recalls" or "I" in ACCOUNT_SHARE of its words or more: of a case's 108 documents the thirteen interviews and
# depositions and their errata sheet do (1.9 to 3.7 in a hundred), and the exhibit list, the outlines for a deposition,
# the table of the witnesses and the bank statements do not (0 to 1.7).
ACCOUNT_SHARE = 0.018
_ACCOUNT_NAME = re.compile(r"(?<![a-z])(interview|deposition|testimony|affidavit|declaration|statement|witness|transcript)", re.IGNORECASE)
_SAYING = re.compile(r"\b(?:says|said|states|stated|recalls?|recalled|testif\w+|testimony|remembers?|believes?|claims?|confirms?)\b|\bI\b(?!\.)", re.IGNORECASE)


def gives_an_account(file: str, text: str) -> bool:
    """Whether the document `file`, whose words are `text`, is what somebody said, by its name and its words."""
    words = len(text.split())
    return bool(words and _ACCOUNT_NAME.search(re.sub(r"[_-]+", " ", file.rsplit("/", 1)[-1])) and len(_SAYING.findall(text)) >= ACCOUNT_SHARE * words)


def copied_from(file: str, of: dict, common: frozenset) -> tuple:
    """The sentences of the document `file` that are copied out of others in `of` (file -> its passages),
    as said_as has them, and out of how many others (COPIED_SHARE). What leads into a copied record goes
    with it: from the sentence that names it to its first, LEADS_IN at the most."""
    def bare(said: str) -> str:
        return ITS_NUMBER.sub("", said)

    def stem(name: str) -> str:             # (a ledger as a PDF and as a workbook is one document)
        return re.sub(r"\.[^./]*$", "", name)

    def said_by(passages: list) -> set:
        every = [said_as(one.text) for passage in passages for one in where.sentences(passage)]
        return {bare(one) for one in every if one not in common and len(one.split()) > 3}

    its = [said_as(one.text) for passage in of.get(file, ()) for one in where.sentences(passage)]
    own, text = said_by(of.get(file, ())), " ".join(passage.text for passage in of.get(file, ())).lower()
    from_others: set = set()
    others: list = []
    for name, passages in of.items():
        if stem(name) == stem(file) or not names_it(name, text):
            continue
        theirs = said_by(passages)
        both = theirs & own
        if len(both) >= max(COPIED_LEAST, COPIED_SHARE * len(theirs)) and len(theirs) < len(own):
            from_others |= both
            others.append(name)
    copied = {one for one in its if bare(one) in from_others}
    for at, one in enumerate(its):
        if one in copied and at and its[at - 1] not in copied:
            before = its[max(0, at - LEADS_IN):at]
            naming = [n for n, other in enumerate(before) if any(names_it(name, other) for name in others)]
            if naming:
                copied |= set(before[naming[0]:])
    return frozenset(copied), len({stem(name) for name in others})
