"""Service layer for resilience infrastructure (§10.6).

Manages platform operating state (CONNECTED / OFFLINE / AI_UNAVAILABLE)
and the offline sync queue with PENDING / SYNCING / SYNCED / FAILED states.

Business rules:
- Safe retry without creating duplicates (idempotency keys)
- Track last successful sync time and failure reason
- AI processing is deferred while cloud connectivity is unavailable (offline mode)
- Provider health state is exposed and tracked
"""

from typing import Optional, List, Tuple
from sqlmodel import Session, select, func
from datetime import datetime, timezone
import uuid

from app.models.platform_state import PlatformState
from app.models.sync_queue import SyncQueue
from app.models.incident_report import IncidentReport
from app.models.audit_event import AuditEvent
from app.schemas.resilience import (
    ResilienceStateCreate,
    ModeChangeRequest,
    SyncQueueItemCreate,
    SyncRetryRequest,
)
from app.core.database import get_session

VALID_MODES = {"CONNECTED", "OFFLINE", "AI_UNAVAILABLE"}
VALID_SYNC_STATUSES = {"PENDING", "SYNCING", "SYNCED", "FAILED"}


def _new_id() -> str:
    return str(uuid.uuid4())


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _create_audit_event(
    db: Session,
    *,
    event_type: str,
    entity_type: str,
    entity_id: str,
    actor_label: Optional[str] = None,
    actor_role: Optional[str] = None,
    event_timestamp: str,
    details: Optional[str] = None,
) -> AuditEvent:
    audit = AuditEvent(
        id=_new_id(),
        audit_event_id=_new_id(),
        event_type=event_type,
        entity_type=entity_type,
        entity_id=entity_id,
        actor_label=actor_label,
        actor_role=actor_role,
        event_timestamp=event_timestamp,
        details=details,
    )
    db.add(audit)
    return audit


def get_or_create_platform_state(db: Session) -> PlatformState:
    """Get the current platform state, creating a default if none exists."""
    state = db.exec(select(PlatformState)).first()
    if not state:
        state = PlatformState(
            id=_new_id(),
            mode="CONNECTED",
            api_status="AVAILABLE",
            ai_provider_status="AVAILABLE",
            reporting_channel_status="AVAILABLE",
            queued_report_count=0,
            pending_assessment_count=0,
            failed_sync_count=0,
        )
        db.add(state)
        db.commit()
        db.refresh(state)
    return state


def get_resilience_state(db: Session) -> ResilienceStateCreate:
    """Return the current resilience/platform state."""
    state = get_or_create_platform_state(db)
    return ResilienceStateCreate(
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


def change_mode(
    db: Session,
    mode_request: ModeChangeRequest,
) -> PlatformState:
    """Change the platform operating mode.

    AI processing is deferred while in OFFLINE mode (cloud connectivity
    unavailable). In AI_UNAVAILABLE mode, reports continue to be accepted
    but new assessments remain pending.
    """
    mode = mode_request.mode.upper()
    if mode not in VALID_MODES:
        raise ValueError(f"Invalid mode: {mode}. Must be one of {VALID_MODES}")

    state = get_or_create_platform_state(db)
    old_mode = state.mode
    state.mode = mode
    state.last_health_check_at = _now_iso()

    db.add(state)
    db.commit()
    db.refresh(state)

    _create_audit_event(
        db,
        event_type="mode_changed",
        entity_type="platform_state",
        entity_id=state.id,
        actor_label=mode_request.actor_label,
        actor_role="system",
        event_timestamp=state.last_health_check_at,
        details=f"{{'old_mode': '{old_mode}', 'new_mode': '{mode}', 'reason': '{mode_request.reason or ''}'}}",
    )
    db.commit()

    return state


def update_health(
    db: Session,
    *,
    api_status: Optional[str] = None,
    ai_provider_status: Optional[str] = None,
    reporting_channel_status: Optional[str] = None,
) -> PlatformState:
    """Update service health status without changing the mode."""
    state = get_or_create_platform_state(db)
    state.last_health_check_at = _now_iso()

    if api_status is not None:
        state.api_status = api_status
    if ai_provider_status is not None:
        state.ai_provider_status = ai_provider_status
    if reporting_channel_status is not None:
        state.reporting_channel_status = reporting_channel_status

    db.add(state)
    db.commit()
    db.refresh(state)

    _create_audit_event(
        db,
        event_type="health_check",
        entity_type="platform_state",
        entity_id=state.id,
        event_timestamp=state.last_health_check_at,
        details=f"{{'api_status': '{state.api_status}', 'ai_provider_status': '{state.ai_provider_status}', 'reporting_channel_status': '{state.reporting_channel_status}'}}",
    )
    db.commit()

    return state


def add_to_sync_queue(
    db: Session,
    queue_in: SyncQueueItemCreate,
) -> Tuple[SyncQueue, bool]:
    """Add a report to the offline sync queue.

    Returns (queue_item, created). If an item with the same idempotency_key
    already exists, returns the existing item (no duplicates).
    """
    status = queue_in.sync_status.upper()
    if status not in VALID_SYNC_STATUSES:
        raise ValueError(f"Invalid sync_status: {status}. Must be one of {VALID_SYNC_STATUSES}")

    existing = db.exec(
        select(SyncQueue).where(SyncQueue.idempotency_key == queue_in.idempotency_key)
    ).first()
    if existing:
        return existing, False

    queue_item = SyncQueue(
        id=_new_id(),
        report_id=queue_in.report_id,
        idempotency_key=queue_in.idempotency_key,
        sync_status=status,
        failure_reason=queue_in.failure_reason,
        retry_count=queue_in.retry_count,
    )
    db.add(queue_item)
    db.commit()
    db.refresh(queue_item)

    # Update queued_report_count on platform state
    state = get_or_create_platform_state(db)
    state.queued_report_count = (
        db.exec(select(func.count()).select_from(SyncQueue).where(SyncQueue.sync_status != "SYNCED")).first()
        or 0
    )
    db.add(state)
    db.commit()

    _create_audit_event(
        db,
        event_type="sync_queued",
        entity_type="sync_queue",
        entity_id=queue_item.id,
        event_timestamp=_now_iso(),
        details=f"{{'report_id': '{queue_item.report_id}', 'sync_status': '{queue_item.sync_status}'}}",
    )
    db.commit()

    return queue_item, True


def list_sync_queue(
    db: Session,
    *,
    skip: int = 0,
    limit: int = 100,
    sync_status: Optional[str] = None,
) -> Tuple[List[SyncQueue], int]:
    """List sync queue items with optional status filter."""
    query = select(SyncQueue)
    count_query = select(func.count()).select_from(SyncQueue)

    if sync_status:
        status = sync_status.upper()
        if status not in VALID_SYNC_STATUSES:
            raise ValueError(f"Invalid sync_status: {status}")
        query = query.where(SyncQueue.sync_status == status)
        count_query = count_query.where(SyncQueue.sync_status == status)

    total = db.exec(count_query).first()
    items = db.exec(query.offset(skip).limit(limit)).all()
    return items, total


def retry_sync_queue_item(
    db: Session,
    queue_id: str,
    retry_request: SyncRetryRequest,
) -> Optional[SyncQueue]:
    """Retry a failed or pending sync queue item.

    Increments retry_count and sets status to SYNCING. Safe retry without
    creating duplicates.
    """
    queue_item = db.exec(select(SyncQueue).where(SyncQueue.id == queue_id)).first()
    if not queue_item:
        return None

    queue_item.sync_status = "SYNCING"
    queue_item.retry_count = (queue_item.retry_count or 0) + 1
    queue_item.failure_reason = ""  # Clear previous failure reason on retry

    db.add(queue_item)
    db.commit()
    db.refresh(queue_item)

    _create_audit_event(
        db,
        event_type="sync_retry",
        entity_type="sync_queue",
        entity_id=queue_item.id,
        actor_label=retry_request.actor_label,
        event_timestamp=_now_iso(),
        details=f"{{'report_id': '{queue_item.report_id}', 'retry_count': {queue_item.retry_count}}}",
    )
    db.commit()

    return queue_item


def mark_sync_result(
    db: Session,
    queue_id: str,
    sync_status: str,
    failure_reason: Optional[str] = None,
) -> Optional[SyncQueue]:
    """Mark a sync queue item as SYNCED or FAILED.

    Called by the synchronisation process after attempting to sync.
    """
    status = sync_status.upper()
    if status not in {"SYNCED", "FAILED"}:
        raise ValueError(f"Invalid sync result status: {status}. Must be SYNCED or FAILED")

    queue_item = db.exec(select(SyncQueue).where(SyncQueue.id == queue_id)).first()
    if not queue_item:
        return None

    queue_item.sync_status = status
    if status == "FAILED":
        queue_item.failure_reason = failure_reason or ""
        # Increment failed_sync_count on platform state
        state = get_or_create_platform_state(db)
        state.failed_sync_count = (state.failed_sync_count or 0) + 1
        db.add(state)
    elif status == "SYNCED":
        queue_item.failure_reason = ""
        # Update last successful sync time
        state = get_or_create_platform_state(db)
        state.last_successful_sync_at = _now_iso()
        db.add(state)

    db.add(queue_item)
    db.commit()
    db.refresh(queue_item)

    # Refresh queued_report_count
    state = get_or_create_platform_state(db)
    state.queued_report_count = (
        db.exec(select(func.count()).select_from(SyncQueue).where(SyncQueue.sync_status != "SYNCED")).first()
        or 0
    )
    db.add(state)
    db.commit()

    _create_audit_event(
        db,
        event_type=f"sync_{status.lower()}",
        entity_type="sync_queue",
        entity_id=queue_item.id,
        event_timestamp=_now_iso(),
        details=f"{{'report_id': '{queue_item.report_id}', 'failure_reason': '{failure_reason or ''}'}}",
    )
    db.commit()

    return queue_item
