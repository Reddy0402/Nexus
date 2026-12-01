"""Typed dependency-graph response, as agreed with Sai (Phase 2).

Endpoint (backend-owned, NOT implemented here):
``GET /api/v1/dependencies/{node_id}?max_depth=3``

Agreed rules this module enforces
---------------------------------
* The backend does the traversal. Agents only READ the returned ``paths``.
* ``impact_basis`` is always ``POTENTIAL``: a dependency path is never proof of an
  outage, and a ``VERIFIED`` edge verifies the *relationship*, not an impact.
* ``DEPENDS_ON`` edges are traversed in reverse (``traversed_reverse=True``);
  every other relationship follows its stored direction. The original edge
  ``source_id`` / ``target_id`` are always preserved.

These models use ``extra="ignore"`` (unlike our own outputs): this is an inbound
payload from another team, so additive backend fields must not break the agents.
Structural consistency (paths vs nodes/edges) is still validated strictly.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Literal, Self

from pydantic import ConfigDict, Field, model_validator

from .base import EdgeId, IdStr, NexusModel, NonEmptyStr


class GraphNodeType(StrEnum):
    SYSTEM = "SYSTEM"
    DEPARTMENT = "DEPARTMENT"
    WORKFLOW = "WORKFLOW"
    RESOURCE = "RESOURCE"
    REPORTING_CHANNEL = "REPORTING_CHANNEL"


class RelationshipType(StrEnum):
    DEPENDS_ON = "DEPENDS_ON"
    PROVIDES_INFORMATION_TO = "PROVIDES_INFORMATION_TO"
    SUPPORTS_WORKFLOW = "SUPPORTS_WORKFLOW"
    USED_BY_DEPARTMENT = "USED_BY_DEPARTMENT"
    REQUIRES_CONFIRMATION_FROM = "REQUIRES_CONFIRMATION_FROM"
    POTENTIALLY_AFFECTS = "POTENTIALLY_AFFECTS"


class EdgeVerification(StrEnum):
    """Verification of the RELATIONSHIP only (never of an operational impact)."""

    UNVERIFIED = "UNVERIFIED"
    VERIFIED = "VERIFIED"


class _BackendModel(NexusModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)


#: ID prefixes confirmed for node kinds. RESOURCE / REPORTING_CHANNEL prefixes are not
#: confirmed yet, so those kinds are only checked against the generic ID format.
_NODE_PREFIX = {
    GraphNodeType.SYSTEM: "SYS-",
    GraphNodeType.DEPARTMENT: "DEPT-",
    GraphNodeType.WORKFLOW: "WF-",
}


class GraphNode(_BackendModel):
    node_id: IdStr
    node_type: GraphNodeType
    name: NonEmptyStr

    @model_validator(mode="after")
    def _id_matches_kind(self) -> Self:
        prefix = _NODE_PREFIX.get(self.node_type)
        if prefix and not self.node_id.startswith(prefix):
            raise ValueError(
                f"{self.node_type.value} node IDs must start with {prefix!r}, got {self.node_id!r}"
            )
        return self


class GraphEdge(_BackendModel):
    edge_id: EdgeId
    #: Original stored direction - never swapped, even when traversed in reverse.
    source_id: IdStr
    target_id: IdStr
    relationship_type: RelationshipType
    description: str | None = None
    verification: EdgeVerification
    #: Agreed edge fields. Both KEYS must be present in the response (``traversed_reverse``
    #: drives the DEPENDS_ON rule; ``verification_source`` may be null).
    verification_source: str | None
    traversed_reverse: bool


class GraphPath(_BackendModel):
    """One downstream path from the root node. Each edge = one GRAPH evidence ref."""

    node_ids: list[IdStr] = Field(min_length=2)
    edge_ids: list[EdgeId] = Field(min_length=1)
    depth: int = Field(ge=1)
    terminal_node_id: IdStr
    impact_basis: Literal["POTENTIAL"]


class DependencyGraphResponse(_BackendModel):
    root_node_id: IdStr
    max_depth: int = Field(ge=1)
    nodes: list[GraphNode] = Field(default_factory=list)
    edges: list[GraphEdge] = Field(default_factory=list)
    paths: list[GraphPath] = Field(default_factory=list)

    # -- lookups -----------------------------------------------------------
    def node_map(self) -> dict[str, GraphNode]:
        return {n.node_id: n for n in self.nodes}

    def edge_map(self) -> dict[str, GraphEdge]:
        return {e.edge_id: e for e in self.edges}

    # -- contract validation ----------------------------------------------
    @model_validator(mode="after")
    def _check_consistency(self) -> Self:
        nodes = self.node_map()
        edges = self.edge_map()
        if len(nodes) != len(self.nodes):
            raise ValueError("duplicate node_id in nodes")
        if len(edges) != len(self.edges):
            raise ValueError("duplicate edge_id in edges")
        if self.root_node_id not in nodes:
            raise ValueError("root_node_id is not present in nodes")
        for edge in self.edges:
            if edge.source_id not in nodes or edge.target_id not in nodes:
                raise ValueError(f"edge {edge.edge_id} references an unknown node")

        for path in self.paths:
            self._check_path(path, nodes, edges)
        return self

    def _check_path(
        self, path: GraphPath, nodes: dict[str, GraphNode], edges: dict[str, GraphEdge]
    ) -> None:
        if path.node_ids[0] != self.root_node_id:
            raise ValueError("a path must start at root_node_id")
        if len(set(path.node_ids)) != len(path.node_ids):
            raise ValueError("a path must be simple (no node may appear twice)")
        if path.terminal_node_id != path.node_ids[-1]:
            raise ValueError("terminal_node_id must equal the last node_ids entry")
        if len(path.edge_ids) != len(path.node_ids) - 1:
            raise ValueError("edge_ids must have exactly one entry per hop")
        if path.depth != len(path.edge_ids):
            raise ValueError("depth must equal the number of edges")
        if path.depth > self.max_depth:
            raise ValueError("path depth exceeds max_depth")
        for node_id in path.node_ids:
            if node_id not in nodes:
                raise ValueError(f"path references unknown node {node_id}")
        for index, edge_id in enumerate(path.edge_ids):
            edge = edges.get(edge_id)
            if edge is None:
                raise ValueError(f"path references unknown edge {edge_id}")
            here, there = path.node_ids[index], path.node_ids[index + 1]
            expected = (
                (edge.target_id, edge.source_id)
                if edge.traversed_reverse
                else (
                    edge.source_id,
                    edge.target_id,
                )
            )
            if (here, there) != expected:
                raise ValueError(
                    f"edge {edge_id} does not connect {here}->{there} "
                    f"(traversed_reverse={edge.traversed_reverse})"
                )
            # Agreed rule: only DEPENDS_ON is traversed in reverse.
            must_reverse = edge.relationship_type is RelationshipType.DEPENDS_ON
            if edge.traversed_reverse != must_reverse:
                raise ValueError(
                    f"edge {edge_id} ({edge.relationship_type.value}): traversed_reverse must be "
                    f"{must_reverse}"
                )
