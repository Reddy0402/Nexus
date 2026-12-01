"""Deterministic MOCK fixtures for Phase 2 tests.

Everything here is synthetic and stands in for Sai's backend, which is not available
yet. IDs follow the agreed format but are test-local; do not treat them as seed data.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any

from ai.schemas import DependencyGraphResponse, IncidentReportContext

T0 = datetime(2026, 12, 1, 9, 15, tzinfo=UTC)


def make_report(
    report_id: str,
    department_id: str,
    system_id: str | None,
    *,
    minutes: float = 0,
    description: str = "System unavailable",
    verification_status: str = "REPORTED",
    workaround_status: str | None = None,
    operational_impact: str | None = None,
    additional_information_required: str | None = None,
    report_status: str = "RECEIVED",
) -> IncidentReportContext:
    when = T0 + timedelta(minutes=minutes)
    return IncidentReportContext(
        report_id=report_id,
        department_id=department_id,
        system_id=system_id,
        occurred_at=when,
        reported_at=when + timedelta(minutes=1),
        description=description,
        source="manual entry",
        verification_status=verification_status,
        workaround_status=workaround_status,
        operational_impact=operational_impact,
        additional_information_required=additional_information_required,
        report_status=report_status,
    )


def ext(
    report_id: str,
    *,
    category: str = "SYSTEM_UNAVAILABLE",
    systems: tuple[tuple[str, str], ...] = (),
    ops: str = "UNKNOWN",
    downtime: str = "UNKNOWN",
    workflows: tuple[str, ...] = (),
    departments: tuple[str, ...] = (),
) -> dict[str, Any]:
    """One extraction as the model would return it."""
    return {
        "report_id": report_id,
        "category": category,
        "systems": [{"system_id": s, "stated_availability": a} for s, a in systems],
        "workflow_ids": list(workflows),
        "department_ids": list(departments),
        "stated_department_operational_status": ops,
        "downtime_procedure_status": downtime,
    }


def batch(*extractions: dict[str, Any]) -> str:
    return json.dumps({"extractions": list(extractions)})


# ------------------------------------------------------------------ graphs
def _node(node_id: str, node_type: str, name: str) -> dict[str, str]:
    return {"node_id": node_id, "node_type": node_type, "name": name}


def _edge(
    edge_id: str,
    source: str,
    target: str,
    relationship: str,
    *,
    verification: str = "UNVERIFIED",
    reverse: bool = False,
) -> dict[str, Any]:
    return {
        "edge_id": edge_id,
        "source_id": source,
        "target_id": target,
        "relationship_type": relationship,
        "description": f"{source} {relationship} {target}",
        "verification": verification,
        "verification_source": "System documentation" if verification == "VERIFIED" else None,
        "traversed_reverse": reverse,
    }


def ehr_graph(*, ehr_edge_verification: str = "UNVERIFIED") -> DependencyGraphResponse:
    """SYS-EHR -> WF-PATIENT-RECORD-ACCESS -> {DEPT-ED, DEPT-ICU}."""
    return DependencyGraphResponse.model_validate(
        {
            "root_node_id": "SYS-EHR",
            "max_depth": 3,
            "nodes": [
                _node("SYS-EHR", "SYSTEM", "EHR"),
                _node("WF-PATIENT-RECORD-ACCESS", "WORKFLOW", "Patient record access"),
                _node("DEPT-ED", "DEPARTMENT", "Emergency Department"),
                _node("DEPT-ICU", "DEPARTMENT", "ICU"),
            ],
            "edges": [
                _edge(
                    "EDGE-0001",
                    "SYS-EHR",
                    "WF-PATIENT-RECORD-ACCESS",
                    "SUPPORTS_WORKFLOW",
                    verification=ehr_edge_verification,
                ),
                _edge(
                    "EDGE-0002",
                    "WF-PATIENT-RECORD-ACCESS",
                    "DEPT-ED",
                    "USED_BY_DEPARTMENT",
                    verification="VERIFIED",
                ),
                _edge(
                    "EDGE-0003",
                    "WF-PATIENT-RECORD-ACCESS",
                    "DEPT-ICU",
                    "USED_BY_DEPARTMENT",
                    verification="VERIFIED",
                ),
            ],
            "paths": [
                {
                    "node_ids": ["SYS-EHR", "WF-PATIENT-RECORD-ACCESS", "DEPT-ED"],
                    "edge_ids": ["EDGE-0001", "EDGE-0002"],
                    "depth": 2,
                    "terminal_node_id": "DEPT-ED",
                    "impact_basis": "POTENTIAL",
                },
                {
                    "node_ids": ["SYS-EHR", "WF-PATIENT-RECORD-ACCESS", "DEPT-ICU"],
                    "edge_ids": ["EDGE-0001", "EDGE-0003"],
                    "depth": 2,
                    "terminal_node_id": "DEPT-ICU",
                    "impact_basis": "POTENTIAL",
                },
            ],
        }
    )


def adt_graph_reverse() -> DependencyGraphResponse:
    """Stored edge is WF-ADMISSION DEPENDS_ON SYS-ADT; downstream traversal reverses it."""
    return DependencyGraphResponse.model_validate(
        {
            "root_node_id": "SYS-ADT",
            "max_depth": 3,
            "nodes": [
                _node("SYS-ADT", "SYSTEM", "ADT"),
                _node("WF-ADMISSION", "WORKFLOW", "Admission workflow"),
                _node("DEPT-ED", "DEPARTMENT", "Emergency Department"),
                _node("DEPT-ADMIN", "DEPARTMENT", "Administration"),
            ],
            "edges": [
                _edge(
                    "EDGE-0010",
                    "WF-ADMISSION",
                    "SYS-ADT",
                    "DEPENDS_ON",
                    verification="VERIFIED",
                    reverse=True,
                ),
                _edge("EDGE-0011", "WF-ADMISSION", "DEPT-ED", "USED_BY_DEPARTMENT"),
                _edge("EDGE-0012", "WF-ADMISSION", "DEPT-ADMIN", "USED_BY_DEPARTMENT"),
            ],
            "paths": [
                {
                    "node_ids": ["SYS-ADT", "WF-ADMISSION", "DEPT-ED"],
                    "edge_ids": ["EDGE-0010", "EDGE-0011"],
                    "depth": 2,
                    "terminal_node_id": "DEPT-ED",
                    "impact_basis": "POTENTIAL",
                },
                {
                    "node_ids": ["SYS-ADT", "WF-ADMISSION", "DEPT-ADMIN"],
                    "edge_ids": ["EDGE-0010", "EDGE-0012"],
                    "depth": 2,
                    "terminal_node_id": "DEPT-ADMIN",
                    "impact_basis": "POTENTIAL",
                },
            ],
        }
    )


def lis_graph() -> DependencyGraphResponse:
    return DependencyGraphResponse.model_validate(
        {
            "root_node_id": "SYS-LIS",
            "max_depth": 3,
            "nodes": [
                _node("SYS-LIS", "SYSTEM", "LIS"),
                _node("WF-LAB-PROCESSING", "WORKFLOW", "Laboratory processing"),
                _node("DEPT-LAB", "DEPARTMENT", "Laboratory"),
            ],
            "edges": [
                _edge("EDGE-0020", "SYS-LIS", "WF-LAB-PROCESSING", "SUPPORTS_WORKFLOW"),
                _edge("EDGE-0021", "WF-LAB-PROCESSING", "DEPT-LAB", "USED_BY_DEPARTMENT"),
            ],
            "paths": [
                {
                    "node_ids": ["SYS-LIS", "WF-LAB-PROCESSING", "DEPT-LAB"],
                    "edge_ids": ["EDGE-0020", "EDGE-0021"],
                    "depth": 2,
                    "terminal_node_id": "DEPT-LAB",
                    "impact_basis": "POTENTIAL",
                },
            ],
        }
    )


# --------------------------------------------------- the CityCare scenario
def citycare_reports() -> list[IncidentReportContext]:
    """The seven reports from the project brief (mock IDs, illustrative times)."""
    return [
        make_report(
            "RPT-0001",
            "DEPT-ED",
            "SYS-EHR",
            minutes=0,
            description="EHR and digital admission workflow unavailable",
        ),
        make_report(
            "RPT-0002",
            "DEPT-LAB",
            "SYS-LIS",
            minutes=3,
            description="LIS unavailable; test orders and results delayed",
        ),
        make_report(
            "RPT-0003",
            "DEPT-PHARM",
            "SYS-PHARM",
            minutes=5,
            description="Electronic medication-order information inaccessible",
        ),
        make_report(
            "RPT-0004",
            "DEPT-ADMIN",
            "SYS-ADT",
            minutes=8,
            description="Admission and discharge workflows disrupted",
        ),
        make_report(
            "RPT-0005",
            "DEPT-ICU",
            "SYS-EHR",
            minutes=11,
            description="Monitoring operational, but central EHR access unavailable",
        ),
        make_report(
            "RPT-0006",
            "DEPT-RAD",
            "SYS-RIS",
            minutes=15,
            description="Imaging workflow access interrupted",
        ),
        make_report(
            "RPT-0007",
            "DEPT-HR",
            None,
            minutes=20,
            description="Staffing availability information incomplete",
        ),
    ]


def citycare_extractions() -> str:
    return batch(
        ext("RPT-0001", systems=(("SYS-EHR", "UNAVAILABLE"),)),
        ext("RPT-0002", systems=(("SYS-LIS", "UNAVAILABLE"),)),
        ext("RPT-0003", systems=(("SYS-PHARM", "UNAVAILABLE"),)),
        ext("RPT-0004", category="WORKFLOW_DISRUPTION", systems=(("SYS-ADT", "UNAVAILABLE"),)),
        ext("RPT-0005", systems=(("SYS-EHR", "UNAVAILABLE"),), ops="OPERATIONAL"),
        ext("RPT-0006", category="WORKFLOW_DISRUPTION", systems=(("SYS-RIS", "DEGRADED"),)),
        ext("RPT-0007", category="INFORMATION_INCOMPLETE"),
    )


# Public aliases for graph-building helpers used by several test modules.
node = _node
edge = _edge


def make_graph(
    root: str,
    nodes: list[dict],
    edges: list[dict],
    paths: list[dict],
    *,
    max_depth: int = 3,
) -> DependencyGraphResponse:
    return DependencyGraphResponse.model_validate(
        {
            "root_node_id": root,
            "max_depth": max_depth,
            "nodes": nodes,
            "edges": edges,
            "paths": paths,
        }
    )


def path(node_ids: list[str], edge_ids: list[str]) -> dict[str, Any]:
    return {
        "node_ids": node_ids,
        "edge_ids": edge_ids,
        "depth": len(edge_ids),
        "terminal_node_id": node_ids[-1],
        "impact_basis": "POTENTIAL",
    }
