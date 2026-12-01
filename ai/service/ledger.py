"""Durable job ledger (SQLite, standard library only).

Stores, per ``job_id``: the lifecycle state, the callback URL, the FINAL callback body (so it
can be re-sent without re-running any agent) and the number of executions. It deliberately
does NOT store the dispatched context: reports can contain sensitive operational text, and a
restarted job is simply re-dispatched by the backend with a fresh context.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from dataclasses import dataclass, replace
from enum import StrEnum
from pathlib import Path
from typing import Any


class JobState(StrEnum):
    #: Accepted and executing (or the process died while executing -> treated as failed).
    RUNNING = "RUNNING"
    #: Executed locally but no callback was produced/delivered; may be re-executed.
    LOCAL_FAILED = "LOCAL_FAILED"
    #: Final body stored; the callback has not been accepted yet. Never re-run the agents.
    CALLBACK_PENDING = "CALLBACK_PENDING"
    #: The backend accepted the callback (200 or 409).
    DELIVERED = "DELIVERED"
    #: Delivery stopped for good (404 or a permanent error). Recorded, not retried.
    ABANDONED = "ABANDONED"


@dataclass(frozen=True)
class JobRecord:
    job_id: str
    state: JobState
    callback_url: str
    final_status: str = ""  # COMPLETED | FAILED | PENDING | ""
    body: dict[str, Any] | None = None
    attempts: int = 0
    last_error: str = ""
    updated_at: float = 0.0

    def with_(self, **changes: Any) -> JobRecord:
        return replace(self, **changes)


_SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    job_id       TEXT PRIMARY KEY,
    state        TEXT NOT NULL,
    callback_url TEXT NOT NULL,
    final_status TEXT NOT NULL DEFAULT '',
    body         TEXT,
    attempts     INTEGER NOT NULL DEFAULT 0,
    last_error   TEXT NOT NULL DEFAULT '',
    updated_at   REAL NOT NULL
)
"""


class JobLedger:
    """Thread-safe. ``path`` blank (or ``:memory:``) keeps everything in memory."""

    def __init__(self, path: str = "") -> None:
        self.durable = bool(path) and path != ":memory:"
        if self.durable:
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path or ":memory:", check_same_thread=False)
        self._lock = threading.Lock()
        self.closed = False
        with self._lock:
            self._db.execute(_SCHEMA)
            self._db.commit()

    def get(self, job_id: str) -> JobRecord | None:
        with self._lock:
            row = self._db.execute(
                "SELECT job_id,state,callback_url,final_status,body,attempts,last_error,"
                "updated_at FROM jobs WHERE job_id=?",
                (job_id,),
            ).fetchone()
        return _record(row) if row else None

    def save(self, record: JobRecord) -> JobRecord:
        record = record.with_(updated_at=time.time())
        with self._lock:
            self._db.execute(
                "INSERT INTO jobs(job_id,state,callback_url,final_status,body,attempts,"
                "last_error,updated_at) VALUES(?,?,?,?,?,?,?,?) "
                "ON CONFLICT(job_id) DO UPDATE SET state=excluded.state,"
                "callback_url=excluded.callback_url,final_status=excluded.final_status,"
                "body=excluded.body,attempts=excluded.attempts,last_error=excluded.last_error,"
                "updated_at=excluded.updated_at",
                (
                    record.job_id,
                    record.state.value,
                    record.callback_url,
                    record.final_status,
                    json.dumps(record.body) if record.body is not None else None,
                    record.attempts,
                    record.last_error,
                    record.updated_at,
                ),
            )
            self._db.commit()
        return record

    def list_by_state(self, *states: JobState) -> list[JobRecord]:
        marks = ",".join("?" for _ in states)
        with self._lock:
            rows = self._db.execute(
                "SELECT job_id,state,callback_url,final_status,body,attempts,last_error,"
                f"updated_at FROM jobs WHERE state IN ({marks}) ORDER BY updated_at",
                [s.value for s in states],
            ).fetchall()
        return [_record(r) for r in rows]

    def close(self) -> None:
        """Idempotent. Later reads/writes raise ``sqlite3.ProgrammingError`` (never silent)."""
        with self._lock:
            if not self.closed:
                self._db.close()
                self.closed = True


def _record(row: tuple) -> JobRecord:
    job_id, state, url, final_status, body, attempts, last_error, updated = row
    return JobRecord(
        job_id=job_id,
        state=JobState(state),
        callback_url=url,
        final_status=final_status,
        body=json.loads(body) if body else None,
        attempts=attempts,
        last_error=last_error,
        updated_at=updated,
    )
