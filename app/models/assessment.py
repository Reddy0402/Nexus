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
