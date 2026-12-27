"""
ingest.passage_words -- The words every passage has and its sentences, kept between questions.

named.py looks for a word heard one sound off one the documents write (`_as_meant`), in every
passage. Made anew for each question that was 1.1 s of a question with 5,000 documents on the Mac.
It is kept while the passages are as they were: the same store, generation, count and last passage.
"""

from __future__ import annotations

import re

from ingest import store
from ingest.store import Store

_KEPT: tuple = (None, set(), {}, [])


def of(db: Store) -> tuple:
    """(every word of three letters or more the passages write, lowered; each as first written, by
    its lowered form; the passages' sentences)."""
    global _KEPT
    now = (str(db.path), db.generation(), *db.read("select count(*), max(id) from passages")[0])
    if _KEPT[0] != now:
        written, known, texts = set(), {}, []
        for document in store.documents.every(db):
            for passage in store.passages.of(db, document.id):
                texts.append(passage.text)
                for word in re.findall(r"\b[A-Za-z]{3,}\b", passage.text):
                    written.add(word.lower())
                    known.setdefault(word.lower(), word)
        _KEPT = (now, written, known, [part for text in texts for part in re.split(r"(?<=[.!?])\s+", text) if part])
    return _KEPT[1:]
