"""Audit event model (§14.7 / §10.7).

Append-oriented activity history linked to entity IDs.
"""

from sqlmodel import Field

from app.models.base import BaseModel


class AuditEvent(BaseModel, table=True):
    __tablename__ = "audit_events"

    audit_event_id: str = Field(default="", index=True, unique=True)

    event_type: str = Field(default="", index=True)
    entity_type: str = Field(default="", index=True)
    entity_id: str = Field(default="", index=True)

    actor_label: str = Field(default="")
    actor_role: str = Field(default="")

    event_timestamp: str = Field(default="")  # ISO-8601 datetime
    details: str = Field(default="")
