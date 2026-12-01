"""Dependency graph service using NetworkX (§10.5).

Loads the graph definition from JSON, validates node IDs and edge endpoints,
and exposes query methods for dependency neighbourhoods and paths.

Critical rule: a dependency path identifies a potential effect needing
verification — it must not automatically mark connected systems or
departments as unavailable.
"""

import json
import os
from typing import Optional, List, Dict, Any, Tuple

import networkx as nx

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


class GraphService:
    """Service for loading and querying the hospital dependency graph."""

    def __init__(self, graph_json_path: str = GRAPH_JSON_PATH):
        self.graph_json_path = graph_json_path
        self.graph: nx.DiGraph = nx.DiGraph()
        self._nodes: Dict[str, Dict[str, Any]] = {}
        self._edges: List[Dict[str, Any]] = []
        self._loaded = False
        self._load_errors: List[str] = []

    def load(self) -> Tuple[bool, List[str]]:
        """Load the graph from JSON and validate.

        Returns (success, errors). If validation fails, edges referencing
        invalid nodes are skipped and recorded as errors.
        """
        if not os.path.exists(self.graph_json_path):
            self._loaded = True
            self._load_errors = [f"Graph JSON not found: {self.graph_json_path}"]
            return False, self._load_errors

        with open(self.graph_json_path, "r", encoding="utf-8") as f:
            raw = json.load(f)

        # Support both a bare array and an object with a "dependency_edges" key
        if isinstance(raw, dict) and "dependency_edges" in raw:
            raw_edges = raw["dependency_edges"]
        elif isinstance(raw, list):
            raw_edges = raw
        else:
            self._loaded = True
            self._load_errors = ["Graph JSON must be a list of edges or an object with a 'dependency_edges' key"]
            return False, self._load_errors

        # First pass: collect all node IDs from edges
        node_ids: set = set()
        for edge in raw_edges:
            node_ids.add(edge["source_node_id"])
            node_ids.add(edge["target_node_id"])

        # Build node metadata (type inferred from edge definitions)
        node_types: Dict[str, str] = {}
        for edge in raw_edges:
            node_types[edge["source_node_id"]] = edge["source_node_type"]
            node_types[edge["target_node_id"]] = edge["target_node_type"]

        # Validate node types
        for nid, ntype in node_types.items():
            if ntype not in VALID_NODE_TYPES:
                self._load_errors.append(
                    f"Node {nid} has invalid type '{ntype}'"
                )

        # Validate relationship types and build graph
        valid_edges = []
        for edge in raw_edges:
            rel = edge["relationship_type"]
            if rel not in VALID_RELATIONSHIP_TYPES:
                self._load_errors.append(
                    f"Edge {edge['source_node_id']} -> {edge['target_node_id']} "
                    f"has invalid relationship '{rel}'"
                )
                continue

            src = edge["source_node_id"]
            tgt = edge["target_node_id"]

            # Validate endpoints reference known nodes
            if src not in node_types:
                self._load_errors.append(
                    f"Edge source node {src} not defined"
                )
                continue
            if tgt not in node_types:
                self._load_errors.append(
                    f"Edge target node {tgt} not defined"
                )
                continue

            self.graph.add_node(src, node_type=node_types[src])
            self.graph.add_node(tgt, node_type=node_types[tgt])
            self.graph.add_edge(
                src,
                tgt,
                relationship_type=rel,
                description=edge.get("description"),
                source_verification=edge.get("source_verification"),
            )
            valid_edges.append(edge)

        self._nodes = {nid: {"node_type": ntype} for nid, ntype in node_types.items()}
        self._edges = valid_edges
        self._loaded = True
        return len(self._load_errors) == 0, self._load_errors

    def is_loaded(self) -> bool:
        return self._loaded

    def get_load_errors(self) -> List[str]:
        return self._load_errors

    def node_exists(self, node_id: str) -> bool:
        return node_id in self.graph

    def get_node_type(self, node_id: str) -> Optional[str]:
        if node_id in self.graph:
            return self.graph.nodes[node_id].get("node_type")
        return None

    def get_neighbourhood(self, node_id: str) -> Optional[Dict[str, Any]]:
        """Return direct neighbours (predecessors and successors) of a node.

        A dependency path identifies a potential effect needing verification
        — it must not automatically mark connected nodes as unavailable.
        """
        if not self.node_exists(node_id):
            return None

        node_type = self.get_node_type(node_id)
        neighbour_nodes: Dict[str, Dict[str, str]] = {}
        edges: List[Dict[str, Any]] = []

        # Outgoing edges (node -> target)
        for _, tgt, data in self.graph.out_edges(node_id, data=True):
            tgt_type = self.graph.nodes[tgt].get("node_type", "")
            neighbour_nodes[tgt] = {"node_id": tgt, "node_type": tgt_type, "label": tgt}
            edges.append({
                "source_node_id": node_id,
                "source_node_type": node_type or "",
                "target_node_id": tgt,
                "target_node_type": tgt_type,
                "relationship_type": data.get("relationship_type", ""),
                "description": data.get("description"),
                "source_verification": data.get("source_verification"),
            })

        # Incoming edges (source -> node)
        for src, _, data in self.graph.in_edges(node_id, data=True):
            src_type = self.graph.nodes[src].get("node_type", "")
            neighbour_nodes[src] = {"node_id": src, "node_type": src_type, "label": src}
            edges.append({
                "source_node_id": src,
                "source_node_type": src_type,
                "target_node_id": node_id,
                "target_node_type": node_type or "",
                "relationship_type": data.get("relationship_type", ""),
                "description": data.get("description"),
                "source_verification": data.get("source_verification"),
            })

        return {
            "node_id": node_id,
            "node_type": node_type or "",
            "neighbours": list(neighbour_nodes.values()),
            "edges": edges,
        }

    def get_path(self, source_node_id: str, target_node_id: str) -> Optional[Dict[str, Any]]:
        """Return the shortest directed path between two nodes.

        Returns None if no path exists or either node is missing.
        """
        if not self.node_exists(source_node_id) or not self.node_exists(target_node_id):
            return None

        try:
            path = nx.shortest_path(self.graph, source=source_node_id, target=target_node_id)
        except (nx.NetworkXNoPath, nx.NodeNotFound):
            return None

        path_edges: List[Dict[str, Any]] = []
        for i in range(len(path) - 1):
            src = path[i]
            tgt = path[i + 1]
            data = self.graph.get_edge_data(src, tgt, {})
            src_type = self.graph.nodes[src].get("node_type", "")
            tgt_type = self.graph.nodes[tgt].get("node_type", "")
            path_edges.append({
                "source_node_id": src,
                "source_node_type": src_type,
                "target_node_id": tgt,
                "target_node_type": tgt_type,
                "relationship_type": data.get("relationship_type", ""),
                "description": data.get("description"),
                "source_verification": data.get("source_verification"),
            })

        return {
            "source_node_id": source_node_id,
            "target_node_id": target_node_id,
            "path": path,
            "path_length": len(path) - 1,
            "edges": path_edges,
        }

    def get_stats(self) -> Dict[str, Any]:
        """Return summary statistics of the loaded graph."""
        node_types: Dict[str, int] = {}
        for _, data in self.graph.nodes(data=True):
            ntype = data.get("node_type", "UNKNOWN")
            node_types[ntype] = node_types.get(ntype, 0) + 1

        relationship_types: Dict[str, int] = {}
        for _, _, data in self.graph.edges(data=True):
            rel = data.get("relationship_type", "UNKNOWN")
            relationship_types[rel] = relationship_types.get(rel, 0) + 1

        return {
            "node_count": self.graph.number_of_nodes(),
            "edge_count": self.graph.number_of_edges(),
            "node_types": node_types,
            "relationship_types": relationship_types,
        }


# Module-level singleton instance
graph_service = GraphService()
