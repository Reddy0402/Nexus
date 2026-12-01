"""Human feedback / correction model (§14.5).

Stores human corrections linked to findings, preserving the original finding snapshot.
"""

from sqlmodel import Field

from app.models.base import BaseModel


class HumanFeedback(BaseModel, table=True):
    __tablename__ = "human_feedback"

    feedback_id: str = Field(index=True, unique=True, max_length=50)
    finding_id: str = Field(index=True, max_length=50)

    original_finding_snapshot: str = Field(max_length=4000)  # JSON string of original finding
    correction_text: str = Field(max_length=2000)

    # Verified status (§13): CONFIRMED | REPORTED | POTENTIAL | UNVERIFIED | CONTRADICTED | NEEDS_VERIFICATION
    verified_status: str = Field(default="REPORTED", index=True, max_length=30)

    reviewer_role: str = Field(max_length=100)  # e.g. Department Manager, Incident Commander
    reviewer_label: str = Field(max_length=100)  # demo identity only unless real auth exists

    related_department_id: str | None = Field(default=None, index=True, max_length=100)
    supersedes_finding: bool = Field(default=False)
