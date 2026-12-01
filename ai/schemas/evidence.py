"""Evidence references, confidence and the evidence-integrity rules.

Rules implemented here come from guide section 11.11 ("Evidence and confidence
rules") and 11.1 ("Never convert a potential impact into a confirmed outage
without verification"):

* Every important statement cites evidence OR explicitly says evidence is missing.
* CONFIRMED requires at least one evidence reference.
* POTENTIAL / UNVERIFIED / NEEDS_VERIFICATION / CONTRADICTED must be flagged
  ``needs_verification=True``.
* A numeric score, if present, is a heuristic - not a calibrated probability.
"""

from __future__ import annotations

from typing import Self

from pydantic import Field, model_validator

from .base import IdStr, NexusModel, NonEmptyStr
from .enums import ConfidenceLevel, EvidenceRefType, EvidenceStatus

#: Evidence states that always require human/department verification.
STATUSES_NEEDING_VERIFICATION = frozenset(
    {
        EvidenceStatus.POTENTIAL,
        EvidenceStatus.UNVERIFIED,
        EvidenceStatus.NEEDS_VERIFICATION,
        EvidenceStatus.CONTRADICTED,
    }
)


_REF_PREFIX = {EvidenceRefType.REPORT: "RPT-", EvidenceRefType.GRAPH: "EDGE-"}


class EvidenceRef(NexusModel):
    """Pointer to the thing that supports a statement.

    PROVISIONAL shape: the guide names the three kinds (report ID, graph ref,
    feedback ID) and gives ``GRAPH-ADT-ED-01`` as an *illustrative* graph ref.
    The real graph-reference format depends on Sai's graph service.
    """

    ref_type: EvidenceRefType
    ref_id: IdStr
    note: str | None = None

    @model_validator(mode="after")
    def _ref_id_matches_its_type(self) -> Self:
        """REPORT -> report ID, GRAPH -> edge ID (agreed). FEEDBACK has no confirmed
        ID prefix yet, so it is only checked against the generic ID format."""
        prefix = _REF_PREFIX.get(self.ref_type)
        if prefix and not self.ref_id.startswith(prefix):
            raise ValueError(
                f"a {self.ref_type.value} evidence ref must point to a {prefix}... ID, "
                f"got {self.ref_id!r}"
            )
        return self


class Confidence(NexusModel):
    """Confidence level with a mandatory basis (guide 14.2 ``confidence_basis``)."""

    level: ConfidenceLevel
    basis: NonEmptyStr
    score: float | None = Field(
        default=None,
        ge=0.0,
        le=1.0,
        description="Optional HEURISTIC score. Not a calibrated probability.",
    )


class EvidenceBacked(NexusModel):
    """Mixin base for any statement that asserts something about the situation."""

    evidence_status: EvidenceStatus
    evidence_refs: list[EvidenceRef] = Field(default_factory=list)
    evidence_missing_note: str | None = Field(
        default=None,
        description="Required when evidence_refs is empty: say why evidence is missing.",
    )
    needs_verification: bool = False

    @model_validator(mode="after")
    def _enforce_evidence_rules(self) -> Self:
        if not self.evidence_refs and not (self.evidence_missing_note or "").strip():
            raise ValueError(
                "provide evidence_refs, or explain absence in evidence_missing_note "
                "(guide 12, rule 11)"
            )
        if self.evidence_status is EvidenceStatus.CONFIRMED and not self.evidence_refs:
            raise ValueError("a CONFIRMED statement requires at least one evidence ref")
        if self.evidence_status in STATUSES_NEEDING_VERIFICATION and not self.needs_verification:
            raise ValueError(
                f"{self.evidence_status.value} statements must set needs_verification=True"
            )
        return self
