"""Assessment model (§14 / §15).

One full assessment execution linking an incident to findings and recommendations.
"""

from sqlmodel import Field

from app.models.base import BaseModel


class Assessment(BaseModel, table=True):
    __tablename__ = "assessments"

    assessment_id: str = Field(default="", index=True, unique=True)
    incident_id: str = Field(default="", index=True)

    # Executive summary from Crisis Reasoning Coordinator
    summary: str = Field(default="")

    # Incident pattern hypothesis — cause remains unconfirmed unless verified
    incident_pattern_hypothesis: str = Field(default="")

    # Request / lifecycle (§16.3): PENDING | IN_PROGRESS | COMPLETED | FAILED
    status: str = Field(default="PENDING", index=True)
    requested_by: str = Field(default="")
    include_verified_feedback: bool = Field(default=True)
    failure_reason: str = Field(default="")
    completed_at: str = Field(default="")

    # JSON-encoded lists (structured output persisted from the orchestration layer)
    report_ids: str = Field(default="[]")
    confirmed_impacts: str = Field(default="[]")
    potential_impacts: str = Field(default="[]")
    contradictions: str = Field(default="[]")
    missing_information: str = Field(default="[]")

    # Dispatch to the AI service (HTTP)
    dispatched_at: str = Field(default="")
    dispatch_attempts: int = Field(default=0)
