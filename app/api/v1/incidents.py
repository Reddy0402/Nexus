"""Consolidated incident API (§16.1).

Routes:
- POST /api/v1/incidents                Create a consolidated incident linking reports
- GET  /api/v1/incidents                List incidents
- GET  /api/v1/incidents/{incident_id}  Retrieve one incident
"""

from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlmodel import Session

from app.core.database import get_session
from app.core.errors import NexusError
from app.schemas.incident import (
    ConsolidatedIncidentCreate,
    ConsolidatedIncidentListResponse,
    ConsolidatedIncidentResponse,
)
from app.services import incident_service as svc

router = APIRouter(prefix="/incidents", tags=["incidents"])


@router.post("", response_model=ConsolidatedIncidentResponse, status_code=201)
def create_incident(inc: ConsolidatedIncidentCreate, db: Session = Depends(get_session)):
    return svc.create_incident(db, inc)


@router.get("", response_model=ConsolidatedIncidentListResponse)
def list_incidents(
    db: Session = Depends(get_session),
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=1000),
    evidence_status: Optional[str] = Query(None),
):
    items, total = svc.list_incidents(db, skip=skip, limit=limit, evidence_status=evidence_status)
    return ConsolidatedIncidentListResponse(items=items, total=total, skip=skip, limit=limit)


@router.get("/{incident_id}", response_model=ConsolidatedIncidentResponse)
def get_incident(incident_id: str, db: Session = Depends(get_session)):
    inc = svc.get_incident(db, incident_id)
    if not inc:
        raise NexusError(404, "NOT_FOUND", f"Incident {incident_id} not found", {"incident_id": incident_id})
    return inc
