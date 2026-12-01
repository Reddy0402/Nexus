"""Service layer for audit events (§10.7).

Append-only activity history linked to entity IDs. Other services call
create_audit_event(); the API only reads.
"""

import json
import uuid
from datetime import datetime, timezone
from typing import Any, List, Optional, Tuple, Union

from sqlmodel import Session, select, func

from app.models.audit_event import AuditEvent


def _new_id() -> str:
    return str(uuid.uuid4())


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def create_audit_event(
    db: Session,
    *,
    event_type: str,
    entity_type: str,
    entity_id: str,
    actor_label: Optional[str] = None,
    actor_role: Optional[str] = None,
    event_timestamp: Optional[str] = None,
    details: Optional[Union[str, dict]] = None,
) -> AuditEvent:
    """Add a new audit event to the session (caller commits).

    ``details`` is stored as a JSON string (§14.7 structured payload); a dict is serialised.
    """
    if isinstance(details, (dict, list)):
        details = json.dumps(details, default=str)
    now = _now_iso()
    audit = AuditEvent(
        id=_new_id(),
        audit_event_id=_new_id(),
        event_type=event_type or "",
        entity_type=entity_type or "",
        entity_id=entity_id or "",
        actor_label=actor_label or "",
        actor_role=actor_role or "",
        event_timestamp=event_timestamp or now,
        details=details or "",
        created_at=now,
        updated_at=now,
    )
    db.add(audit)
    return audit


def get_audit_event(db: Session, audit_event_id: str) -> Optional[AuditEvent]:
    """Retrieve one audit event by its id or audit_event_id."""
    return db.exec(
        select(AuditEvent).where(
            (AuditEvent.id == audit_event_id) | (AuditEvent.audit_event_id == audit_event_id)
        )
    ).first()


def list_audit_events(
    db: Session,
    *,
    skip: int = 0,
    limit: int = 100,
    event_type: Optional[str] = None,
    entity_type: Optional[str] = None,
    entity_id: Optional[str] = None,
    actor_label: Optional[str] = None,
    actor_role: Optional[str] = None,
    event_timestamp_from: Optional[str] = None,
    event_timestamp_to: Optional[str] = None,
) -> Tuple[List[AuditEvent], int]:
    """List audit events, newest first. Returns (items, total_count)."""
    conditions = []
    if event_type:
        conditions.append(AuditEvent.event_type == event_type)
    if entity_type:
        conditions.append(AuditEvent.entity_type == entity_type)
    if entity_id:
        conditions.append(AuditEvent.entity_id == entity_id)
    if actor_label:
        conditions.append(AuditEvent.actor_label == actor_label)
    if actor_role:
        conditions.append(AuditEvent.actor_role == actor_role)
    if event_timestamp_from:
        conditions.append(AuditEvent.event_timestamp >= event_timestamp_from)
    if event_timestamp_to:
        conditions.append(AuditEvent.event_timestamp <= event_timestamp_to)

    query = select(AuditEvent)
    count_query = select(func.count()).select_from(AuditEvent)
    for c in conditions:
        query = query.where(c)
        count_query = count_query.where(c)

    total = db.exec(count_query).first()
    items = db.exec(
        query.order_by(AuditEvent.event_timestamp.desc(), AuditEvent.created_at.desc())
        .offset(skip)
        .limit(limit)
    ).all()
    return items, total
