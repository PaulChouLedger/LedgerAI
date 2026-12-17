"""
rag.about -- What a document is as a whole, and which documents there are.

    about.passages(index.passages, index.files)     a passage of each long document, and one that lists them all

A passage is a few sentences of one place in a document, and the search
finds those closest to a question. A question about a document as a whole
has no such place. "What can you tell me about the documents that I have?"
was asked of the Orin NX on 14 December, with one paper of 29 pages on it:
the eight passages found were the last pages' legal notice, which has the
word "document" in every paragraph, and that is what she spoke of, for half
a minute. "How many pages does it have?" and "What are its main sections?"
had no answer anywhere: nothing the model is given says so.

So the search adds, to the passages of the documents, some that are written
here from what the index has, and finds them as it finds the others:

- of each document of LONG_FROM_PASSAGES passages or more, one that says
  what kind of file it is, how many pages it has, how it begins and what its
  headings are. A shorter document is seen nearly whole in the passages a
  question is given, and a passage about it would only be a second copy of
  its beginning, found for every question about it;
- one that lists the documents by name, each with how many pages it has and
  the heading it begins with.

**What the code counted of a document when it was read is said in both**
(`facts` of the index's `files`; rag/chats.py). A conversation exported from
a messenger has a passage about itself however short it is, which says how
many messages it has, who wrote how many, from when to when and how many in
each month, and the list says the first three of those. Asked on the Orin NX
on 15 December to summarise such a conversation, of about 1,400 messages,
she was given seven pieces of it and said there were twenty-eight: nothing
she was given said how many there are, and she counted what she saw.

**What a document is about, where it has a map** (rag/maps.py): the two or
three sentences a model wrote of the whole when the app read it through
(llm/reads.py) are said in the passage about it, after what it is. Without
a map the passage is as it was: how the document begins and its headings
say what it is about as well as they can.

They are not in the index file: the search writes them when it reads the
index, so an index that is there already has them, and they are never out
of step with it.
"""

from __future__ import annotations

import re
from pathlib import Path

from rag import chats

# A document gets a passage about itself from this many passages on: twice what a question is given
# by meaning (PASSAGES in llm/engine.py), which is about four pages.
LONG_FROM_PASSAGES = 12
# How much of a document's beginning that passage has, and of its headings, in characters.
BEGINS_CHARS = 400
HEADINGS_CHARS = 420
# How long the list of the documents may be, in characters; after that it says how many more there are.
# And how much of a document's first heading, or of its first words, the list has.
LIST_CHARS = 1600
TITLE_CHARS = 80

# What the list is found and written under, as a passage is under its file and heading.
LIST_FILE = "my documents"
LIST_HEADING = "The list of my documents"
ABOUT_HEADING = "About this document"

_KINDS = {".pdf": "a PDF", ".docx": "a Word document", ".xlsx": "an Excel workbook", ".html": "a web page",
          ".htm": "a web page"}

# A line of a contents page, which the reader can take for a heading: "3. The Evolution of ... 8".
_CONTENTS_LINE = re.compile(r"\.\.\. \d+$")


def passages(of_the_documents: list[dict], files: dict = None, maps: dict = None) -> list[dict]:
    """The passages to add to `of_the_documents` (the index's, each a {"file",
    "heading", "text", "parts"}): the list first, then one of each long
    document and of each conversation. `files` is the index's: what it keeps
    of each file by name, "facts" among it. `maps` is the map of each
    document that has one, by name (rag/maps.py). None when there is no document."""
    by_file: dict[str, list[dict]] = {}
    for passage in of_the_documents:
        by_file.setdefault(passage["file"], []).append(passage)
    if not by_file:
        return []
    counted = {file: (files or {}).get(file, {}).get("facts") or {} for file in by_file}
    return [_list(by_file, counted)] + [_about(file, its, counted[file], (maps or {}).get(file))
                                        for file, its in sorted(by_file.items())
                                        if len(its) >= LONG_FROM_PASSAGES or chats.is_one(counted[file])]


def _pages(its: list[dict]) -> int:
    """How many pages the document has; 0 for one without pages."""
    return max((part[1] or 0 for passage in its for part in passage.get("parts", ())), default=0)


def _list(by_file: dict[str, list[dict]], counted: dict) -> dict:
    """The documents by name, each with how many pages it has and what it begins with: its first
    heading, or its first words. "What can you tell me about the documents that I have?" is closer to
    this than to anything written of one document, so it has to say something of each."""
    names, size = [], 0
    for file, its in sorted(by_file.items()):
        pages = _pages(its)
        begins = its[0]["heading"] or " ".join(its[0]["text"].split())
        if len(begins) > TITLE_CHARS:
            begins = begins[:TITLE_CHARS].rsplit(" ", 1)[0] + " ..."
        if chats.is_one(counted.get(file)):
            # (who wrote how many is in the passage about it: the list is of every document)
            begins = chats.described(counted[file], whose=False)
        name = (f"{file} ({pages} pages)" if pages > 1 else file) + f": {begins}"
        if names and size + len(name) > LIST_CHARS:
            break
        names.append(name)
        size += len(name) + 2
    more = len(by_file) - len(names)
    count = "one document" if len(by_file) == 1 else f"{len(by_file)} documents"
    text = f"I have {count} on this device.\n" + "\n".join(names) + (f"\nAnd {more} more." if more else "")
    return {"file": LIST_FILE, "heading": LIST_HEADING, "text": text, "parts": []}


def _about(file: str, its: list[dict], counted: dict = None, its_map: dict = None) -> dict:
    pages = _pages(its)
    kind = _KINDS.get(Path(file).suffix.lower(), "a text file")
    conversation = chats.is_one(counted)
    if conversation:
        said = [f"{file} is one of my documents: {chats.described(counted)}."]
        if chats.by_month(counted):
            said.append(f"Messages in each month: {chats.by_month(counted)}.")
    else:
        said = [f"{file} is one of my documents: {kind}" + (f" of {pages} pages." if pages > 1 else ".")]
    # What it is about, as it was written when the document was read through.
    whole = " ".join(str((its_map or {}).get("whole") or "").split())
    if whole:
        said.append(f"What it is about: {whole}")

    begins, under = "", None
    for passage in its:
        if len(begins) > BEGINS_CHARS:
            break
        if passage["heading"] and passage["heading"] != under:
            under = passage["heading"]
            begins += under + ". "
        begins += " ".join(passage["text"].split()) + " "
    begins = begins.strip()
    if len(begins) > BEGINS_CHARS:
        begins = begins[:BEGINS_CHARS].rsplit(" ", 1)[0] + " ..."
    said.append(f"It begins: {begins}")

    headings: list[str] = []
    for passage in its:
        heading = passage["heading"]
        if conversation:
            break               # (they are its months, which are said above with their counts)
        if heading and heading not in headings and not _CONTENTS_LINE.search(heading):
            headings.append(heading)
    shown, size = [], 0
    for heading in headings:
        if shown and size + len(heading) > HEADINGS_CHARS:
            break
        shown.append(heading)
        size += len(heading) + 2
    if shown:
        said.append(("Its headings: " if len(shown) == len(headings)
                     else f"The first {len(shown)} of its {len(headings)} headings: ") + "; ".join(shown) + ".")
    return {"file": file, "heading": ABOUT_HEADING, "text": "\n".join(said), "parts": []}
