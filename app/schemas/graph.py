"""Pydantic schemas for the dependency graph API (§10.5)."""

from typing import Optional, List
from pydantic import BaseModel, Field


class GraphNode(BaseModel):
    """A node in the dependency graph."""

    node_id: str = Field(..., description="Unique node identifier")
    node_type: str = Field(..., description="SYSTEM | DEPARTMENT | WORKFLOW | RESOURCE | REPORTING_CHANNEL")
    label: Optional[str] = Field(None, description="Human-readable label")


class GraphEdge(BaseModel):
    """A relationship edge in the dependency graph."""

    source_node_id: str = Field(..., description="Source node ID")
    source_node_type: str = Field(..., description="Source node type")
    target_node_id: str = Field(..., description="Target node ID")
    target_node_type: str = Field(..., description="Target node type")
    relationship_type: str = Field(..., description="DEPENDS_ON | PROVIDES_INFORMATION_TO | SUPPORTS_WORKFLOW | USED_BY_DEPARTMENT | REQUIRES_CONFIRMATION_FROM | POTENTIALLY_AFFECTS")
    description: Optional[str] = Field(None, description="Edge description")
    source_verification: Optional[str] = Field(None, description="Source/verification metadata")


class GraphNeighbourhoodResponse(BaseModel):
    """Direct neighbours of a node (both incoming and outgoing)."""

    node_id: str
    node_type: str
    neighbours: List[GraphNode]
    edges: List[GraphEdge]


class GraphPathResponse(BaseModel):
    """A path between two nodes in the graph."""

    source_node_id: str
    target_node_id: str
    path: List[str] = Field(..., description="Ordered list of node IDs from source to target")
    path_length: int = Field(..., description="Number of edges in the path")
    edges: List[GraphEdge] = Field(..., description="Edges along the path")


class GraphStatsResponse(BaseModel):
    """Summary statistics of the loaded graph."""

    node_count: int
    edge_count: int
    node_types: dict
    relationship_types: dict
