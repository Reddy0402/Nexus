"""Dependency edge model (§10.5 / §15).

Persisted metadata for NetworkX dependency graph edges linking source/target nodes.
"""

from sqlmodel import Field

from app.models.base import BaseModel


class DependencyEdge(BaseModel, table=True):
    __tablename__ = "dependency_edges"

    source_node_id: str = Field(index=True, max_length=100)
    source_node_type: str = Field(index=True, max_length=30)  # SYSTEM | DEPARTMENT | WORKFLOW | RESOURCE | REPORTING_CHANNEL
    target_node_id: str = Field(index=True, max_length=100)
    target_node_type: str = Field(index=True, max_length=30)

    # Relationship type (§10.5): DEPENDS_ON | PROVIDES_INFORMATION_TO | SUPPORTS_WORKFLOW | USED_BY_DEPARTMENT | REQUIRES_CONFIRMATION_FROM | POTENTIALLY_AFFECTS
    relationship_type: str = Field(index=True, max_length=50)
    description: str | None = Field(default=None, max_length=500)
    source_verification: str | None = Field(default=None, max_length=200)
