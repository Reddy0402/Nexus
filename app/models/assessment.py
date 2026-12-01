"""Assessment model (§14 / §15).

One full assessment execution linking an incident to findings and recommendations.
"""

from sqlmodel import Field

from app.models.base import BaseModel


class Assessment(BaseModel, table=True):
    __tablename__ = "assessments"

    assessment_id: str = Field(index=True, unique=True, max_length=50)
    incident_id: str | None = Field(default=None, index=True, max_length=50)

    # Executive summary from Crisis Reasoning Coordinator
    summary: str | None = Field(default=None, max_length=2000)

    # Incident pattern hypothesis — cause remains unconfirmed unless verified
    incident_pattern_hypothesis: str | None = Field(default=None, max_length=1000)
