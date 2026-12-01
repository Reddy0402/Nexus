"""Audit event API endpoints (§10.7).

Routes (read-only; audit history is append-only via services):
- GET /api/v1/audit_events        List/filter audit events
- GET /api/v1/audit_events/{id}   Retrieve one audit event
"""

from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlmodel import Session

from app.core.database import get_session
from app.schemas.audit_event import AuditEventResponse, AuditEventListResponse
from app.services.audit_event_service import get_audit_event, list_audit_events

router = APIRouter(prefix="/audit_events", tags=["audit_events"])


@router.get("", response_model=AuditEventListResponse)
def list_audit_events_endpoint(
    db: Session = Depends(get_session),
    skip: int = Query(0, ge=0, description="Number of records to skip"),
    limit: int = Query(100, ge=1, le=1000, description="Maximum number of records to return"),
    event_type: Optional[str] = Query(None, description="Filter by event type"),
    entity_type: Optional[str] = Query(None, description="Filter by entity type"),
    entity_id: Optional[str] = Query(None, description="Filter by entity ID"),
    actor_label: Optional[str] = Query(None, description="Filter by actor label"),
    actor_role: Optional[str] = Query(None, description="Filter by actor role"),
    event_timestamp_from: Optional[str] = Query(None, description="Events on/after this ISO-8601 time"),
    event_timestamp_to: Optional[str] = Query(None, description="Events on/before this ISO-8601 time"),
):
    """List and filter audit events (newest first)."""
    items, total = list_audit_events(
        db,
        skip=skip,
        limit=limit,
        event_type=event_type,
        entity_type=entity_type,
        entity_id=entity_id,
        actor_label=actor_label,
        actor_role=actor_role,
        event_timestamp_from=event_timestamp_from,
        event_timestamp_to=event_timestamp_to,
    )
    return AuditEventListResponse(items=items, total=total, skip=skip, limit=limit)


@router.get("/{audit_event_id}", response_model=AuditEventResponse)
def get_audit_event_endpoint(audit_event_id: str, db: Session = Depends(get_session)):
    """Retrieve a single audit event by ID."""
    event = get_audit_event(db, audit_event_id)
    if not event:
        raise HTTPException(status_code=404, detail=f"Audit event {audit_event_id} not found")
    return event


# The guide (§16.1) names this resource /api/v1/audit; expose the same handlers there too.
audit_alias_router = APIRouter(prefix="/audit", tags=["audit_events"])
audit_alias_router.add_api_route("", list_audit_events_endpoint, methods=["GET"], response_model=AuditEventListResponse)
audit_alias_router.add_api_route("/{audit_event_id}", get_audit_event_endpoint, methods=["GET"], response_model=AuditEventResponse)
