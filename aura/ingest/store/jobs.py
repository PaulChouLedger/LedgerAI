"""
ingest.store.jobs -- A job a stage a document: whether it is to be done, is being done, is done.
"""

from __future__ import annotations

import time
from typing import Optional

from ingest.records import Job
from ingest.store.base import Store

_COLUMNS = "document, stage, version, state, tries, why"


def of(db: Store, document_id: Optional[int] = None) -> list[Job]:
    """The jobs of one document, or of all."""
    if document_id is None:
        return [Job(*row) for row in db.read(f"select {_COLUMNS} from jobs order by document, stage")]
    return [Job(*row) for row in db.read(f"select {_COLUMNS} from jobs where document = ? order by stage", (document_id,))]


def put(db: Store, job: Job) -> None:
    """Note a job as it is now, in place of what was noted of that stage of that document."""
    with db.writing() as at:
        at.execute("insert or replace into jobs (document, stage, version, state, tries, why, updated) "
                   "values (?, ?, ?, ?, ?, ?, ?)", (job.document, job.stage, job.version, job.state, job.tries, job.why, time.time()))
