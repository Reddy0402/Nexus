"""Offline queue synchronisation simulation (§10.6, POST /sync).

Processes PENDING and FAILED queue items. SYNCED items are never touched, so
repeated runs cannot create duplicates. While OFFLINE nothing is synchronised
and cloud AI analysis stays deferred.
"""

import json

from sqlmodel import Session, select

from app.models.sync_queue import SyncQueue
from app.schemas.report import IncidentReportCreate
from app.services.report_service import persist_report
from app.schemas.resilience import SyncRunRequest, SyncRunResponse
from app.services.audit_event_service import _now_iso, create_audit_event
from app.services.resilience_service import get_or_create_platform_state, mark_sync_result


def run_sync(db: Session, req: SyncRunRequest) -> SyncRunResponse:
    state = get_or_create_platform_state(db)
    if state.mode == "OFFLINE":
        create_audit_event(
            db,
            event_type="sync_deferred",
            entity_type="platform_state",
            entity_id=state.id,
            actor_label=req.actor_label,
            details={"reason": "OFFLINE"},
        )
        db.commit()
        return SyncRunResponse(
            status="DEFERRED",
            message="Platform is OFFLINE: synchronisation and cloud AI processing are deferred.",
            last_successful_sync_at=state.last_successful_sync_at,
        )

    items = db.exec(
        select(SyncQueue).where(SyncQueue.sync_status.in_(["PENDING", "FAILED"])).order_by(SyncQueue.created_at)
    ).all()
    synced = failed = 0
    for item in items:
        was_failed = item.sync_status == "FAILED"
        item.sync_status = "SYNCING"
        if was_failed:
            item.retry_count = (item.retry_count or 0) + 1
        item.updated_at = _now_iso()
        db.add(item)
        create_audit_event(
            db,
            event_type="sync_attempted",
            entity_type="sync_queue",
            entity_id=item.id,
            actor_label=req.actor_label,
            details={"report_id": item.report_id, "retry_count": item.retry_count},
        )
        db.commit()
        if req.simulate_failure:
            mark_sync_result(db, item.id, "FAILED", req.failure_reason)
            failed += 1
        else:
            if item.payload and not item.report_id:
                # The report (and its RPT-NNNN) is created now; a retried key returns the same report.
                report, _ = persist_report(
                    db, IncidentReportCreate(**json.loads(item.payload)), req.actor_label, synced_from_queue=True
                )
                item.report_id = report.report_id
                db.add(item)
                db.commit()
            mark_sync_result(db, item.id, "SYNCED")
            synced += 1

    db.refresh(state)
    return SyncRunResponse(
        status="COMPLETED",
        processed=len(items),
        synced=synced,
        failed=failed,
        message=f"Processed {len(items)} queued item(s).",
        last_successful_sync_at=state.last_successful_sync_at,
    )
