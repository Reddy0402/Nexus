"""A faithful MIRROR of the backend's callback validation, for contract tests only.

It uses ``pydantic.v1``, which ships inside pydantic 2, so the backend's pydantic-v1 rules are
exercised without installing pydantic v1 or touching the AI environment's pydantic v2.

Source of the rules: ``app/schemas/assessment.py``, ``app/schemas/common.py`` and
``app/services/evidence_service.py`` on ``origin/main`` (9db438a), read-only. This is a
re-implementation, NOT a copy of backend files and NOT imported from the backend. If the
backend changes, update this file (drift is a known limitation; see README).

Two extra checks are kept SEPARATE because they come from the backend owner's later written
clarification rather than from the code that was read:

* ``check_documented_impact_rules``: ``confirmed_impacts`` hold CONFIRMED only, potential
  impacts hold the other five statuses, and every impact has a valid ``evidence_status``.
"""

from __future__ import annotations

import re
from typing import Any

from pydantic.v1 import BaseModel, Field, root_validator, validator

EVIDENCE_STATUSES = {
    "CONFIRMED",
    "REPORTED",
    "POTENTIAL",
    "UNVERIFIED",
    "CONTRADICTED",
    "NEEDS_VERIFICATION",
}
PRIORITIES = {"LOW", "MEDIUM", "HIGH", "CRITICAL"}
CONFIDENCE_LEVELS = {"LOW", "MEDIUM", "HIGH"}
REF_TYPES = {"REPORT", "GRAPH", "FEEDBACK"}
_ID = re.compile(r"^[A-Z]{2,6}-[A-Z0-9]+(-[A-Z0-9]+)*$")


def check_enum(value: str, allowed: set, name: str, allow_blank: bool = True) -> str:
    if value == "" and allow_blank:
        return value
    if value.upper() not in allowed:
        raise ValueError(f"{name} must be one of {sorted(allowed)}")
    return value.upper()


def check_id(value: str, name: str, allow_blank: bool = True) -> str:
    if value == "" and allow_blank:
        return value
    if not _ID.match(value or ""):
        raise ValueError(f"{name} must look like PREFIX-SLUG, got '{value}'")
    return value


class EvidenceRef(BaseModel):
    ref_type: str = Field(default="")
    ref_id: str = Field(default="")
    note: str = Field(default="")

    @validator("ref_type", always=True)
    def _type(cls, v):
        return check_enum(v, REF_TYPES, "ref_type", allow_blank=False)

    @validator("ref_id", always=True)
    def _id(cls, v):
        return check_id(v, "ref_id", allow_blank=False)

    @validator("note", pre=True, always=True)
    def _note(cls, v):
        return "" if v is None else v

    class Config:
        extra = "forbid"


def _coerce_impact_refs(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for item in items:
        item = dict(item)
        if "evidence_refs" in item:
            item["evidence_refs"] = [EvidenceRef(**r).dict() for r in item["evidence_refs"]]
        out.append(item)
    return out


class FindingIn(BaseModel):
    agent_name: str = Field(default="")
    finding_type: str = Field(default="")
    statement: str = Field(default="")
    evidence_status: str = Field(default="UNVERIFIED")
    evidence_refs: list[EvidenceRef] = Field(default=[])
    confidence_level: str = Field(default="")
    confidence_basis: str = Field(default="")
    needs_verification: bool = Field(default=False)

    @validator("evidence_status")
    def _ev(cls, v):
        return check_enum(v, EVIDENCE_STATUSES, "evidence_status", allow_blank=False)

    @validator("confidence_level")
    def _conf(cls, v):
        return check_enum(v, CONFIDENCE_LEVELS, "confidence_level")

    @validator("statement", "agent_name", always=True)
    def _req(cls, v, field):
        if not v.strip():
            raise ValueError(f"{field.name} is required")
        return v

    @root_validator
    def _evidence_rule(cls, values):
        if not values.get("evidence_refs"):
            values["needs_verification"] = True
        return values


class RecommendationIn(BaseModel):
    title: str = Field(default="")
    description: str = Field(default="")
    reason: str = Field(default="")
    evidence_refs: list[EvidenceRef] = Field(default=[])
    responsible_department_id: str = Field(default="")
    priority: str = Field(default="MEDIUM")

    @validator("responsible_department_id")
    def _dept(cls, v):
        return check_id(v, "responsible_department_id")

    @validator("title", always=True)
    def _title(cls, v):
        if not v.strip():
            raise ValueError("title is required")
        return v

    @validator("priority")
    def _prio(cls, v):
        return check_enum(v, PRIORITIES, "priority", allow_blank=False)


class AssessmentResultSubmit(BaseModel):
    status: str = Field(default="COMPLETED")
    summary: str = Field(default="")
    incident_pattern_hypothesis: str = Field(default="")
    confirmed_impacts: list[dict[str, Any]] = Field(default=[])
    potential_impacts: list[dict[str, Any]] = Field(default=[])
    contradictions: list[dict[str, Any]] = Field(default=[])
    missing_information: list[str] = Field(default=[])
    findings: list[FindingIn] = Field(default=[])
    recommendations: list[RecommendationIn] = Field(default=[])
    failure_reason: str = Field(default="")

    @validator("status")
    def _status(cls, v):
        return check_enum(v, {"COMPLETED", "FAILED", "PENDING"}, "status", allow_blank=False)

    @root_validator
    def _completed_needs_summary(cls, values):
        if values.get("status") == "COMPLETED" and not (values.get("summary") or "").strip():
            raise ValueError("summary is required when status is COMPLETED")
        return values

    @validator("confirmed_impacts", "potential_impacts", "contradictions")
    def _typed_refs(cls, v):
        return _coerce_impact_refs(v)


# --------------------------------------------------------------- evidence resolution
def collect_refs(result: AssessmentResultSubmit) -> list[tuple[str, str, str]]:
    refs: list[tuple[str, str, str]] = []
    for i, f in enumerate(result.findings):
        for j, r in enumerate(f.evidence_refs):
            refs.append((f"findings[{i}].evidence_refs[{j}]", r.ref_type, r.ref_id))
    for i, rec in enumerate(result.recommendations):
        for j, r in enumerate(rec.evidence_refs):
            refs.append((f"recommendations[{i}].evidence_refs[{j}]", r.ref_type, r.ref_id))
    for name in ("confirmed_impacts", "potential_impacts", "contradictions"):
        for i, item in enumerate(getattr(result, name)):
            for j, r in enumerate(item.get("evidence_refs", [])):
                refs.append((f"{name}[{i}].evidence_refs[{j}]", r["ref_type"], r["ref_id"]))
    return refs


def unresolved(
    result: AssessmentResultSubmit,
    *,
    reports: set[str],
    edges: set[str],
    feedback: set[str],
) -> list[dict[str, str]]:
    """What the backend would reject, given the records that exist in its database."""
    existing = {"REPORT": reports, "GRAPH": edges, "FEEDBACK": feedback}
    return [
        {"field": field, "ref_type": t, "ref_id": rid}
        for field, t, rid in collect_refs(result)
        if rid not in existing[t]
    ]


# ------------------------------------------------ clarified (not code-verified) rules
def check_documented_impact_rules(body: dict[str, Any]) -> list[str]:
    """Problems against the backend owner's written rules for impacts (empty = fine)."""
    problems: list[str] = []
    for section, allowed in (
        ("confirmed_impacts", {"CONFIRMED"}),
        ("potential_impacts", EVIDENCE_STATUSES - {"CONFIRMED"}),
    ):
        for i, item in enumerate(body.get(section, [])):
            status = item.get("evidence_status")
            if status not in EVIDENCE_STATUSES:
                problems.append(f"{section}[{i}]: missing or invalid evidence_status")
            elif status not in allowed:
                problems.append(f"{section}[{i}]: {status} not accepted here")
    return problems
