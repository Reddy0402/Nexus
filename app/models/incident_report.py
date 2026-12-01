"""Incident report model (§10.4 / §14.1).

Raw submitted incident report. Preserves both occurred_at and reported_at.
Never overwritten to match a later AI interpretation.
"""

from sqlmodel import Field

from app.models.base import BaseModel


class IncidentReport(BaseModel, table=True):
    __tablename__ = "incident_reports"

    report_id: str = Field(default="", index=True, unique=True)
    idempotency_key: str = Field(default="", index=True, unique=True)

    department_id: str = Field(default="", index=True)
    system_id: str = Field(default="", index=True)

    occurred_at: str = Field(default="")  # ISO-8601 datetime when the problem occurred
    reported_at: str = Field(default="")  # ISO-8601 datetime when NEXUS received the report

    description: str = Field(default="")

    # Report severity (§14.1): LOW | MEDIUM | HIGH | CRITICAL | UNKNOWN
    severity: str = Field(default="UNKNOWN", index=True)

    source: str = Field(default="")

    # Verification status (§13): CONFIRMED | REPORTED | POTENTIAL | UNVERIFIED | CONTRADICTED | NEEDS_VERIFICATION
    verification_status: str = Field(default="REPORTED", index=True)

    operational_impact: str = Field(default="")
    workaround_status: str = Field(default="")
    additional_information_required: str = Field(default="")

    # Report status (§13): RECEIVED | VALIDATED | NEEDS_CLARIFICATION | DUPLICATE_CANDIDATE | LINKED_TO_INCIDENT
    report_status: str = Field(default="RECEIVED", index=True)

    sync_status: str = Field(default="", index=True)  # PENDING | SYNCING | SYNCED | FAILED
