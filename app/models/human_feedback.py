"""Human feedback / correction model (§14.5).

Stores human corrections linked to findings, preserving the original finding snapshot.
"""

from sqlmodel import Field

from app.models.base import BaseModel


class HumanFeedback(BaseModel, table=True):
    __tablename__ = "human_feedback"

    feedback_id: str = Field(default="", index=True, unique=True)
    finding_id: str = Field(default="", index=True)

    original_finding_snapshot: str = Field(default="")
    correction_text: str = Field(default="")

    # Verified status (§13): CONFIRMED | REPORTED | POTENTIAL | UNVERIFIED | CONTRADICTED | NEEDS_VERIFICATION
    verified_status: str = Field(default="REPORTED", index=True)

    reviewer_role: str = Field(default="")
    reviewer_label: str = Field(default="")

    related_department_id: str = Field(default="", index=True)
    supersedes_finding: bool = Field(default=False)
