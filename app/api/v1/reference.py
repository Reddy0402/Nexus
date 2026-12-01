"""Reference data API: departments, systems, workflows, resources (§16.1).

Routes:
- GET   /api/v1/departments                    List departments and statuses
- GET   /api/v1/departments/{id}               One department
- PATCH /api/v1/departments/{id}/status        Update operational / downtime status
- POST  /api/v1/departments/{id}/restoration   Confirm restoration (audited)
- GET   /api/v1/systems, /systems/{id}         Systems
- PATCH /api/v1/systems/{id}/status            Update availability
- GET   /api/v1/workflows, /resources          Workflows and resources
"""

from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlmodel import Session

from app.core.database import get_session
from app.schemas.reference import (
    DepartmentListResponse,
    DepartmentResponse,
    DepartmentStatusUpdate,
    ResourceListResponse,
    RestorationConfirmation,
    SystemListResponse,
    SystemResponse,
    SystemStatusUpdate,
    WorkflowListResponse,
)
from app.services import reference_service as svc

departments_router = APIRouter(prefix="/departments", tags=["departments"])
systems_router = APIRouter(prefix="/systems", tags=["systems"])
workflows_router = APIRouter(prefix="/workflows", tags=["workflows"])
resources_router = APIRouter(prefix="/resources", tags=["resources"])


@departments_router.get("", response_model=DepartmentListResponse)
def list_departments(
    operational_status: Optional[str] = Query(None, description="Filter by operational status"),
    db: Session = Depends(get_session),
):
    items, total = svc.list_departments(db, operational_status)
    return DepartmentListResponse(items=items, total=total)


@departments_router.get("/{department_id}", response_model=DepartmentResponse)
def get_department(department_id: str, db: Session = Depends(get_session)):
    return svc.get_department(db, department_id)


@departments_router.patch("/{department_id}/status", response_model=DepartmentResponse)
def update_department_status(department_id: str, upd: DepartmentStatusUpdate, db: Session = Depends(get_session)):
    return svc.update_department_status(db, department_id, upd)


@departments_router.post("/{department_id}/restoration", response_model=DepartmentResponse)
def confirm_restoration(department_id: str, conf: RestorationConfirmation, db: Session = Depends(get_session)):
    """Record a human confirmation that the department has been restored."""
    return svc.confirm_restoration(db, department_id, conf)


@systems_router.get("", response_model=SystemListResponse)
def list_systems(
    availability_status: Optional[str] = Query(None, description="Filter by availability status"),
    db: Session = Depends(get_session),
):
    items, total = svc.list_systems(db, availability_status)
    return SystemListResponse(items=items, total=total)


@systems_router.get("/{system_id}", response_model=SystemResponse)
def get_system(system_id: str, db: Session = Depends(get_session)):
    return svc.get_system(db, system_id)


@systems_router.patch("/{system_id}/status", response_model=SystemResponse)
def update_system_status(system_id: str, upd: SystemStatusUpdate, db: Session = Depends(get_session)):
    return svc.update_system_status(db, system_id, upd)


@workflows_router.get("", response_model=WorkflowListResponse)
def list_workflows(db: Session = Depends(get_session)):
    items = svc.list_workflows(db)
    return WorkflowListResponse(items=items, total=len(items))


@resources_router.get("", response_model=ResourceListResponse)
def list_resources(db: Session = Depends(get_session)):
    items = svc.list_resources(db)
    return ResourceListResponse(items=items, total=len(items))
