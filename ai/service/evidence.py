"""Job-scoped evidence validation for the callback body.

The backend only checks that a cited record exists *somewhere* (any report, any graph edge).
NEXUS is stricter on purpose: every reference must come from THIS job's own inputs, i.e. the
dispatched reports, the embedded dependency-graph edges and the dispatched verified feedback.
A reference that fails this check is a bug (a fabricated or stale citation) and is caught
before anything is sent.

Field paths follow the backend's ``collect_refs`` so a local finding can be compared with a
backend ``UNRESOLVED_EVIDENCE_REF`` response.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

from ..runner import AssessmentInputs

IMPACT_SECTIONS = ("confirmed_impacts", "potential_impacts", "contradictions")


@dataclass(frozen=True)
class EvidenceScope:
    report_ids: frozenset[str]
    edge_ids: frozenset[str]
    feedback_ids: frozenset[str]

    @classmethod
    def from_inputs(cls, inputs: AssessmentInputs) -> EvidenceScope:
        return cls(
            report_ids=frozenset(r.report_id for r in inputs.reports),
            edge_ids=frozenset(e.edge_id for g in inputs.dependency_graphs for e in g.edges),
            feedback_ids=frozenset(f.feedback_id for f in inputs.verified_feedback),
        )

    def contains(self, ref_type: str, ref_id: str) -> bool:
        pool = {
            "REPORT": self.report_ids,
            "GRAPH": self.edge_ids,
            "FEEDBACK": self.feedback_ids,
        }.get(ref_type, frozenset())
        return ref_id in pool


def iter_refs(body: dict[str, Any]) -> Iterator[tuple[str, str, str]]:
    """Every (field path, ref_type, ref_id) the backend would check."""
    for i, finding in enumerate(body.get("findings", [])):
        for j, ref in enumerate(finding.get("evidence_refs", [])):
            yield f"findings[{i}].evidence_refs[{j}]", ref["ref_type"], ref["ref_id"]
    for i, rec in enumerate(body.get("recommendations", [])):
        for j, ref in enumerate(rec.get("evidence_refs", [])):
            yield f"recommendations[{i}].evidence_refs[{j}]", ref["ref_type"], ref["ref_id"]
    for section in IMPACT_SECTIONS:
        for i, item in enumerate(body.get(section, [])):
            for j, ref in enumerate(item.get("evidence_refs", [])):
                yield f"{section}[{i}].evidence_refs[{j}]", ref["ref_type"], ref["ref_id"]


def find_unresolved(body: dict[str, Any], scope: EvidenceScope) -> list[dict[str, str]]:
    """References that do not come from this job's inputs (same shape as the backend's list)."""
    return [
        {"field": path, "ref_type": ref_type, "ref_id": ref_id}
        for path, ref_type, ref_id in iter_refs(body)
        if not scope.contains(ref_type, ref_id)
    ]


def find_hidden_refs(body: dict[str, Any]) -> list[str]:
    """Reference lists under any key except ``evidence_refs`` in the free-form sections.

    The backend validates (and resolves) only ``evidence_refs``; refs under another key would
    be stored unchecked. We never emit any, and this proves it.
    """
    hidden: list[str] = []
    for section in IMPACT_SECTIONS:
        for i, item in enumerate(body.get(section, [])):
            for key, value in item.items():
                if key != "evidence_refs" and _looks_like_refs(value):
                    hidden.append(f"{section}[{i}].{key}")
    return hidden


def _looks_like_refs(value: Any) -> bool:
    return (
        isinstance(value, list)
        and bool(value)
        and all(isinstance(v, dict) and "ref_id" in v for v in value)
    )


def describe(unresolved: list[dict[str, str]], limit: int = 10) -> str:
    """Content-free text for a ``failure_reason`` (IDs only)."""
    shown = ", ".join(f"{u['ref_type']}:{u['ref_id']} ({u['field']})" for u in unresolved[:limit])
    more = f" (+{len(unresolved) - limit} more)" if len(unresolved) > limit else ""
    return f"{len(unresolved)} evidence reference(s) do not exist: {shown}{more}"
