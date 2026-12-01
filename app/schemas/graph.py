"""Schemas for the dependency graph API (§10.5 / agreed contract with the AI layer)."""

from typing import List

from pydantic import BaseModel, Field


class GraphNode(BaseModel):
    node_id: str = Field(default="")
    node_type: str = Field(default="", description="SYSTEM | DEPARTMENT | WORKFLOW | RESOURCE | REPORTING_CHANNEL")
    name: str = Field(default="", description="Display name from the seed data")


class GraphEdge(BaseModel):
    edge_id: str = Field(default="", description="Stable EDGE-NNNN ID; cite it as GRAPH evidence")
    source_id: str = Field(default="", description="Source as stored")
    target_id: str = Field(default="", description="Target as stored")
    relationship_type: str = Field(
        default="",
        description="DEPENDS_ON | PROVIDES_INFORMATION_TO | SUPPORTS_WORKFLOW | USED_BY_DEPARTMENT | REQUIRES_CONFIRMATION_FROM | POTENTIALLY_AFFECTS",
    )
    description: str = Field(default="")
    verification: str = Field(default="UNVERIFIED", description="UNVERIFIED | VERIFIED (never implies a confirmed outage)")
    verification_source: str = Field(default="", description="Original source / verification text")
    traversed_reverse: bool = Field(default=False, description="True when the edge was walked against its stored direction (DEPENDS_ON)")


class GraphPath(BaseModel):
    node_ids: List[str] = Field(default=[], description="Ordered from the root to the potentially affected node")
    edge_ids: List[str] = Field(default=[])
    depth: int = Field(default=0)
    terminal_node_id: str = Field(default="")
    impact_basis: str = Field(default="POTENTIAL", description="Always POTENTIAL; never CONFIRMED")


class DependencyResponse(BaseModel):
    root_node_id: str = Field(default="")
    max_depth: int = Field(default=3)
    nodes: List[GraphNode]
    edges: List[GraphEdge]
    paths: List[GraphPath]


class GraphPathResponse(BaseModel):
    source_node_id: str = Field(default="")
    target_node_id: str = Field(default="")
    path: List[str] = Field(default=[], description="Ordered node IDs from source to target (stored direction)")
    path_length: int = Field(default=0)
    edges: List[GraphEdge]


class GraphStatsResponse(BaseModel):
    node_count: int = Field(default=0)
    edge_count: int = Field(default=0)
    node_types: dict = Field(default={})
    relationship_types: dict = Field(default={})
