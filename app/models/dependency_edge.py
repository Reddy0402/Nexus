"""Dependency edge model (§10.5 / §15).

Persisted metadata for NetworkX dependency graph edges linking source/target nodes.
"""

from sqlmodel import Field

from app.models.base import BaseModel


class DependencyEdge(BaseModel, table=True):
    __tablename__ = "dependency_edges"

    source_node_id: str = Field(default="", index=True)
    source_node_type: str = Field(default="", index=True)  # SYSTEM | DEPARTMENT | WORKFLOW | RESOURCE | REPORTING_CHANNEL
    target_node_id: str = Field(default="", index=True)
    target_node_type: str = Field(default="", index=True)

    # Relationship type (§10.5): DEPENDS_ON | PROVIDES_INFORMATION_TO | SUPPORTS_WORKFLOW | USED_BY_DEPARTMENT | REQUIRES_CONFIRMATION_FROM | POTENTIALLY_AFFECTS
    relationship_type: str = Field(default="", index=True)
    description: str = Field(default="")
    source_verification: str = Field(default="")

    # Stable edge ID (EDGE-NNNN) from dependency_edges.json, cited as GRAPH evidence
    edge_id: str = Field(default="", index=True)
    # Verification (UNVERIFIED | VERIFIED) is separate from the source text; neither proves an outage
    verification: str = Field(default="UNVERIFIED")
    verification_source: str = Field(default="")
