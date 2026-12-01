"""Common agent input / output envelopes (guide 11.1 "AI agent design rules").

Every agent: accepts a defined input schema, returns a structured output with
evidence refs, states uncertainty and missing information, and reports errors
instead of raising on provider failure.
"""

from __future__ import annotations

from typing import Any

from pydantic import Field

from .base import AssessmentId, IncidentId, NexusModel
from .enums import AgentName
from .findings import (
    AgentFinding,
    Contradiction,
    ImpactItem,
    MissingInformation,
    RecommendationProposal,
)
from .graph import DependencyGraphResponse
from .reports import IncidentReportContext, VerifiedFeedback


class AgentInput(NexusModel):
    """Minimum relevant context handed to an agent."""

    assessment_id: AssessmentId | None = None
    incident_id: IncidentId | None = None
    reports: list[IncidentReportContext] = Field(default_factory=list)
    verified_feedback: list[VerifiedFeedback] = Field(default_factory=list)
    #: Findings already produced upstream (e.g. specialists read Agent 1/2 output).
    upstream_findings: list[AgentFinding] = Field(default_factory=list)
    #: Agreed graph-service responses (one per reported root system), already
    #: traversed by the backend. Agents only read them.
    dependency_graphs: list[DependencyGraphResponse] = Field(default_factory=list)
    #: Legacy Phase 1 opaque mapping, superseded by ``dependency_graphs``. Kept so
    #: Phase 1 callers keep working; agents must not rely on any key inside it.
    dependency_context: dict[str, Any] = Field(default_factory=dict)
    #: OPEN: shape of department / hospital context from the backend is undefined.
    hospital_context: dict[str, Any] = Field(default_factory=dict)


class AgentOutput(NexusModel):
    """Structured output of one agent run."""

    agent_name: AgentName
    findings: list[AgentFinding] = Field(default_factory=list)
    impacts: list[ImpactItem] = Field(default_factory=list)
    contradictions: list[Contradiction] = Field(default_factory=list)
    missing_information: list[MissingInformation] = Field(default_factory=list)
    recommendations: list[RecommendationProposal] = Field(default_factory=list)
    #: Non-fatal problems (e.g. provider timeout -> fell back to rules). Safe to show.
    errors: list[str] = Field(default_factory=list)
