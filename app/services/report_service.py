"""Service layer for incident reports (§10.4).

Business logic for report submission, retrieval, listing, and update.
Handles idempotency (duplicate detection), offline queueing and audit events.
Raw reports are never overwritten to match later AI interpretations.
"""

import json
from typing import Any, Dict, List, Optional, Tuple

from sqlmodel import Session, select, func

from app.models.consolidated_incident import ConsolidatedIncident
from app.models.incident_report import IncidentReport
from app.models.platform_state import PlatformState
from app.models.sync_queue import SyncQueue
from app.schemas.report import IncidentReportCreate, IncidentReportUpdate
from app.services.id_service import next_id
from app.services.audit_event_service import (
    create_audit_event as _create_audit_event,
    _new_id,
    _now_iso,
)


def is_offline(db: Session) -> bool:
    state = db.exec(select(PlatformState)).first()
    return bool(state and state.mode == "OFFLINE")


def _refresh_queue_count(db: Session) -> None:
    state = db.exec(select(PlatformState)).first()
    if not state:
        return
    state.queued_report_count = (
        db.exec(select(func.count()).select_from(SyncQueue).where(SyncQueue.sync_status != "SYNCED")).first() or 0
    )
    db.add(state)


def get_by_idempotency_key(db: Session, key: str) -> Optional[IncidentReport]:
    return db.exec(select(IncidentReport).where(IncidentReport.idempotency_key == key)).first()


def persist_report(
    db: Session,
    report_in: IncidentReportCreate,
    actor_label: Optional[str] = None,
    *,
    synced_from_queue: bool = False,
) -> Tuple[IncidentReport, bool]:
    """Store a report and assign its RPT-NNNN ID. Idempotent on ``idempotency_key``.

    Returns (report, created); a retried key returns the same report (same report_id).
    The caller commits is NOT required: this function commits.
    """
    existing = get_by_idempotency_key(db, report_in.idempotency_key)
    if existing:
        return existing, False

    now = _now_iso()
    report_id = next_id(db, "RPT")
    report = IncidentReport(
        id=report_id,
        created_at=now,
        updated_at=now,
        report_id=report_id,
        idempotency_key=report_in.idempotency_key,
        department_id=report_in.department_id,
        system_id=report_in.system_id,
        occurred_at=report_in.occurred_at,
        reported_at=report_in.reported_at or now,
        description=report_in.description,
        severity=report_in.severity,
        source=report_in.source,
        verification_status=report_in.verification_status,
        operational_impact=report_in.operational_impact,
        workaround_status=report_in.workaround_status,
        additional_information_required=report_in.additional_information_required,
        report_status=report_in.report_status,
        sync_status="SYNCED" if synced_from_queue else report_in.sync_status,
    )
    db.add(report)
    _create_audit_event(
        db,
        event_type="report_submitted",
        entity_type="incident_report",
        entity_id=report.report_id,
        actor_label=actor_label,
        event_timestamp=report.reported_at,
        details={
            "department_id": report.department_id,
            "system_id": report.system_id,
            "severity": report.severity,
            "synced_from_queue": synced_from_queue,
        },
    )
    db.flush()
    _refresh_queue_count(db)
    db.commit()
    db.refresh(report)
    return report, True


def queue_report(db: Session, report_in: IncidentReportCreate, actor_label: Optional[str] = None) -> Tuple[SyncQueue, bool]:
    """Accept a report while OFFLINE: persist the payload in the sync queue (no report_id yet)."""
    existing = db.exec(select(SyncQueue).where(SyncQueue.idempotency_key == report_in.idempotency_key)).first()
    if existing:
        return existing, False
    now = _now_iso()
    payload = report_in.dict()
    payload["reported_at"] = payload.get("reported_at") or now  # receipt time, preserved at sync
    item = SyncQueue(
        id=_new_id(),
        created_at=now,
        updated_at=now,
        report_id="",
        idempotency_key=report_in.idempotency_key,
        sync_status="PENDING",
        payload=json.dumps(payload),
    )
    db.add(item)
    _create_audit_event(
        db,
        event_type="report_queued",
        entity_type="sync_queue",
        entity_id=item.id,
        actor_label=actor_label,
        event_timestamp=now,
        details={"idempotency_key": item.idempotency_key, "department_id": report_in.department_id},
    )
    db.flush()
    _refresh_queue_count(db)
    db.commit()
    db.refresh(item)
    return item, True


def create_report(db: Session, report_in: IncidentReportCreate, actor_label: Optional[str] = None):
    """Create a report, or queue it while OFFLINE.

    Returns (result, created, queued). When queued the result is a SyncQueue item
    and no report_id exists yet; otherwise it is the IncidentReport.
    """
    existing = get_by_idempotency_key(db, report_in.idempotency_key)
    if existing:
        return existing, False, False
    if is_offline(db):
        item, created = queue_report(db, report_in, actor_label)
        return item, created, True
    report, created = persist_report(db, report_in, actor_label)
    return report, created, False


def get_report(db: Session, report_id: str) -> Optional[IncidentReport]:
    """Retrieve a single incident report by ID."""
    return db.exec(select(IncidentReport).where(IncidentReport.report_id == report_id)).first()


def list_reports(
    db: Session,
    *,
    skip: int = 0,
    limit: int = 100,
    department_id: Optional[str] = None,
    system_id: Optional[str] = None,
    report_status: Optional[str] = None,
    verification_status: Optional[str] = None,
    occurred_at_from: Optional[str] = None,
    occurred_at_to: Optional[str] = None,
) -> Tuple[List[IncidentReport], int]:
    """List incident reports with optional filters (ordered by occurred_at)."""
    query = select(IncidentReport)
    count_query = select(func.count()).select_from(IncidentReport)

    conditions = []
    if department_id:
        conditions.append(IncidentReport.department_id == department_id)
    if system_id:
        conditions.append(IncidentReport.system_id == system_id)
    if report_status:
        conditions.append(IncidentReport.report_status == report_status)
    if verification_status:
        conditions.append(IncidentReport.verification_status == verification_status)
    if occurred_at_from:
        conditions.append(IncidentReport.occurred_at >= occurred_at_from)
    if occurred_at_to:
        conditions.append(IncidentReport.occurred_at <= occurred_at_to)

    for c in conditions:
        query = query.where(c)
        count_query = count_query.where(c)

    total = db.exec(count_query).first()
    items = db.exec(query.order_by(IncidentReport.occurred_at, IncidentReport.report_id).offset(skip).limit(limit)).all()
    return items, total


def update_report(
    db: Session,
    report_id: str,
    report_update: IncidentReportUpdate,
    actor_label: Optional[str] = None,
) -> Optional[IncidentReport]:
    """Update permitted report metadata and/or record a follow-up note.

    Only the fields in IncidentReportUpdate may change. Core fields
    (report_id, occurred_at, reported_at, description, ...) are immutable.
    A follow-up note is stored in the audit history, not in the raw report.
    """
    report = get_report(db, report_id)
    if not report:
        return None

    update_data = report_update.dict(exclude_unset=True)
    follow_up = update_data.pop("follow_up_note", "")
    for field, value in update_data.items():
        setattr(report, field, value)
    report.updated_at = _now_iso()

    db.add(report)
    details: Dict[str, Any] = {"updated_fields": list(update_data.keys())}
    if follow_up:
        details["follow_up_note"] = follow_up
    _create_audit_event(
        db,
        event_type="report_updated",
        entity_type="incident_report",
        entity_id=report.report_id,
        actor_label=actor_label,
        event_timestamp=_now_iso(),
        details=details,
    )
    db.commit()
    db.refresh(report)
    return report


def get_related(db: Session, report_id: str) -> Optional[Dict[str, Any]]:
    """Return related reports and consolidated incidents for a report (§10.4).

    Related = reports linked to the same consolidated incident(s), or reports
    that share the same reported system.
    """
    report = get_report(db, report_id)
    if not report:
        return None

    incidents = [
        inc
        for inc in db.exec(select(ConsolidatedIncident)).all()
        if report.report_id in json.loads(inc.related_report_ids or "[]")
    ]
    related_ids = set()
    for inc in incidents:
        related_ids.update(json.loads(inc.related_report_ids or "[]"))
    related_ids.discard(report.report_id)

    conditions = []
    if related_ids:
        conditions.append(IncidentReport.report_id.in_(list(related_ids)))
    if report.system_id:
        conditions.append(IncidentReport.system_id == report.system_id)
    related: List[IncidentReport] = []
    if conditions:
        cond = conditions[0]
        for c in conditions[1:]:
            cond = cond | c
        related = [
            r
            for r in db.exec(select(IncidentReport).where(cond).order_by(IncidentReport.occurred_at)).all()
            if r.report_id != report.report_id
        ]
    return {"report": report, "related_reports": related, "incidents": incidents}
