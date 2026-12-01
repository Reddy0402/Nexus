"""Service layer for human feedback / corrections (§14.5).

Corrections are stored as separate records linked to the original finding;
the finding itself is never modified.
"""

import json
from typing import List, Optional, Tuple

from sqlmodel import Session, func, select

from app.core.errors import NexusError
from app.models.agent_finding import AgentFinding
from app.models.human_feedback import HumanFeedback
from app.schemas.feedback import FeedbackCreate
from app.services.id_service import next_id
from app.services.audit_event_service import _new_id, _now_iso, create_audit_event


def create_feedback(db: Session, fb: FeedbackCreate) -> HumanFeedback:
    finding = db.exec(select(AgentFinding).where(AgentFinding.finding_id == fb.finding_id)).first()
    if not finding:
        raise NexusError(404, "NOT_FOUND", f"Finding {fb.finding_id} not found", {"finding_id": fb.finding_id})
    now = _now_iso()
    feedback_id = next_id(db, "FB")
    row = HumanFeedback(
        id=feedback_id,
        created_at=now,
        updated_at=now,
        feedback_id=feedback_id,
        finding_id=fb.finding_id,
        original_finding_snapshot=json.dumps(finding.dict(), default=str),
        correction_text=fb.correction_text,
        verified_status=fb.verified_status,
        reviewer_role=fb.reviewer_role,
        reviewer_label=fb.reviewer_label,
        related_department_id=fb.related_department_id,
        supersedes_finding=fb.supersedes_finding,
    )
    db.add(row)
    create_audit_event(
        db,
        event_type="human_correction",
        entity_type="human_feedback",
        entity_id=row.feedback_id,
        actor_label=fb.reviewer_label,
        actor_role=fb.reviewer_role,
        event_timestamp=now,
        details={
            "finding_id": fb.finding_id,
            "verified_status": fb.verified_status,
            "related_department_id": fb.related_department_id,
            "supersedes_finding": fb.supersedes_finding,
        },
    )
    db.commit()
    db.refresh(row)
    return row


def list_feedback(
    db: Session,
    *,
    skip: int = 0,
    limit: int = 100,
    finding_id: Optional[str] = None,
    related_department_id: Optional[str] = None,
    verified_status: Optional[str] = None,
) -> Tuple[List[HumanFeedback], int]:
    q = select(HumanFeedback)
    cq = select(func.count()).select_from(HumanFeedback)
    for col, val in (
        (HumanFeedback.finding_id, finding_id),
        (HumanFeedback.related_department_id, related_department_id),
        (HumanFeedback.verified_status, verified_status.upper() if verified_status else None),
    ):
        if val:
            q, cq = q.where(col == val), cq.where(col == val)
    total = db.exec(cq).first()
    return db.exec(q.order_by(HumanFeedback.created_at.desc()).offset(skip).limit(limit)).all(), total


def get_feedback(db: Session, feedback_id: str) -> HumanFeedback:
    row = db.exec(select(HumanFeedback).where(HumanFeedback.feedback_id == feedback_id)).first()
    if not row:
        raise NexusError(404, "NOT_FOUND", f"Feedback {feedback_id} not found", {"feedback_id": feedback_id})
    return row
