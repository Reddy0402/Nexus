"""Schemas for reference data: departments, systems, workflows, resources (§10.3 / §16.1)."""

from typing import List

from pydantic import BaseModel, Field, validator

from app.schemas.common import DEPARTMENT_STATUSES, DOWNTIME_STATUSES, SYSTEM_AVAILABILITY, check_enum


class DepartmentResponse(BaseModel):
    id: str = Field(default="", description="Stable department ID, e.g. DEPT-ED")
    name: str = Field(default="")
    display_name: str = Field(default="")
    description: str = Field(default="")
    operational_status: str = Field(default="UNKNOWN")
    downtime_procedure_status: str = Field(default="NOT_REQUIRED")
    last_updated_at: str = Field(default="")

    class Config:
        orm_mode = True


class DepartmentListResponse(BaseModel):
    items: List[DepartmentResponse]
    total: int


class DepartmentStatusUpdate(BaseModel):
    """Update a department's operational and/or downtime procedure status."""

    operational_status: str = Field(default="")
    downtime_procedure_status: str = Field(default="")
    actor_label: str = Field(default="")
    actor_role: str = Field(default="")

    @validator("operational_status")
    def _op(cls, v):
        return check_enum(v, DEPARTMENT_STATUSES, "operational_status")

    @validator("downtime_procedure_status")
    def _dt(cls, v):
        return check_enum(v, DOWNTIME_STATUSES, "downtime_procedure_status")


class RestorationConfirmation(BaseModel):
    """Human confirmation that a department has been restored (§10.7)."""

    actor_label: str = Field(default="")
    actor_role: str = Field(default="")
    reconciliation_notes: str = Field(default="", description="Recovery reconciliation tasks / notes")


class SystemResponse(BaseModel):
    id: str = Field(default="")
    name: str = Field(default="")
    display_name: str = Field(default="")
    description: str = Field(default="")
    availability_status: str = Field(default="UNKNOWN")

    class Config:
        orm_mode = True


class SystemListResponse(BaseModel):
    items: List[SystemResponse]
    total: int


class SystemStatusUpdate(BaseModel):
    availability_status: str = Field(default="")
    actor_label: str = Field(default="")
    actor_role: str = Field(default="")

    @validator("availability_status", always=True)
    def _av(cls, v):
        return check_enum(v, SYSTEM_AVAILABILITY, "availability_status", allow_blank=False)


class WorkflowResponse(BaseModel):
    id: str = Field(default="")
    name: str = Field(default="")
    display_name: str = Field(default="")
    description: str = Field(default="")

    class Config:
        orm_mode = True


class ResourceResponse(BaseModel):
    id: str = Field(default="")
    name: str = Field(default="")
    display_name: str = Field(default="")
    resource_type: str = Field(default="")
    description: str = Field(default="")
    available_quantity: int = Field(default=0)

    class Config:
        orm_mode = True


class WorkflowListResponse(BaseModel):
    items: List[WorkflowResponse]
    total: int


class ResourceListResponse(BaseModel):
    items: List[ResourceResponse]
    total: int
