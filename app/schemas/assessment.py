"""Schemas for assessments, findings and recommendations (§14.3, §14.4, §16).

Agent logic lives elsewhere (ai/); the backend only validates and persists
the structured output it is handed (§16.5).
"""

from typing import Any, Dict, List

from pydantic import BaseModel, Field, root_validator, validator

from app.schemas.common import (
    APPROVAL_STATUSES,
    CONFIDENCE_LEVELS,
    EVIDENCE_STATUSES,
    PRIORITIES,
    json_list,
    check_enum,
    check_id,
)


class AssessmentRequest(BaseModel):
    """POST /assessments body (§16.2)."""

    incident_id: str = Field(default="")
    report_ids: List[str] = Field(default=[])
    include_verified_feedback: bool = Field(default=True)
    requested_by: str = Field(default="")

    @validator("incident_id")
    def _iid(cls, v):
        return check_id(v, "incident_id")

    @validator("report_ids", each_item=True)
    def _rids(cls, v):
        return check_id(v, "report_ids", allow_blank=False)

    @root_validator
    def _need_target(cls, values):
        if not values.get("incident_id") and not values.get("report_ids"):
            raise ValueError("incident_id or report_ids is required")
        return values


EVIDENCE_REF_TYPES = {"REPORT", "GRAPH", "FEEDBACK"}


class EvidenceRef(BaseModel):
    """A citation that must resolve to a real backend record.

    REPORT   -> ref_id is a report_id         (GET /reports/{report_id})
    FEEDBACK -> ref_id is a feedback_id       (GET /feedback/{feedback_id})
    GRAPH    -> ref_id is an edge_id          (a path is cited as several refs, one per edge)
    """

    ref_type: str = Field(default="")
    ref_id: str = Field(default="")
    note: str = Field(default="")

    @validator("ref_type", always=True)
    def _type(cls, v):
        return check_enum(v, EVIDENCE_REF_TYPES, "ref_type", allow_blank=False)

    @validator("ref_id", always=True)
    def _id(cls, v):
        return check_id(v, "ref_id", allow_blank=False)

    @validator("note", pre=True, always=True)
    def _note(cls, v):
        return "" if v is None else v

    class Config:
        extra = "forbid"


def _coerce_impact_refs(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Impacts/contradictions are free-form dicts, but any evidence_refs inside must be typed."""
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
    evidence_refs: List[EvidenceRef] = Field(default=[])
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
        # §12 rule 11: a statement without evidence references must be flagged for verification.
        if not values.get("evidence_refs"):
            values["needs_verification"] = True
        return values


class RecommendationIn(BaseModel):
    title: str = Field(default="")
    description: str = Field(default="")
    reason: str = Field(default="")
    evidence_refs: List[EvidenceRef] = Field(default=[])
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
    """Structured assessment output persisted by the orchestration layer."""

    status: str = Field(
        default="COMPLETED",
        description="COMPLETED | FAILED | PENDING (PENDING returns the job to the queue, e.g. provider unavailable)",
    )
    summary: str = Field(default="")
    incident_pattern_hypothesis: str = Field(default="")
    confirmed_impacts: List[Dict[str, Any]] = Field(default=[])
    potential_impacts: List[Dict[str, Any]] = Field(default=[])
    contradictions: List[Dict[str, Any]] = Field(default=[])
    missing_information: List[str] = Field(default=[])
    findings: List[FindingIn] = Field(default=[])
    recommendations: List[RecommendationIn] = Field(default=[])
    failure_reason: str = Field(default="")

    @validator("status")
    def _status(cls, v):
        return check_enum(v, {"COMPLETED", "FAILED", "PENDING"}, "status", allow_blank=False)

    @root_validator
    def _completed_needs_summary(cls, values):
        # COMPLETED is final (a second result gets 409), so an empty "completed" assessment
        # from a mapper bug must be rejected instead of stored.
        if values.get("status") == "COMPLETED" and not (values.get("summary") or "").strip():
            raise ValueError("summary is required when status is COMPLETED")
        return values

    @validator("confirmed_impacts", "potential_impacts", "contradictions")
    def _typed_refs(cls, v):
        return _coerce_impact_refs(v)


class FindingResponse(BaseModel):
    finding_id: str = Field(default="")
    assessment_id: str = Field(default="")
    agent_name: str = Field(default="")
    finding_type: str = Field(default="")
    statement: str = Field(default="")
    evidence_status: str = Field(default="")
    evidence_refs: List[EvidenceRef] = Field(default=[])
    confidence_level: str = Field(default="")
    confidence_basis: str = Field(default="")
    needs_verification: bool = Field(default=False)
    created_at: str = Field(default="")

    @validator("evidence_refs", pre=True)
    def _dec(cls, v):
        return json_list(v)

    class Config:
        orm_mode = True


class RecommendationResponse(BaseModel):
    recommendation_id: str = Field(default="")
    assessment_id: str = Field(default="")
    title: str = Field(default="")
    description: str = Field(default="")
    reason: str = Field(default="")
    evidence_refs: List[EvidenceRef] = Field(default=[])
    responsible_department_id: str = Field(default="")
    priority: str = Field(default="MEDIUM")
    approval_status: str = Field(default="AWAITING_APPROVAL")
    approval_actor: str = Field(default="")
    approval_comment: str = Field(default="")
    approved_at: str = Field(default="")
    rejected_at: str = Field(default="")
    created_at: str = Field(default="")
    updated_at: str = Field(default="")

    @validator("evidence_refs", pre=True)
    def _dec(cls, v):
        return json_list(v)

    class Config:
        orm_mode = True


class RecommendationListResponse(BaseModel):
    items: List[RecommendationResponse]
    total: int
    skip: int
    limit: int


class RecommendationDecision(BaseModel):
    """Approve or reject a recommendation. Approval is not execution."""

    decision: str = Field(default="", description="APPROVED | REJECTED")
    actor_label: str = Field(default="")
    actor_role: str = Field(default="")
    comment: str = Field(default="")

    @validator("decision", always=True)
    def _dec(cls, v):
        return check_enum(v, APPROVAL_STATUSES - {"AWAITING_APPROVAL"}, "decision", allow_blank=False)


class AssessmentResponse(BaseModel):
    assessment_id: str = Field(default="")
    incident_id: str = Field(default="")
    status: str = Field(default="PENDING")
    summary: str = Field(default="")
    incident_pattern_hypothesis: str = Field(default="")
    requested_by: str = Field(default="")
    include_verified_feedback: bool = Field(default=True)
    report_ids: List[str] = Field(default=[])
    confirmed_impacts: List[Dict[str, Any]] = Field(default=[])
    potential_impacts: List[Dict[str, Any]] = Field(default=[])
    contradictions: List[Dict[str, Any]] = Field(default=[])
    missing_information: List[str] = Field(default=[])
    findings: List[FindingResponse] = Field(default=[])
    recommendations: List[RecommendationResponse] = Field(default=[])
    failure_reason: str = Field(default="")
    created_at: str = Field(default="")
    completed_at: str = Field(default="")

    @validator("report_ids", "confirmed_impacts", "potential_impacts", "contradictions", "missing_information", pre=True)
    def _dec(cls, v):
        return json_list(v)


class AssessmentListResponse(BaseModel):
    items: List[AssessmentResponse]
    total: int
    skip: int
    limit: int


class ProcessPendingResponse(BaseModel):
    processed: int = Field(default=0)
    completed: int = Field(default=0)
    dispatched: int = Field(default=0, description="Jobs sent to the AI service (result arrives by callback)")
    still_pending: int = Field(default=0)
    deferred_reason: str = Field(default="")
