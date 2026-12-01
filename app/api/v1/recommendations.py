"""Recommendation API (§16.1).

Routes:
- GET  /api/v1/recommendations                          List recommendations
- GET  /api/v1/recommendations/{id}                     One recommendation
- POST /api/v1/recommendations/{id}/decision            Approve / reject (human decision only)
"""

from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlmodel import Session

from app.core.database import get_session
from app.schemas.assessment import RecommendationDecision, RecommendationListResponse, RecommendationResponse
from app.services import action_service as svc

router = APIRouter(prefix="/recommendations", tags=["recommendations"])


@router.get("", response_model=RecommendationListResponse)
def list_recommendations(
    db: Session = Depends(get_session),
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=1000),
    assessment_id: Optional[str] = Query(None),
    approval_status: Optional[str] = Query(None),
    responsible_department_id: Optional[str] = Query(None),
):
    items, total = svc.list_recommendations(
        db,
        skip=skip,
        limit=limit,
        assessment_id=assessment_id,
        approval_status=approval_status,
        responsible_department_id=responsible_department_id,
    )
    return RecommendationListResponse(items=items, total=total, skip=skip, limit=limit)


@router.get("/{recommendation_id}", response_model=RecommendationResponse)
def get_recommendation(recommendation_id: str, db: Session = Depends(get_session)):
    return svc.get_recommendation(db, recommendation_id)


@router.post("/{recommendation_id}/decision", response_model=RecommendationResponse)
def decide(recommendation_id: str, dec: RecommendationDecision, db: Session = Depends(get_session)):
    """Approve or reject. Approval does not create or complete any action."""
    return svc.decide_recommendation(db, recommendation_id, dec)
