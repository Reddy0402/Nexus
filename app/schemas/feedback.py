"""Schemas for human feedback / corrections (§14.5)."""

from typing import List

from pydantic import BaseModel, Field, validator

from app.schemas.common import EVIDENCE_STATUSES, check_enum, check_id


class FeedbackCreate(BaseModel):
    finding_id: str = Field(default="")
    correction_text: str = Field(default="")
    verified_status: str = Field(default="REPORTED")
    reviewer_role: str = Field(default="")
    reviewer_label: str = Field(default="", description="Demo identity only unless real authentication exists")
    related_department_id: str = Field(default="")
    supersedes_finding: bool = Field(default=False)

    @validator("finding_id", "correction_text", always=True)
    def _req(cls, v, field):
        if not v.strip():
            raise ValueError(f"{field.name} is required")
        return v

    @validator("finding_id")
    def _fid(cls, v):
        return check_id(v, "finding_id")

    @validator("related_department_id")
    def _did(cls, v):
        return check_id(v, "related_department_id")

    @validator("verified_status")
    def _vs(cls, v):
        return check_enum(v, EVIDENCE_STATUSES, "verified_status", allow_blank=False)


class FeedbackResponse(BaseModel):
    feedback_id: str = Field(default="")
    finding_id: str = Field(default="")
    original_finding_snapshot: str = Field(default="", description="JSON snapshot of the finding at correction time")
    correction_text: str = Field(default="")
    verified_status: str = Field(default="")
    reviewer_role: str = Field(default="")
    reviewer_label: str = Field(default="")
    related_department_id: str = Field(default="")
    supersedes_finding: bool = Field(default=False)
    created_at: str = Field(default="")

    class Config:
        orm_mode = True


class FeedbackListResponse(BaseModel):
    items: List[FeedbackResponse]
    total: int
    skip: int
    limit: int
