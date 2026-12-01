"""Agent finding model (§14.3).

Structured individual agent finding linked to an assessment.
"""

from sqlmodel import Field

from app.models.base import BaseModel


class AgentFinding(BaseModel, table=True):
    __tablename__ = "agent_findings"

    finding_id: str = Field(index=True, unique=True, max_length=50)
    assessment_id: str = Field(index=True, max_length=50)
    agent_name: str = Field(index=True, max_length=100)

    finding_type: str = Field(max_length=100)
    statement: str = Field(max_length=2000)

    # Evidence status (§13): CONFIRMED | REPORTED | POTENTIAL | UNVERIFIED | CONTRADICTED | NEEDS_VERIFICATION
    evidence_status: str = Field(default="UNVERIFIED", index=True, max_length=30)

    evidence_refs: str | None = Field(default=None, max_length=1000)  # JSON string of report/graph/feedback IDs

    needs_verification: bool = Field(default=False)
    confidence_level: str | None = Field(default=None, index=True, max_length=10)
    confidence_basis: str | None = Field(default=None, max_length=500)
