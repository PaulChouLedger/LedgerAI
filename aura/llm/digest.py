"""
llm.digest -- The summary report: what she writes of his documents as a whole, in her own time.

The user, 19 December: "Report option toggle: build summary of documents
ingested overnight while not in use. User can set schedule. ... After all
documents are ingested, model gets a general sense of what they are about and
builds the summary accordingly ... Summary available in dashboard."

On the page and the face it is a "summary report"; in the code a digest,
because "report" is already the problem report sent by Telegram
(device/report.py).

This module keeps the summaries and says when one is due. Each is a folder of
data/digests/ with one file, digest.json, so a reset takes it with the rest of
data/ (boot/reset.py keeps nothing of it). The upload page's server lists them
and gives one to a browser that was let in (device/upload.py); what she writes
is plain text, and the page puts it in as text.

    emits:   nothing yet
    listens: nothing yet

The writing itself, and the job that begins it when the hours have come and
nobody speaks to her, rest on the documents' maps, which move with the
deletion of aura/rag/; they come after it.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import threading
from datetime import datetime
from pathlib import Path
from typing import Optional

FOLDER = "digests"
FILE = "digest.json"
NOT_NOW = "not_now.json"    # the documents he said no new summary was wanted for
ASKED_ALOUD = "asked_aloud.json"    # the documents she asked him aloud about a new summary for
WANTED = "wanted.json"      # he asked for a new one (the page, or a spoken yes), and it is not begun yet
KEPT = 10                   # the newest that are kept; an older one goes when another is ready

WRITING, READY, STOPPED, FAILED = "writing", "ready", "stopped", "failed"
STATES = (WRITING, READY, STOPPED, FAILED)

# The hours a summary may be written in, by the board's zone, on a new device and after a reset:
# his "overnight".
FROM_HOUR, TO_HOUR = 1, 6

_NAMED = re.compile(r"\d{4}-\d{2}-\d{2}_\d{4}(_\d{1,3})?")


def folder(data_dir: Path) -> Path:
    return Path(data_dir) / FOLDER


def in_hours(hour: int, from_hour: int, to_hour: int) -> bool:
    """Whether `hour` (0-23) is within the hours from `from_hour` up to, not including, `to_hour`.
    The hours may run past midnight (22 to 6). The same hour twice is the whole day."""
    if from_hour == to_hour:
        return True
    if from_hour < to_hour:
        return from_hour <= hour < to_hour
    return hour >= from_hour or hour < to_hour


def hours_problem(value) -> str:
    """Why `value` is not an hour of the schedule, or "" when it is one."""
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 23:
        return "an hour is a whole number from 0 to 23"
    return ""


def in_folder(name: str, folder: str) -> bool:
    """Whether a document's path is in `folder` or a folder under it. "" is every document."""
    folder = folder or ""
    if not folder:
        return True
    return name.startswith(folder + "/")


def documents_in(input_dir: Path, of: str = "") -> list[dict]:
    """The documents as they are in the folder now, by name, size and time: what a summary is
    made of, and how it is told whether they have changed since. A name is the path in the
    input folder. `of` is a folder, with its folders under it; "" is every document."""
    found = []
    root = Path(input_dir)
    waiting = [root]
    while waiting:
        at = waiting.pop()
        try:
            entries = list(os.scandir(at))
        except OSError:
            continue
        for entry in entries:
            if entry.name.startswith("."):
                continue
            try:
                about = entry.stat(follow_symlinks=False)
                is_dir = entry.is_dir(follow_symlinks=False)
            except OSError:
                continue
            if is_dir:
                waiting.append(Path(entry.path))
                continue
            if not entry.is_file(follow_symlinks=False):
                continue
            name = Path(entry.path).relative_to(root).as_posix()
            if not in_folder(name, of):
                continue
            found.append({"name": name, "size": about.st_size, "time": int(about.st_mtime)})
    found.sort(key=lambda one: one["name"])
    return found


class Digests:
    """The summaries in one folder, newest first. Safe to use from the server's threads and the
    job's at once."""

    def __init__(self, at: Path) -> None:
        self.at = Path(at)
        self._lock = threading.Lock()

    # ----- Read -----

    def _ids(self) -> list[str]:
        try:
            names = [path.name for path in self.at.iterdir() if path.is_dir() and _NAMED.fullmatch(path.name)]
        except OSError:
            return []
        return sorted(names, reverse=True)

    def _read(self, id: str) -> Optional[dict]:
        if not _NAMED.fullmatch(id or ""):
            return None
        try:
            with open(self.at / id / FILE) as f:
                kept = json.load(f)
        except (OSError, ValueError):
            return None
        return {**kept, "id": id} if isinstance(kept, dict) else None

    def every(self) -> list[dict]:
        """Every summary there is, newest first, whole."""
        with self._lock:
            return [kept for kept in map(self._read, self._ids()) if kept is not None]

    def one(self, id: str) -> Optional[dict]:
        with self._lock:
            return self._read(id)

    def writing(self) -> Optional[dict]:
        """The one that is being written, or was cut short and goes on, if there is one."""
        return next((kept for kept in self.every() if kept.get("state") in (WRITING, STOPPED)), None)

    def asks(self, documents_now: list[dict]) -> bool:
        """Whether he is to be asked if a new summary is wanted: the documents changed after the
        newest one was made, nothing is being written, and he has not said "not now" to them as they
        are. (The user, 19 December: a summary is not written again by itself when the documents
        change; he is asked.) Before the first summary nothing is asked: the schedule writes it."""
        made_of = self.last_made_of()
        if made_of is None or self.writing() is not None or self.wanted():
            return False
        if not changed_since({"documents": made_of}, documents_now):
            return False
        said_no_to = self._load(NOT_NOW)
        return said_no_to is None or changed_since({"documents": said_no_to}, documents_now)

    def not_now(self, documents_now: list[dict]) -> None:
        """He wants no new summary of the documents as they are: he is asked again when they change."""
        self._save(NOT_NOW, list(documents_now))

    def to_ask(self, documents_now: list[dict]) -> bool:
        """Whether she is to ask him aloud for a new one: he is to be asked (`asks`), and she has not
        asked of the documents as they are (`asked_aloud`). Read by the conversation, at a start too."""
        if not self.asks(documents_now):
            return False
        asked = self._load(ASKED_ALOUD)
        return asked is None or changed_since({"documents": asked}, documents_now)

    def asked_aloud(self, documents_now: list[dict]) -> None:
        """She asked him aloud of the documents as they are: not again until they change."""
        self._save(ASKED_ALOUD, list(documents_now))

    def want(self, now: Optional[datetime] = None, folder: str = "") -> None:
        """He asked for a new one: nothing is asked of him until it is begun and done (Aura UI).
        `folder` is the one he asked a report of; "" is every document."""
        self._save(WANTED, {"at": (now or datetime.now()).isoformat(timespec="seconds"),
                            "folder": folder or ""})

    def wanted(self) -> bool:
        return self._load(WANTED) is not None

    def wanted_folder(self) -> str:
        """The folder of the summary he asked for, or "" for every document."""
        kept = self._load(WANTED)
        if isinstance(kept, dict):
            folder = kept.get("folder") or ""
            return folder if isinstance(folder, str) else ""
        return ""

    def unwant(self) -> None:
        with self._lock:
            try:
                (self.at / WANTED).unlink()
            except OSError:
                pass

    def unopened(self) -> Optional[str]:
        """The newest summary if it is ready and has not been opened on the page."""
        newest = next((kept for kept in self.every() if kept.get("state") == READY), None)
        return newest["id"] if newest and not newest.get("seen") else None

    def to_say(self) -> Optional[str]:
        """The newest summary if it is ready, not opened and not yet said to be ready aloud: what the
        conversation says at its next greeting, a start's included, and then marks (`said`)."""
        id = self.unopened()
        return id if id and not (self.one(id) or {}).get("said_aloud") else None

    def seen(self, id: str) -> None:
        """It was opened on the page."""
        self._mark(id, "seen")

    def said(self, id: str) -> None:
        """She said aloud that it is ready."""
        self._mark(id, "said_aloud")

    def _mark(self, id: str, what: str) -> None:
        try:
            kept = self.one(id)
            if kept is not None and kept.get("state") == READY and not kept.get(what):
                self.update(id, **{what: True})
        except (KeyError, OSError):
            pass

    def _load(self, name: str):
        with self._lock:
            try:
                with open(self.at / name) as f:
                    return json.load(f)
            except (OSError, ValueError):
                return None

    def _save(self, name: str, value) -> None:
        with self._lock:
            self.at.mkdir(parents=True, exist_ok=True)
            being_written = self.at / (name + ".new")
            with open(being_written, "w") as f:
                json.dump(value, f)
            os.replace(being_written, self.at / name)

    def last_made_of(self) -> Optional[list]:
        """The documents the newest finished summary of all of them was made of, or None when there is none.
        A folder's report is not that: overnight still asks of every document."""
        ready = next((kept for kept in self.every()
                      if kept.get("state") == READY and not (kept.get("folder") or "")), None)
        return ready.get("documents") if ready else None

    # ----- Write -----

    def begin(self, documents: list[dict], now: Optional[datetime] = None, folder: str = "") -> str:
        """A new summary, of these documents, being written from now. Its id.
        `folder` is the one it is of; "" is every document."""
        now = now or datetime.now()
        with self._lock:
            id = base = now.strftime("%Y-%m-%d_%H%M")
            n = 1
            while (self.at / id).exists():
                n += 1
                id = f"{base}_{n}"
            (self.at / id).mkdir(parents=True)
            self._write(id, {"state": WRITING, "began": now.isoformat(timespec="minutes"),
                             "documents": list(documents), "sections": [], "folder": folder or ""})
        return id

    def update(self, id: str, **fields) -> dict:
        """Change what is kept of one: its state, its sections, what it found. The whole of it."""
        with self._lock:
            kept = self._read(id)
            if kept is None:
                raise KeyError(id)
            if "state" in fields and fields["state"] not in STATES:
                raise ValueError(f"no such state: {fields['state']}")
            kept.update(fields)
            kept.pop("id", None)
            self._write(id, kept)
            if kept.get("state") == READY:
                self._trim()
            return {**kept, "id": id}

    def remove(self, id: str) -> bool:
        """Take one away. Whether it was there."""
        with self._lock:
            if not _NAMED.fullmatch(id or "") or not (self.at / id).is_dir():
                return False
            shutil.rmtree(self.at / id)
            return True

    def _write(self, id: str, kept: dict) -> None:
        # Beside the file and then in its place, so a browser never reads half of it.
        path = self.at / id / FILE
        being_written = path.with_name(FILE + ".new")
        with open(being_written, "w") as f:
            json.dump(kept, f, indent=1)
        os.replace(being_written, path)

    def _trim(self) -> None:
        """The newest KEPT that are finished are kept; one that is being written is never taken."""
        finished = [id for id in self._ids() if (self._read(id) or {}).get("state") in (READY, FAILED)]
        for id in finished[KEPT:]:
            shutil.rmtree(self.at / id, ignore_errors=True)


def changed_since(kept: dict, documents_now: list[dict]) -> bool:
    """Whether a document was added, removed or changed after the summary was begun."""
    return {(d.get("name"), d.get("size"), d.get("time")) for d in kept.get("documents") or []} != \
        {(d["name"], d["size"], d["time"]) for d in documents_now}


def as_row(kept: dict, documents_now: list[dict]) -> dict:
    """What the page's list of summaries has of one: no word of what she wrote."""
    row = {"id": kept["id"], "state": kept.get("state"), "began": kept.get("began"),
           "made": kept.get("made"), "documents": len(kept.get("documents") or []),
           "changed_since": changed_since(kept, documents_now), "kind": kept.get("kind") or "",
           "title": kept.get("title") or "", "folder": kept.get("folder") or "",
           "asked_now": bool(kept.get("asked_now"))}
    if kept.get("state") == READY and not kept.get("seen"):
        row["unread"] = True
    if kept.get("state") == FAILED:
        row["why"] = kept.get("why") or ""
    if kept.get("state") in (WRITING, STOPPED):
        row["step"], row["done"] = kept.get("step") or "", int(kept.get("done") or 0)
    return row


def as_read(kept: dict) -> dict:
    """What the page a summary is read on is given: the sections, as plain text."""
    return {"id": kept["id"], "state": kept.get("state"), "made": kept.get("made"), "kind": kept.get("kind") or "",
            "title": kept.get("title") or "", "folder": kept.get("folder") or "",
            "documents": [d.get("name") for d in kept.get("documents") or []],
            "sections": [{"title": str(s.get("title", "")), "text": str(s.get("text", ""))}
                         for s in kept.get("sections") or [] if isinstance(s, dict)],
            "left_out": int(kept.get("left_out") or 0)}
