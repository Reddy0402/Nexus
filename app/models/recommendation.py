"""Recommendation model (§14.4).

Human-reviewable recommendation linked to an assessment. Not an executed action.
"""

from sqlmodel import Field

from app.models.base import BaseModel


class Recommendation(BaseModel, table=True):
    __tablename__ = "recommendations"

    recommendation_id: str = Field(default="", index=True, unique=True)
    assessment_id: str = Field(default="", index=True)

    title: str = Field(default="")
    description: str = Field(default="")
    reason: str = Field(default="")

    evidence_refs: str = Field(default="")

    responsible_department_id: str = Field(default="", index=True)

    # Priority (§14.4): LOW | MEDIUM | HIGH | CRITICAL
    priority: str = Field(default="MEDIUM", index=True)

    # Approval status (§13): AWAITING_APPROVAL | APPROVED | REJECTED
    approval_status: str = Field(default="AWAITING_APPROVAL", index=True)

    approval_actor: str = Field(default="")
    approval_comment: str = Field(default="")
    approved_at: str = Field(default="")
    rejected_at: str = Field(default="")
