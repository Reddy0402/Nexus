"""Agent-side views of data that originates in Sai's backend.

IMPORTANT: these mirror guide section 14 (canonical data objects) so agents can be
developed and tested now. They are NOT the HTTP/database contract - that belongs
to Sai (``backend/app/schemas/``). The guide (section 17.1) requires an explicit
mapper between the two; that mapper cannot be written until Sai's schemas exist.
Transport-only fields (``idempotency_key``, ``sync_status``) are deliberately
omitted because agents never need them.
"""

from __future__ import annotations

from pydantic import Field

from .base import (
    AwareDatetime,
    DeptId,
    FindingId,
    IdStr,
    IncidentId,
    NexusModel,
    NonEmptyStr,
    ReportId,
    SysId,
)
from .enums import ConfidenceLevel, EvidenceStatus, ReportStatus, Severity


class IncidentReportContext(NexusModel):
    """One raw department report as seen by an agent (guide 14.1).

    ``occurred_at`` (when the reporter says it happened) and ``reported_at``
    (when NEXUS received it) are separate and must never be assumed equal.
    """

    report_id: ReportId
    department_id: DeptId
    system_id: SysId | None = None
    occurred_at: AwareDatetime
    reported_at: AwareDatetime
    description: NonEmptyStr
    severity: Severity = Severity.UNKNOWN
    source: NonEmptyStr
    verification_status: EvidenceStatus
    operational_impact: str | None = None
    workaround_status: str | None = None
    additional_information_required: str | None = None
    report_status: ReportStatus


class VerifiedFeedback(NexusModel):
    """A persisted, human-verified correction (guide 14.5 / 11.13).

    Retrieving these in later assessments is how the prototype "improves".
    It is NOT model retraining and must never be described as such.
    """

    feedback_id: IdStr
    finding_id: FindingId
    original_finding_snapshot: NonEmptyStr
    correction_text: NonEmptyStr
    #: OPEN: the guide does not define the allowed values (the PDF uses prose such
    #: as "Manual procedure active"). Kept as free text until agreed with Sai.
    verified_status: NonEmptyStr
    reviewer_role: NonEmptyStr
    reviewer_label: str | None = None
    created_at: AwareDatetime
    related_department_id: DeptId | None = None
    supersedes_finding: bool = False


class ConsolidatedIncidentContext(NexusModel):
    """Candidate or persisted consolidated incident (guide 14.2)."""

    incident_id: IncidentId
    title: NonEmptyStr
    summary: NonEmptyStr
    related_report_ids: list[ReportId] = Field(default_factory=list)
    affected_system_ids: list[SysId] = Field(default_factory=list)
    affected_department_ids: list[DeptId] = Field(default_factory=list)
    #: A hypothesis. Never a confirmed cause unless verified by an authorised source.
    possible_common_cause: str | None = None
    evidence_status: EvidenceStatus
    confidence_level: ConfidenceLevel | None = None
    confidence_basis: str | None = None
    contradictory_report_ids: list[ReportId] = Field(default_factory=list)
    missing_information: list[str] = Field(default_factory=list)
    created_at: AwareDatetime | None = None
    updated_at: AwareDatetime | None = None
