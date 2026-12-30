"""
llm.maps -- The map of a document: its parts, what each is about, and what it is about as a whole.

A passage is a few sentences of one place in a document, and a question is
given the few that are closest to it. That answers a question about one
thing. A question about a document as a whole ("Summarize my conversation
with ...", "What is this paper about?") has no such place: on the Orin NX,
15 December, a conversation of 1,400 messages was summarised from seven
pieces of it. The user, that evening: "ingestion is critical because we can
take our time there to really break down documents and get a clear
understanding to build an accurate context map to later draw from".

So when a document has been read into the index, a map is made of it and
kept beside the index, a file a document:

    {"file": "prospectus.md", "size": ..., "mtime_ns": ...,   the file it is of, as the index has it
     "passages": 31,                                          how many passages the index has of it
     "parts": [{"called": "part 1 of 5: Who we are to Fees",  the parts, in the document's order: a
                "first": 0, "last": 6,                        conversation's months, any other document
                "pages": [1, 3],                              cut where its headings change; which of its
                "about": "..."}, ...],                        passages each is, and what it is about
     "whole": "...",                                          what the document is about, in two or three sentences
     "section": "money"}                                      where in the user's library it belongs (SECTIONS)

What is counted of a document is the code's (llm/chats.py, llm/sums.py)
and is not here. The parts are the code's too: which passages go together,
and what a part is called. The sentences are a model's, written from the
part's own text (llm/reads.py): this module has no model and asks for
none, so the ingest's process can use it. A map whose "whole" is not
written yet is one that is still being made, and is not used.

Only a document of FROM_PASSAGES passages or more has one, and a
conversation exported from a messenger whatever its length: a shorter
document is seen nearly whole in the passages a question is given.

A map is of the file as it was read. When the file changes or is removed,
or the index is made another way, the map is not used any more and is
removed (`tidy`). A reset of the device erases the folder with the index.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Optional

from llm import chats

# Raised when a map is made another way, so that the maps there are are made again.
MADE_THE_WAY = 1

# A document has a map from this many passages on: as it has a passage about itself (llm/about.py).
FROM_PASSAGES = 12
# How much of a document is one part, in characters: what the model reads at once, with its
# instructions and what it writes, in a window of 4,096 tokens (llm/engine.py; 8,192 since 28 December, and a part is as it was). Text is three
# characters a token and a table of figures two, so 6,000 is 2,000 to 3,000 tokens.
PART_CHARS = 6000
# A part may begin up to this many passages before or after where the even cut falls, to begin where
# a heading does.
TO_A_HEADING = 2

# Where in the user's library a document belongs: the word that is kept, what she calls it, and
# what it holds, which the model is told when it files a document (llm/reads.py). As what he tells
# her of himself has its sections (llm/told.py); these are of papers, those of a life.
SECTIONS = [
    ("money", "Money", "bank and card statements, bills, invoices, receipts, budgets, taxes, pay, what was spent or is owed"),
    ("home", "Home", "the house or flat, rent and lease, repairs, appliances and their manuals, utilities, the car"),
    ("health", "Health", "doctors, medicines, test results, health insurance, fitness, diet"),
    ("work", "Work", "the job, a business, contracts of work, reports, research, plans and papers written for work or study"),
    ("people", "People and conversations", "messages and letters exchanged with somebody, contacts, family matters"),
    ("travel", "Travel", "trips, tickets, bookings, itineraries"),
    ("papers", "Papers and IDs", "passports, licences, certificates, policies, warranties, official letters"),
    ("other", "Other", "anything else"),
]
OTHER = "other"


def maps_dir(data_dir: Path) -> Path:
    return Path(data_dir) / "embeddings" / "maps"


def as_they_are(data_dir: Path) -> tuple:
    """What the maps on disk are like now, for whoever has read them to tell whether one was
    written or removed since: of each its file's name, number, size and time. (Not the folder's
    time: two maps written within one tick of the disk's clock leave it as it was. A map is
    written beside itself and put in place, so each writing is another file.)"""
    found = []
    try:
        with os.scandir(maps_dir(data_dir)) as entries:
            for entry in entries:
                if entry.name.endswith(".json") and entry.name != NOTE:
                    about = entry.stat()
                    found.append((entry.name, about.st_ino, about.st_size, about.st_mtime_ns))
    except OSError:
        return ()
    return tuple(sorted(found))


def map_file(data_dir: Path, name: str) -> Path:
    """Where the map of the document `name` is kept. Not under its name: a file's name may have
    anything in it."""
    return maps_dir(data_dir) / (hashlib.sha256(name.encode("utf-8")).hexdigest()[:24] + ".json")


def wanted(files: dict, passages: list) -> dict:
    """The documents that are to have a map, of the index's `files` and `passages`: name -> how many
    passages it has."""
    count: dict = {}
    for passage in passages:
        count[passage["file"]] = count.get(passage["file"], 0) + 1
    return {name: count[name] for name in sorted(count)
            if "error" not in files.get(name, {})
            and (count[name] >= FROM_PASSAGES or chats.is_one(files.get(name, {}).get("facts")))}


def parts_of(its: list, conversation: bool = False) -> list:
    """The parts of a document whose passages, in its order, are `its` (the index's: each a
    {"heading", "text", "parts"}): each a {"called", "first", "last", "pages"}, `first` and `last` the
    numbers of its passages in `its`, from 0.

    A conversation's parts are its months, a month that is too long for one part in as many of the
    same length as it takes. Any other document is cut into parts of the same length, as many as it
    takes, each beginning where a heading does when one begins near there."""
    if not its:
        return []
    sizes = [len(passage["text"]) + 1 for passage in its]
    if conversation:
        runs, begins = [], 0
        for number in range(1, len(its) + 1):
            if number == len(its) or its[number]["heading"] != its[begins]["heading"]:
                runs.append((begins, number - 1))
                begins = number
    else:
        runs = [(0, len(its) - 1)]

    cut = []
    for first, last in runs:
        pieces = _evenly(sizes[first:last + 1])
        if not conversation:
            pieces = _at_headings(pieces, [passage["heading"] for passage in its[first:last + 1]])
        for number, (begins, ends) in enumerate(pieces, 1):
            of = f"part {number} of {len(pieces)}"
            under = its[first]["heading"] if conversation else _headings(its[first + begins:first + ends + 1])
            if conversation:
                called = (under or "the conversation") + (f", {of}" if len(pieces) > 1 else "")
            else:
                called = of + (f": {under}" if under else "")
            cut.append({"called": called, "first": first + begins, "last": first + ends,
                        "pages": _pages(its[first + begins:first + ends + 1])})
    return cut


def _evenly(sizes: list) -> list:
    """(first, last) of each of as many pieces of about the same length as it takes for none to be
    longer than a part, of passages of these `sizes`."""
    total = sum(sizes)
    pieces = max(1, -(-total // PART_CHARS))
    belongs, at = [], 0
    for size in sizes:
        belongs.append(min(pieces - 1, at * pieces // max(total, 1)))
        at += size
    cut, begins = [], 0
    for number in range(1, len(sizes) + 1):
        if number == len(sizes) or belongs[number] != belongs[begins]:
            cut.append((begins, number - 1))
            begins = number
    return cut


def _at_headings(pieces: list, headings: list) -> list:
    """`pieces` with each one's beginning moved to where a heading begins, when one does within
    TO_A_HEADING passages of it."""
    begins = [0]
    for first, _last in pieces[1:]:
        near = [number for number in range(first - TO_A_HEADING, first + TO_A_HEADING + 1)
                if begins[-1] < number < len(headings) and headings[number] != headings[number - 1]]
        begins.append(min(near, key=lambda number: abs(number - first)) if near else max(first, begins[-1] + 1))
    ends = [following - 1 for following in begins[1:]] + [len(headings) - 1]
    return [(first, last) for first, last in zip(begins, ends) if first <= last]


def _headings(its: list) -> str:
    """What a part is called by: the heading it begins under, and the one it ends under when that
    is another."""
    first = next((passage["heading"] for passage in its if passage["heading"]), "")
    last = next((passage["heading"] for passage in reversed(its) if passage["heading"]), "")
    return first if last == first else f"{first} to {last}"


def _pages(its: list) -> Optional[list]:
    """The first and the last page the passages `its` stand on; None of a document without pages."""
    pages = [part[1] for passage in its for part in passage.get("parts", ()) if len(part) > 1 and part[1]]
    return [min(pages), max(pages)] if pages else None


def text_of(its: list, part: dict, conversation: bool = False) -> str:
    """The text of `part` of the document whose passages are `its`, as a model is given it: each
    heading once, where it begins, and under it what stands there. A conversation's messages say
    their own day, and its months are what its parts are called."""
    lines, under = [], None
    for passage in its[part["first"]:part["last"] + 1]:
        if not conversation and passage["heading"] and passage["heading"] != under:
            under = passage["heading"]
            lines.append(f"## {under}")
        lines.append(passage["text"])
    return "\n".join(lines)


def _way(about: dict):
    # A sheet's labels can change without changing its bytes or passage count.
    # Use the layout actually in the index, even during an upgrade or rollback.
    layout = (about.get("facts") or {}).get("sheet_layout")
    return f"{MADE_THE_WAY}:sheet:{layout}" if layout else MADE_THE_WAY


def new(name: str, about: dict, its: list, conversation: bool = False) -> dict:
    """A map of the document `name`, which is `about` in the index's files and has the passages
    `its`, with its parts cut and nothing written yet."""
    return {"made_the_way": _way(about), "file": name, "size": about.get("size"), "mtime_ns": about.get("mtime_ns"),
            "passages": len(its), "parts": [{**part, "about": None} for part in parts_of(its, conversation)],
            "whole": None, "section": None}


def is_made(made: Optional[dict]) -> bool:
    """Whether the map is written to its end: what the whole is about is the last thing written."""
    return bool(made) and isinstance(made.get("whole"), str)


def load(data_dir: Path, name: str, about: dict, passages: int) -> Optional[dict]:
    """The map of the document `name`, made or still being made, when it is of the file as the
    index has it (`about`, and `passages` of it); None when there is none, or it is of another."""
    try:
        made = json.loads(map_file(data_dir, name).read_text(encoding="utf-8"))
        if (made["made_the_way"] == _way(about) and made["file"] == name and made["passages"] == passages
                and all(made[key] == about.get(key) for key in ("size", "mtime_ns"))
                and isinstance(made["parts"], list) and made["parts"]
                and made["parts"][0]["first"] == 0 and made["parts"][-1]["last"] == passages - 1):
            return made
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        pass
    return None


def save(data_dir: Path, made: dict) -> None:
    """Keep the map, as it is now: beside itself and then put in place, so that whoever reads it
    finds the one before or this one."""
    file = map_file(data_dir, made["file"])
    file.parent.mkdir(parents=True, exist_ok=True)
    beside = file.with_name(file.name + ".part")
    beside.write_text(json.dumps(made, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(beside, file)


def carried(data_dir: Path, files: dict, passages: list) -> int:
    """Give the map of a document that was moved to another folder or renamed to the name it has now:
    one kept under a name the index no longer has, of a document of the same size, written at the same
    moment and of as many passages, that has none (a move keeps when a file was written, and the ingest
    keeps all else that was made of it: ingest/queue.py). Reading a long one through again took the Orin
    NX fourteen minutes. How many were."""
    count = wanted(files, passages)
    kept_as = {map_file(data_dir, name).name for name in count}
    try:
        orphans = [file for file in maps_dir(data_dir).iterdir()
                   if file.suffix == ".json" and file.name != NOTE and file.name not in kept_as]
    except OSError:
        return 0
    if not orphans:
        return 0
    lacking = [name for name in count if load(data_dir, name, files[name], count[name]) is None]
    moved = 0
    for file in orphans:
        try:
            was = json.loads(file.read_text(encoding="utf-8"))
            if was["file"] in files:
                continue
            same = [name for name in lacking if was["made_the_way"] == _way(files[name]) and count[name] == was["passages"]
                    and (files[name].get("size"), files[name].get("mtime_ns")) == (was["size"], was["mtime_ns"])]
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue
        if len(same) != 1:
            continue
        save(data_dir, {**was, "file": same[0]})
        lacking.remove(same[0])
        try:
            file.unlink()
        except OSError:
            pass
        moved += 1
    return moved


def made(data_dir: Path, files: dict, passages: list) -> dict:
    """The maps that are written to their end, of the documents the index has as they are: name -> map."""
    carried(data_dir, files, passages)
    found = {}
    for name, count in wanted(files, passages).items():
        one = load(data_dir, name, files[name], count)
        if is_made(one):
            found[name] = one
    return found


def missing(data_dir: Path, files: dict, passages: list) -> list:
    """The documents that are to have a map and have none that is written to its end, by name."""
    there = made(data_dir, files, passages)
    return [name for name in wanted(files, passages) if name not in there]


def tidy(data_dir: Path, files: dict, passages: list) -> int:
    """Remove the maps of documents that are gone, have changed or are not to have one. How many."""
    carried(data_dir, files, passages)
    count = wanted(files, passages)
    keep = {map_file(data_dir, name).name for name in count if load(data_dir, name, files[name], count[name])}
    gone = 0
    try:
        there = sorted(maps_dir(data_dir).iterdir())
    except OSError:
        return 0
    for file in there:
        if file.name not in keep and file.name != NOTE:
            try:
                file.unlink()
                gone += 1
            except OSError:
                pass
    return gone


# ----- How far the reading is, for whoever lists the documents -----

# The app notes here, while it reads documents through, how far it is with each and when each will
# be ready: the upload page lists the documents in a thread that knows nothing of the model.
NOTE = "reading_through.json"


def note_file(data_dir: Path) -> Path:
    return maps_dir(data_dir) / NOTE


def note(data_dir: Path, of_each: Optional[dict]) -> None:
    """Note `of_each`: name -> {"read_through": from 0 to 1, "ready_in_s": seconds or None}. None:
    nothing is being read through, and the note is removed. A note that cannot be written is not."""
    file = note_file(data_dir)
    try:
        if of_each is None:
            file.unlink()
            return
        file.parent.mkdir(parents=True, exist_ok=True)
        beside = file.with_name(file.name + ".part")
        beside.write_text(json.dumps(of_each, ensure_ascii=False), encoding="utf-8")
        os.replace(beside, file)
    except OSError:
        pass


def noted(data_dir: Path) -> dict:
    """The note as it is: name -> {"read_through", "ready_in_s"}; {} when there is none."""
    try:
        of_each = json.loads(note_file(data_dir).read_text(encoding="utf-8"))
        return {name: one for name, one in of_each.items()
                if isinstance(one, dict) and isinstance(one.get("read_through"), (int, float))}
    except (OSError, ValueError, AttributeError):
        return {}
