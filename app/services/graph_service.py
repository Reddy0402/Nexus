"""Dependency graph service using NetworkX (§10.5).

Loads the graph definition from JSON, validates node IDs, edge IDs and edge
endpoints, and answers dependency queries for the AI assessment layer.

Critical rules
- A dependency path identifies a POTENTIAL effect needing verification. It never
  proves an outage, and an edge's ``verification`` (UNVERIFIED | VERIFIED) never
  turns a path into a CONFIRMED operational impact. ``impact_basis`` is always POTENTIAL.
- ``DEPENDS_ON`` is read in reverse: ``A DEPENDS_ON B`` means B is upstream of A, so
  a problem with B can reach A. Such edges are returned as stored (source_id=A,
  target_id=B) with ``traversed_reverse=true``. All other relationship types follow
  their stored direction.
"""

import json
import os
from typing import Any, Dict, List, Optional, Tuple

import networkx as nx

from app.services.id_service import is_valid_id

GRAPH_JSON_PATH = os.getenv(
    "DEPENDENCY_GRAPH_JSON",
    os.path.join("data", "synthetic", "dependency_edges.json"),
)

VALID_NODE_TYPES = {"SYSTEM", "DEPARTMENT", "WORKFLOW", "RESOURCE", "REPORTING_CHANNEL"}
VALID_RELATIONSHIP_TYPES = {
    "DEPENDS_ON",
    "PROVIDES_INFORMATION_TO",
    "SUPPORTS_WORKFLOW",
    "USED_BY_DEPARTMENT",
    "REQUIRES_CONFIRMATION_FROM",
    "POTENTIALLY_AFFECTS",
}
VALID_VERIFICATION = {"UNVERIFIED", "VERIFIED"}

# seed file -> (list key, id key); used only to look up display names
_NAME_SOURCES = [
    ("departments.json", "departments", "department_id"),
    ("systems.json", "systems", "system_id"),
    ("workflows.json", "workflows", "workflow_id"),
    ("resources.json", "resources", "resource_id"),
]


class GraphService:
    """Service for loading and querying the hospital dependency graph."""

    def __init__(self, graph_json_path: str = GRAPH_JSON_PATH):
        self.graph_json_path = graph_json_path
        self.graph: nx.DiGraph = nx.DiGraph()  # stored direction, for plain path queries
        self._nodes: Dict[str, Dict[str, Any]] = {}
        self._edges: Dict[str, Dict[str, Any]] = {}  # edge_id -> edge
        self._adj: Dict[str, List[Tuple[str, str, bool]]] = {}  # impact direction: node -> [(next, edge_id, reversed)]
        self._loaded = False
        self._load_errors: List[str] = []

    # ------------------------------------------------------------------ loading
    def _load_names(self) -> Dict[str, str]:
        names: Dict[str, str] = {}
        base = os.path.dirname(self.graph_json_path)
        for fname, key, id_key in _NAME_SOURCES:
            path = os.path.join(base, fname)
            if not os.path.exists(path):
                continue
            with open(path, "r", encoding="utf-8") as fh:
                raw = json.load(fh)
            for row in raw.get(key, []) if isinstance(raw, dict) else raw:
                if row.get(id_key):
                    names[row[id_key]] = row.get("name") or row.get("display_name") or row[id_key]
        return names

    def load(self) -> Tuple[bool, List[str]]:
        """Load the graph from JSON and validate. Returns (success, errors).

        Invalid edges are skipped and recorded as errors.
        """
        self.graph = nx.DiGraph()
        self._nodes, self._edges, self._adj, self._load_errors = {}, {}, {}, []

        if not os.path.exists(self.graph_json_path):
            self._loaded = True
            self._load_errors = [f"Graph JSON not found: {self.graph_json_path}"]
            return False, self._load_errors

        with open(self.graph_json_path, "r", encoding="utf-8") as f:
            raw = json.load(f)
        if isinstance(raw, dict) and "dependency_edges" in raw:
            raw_edges = raw["dependency_edges"]
        elif isinstance(raw, list):
            raw_edges = raw
        else:
            self._loaded = True
            self._load_errors = ["Graph JSON must be a list of edges or an object with a 'dependency_edges' key"]
            return False, self._load_errors

        names = self._load_names()
        err = self._load_errors.append

        # node registry (type inferred from edge definitions)
        node_types: Dict[str, str] = {}
        for e in raw_edges:
            node_types[e["source_node_id"]] = e["source_node_type"]
            node_types[e["target_node_id"]] = e["target_node_type"]
        for nid, ntype in node_types.items():
            if ntype not in VALID_NODE_TYPES:
                err(f"Node {nid} has invalid type '{ntype}'")
            if not is_valid_id(nid):
                err(f"Node ID {nid} is not a valid PREFIX-SLUG ID")

        for e in raw_edges:
            eid = e.get("edge_id", "")
            label = eid or f"{e.get('source_node_id')}->{e.get('target_node_id')}"
            if not eid or not is_valid_id(eid):
                err(f"Edge {label} has a missing or invalid edge_id")
                continue
            if eid in self._edges:
                err(f"Duplicate edge_id {eid}")
                continue
            rel = e["relationship_type"]
            if rel not in VALID_RELATIONSHIP_TYPES:
                err(f"Edge {eid} has invalid relationship '{rel}'")
                continue
            ver = e.get("verification") or "UNVERIFIED"
            if ver not in VALID_VERIFICATION:
                err(f"Edge {eid} has invalid verification '{ver}'")
                continue
            src, tgt = e["source_node_id"], e["target_node_id"]
            if node_types.get(src) not in VALID_NODE_TYPES or node_types.get(tgt) not in VALID_NODE_TYPES:
                err(f"Edge {eid} references a node with an invalid type")
                continue

            edge = {
                "edge_id": eid,
                "source_id": src,
                "target_id": tgt,
                "relationship_type": rel,
                "description": e.get("description") or "",
                "verification": ver,
                "verification_source": e.get("verification_source") or "",
            }
            self._edges[eid] = edge
            for nid in (src, tgt):
                self._nodes[nid] = {"node_id": nid, "node_type": node_types[nid], "name": names.get(nid, nid)}
                self.graph.add_node(nid, node_type=node_types[nid])
            self.graph.add_edge(src, tgt, **{k: v for k, v in edge.items() if k not in ("source_id", "target_id")})

            # impact direction: DEPENDS_ON is read backwards (B is upstream of A)
            reverse = rel == "DEPENDS_ON"
            frm, to = (tgt, src) if reverse else (src, tgt)
            self._adj.setdefault(frm, []).append((to, eid, reverse))

        for lst in self._adj.values():
            lst.sort(key=lambda t: t[1])  # deterministic output
        self._loaded = True
        return len(self._load_errors) == 0, self._load_errors

    # ------------------------------------------------------------------ lookups
    def is_loaded(self) -> bool:
        return self._loaded

    def get_load_errors(self) -> List[str]:
        return self._load_errors

    def node_exists(self, node_id: str) -> bool:
        return node_id in self._nodes

    def get_node_type(self, node_id: str) -> Optional[str]:
        node = self._nodes.get(node_id)
        return node["node_type"] if node else None

    def edge_exists(self, edge_id: str) -> bool:
        return edge_id in self._edges

    def get_edge(self, edge_id: str) -> Optional[Dict[str, Any]]:
        edge = self._edges.get(edge_id)
        return dict(edge, traversed_reverse=False) if edge else None

    # ------------------------------------------------------------------ queries
    def get_dependencies(self, node_id: str, max_depth: int = 3) -> Optional[Dict[str, Any]]:
        """Everything potentially affected downstream of ``node_id``.

        Returns every simple path (no repeated node, so cycles cannot loop) from the
        root to each reachable node, up to ``max_depth`` edges. Intermediate and
        terminal nodes are both represented. ``None`` if the node is unknown.
        """
        if not self.node_exists(node_id):
            return None

        paths: List[Dict[str, Any]] = []
        used_edges: Dict[str, Dict[str, Any]] = {}
        used_nodes: Dict[str, Dict[str, Any]] = {node_id: self._nodes[node_id]}

        def walk(current: str, node_ids: List[str], edge_ids: List[str]) -> None:
            if len(edge_ids) >= max_depth:
                return
            for nxt, eid, reverse in self._adj.get(current, []):
                if nxt in node_ids:  # simple paths only
                    continue
                new_nodes, new_edges = node_ids + [nxt], edge_ids + [eid]
                used_nodes[nxt] = self._nodes[nxt]
                used_edges[eid] = dict(self._edges[eid], traversed_reverse=reverse)
                paths.append({
                    "node_ids": new_nodes,
                    "edge_ids": new_edges,
                    "depth": len(new_edges),
                    "terminal_node_id": nxt,
                    "impact_basis": "POTENTIAL",  # never CONFIRMED, even for VERIFIED edges
                })
                walk(nxt, new_nodes, new_edges)

        walk(node_id, [node_id], [])
        return {
            "root_node_id": node_id,
            "max_depth": max_depth,
            "nodes": list(used_nodes.values()),
            "edges": sorted(used_edges.values(), key=lambda e: e["edge_id"]),
            "paths": paths,
        }

    def get_path(self, source_node_id: str, target_node_id: str) -> Optional[Dict[str, Any]]:
        """Shortest path between two nodes in the stored direction; None if absent."""
        if not self.node_exists(source_node_id) or not self.node_exists(target_node_id):
            return None
        try:
            path = nx.shortest_path(self.graph, source=source_node_id, target=target_node_id)
        except (nx.NetworkXNoPath, nx.NodeNotFound):
            return None
        edges = []
        for a, b in zip(path, path[1:]):
            eid = self.graph.get_edge_data(a, b)["edge_id"]
            edges.append(dict(self._edges[eid], traversed_reverse=False))
        return {
            "source_node_id": source_node_id,
            "target_node_id": target_node_id,
            "path": path,
            "path_length": len(path) - 1,
            "edges": edges,
        }

    def get_stats(self) -> Dict[str, Any]:
        node_types: Dict[str, int] = {}
        for n in self._nodes.values():
            node_types[n["node_type"]] = node_types.get(n["node_type"], 0) + 1
        relationship_types: Dict[str, int] = {}
        for e in self._edges.values():
            relationship_types[e["relationship_type"]] = relationship_types.get(e["relationship_type"], 0) + 1
        return {
            "node_count": len(self._nodes),
            "edge_count": len(self._edges),
            "node_types": node_types,
            "relationship_types": relationship_types,
        }


# Module-level singleton instance
graph_service = GraphService()
