"""Consolidated incident model (§14.2).

Groups related incident reports under one consolidated incident.
"""

from sqlmodel import Field

from app.models.base import BaseModel


class ConsolidatedIncident(BaseModel, table=True):
    __tablename__ = "consolidated_incidents"

    incident_id: str = Field(default="", index=True, unique=True)
    title: str = Field(default="")
    summary: str = Field(default="")

    # Possible common cause — hypothesis only, not confirmed unless verified
    possible_common_cause: str = Field(default="")

    # Evidence status (§13): CONFIRMED | REPORTED | POTENTIAL | UNVERIFIED | CONTRADICTED | NEEDS_VERIFICATION
    evidence_status: str = Field(default="REPORTED", index=True)

    # Confidence level (§14.2): LOW | MEDIUM | HIGH
    confidence_level: str = Field(default="", index=True)
    confidence_basis: str = Field(default="")

    # JSON-encoded lists (§14.2)
    related_report_ids: str = Field(default="[]")
    affected_system_ids: str = Field(default="[]")
    affected_department_ids: str = Field(default="[]")
    contradictory_report_ids: str = Field(default="[]")
    missing_information: str = Field(default="[]")
