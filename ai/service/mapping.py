"""Outbound contract: Crisis Coordinator output -> ``POST /assessments/{id}/result`` body.

Field names and accepted values follow the backend's ``AssessmentResultSubmit`` (read from
``origin/main``; mirrored for tests in ``tests/contract/backend_mirror.py``):

* ``confidence`` is flattened to ``confidence_level`` + ``confidence_basis`` (a nested
  ``confidence`` would be silently dropped; ``score`` has no home and is not sent);
* ``None`` becomes ``""`` (every backend string is non-nullable except ``EvidenceRef.note``);
* ``Contradiction.conflicting_refs`` is sent as ``evidence_refs`` (the only key the backend
  validates and resolves);
* ``MissingInformation`` is flattened to a string that keeps the department and cited IDs;
* ``requires_human_approval`` / ``originating_agent`` are not sent (unsupported fields);
* every impact carries ``evidence_status``; CONFIRMED -> ``confirmed_impacts``, all other
  statuses -> ``potential_impacts``;
* FAILED / PENDING bodies contain ONLY ``status`` and ``failure_reason`` (the backend still
  fully validates them at parse time and discards any list).

Outbound models use ``extra="forbid"`` so an unsupported field can never be sent by accident.
"""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from ..schemas import (
    AgentFinding,
    Contradiction,
    CoordinatorOutput,
    EvidenceRef,
    ImpactItem,
    MissingInformation,
    RecommendationProposal,
)
from ..schemas.base import ID_PATTERN

_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_MAX_REASON = 2000
PENDING_REASON = "LLM provider unavailable"

EvidenceStatusLit = Literal[
    "CONFIRMED", "REPORTED", "POTENTIAL", "UNVERIFIED", "CONTRADICTED", "NEEDS_VERIFICATION"
]


class _Out(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CallbackRef(_Out):
    ref_type: Literal["REPORT", "GRAPH", "FEEDBACK"]
    ref_id: str = Field(min_length=1, max_length=128, pattern=ID_PATTERN)
    note: str = ""


class CallbackFinding(_Out):
    agent_name: str = Field(min_length=1)
    finding_type: str
    statement: str = Field(min_length=1)
    evidence_status: EvidenceStatusLit
    evidence_refs: list[CallbackRef]
    confidence_level: Literal["", "LOW", "MEDIUM", "HIGH"]
    confidence_basis: str
    needs_verification: bool


class CallbackRecommendation(_Out):
    title: str = Field(min_length=1)
    description: str
    reason: str
    evidence_refs: list[CallbackRef]
    responsible_department_id: str = Field(
        pattern=r"^(?:|[A-Z]{2,6}-[A-Z0-9]+(?:-[A-Z0-9]+)*)$", max_length=128
    )
    priority: Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"]


class CompletedBody(_Out):
    status: Literal["COMPLETED"] = "COMPLETED"
    summary: str = Field(min_length=1)
    incident_pattern_hypothesis: str
    confirmed_impacts: list[dict[str, Any]]
    potential_impacts: list[dict[str, Any]]
    contradictions: list[dict[str, Any]]
    missing_information: list[str]
    findings: list[CallbackFinding]
    recommendations: list[CallbackRecommendation]
    failure_reason: str = ""


# ---------------------------------------------------------------------------- pieces
def _clean(text: str | None) -> str:
    return _CONTROL.sub(" ", text or "").strip()


def _ref(ref: EvidenceRef) -> dict[str, str]:
    return CallbackRef(
        ref_type=ref.ref_type.value, ref_id=ref.ref_id, note=_clean(ref.note)
    ).model_dump()


def _refs(refs: list[EvidenceRef]) -> list[dict[str, str]]:
    return [_ref(r) for r in refs]


def _finding(f: AgentFinding) -> CallbackFinding:
    conf = f.confidence
    return CallbackFinding(
        agent_name=f.agent_name.value,
        finding_type=_clean(f.finding_type),
        statement=_clean(f.statement),
        evidence_status=f.evidence_status.value,
        evidence_refs=[CallbackRef(**r) for r in _refs(f.evidence_refs)],
        confidence_level=conf.level.value if conf else "",
        confidence_basis=_clean(conf.basis) if conf else "",
        needs_verification=f.needs_verification,
    )


def _recommendation(r: RecommendationProposal) -> CallbackRecommendation:
    return CallbackRecommendation(
        title=_clean(r.title),
        description=_clean(r.description),
        reason=_clean(r.reason),
        evidence_refs=[CallbackRef(**x) for x in _refs(r.evidence_refs)],
        responsible_department_id=r.responsible_department_id or "",
        priority=r.priority.value,
    )


def _impact(item: ImpactItem) -> dict[str, Any]:
    """Impacts are free-form dicts on the backend; this shape is ours (documented)."""
    out: dict[str, Any] = {}
    for key in ("department_id", "system_id", "workflow_id"):
        if getattr(item, key):
            out[key] = getattr(item, key)
    out["statement"] = _clean(item.statement)
    out["evidence_status"] = item.evidence_status.value
    out["needs_verification"] = item.needs_verification
    out["evidence_refs"] = _refs(item.evidence_refs)
    if item.confidence:
        out["confidence_level"] = item.confidence.level.value
        out["confidence_basis"] = _clean(item.confidence.basis)
    if not item.evidence_refs and (item.evidence_missing_note or "").strip():
        out["evidence_missing_note"] = _clean(item.evidence_missing_note)
    return out


def _contradiction(c: Contradiction) -> dict[str, Any]:
    return {
        "description": _clean(c.description),
        "needs_verification": True,
        "evidence_refs": _refs(c.conflicting_refs),
    }


def _missing(item: MissingInformation) -> str:
    text = _clean(item.description)
    if item.requested_from_department_id and item.requested_from_department_id not in text:
        text += f" (requested from {item.requested_from_department_id})"
    if item.related_refs:
        ids = ", ".join(dict.fromkeys(r.ref_id for r in item.related_refs[:8]))
        text += f" [related: {ids}]"
    return text


# ----------------------------------------------------------------------------- bodies
def build_completed_body(output: CoordinatorOutput) -> dict[str, Any]:
    """The COMPLETED callback body. Raises ``ValueError`` (pydantic) if anything is malformed."""
    a = output.assessment
    body = CompletedBody(
        summary=_clean(a.summary),
        incident_pattern_hypothesis=_clean(a.incident_pattern_hypothesis),
        confirmed_impacts=[_impact(i) for i in a.confirmed_impacts],
        potential_impacts=[_impact(i) for i in a.potential_impacts],
        contradictions=[_contradiction(c) for c in output.contradictions],
        missing_information=[_missing(m) for m in output.missing_information],
        findings=[_finding(f) for f in output.findings],
        recommendations=[_recommendation(r) for r in output.recommendations],
    )
    return body.model_dump(mode="json")


def _reason(text: str) -> str:
    return (_clean(text) or "Assessment failed")[:_MAX_REASON]


def build_failed_body(reason: str) -> dict[str, str]:
    return {"status": "FAILED", "failure_reason": _reason(reason)}


def build_pending_body(reason: str = PENDING_REASON) -> dict[str, str]:
    return {"status": "PENDING", "failure_reason": _reason(reason)}
