"""Pydantic schemas for resilience state and sync queue (§10.6 / §14.8)."""

from typing import List
from pydantic import BaseModel, Field, validator


class ResilienceStateBase(BaseModel):
    """Shared resilience state fields."""

    mode: str = Field(default="CONNECTED", description="CONNECTED | OFFLINE | AI_UNAVAILABLE")
    api_status: str = Field(default="AVAILABLE", description="AVAILABLE | DEGRADED | UNAVAILABLE")
    ai_provider_status: str = Field(default="AVAILABLE", description="AVAILABLE | DEGRADED | UNAVAILABLE")
    reporting_channel_status: str = Field(default="AVAILABLE", description="AVAILABLE | DEGRADED | UNAVAILABLE")
    queued_report_count: int = Field(default=0)
    pending_assessment_count: int = Field(default=0)
    failed_sync_count: int = Field(default=0)
    last_successful_sync_at: str = Field(default="", description="ISO-8601 datetime")
    last_health_check_at: str = Field(default="", description="ISO-8601 datetime")


class ResilienceStateCreate(ResilienceStateBase):
    """Schema for creating/updating resilience state."""


class ResilienceStateResponse(ResilienceStateBase):
    """Schema returned for resilience state (GET)."""

    class Config:
        orm_mode = True


class ModeChangeRequest(BaseModel):
    """Request to change the platform operating mode."""

    mode: str = Field(default="CONNECTED", description="CONNECTED | OFFLINE | AI_UNAVAILABLE")
    actor_label: str = Field(default="", description="Actor requesting the mode change")
    reason: str = Field(default="", description="Reason for mode change")

    @validator("mode")
    def validate_mode(cls, v):
        allowed = {"CONNECTED", "OFFLINE", "AI_UNAVAILABLE"}
        if v.upper() not in allowed:
            raise ValueError(f"mode must be one of {allowed}")
        return v.upper()


class SyncQueueItemBase(BaseModel):
    """Shared sync queue item fields."""

    report_id: str = Field(default="")
    idempotency_key: str = Field(default="")
    sync_status: str = Field(default="PENDING", description="PENDING | SYNCING | SYNCED | FAILED")
    failure_reason: str = Field(default="")
    retry_count: int = Field(default=0)


class SyncQueueItemCreate(SyncQueueItemBase):
    """Schema for adding an item to the sync queue."""


class SyncQueueItemResponse(SyncQueueItemBase):
    """Schema returned for a sync queue item (GET)."""

    id: str = Field(default="", description="Queue item ID used for retry/result calls")

    class Config:
        orm_mode = True


class SyncQueueListResponse(BaseModel):
    """Paginated list of sync queue items."""

    items: List[SyncQueueItemResponse]
    total: int
    skip: int
    limit: int


class SyncRetryRequest(BaseModel):
    """Request to retry a failed sync queue item."""

    actor_label: str = Field(default="", description="Actor requesting the retry")


class SyncRunRequest(BaseModel):
    """Request to process the offline queue (prototype simulation)."""

    actor_label: str = Field(default="")
    simulate_failure: bool = Field(default=False, description="Simulate a sync failure for demo/testing")
    failure_reason: str = Field(default="Simulated connectivity failure")


class SyncRunResponse(BaseModel):
    status: str = Field(default="COMPLETED", description="COMPLETED | DEFERRED")
    processed: int = Field(default=0)
    synced: int = Field(default=0)
    failed: int = Field(default=0)
    message: str = Field(default="")
    last_successful_sync_at: str = Field(default="")


class HealthUpdateRequest(BaseModel):
    """Service health report, e.g. from the AI provider adapter. Query parameters also work."""

    api_status: str = Field(default="", description="AVAILABLE | DEGRADED | UNAVAILABLE")
    ai_provider_status: str = Field(default="", description="AVAILABLE | DEGRADED | UNAVAILABLE")
    reporting_channel_status: str = Field(default="", description="AVAILABLE | DEGRADED | UNAVAILABLE")
    actor_label: str = Field(default="", description="Reporter, e.g. ai-provider-adapter")
    reason: str = Field(default="")
