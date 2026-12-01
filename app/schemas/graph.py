"""Pydantic schemas for the dependency graph API (§10.5)."""

from typing import List
from pydantic import BaseModel, Field


class GraphNode(BaseModel):
    """A node in the dependency graph."""

    node_id: str = Field(default="", description="Unique node identifier")
    node_type: str = Field(default="", description="SYSTEM | DEPARTMENT | WORKFLOW | RESOURCE | REPORTING_CHANNEL")
    label: str = Field(default="", description="Human-readable label")


class GraphEdge(BaseModel):
    """A relationship edge in the dependency graph."""

    source_node_id: str = Field(default="", description="Source node ID")
    source_node_type: str = Field(default="", description="Source node type")
    target_node_id: str = Field(default="", description="Target node ID")
    target_node_type: str = Field(default="", description="Target node type")
    relationship_type: str = Field(default="", description="DEPENDS_ON | PROVIDES_INFORMATION_TO | SUPPORTS_WORKFLOW | USED_BY_DEPARTMENT | REQUIRES_CONFIRMATION_FROM | POTENTIALLY_AFFECTS")
    description: str = Field(default="", description="Edge description")
    source_verification: str = Field(default="", description="Source/verification metadata")


class GraphNeighbourhoodResponse(BaseModel):
    """Direct neighbours of a node (both incoming and outgoing)."""

    node_id: str = Field(default="")
    node_type: str = Field(default="")
    neighbours: List[GraphNode]
    edges: List[GraphEdge]


class GraphPathResponse(BaseModel):
    """A path between two nodes in the graph."""

    source_node_id: str = Field(default="")
    target_node_id: str = Field(default="")
    path: List[str] = Field(default=[], description="Ordered list of node IDs from source to target")
    path_length: int = Field(default=0, description="Number of edges in the path")
    edges: List[GraphEdge]


class GraphStatsResponse(BaseModel):
    """Summary statistics of the loaded graph."""

    node_count: int = Field(default=0)
    edge_count: int = Field(default=0)
    node_types: dict = Field(default={})
    relationship_types: dict = Field(default={})
