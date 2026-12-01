"""Helpers shared by the agents: evidence references and integrity checks."""

from __future__ import annotations

from collections.abc import Iterable

from ..errors import EvidenceIntegrityError
from ..schemas import (
    AgentOutput,
    EvidenceRef,
    EvidenceRefType,
    EvidenceStatus,
)
from ..schemas.evidence import STATUSES_NEEDING_VERIFICATION

#: Higher = stronger evidence. Used only to pick the strongest of several claims.
_STRENGTH = {
    EvidenceStatus.CONFIRMED: 5,
    EvidenceStatus.REPORTED: 4,
    EvidenceStatus.POTENTIAL: 3,
    EvidenceStatus.NEEDS_VERIFICATION: 2,
    EvidenceStatus.UNVERIFIED: 2,
    EvidenceStatus.CONTRADICTED: 1,
}


def report_ref(report_id: str, note: str | None = None) -> EvidenceRef:
    return EvidenceRef(ref_type=EvidenceRefType.REPORT, ref_id=report_id, note=note)


def graph_ref(edge_id: str, note: str | None = None) -> EvidenceRef:
    return EvidenceRef(ref_type=EvidenceRefType.GRAPH, ref_id=edge_id, note=note)


def feedback_ref(feedback_id: str, note: str | None = None) -> EvidenceRef:
    return EvidenceRef(ref_type=EvidenceRefType.FEEDBACK, ref_id=feedback_id, note=note)


def dedupe_refs(refs: Iterable[EvidenceRef]) -> list[EvidenceRef]:
    """Unique by (type, id); the first note wins. Order is preserved."""
    seen: dict[tuple[str, str], EvidenceRef] = {}
    for ref in refs:
        seen.setdefault((ref.ref_type.value, ref.ref_id), ref)
    return list(seen.values())


def needs_verification(status: EvidenceStatus) -> bool:
    return status in STATUSES_NEEDING_VERIFICATION


def stronger(a: EvidenceStatus, b: EvidenceStatus) -> EvidenceStatus:
    return a if _STRENGTH[a] >= _STRENGTH[b] else b


def collect_refs(output: AgentOutput) -> list[EvidenceRef]:
    """Every evidence reference an agent output cites, anywhere."""
    refs: list[EvidenceRef] = []
    for finding in output.findings:
        refs.extend(finding.evidence_refs)
    for impact in output.impacts:
        refs.extend(impact.evidence_refs)
    for contradiction in output.contradictions:
        refs.extend(contradiction.conflicting_refs)
    for missing in output.missing_information:
        refs.extend(missing.related_refs)
    for recommendation in output.recommendations:
        refs.extend(recommendation.evidence_refs)
    return refs


def check_evidence_integrity(
    refs: Iterable[EvidenceRef],
    *,
    report_ids: Iterable[str],
    edge_ids: Iterable[str],
    feedback_ids: Iterable[str] = (),
) -> None:
    """Raise if any cited ref does not exist in the data the agent was given.

    This is the "never invent evidence references" guard (guide 11.11).
    """
    known = {
        EvidenceRefType.REPORT: set(report_ids),
        EvidenceRefType.GRAPH: set(edge_ids),
        EvidenceRefType.FEEDBACK: set(feedback_ids),
    }
    bad = sorted(
        f"{ref.ref_type.value}:{ref.ref_id}"
        for ref in refs
        if ref.ref_id not in known[ref.ref_type]
    )
    if bad:
        raise EvidenceIntegrityError(f"evidence refs not present in agent input: {bad}")
