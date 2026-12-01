"""Pydantic schemas for audit events (§10.7 / §14.7).

Audit events are append-only and created by services; the API exposes
read access only.
"""

from typing import List
from pydantic import BaseModel, Field


class AuditEventResponse(BaseModel):
    """Schema returned for a single audit event."""

    id: str = Field(default="")
    audit_event_id: str = Field(default="", description="Stable unique audit event ID")
    event_type: str = Field(default="", description="e.g. report_submitted, mode_changed")
    entity_type: str = Field(default="", description="Type of entity the event relates to")
    entity_id: str = Field(default="", description="ID of the related entity")
    actor_label: str = Field(default="", description="Who performed the action")
    actor_role: str = Field(default="", description="Role of the actor")
    event_timestamp: str = Field(default="", description="When the event occurred (ISO-8601)")
    details: str = Field(default="", description="Event details")
    created_at: str = Field(default="")

    class Config:
        orm_mode = True


class AuditEventListResponse(BaseModel):
    """Paginated list of audit events."""

    items: List[AuditEventResponse]
    total: int
    skip: int
    limit: int
