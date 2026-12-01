"""LangGraph state definition for the assessment workflow (guide 11.10).

Phase 1 defines the STATE ONLY. No nodes, edges or agents exist yet; the
workflow itself arrives in Phase 5.

Design notes
------------
* Each node returns only the keys it owns (guide 11.10).
* List fields that several nodes may append to (findings, contradictions, ...)
  use an ``operator.add`` reducer so parallel specialist nodes merge instead of
  overwriting each other.
* Single-owner fields (one agent's output, final assessment) are plain values.
* Fields typed ``dict[str, Any]`` are OPEN contracts that depend on Sai's backend.
"""

from __future__ import annotations

import operator
from typing import Annotated, Any, TypedDict

from pydantic import TypeAdapter

from .schemas import (
    AgentFinding,
    AgentOutput,
    ConsolidatedAssessment,
    Contradiction,
    EvidenceRef,
    MissingInformation,
    RecommendationProposal,
    VerifiedFeedback,
    WorkflowStatus,
)
from .schemas.base import AssessmentId, IncidentId
from .schemas.coordinator import AgentFailure, CoordinatorOutput, ResilienceOutput
from .schemas.graph import DependencyGraphResponse
from .schemas.reports import IncidentReportContext


class AssessmentState(TypedDict, total=False):
    # --- identity / input (loaded before the first agent runs) ---
    assessment_id: str
    incident_id: str
    reports: list[IncidentReportContext]
    verified_feedback: list[VerifiedFeedback]
    #: OPEN: department/system/resource context shape comes from Sai's backend.
    hospital_context: dict[str, Any]
    #: Legacy Phase 1 opaque mapping; superseded by ``dependency_graphs``.
    dependency_context: dict[str, Any]
    #: Agreed graph-service responses, one per reported root system (appended by the
    #: workflow's graph-loading step).
    dependency_graphs: Annotated[list[DependencyGraphResponse], operator.add]

    # --- one owner per field: each agent's structured output ---
    incident_intelligence: AgentOutput | None
    department_impact: AgentOutput | None
    patient_operations: AgentOutput | None
    pharmacy_continuity: AgentOutput | None
    laboratory_coordination: AgentOutput | None
    resource_coordination: AgentOutput | None
    #: Agent 8 output; guide 14.8 resilience state is backend-owned, so kept opaque.
    resilience_status: dict[str, Any]
    #: Agent 8 typed output (``resilience_status`` is its opaque projection).
    resilience: ResilienceOutput | None
    #: Agent 7 output (consolidated assessment + the lists published to the backend).
    crisis_coordinator: CoordinatorOutput | None
    #: Optional agents that did not produce output (provider error, deadline, bug).
    agent_failures: Annotated[list[AgentFailure], operator.add]

    # --- accumulated across nodes (reducer = list concatenation) ---
    agent_findings: Annotated[list[AgentFinding], operator.add]
    contradictions: Annotated[list[Contradiction], operator.add]
    missing_information: Annotated[list[MissingInformation], operator.add]
    evidence: Annotated[list[EvidenceRef], operator.add]
    recommendations: Annotated[list[RecommendationProposal], operator.add]

    # --- result and run control ---
    final_assessment: ConsolidatedAssessment | None
    workflow_status: WorkflowStatus
    errors: Annotated[list[str], operator.add]


_INCIDENT_ID = TypeAdapter(IncidentId)
_ASSESSMENT_ID = TypeAdapter(AssessmentId)


def initial_state(
    *,
    incident_id: str | None,
    assessment_id: str | None = None,
    reports: list[IncidentReportContext] | None = None,
    verified_feedback: list[VerifiedFeedback] | None = None,
    hospital_context: dict[str, Any] | None = None,
    dependency_context: dict[str, Any] | None = None,
) -> AssessmentState:
    """Build a well-formed starting state with all accumulators empty.

    ``incident_id`` / ``assessment_id`` must follow the agreed ID format
    (``INC-0001`` / ``ASM-0001``); anything else raises ``ValidationError`` here
    instead of crashing a workflow node later. ``incident_id=None`` is allowed: the
    backend can request an assessment by report IDs only (no incident yet).
    """
    if incident_id is not None:
        _INCIDENT_ID.validate_python(incident_id)
    if assessment_id is not None:
        _ASSESSMENT_ID.validate_python(assessment_id)
    state: AssessmentState = {
        "reports": list(reports or []),
        "verified_feedback": list(verified_feedback or []),
        "hospital_context": dict(hospital_context or {}),
        "dependency_context": dict(dependency_context or {}),
        "dependency_graphs": [],
        "incident_intelligence": None,
        "department_impact": None,
        "patient_operations": None,
        "pharmacy_continuity": None,
        "laboratory_coordination": None,
        "resource_coordination": None,
        "resilience_status": {},
        "resilience": None,
        "crisis_coordinator": None,
        "agent_failures": [],
        "agent_findings": [],
        "contradictions": [],
        "missing_information": [],
        "evidence": [],
        "recommendations": [],
        "final_assessment": None,
        "workflow_status": WorkflowStatus.PENDING,
        "errors": [],
    }
    if incident_id is not None:
        state["incident_id"] = incident_id
    if assessment_id is not None:
        state["assessment_id"] = assessment_id
    return state
