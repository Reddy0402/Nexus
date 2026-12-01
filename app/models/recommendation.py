"""Recommendation model (§14.4).

Human-reviewable recommendation linked to an assessment. Not an executed action.
"""

from sqlmodel import Field

from app.models.base import BaseModel


class Recommendation(BaseModel, table=True):
    __tablename__ = "recommendations"

    recommendation_id: str = Field(index=True, unique=True, max_length=50)
    assessment_id: str = Field(index=True, max_length=50)

    title: str = Field(max_length=200)
    description: str = Field(max_length=2000)
    reason: str | None = Field(default=None, max_length=1000)

    evidence_refs: str | None = Field(default=None, max_length=1000)  # JSON string of evidence IDs

    responsible_department_id: str | None = Field(default=None, index=True, max_length=100)

    # Priority (§14.4): LOW | MEDIUM | HIGH | CRITICAL
    priority: str = Field(default="MEDIUM", index=True, max_length=20)

    # Approval status (§13): AWAITING_APPROVAL | APPROVED | REJECTED
    approval_status: str = Field(default="AWAITING_APPROVAL", index=True, max_length=30)

    approval_actor: str | None = Field(default=None, max_length=100)
    approval_comment: str | None = Field(default=None, max_length=500)
    approved_at: str | None = Field(default=None)
    rejected_at: str | None = Field(default=None)
