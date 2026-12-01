"""Agent finding model (§14.3).

Structured individual agent finding linked to an assessment.
"""

from sqlmodel import Field

from app.models.base import BaseModel


class AgentFinding(BaseModel, table=True):
    __tablename__ = "agent_findings"

    finding_id: str = Field(default="", index=True, unique=True)
    assessment_id: str = Field(default="", index=True)
    agent_name: str = Field(default="", index=True)

    finding_type: str = Field(default="")
    statement: str = Field(default="")

    # Evidence status (§13): CONFIRMED | REPORTED | POTENTIAL | UNVERIFIED | CONTRADICTED | NEEDS_VERIFICATION
    evidence_status: str = Field(default="UNVERIFIED", index=True)

    evidence_refs: str = Field(default="")

    needs_verification: bool = Field(default=False)
    confidence_level: str = Field(default="", index=True)
    confidence_basis: str = Field(default="")
