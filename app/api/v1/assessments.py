"""Assessment API (§16.1, §16.5).

Routes:
- POST /api/v1/assessments                      Request an assessment
- GET  /api/v1/assessments                      List assessments
- GET  /api/v1/assessments/{id}                 Assessment with findings and recommendations
- POST /api/v1/assessments/{id}/result          Persist structured agent output
- POST /api/v1/assessments/process-pending      Resume pending assessments

The route holds no agent logic: it validates, loads context, delegates to the
registered orchestrator (if any) and persists results.
"""

from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlmodel import Session

from app.core.database import get_session
from app.schemas.assessment import (
    AssessmentListResponse,
    AssessmentRequest,
    AssessmentResponse,
    AssessmentResultSubmit,
    ProcessPendingResponse,
)
from app.services import assessment_service as svc

router = APIRouter(prefix="/assessments", tags=["assessments"])


@router.post("", response_model=AssessmentResponse, status_code=201)
def create_assessment(req: AssessmentRequest, db: Session = Depends(get_session)):
    """Request an assessment. It stays PENDING while OFFLINE / AI unavailable."""
    a = svc.request_assessment(db, req)
    return svc.assessment_view(db, a)


@router.get("", response_model=AssessmentListResponse)
def list_assessments(
    db: Session = Depends(get_session),
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=1000),
    status: Optional[str] = Query(None, description="PENDING | IN_PROGRESS | COMPLETED | FAILED"),
    incident_id: Optional[str] = Query(None),
):
    items, total = svc.list_assessments(db, skip=skip, limit=limit, status=status, incident_id=incident_id)
    return AssessmentListResponse(items=[svc.assessment_view(db, a) for a in items], total=total, skip=skip, limit=limit)


@router.post("/process-pending", response_model=ProcessPendingResponse)
def process_pending(db: Session = Depends(get_session)):
    """Resume pending assessments when mode/provider allow it."""
    return svc.process_pending(db)


@router.get("/{assessment_id}", response_model=AssessmentResponse)
def get_assessment(assessment_id: str, db: Session = Depends(get_session)):
    return svc.assessment_view(db, svc.get_assessment_row(db, assessment_id))


@router.post("/{assessment_id}/result", response_model=AssessmentResponse)
def submit_result(assessment_id: str, result: AssessmentResultSubmit, db: Session = Depends(get_session)):
    """Persist the structured output of an assessment (used by the AI layer)."""
    a = svc.submit_result(db, assessment_id, result)
    return svc.assessment_view(db, a)
