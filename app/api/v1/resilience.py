"""Resilience infrastructure API endpoints (§10.6).

Routes:
- GET    /api/v1/resilience/status      Operating mode, AI/provider, queue and sync status
- POST   /api/v1/resilience/mode        Change platform operating mode
- POST   /api/v1/resilience/health      Update service health status
- POST   /api/v1/sync/queue             Add item to offline sync queue
- GET    /api/v1/sync/queue             List sync queue items
- POST   /api/v1/sync/queue/{id}/retry  Retry a failed/pending sync item
"""

import logging
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlmodel import Session

from app.schemas.resilience import (
    ResilienceStateResponse,
    ModeChangeRequest,
    SyncQueueItemResponse,
    SyncQueueListResponse,
    SyncQueueItemCreate,
    HealthUpdateRequest,
    SyncRetryRequest,
    SyncRunRequest,
    SyncRunResponse,
)
from app.services.resilience_service import (
    get_resilience_state,
    change_mode,
    update_health,
    add_to_sync_queue,
    list_sync_queue,
    retry_sync_queue_item,
    mark_sync_result,
)
from app.core.database import get_session
from app.services.assessment_service import process_pending
from app.services.sync_service import run_sync

router = APIRouter(prefix="/resilience", tags=["resilience"])
logger = logging.getLogger("nexus.resilience")


def _resume_pending(db: Session) -> None:
    """Re-dispatch pending assessments; a failure here must never fail the mode/health change."""
    try:
        process_pending(db)
    except Exception:
        logger.exception("Resuming pending assessments failed")


@router.get("/status", response_model=ResilienceStateResponse)
def resilience_status(db: Session = Depends(get_session)):
    """Return the current operating mode, AI/provider status, queue and sync status."""
    return get_resilience_state(db)


@router.post("/mode", response_model=ResilienceStateResponse)
def set_mode(
    mode_request: ModeChangeRequest,
    db: Session = Depends(get_session),
):
    """Change the platform operating mode (CONNECTED / OFFLINE / AI_UNAVAILABLE).

    In OFFLINE mode, AI processing is deferred (cloud connectivity unavailable).
    In AI_UNAVAILABLE mode, reports continue to be accepted but new assessments
    remain pending.
    """
    state = change_mode(db, mode_request)
    _resume_pending(db)  # resume pending assessments if the platform now allows it
    return ResilienceStateResponse(
        mode=state.mode,
        api_status=state.api_status,
        ai_provider_status=state.ai_provider_status,
        reporting_channel_status=state.reporting_channel_status,
        queued_report_count=state.queued_report_count,
        pending_assessment_count=state.pending_assessment_count,
        failed_sync_count=state.failed_sync_count,
        last_successful_sync_at=state.last_successful_sync_at,
        last_health_check_at=state.last_health_check_at,
    )


@router.post("/health", response_model=ResilienceStateResponse)
def set_health(
    body: Optional[HealthUpdateRequest] = None,
    api_status: Optional[str] = Query(None, description="AVAILABLE | DEGRADED | UNAVAILABLE"),
    ai_provider_status: Optional[str] = Query(None, description="AVAILABLE | DEGRADED | UNAVAILABLE"),
    reporting_channel_status: Optional[str] = Query(None, description="AVAILABLE | DEGRADED | UNAVAILABLE"),
    db: Session = Depends(get_session),
):
    """Update service health (api, AI provider, reporting channel).

    Send a JSON body (preferred) or query parameters. Values are validated and an unchanged
    value is a no-op, so repeated reports do not create audit events. When the health changes,
    pending assessments are re-dispatched if the platform now allows it.
    """
    body = body or HealthUpdateRequest()
    state, changed = update_health(
        db,
        api_status=body.api_status or api_status,
        ai_provider_status=body.ai_provider_status or ai_provider_status,
        reporting_channel_status=body.reporting_channel_status or reporting_channel_status,
        actor_label=body.actor_label,
        reason=body.reason,
    )
    if changed:
        _resume_pending(db)  # resume pending assessments when provider access returns
        db.refresh(state)
    return ResilienceStateResponse(
        mode=state.mode,
        api_status=state.api_status,
        ai_provider_status=state.ai_provider_status,
        reporting_channel_status=state.reporting_channel_status,
        queued_report_count=state.queued_report_count,
        pending_assessment_count=state.pending_assessment_count,
        failed_sync_count=state.failed_sync_count,
        last_successful_sync_at=state.last_successful_sync_at,
        last_health_check_at=state.last_health_check_at,
    )


# Sync queue endpoints (mounted under /sync in main router)
sync_router = APIRouter(prefix="/sync", tags=["sync_queue"])


@sync_router.post("/queue", response_model=SyncQueueItemResponse, status_code=201)
def add_sync_queue_item(
    queue_in: SyncQueueItemCreate,
    db: Session = Depends(get_session),
):
    """Add a report to the offline sync queue.

    Items with the same idempotency_key are not duplicated.
    """
    try:
        queue_item, created = add_to_sync_queue(db, queue_in)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return SyncQueueItemResponse(
        id=queue_item.id,
        report_id=queue_item.report_id,
        idempotency_key=queue_item.idempotency_key,
        sync_status=queue_item.sync_status,
        failure_reason=queue_item.failure_reason,
        retry_count=queue_item.retry_count,
    )


@sync_router.get("/queue", response_model=SyncQueueListResponse)
def list_sync_queue_endpoint(
    db: Session = Depends(get_session),
    skip: int = Query(0, ge=0, description="Number of records to skip"),
    limit: int = Query(100, ge=1, le=1000, description="Maximum number of records to return"),
    sync_status: Optional[str] = Query(None, description="Filter by PENDING | SYNCING | SYNCED | FAILED"),
):
    """List sync queue items with optional status filter."""
    items, total = list_sync_queue(db, skip=skip, limit=limit, sync_status=sync_status)
    return SyncQueueListResponse(
        items=[
            SyncQueueItemResponse(
                id=i.id,
                report_id=i.report_id,
                idempotency_key=i.idempotency_key,
                sync_status=i.sync_status,
                failure_reason=i.failure_reason,
                retry_count=i.retry_count,
            )
            for i in items
        ],
        total=total,
        skip=skip,
        limit=limit,
    )


@sync_router.post("/queue/{queue_id}/retry", response_model=SyncQueueItemResponse)
def retry_sync_item(
    queue_id: str,
    retry_request: SyncRetryRequest,
    db: Session = Depends(get_session),
):
    """Retry a failed or pending sync queue item.

    Safe retry without creating duplicates. Increments retry_count.
    """
    queue_item = retry_sync_queue_item(db, queue_id, retry_request)
    if not queue_item:
        raise HTTPException(status_code=404, detail=f"Sync queue item {queue_id} not found")
    return SyncQueueItemResponse(
        id=queue_item.id,
        report_id=queue_item.report_id,
        idempotency_key=queue_item.idempotency_key,
        sync_status=queue_item.sync_status,
        failure_reason=queue_item.failure_reason,
        retry_count=queue_item.retry_count,
    )


@sync_router.post("/queue/{queue_id}/result", response_model=SyncQueueItemResponse)
def mark_sync_result_endpoint(
    queue_id: str,
    sync_status: str = Query(..., description="SYNCED or FAILED"),
    failure_reason: Optional[str] = Query(None, description="Failure reason if SYNCED=FAILED"),
    db: Session = Depends(get_session),
):
    """Mark a sync queue item as SYNCED or FAILED (called by the sync process)."""
    queue_item = mark_sync_result(db, queue_id, sync_status, failure_reason)
    if not queue_item:
        raise HTTPException(status_code=404, detail=f"Sync queue item {queue_id} not found")
    return SyncQueueItemResponse(
        id=queue_item.id,
        report_id=queue_item.report_id,
        idempotency_key=queue_item.idempotency_key,
        sync_status=queue_item.sync_status,
        failure_reason=queue_item.failure_reason,
        retry_count=queue_item.retry_count,
    )


@sync_router.post("", response_model=SyncRunResponse)
def run_sync_endpoint(req: SyncRunRequest, db: Session = Depends(get_session)):
    """Process queued offline reports (prototype simulation).

    Idempotent: SYNCED items are never re-processed. Deferred while OFFLINE.
    """
    return run_sync(db, req)
