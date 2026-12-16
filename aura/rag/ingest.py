#!/usr/bin/env python3
"""
rag.ingest -- Keeps the index in step with the user's files.

Run by aura-ingest.service, on its own, so that documents are indexed
whether or not the app is running:

    python3 aura/rag/ingest.py

Every POLL_S seconds it looks at data/input/ and makes the index
(rag/index.py) match it: a new file is read, cut into passages
(rag/documents.py) and embedded; a changed file is read again; a file that
was deleted is forgotten, with its passages. The app's search reads the
index again whenever it has changed.

A file is read once it has stayed the same from one look to the next, so
one that is still being written is left alone until it is whole. A file
nothing can be made of (a PDF that needs a password, a kind that is not read) is noted in
the index with the reason, said once in the log, and tried again only when
it changes.

The folder is looked at, not watched for events: the files arrive by being
moved into place, written in place or copied, and one look every two
seconds sees them all the same way.

The embedding model is loaded when there is first something to embed, and
given up a minute after the last file: the ingest then starts itself again,
without it (see MODEL_KEPT_S).

How far a file is. While a file is read the ingest notes how far it is, in
data/embeddings/reading.json, and rag.index.listing() says it of that file
("progress", from 0 to under 1) until the file is in the index: the upload
page's bar for a document moves by it. It is a share of the work, counted
in passages: a passage embedded is one, a page read is A_PAGE_AS_PASSAGES
and a page that is a picture, read by Tesseract, A_SCANNED_PAGE_AS_PASSAGES.
While the pages are read the passages to come are a guess (PASSAGES_A_PAGE
a page), so the figure may stand still for a while when the pages are done
and the passages are counted; it never goes back. It is noted after each
page and after each EMBEDDED_AT_ONCE passages, NOTED_EVERY_S apart at the
closest. It stands still while the embedding model is loaded, and for a
file that has no pages (a text, a Word file, a workbook, a web page) until
its first passages are embedded: such a file is read in a moment and the
embedding is all of its wait.

    [ingest] Indexed lisbon_trip.txt: 2 passages in 0.4 s
    [ingest] Cannot use holiday_photos.pdf: there is no text in it
    [ingest] Cannot use letter.docx: it is damaged, or is not a .docx file (BadZipFile: File is not a zip file)
    [ingest] Forgot old_policy.pdf
    [ingest] The index has 96 passages of 18 documents
    [ingest] Starting again without the embedding model, to give its memory back
"""

from __future__ import annotations

import json
import os
import signal
import sys
import time
from pathlib import Path
from typing import Optional

import numpy as np

if __name__ == "__main__":      # run as a script: make the package importable, as aura.py does
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from rag import documents
from rag.index import Embedder, Index, as_embedded, index_file, input_dir, input_files, reading_file

# How often the input folder is looked at, in seconds. A new file is indexed
# after two looks.
POLL_S = 2.0

# How long the embedding model is kept after it was last used, in seconds.
# The process that has used it holds half a gigabyte more than one that has
# not, and dropping the model gives almost none of it back (measured on a
# Mac: 31 MB before, 654 MB after a hundred passages, 568 MB with the model
# dropped). So the ingest starts itself again in the same process, which the
# system gives a clean memory, and loads the model for the next document.
# Files that arrive within this time of each other share one load.
MODEL_KEPT_S = 60


# How far a file is (the top of this file). The passages given to the embedding model at once: after
# each lot the note is written, so on a board, where a passage takes about a quarter of a second
# (239 in 63 s on the Orin NX, the model's load among them), it moves every two seconds.
EMBEDDED_AT_ONCE = 8
# What reading a page is worth beside embedding one passage, and a page that is a picture, which
# Tesseract reads. Worked out for a board, not measured there: its one figure is the quarter second
# a passage above. On a Mac (15 December, the household's files) a passage took 0.01 s, a page
# 0.02 to 0.08 s and a page that is a picture 0.7 s, which is 3 and 70 passages: a board embeds
# some twenty-five times slower than that Mac, and is taken to read a page and to run Tesseract
# five times slower. Where they are wrong the figure moves unevenly; it is never wrong about
# which way.
A_PAGE_AS_PASSAGES = 0.5
A_SCANNED_PAGE_AS_PASSAGES = 15.0
# How many passages a page is taken to become, while the pages are still read and nobody knows.
PASSAGES_A_PAGE = 4.0
# The note is written this far apart at the closest, in seconds: a hundred pages are read in a few.
NOTED_EVERY_S = 0.5
# The most the note says: the file is whole when it is in the index, not when the last passage is embedded.
NOT_YET = 0.99


class HowFar:
    """How far the reading of one file is, noted for whoever lists the
    documents. Nothing here stops a file from being read: a note that cannot
    be written is not written."""

    def __init__(self, file: Path, name: str, about: dict) -> None:
        self._file, self._note = file, {"name": name, **about}
        self._read = 0.0            # what the pages read so far were worth, in passages
        self._said = 0.0
        self._noted: Optional[float] = None
        self._say(0.0)

    def page(self, read: int, pages: int, scan: bool) -> None:
        """A page is read: the `read`-th of `pages`."""
        self._read += A_SCANNED_PAGE_AS_PASSAGES if scan else A_PAGE_AS_PASSAGES
        to_read = self._read * pages / max(read, 1)         # the pages to come, taken to be as those so far
        self._say(self._read / (to_read + pages * PASSAGES_A_PAGE))

    def embedded(self, done: int, of: int) -> None:
        """`done` of the file's `of` passages are embedded."""
        self._say((self._read + done) / (self._read + of))

    def over(self) -> None:
        """The file is in the index, or nothing could be made of it."""
        try:
            self._file.unlink()
        except OSError:
            pass

    def _say(self, fraction: float) -> None:
        fraction = round(min(max(fraction, self._said), NOT_YET), 3)        # never back
        now = time.monotonic()
        if self._noted is not None and (fraction == self._said or now - self._noted < NOTED_EVERY_S):
            return
        self._said, self._noted = fraction, now
        try:
            self._file.parent.mkdir(parents=True, exist_ok=True)
            beside = self._file.with_name(self._file.name + ".part")
            beside.write_text(json.dumps({**self._note, "progress": fraction}), encoding="utf-8")
            os.replace(beside, self._file)                  # whoever reads it finds one note or the other
        except OSError:
            pass


class Ingest:
    def __init__(self, data_dir: Path) -> None:
        self._data_dir = data_dir
        self._input = input_dir(data_dir)
        self._file = index_file(data_dir)
        self._input.mkdir(parents=True, exist_ok=True)
        # The embedding model is loaded when there is first something to
        # embed: a puck that gets no new document does not hold it twice
        # (the app's search has its own).
        self._embed: Optional[Embedder] = None
        # When the model was last used, on the monotonic clock; None while it
        # is not loaded.
        self.model_used_at: Optional[float] = None
        self._index = Index.load(self._file)
        self._seen: dict = {}       # what each file was like at the last look
        # A note left by an ingest that was ended while it read a file: that reading is not going on.
        try:
            reading_file(data_dir).unlink()
        except OSError:
            pass

    def sync(self, settled_only: bool = True) -> bool:
        """Make the index match the input folder. With `settled_only`, a file
        is read only if it is as it was at the last call. Returns whether the
        index changed."""
        now = input_files(self._data_dir)
        seen, self._seen = self._seen, now
        changed = noted = False

        for name in [name for name in self._index.files if name not in now]:
            self._index.without(name)
            self._index.save(self._file)
            changed = True
            print(f"[ingest] Forgot {name}")

        for name, about in sorted(now.items()):
            path = self._input / name
            if self._index.holds(name, about):
                # Read as it is. One that was read before anything was counted of a document
                # (documents.facts) is asked now what it is: a conversation is read again, message by
                # message, and of any other file it is noted that nothing is counted, once.
                known = self._index.files[name]
                if "facts" in known or "error" in known:
                    continue
                if not documents.facts(path):
                    known["facts"] = {}
                    noted = True
                    continue
                print(f"[ingest] {name} is a conversation, and is read again as one")
            elif settled_only and seen.get(name) != about:
                continue                                    # new or still changing: next time
            began = time.monotonic()
            self._index.without(name)
            self._index.files[name] = dict(about)
            how_far = HowFar(reading_file(self._data_dir), name, about)
            try:
                try:
                    # Only a file that has pages is asked to say them: the others are read in a moment.
                    found = (documents.passages(path, page_read=how_far.page) if documents.by_the_page(path)
                             else documents.passages(path))
                except documents.Unreadable as reason:
                    self._index.files[name]["error"] = str(reason)
                    library = f" ({type(reason.__cause__).__name__}: {reason.__cause__})" if reason.__cause__ else ""
                    print(f"[ingest] Cannot use {name}: {reason}{library}")
                else:
                    if self._embed is None:
                        self._embed = Embedder()
                    # A lot at a time, so that it can be said how far it is: the vectors are the same.
                    texts = [as_embedded(name, passage.heading, passage.text) for passage in found]
                    lots = []
                    for first in range(0, len(texts), EMBEDDED_AT_ONCE):
                        lots.append(self._embed(texts[first:first + EMBEDDED_AT_ONCE]))
                        how_far.embedded(min(first + EMBEDDED_AT_ONCE, len(texts)), len(texts))
                    vectors = np.concatenate(lots)
                    self.model_used_at = time.monotonic()
                    self._index.add(name, [{"heading": passage.heading, "text": passage.text, "parts": [list(part) for part in passage.parts]}
                                            for passage in found], vectors)
                    # What the code counts of it as a whole, which no passage says and the model is not
                    # to work out: of a conversation, how many messages, whose, from when to when.
                    counted = self._index.files[name]["facts"] = documents.facts(path)
                    print(f"[ingest] Indexed {name}: {len(found)} passages in {time.monotonic() - began:.1f} s"
                          + (f"; a conversation of {counted['messages']} messages" if counted.get("messages") else ""))
                self._index.save(self._file)
            finally:
                # After the index has it: there is no moment in which the file is neither read nor being read.
                how_far.over()
            changed = True

        if noted:
            self._index.save(self._file)
        if changed:
            print(f"[ingest] The index has {len(self._index.passages)} passages "
                  f"of {len({passage['file'] for passage in self._index.passages})} documents")
        return changed

    def unreadable(self) -> dict:
        """The files nothing could be made of: name -> why."""
        return {name: about["error"] for name, about in self._index.files.items() if "error" in about}

    def passages(self) -> int:
        return len(self._index.passages)


def main() -> int:
    # Told to stop, it ends at its next look and says so. That is arranged
    # before the line that says it is watching: whoever reads that line may
    # stop it at once, and a stop that came before it was arranged ended the
    # process by the signal, with no "[ingest] Stopped" (seen once, in a test
    # that stops it as soon as the line is there; `systemctl stop` in that
    # moment did the same).
    stop = False
    def on_signal(_signal, _frame) -> None:
        nonlocal stop
        stop = True
    signal.signal(signal.SIGTERM, on_signal)
    signal.signal(signal.SIGINT, on_signal)

    data_dir = Path(__file__).resolve().parents[2] / "data"
    print(f"[ingest] Watching {input_dir(data_dir)}", flush=True)
    ingest = Ingest(data_dir)

    while not stop:
        ingest.sync()
        sys.stdout.flush()
        if ingest.model_used_at is not None and time.monotonic() - ingest.model_used_at > MODEL_KEPT_S:
            print("[ingest] Starting again without the embedding model, to give its memory back", flush=True)
            os.execv(sys.executable, sys.orig_argv)     # this process, from the top: the model is not loaded
        time.sleep(POLL_S)
    print("[ingest] Stopped", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
