"""
ingest.store -- The database: every read and every write of it.

    db = store.Store(data_dir)
    document = store.documents.add(db, "notes.txt", sha256, size, mtime_ns)
    store.documents.named(db, "notes.txt")
    store.passages.put(db, document.id, cuts)
    store.jobs.put(db, job)

base.py has the file and its tables; documents.py, passages.py, jobs.py,
things.py and talk.py what is read and written of each. Nothing else in the
package writes SQL.
"""

from ingest.store import documents, jobs, passages, talk, things   # noqa: F401
from ingest.store.base import Store, database                # noqa: F401
