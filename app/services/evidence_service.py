"""Evidence-reference resolution (agreed contract with the AI layer).

Every evidence reference on a persisted assessment must resolve to a real record:
- REPORT   -> an existing report_id
- FEEDBACK -> an existing feedback_id
- GRAPH    -> an edge_id present in the dependency graph

If any reference does not resolve, the whole persist is rejected (nothing is saved)
with HTTP 422 ``UNRESOLVED_EVIDENCE_REF`` listing every bad reference.
"""

from typing import Any, Dict, List, Tuple

from sqlmodel import Session, select

from app.core.errors import NexusError
from app.models.human_feedback import HumanFeedback
from app.models.incident_report import IncidentReport
from app.schemas.assessment import AssessmentResultSubmit
from app.services.graph_service import graph_service

RefEntry = Tuple[str, str, str]  # (field path, ref_type, ref_id)


def collect_refs(result: AssessmentResultSubmit) -> List[RefEntry]:
    """Every evidence reference in the result, with the field path it came from."""
    refs: List[RefEntry] = []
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


def find_unresolved(db: Session, refs: List[RefEntry]) -> List[Dict[str, Any]]:
    by_type: Dict[str, set] = {"REPORT": set(), "FEEDBACK": set(), "GRAPH": set()}
    for _, t, rid in refs:
        by_type[t].add(rid)

    existing: Dict[str, set] = {"REPORT": set(), "FEEDBACK": set(), "GRAPH": set()}
    if by_type["REPORT"]:
        existing["REPORT"] = set(
            db.exec(select(IncidentReport.report_id).where(IncidentReport.report_id.in_(by_type["REPORT"]))).all()
        )
    if by_type["FEEDBACK"]:
        existing["FEEDBACK"] = set(
            db.exec(select(HumanFeedback.feedback_id).where(HumanFeedback.feedback_id.in_(by_type["FEEDBACK"]))).all()
        )
    if by_type["GRAPH"]:
        if not graph_service.is_loaded():
            graph_service.load()
        existing["GRAPH"] = {rid for rid in by_type["GRAPH"] if graph_service.edge_exists(rid)}

    return [
        {"field": field, "ref_type": t, "ref_id": rid}
        for field, t, rid in refs
        if rid not in existing[t]
    ]


def ensure_refs_resolve(db: Session, result: AssessmentResultSubmit) -> None:
    """Raise UNRESOLVED_EVIDENCE_REF (422) if any reference is unknown; otherwise return."""
    bad = find_unresolved(db, collect_refs(result))
    if bad:
        noun = "reference does" if len(bad) == 1 else "references do"
        raise NexusError(422, "UNRESOLVED_EVIDENCE_REF", f"{len(bad)} evidence {noun} not exist", bad)
