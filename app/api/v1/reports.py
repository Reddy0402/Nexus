"""Incident reporting API endpoints (§10.4).

Routes:
- POST   /api/v1/reports          Submit a new incident report
- GET    /api/v1/reports          List/filter reports
- GET    /api/v1/reports/{id}     Retrieve one report
- GET    /api/v1/reports/{id}/related  Related reports and consolidated incidents
- PATCH  /api/v1/reports/{id}     Update permitted report metadata / add follow-up note
"""

from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.responses import JSONResponse
from sqlmodel import Session

from app.schemas.report import (
    IncidentReportCreate,
    IncidentReportUpdate,
    IncidentReportResponse,
    IncidentReportListResponse,
    QueuedReportResponse,
)
from app.schemas.incident import IncidentReportRelatedResponse
from app.services.report_service import create_report, get_related, get_report, list_reports, update_report
from app.core.database import get_session

router = APIRouter(prefix="/reports", tags=["incident_reports"])


@router.post("", response_model=IncidentReportResponse, responses={202: {"model": QueuedReportResponse}})
def submit_report(
    report_in: IncidentReportCreate,
    response: Response,
    db: Session = Depends(get_session),
    actor_label: Optional[str] = Query(None, description="Actor submitting the report"),
):
    """Submit a new incident report.

    - 201: created; the backend assigns ``report_id`` (RPT-NNNN).
    - 200: idempotent retry of the same ``idempotency_key`` (same ``report_id``).
    - 202: platform is OFFLINE; the report is queued and gets its ``report_id`` at sync.
    """
    result, created, queued = create_report(db, report_in, actor_label=actor_label)
    if queued:
        body = QueuedReportResponse(
            queue_id=result.id, idempotency_key=result.idempotency_key, sync_status=result.sync_status
        )
        return JSONResponse(status_code=202, content=body.dict())
    response.status_code = 201 if created else 200
    return result


@router.get("", response_model=IncidentReportListResponse)
def list_reports_endpoint(
    db: Session = Depends(get_session),
    skip: int = Query(0, ge=0, description="Number of records to skip"),
    limit: int = Query(100, ge=1, le=1000, description="Maximum number of records to return"),
    department_id: Optional[str] = Query(None, description="Filter by reporting department"),
    system_id: Optional[str] = Query(None, description="Filter by affected system"),
    report_status: Optional[str] = Query(None, description="Filter by report status"),
    verification_status: Optional[str] = Query(None, description="Filter by verification status"),
    occurred_at_from: Optional[str] = Query(None, description="Filter reports occurring on/after this ISO-8601 time"),
    occurred_at_to: Optional[str] = Query(None, description="Filter reports occurring on/before this ISO-8601 time"),
):
    """List and filter incident reports."""
    items, total = list_reports(
        db,
        skip=skip,
        limit=limit,
        department_id=department_id,
        system_id=system_id,
        report_status=report_status,
        verification_status=verification_status,
        occurred_at_from=occurred_at_from,
        occurred_at_to=occurred_at_to,
    )
    return IncidentReportListResponse(items=items, total=total, skip=skip, limit=limit)


@router.get("/{report_id}/related", response_model=IncidentReportRelatedResponse)
def get_related_endpoint(report_id: str, db: Session = Depends(get_session)):
    """Retrieve related reports and consolidated incident information."""
    result = get_related(db, report_id)
    if not result:
        raise HTTPException(status_code=404, detail=f"Report {report_id} not found")
    return IncidentReportRelatedResponse(**result)


@router.get("/{report_id}", response_model=IncidentReportResponse)
def get_report_endpoint(report_id: str, db: Session = Depends(get_session)):
    """Retrieve a single incident report by ID."""
    report = get_report(db, report_id)
    if not report:
        raise HTTPException(status_code=404, detail=f"Report {report_id} not found")
    return report


@router.patch("/{report_id}", response_model=IncidentReportResponse)
def update_report_endpoint(
    report_id: str,
    report_update: IncidentReportUpdate,
    db: Session = Depends(get_session),
    actor_label: Optional[str] = Query(None, description="Actor making the update"),
):
    """Update permitted report metadata.

    Only metadata fields may be updated — core identifying fields are immutable.
    """
    report = update_report(db, report_id, report_update, actor_label=actor_label)
    if not report:
        raise HTTPException(status_code=404, detail=f"Report {report_id} not found")
    return report
