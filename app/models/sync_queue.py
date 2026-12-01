"""Sync queue model (§10.6 / §15).

Offline/pending submissions linked to report IDs / idempotency keys.
"""

from sqlmodel import Field

from app.models.base import BaseModel


class SyncQueue(BaseModel, table=True):
    __tablename__ = "sync_queue"

    report_id: str = Field(default="", index=True)
    idempotency_key: str = Field(default="", index=True, unique=True)

    # Synchronisation status (§13): PENDING | SYNCING | SYNCED | FAILED
    sync_status: str = Field(default="PENDING", index=True)

    failure_reason: str = Field(default="")
    retry_count: int = Field(default=0)
    # JSON of the report as submitted while offline; the report (and its RPT-NNNN ID) is created at sync
    payload: str = Field(default="")
