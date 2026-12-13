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

    [ingest] Indexed lisbon_trip.txt: 2 passages in 0.4 s
    [ingest] Cannot use holiday_photos.pdf: there is no text in it
    [ingest] Cannot use letter.docx: it is damaged, or is not a .docx file (BadZipFile: File is not a zip file)
    [ingest] Forgot old_policy.pdf
    [ingest] The index has 96 passages of 18 documents
    [ingest] Starting again without the embedding model, to give its memory back
"""

from __future__ import annotations

import os
import signal
import sys
import time
from pathlib import Path
from typing import Optional

if __name__ == "__main__":      # run as a script: make the package importable, as aura.py does
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from rag import documents
from rag.index import Embedder, Index, as_embedded, index_file, input_dir, input_files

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

    def sync(self, settled_only: bool = True) -> bool:
        """Make the index match the input folder. With `settled_only`, a file
        is read only if it is as it was at the last call. Returns whether the
        index changed."""
        now = input_files(self._data_dir)
        seen, self._seen = self._seen, now
        changed = False

        for name in [name for name in self._index.files if name not in now]:
            self._index.without(name)
            self._index.save(self._file)
            changed = True
            print(f"[ingest] Forgot {name}")

        for name, about in sorted(now.items()):
            if self._index.holds(name, about):
                continue                                    # read as it is
            if settled_only and seen.get(name) != about:
                continue                                    # new or still changing: next time
            began = time.monotonic()
            self._index.without(name)
            self._index.files[name] = dict(about)
            try:
                found = documents.passages(self._input / name)
            except documents.Unreadable as reason:
                self._index.files[name]["error"] = str(reason)
                library = f" ({type(reason.__cause__).__name__}: {reason.__cause__})" if reason.__cause__ else ""
                print(f"[ingest] Cannot use {name}: {reason}{library}")
            else:
                if self._embed is None:
                    self._embed = Embedder()
                vectors = self._embed([as_embedded(name, passage.heading, passage.text) for passage in found])
                self.model_used_at = time.monotonic()
                self._index.add(name, [{"heading": passage.heading, "text": passage.text, "parts": [list(part) for part in passage.parts]}
                                        for passage in found], vectors)
                print(f"[ingest] Indexed {name}: {len(found)} passages in {time.monotonic() - began:.1f} s")
            self._index.save(self._file)
            changed = True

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
