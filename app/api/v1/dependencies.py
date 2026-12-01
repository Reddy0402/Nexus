"""Dependency graph API endpoints (§10.5).

Routes:
- GET  /api/v1/dependencies/{node_id}   Return graph neighbourhood/paths for a node
- GET  /api/v1/dependencies/stats       Return graph summary statistics
"""

from fastapi import APIRouter, HTTPException

from app.services.graph_service import graph_service
from app.schemas.graph import GraphNode, GraphEdge, GraphNeighbourhoodResponse, GraphPathResponse, GraphStatsResponse

router = APIRouter(prefix="/dependencies", tags=["dependencies"])


def _ensure_loaded():
    if not graph_service.is_loaded():
        success, errors = graph_service.load()
        if not success:
            raise HTTPException(
                status_code=500,
                detail=f"Failed to load dependency graph: {'; '.join(errors)}",
            )


def _node_to_schema(node: dict) -> GraphNode:
    return GraphNode(
        node_id=node["node_id"],
        node_type=node["node_type"],
        label=node.get("label"),
    )


def _edge_to_schema(edge: dict) -> GraphEdge:
    return GraphEdge(
        source_node_id=edge["source_node_id"],
        source_node_type=edge["source_node_type"],
        target_node_id=edge["target_node_id"],
        target_node_type=edge["target_node_type"],
        relationship_type=edge["relationship_type"],
        description=edge.get("description"),
        source_verification=edge.get("source_verification"),
    )


@router.get("/{node_id}", response_model=GraphNeighbourhoodResponse)
def get_dependencies(node_id: str):
    """Return the dependency neighbourhood for a node.

    Returns direct neighbours (both incoming and outgoing) and the edges
    connecting them. A dependency path identifies a potential effect needing
    verification — it does not prove connected nodes are unavailable.
    """
    _ensure_loaded()
    result = graph_service.get_neighbourhood(node_id)
    if result is None:
        raise HTTPException(status_code=404, detail=f"Node {node_id} not found in dependency graph")
    return GraphNeighbourhoodResponse(
        node_id=result["node_id"],
        node_type=result["node_type"],
        neighbours=[_node_to_schema(n) for n in result["neighbours"]],
        edges=[_edge_to_schema(e) for e in result["edges"]],
    )


@router.get("/{node_id}/path/{target_node_id}", response_model=GraphPathResponse)
def get_dependency_path(node_id: str, target_node_id: str):
    """Return the shortest dependency path between two nodes.

    Returns None (404) if no path exists or either node is missing.
    """
    _ensure_loaded()
    result = graph_service.get_path(node_id, target_node_id)
    if result is None:
        raise HTTPException(
            status_code=404,
            detail=f"No dependency path from {node_id} to {target_node_id}",
        )
    return GraphPathResponse(
        source_node_id=result["source_node_id"],
        target_node_id=result["target_node_id"],
        path=result["path"],
        path_length=result["path_length"],
        edges=[_edge_to_schema(e) for e in result["edges"]],
    )


@router.get("/stats", response_model=GraphStatsResponse)
def get_graph_stats():
    """Return summary statistics of the loaded dependency graph."""
    _ensure_loaded()
    stats = graph_service.get_stats()
    return GraphStatsResponse(
        node_count=stats["node_count"],
        edge_count=stats["edge_count"],
        node_types=stats["node_types"],
        relationship_types=stats["relationship_types"],
    )
