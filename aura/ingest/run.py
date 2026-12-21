"""
ingest.run -- The process that makes of the user's files what can be asked about.

    python3 -u aura/ingest/run.py           # the unit runs this; it ends when it is told to

It is a process of its own, so files are taken in whether or not the app
runs, and reading a long one holds nothing of the app up. Every POLL_S
seconds it looks at data/input/ and makes the documents match it; between
two looks it does the jobs there are, one after another.

The embedding model is loaded when the first passage wants its vector. When
it has not been used for MODEL_KEPT_S the process starts itself again, to
give the model's memory back (config.MODEL_KEPT_S).

    [ingest] Watching data/input
    [ingest] Document 3 has arrived: 48211 bytes
    [ingest] Document 3 is read: 12 passages of 4 pages, in 0.3 s
    [ingest] Document 3 can be asked about
    [ingest] Starting again without the embedding model, to give its memory back
    [ingest] Stopped

A document is named by its number. Nothing of one is printed: not its name
and not a word of it.
"""

from __future__ import annotations

import os
import signal
import sys
import time
from pathlib import Path
from typing import Callable, Optional

if __name__ == "__main__":      # run as a script: make the package importable, as aura.py does
    # ... and take this folder off the path, where Python put it ahead of the standard library: its
    # queue.py is then the "queue" torch imports (on the Orin NX on 20 December every embed ended so)
    here = Path(__file__).resolve().parent
    sys.path[:] = [str(here.parent)] + [path for path in sys.path if Path(path or os.curdir).resolve() != here]

from ingest import config, queue, stages, store
from ingest.embed import Embedder
from ingest.queue import input_dir
from ingest.records import ERROR
from ingest.store import Store

DATA_DIR = Path(__file__).resolve().parents[2] / "data"


class Ingest:
    """The documents of one data folder, kept in step with its files."""

    def __init__(self, data_dir: Path, embedder: Optional[Callable] = None) -> None:
        self._folder = input_dir(data_dir)
        self._folder.mkdir(parents=True, exist_ok=True)
        self.db = Store(data_dir)
        self.embedder = embedder if embedder is not None else Embedder()
        self._do = stages.of(self._folder, self.embedder)
        self._seen: Optional[dict] = None
        queue.recover(self.db, set(self._do))

    def look(self) -> None:
        """Make the documents match the folder as it is now. A file is taken at the second look
        that finds it as it was."""
        self._seen = queue.look(self.db, self._folder, self._seen)
        queue.plan(self.db)

    def work(self, until: Callable[[], bool] = lambda: False) -> bool:
        """Do the jobs there are, one after another, until there is none or `until()` says to
        leave off. Whether there was one."""
        worked = False
        while not until() and queue.work(self.db, self._do) is not None:
            worked = True
        return worked

    def sync(self) -> None:
        """Take in every file that is in the folder now, whole: for whoever wants the documents
        made at once and waits for it (a test, the simulation)."""
        self._seen = queue.look(self.db, self._folder)
        queue.plan(self.db)
        self.work()

    def passages(self) -> int:
        """How many passages can be asked about."""
        return len(store.passages.vectors(self.db)[0])

    def unreadable(self) -> dict:
        """The files nothing could be made of: name -> why."""
        return {document.name: document.error for document in store.documents.every(self.db) if document.state == ERROR}

    def close(self) -> None:
        self.db.close()


def main() -> int:
    # Told to stop, it ends after the job it is at and says so. That is arranged before the line
    # that says it is watching: whoever reads that line may stop it at once.
    stop = False

    def on_signal(_signal, _frame) -> None:
        nonlocal stop
        stop = True
    signal.signal(signal.SIGTERM, on_signal)
    signal.signal(signal.SIGINT, on_signal)

    print(f"[ingest] Watching {input_dir(DATA_DIR)}", flush=True)
    ingest = Ingest(DATA_DIR)
    while not stop:
        ingest.look()
        looked = time.monotonic()
        worked = ingest.work(lambda: stop or time.monotonic() - looked >= config.POLL_S)
        sys.stdout.flush()
        used_at = getattr(ingest.embedder, "used_at", None)
        # Only with nothing to do: a file that takes minutes to read is not made to wait for the
        # model once more when its passages come.
        if not stop and not worked and used_at is not None and time.monotonic() - used_at > config.MODEL_KEPT_S:
            print("[ingest] Starting again without the embedding model, to give its memory back", flush=True)
            ingest.close()
            os.execv(sys.executable, sys.orig_argv)     # this process, from the top: the model is not loaded
        left = config.POLL_S - (time.monotonic() - looked)
        while left > 0 and not stop:                    # a signal ends a sleep; anything else does not
            time.sleep(min(left, 0.2))
            left = config.POLL_S - (time.monotonic() - looked)
    ingest.close()
    print("[ingest] Stopped", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
