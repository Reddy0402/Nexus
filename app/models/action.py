"""Action model (§14.6).

Approved action tracking linked to a recommendation.
"""

from sqlmodel import Field

from app.models.base import BaseModel


class Action(BaseModel, table=True):
    __tablename__ = "actions"

    action_id: str = Field(index=True, unique=True, max_length=50)
    recommendation_id: str = Field(index=True, max_length=50)

    title: str = Field(max_length=200)

    assigned_department_id: str | None = Field(default=None, index=True, max_length=100)
    assigned_owner_label: str | None = Field(default=None, max_length=100)

    # Approval status (§13): AWAITING_APPROVAL | APPROVED | REJECTED
    approval_status: str = Field(default="AWAITING_APPROVAL", index=True, max_length=30)

    # Progress status (§13): NOT_STARTED | IN_PROGRESS | COMPLETED | BLOCKED
    progress_status: str = Field(default="NOT_STARTED", index=True, max_length=30)

    progress_note: str | None = Field(default=None, max_length=500)
    completed_at: str | None = Field(default=None)
