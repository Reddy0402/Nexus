"""Consolidated assessment context.

Follows the example response in guide 16.3 plus the Coordinator's output list in
11.8. This is the agent-side structure. The HTTP response shape is Sai's/joint
contract (guide 16.5) and needs an explicit mapper once agreed.
"""

from __future__ import annotations

from typing import Self

from pydantic import Field, model_validator

from .base import AssessmentId, AwareDatetime, IncidentId, NexusModel, NonEmptyStr
from .enums import AssessmentStatus, EvidenceStatus
from .evidence import Confidence
from .findings import (
    Contradiction,
    ImpactItem,
    MissingInformation,
    RecommendationProposal,
)


class ConsolidatedAssessment(NexusModel):
    assessment_id: AssessmentId | None = None
    #: ``None`` when the assessment was requested by report IDs and no incident exists yet.
    incident_id: IncidentId | None = None
    status: AssessmentStatus
    summary: NonEmptyStr
    #: A hypothesis only; cause stays unconfirmed unless verified by an authorised source.
    incident_pattern_hypothesis: str | None = None
    confirmed_impacts: list[ImpactItem] = Field(default_factory=list)
    potential_impacts: list[ImpactItem] = Field(default_factory=list)
    contradictions: list[Contradiction] = Field(default_factory=list)
    missing_information: list[MissingInformation] = Field(default_factory=list)
    outstanding_issues: list[str] = Field(default_factory=list)
    recommendations: list[RecommendationProposal] = Field(default_factory=list)
    recovery_checklist: list[str] = Field(default_factory=list)
    confidence: Confidence | None = None
    created_at: AwareDatetime | None = None

    @model_validator(mode="after")
    def _impacts_in_correct_bucket(self) -> Self:
        """Potential impacts must never be silently upgraded to confirmed (and vice versa)."""
        for item in self.confirmed_impacts:
            if item.evidence_status is not EvidenceStatus.CONFIRMED:
                raise ValueError("confirmed_impacts may only hold CONFIRMED items")
        for item in self.potential_impacts:
            if item.evidence_status is EvidenceStatus.CONFIRMED:
                raise ValueError("potential_impacts must not hold CONFIRMED items")
        return self
