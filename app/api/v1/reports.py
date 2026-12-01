"""Incident reporting API endpoints (§10.4).

Routes:
- POST   /api/v1/reports          Submit a new incident report
- GET    /api/v1/reports          List/filter reports
- GET    /api/v1/reports/{id}     Retrieve one report
- PATCH  /api/v1/reports/{id}     Update permitted report metadata
"""

from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlmodel import Session

from app.schemas.report import (
    IncidentReportCreate,
    IncidentReportUpdate,
    IncidentReportResponse,
    IncidentReportListResponse,
)
from app.services.report_service import create_report, get_report, list_reports, update_report
from app.core.database import get_session

router = APIRouter(prefix="/reports", tags=["incident_reports"])


@router.post("", response_model=IncidentReportResponse)
def submit_report(
    report_in: IncidentReportCreate,
    db: Session = Depends(get_session),
    actor_label: Optional[str] = Query(None, description="Actor submitting the report"),
):
    """Submit a new incident report.

    Duplicate submissions with the same idempotency_key are detected and
    the existing report is returned instead of creating a duplicate.
    Status is 201 when created, 200 when returning an existing report.
    """
    report, created = create_report(db, report_in, actor_label=actor_label)
    return report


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
