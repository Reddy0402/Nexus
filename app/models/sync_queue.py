"""Sync queue model (§10.6 / §15).

Offline/pending submissions linked to report IDs / idempotency keys.
"""

from sqlmodel import Field

from app.models.base import BaseModel


class SyncQueue(BaseModel, table=True):
    __tablename__ = "sync_queue"

    report_id: str = Field(index=True, max_length=50)
    idempotency_key: str = Field(index=True, unique=True, max_length=100)

    # Synchronisation status (§13): PENDING | SYNCING | SYNCED | FAILED
    sync_status: str = Field(default="PENDING", index=True, max_length=30)

    failure_reason: str | None = Field(default=None, max_length=500)
    retry_count: int = Field(default=0)
