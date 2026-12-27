"""
llm.about -- What a document is as a whole, and which documents there are.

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
(`counted` of the ingest's files; llm/chats.py). A conversation exported from
a messenger has a passage about itself however short it is, which says how
many messages it has, who wrote how many, from when to when and how many in
each month, and the list says the first three of those. Asked on the Orin NX
on 15 December to summarise such a conversation, of about 1,400 messages,
she was given seven pieces of it and said there were twenty-eight: nothing
she was given said how many there are, and she counted what she saw.

**What a document is about, where it has a map** (llm/maps.py): the two or
three sentences a model wrote of the whole when the app read it through
(llm/reads.py) are said in the passage about it, after what it is. Without
a map the passage is as it was: how the document begins and its headings
say what it is about as well as they can.

**The whole of a document in short, where it has a map** (`in_short`): what
it is about and then the notes on its parts, in the document's order. It is
what a question for the whole of that document is given, in place of the
passages that score best (llm/engine.py, THE_WHOLE_OF_IT). The Orin NX, 17
December: "Summarize the conversation with ...", of 1,412 messages in 35
parts that had been read through a minute before, was given seven pieces of
it, some 45 messages, and nothing of its map; the user: "answer provided
incomplete, looks like it oncly focused on the first few chats of the
conversation". It is not found by the search: the engine asks for it.

**The list says of each document what it is as a whole**: of one with a map
what the map says it is about, of a workbook its sheets, of any other the
heading it begins with. Until 17 December it had each document's first
heading and nothing more, and a workbook of three sheets, each a time of
its own, was spoken of as its first sheet's alone (the Orin NX; the user:
"thats not accurate").

They are not in the index file: the search writes them when it reads the
index, so an index that is there already has them, and they are never out
of step with it.
"""

from __future__ import annotations

import re
from pathlib import Path

from llm import chats

# A document gets a passage about itself from this many passages on: twice what a question is given
# by meaning (PASSAGES in llm/engine.py), which is about four pages.
LONG_FROM_PASSAGES = 12
# How much of a document's beginning that passage has, and of its headings, in characters.
BEGINS_CHARS = 400
HEADINGS_CHARS = 420
# How long the list of the documents may be, in characters; after that it says how many more there are.
# And how much of a document's first heading, or of its first words, the list has.
# With few documents each has more room than that: what is left of the list's length, shared out.
LIST_CHARS = 1600
TITLE_CHARS = 80

# The list names a workbook's columns after its sheets, where they fit in its room: of three sheets named
# for their months, "Summarize all my documents." was answered "an Excel file with monthly summaries",
# and nothing of what the rows were (tools/simulate/whole 13.1, 19 December). A row is read as
# "Item: ...; Qty: ...; Total: ...". False: its sheets alone.
WORKBOOK_COLUMNS = True
_COLUMN = re.compile(r"(?:^|; )([^:;\n]{1,40}): ", re.MULTILINE)

# What the list is found and written under, as a passage is under its file and heading.
LIST_FILE = "my documents"
LIST_HEADING = "The list of my documents"
ABOUT_HEADING = "About this document"
# ... and the whole of a document in short, from its map.
WHOLE_HEADING = "what it says from its beginning to its end, part by part"

_KINDS = {".pdf": "a PDF", ".docx": "a Word document", ".xlsx": "an Excel workbook", ".html": "a web page",
          ".htm": "a web page", ".jpg": "a picture", ".jpeg": "a picture", ".png": "a picture", ".webp": "a picture"}

# A line of a contents page, which the reader can take for a heading: "3. The Evolution of ... 8".
_CONTENTS_LINE = re.compile(r"\.\.\. \d+$")


def passages(of_the_documents: list[dict], files: dict = None, maps: dict = None) -> list[dict]:
    """The passages to add to `of_the_documents` (the index's, each a {"file",
    "heading", "text", "parts"}): the list first, then one of each long
    document and of each conversation. `files` is the index's: what it keeps
    of each file by name, "facts" among it. `maps` is the map of each
    document that has one, by name (llm/maps.py). None when there is no document."""
    by_file: dict[str, list[dict]] = {}
    for passage in of_the_documents:
        by_file.setdefault(passage["file"], []).append(passage)
    if not by_file:
        return []
    counted = {file: (files or {}).get(file, {}).get("facts") or {} for file in by_file}
    return [_list(by_file, counted, maps or {})] + [_about(file, its, counted[file], (maps or {}).get(file))
                                        for file, its in sorted(by_file.items())
                                        if len(its) >= LONG_FROM_PASSAGES or chats.is_one(counted[file])] \
        + _folders(by_file, counted, maps or {})


# What a folder's passage is found and written under: "the folder Car/Engine", which no document's path
# begins with. And how long it may be, in characters; after that it says how many more documents there are
# (its folders have half of it, and then how many more folders there are). A folder's passage is embedded under
# its whole name, which may have a dot ("Client v1.2"), and not under a file's name without its type.
FOLDER_FILE = "the folder "
FOLDER_CHARS = 900


def _folders(by_file: dict[str, list[dict]], counted: dict, maps: dict) -> list[dict]:
    """A passage of each folder the documents are in, at any depth: how many documents are under
    it, its folders with how many are under each, and its own documents, each with what it is, as
    the list says it. None of a device whose documents are all at the top."""
    own: dict[str, list[str]] = {}
    under: dict[str, set] = {}
    many: dict[str, int] = {}
    for file in sorted(by_file):
        parts = file.split("/")
        for depth in range(1, len(parts)):
            folder = "/".join(parts[:depth])
            many[folder] = many.get(folder, 0) + 1
            if depth == len(parts) - 1:
                own.setdefault(folder, []).append(file)
            else:
                under.setdefault(folder, set()).add("/".join(parts[:depth + 1]))
    made = []
    for folder in sorted(many):
        said = [f"{folder} is a folder of my documents, with {_documents(many[folder])} in it."]
        subs = sorted(under.get(folder, ()))
        named = [f"{sub.rsplit('/', 1)[1]} ({_documents(many[sub])})" for sub in subs]
        while len(named) > 1 and len("; ".join(named)) > FOLDER_CHARS // 2:
            named.pop()
        if subs:
            said.append("Its folders: " + "; ".join(named)
                        + (f"; and {len(subs) - len(named)} more folders." if len(named) < len(subs) else "."))
        its = own.get(folder, [])
        size, shown = sum(map(len, said)), 0
        room = max(TITLE_CHARS, FOLDER_CHARS // max(len(its), 1) - 20)
        for file in its:
            line = f"{file.rsplit('/', 1)[1]}: {_what_it_is(file, by_file[file], counted.get(file), maps.get(file), room)}"
            if shown and size + len(line) > FOLDER_CHARS:
                break
            said.append(line)
            size, shown = size + len(line), shown + 1
        if shown < len(its):
            said.append(f"And {len(its) - shown} more documents.")
        made.append({"file": FOLDER_FILE + folder, "heading": ABOUT_HEADING, "text": "\n".join(said), "parts": []})
    return made


def _documents(many: int) -> str:
    return f"{many} document" + "s" * (many != 1)


def _pages(its: list[dict]) -> int:
    """How many pages the document has; 0 for one without pages."""
    return max((part[1] or 0 for passage in its for part in passage.get("parts", ())), default=0)


def _list(by_file: dict[str, list[dict]], counted: dict, maps: dict = None) -> dict:
    """The documents by name, each with how many pages it has and what it is: what its map says it
    is about, a workbook's sheets, or what it begins with (its first heading, or its first words).
    "What can you tell me about the documents that I have?" is closer to this than to anything
    written of one document, so it has to say something of each."""
    names, size = [], 0
    for file, its in sorted(by_file.items()):
        pages = _pages(its)
        room = max(TITLE_CHARS, LIST_CHARS // len(by_file) - len(file) - 16)
        name = (f"{file} ({pages} pages)" if pages > 1 else file) + f": {_what_it_is(file, its, counted.get(file), (maps or {}).get(file), room)}"
        if names and size + len(name) > LIST_CHARS:
            break
        names.append(name)
        size += len(name) + 2
    more = len(by_file) - len(names)
    count = "one document" if len(by_file) == 1 else f"{len(by_file)} documents"
    text = f"I have {count} on this device.\n" + "\n".join(names) + (f"\nAnd {more} more." if more else "")
    return {"file": LIST_FILE, "heading": LIST_HEADING, "text": text, "parts": []}


def _what_it_is(file: str, its: list[dict], counted: dict, its_map: dict, room: int) -> str:
    """What the list says of one document, in `room` characters or about that."""
    whole = " ".join(str((its_map or {}).get("whole") or "").split())
    if chats.is_one(counted):
        # (who wrote how many is in the passage about it: the list is of every document)
        what = chats.described(counted, whose=False)
        return f"{what}. {_as_far_as(whole, room - len(what))}" if whole and room - len(what) > TITLE_CHARS else what
    if whole:
        return _as_far_as(whole, room)
    headings = []
    for passage in its:
        if passage["heading"] and passage["heading"] not in headings:
            headings.append(passage["heading"])
    if Path(file).suffix.lower() == ".xlsx" and len(headings) > 1:
        # a workbook's sheets are of one rank: its first is not what the workbook is
        shown = [headings[0]]
        for heading in headings[1:]:
            if len("; ".join([*shown, heading])) > room - 12:
                break
            shown.append(heading)
        return _with_columns(("its sheets: " if len(shown) == len(headings) else f"the first {len(shown)} of its {len(headings)} sheets: ")
                             + "; ".join(shown), its, room)
    begins = its[0]["heading"] or " ".join(its[0]["text"].split())
    begins = begins if len(begins) <= TITLE_CHARS else begins[:TITLE_CHARS].rsplit(" ", 1)[0] + " ..."
    return _with_columns(begins, its, room) if Path(file).suffix.lower() == ".xlsx" else begins


def _with_columns(what: str, its: list[dict], room: int) -> str:
    """What the list says of a workbook, and its columns after it where they fit in `room` (WORKBOOK_COLUMNS)."""
    columns = list(dict.fromkeys(column.strip() for passage in its for column in _COLUMN.findall(passage["text"])))
    with_them = f"{what}; its columns: {', '.join(columns)}"
    return with_them if WORKBOOK_COLUMNS and columns and len(with_them) <= room else what


_SENTENCE_ENDS = re.compile(r"(?<=[.!?])\s+")
# How a note on a part begins when the model writes what kind of thing the part is before what it is
# about ("This part records a July 2025 conversation between ... and ... about the mooring."): left
# out of a note that has to be shortened, where every part's would say it again.
_LEAD_IN = re.compile(r"^This (?:part|section|document|conversation|chapter)\b[^.!?]*?\b(?:about|regarding|concerning)\s+",
                      re.IGNORECASE)


def _as_far_as(text: str, chars: int) -> str:
    """`text` in `chars` characters or fewer: its first sentences, as many as fit, and when the first
    alone is longer, that one cut at a word."""
    if len(text) <= chars:
        return text
    kept = ""
    for sentence in _SENTENCE_ENDS.split(text):
        if len(kept) + len(sentence) + 1 > chars:
            break
        kept = f"{kept} {sentence}".strip()
    return kept or text[:max(chars - 4, 1)].rsplit(" ", 1)[0].rstrip(",;:") + " ..."


def in_short(its_map: dict, chars: int, said: str = "") -> str:
    """The whole of the document `its_map` is of, as a question for the whole of it is given it: what
    it is about, and then each part's name and the notes on it, in the document's order, in `chars`
    characters or about that.

    Notes that do not fit whole are shortened alike, each to its first sentences: a note says first
    what its part is mostly about and then what happened once in it (llm/reads.py), so what is lost
    last of every part is what it is about. A short note is left whole and the room it leaves goes
    to the longer ones. The part whose name `said` has (a conversation's parts are its months:
    "What did we write about in March?") keeps its notes whole."""
    lines = []
    whole = " ".join(str(its_map.get("whole") or "").split())
    if whole:
        lines.append(f"What it is about: {whole}")
    parts = [(part["called"], " ".join(str(part.get("about") or "").split())) for part in its_map.get("parts", ())]
    parts = [(called, notes) for called, notes in parts if notes]
    room = chars - sum(map(len, lines)) - sum(len(called) + 3 for called, _notes in parts)
    if sum(len(notes) for _called, notes in parts) > room:
        named = [bool(said) and _names_it(said, called) for called, _notes in parts]
        if sum(len(notes) for (_called, notes), is_named in zip(parts, named) if is_named) > room / 2:
            named = [False] * len(parts)        # (it names most of them: none is kept whole for that)
        room -= sum(len(notes) for (_called, notes), is_named in zip(parts, named) if is_named)
        # the room is shared out from the shortest note on: one that needs less leaves the rest to the others
        share, left = {}, sum(1 for is_named in named if not is_named)
        for number in sorted((number for number in range(len(parts)) if not named[number]), key=lambda number: len(parts[number][1])):
            share[number] = min(len(parts[number][1]), max(room // left, 0))
            room -= share[number]
            left -= 1
        parts = [(called, notes if named[number] or share[number] >= len(notes)
                  else _as_far_as(_with_a_capital(_LEAD_IN.sub("", notes)), share[number]))
                 for number, (called, notes) in enumerate(parts)]
    return "\n".join(lines + [f"{called}: {notes}" for called, notes in parts])


_MONTH = re.compile(r"^(January|February|March|April|May|June|July|August|September|October|November|December) (\d{4})\b")


def _names_it(said: str, called: str) -> bool:
    """Whether `said` names the part that is `called` so: a conversation's month, by its name, and
    by its year too when `said` has a year."""
    month = _MONTH.match(called)
    if not month or not re.search(rf"\b{month.group(1)}\b", said, re.IGNORECASE):
        return False
    years = re.findall(r"\b(?:19|20)\d{2}\b", said)
    return not years or month.group(2) in years


def _with_a_capital(text: str) -> str:
    return text[:1].upper() + text[1:]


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
