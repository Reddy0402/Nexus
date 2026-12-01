"""Schemas for actions and progress tracking (§14.6)."""

from typing import List

from pydantic import BaseModel, Field, validator

from app.schemas.common import PROGRESS_STATUSES, check_enum, check_id


class ActionCreate(BaseModel):
    """Create/assign an action from an APPROVED recommendation."""

    recommendation_id: str = Field(default="")
    title: str = Field(default="", description="Defaults to the recommendation title")
    assigned_department_id: str = Field(default="", description="Defaults to the recommendation's responsible department")
    assigned_owner_label: str = Field(default="")
    actor_label: str = Field(default="")
    actor_role: str = Field(default="")

    @validator("recommendation_id", always=True)
    def _req(cls, v):
        if not v.strip():
            raise ValueError("recommendation_id is required")
        return check_id(v, "recommendation_id")

    @validator("assigned_department_id")
    def _did(cls, v):
        return check_id(v, "assigned_department_id")


class ActionUpdate(BaseModel):
    progress_status: str = Field(default="")
    progress_note: str = Field(default="")
    assigned_owner_label: str = Field(default="")
    actor_label: str = Field(default="")
    actor_role: str = Field(default="")

    @validator("progress_status")
    def _ps(cls, v):
        return check_enum(v, PROGRESS_STATUSES, "progress_status")


class ActionResponse(BaseModel):
    action_id: str = Field(default="")
    recommendation_id: str = Field(default="")
    title: str = Field(default="")
    assigned_department_id: str = Field(default="")
    assigned_owner_label: str = Field(default="")
    approval_status: str = Field(default="")
    progress_status: str = Field(default="NOT_STARTED")
    progress_note: str = Field(default="")
    created_at: str = Field(default="")
    updated_at: str = Field(default="")
    completed_at: str = Field(default="")

    class Config:
        orm_mode = True


class ActionListResponse(BaseModel):
    items: List[ActionResponse]
    total: int
    skip: int
    limit: int
