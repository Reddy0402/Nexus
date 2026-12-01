"""Audit event model (§14.7 / §10.7).

Append-oriented activity history linked to entity IDs.
"""

from sqlmodel import Field

from app.models.base import BaseModel


class AuditEvent(BaseModel, table=True):
    __tablename__ = "audit_events"

    audit_event_id: str = Field(index=True, unique=True, max_length=50)

    event_type: str = Field(index=True, max_length=100)
    entity_type: str = Field(index=True, max_length=100)
    entity_id: str = Field(index=True, max_length=100)

    actor_label: str | None = Field(default=None, max_length=100)
    actor_role: str | None = Field(default=None, max_length=100)

    event_timestamp: str  # ISO-8601 datetime
    details: str | None = Field(default=None, max_length=4000)  # structured JSON payload
