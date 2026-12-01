"""Human feedback API (§16.1).

Routes:
- POST /api/v1/feedback   Save a human correction (original finding is untouched)
- GET  /api/v1/feedback   Retrieve corrections (filter by finding, department, status)
- GET  /api/v1/feedback/{feedback_id}  Retrieve one correction
"""

from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlmodel import Session

from app.core.database import get_session
from app.schemas.feedback import FeedbackCreate, FeedbackListResponse, FeedbackResponse
from app.services import feedback_service as svc

router = APIRouter(prefix="/feedback", tags=["feedback"])


@router.post("", response_model=FeedbackResponse, status_code=201)
def create_feedback(fb: FeedbackCreate, db: Session = Depends(get_session)):
    return svc.create_feedback(db, fb)


@router.get("", response_model=FeedbackListResponse)
def list_feedback(
    db: Session = Depends(get_session),
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=1000),
    finding_id: Optional[str] = Query(None),
    related_department_id: Optional[str] = Query(None),
    verified_status: Optional[str] = Query(None),
):
    items, total = svc.list_feedback(
        db,
        skip=skip,
        limit=limit,
        finding_id=finding_id,
        related_department_id=related_department_id,
        verified_status=verified_status,
    )
    return FeedbackListResponse(items=items, total=total, skip=skip, limit=limit)


@router.get("/{feedback_id}", response_model=FeedbackResponse)
def get_feedback(feedback_id: str, db: Session = Depends(get_session)):
    """Resolve one feedback record (used to check FEEDBACK evidence references)."""
    return svc.get_feedback(db, feedback_id)
