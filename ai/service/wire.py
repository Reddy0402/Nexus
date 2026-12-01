"""Inbound contract: the backend's dispatch envelope and raw database rows -> domain inputs.

The domain schemas (``ai.schemas``) stay strict. This module is the tolerant edge:

* unknown backend columns are ignored (``extra="ignore"``);
* ``""`` means "not set" (the backend never sends ``null`` for text), so it maps to ``None``;
* a record that cannot be used is SKIPPED and reported as a short, content-free note that
  becomes ``missing_information`` (never silently dropped, never copied from report text);
* if no usable report remains the job fails safely instead of inventing an assessment.

Timestamp policy (configurable, ``NEXUS_NAIVE_TIMESTAMP_POLICY``): the backend documents UTC
offsets but its model stores plain strings, so an offset-less value is possible.
``assume_utc`` (default) interprets it as UTC and adds a note; ``reject`` skips the record.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, ValidationError, field_validator, model_validator

from ..graph_source import parse_dependency_response
from ..runner import AssessmentInputs
from ..schemas import (
    DependencyGraphResponse,
    EvidenceStatus,
    IncidentReportContext,
    ReportStatus,
    Severity,
    VerifiedFeedback,
)
from ..schemas.base import ID_PATTERN

_ID = re.compile(ID_PATTERN)
_ASSESSMENT = re.compile(r"^ASM-[A-Z0-9]+(-[A-Z0-9]+)*$")
_INCIDENT = re.compile(r"^INC-[A-Z0-9]+(-[A-Z0-9]+)*$")

NaivePolicy = Literal["assume_utc", "reject"]


class DispatchEnvelope(BaseModel):
    """``POST /api/v1/jobs/assessments`` body. Only the envelope is validated here; the
    ``context`` is mapped record by record afterwards."""

    model_config = ConfigDict(extra="ignore")

    job_id: str
    callback_url: str
    context: dict[str, Any]

    @field_validator("job_id")
    @classmethod
    def _job_id(cls, value: str) -> str:
        if not _ASSESSMENT.match(value) or len(value) > 128:
            raise ValueError("job_id must look like ASM-0001")
        return value

    @field_validator("callback_url")
    @classmethod
    def _callback_url(cls, value: str) -> str:
        if not value.lower().startswith(("http://", "https://")) or len(value) > 2048:
            raise ValueError("callback_url must be an http(s) URL")
        return value

    @model_validator(mode="after")
    def _job_matches_context(self) -> DispatchEnvelope:
        if self.context.get("assessment_id") != self.job_id:
            raise ValueError("job_id must equal context.assessment_id")
        return self


def safe_validation_details(exc: ValidationError) -> list[dict[str, str]]:
    """Locations and messages only. Pydantic's ``input`` values are never echoed back."""
    return [
        {"field": ".".join(str(p) for p in err["loc"]), "message": err["msg"]}
        for err in exc.errors()
    ]


# ----------------------------------------------------------------------- helpers
def _text(row: dict[str, Any], key: str) -> str | None:
    value = row.get(key)
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _parse_dt(value: Any, policy: NaivePolicy, notes: set[str], who: str) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip())
    except ValueError:
        return None
    if parsed.tzinfo is not None and parsed.utcoffset() is not None:
        return parsed
    if policy == "reject":
        return None
    notes.add(f"Timestamps on {who} had no UTC offset and were interpreted as UTC.")
    return parsed.replace(tzinfo=UTC)


def _id_or_none(value: str | None, pattern: re.Pattern[str]) -> str | None:
    return value if value and pattern.match(value) and len(value) <= 128 else None


# ----------------------------------------------------------------------- reports
def map_report(row: Any, *, policy: NaivePolicy, notes: set[str]) -> IncidentReportContext | None:
    """Map one raw report row, or ``None`` (with a note) when it cannot be used."""
    if not isinstance(row, dict):
        notes.add("A report row was not an object and was skipped.")
        return None
    report_id = _id_or_none(_text(row, "report_id"), re.compile(r"^RPT-[A-Z0-9]+(-[A-Z0-9]+)*$"))
    who = report_id or "a report with an invalid ID"
    try:
        occurred = _parse_dt(row.get("occurred_at"), policy, notes, who)
        reported = _parse_dt(row.get("reported_at"), policy, notes, who)
        if report_id is None or occurred is None:
            raise ValueError("identity or timestamp")
        system_id = _text(row, "system_id")
        return IncidentReportContext(
            report_id=report_id,
            department_id=_text(row, "department_id") or "",
            system_id=system_id or None,
            occurred_at=occurred,
            reported_at=reported or occurred,
            description=_text(row, "description") or "",
            severity=Severity((_text(row, "severity") or "UNKNOWN").upper()),
            source=_text(row, "source") or "not stated",
            verification_status=EvidenceStatus((_text(row, "verification_status") or "").upper()),
            operational_impact=_text(row, "operational_impact"),
            workaround_status=_text(row, "workaround_status"),
            additional_information_required=_text(row, "additional_information_required"),
            report_status=ReportStatus((_text(row, "report_status") or "RECEIVED").upper()),
        )
    except (ValueError, ValidationError):
        notes.add(f"{who} could not be used (invalid or missing fields) and was skipped.")
        return None


def map_feedback(
    row: Any, *, policy: NaivePolicy, notes: set[str], received_at: datetime
) -> VerifiedFeedback | None:
    if not isinstance(row, dict):
        notes.add("A verified-feedback row was not an object and was skipped.")
        return None
    feedback_id = _id_or_none(_text(row, "feedback_id"), _ID)
    who = feedback_id or "a feedback record with an invalid ID"
    try:
        created = _parse_dt(row.get("created_at"), policy, notes, who)
        return VerifiedFeedback(
            feedback_id=feedback_id or "",
            finding_id=_text(row, "finding_id") or "",
            original_finding_snapshot=_text(row, "original_finding_snapshot") or "not provided",
            correction_text=_text(row, "correction_text") or "",
            verified_status=_text(row, "verified_status") or "",
            reviewer_role=_text(row, "reviewer_role") or "not stated",
            reviewer_label=_text(row, "reviewer_label"),
            created_at=created or received_at,
            related_department_id=_text(row, "related_department_id"),
            supersedes_finding=bool(row.get("supersedes_finding", False)),
        )
    except (ValueError, ValidationError):
        notes.add(f"Verified feedback {who} could not be used and was skipped.")
        return None


# ------------------------------------------------------------------------- graphs
def map_graphs(dependency_context: Any, notes: set[str]) -> list[DependencyGraphResponse]:
    if dependency_context in (None, {}):
        return []
    if not isinstance(dependency_context, dict):
        notes.add("dependency_context was not an object; no dependency data was used.")
        return []
    graphs: list[DependencyGraphResponse] = []
    for key in sorted(dependency_context):
        try:
            graph = parse_dependency_response(dependency_context[key])
        except Exception:  # noqa: BLE001 - any malformed graph is skipped, not fatal
            label = key if isinstance(key, str) and _ID.match(key) else "a system"
            notes.add(f"Dependency data for {label} was invalid and was not used.")
            continue
        if graph.root_node_id != key:
            notes.add(f"Dependency data keyed {key} named a different root and was not used.")
            continue
        graphs.append(graph)
    return graphs


# ------------------------------------------------------------------------- context
def map_context(
    envelope: DispatchEnvelope,
    *,
    policy: NaivePolicy = "assume_utc",
    received_at: datetime | None = None,
) -> AssessmentInputs:
    """Map the dispatched context to validated domain inputs (never raises on bad records)."""
    received_at = received_at or datetime.now(UTC)
    ctx = envelope.context
    notes: set[str] = set()

    reports: dict[str, IncidentReportContext] = {}
    for row in ctx.get("reports") or []:
        report = map_report(row, policy=policy, notes=notes)
        if report is not None:
            reports.setdefault(report.report_id, report)

    feedback: dict[str, VerifiedFeedback] = {}
    for row in ctx.get("verified_feedback") or []:
        item = map_feedback(row, policy=policy, notes=notes, received_at=received_at)
        if item is not None:
            feedback.setdefault(item.feedback_id, item)

    incident = ctx.get("incident")
    incident_id = _id_or_none(_text(ctx, "incident_id"), _INCIDENT)
    if incident_id is None and isinstance(incident, dict):
        incident_id = _id_or_none(_text(incident, "incident_id"), _INCIDENT)
    if _text(ctx, "incident_id") and incident_id is None:
        notes.add("incident_id was not a valid incident ID and was ignored.")

    return AssessmentInputs(
        assessment_id=envelope.job_id,
        incident_id=incident_id,
        reports=sorted(reports.values(), key=lambda r: (r.occurred_at, r.report_id)),
        verified_feedback=sorted(feedback.values(), key=lambda f: f.feedback_id),
        dependency_graphs=map_graphs(ctx.get("dependency_context"), notes),
        notes=sorted(notes),
    )
