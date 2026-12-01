"""Action API (§16.1).

Routes:
- POST  /api/v1/actions               Create/assign an action from an APPROVED recommendation
- GET   /api/v1/actions               List actions
- GET   /api/v1/actions/{id}          One action
- PATCH /api/v1/actions/{id}          Update progress
"""

from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlmodel import Session

from app.core.database import get_session
from app.schemas.action import ActionCreate, ActionListResponse, ActionResponse, ActionUpdate
from app.services import action_service as svc

router = APIRouter(prefix="/actions", tags=["actions"])


@router.post("", response_model=ActionResponse, status_code=201)
def create_action(act: ActionCreate, db: Session = Depends(get_session)):
    return svc.create_action(db, act)


@router.get("", response_model=ActionListResponse)
def list_actions(
    db: Session = Depends(get_session),
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=1000),
    recommendation_id: Optional[str] = Query(None),
    progress_status: Optional[str] = Query(None),
    assigned_department_id: Optional[str] = Query(None),
):
    items, total = svc.list_actions(
        db,
        skip=skip,
        limit=limit,
        recommendation_id=recommendation_id,
        progress_status=progress_status,
        assigned_department_id=assigned_department_id,
    )
    return ActionListResponse(items=items, total=total, skip=skip, limit=limit)


@router.get("/{action_id}", response_model=ActionResponse)
def get_action(action_id: str, db: Session = Depends(get_session)):
    return svc.get_action(db, action_id)


@router.patch("/{action_id}", response_model=ActionResponse)
def update_action(action_id: str, upd: ActionUpdate, db: Session = Depends(get_session)):
    return svc.update_action(db, action_id, upd)
