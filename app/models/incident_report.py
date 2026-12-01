"""Incident report model (§10.4 / §14.1).

Raw submitted incident report. Preserves both occurred_at and reported_at.
Never overwritten to match a later AI interpretation.
"""

from sqlmodel import Field

from app.models.base import BaseModel


class IncidentReport(BaseModel, table=True):
    __tablename__ = "incident_reports"

    report_id: str = Field(index=True, unique=True, max_length=50)
    idempotency_key: str = Field(index=True, unique=True, max_length=100)

    department_id: str = Field(index=True, max_length=100)
    system_id: str | None = Field(default=None, index=True, max_length=100)

    occurred_at: str  # ISO-8601 datetime when the problem occurred
    reported_at: str  # ISO-8601 datetime when NEXUS received the report

    description: str = Field(max_length=2000)

    # Report severity (§14.1): LOW | MEDIUM | HIGH | CRITICAL | UNKNOWN
    severity: str = Field(default="UNKNOWN", index=True, max_length=20)

    source: str | None = Field(default=None, max_length=100)  # e.g. manual entry / approved upload

    # Verification status (§13): CONFIRMED | REPORTED | POTENTIAL | UNVERIFIED | CONTRADICTED | NEEDS_VERIFICATION
    verification_status: str = Field(default="REPORTED", index=True, max_length=30)

    operational_impact: str | None = Field(default=None, max_length=500)
    workaround_status: str | None = Field(default=None, max_length=500)
    additional_information_required: str | None = Field(default=None, max_length=500)

    # Report status (§13): RECEIVED | VALIDATED | NEEDS_CLARIFICATION | DUPLICATE_CANDIDATE | LINKED_TO_INCIDENT
    report_status: str = Field(default="RECEIVED", index=True, max_length=30)

    sync_status: str | None = Field(default=None, index=True, max_length=30)  # PENDING | SYNCING | SYNCED | FAILED
