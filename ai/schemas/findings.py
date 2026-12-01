"""Findings produced by agents: impacts, contradictions, missing information, proposals."""

from __future__ import annotations

from typing import Literal, Self

from pydantic import Field, model_validator

from .base import (
    AssessmentId,
    AwareDatetime,
    DeptId,
    FindingId,
    NexusModel,
    NonEmptyStr,
    SysId,
    WfId,
)
from .enums import AgentName, Priority
from .evidence import Confidence, EvidenceBacked, EvidenceRef


class ImpactItem(EvidenceBacked):
    """Impact classification for a department / system / workflow.

    ``evidence_status`` carries the classification the guide requires:
    CONFIRMED vs REPORTED vs POTENTIAL vs UNVERIFIED. A graph dependency alone
    is evidence of a *relationship*, so it can justify POTENTIAL, never CONFIRMED.

    System availability and department operational status are deliberately NOT
    merged here; use the enums for each separately where needed.
    """

    department_id: DeptId | None = None
    system_id: SysId | None = None
    workflow_id: WfId | None = None
    statement: NonEmptyStr
    confidence: Confidence | None = None

    @model_validator(mode="after")
    def _needs_a_subject(self) -> Self:
        if not (self.department_id or self.system_id or self.workflow_id):
            raise ValueError("an impact must name a department, system or workflow")
        return self


class Contradiction(NexusModel):
    """Two or more sources that disagree. Always needs human verification."""

    description: NonEmptyStr
    conflicting_refs: list[EvidenceRef] = Field(min_length=2)
    needs_verification: Literal[True] = True


class MissingInformation(NexusModel):
    """Something NEXUS needs a human/department to confirm."""

    description: NonEmptyStr
    requested_from_department_id: DeptId | None = None
    related_refs: list[EvidenceRef] = Field(default_factory=list)


class AgentFinding(EvidenceBacked):
    """Structured individual finding (guide 14.3).

    ``finding_id`` / ``assessment_id`` are optional because they may be assigned
    by the backend on persistence - OPEN question for Sai.
    ``finding_type`` is free text: the guide does not enumerate finding types.
    """

    finding_id: FindingId | None = None
    assessment_id: AssessmentId | None = None
    agent_name: AgentName
    finding_type: NonEmptyStr
    statement: NonEmptyStr
    confidence: Confidence | None = None
    created_at: AwareDatetime | None = None


class RecommendationProposal(NexusModel):
    """A recommendation proposed to a human (guide 14.4).

    There is intentionally no approval/progress field: approval state and action
    execution are owned by the backend and are separate from the proposal.
    ``requires_human_approval`` is pinned to True so an agent cannot emit an
    "auto-execute" recommendation.
    """

    title: NonEmptyStr
    description: NonEmptyStr
    reason: NonEmptyStr
    evidence_refs: list[EvidenceRef] = Field(min_length=1)
    responsible_department_id: DeptId | None = None
    priority: Priority
    requires_human_approval: Literal[True] = True
    originating_agent: AgentName | None = None
