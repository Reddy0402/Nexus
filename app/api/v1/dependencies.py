"""Dependency graph API endpoints (§10.5).

Routes:
- GET /api/v1/dependencies/stats                          Graph summary statistics
- GET /api/v1/dependencies/{node_id}?max_depth=3          Potential downstream impact (nodes, edges, paths)
- GET /api/v1/dependencies/{node_id}/path/{target_node_id}  Shortest stored-direction path

The backend does all traversal and direction handling; callers only read the result.
Every path is POTENTIAL: a relationship never proves an outage.
"""

from fastapi import APIRouter, Query

from app.core.errors import NexusError
from app.schemas.graph import DependencyResponse, GraphPathResponse, GraphStatsResponse
from app.services.graph_service import graph_service

router = APIRouter(prefix="/dependencies", tags=["dependencies"])


def _ensure_loaded() -> None:
    if not graph_service.is_loaded():
        success, errors = graph_service.load()
        if not success:
            raise NexusError(500, "GRAPH_LOAD_FAILED", "Failed to load dependency graph", {"errors": errors})


@router.get("/stats", response_model=GraphStatsResponse)
def get_graph_stats():
    """Summary statistics of the loaded dependency graph."""
    _ensure_loaded()
    return GraphStatsResponse(**graph_service.get_stats())


@router.get("/{node_id}", response_model=DependencyResponse)
def get_dependencies(
    node_id: str,
    max_depth: int = Query(3, ge=1, le=5, description="Maximum number of edges from the root (1-5)"),
):
    """Everything potentially affected downstream of ``node_id``.

    Returns every simple path from the root to each reachable node, up to ``max_depth``.
    ``DEPENDS_ON`` edges are read in reverse (flagged ``traversed_reverse``). A node with
    nothing downstream returns ``paths: []`` with the root as the only node.
    """
    _ensure_loaded()
    result = graph_service.get_dependencies(node_id, max_depth=max_depth)
    if result is None:
        raise NexusError(404, "NOT_FOUND", f"Node {node_id} not found in dependency graph", {"node_id": node_id})
    return DependencyResponse(**result)


@router.get("/{node_id}/path/{target_node_id}", response_model=GraphPathResponse)
def get_dependency_path(node_id: str, target_node_id: str):
    """Shortest path between two nodes in the stored direction; 404 if none."""
    _ensure_loaded()
    result = graph_service.get_path(node_id, target_node_id)
    if result is None:
        raise NexusError(
            404, "NOT_FOUND", f"No dependency path from {node_id} to {target_node_id}",
            {"node_id": node_id, "target_node_id": target_node_id},
        )
    return GraphPathResponse(**result)
