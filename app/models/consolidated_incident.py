"""Consolidated incident model (§14.2).

Groups related incident reports under one consolidated incident.
"""

from sqlmodel import Field

from app.models.base import BaseModel


class ConsolidatedIncident(BaseModel, table=True):
    __tablename__ = "consolidated_incidents"

    incident_id: str = Field(index=True, unique=True, max_length=50)
    title: str = Field(max_length=200)
    summary: str = Field(max_length=1000)

    # Possible common cause — hypothesis only, not confirmed unless verified
    possible_common_cause: str | None = Field(default=None, max_length=500)

    # Evidence status (§13): CONFIRMED | REPORTED | POTENTIAL | UNVERIFIED | CONTRADICTED | NEEDS_VERIFICATION
    evidence_status: str = Field(default="REPORTED", index=True, max_length=30)

    # Confidence level (§14.2): LOW | MEDIUM | HIGH
    confidence_level: str | None = Field(default=None, index=True, max_length=10)
    confidence_basis: str | None = Field(default=None, max_length=500)
