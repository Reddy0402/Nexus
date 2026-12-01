"""Service layer for recommendation decisions and actions (§14.4, §14.6).

A recommendation is a proposal for a human; approving it never executes or
completes anything. Actions are created only from APPROVED recommendations
and carry their own progress status.
"""

from typing import List, Optional, Tuple

from sqlmodel import Session, func, select

from app.core.errors import NexusError
from app.models.action import Action
from app.models.recommendation import Recommendation
from app.schemas.action import ActionCreate, ActionUpdate
from app.schemas.assessment import RecommendationDecision
from app.services.id_service import next_id
from app.services.audit_event_service import _new_id, _now_iso, create_audit_event


def get_recommendation(db: Session, recommendation_id: str) -> Recommendation:
    rec = db.exec(select(Recommendation).where(Recommendation.recommendation_id == recommendation_id)).first()
    if not rec:
        raise NexusError(404, "NOT_FOUND", f"Recommendation {recommendation_id} not found", {"recommendation_id": recommendation_id})
    return rec


def list_recommendations(
    db: Session,
    *,
    skip: int = 0,
    limit: int = 100,
    assessment_id: Optional[str] = None,
    approval_status: Optional[str] = None,
    responsible_department_id: Optional[str] = None,
) -> Tuple[List[Recommendation], int]:
    q = select(Recommendation)
    cq = select(func.count()).select_from(Recommendation)
    for col, val in (
        (Recommendation.assessment_id, assessment_id),
        (Recommendation.approval_status, approval_status.upper() if approval_status else None),
        (Recommendation.responsible_department_id, responsible_department_id),
    ):
        if val:
            q, cq = q.where(col == val), cq.where(col == val)
    total = db.exec(cq).first()
    return db.exec(q.order_by(Recommendation.created_at).offset(skip).limit(limit)).all(), total


def decide_recommendation(db: Session, recommendation_id: str, dec: RecommendationDecision) -> Recommendation:
    rec = get_recommendation(db, recommendation_id)
    if rec.approval_status != "AWAITING_APPROVAL":
        raise NexusError(
            409,
            "CONFLICT",
            f"Recommendation {recommendation_id} already {rec.approval_status}",
            {"approval_status": rec.approval_status},
        )
    now = _now_iso()
    rec.approval_status = dec.decision
    rec.approval_actor = dec.actor_label
    rec.approval_comment = dec.comment
    if dec.decision == "APPROVED":
        rec.approved_at = now
    else:
        rec.rejected_at = now
    rec.updated_at = now
    db.add(rec)
    create_audit_event(
        db,
        event_type=f"recommendation_{dec.decision.lower()}",
        entity_type="recommendation",
        entity_id=rec.recommendation_id,
        actor_label=dec.actor_label,
        actor_role=dec.actor_role,
        event_timestamp=now,
        details={"decision": dec.decision, "comment": dec.comment, "assessment_id": rec.assessment_id},
    )
    db.commit()
    db.refresh(rec)
    return rec


def create_action(db: Session, act: ActionCreate) -> Action:
    rec = get_recommendation(db, act.recommendation_id)
    if rec.approval_status != "APPROVED":
        raise NexusError(
            409,
            "CONFLICT",
            "An action can only be created from an APPROVED recommendation",
            {"approval_status": rec.approval_status},
        )
    now = _now_iso()
    action_id = next_id(db, "ACT")
    action = Action(
        id=action_id,
        created_at=now,
        updated_at=now,
        action_id=action_id,
        recommendation_id=rec.recommendation_id,
        title=act.title or rec.title,
        assigned_department_id=act.assigned_department_id or rec.responsible_department_id,
        assigned_owner_label=act.assigned_owner_label,
        approval_status="APPROVED",
        progress_status="NOT_STARTED",
    )
    db.add(action)
    create_audit_event(
        db,
        event_type="action_assigned",
        entity_type="action",
        entity_id=action.action_id,
        actor_label=act.actor_label,
        actor_role=act.actor_role,
        event_timestamp=now,
        details={
            "recommendation_id": rec.recommendation_id,
            "assigned_department_id": action.assigned_department_id,
            "assigned_owner_label": action.assigned_owner_label,
        },
    )
    db.commit()
    db.refresh(action)
    return action


def get_action(db: Session, action_id: str) -> Action:
    action = db.exec(select(Action).where(Action.action_id == action_id)).first()
    if not action:
        raise NexusError(404, "NOT_FOUND", f"Action {action_id} not found", {"action_id": action_id})
    return action


def update_action(db: Session, action_id: str, upd: ActionUpdate) -> Action:
    action = get_action(db, action_id)
    old = action.progress_status
    now = _now_iso()
    if upd.progress_status:
        action.progress_status = upd.progress_status
        action.completed_at = now if upd.progress_status == "COMPLETED" else ""
    if upd.progress_note:
        action.progress_note = upd.progress_note
    if upd.assigned_owner_label:
        action.assigned_owner_label = upd.assigned_owner_label
    action.updated_at = now
    db.add(action)
    create_audit_event(
        db,
        event_type="action_status_updated",
        entity_type="action",
        entity_id=action.action_id,
        actor_label=upd.actor_label,
        actor_role=upd.actor_role,
        event_timestamp=now,
        details={"old_progress_status": old, "new_progress_status": action.progress_status, "progress_note": action.progress_note},
    )
    db.commit()
    db.refresh(action)
    return action


def list_actions(
    db: Session,
    *,
    skip: int = 0,
    limit: int = 100,
    recommendation_id: Optional[str] = None,
    progress_status: Optional[str] = None,
    assigned_department_id: Optional[str] = None,
) -> Tuple[List[Action], int]:
    q = select(Action)
    cq = select(func.count()).select_from(Action)
    for col, val in (
        (Action.recommendation_id, recommendation_id),
        (Action.progress_status, progress_status.upper() if progress_status else None),
        (Action.assigned_department_id, assigned_department_id),
    ):
        if val:
            q, cq = q.where(col == val), cq.where(col == val)
    total = db.exec(cq).first()
    return db.exec(q.order_by(Action.created_at).offset(skip).limit(limit)).all(), total
