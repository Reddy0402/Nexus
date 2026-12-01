"""Action model (§14.6).

Approved action tracking linked to a recommendation.
"""

from sqlmodel import Field

from app.models.base import BaseModel


class Action(BaseModel, table=True):
    __tablename__ = "actions"

    action_id: str = Field(default="", index=True, unique=True)
    recommendation_id: str = Field(default="", index=True)

    title: str = Field(default="")

    assigned_department_id: str = Field(default="", index=True)
    assigned_owner_label: str = Field(default="")

    # Approval status (§13): AWAITING_APPROVAL | APPROVED | REJECTED
    approval_status: str = Field(default="AWAITING_APPROVAL", index=True)

    # Progress status (§13): NOT_STARTED | IN_PROGRESS | COMPLETED | BLOCKED
    progress_status: str = Field(default="NOT_STARTED", index=True)

    progress_note: str = Field(default="")
    completed_at: str = Field(default="")
